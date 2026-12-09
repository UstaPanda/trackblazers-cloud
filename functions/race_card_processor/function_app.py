import json
import logging
import os
from datetime import datetime, timezone
from urllib.parse import unquote, urlparse

import azure.functions as func
from azure.identity import DefaultAzureCredential, ManagedIdentityCredential
from azure.storage.blob import BlobServiceClient
from google.cloud import firestore
from google.oauth2 import service_account

from analyzer import analyze_race_card_csv, extract_upload_id

app = func.FunctionApp()


def _get_firestore_client() -> firestore.Client:
    sa_json = os.environ.get("GCP_FIRESTORE_SA_JSON", "").strip()
    if not sa_json:
        raise RuntimeError("GCP_FIRESTORE_SA_JSON Key Vault secret is missing.")
    info = json.loads(sa_json)
    creds = service_account.Credentials.from_service_account_info(info)
    project_id = os.environ.get("GCP_PROJECT_ID", "").strip() or info.get("project_id")
    return firestore.Client(project=project_id, credentials=creds)


def _download_blob_bytes(blob_name: str) -> bytes:
    account_name = os.environ.get("AZURE_STORAGE_ACCOUNT_NAME", "").strip()
    container_name = os.environ.get("AZURE_STORAGE_CONTAINER", "uploads").strip()
    client_id = os.environ.get("AZURE_CLIENT_ID", "").strip()
    credential = (
        ManagedIdentityCredential(client_id=client_id)
        if client_id
        else DefaultAzureCredential()
    )
    service_client = BlobServiceClient(
        account_url=f"https://{account_name}.blob.core.windows.net",
        credential=credential,
    )
    blob_client = service_client.get_blob_client(container=container_name, blob=blob_name)
    return blob_client.download_blob().readall()


def parse_blob_name_from_event(event_body: str) -> str | None:
    """Extract blob name inside 'uploads/' from an Azure Event Grid BlobCreated message."""
    payload = json.loads(event_body)
    if isinstance(payload, list) and payload:
        payload = payload[0]

    # Direct JSON format fallback: {"blob_name": "..."}
    if isinstance(payload, dict) and payload.get("blob_name"):
        return str(payload["blob_name"])

    # Azure Event Grid BlobCreated schema
    data = payload.get("data", {}) if isinstance(payload, dict) else {}
    blob_url = str(data.get("url", ""))
    if blob_url:
        path = unquote(urlparse(blob_url).path).lstrip("/")
        if "/" in path:
            container, blob_name = path.split("/", 1)
            if container == "uploads":
                return blob_name

    subject = str(payload.get("subject", "")) if isinstance(payload, dict) else ""
    marker = "/containers/uploads/blobs/"
    if marker in subject:
        return unquote(subject.split(marker, 1)[1])

    return None


def process_blob_bytes(blob_name: str, data: bytes, db: firestore.Client | None = None) -> dict:
    """Core racecard processor testable independently from the Azure Functions runtime."""
    upload_id = extract_upload_id(blob_name)
    signing_key = os.environ.get("ANALYSIS_SIGNING_KEY", "").strip() or "local-test-key"
    client = db or _get_firestore_client()
    doc_ref = client.collection("analyses").document(upload_id)

    try:
        result = analyze_race_card_csv(data, signing_key=signing_key)
        update_payload = {
            "status": "COMPLETED",
            "summary": result["summary"],
            "signature_sha256": result["signature_sha256"],
            "processed_by": "Azure Functions on Container Apps (Event Grid -> Queue -> GCP Firestore)",
            "processed_at": datetime.now(timezone.utc).isoformat(),
            "error": None,
        }
        doc_ref.set(update_payload, merge=True)
        logging.info("Processed racecard %s -> wrote analytics to GCP Firestore.", upload_id)
        return update_payload
    except Exception as exc:
        logging.exception("Failed processing racecard %s", upload_id)
        fail_payload = {
            "status": "FAILED",
            "error": str(exc),
            "processed_at": datetime.now(timezone.utc).isoformat(),
        }
        doc_ref.set(fail_payload, merge=True)
        return fail_payload


@app.queue_trigger(
    arg_name="msg",
    queue_name="racecard-uploads",
    connection="AzureWebJobsStorage",
)
def race_card_event_processor(msg: func.QueueMessage) -> None:
    body = msg.get_body().decode("utf-8")
    logging.info("Queue trigger fired for racecard upload event.")
    blob_name = parse_blob_name_from_event(body)
    if not blob_name or not blob_name.lower().endswith(".csv"):
        logging.info("Ignoring non-CSV storage event: %s", blob_name)
        return
    raw_bytes = _download_blob_bytes(blob_name)
    process_blob_bytes(blob_name, raw_bytes)
