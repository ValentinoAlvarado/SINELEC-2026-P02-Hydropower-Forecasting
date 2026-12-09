"""Profile an acquired ANA station inventory without modifying its source CSV."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import unicodedata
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
    "source_properties_json",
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


def _parse_declared_year(value: Any) -> int | None:
    """Parse a plausible year; blank/zero/sentinel values remain unknown."""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        year = int(text)
    except (TypeError, ValueError):
        return None
    if year == 0 or year < 1800 or year > 2100:
        return None
    return year


def classify_declared_period(
    start_value: Any,
    end_value: Any,
    study_start_year: int = 2018,
    study_end_year: int = 2026,
) -> str:
    """Classify ANA's ANO_INICIO/ANO_FINAL fields as metadata candidates only.

    This does not prove that observations exist throughout the interval.
    """
    start_year = _parse_declared_year(start_value)
    end_year = _parse_declared_year(end_value)
    if start_year is None and end_year is None:
        return "PERIOD_UNKNOWN_MISSING_OR_ZERO"
    if start_year is not None and end_year is not None and start_year > end_year:
        return "INVALID_START_AFTER_END"
    if end_year is not None and end_year < study_start_year:
        return "DECLARED_END_BEFORE_STUDY_WINDOW"
    if start_year is not None and start_year > study_end_year:
        return "DECLARED_START_AFTER_STUDY_WINDOW"
    if start_year is None:
        return "END_YEAR_ONLY_START_UNKNOWN"
    if end_year is None:
        return "START_YEAR_ONLY_END_UNKNOWN"
    return "DECLARED_YEARS_INTERSECT_STUDY_WINDOW"


def _normalise_identity_text(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", text).strip().upper()


def _identity_signature(row: pd.Series) -> str:
    name = _normalise_identity_text(row.get("station_name_candidate", ""))
    river = _normalise_identity_text(row.get("river_candidate", ""))
    latitude = pd.to_numeric(row.get("latitude_wgs84", ""), errors="coerce")
    longitude = pd.to_numeric(row.get("longitude_wgs84", ""), errors="coerce")
    lat_key = f"{float(latitude):.5f}" if pd.notna(latitude) else ""
    lon_key = f"{float(longitude):.5f}" if pd.notna(longitude) else ""
    return "|".join((name, river, lat_key, lon_key))


def profile_catalog(input_path: Path, output_dir: Path) -> dict[str, Any]:
    if not input_path.is_file():
        raise FileNotFoundError(f"ANA source CSV does not exist: {input_path}")
    input_sha256 = hashlib.sha256(input_path.read_bytes()).hexdigest()
    output_dir.mkdir(parents=True, exist_ok=True)
    for cached_json in sorted(
        output_dir.glob("ana_station_catalog_profile_*.json"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    ):
        try:
            cached = json.loads(cached_json.read_text(encoding="utf-8"))
            if cached.get("input_sha256") != input_sha256:
                continue
            cached_csv_value = cached.get("outputs", {}).get("classified_csv")
            if not cached_csv_value:
                continue
            cached_csv = Path(cached_csv_value)
            if not cached_csv.is_absolute():
                cached_csv = output_dir / cached_csv.name
            expected_csv_sha256 = cached.get("outputs", {}).get("classified_csv_sha256")
            if (
                cached_csv.is_file()
                and expected_csv_sha256
                and hashlib.sha256(cached_csv.read_bytes()).hexdigest() == expected_csv_sha256
            ):
                cached["cache_status"] = "REUSED"
                cached["outputs"]["profile_json"] = str(cached_json)
                return cached
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            continue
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

    # ANO_INICIO / ANO_FINAL are source metadata, not verified observation coverage.
    source_properties = enriched["source_properties_json"].apply(json.loads)
    start_years = [_parse_declared_year(item.get("ANO_INICIO")) for item in source_properties]
    end_years = [_parse_declared_year(item.get("ANO_FINAL")) for item in source_properties]
    enriched["declared_start_year_candidate"] = [
        "" if value is None else str(value) for value in start_years
    ]
    enriched["declared_end_year_candidate"] = [
        "" if value is None else str(value) for value in end_years
    ]
    enriched["declared_period_status_2018_2026_candidate"] = [
        classify_declared_period(item.get("ANO_INICIO"), item.get("ANO_FINAL"))
        for item in source_properties
    ]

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
    enriched["duplicate_code_group_size"] = codes.map(duplicate_code_groups).fillna(1).astype(int)
    enriched["duplicate_code_identity_signature"] = enriched.apply(_identity_signature, axis=1)
    enriched["duplicate_code_identity_count"] = 1
    duplicate_code_mask = codes.isin(duplicate_code_groups)
    if duplicate_code_mask.any():
        enriched.loc[duplicate_code_mask, "duplicate_code_identity_count"] = (
            enriched.loc[duplicate_code_mask]
            .groupby("station_code_candidate")["duplicate_code_identity_signature"]
            .transform("nunique")
            .astype(int)
        )

    duplicate_code_csv = None
    if duplicate_code_mask.any():
        duplicate_code_csv = output_dir / f"ana_station_duplicate_code_records_{run_id}.csv"
        duplicate_records = enriched.loc[duplicate_code_mask].copy()
        with duplicate_code_csv.open("x", encoding="utf-8-sig", newline="") as stream:
            duplicate_records.to_csv(stream, index=False)

    source_object_ids = (
        enriched["source_objectid"].astype(str).str.strip()
        if "source_objectid" in enriched.columns
        else pd.Series([""] * len(enriched), index=enriched.index, dtype=str)
    )
    nonempty_object_ids = source_object_ids[source_object_ids.ne("")]
    duplicate_object_id_groups = (
        nonempty_object_ids.value_counts()
        .loc[lambda values: values > 1]
        .to_dict()
    )

    lat = pd.to_numeric(enriched["latitude_wgs84"], errors="coerce")
    lon = pd.to_numeric(enriched["longitude_wgs84"], errors="coerce")
    period_counts = _counts(enriched["declared_period_status_2018_2026_candidate"])
    period_by_class = pd.crosstab(
        enriched["station_class_candidate_reviewed"],
        enriched["declared_period_status_2018_2026_candidate"],
        dropna=False,
    )

    summary: dict[str, Any] = {
        "profile_version": "1.0.0",
        "created_at_utc": datetime.now(UTC).isoformat(),
        "input_csv": str(input_path),
        "input_sha256": input_sha256,
        "cache_status": "BUILT",
        "input_rows": int(len(frame)),
        "classification_counts": _counts(enriched["station_class_candidate_reviewed"]),
        "source_type_counts": _counts(enriched["source_station_type"]),
        "source_subtype_counts": _counts(enriched["source_station_subtype"]),
        "source_status_counts": _counts(enriched["station_status_source"]),
        "declared_period_status_counts_2018_2026_candidate": period_counts,
        "declared_period_status_by_reviewed_class": {
            str(index): {str(column): int(value) for column, value in row.items()}
            for index, row in period_by_class.iterrows()
        },
        "records_with_declared_end_before_2018": int(
            enriched["declared_period_status_2018_2026_candidate"]
            .eq("DECLARED_END_BEFORE_STUDY_WINDOW").sum()
        ),
        "records_with_declared_years_intersecting_2018_2026": int(
            enriched["declared_period_status_2018_2026_candidate"]
            .eq("DECLARED_YEARS_INTERSECT_STUDY_WINDOW").sum()
        ),
        "records_with_unknown_or_sentinel_period": int(
            enriched["declared_period_status_2018_2026_candidate"]
            .eq("PERIOD_UNKNOWN_MISSING_OR_ZERO").sum()
        ),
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
        "duplicate_code_groups_with_multiple_identity_signatures": int(
            enriched.loc[duplicate_code_mask]
            .groupby("station_code_candidate")["duplicate_code_identity_signature"]
            .nunique().gt(1).sum()
        ) if duplicate_code_mask.any() else 0,
        "duplicate_source_objectid_groups": {
            str(key): int(value) for key, value in duplicate_object_id_groups.items()
        },
        "outputs": {
            "classified_csv": str(csv_path),
            "classified_rows": int(len(enriched)),
            "duplicate_code_records_csv": (
                str(duplicate_code_csv) if duplicate_code_csv is not None else None
            ),
            "duplicate_code_records_rows": int(duplicate_code_mask.sum()),
        },
        "interpretation": {
            "station_subtype_is_used_for_pluviometric_candidates": True,
            "climatic_ordinary_is_not_assumed_pluviometric": True,
            "closed_or_stopped_status_is_preserved_not_filtered": True,
            "ANO_INICIO_ANO_FINAL_are_unverified_metadata_not_observation_coverage": True,
            "year_zero_and_blank_are_treated_as_unknown_not_open_ended": True,
            "duplicate_station_codes_are_reported_not_deduplicated": True,
            "historical_observation_series_acquired": False,
            "station_to_plant_crosswalk_created": False,
            "rights_status": "HOLD_REUSE_TERMS_NOT_EXPLICITLY_VERIFIED",
            "scientific_use_status": "HOLD",
            "training_authorized": False,
        },
    }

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
