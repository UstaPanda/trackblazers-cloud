from datetime import datetime, timedelta, timezone

from azure.identity import DefaultAzureCredential, ManagedIdentityCredential
from azure.storage.blob import BlobSasPermissions, BlobServiceClient, generate_blob_sas

from app.config import Settings


class AzureBlobRepository:
    """Private Azure Blob Storage client using Managed Identity (zero storage keys)."""

    def __init__(self, settings: Settings):
        self.account_name = settings.azure_storage_account_name
        self.container_name = settings.azure_storage_container or "uploads"
        self.azure_client_id = settings.azure_client_id
        self._service_client: BlobServiceClient | None = None

    def _get_service_client(self) -> BlobServiceClient:
        if self._service_client is None:
            if not self.account_name:
                raise RuntimeError("AZURE_STORAGE_ACCOUNT_NAME is not configured.")
            account_url = f"https://{self.account_name}.blob.core.windows.net"
            credential = (
                ManagedIdentityCredential(client_id=self.azure_client_id)
                if self.azure_client_id
                else DefaultAzureCredential()
            )
            self._service_client = BlobServiceClient(
                account_url=account_url,
                credential=credential,
            )
        return self._service_client

    def upload_csv(self, blob_name: str, data: bytes) -> str:
        service_client = self._get_service_client()
        blob_client = service_client.get_blob_client(
            container=self.container_name,
            blob=blob_name,
        )
        blob_client.upload_blob(data, overwrite=True, content_type="text/csv")
        return blob_name

    def generate_download_url(self, blob_name: str, expiry_minutes: int = 5) -> str:
        service_client = self._get_service_client()
        now = datetime.now(timezone.utc)
        start = now - timedelta(minutes=1)
        expiry = now + timedelta(minutes=expiry_minutes)

        delegation_key = service_client.get_user_delegation_key(
            key_start_time=start,
            key_expiry_time=expiry,
        )
        sas_token = generate_blob_sas(
            account_name=self.account_name,
            container_name=self.container_name,
            blob_name=blob_name,
            user_delegation_key=delegation_key,
            permission=BlobSasPermissions(read=True),
            start=start,
            expiry=expiry,
        )
        return (
            f"https://{self.account_name}.blob.core.windows.net/"
            f"{self.container_name}/{blob_name}?{sas_token}"
        )
