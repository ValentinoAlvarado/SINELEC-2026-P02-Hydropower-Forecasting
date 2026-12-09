"""Static Silver normalization for acquired MINEM and OSINERGMIN inventories.

This module processes contextual/static datasets only. It deliberately does not
construct a generation target, infer units, or promote name-only crosswalks.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any

import pandas as pd


class StaticSilverError(ValueError):
    """An acquired static source failed integrity or schema validation."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalize_name(value: object) -> str:
    if value is None or pd.isna(value):
        return ""
    normalized = unicodedata.normalize("NFKD", str(value))
    normalized = normalized.encode("ascii", "ignore").decode("ascii").upper()
    normalized = re.sub(r"[^A-Z0-9]+", " ", normalized)
    return re.sub(r"\s+", " ", normalized).strip()


def build_company_directory_silver(
    source: pd.DataFrame, *, source_file: str, source_sha256: str
) -> pd.DataFrame:
    required = {"NO_DOCUMENTO", "EMPRESA", "FUENTE"}
    missing = required - set(source.columns)
    if missing:
        raise StaticSilverError(f"MINEM directory is missing columns: {sorted(missing)}")
    document = source["NO_DOCUMENTO"].astype("string").str.strip().replace("", pd.NA)
    company = source["EMPRESA"].astype("string").str.strip().str.replace(r"\s+", " ", regex=True)
    result = pd.DataFrame({
        "company_document_number": document,
        "company_name_source": company,
        "company_name_normalized": company.map(normalize_name),
        "source_category": source["FUENTE"].astype("string").str.strip(),
        "duplicate_document_id": document.notna() & document.duplicated(keep=False),
        "identity_status": "UNVERIFIED_NOT_GENERATOR_REGISTER",
        "contact_fields_redacted": True,
        "source_file": source_file,
        "source_sha256": source_sha256,
    })
    return result


def build_capacity_silver(
    source: pd.DataFrame, *, source_file: str, source_sha256: str
) -> pd.DataFrame:
    required = {
        "TIPO_DE_MERCADO", "NOMBRE_DE_EMPRESA", "ORIGEN",
        "TIPO_DE_SISTEMA", "NOMBRE_DE_CENTRAL", "POTENCIA_INSTALADA",
    }
    missing = required - set(source.columns)
    if missing:
        raise StaticSilverError(f"MINEM capacity inventory is missing columns: {sorted(missing)}")
    result = source.copy()
    for column in result.columns:
        result[column] = result[column].astype("string").str.strip()
    origin = result["ORIGEN"].map(normalize_name)
    system = result["TIPO_DE_SISTEMA"].map(normalize_name)
    capacity = pd.to_numeric(
        result["POTENCIA_INSTALADA"].astype("string").str.replace(",", ".", regex=False),
        errors="coerce",
    )
    result = pd.DataFrame({
        "market_type_source": result["TIPO_DE_MERCADO"],
        "company_name_source": result["NOMBRE_DE_EMPRESA"],
        "generation_origin_source": result["ORIGEN"],
        "system_type_source": result["TIPO_DE_SISTEMA"],
        "plant_name_source": result["NOMBRE_DE_CENTRAL"],
        "plant_name_normalized": result["NOMBRE_DE_CENTRAL"].map(normalize_name),
        "capacity_value_source": capacity,
        "is_hydraulic_source_label": origin.str.contains("HIDRAUL", na=False),
        "system_type_normalized": system,
        "capacity_unit_status": "UNVERIFIED_SOURCE_COLUMN_HAS_NO_UNIT",
        "validity_period_status": "NOT_PROVIDED_BY_SOURCE",
        "identity_status": "UNVERIFIED",
        "source_file": source_file,
        "source_sha256": source_sha256,
    })
    result.insert(0, "record_id", [f"MINEM_CAP_{i:04d}" for i in range(1, len(result) + 1)])
    return result


def count_csv_record_widths(path: Path, *, encoding: str, delimiter: str) -> dict[str, int]:
    with path.open("r", encoding=encoding, newline="") as stream:
        rows = csv.reader(stream, delimiter=delimiter)
        header = next(rows, None)
        if not header:
            raise StaticSilverError(f"MINEM CSV is empty: {path.name}")
        counts = Counter(str(len(row)) for row in rows)
    return {"header_width": len(header), "record_width_counts": dict(sorted(counts.items()))}


