import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Settings:
    entra_tenant_id: str = os.getenv("ENTRA_TENANT_ID", "")
    entra_client_id: str = os.getenv("ENTRA_CLIENT_ID", "")
    gcp_project_id: str = os.getenv("GCP_PROJECT_ID", "")
    gcp_firestore_sa_json: str = os.getenv("GCP_FIRESTORE_SA_JSON", "")
    azure_storage_account_name: str = os.getenv("AZURE_STORAGE_ACCOUNT_NAME", "")
    azure_storage_container: str = os.getenv("AZURE_STORAGE_CONTAINER", "uploads")
    azure_client_id: str = os.getenv("AZURE_CLIENT_ID", "")
    cors_origins: list[str] = field(default_factory=list)
    max_upload_bytes: int = 2 * 1024 * 1024  # 2 MB

    @classmethod
    def from_env(cls) -> "Settings":
        raw_origins = os.getenv("CORS_ORIGINS", "http://localhost:5173")
        origins = [o.strip() for o in raw_origins.split(",") if o.strip()]
        return cls(
            entra_tenant_id=os.getenv("ENTRA_TENANT_ID", "").strip(),
            entra_client_id=os.getenv("ENTRA_CLIENT_ID", "").strip(),
            gcp_project_id=os.getenv("GCP_PROJECT_ID", "").strip(),
            gcp_firestore_sa_json=os.getenv("GCP_FIRESTORE_SA_JSON", "").strip(),
            azure_storage_account_name=os.getenv("AZURE_STORAGE_ACCOUNT_NAME", "").strip(),
            azure_storage_container=os.getenv("AZURE_STORAGE_CONTAINER", "uploads").strip(),
            azure_client_id=os.getenv("AZURE_CLIENT_ID", "").strip(),
            cors_origins=origins,
        )
