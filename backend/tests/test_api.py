from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app.auth import AuthenticatedUser, EntraTokenVerifier, require_auth
from app.main import create_app, get_blob_repo, get_firestore_repo


class InMemoryFirestore:
    def __init__(self) -> None:
        self.races: dict[str, dict[str, Any]] = {}
        self.analyses: dict[str, dict[str, Any]] = {}

    def list_races(self) -> list[dict[str, Any]]:
        return list(reversed(self.races.values()))

    def create_race(self, race_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        rec = {**payload, "id": race_id, "created_at": datetime.now(timezone.utc).isoformat()}
        self.races[race_id] = rec
        return rec

    def delete_race(self, race_id: str) -> bool:
        return self.races.pop(race_id, None) is not None

    def create_analysis_job(self, upload_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        rec = {
            **payload,
            "id": upload_id,
            "status": "PROCESSING",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        self.analyses[upload_id] = rec
        return rec

    def list_analyses(self) -> list[dict[str, Any]]:
        return list(reversed(self.analyses.values()))

    def get_analysis(self, upload_id: str) -> dict[str, Any] | None:
        return self.analyses.get(upload_id)


class InMemoryBlob:
    def __init__(self) -> None:
        self.blobs: dict[str, bytes] = {}

    def upload_csv(self, blob_name: str, data: bytes) -> str:
        self.blobs[blob_name] = data
        return blob_name

    def generate_download_url(self, blob_name: str, expiry_minutes: int = 5) -> str:
        return f"https://fake.blob.core.windows.net/uploads/{blob_name}?sig=mock&exp={expiry_minutes}"


@pytest.fixture()
def rsa_keypair():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()
    return private_key, public_key


def test_entra_token_verifier_validates_rs256_jwt(rsa_keypair):
    private_key, public_key = rsa_keypair
    fake_jwks = SimpleNamespace(
        get_signing_key_from_jwt=lambda _tok: SimpleNamespace(key=public_key)
    )
    verifier = EntraTokenVerifier(
        tenant_id="tenant-123",
        client_id="client-abc",
        jwks_client=fake_jwks,
    )
    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {
            "aud": "api://client-abc",
            "iss": "https://login.microsoftonline.com/tenant-123/v2.0",
            "tid": "tenant-123",
            "oid": "user-oid-99",
            "name": "Track Steward",
            "preferred_username": "steward@trackblazers.cloud",
            "exp": now + timedelta(minutes=15),
        },
        private_key,
        algorithm="RS256",
    )
    user = verifier.verify(token)
    assert user.oid == "user-oid-99"
    assert user.name == "Track Steward"
    assert user.email == "steward@trackblazers.cloud"


def test_entra_token_verifier_rejects_wrong_issuer(rsa_keypair):
    private_key, public_key = rsa_keypair
    fake_jwks = SimpleNamespace(
        get_signing_key_from_jwt=lambda _tok: SimpleNamespace(key=public_key)
    )
    verifier = EntraTokenVerifier(
        tenant_id="tenant-123",
        client_id="client-abc",
        jwks_client=fake_jwks,
    )
    token = jwt.encode(
        {
            "aud": "api://client-abc",
            "iss": "https://evil.example.com/v2.0",
            "tid": "tenant-123",
            "oid": "user-oid-99",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=10),
        },
        private_key,
        algorithm="RS256",
    )
    with pytest.raises(Exception) as exc:
        verifier.verify(token)
    assert "401" in str(exc.value)


def test_unauthenticated_request_returns_401():
    app = create_app()
    client = TestClient(app)
    res = client.get("/api/races")
    assert res.status_code == 401


def test_health_endpoint_is_public():
    app = create_app()
    client = TestClient(app)
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"


def test_race_crud_and_csv_upload_flow():
    app = create_app()
    fake_db = InMemoryFirestore()
    fake_blob = InMemoryBlob()
    fake_user = AuthenticatedUser(
        oid="oid-1",
        name="Selin Steward",
        email="selin@trackblazers.cloud",
        tenant_id="tenant-1",
    )
    app.dependency_overrides[require_auth] = lambda: fake_user
    app.dependency_overrides[get_firestore_repo] = lambda: fake_db
    app.dependency_overrides[get_blob_repo] = lambda: fake_blob

    client = TestClient(app)

    # /api/me
    me = client.get("/api/me")
    assert me.status_code == 200
    assert me.json()["email"] == "selin@trackblazers.cloud"

    # Seed races
    seeded = client.post("/api/races/seed")
    assert seeded.status_code == 201
    assert seeded.json()["seeded"] == 4

    # Create a custom race
    created = client.post(
        "/api/races",
        json={
            "course": "York (GB)",
            "race_name": "Ebor Cloud Stakes",
            "race_date": "2026-12-10",
            "off_time": "15:45",
            "race_class": "Listed",
            "distance": "10f (2,012m)",
            "surface": "Turf",
            "going": "Good",
            "runners": 9,
            "featured_horse": "Calevade (IRE)",
        },
    )
    assert created.status_code == 201
    race_id = created.json()["race"]["id"]

    # Delete race
    deleted = client.delete(f"/api/races/{race_id}")
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True

    # Upload CSV
    csv_bytes = (
        b"date,course,race_name,dist,going,horse,jockey,dec,rpr\n"
        b"2020-07-02,Catterick,Scotton Handicap,2m,Good To Soft,Calevade (IRE),H Shaw,4.33,59\n"
        b"2020-07-02,Catterick,Scotton Handicap,2m,Good To Soft,Hidden Pearl (GB),D Hogan,17.0,59\n"
    )
    up = client.post(
        "/api/uploads",
        files={"file": ("scotton.csv", csv_bytes, "text/csv")},
    )
    assert up.status_code == 202
    analysis = up.json()["analysis"]
    assert analysis["status"] == "PROCESSING"
    assert len(fake_blob.blobs) == 1

    # Presigned / SAS download URL
    dl = client.get(f"/api/analyses/{analysis['id']}/download-url")
    assert dl.status_code == 200
    assert "sig=mock" in dl.json()["download_url"]