def build_osinergmin_silver(
    payload: dict[str, Any], *, source_file: str, source_sha256: str
) -> pd.DataFrame:
    if payload.get("type") != "FeatureCollection" or not isinstance(payload.get("features"), list):
        raise StaticSilverError("OSINERGMIN source is not a GeoJSON FeatureCollection.")
    records: list[dict[str, Any]] = []
    for feature in payload["features"]:
        properties = feature.get("properties") or {}
        geometry = feature.get("geometry") or {}
        coordinates = geometry.get("coordinates") or [None, None]
        longitude, latitude = (coordinates + [None, None])[:2]
        attr_lon = properties.get("LONGITUD")
        attr_lat = properties.get("LATITUD")
        try:
            delta_lon = abs(float(longitude) - float(attr_lon))
            delta_lat = abs(float(latitude) - float(attr_lat))
            delta = max(delta_lon, delta_lat)
        except (TypeError, ValueError):
            delta = None
        epoch = properties.get("PUEST_OPER")
        try:
            operating_date = (
                pd.to_datetime(float(epoch), unit="ms", utc=True).date().isoformat()
                if epoch is not None else None
            )
        except (TypeError, ValueError, OverflowError):
            operating_date = None
        capacity = properties.get("POT_INST")
        try:
            capacity_numeric = float(capacity) if capacity is not None else None
        except (TypeError, ValueError):
            capacity_numeric = None
        records.append({
            "source_feature_id": properties.get("OBJECTID", feature.get("id")),
            "company_name_source": properties.get("EMPRESA"),
            "company_name_normalized": normalize_name(properties.get("EMPRESA")),
            "plant_name_source": properties.get("NOMBRE"),
            "plant_name_normalized": normalize_name(properties.get("NOMBRE")),
            "central_type_source": properties.get("TIPO_CENTRAL"),
            "system_type_code": properties.get("TIPO_SISTEMA"),
            "department": properties.get("DEPARTAMENTO"),
            "province": properties.get("PROVINCIA"),
            "district": properties.get("DISTRITO"),
            "latitude": latitude,
            "longitude": longitude,
            "latitude_attribute": attr_lat,
            "longitude_attribute": attr_lon,
            "geometry_attribute_coordinate_delta_deg": delta,
            "installed_capacity_source_value": capacity_numeric,
            "installed_capacity_source_unit_label": "MW (ArcGIS alias; scale anomalies unresolved)",
            "installed_capacity_status": (
                "HOLD_SCALE_RECONCILIATION"
                if capacity_numeric is not None and capacity_numeric > 1000
                else "HOLD_SOURCE_VINTAGE_AND_FIELD_VALIDATION"
            ),
            "effective_capacity_source_value": properties.get("POT_EFEC"),
            "effective_capacity_unit_status": "UNVERIFIED",
            "flow_source_value": properties.get("CAUDAL_M3"),
            "flow_unit_status": "UNVERIFIED_TIME_BASIS",
            "gross_head_source_value": properties.get("SALTO"),
            "gross_head_unit_label": "m (source field alias; source values are text)",
            "put_into_operation_epoch_ms": epoch,
            "put_into_operation_date_utc": operating_date,
            "operating_status_code": properties.get("ESTADO"),
            "operating_status_definition": (
                "EN SERVICIO (ArcGIS coded-value domain); current validity unverified"
                if properties.get("ESTADO") == "ES" else "UNMAPPED_CODE"
            ),
            "source_vintage": "2014 (layer description; conflicts with PUEST_OPER dates up to 2025)",
            "identity_status": "UNVERIFIED",
            "current_operational_validity": "NOT_ESTABLISHED",
            "rights_status": "HOLD_FOR_REUSE_REVIEW",
            "source_file": source_file,
            "source_sha256": source_sha256,
        })
    return pd.DataFrame.from_records(records)


