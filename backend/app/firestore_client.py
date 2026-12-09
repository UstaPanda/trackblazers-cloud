import json
from datetime import datetime, timezone
from typing import Any

from google.cloud import firestore
from google.oauth2 import service_account

from app.config import Settings

RACES_COLLECTION = "races"
ANALYSES_COLLECTION = "analyses"


class FirestoreRepository:
    """Cross-cloud Google Cloud Firestore client authenticated via Azure Key Vault secret."""

    def __init__(self, settings: Settings):
        self._project_id = settings.gcp_project_id
        self._sa_json = settings.gcp_firestore_sa_json
        self._client: firestore.Client | None = None

    def _get_client(self) -> firestore.Client:
        if self._client is None:
            if not self._sa_json:
                raise RuntimeError(
                    "GCP_FIRESTORE_SA_JSON secret is not configured (expected via Azure Key Vault)."
                )
            info = json.loads(self._sa_json)
            credentials = service_account.Credentials.from_service_account_info(info)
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
