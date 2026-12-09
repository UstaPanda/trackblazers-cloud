import re
import uuid
from typing import Any

from fastapi import Depends, FastAPI, File, HTTPException, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from app.auth import AuthenticatedUser, require_auth
from app.blob_client import AzureBlobRepository
from app.config import Settings
from app.firestore_client import FirestoreRepository

SAMPLE_RACES: list[dict[str, Any]] = [
    {
        "course": "Nottingham (GB)",
        "race_name": "PricedUp Handicap",
        "race_date": "2026-10-24",
        "off_time": "14:00",
        "race_class": "Class 5",
        "distance": "14f (2,816m)",
        "surface": "Turf",
        "going": "Good",
        "runners": 8,
        "featured_horse": "Liberated Lad (GB)",
        "welfare_status": "OPTIMAL REST",
    },
    {
        "course": "Ascot (GB)",
        "race_name": "Royal Berkshire Mile Stakes",
        "race_date": "2026-10-24",
        "off_time": "14:35",
        "race_class": "Group 2",
        "distance": "8f (1,609m)",
        "surface": "Turf",
        "going": "Soft",
        "runners": 10,
        "featured_horse": "Catherine Chroi (IRE)",
        "welfare_status": "OPTIMAL REST",
    },
    {
        "course": "Kempton (GB)",
        "race_name": "Floodlit Polytrack Sprint",
        "race_date": "2026-10-24",
        "off_time": "15:10",
        "race_class": "Class 3",
        "distance": "6f (1,207m)",
        "surface": "All Weather",
        "going": "Standard",
        "runners": 12,
        "featured_horse": "Dreams Adozen (FR)",
        "welfare_status": "VET CLEARED",
    },
    {
        "course": "Catterick (GB)",
        "race_name": "Scotton Handicap",
        "race_date": "2026-10-25",
        "off_time": "14:50",
        "race_class": "Class 6",
        "distance": "16f (3,190m)",
        "surface": "Turf",
        "going": "Good To Soft",
        "runners": 12,
        "featured_horse": "Calevade (IRE)",
        "welfare_status": "OPTIMAL REST",
    },
]


class RaceCreateRequest(BaseModel):
    course: str = Field(..., min_length=2, max_length=80)
    race_name: str = Field(..., min_length=2, max_length=120)
    race_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    off_time: str = Field(..., pattern=r"^\d{2}:\d{2}$")
    race_class: str = Field(default="Class 4", max_length=40)
    distance: str = Field(..., min_length=2, max_length=40)
    surface: str = Field(default="Turf", max_length=30)
    going: str = Field(default="Good", max_length=40)
    runners: int = Field(default=8, ge=2, le=40)
    featured_horse: str = Field(default="", max_length=80)
    welfare_status: str = Field(default="OPTIMAL REST", max_length=30)


def _safe_filename(name: str) -> str:
    base = (name or "racecard.csv").split("/")[-1].split("\\")[-1]
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", base)
    if not cleaned.lower().endswith(".csv"):
        cleaned = f"{cleaned}.csv"
    return cleaned[:80]


def get_settings() -> Settings:
    return Settings.from_env()


_firestore_repo: FirestoreRepository | None = None
_blob_repo: AzureBlobRepository | None = None


def get_firestore_repo() -> FirestoreRepository:
    global _firestore_repo
    if _firestore_repo is None:
        _firestore_repo = FirestoreRepository(Settings.from_env())
    return _firestore_repo


def get_blob_repo() -> AzureBlobRepository:
    global _blob_repo
    if _blob_repo is None:
        _blob_repo = AzureBlobRepository(Settings.from_env())
    return _blob_repo