def build_static_multisource_silver(
    *,
    raw_dir: str | Path,
    acquisition_summary: str | Path,
    output_dir: str | Path,
    expected_files: int = 5,
) -> dict[str, Any]:
    raw_root = Path(raw_dir)
    summary_path = Path(acquisition_summary)
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    records = [
        record
        for result in summary.get("results", [])
        for record in result.get("records", [])
    ]
    if len(records) != expected_files:
        raise StaticSilverError(
            f"Expected {expected_files} acquisition records; found {len(records)}."
        )
    verified: dict[str, dict[str, Any]] = {}
    for record in records:
        path = raw_root / str(record["filename"])
        if not path.is_file():
            raise StaticSilverError(f"Acquired original is missing: {path}")
        actual = sha256_file(path)
        if actual != str(record["sha256"]).lower():
            raise StaticSilverError(f"SHA-256 mismatch for {path.name}")
        if path.stat().st_size != int(record["bytes"]):
            raise StaticSilverError(f"Byte-size mismatch for {path.name}")
        verified[str(record["source_id"])] = {"path": path, "record": record, "sha256": actual}

    cap_xlsx = verified["minem_capacity_2"]["path"]
    cap_csv = verified["minem_capacity_1"]["path"]
    directory_xlsx = verified["minem_company_directory_2"]["path"]
    directory_csv = verified["minem_company_directory_1"]["path"]
    osi_path = verified["osinergmin_hydro_plants_2014"]["path"]

    capacity_raw = pd.read_excel(cap_xlsx, dtype="string")
    capacity_raw.columns = [str(column).strip() for column in capacity_raw.columns]
    capacity_silver = build_capacity_silver(
        capacity_raw, source_file=cap_xlsx.name, source_sha256=verified["minem_capacity_2"]["sha256"]
    )
    csv_capacity = pd.read_csv(cap_csv, encoding="cp1252", sep=";", dtype="string")
    csv_capacity.columns = [str(column).strip() for column in csv_capacity.columns]
    capacity_csv_equals_xlsx = (
        len(csv_capacity) == len(capacity_raw)
        and list(csv_capacity.columns) == list(capacity_raw.columns)
        and all(
            csv_capacity[column].fillna("").astype(str).str.strip().equals(
                capacity_raw[column].fillna("").astype(str).str.strip()
            )
            for column in capacity_raw.columns
        )
    )

    directory_raw = pd.read_excel(directory_xlsx, dtype="string")
    directory_raw.columns = [str(column).strip() for column in directory_raw.columns]
    directory_silver = build_company_directory_silver(
        directory_raw,
        source_file=directory_xlsx.name,
        source_sha256=verified["minem_company_directory_2"]["sha256"],
    )
    directory_csv_widths = count_csv_record_widths(
        directory_csv, encoding="cp1252", delimiter=";"
    )

    osi_payload = json.loads(osi_path.read_text(encoding="utf-8"))
    osi_silver = build_osinergmin_silver(
        osi_payload, source_file=osi_path.name, source_sha256=verified["osinergmin_hydro_plants_2014"]["sha256"]
    )

    capacity_path = out / "silver_minem_installed_capacity.csv"
    directory_path = out / "silver_minem_company_directory_redacted.csv"
    osi_silver_path = out / "silver_osinergmin_hydro_inventory.csv"
    capacity_silver.to_csv(capacity_path, index=False)
    directory_silver.to_csv(directory_path, index=False)
    osi_silver.to_csv(osi_silver_path, index=False)

    capacity_hydro = capacity_silver.loc[capacity_silver["is_hydraulic_source_label"]].copy()
    exact = capacity_hydro.merge(
        osi_silver[["source_feature_id", "company_name_source", "plant_name_source",
                    "plant_name_normalized", "latitude", "longitude", "source_sha256"]],
        on="plant_name_normalized", how="inner", suffixes=("_minem", "_osinergmin")
    )
    crosswalk_columns = [
        "minem_company_name", "minem_plant_name", "osinergmin_company_name",
        "osinergmin_plant_name", "osinergmin_feature_id", "match_method",
        "validation_status", "rejection_note", "source_sha256_minem",
        "source_sha256_osinergmin",
    ]
    crosswalk = pd.DataFrame(columns=crosswalk_columns)
    if not exact.empty:
        crosswalk = pd.DataFrame({
            "minem_company_name": exact["company_name_source_minem"],
            "minem_plant_name": exact["plant_name_source_minem"],
            "osinergmin_company_name": exact["company_name_source_osinergmin"],
            "osinergmin_plant_name": exact["plant_name_source_osinergmin"],
            "osinergmin_feature_id": exact["source_feature_id"],
            "match_method": "EXACT_NORMALIZED_PLANT_NAME_ONLY",
            "validation_status": "CANDIDATE",
            "rejection_note": "Exact normalized name is candidate evidence only; no COES ID, legal operator or hydrographic proof.",
            "source_sha256_minem": exact["source_sha256_minem"],
            "source_sha256_osinergmin": exact["source_sha256_osinergmin"],
        })
    crosswalk_path = out / "crosswalk_minem_osinergmin_candidates.csv"
    crosswalk.to_csv(crosswalk_path, index=False)

    cap_values = pd.to_numeric(osi_silver["installed_capacity_source_value"], errors="coerce")
    dates = pd.to_datetime(osi_silver["put_into_operation_date_utc"], errors="coerce")
    widths = directory_csv_widths["record_width_counts"]
    width_anomalies = sum(
        count for width, count in widths.items()
        if int(width) != int(directory_csv_widths["header_width"])
    )
    quality = {
        "status": "SILVER_BUILT_WITH_EXPLICIT_SEMANTIC_HOLDS",
        "bronze_acquisition_overall_status": summary.get("overall_status"),
        "raw_files_verified": len(verified),
        "raw_file_checksums_verified": True,
        "datasets": {
            "minem_installed_capacity": {
                "rows": int(len(capacity_silver)),
                "hydraulic_rows": int(capacity_silver["is_hydraulic_source_label"].sum()),
                "hydraulic_interconnected": int((capacity_silver["is_hydraulic_source_label"] & capacity_silver["system_type_normalized"].eq("INTERCONECTADO")).sum()),
                "hydraulic_isolated": int((capacity_silver["is_hydraulic_source_label"] & capacity_silver["system_type_normalized"].eq("AISLADO")).sum()),
                "csv_xlsx_content_equal_after_trim": bool(capacity_csv_equals_xlsx),
                "capacity_unit": "UNVERIFIED",
                "validity_period": "NOT_PROVIDED",
                "scientific_status": "HOLD"
            },
            "minem_company_directory": {
                "rows": int(len(directory_silver)),
                "unique_normalized_names": int(directory_silver["company_name_normalized"].nunique()),
                "missing_document_numbers": int(directory_silver["company_document_number"].isna().sum()),
                "duplicate_document_id_rows": int(directory_silver["duplicate_document_id"].sum()),
                "source_categories": {str(k): int(v) for k, v in directory_silver["source_category"].value_counts(dropna=False).items()},
                "csv_header_width": directory_csv_widths["header_width"],
                "csv_malformed_records": int(width_anomalies),
                "contact_fields_in_silver": False,
                "role": "CONTEXT_ONLY_NOT_GENERATOR_REGISTER",
                "scientific_status": "HOLD"
            },
            "osinergmin_hydro_inventory_2014": {
                "features": int(len(osi_silver)),
                "sein_features": int(osi_silver["system_type_code"].eq("I").sum()),
                "isolated_features": int(osi_silver["system_type_code"].eq("A").sum()),
                "missing_installed_capacity": int(cap_values.isna().sum()),
                "installed_capacity_max_source_value": float(cap_values.max()),
                "installed_capacity_values_gt_1000": int((cap_values > 1000).sum()),
                "missing_effective_capacity": int(osi_silver["effective_capacity_source_value"].isna().sum()),
                "missing_flow": int(osi_silver["flow_source_value"].isna().sum()),
                "put_into_operation_date_min": dates.min().date().isoformat() if dates.notna().any() else None,
                "put_into_operation_date_max": dates.max().date().isoformat() if dates.notna().any() else None,
                "coordinate_mismatches_over_1e_6_deg": int((pd.to_numeric(osi_silver["geometry_attribute_coordinate_delta_deg"], errors="coerce") > 1e-6).sum()),
                "source_vintage": "2014",
                "rights_status": "HOLD_FOR_REUSE_REVIEW",
                "scientific_status": "HOLD"
            }
        },
        "crosswalk": {
            "exact_normalized_name_pairs": int(len(crosswalk)),
            "verified_pairs": 0,
            "status": "NO_VERIFIED_LINKS"
        },
        "gold": {"status": "HOLD", "reason": "No COES daily target/availability and no verified plant cohort."},
        "training_authorized": False
    }
    quality_path = out / "quality_report.json"
    quality_path.write_text(json.dumps(quality, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    output_files = []
    for path in sorted(out.iterdir()):
        if path.is_file() and path.name != "silver_manifest.json":
            output_files.append({"file": path.name, "bytes": path.stat().st_size, "sha256": sha256_file(path)})
    manifest = {
        "generated_at_utc": pd.Timestamp.now(tz="UTC").isoformat(),
        "source_acquisition_summary": summary_path.name,
        "raw_files_verified": len(verified),
        "input_sha256_by_source_id": {
            source_id: item["sha256"]
            for source_id, item in sorted(verified.items())
        },
        "output_files": output_files,
        "training_authorized": False
    }
    (out / "silver_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return quality
