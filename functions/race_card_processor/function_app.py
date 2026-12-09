import json
import logging
import os
from datetime import datetime, timezone

import azure.functions as func
from google.cloud import firestore
from google.oauth2 import service_account

from analyzer import analyze_race_card_csv, extract_upload_id

app = func.FunctionApp()


def _get_firestore_client() -> firestore.Client:
    sa_json = os.environ.get("GCP_FIRESTORE_SA_JSON", "").strip()
    if not sa_json:
        raise RuntimeError("GCP_FIRESTORE_SA_JSON Key Vault reference is missing.")
    info = json.loads(sa_json)
    creds = service_account.Credentials.from_service_account_info(info)
    project_id = os.environ.get("GCP_PROJECT_ID", "").strip() or info.get("project_id")
    return firestore.Client(project=project_id, credentials=creds)


def process_blob_bytes(blob_name: str, data: bytes, db: firestore.Client | None = None) -> dict:
    """Core handler testable independently from Azure Functions runtime."""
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
            "processed_by": "Azure Functions (Blob Trigger -> GCP Firestore)",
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


@app.blob_trigger(
    arg_name="myblob",
    path="uploads/{name}",
    connection="AzureWebJobsStorage",
)
def race_card_blob_processor(myblob: func.InputStream) -> None:
    logging.info(
        "Blob trigger fired for %s (%d bytes)",
        myblob.name,
        myblob.length or 0,
    )
    if not myblob.name or not myblob.name.lower().endswith(".csv"):
        logging.info("Ignoring non-CSV blob: %s", myblob.name)
        return
    data = myblob.read()
    process_blob_bytes(myblob.name, data)