def create_app() -> FastAPI:
    settings = Settings.from_env()
    app = FastAPI(
        title="TrackBlazers Cloud API",
        version="1.0.0",
        description="Multi-cloud horse racing registry & racecard analytics backend (Azure + GCP).",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.get("/health")
    def health() -> dict[str, Any]:
        cfg = get_settings()
        return {
            "status": "ok",
            "service": "trackblazers-cloud-api",
            "compute_cloud": "Microsoft Azure (Container Apps)",
            "database_cloud": "Google Cloud (Firestore)",
            "storage_cloud": "Microsoft Azure (Private Blob Storage)",
            "gcp_project_configured": bool(cfg.gcp_project_id),
            "azure_storage_configured": bool(cfg.azure_storage_account_name),
        }

    @app.get("/api/me")
    def get_me(user: AuthenticatedUser = Depends(require_auth)) -> dict[str, Any]:
        return {
            "oid": user.oid,
            "name": user.name,
            "email": user.email,
            "tenant_id": user.tenant_id,
            "role": "Racecourse Operations Steward",
        }

    @app.get("/api/dashboard")
    def get_dashboard(
        _user: AuthenticatedUser = Depends(require_auth),
        db: FirestoreRepository = Depends(get_firestore_repo),
    ) -> dict[str, Any]:
        races = db.list_races()
        analyses = db.list_analyses()
        completed = [a for a in analyses if a.get("status") == "COMPLETED"]
        overrounds = [
            float(a["summary"]["bookmaker_overround"])
            for a in completed
            if isinstance(a.get("summary"), dict)
            and a["summary"].get("bookmaker_overround") is not None
        ]
        avg_overround = round(sum(overrounds) / len(overrounds), 4) if overrounds else None

        return {
            "total_races": len(races),
            "total_analyses": len(analyses),
            "completed_analyses": len(completed),
            "avg_bookmaker_overround": avg_overround,
            "clouds": {
                "frontend": "Google Cloud (Firebase Hosting)",
                "api": "Microsoft Azure (Container Apps)",
                "database": "Google Cloud (Firestore)",
                "storage_and_function": "Microsoft Azure (Private Blob + Blob-Triggered Function)",
            },
        }

    @app.get("/api/races")
    def list_races(
        _user: AuthenticatedUser = Depends(require_auth),
        db: FirestoreRepository = Depends(get_firestore_repo),
    ) -> dict[str, Any]:
        return {"races": db.list_races()}

    @app.post("/api/races", status_code=status.HTTP_201_CREATED)
    def create_race(
        body: RaceCreateRequest,
        user: AuthenticatedUser = Depends(require_auth),
        db: FirestoreRepository = Depends(get_firestore_repo),
    ) -> dict[str, Any]:
        race_id = f"race-{uuid.uuid4().hex[:10]}"
        payload = body.model_dump()
        payload["created_by"] = user.email
        record = db.create_race(race_id, payload)
        return {"race": record}

    @app.post("/api/races/seed", status_code=status.HTTP_201_CREATED)
    def seed_races(
        user: AuthenticatedUser = Depends(require_auth),
        db: FirestoreRepository = Depends(get_firestore_repo),
    ) -> dict[str, Any]:
        existing = db.list_races()
        if existing:
            return {"seeded": 0, "races": existing}
        created = []
        for idx, sample in enumerate(SAMPLE_RACES, start=1):
            race_id = f"seed-race-{idx:02d}"
            created.append(db.create_race(race_id, {**sample, "created_by": user.email}))
        return {"seeded": len(created), "races": created}

    @app.delete("/api/races/{race_id}")
    def delete_race(
        race_id: str,
        _user: AuthenticatedUser = Depends(require_auth),
        db: FirestoreRepository = Depends(get_firestore_repo),
    ) -> dict[str, Any]:
        deleted = db.delete_race(race_id)
        if not deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Race '{race_id}' not found.",
            )
        return {"deleted": True, "id": race_id}

    @app.post("/api/uploads", status_code=status.HTTP_202_ACCEPTED)
    async def upload_race_card(
        file: UploadFile = File(...),
        user: AuthenticatedUser = Depends(require_auth),
        db: FirestoreRepository = Depends(get_firestore_repo),
        blob: AzureBlobRepository = Depends(get_blob_repo),
    ) -> dict[str, Any]:
        if not file.filename or not file.filename.lower().endswith(".csv"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Only .csv racecard files are supported.",
            )

        content = await file.read()
        cfg = get_settings()
        if not content:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded CSV file is empty.",
            )
        if len(content) > cfg.max_upload_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="CSV file exceeds the 2 MB limit.",
            )

        try:
            text_preview = content[:4096].decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="CSV file must be valid UTF-8 text.",
            ) from exc

        first_line = text_preview.splitlines()[0].lower() if text_preview.splitlines() else ""
        if "horse" not in first_line:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="CSV header must include at least a 'horse' column (see Sample CSV).",
            )

        upload_id = f"rc-{uuid.uuid4().hex[:12]}"
        safe_name = _safe_filename(file.filename)
        blob_name = f"{upload_id}__{safe_name}"

        # Create PROCESSING document in GCP Firestore first so Blob-triggered Function updates it
        job = db.create_analysis_job(
            upload_id,
            {
                "file_name": safe_name,
                "blob_name": blob_name,
                "size_bytes": len(content),
                "uploaded_by": user.email,
                "uploaded_by_name": user.name,
            },
        )
        # Upload into private Azure Blob Storage container 'uploads' -> triggers Azure Function
        blob.upload_csv(blob_name, content)
        return {"analysis": job}

    @app.get("/api/analyses")
    def list_analyses(
        _user: AuthenticatedUser = Depends(require_auth),
        db: FirestoreRepository = Depends(get_firestore_repo),
    ) -> dict[str, Any]:
        return {"analyses": db.list_analyses()}

    @app.get("/api/analyses/{upload_id}/download-url")
    def get_download_url(
        upload_id: str,
        _user: AuthenticatedUser = Depends(require_auth),
        db: FirestoreRepository = Depends(get_firestore_repo),
        blob: AzureBlobRepository = Depends(get_blob_repo),
    ) -> dict[str, Any]:
        record = db.get_analysis(upload_id)
        if not record:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Analysis '{upload_id}' not found.",
            )
        blob_name = record.get("blob_name")
        if not blob_name:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Source blob reference missing.",
            )
        signed_url = blob.generate_download_url(str(blob_name), expiry_minutes=5)
        return {"download_url": signed_url, "expires_in_seconds": 300}

    return app


app = create_app()
