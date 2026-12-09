import json
from datetime import datetime, timezone
from typing import Any

from azure.identity import DefaultAzureCredential, ManagedIdentityCredential
from google.auth import identity_pool
from google.cloud import firestore
from google.oauth2 import service_account

from app.config import Settings

RACES_COLLECTION = "races"
ANALYSES_COLLECTION = "analyses"


class _AzureManagedIdentitySupplier(identity_pool.SubjectTokenSupplier):
    """Fetches a short-lived Entra ID OIDC token from Azure Managed Identity for GCP STS."""

    def __init__(self, azure_client_id: str, azure_audience: str = "api://AzureADTokenExchange"):
        self._audience = azure_audience
        self._credential = (
            ManagedIdentityCredential(client_id=azure_client_id)
            if azure_client_id
            else DefaultAzureCredential()
        )

    def get_subject_token(self, context: Any, request: Any) -> str:
        return self._credential.get_token(self._audience).token


def build_gcp_credentials(config_json: str, azure_client_id: str = "") -> Any:
    """Build GCP credentials from Key Vault JSON (supports keyless Azure->GCP WIF or SA key)."""
    info = json.loads(config_json)
    if info.get("type") == "azure_wif":
        supplier = _AzureManagedIdentitySupplier(
            azure_client_id=azure_client_id,
            azure_audience=info.get("azure_audience", "api://AzureADTokenExchange"),
        )
        return identity_pool.Credentials(
            audience=info["audience"],
            subject_token_type="urn:ietf:params:oauth:token-type:jwt",
            token_url="https://sts.googleapis.com/v1/token",
            subject_token_supplier=supplier,
            service_account_impersonation_url=info["service_account_impersonation_url"],
            scopes=[
                "https://www.googleapis.com/auth/datastore",
                "https://www.googleapis.com/auth/cloud-platform",
            ],
        )
    return service_account.Credentials.from_service_account_info(info)


class FirestoreRepository:
    """Cross-cloud Google Cloud Firestore client authenticated via Azure Key Vault + OIDC WIF."""

    def __init__(self, settings: Settings):
        self._project_id = settings.gcp_project_id
        self._sa_json = settings.gcp_firestore_sa_json
        self._azure_client_id = settings.azure_client_id
        self._client: firestore.Client | None = None

    def _get_client(self) -> firestore.Client:
        if self._client is None:
            if not self._sa_json:
                raise RuntimeError(
                    "GCP_FIRESTORE_SA_JSON secret is not configured (expected via Azure Key Vault)."
                )
            info = json.loads(self._sa_json)
            credentials = build_gcp_credentials(
                self._sa_json,
                azure_client_id=self._azure_client_id,
            )
            project = self._project_id or info.get("project_id")
            self._client = firestore.Client(project=project, credentials=credentials)
        return self._client

    def list_races(self) -> list[dict[str, Any]]:
        db = self._get_client()
        docs = db.collection(RACES_COLLECTION).order_by(
            "created_at", direction=firestore.Query.DESCENDING
        ).stream()
        items: list[dict[str, Any]] = []
        for doc in docs:
            data = doc.to_dict() or {}
            data["id"] = doc.id
            items.append(data)
        return items

    def create_race(self, race_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        db = self._get_client()
        now = datetime.now(timezone.utc).isoformat()
        record = {**payload, "id": race_id, "created_at": now}
        db.collection(RACES_COLLECTION).document(race_id).set(record)
        return record

    def delete_race(self, race_id: str) -> bool:
        db = self._get_client()
        ref = db.collection(RACES_COLLECTION).document(race_id)
        snap = ref.get()
        if not snap.exists:
            return False
        ref.delete()
        return True

    def create_analysis_job(self, upload_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        db = self._get_client()
        now = datetime.now(timezone.utc).isoformat()
        record = {
            **payload,
            "id": upload_id,
            "status": "PROCESSING",
            "created_at": now,
        }
        db.collection(ANALYSES_COLLECTION).document(upload_id).set(record)
        return record

    def list_analyses(self) -> list[dict[str, Any]]:
        db = self._get_client()
        docs = db.collection(ANALYSES_COLLECTION).order_by(
            "created_at", direction=firestore.Query.DESCENDING
        ).stream()
        items: list[dict[str, Any]] = []
        for doc in docs:
            data = doc.to_dict() or {}
            data["id"] = doc.id
            items.append(data)
        return items

    def get_analysis(self, upload_id: str) -> dict[str, Any] | None:
        db = self._get_client()
        snap = db.collection(ANALYSES_COLLECTION).document(upload_id).get()
        if not snap.exists:
            return None
        data = snap.to_dict() or {}
        data["id"] = snap.id
        return data
