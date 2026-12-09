import csv
import hashlib
import hmac
import io
import json
from typing import Any


def _parse_float(value: str | None) -> float | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned or cleaned in {"-", "–", "N/A", "nan"}:
        return None
    try:
        num = float(cleaned)
        return num if num > 0 else None
    except ValueError:
        return None


def analyze_race_card_csv(raw_bytes: bytes, signing_key: str) -> dict[str, Any]:
    """Parse a TrackBlazer racecard CSV and compute race analytics + HMAC digest."""
    text = raw_bytes.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ValueError("CSV file has no header row.")

    normalized_fields = {f.strip().lower(): f for f in reader.fieldnames if f}
    if "horse" not in normalized_fields:
        raise ValueError("CSV must contain a 'horse' column.")

    def get_col(row: dict[str, Any], *aliases: str) -> str:
        for alias in aliases:
            key = normalized_fields.get(alias.lower())
            if key and row.get(key) is not None:
                return str(row[key]).strip()
        return ""

    runners: list[dict[str, Any]] = []
    race_meta: dict[str, str] = {}

    for row in reader:
        horse_name = get_col(row, "horse", "horse_name")
        if not horse_name:
            continue

        if not race_meta:
            race_meta = {
                "race_name": get_col(row, "race_name", "race") or "Uploaded Racecard",
                "course": get_col(row, "course", "track") or "Unknown Course",
                "date": get_col(row, "date", "race_date") or "Unknown Date",
                "distance": get_col(row, "dist", "distance") or "—",
                "going": get_col(row, "going") or "—",
                "surface": get_col(row, "surface") or "Turf",
            }

        dec_odds = _parse_float(get_col(row, "dec", "odds", "decimal_odds"))
        rpr = _parse_float(get_col(row, "rpr", "rating", "or"))
        jockey = get_col(row, "jockey") or "—"
        trainer = get_col(row, "trainer") or "—"

        runners.append(
            {
                "horse": horse_name,
                "jockey": jockey,
                "trainer": trainer,
                "dec_odds": dec_odds,
                "rpr": rpr,
                "raw_implied_prob": (1.0 / dec_odds) if dec_odds and dec_odds > 1.0 else None,
            }
        )

    if not runners:
        raise ValueError("No valid horse runner rows found in CSV.")

    valid_probs = [r["raw_implied_prob"] for r in runners if r["raw_implied_prob"] is not None]
    overround = round(sum(valid_probs), 4) if valid_probs else None

    for r in runners:
        if r["raw_implied_prob"] is not None and overround and overround > 0:
            r["implied_win_prob"] = round((r["raw_implied_prob"] / overround) * 100.0, 2)
        else:
            r["implied_win_prob"] = None

    odds_runners = [r for r in runners if r["dec_odds"] is not None]
    favorite = min(odds_runners, key=lambda x: x["dec_odds"]) if odds_runners else None

    rpr_runners = [r for r in runners if r["rpr"] is not None]
    avg_rpr = (
        round(sum(r["rpr"] for r in rpr_runners) / len(rpr_runners), 1)
        if rpr_runners
        else None
    )
    top_rated = max(rpr_runners, key=lambda x: x["rpr"]) if rpr_runners else None

    # Sort top 6 runners by implied win probability (or RPR fallback)
    ranked = sorted(
        runners,
        key=lambda x: (
            -(x["implied_win_prob"] or 0.0),
            -(x["rpr"] or 0.0),
        ),
    )

    summary = {
        **race_meta,
        "runner_count": len(runners),
        "bookmaker_overround": overround,
        "overround_margin_pct": round((overround - 1.0) * 100.0, 2) if overround else None,
        "market_favorite": favorite["horse"] if favorite else None,
        "favorite_odds": favorite["dec_odds"] if favorite else None,
        "favorite_win_prob_pct": favorite["implied_win_prob"] if favorite else None,
        "avg_rpr": avg_rpr,
        "top_rated_horse": top_rated["horse"] if top_rated else None,
        "top_rated_rpr": top_rated["rpr"] if top_rated else None,
        "top_runners": [
            {
                "horse": r["horse"],
                "jockey": r["jockey"],
                "dec_odds": r["dec_odds"],
                "rpr": r["rpr"],
                "implied_win_prob": r["implied_win_prob"],
            }
            for r in ranked[:6]
        ],
    }

    canonical = json.dumps(summary, sort_keys=True, separators=(",", ":")).encode("utf-8")
    digest = hmac.new(signing_key.encode("utf-8"), canonical, hashlib.sha256).hexdigest()

    return {
        "summary": summary,
        "signature_sha256": digest,
    }


def extract_upload_id(blob_path: str) -> str:
    """Extract upload_id from 'uploads/<upload_id>__<filename>.csv'."""
    filename = blob_path.split("/")[-1]
    if "__" in filename:
        return filename.split("__", 1)[0]
    return filename.rsplit(".", 1)[0]
