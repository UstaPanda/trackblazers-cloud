import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from analyzer import analyze_race_card_csv, extract_upload_id
from function_app import parse_blob_name_from_event, process_blob_bytes

SAMPLE_CSV = (
    Path(__file__).resolve().parents[3]
    / "sample_data"
    / "catterick_scotton_handicap.csv"
)


def test_extract_upload_id():
    assert extract_upload_id("uploads/rc-abc123__scotton.csv") == "rc-abc123"
    assert extract_upload_id("rc-xyz789__race.csv") == "rc-xyz789"


def test_parse_event_grid_blob_created_event():
    event = json.dumps(
        {
            "eventType": "Microsoft.Storage.BlobCreated",
            "subject": "/blobServices/default/containers/uploads/blobs/rc-123__scotton.csv",
            "data": {
                "url": "https://sttrackblazerstb01.blob.core.windows.net/uploads/rc-123__scotton.csv"
            },
        }
    )
    assert parse_blob_name_from_event(event) == "rc-123__scotton.csv"


def test_analyze_real_catterick_sample_csv():
    raw = SAMPLE_CSV.read_bytes()
    result = analyze_race_card_csv(raw, signing_key="test-vault-secret")
    summary = result["summary"]

    assert summary["course"] == "Catterick"
    assert summary["race_name"] == "Scotton Handicap"
    assert summary["runner_count"] == 12
    assert summary["market_favorite"] == "Calevade (IRE)"
    assert summary["favorite_odds"] == 4.33
    assert summary["bookmaker_overround"] > 1.0
    assert summary["avg_rpr"] is not None
    assert len(summary["top_runners"]) == 6
    assert len(result["signature_sha256"]) == 64


def test_analyze_rejects_csv_without_horse_column():
    with pytest.raises(ValueError, match="horse"):
        analyze_race_card_csv(b"a,b,c\n1,2,3\n", signing_key="secret")


def test_process_blob_bytes_writes_completed_to_firestore(monkeypatch):
    monkeypatch.setenv("ANALYSIS_SIGNING_KEY", "unit-test-hmac-key")
    mock_db = MagicMock()
    mock_doc = MagicMock()
    mock_db.collection.return_value.document.return_value = mock_doc

    raw = SAMPLE_CSV.read_bytes()
    payload = process_blob_bytes(
        "uploads/rc-001122__catterick_scotton_handicap.csv",
        raw,
        db=mock_db,
    )

    assert payload["status"] == "COMPLETED"
    assert payload["summary"]["runner_count"] == 12
    mock_db.collection.assert_called_once_with("analyses")
    mock_db.collection.return_value.document.assert_called_once_with("rc-001122")
    mock_doc.set.assert_called_once()
