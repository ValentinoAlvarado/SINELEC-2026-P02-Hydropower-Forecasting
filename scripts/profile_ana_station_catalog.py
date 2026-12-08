"""Profile an acquired ANA station inventory without modifying its source CSV."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Running this file directly sets sys.path[0] to scripts/, not the repository root.
# Add the root explicitly so shared scripts.* imports work from PowerShell and CI.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd

from scripts.acquire_ana_station_catalogs import classify_station

REQUIRED_COLUMNS = {
    "source_id",
    "source_station_type",
    "source_station_subtype",
    "station_status_source",
    "station_code_candidate",
    "station_name_candidate",
    "latitude_wgs84",
    "longitude_wgs84",
}


def _counts(series: pd.Series) -> dict[str, int]:
    normalized = series.fillna("").astype(str).str.strip().replace("", "<VACIO>")
    return {str(key): int(value) for key, value in normalized.value_counts(dropna=False).items()}


def _classification_basis(source_id: str, station_type: str, subtype: str, category: str) -> str:
    if source_id == "ana_snirh_mantaro_hydrometric_candidates":
        return "source_layer_is_mantaro_hydrometric_gauges"
    if category == "HYDROMETRIC_CANDIDATE" and station_type == "HIDROMETRICA":
        return "TIP_EST_declares_hydrometric_station"
    if category == "HYDROMETRIC_CANDIDATE" and subtype in {"LIMNIMETRICA", "LIMNIGRAFICA"}:
        return "TIP_SUBEST_declares_limnimetric_or_limnigraphic"
    if category == "PLUVIOMETRIC_CANDIDATE" and subtype in {"PLUVIOMETRICA", "PLUVIOGRAFICA"}:
        return "TIP_SUBEST_declares_pluviometric_or_pluviographic"
    if category == "CLIMATIC_CANDIDATE_NOT_CONFIRMED_AS_PLUVIOMETRIC":
        return "TIP_EST_is_climatic_but_subtype_does_not_confirm_precipitation"
    return "source_type_and_subtype_do_not_support_a_specific_class"


def profile_catalog(input_path: Path, output_dir: Path) -> dict[str, Any]:
    if not input_path.is_file():
        raise FileNotFoundError(f"ANA source CSV does not exist: {input_path}")
    frame = pd.read_csv(input_path, dtype=str, keep_default_na=False)
    missing_columns = sorted(REQUIRED_COLUMNS - set(frame.columns))
    if missing_columns:
        raise ValueError(f"ANA candidate CSV is missing required columns: {missing_columns}")
    if frame.empty:
        raise ValueError("ANA candidate CSV has no records.")

    source_ids = frame["source_id"].astype(str).str.strip()
    station_types = frame["source_station_type"].astype(str).str.strip().str.upper()
    subtypes = frame["source_station_subtype"].astype(str).str.strip().str.upper()

    classes = []
    bases = []
    for source_id, station_type, subtype in zip(source_ids, station_types, subtypes):
        properties = {"TIP_EST": station_type, "TIP_SUBEST": subtype}
        category = classify_station(source_id, properties)
        classes.append(category)
        bases.append(_classification_basis(source_id, station_type, subtype, category))

    enriched = frame.copy()
    if "station_class_candidate" in enriched.columns:
        enriched["station_class_candidate_original"] = enriched["station_class_candidate"]
    enriched["station_class_candidate_reviewed"] = classes
    enriched["classification_basis"] = bases

    output_dir.mkdir(parents=True, exist_ok=True)
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    csv_path = output_dir / f"ana_station_catalog_classified_{run_id}.csv"
    json_path = output_dir / f"ana_station_catalog_profile_{run_id}.json"
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("x", encoding="utf-8-sig", newline="") as stream:
        enriched.to_csv(stream, index=False)

    status_by_class = pd.crosstab(
        enriched["station_class_candidate_reviewed"],
        enriched["station_status_source"].replace("", "<VACIO>"),
        dropna=False,
    )
    subtype_by_class = pd.crosstab(
        enriched["station_class_candidate_reviewed"],
        enriched["source_station_subtype"].replace("", "<VACIO>"),
        dropna=False,
    )

    codes = enriched["station_code_candidate"].astype(str).str.strip()
    nonempty_codes = codes[codes.ne("")]
    duplicate_code_groups = (
        nonempty_codes.value_counts()
        .loc[lambda values: values > 1]
        .to_dict()
    )
    lat = pd.to_numeric(enriched["latitude_wgs84"], errors="coerce")
    lon = pd.to_numeric(enriched["longitude_wgs84"], errors="coerce")

    summary: dict[str, Any] = {
        "profile_version": "1.0.0",
        "created_at_utc": datetime.now(UTC).isoformat(),
        "input_csv": str(input_path),
        "input_rows": int(len(frame)),
        "classification_counts": _counts(enriched["station_class_candidate_reviewed"]),
        "source_type_counts": _counts(enriched["source_station_type"]),
        "source_subtype_counts": _counts(enriched["source_station_subtype"]),
        "source_status_counts": _counts(enriched["station_status_source"]),
        "status_by_reviewed_class": {
            str(index): {str(column): int(value) for column, value in row.items()}
            for index, row in status_by_class.iterrows()
        },
        "subtype_by_reviewed_class": {
            str(index): {str(column): int(value) for column, value in row.items()}
            for index, row in subtype_by_class.iterrows()
        },
        "records_missing_station_code": int(codes.eq("").sum()),
        "records_missing_station_name": int(
            enriched["station_name_candidate"].astype(str).str.strip().eq("").sum()
        ),
        "records_missing_coordinates": int((lat.isna() | lon.isna()).sum()),
        "unique_nonempty_station_codes": int(nonempty_codes.nunique()),
        "duplicate_nonempty_station_code_groups": {
            str(key): int(value) for key, value in duplicate_code_groups.items()
        },
        "outputs": {
            "classified_csv": str(csv_path),
            "classified_rows": int(len(enriched)),
        },
        "interpretation": {
            "station_subtype_is_used_for_pluviometric_candidates": True,
            "climatic_ordinary_is_not_assumed_pluviometric": True,
            "closed_or_stopped_status_is_preserved_not_filtered": True,
            "historical_observation_series_acquired": False,
            "station_to_plant_crosswalk_created": False,
            "rights_status": "HOLD_REUSE_TERMS_NOT_EXPLICITLY_VERIFIED",
            "scientific_use_status": "HOLD",
            "training_authorized": False,
        },
    }

    import hashlib

    digest = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    summary["outputs"]["classified_csv_sha256"] = digest
    summary["outputs"]["profile_json"] = str(json_path)
    with json_path.open("x", encoding="utf-8") as stream:
        json.dump(summary, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data/interim/ana/catalog_audits"),
    )
    args = parser.parse_args()
    result = profile_catalog(args.input, args.output_dir)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
