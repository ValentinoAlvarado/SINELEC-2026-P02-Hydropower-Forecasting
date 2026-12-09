"""Audit populated metadata and exact point/equipment links in COES H1-H96 JSON.

The profiler preserves raw JSON files, does not assign interval dates, does not infer
engineering units or measurement statistics, and does not authorize target building.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterable

import pandas as pd

DATE_FIELDS = (
    "Medifecha",
    "FechaFila",
    "DatePeriodo",
    "FechaPrimerEnvio",
    "FechaUltimoEnvio",
    "EnvioFechaPeriodoAct",
    "EnvioFechaPeriodoAnt",
    "IniRemision",
    "FinRemision",
    "IniPeriodo",
    "Hophorini",
    "Hophorfin",
)
NUMERIC_CODE_FIELDS = (
    "Ptomedicodi",
    "Equicodi",
    "Equipadre",
    "Equipadreactual",
    "Emprcodi",
    "Fenergcodi",
    "Tgenercodi",
    "Tipoinfocodi",
    "TptoMediCodi",
    "Famcodi",
    "Grupocodi",
    "Tipogrupocodi",
)
TEXT_IDENTITY_FIELDS = (
    "Central",
    "Equinomb",
    "Equiabrev",
    "Emprabrev",
    "Emprnomb",
    "Fenergnomb",
    "Tgenernomb",
    "Tipoinfocodidesc",
    "Ptomedielenomb",
    "Gruponomb",
    "PtoMediBarraNomb",
)
H_FIELDS = tuple(f"H{i}" for i in range(1, 97))
DEFAULT_INPUT_DIR = Path("data/raw/coes/wa_mediciones_medidores_generacion")
DEFAULT_CATALOG = Path("data/raw/coes/measurement_points/coes_measurement_points.json")
DEFAULT_CENTRAL_BRIDGE = Path(
    "data/processed/coes_series_static_bridge_2018_2026/"
    "P02_COES_series_central_static_bridge.csv"
)
DEFAULT_UNIT_BRIDGE = Path(
    "data/processed/coes_series_static_bridge_2018_2026/"
    "P02_COES_series_unit_static_bridge.csv"
)
DEFAULT_OUTPUT = Path("data/interim/coes/wa_mediciones_profile")
CENTRAL_ATTACHED = "ATTACHED_CENTRAL_STATIC_CANDIDATE_UNIT_AND_METER_UNVERIFIED"
UNIT_ATTACHED = "ATTACHED_UNIT_STATIC_CANDIDATE_POINT_AND_METER_UNVERIFIED"


def _folded(row: dict[str, Any]) -> dict[str, Any]:
    return {str(key).casefold(): value for key, value in row.items()}


def _get(row: dict[str, Any], name: str) -> Any:
    return _folded(row).get(name.casefold())


def _is_blank(value: Any) -> bool:
    return value is None or str(value).strip().casefold() in {
        "", "none", "null", "nan", "n/a", "na"
    }


def _is_default_zero(value: Any) -> bool:
    if _is_blank(value):
        return True
    try:
        parsed = float(str(value).strip().replace(",", "."))
    except (TypeError, ValueError):
        return False
    return parsed == 0.0


def _is_sentinel_date(value: Any) -> bool:
    if _is_blank(value):
        return True
    raw = str(value).strip()
    return raw.startswith(("0001-01-01", "0001-01-01T00:00:00"))


def _parse_date(value: Any) -> bool:
    if _is_sentinel_date(value):
        return False
    try:
        stamp = pd.Timestamp(value)
    except (TypeError, ValueError, OverflowError):
        return False
    return not pd.isna(stamp)


def _as_positive_int(value: Any, field: str) -> int | None:
    if _is_default_zero(value):
        return None
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Non-integer {field}: {value!r}") from exc
    if parsed <= 0:
        return None
    return parsed


def _finite_number(value: Any) -> float | None:
    if _is_blank(value):
        return None
    try:
        number = float(str(value).strip().replace(",", "."))
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _read_json(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if not path.is_file():
        raise FileNotFoundError(f"Missing COES waMediciones RAW JSON: {path}")
    raw = path.read_bytes()
    try:
        payload = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{path.name}: invalid JSON: {exc}") from exc
    if not isinstance(payload, list):
        raise ValueError(f"{path.name}: expected a JSON array")
    rows = [row for row in payload if isinstance(row, dict) and "$ref" not in row]
    if len(rows) != len([row for row in payload if isinstance(row, dict) and "$ref" not in row]):
        raise ValueError(f"{path.name}: invalid row type")
    digest = hashlib.sha256(raw).hexdigest().upper()
    return rows, {
        "path": str(path.resolve()),
        "file_name": path.name,
        "bytes": len(raw),
        "sha256": digest,
        "array_items": len(payload),
        "records": len(rows),
    }


def _read_catalog(path: Path | None) -> tuple[dict[int, dict[str, Any]], dict[str, Any]]:
    if path is None:
        return {}, {"status": "NOT_PROVIDED"}
    if not path.is_file():
        raise FileNotFoundError(f"Missing point catalogue: {path}")
    raw = path.read_bytes()
    payload = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(payload, list):
        raise ValueError("Point catalogue must be a JSON array.")
    catalog: dict[int, dict[str, Any]] = {}
    duplicate_ids: list[int] = []
    for index, row in enumerate(payload):
        if not isinstance(row, dict) or "$ref" in row:
            continue
        point_id = _as_positive_int(_get(row, "Ptomedicodi"), "catalog.Ptomedicodi")
        equipment_id = _as_positive_int(_get(row, "Equicodi"), "catalog.Equicodi")
        if point_id is None or equipment_id is None:
            continue
        if point_id in catalog:
            duplicate_ids.append(point_id)
        catalog[point_id] = {
            "ptomedicodi": point_id,
            "equicodi": equipment_id,
            "point_name": str(_get(row, "Ptomedielenomb") or "").strip(),
            "point_description": str(_get(row, "Ptomedidesc") or "").strip(),
            "lastdate": str(_get(row, "Lastdate") or "").strip(),
            "catalog_row": index,
        }
    if duplicate_ids:
        raise ValueError(
            f"Point catalogue has duplicate Ptomedicodi: {sorted(set(duplicate_ids))[:20]}"
        )
    return catalog, {
        "status": "LOADED",
        "path": str(path.resolve()),
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest().upper(),
        "records": len(catalog),
        "unique_ptomedicodi": len(catalog),
        "unique_equicodi": len({row['equicodi'] for row in catalog.values()}),
    }


def _read_bridge_ids(
    central_bridge_path: Path | None, unit_bridge_path: Path | None
) -> tuple[set[int], dict[int, int], dict[str, Any]]:
    central_ids: set[int] = set()
    unit_parent_by_id: dict[int, int] = {}
    audit: dict[str, Any] = {}
    if central_bridge_path is not None:
        if not central_bridge_path.is_file():
            raise FileNotFoundError(f"Missing central bridge: {central_bridge_path}")
        frame = pd.read_csv(central_bridge_path, dtype=str, keep_default_na=False)
        required = {
            "static_bridge_status", "candidate_central_element_id",
        }
        missing = sorted(required - set(frame.columns))
        if missing:
            raise ValueError(f"Central bridge missing columns: {missing}")
        attached = frame.loc[
            frame["static_bridge_status"].eq(CENTRAL_ATTACHED)
        ]
        central_ids = {
            value for raw in attached["candidate_central_element_id"]
            if (value := _as_positive_int(raw, "central_bridge.candidate_central_element_id"))
            is not None
        }
        audit["central_bridge"] = {
            "path": str(central_bridge_path.resolve()),
            "attached_rows": len(attached),
            "unique_central_ids": len(central_ids),
        }
    if unit_bridge_path is not None:
        if not unit_bridge_path.is_file():
            raise FileNotFoundError(f"Missing unit bridge: {unit_bridge_path}")
        frame = pd.read_csv(unit_bridge_path, dtype=str, keep_default_na=False)
        required = {
            "unit_static_bridge_status", "candidate_central_element_id",
            "candidate_unit_element_id", "candidate_unit_ficha_id",
        }
        missing = sorted(required - set(frame.columns))
        if missing:
            raise ValueError(f"Unit bridge missing columns: {missing}")
        attached = frame.loc[
            frame["unit_static_bridge_status"].eq(UNIT_ATTACHED)
        ]
        for row in attached.to_dict("records"):
            unit_id = _as_positive_int(
                row["candidate_unit_element_id"], "unit_bridge.candidate_unit_element_id"
            )
            parent_id = _as_positive_int(
                row["candidate_central_element_id"], "unit_bridge.candidate_central_element_id"
            )
            ficha_id = _as_positive_int(
                row["candidate_unit_ficha_id"], "unit_bridge.candidate_unit_ficha_id"
            )
            if unit_id is None or parent_id is None or ficha_id != 32:
                raise ValueError(
                    "Attached unit bridge row must have positive unit/central IDs and ficha 32."
                )
            if unit_id in unit_parent_by_id and unit_parent_by_id[unit_id] != parent_id:
                raise ValueError(f"Unit {unit_id} has conflicting parent centrals in bridge.")
            unit_parent_by_id[unit_id] = parent_id
        audit["unit_bridge"] = {
            "path": str(unit_bridge_path.resolve()),
            "attached_rows": len(attached),
            "unique_unit_ids": len(unit_parent_by_id),
        }
    return central_ids, unit_parent_by_id, audit


def _field_coverage(rows: list[dict[str, Any]], name: str, *, kind: str) -> dict[str, Any]:
    values = [_get(row, name) for row in rows]
    present = sum(not _is_blank(value) for value in values)
    if kind == "code":
        informative = sum(not _is_default_zero(value) for value in values)
    elif kind == "date":
        informative = sum(_parse_date(value) for value in values)
    elif kind == "text":
        informative = sum(not _is_blank(value) for value in values)
    else:
        informative = present
    unique = sorted({
        str(value).strip() for value in values
        if not _is_blank(value) and not _is_default_zero(value)
    })
    return {
        "field": name,
        "rows": len(rows),
        "present": present,
        "informative": informative,
        "blank_or_default": len(rows) - informative,
        "informative_pct": round(100.0 * informative / len(rows), 2) if rows else 0.0,
        "unique_informative_values": len(unique),
        "sample_values": " | ".join(unique[:8]),
    }


def _row_interval_counts(row: dict[str, Any]) -> dict[str, int]:
    values = [_get(row, field) for field in H_FIELDS]
    parsed = [_finite_number(value) for value in values]
    numeric = [value for value in parsed if value is not None]
    return {
        "h_present": sum(not _is_blank(value) for value in values),
        "h_numeric": len(numeric),
        "h_missing": sum(_is_blank(value) for value in values),
        "h_non_numeric": sum(
            not _is_blank(raw) and parsed_value is None
            for raw, parsed_value in zip(values, parsed, strict=True)
        ),
        "h_zero": sum(value == 0.0 for value in numeric),
        "h_negative": sum(value < 0.0 for value in numeric),
    }


def profile_wa_mediciones_files(
    raw_paths: Iterable[str | Path],
    *,
    catalog_path: str | Path | None = DEFAULT_CATALOG,
    central_bridge_path: str | Path | None = DEFAULT_CENTRAL_BRIDGE,
    unit_bridge_path: str | Path | None = DEFAULT_UNIT_BRIDGE,
    output_dir: str | Path = DEFAULT_OUTPUT,
) -> dict[str, Any]:
    paths = sorted({Path(path).expanduser().resolve() for path in raw_paths})
    if not paths:
        raise ValueError("No COES waMediciones RAW JSON files were supplied.")
    catalog, catalog_audit = _read_catalog(
        Path(catalog_path).expanduser().resolve() if catalog_path else None
    )
    central_ids, unit_parent_by_id, bridge_audit = _read_bridge_ids(
        Path(central_bridge_path).expanduser().resolve() if central_bridge_path else None,
        Path(unit_bridge_path).expanduser().resolve() if unit_bridge_path else None,
    )
    summaries: list[dict[str, Any]] = []
    field_rows: list[dict[str, Any]] = []
    point_rows: list[dict[str, Any]] = []
    source_files: list[dict[str, Any]] = []
    aggregate_counts: Counter[str] = Counter()
    aggregate_types: dict[str, Counter[str]] = defaultdict(Counter)

    for path in paths:
        rows, source_audit = _read_json(path)
        if not rows:
            raise ValueError(f"{path.name}: source JSON has no measurement records.")
        source_files.append(source_audit)
        coverage = []
        for name in NUMERIC_CODE_FIELDS:
            coverage.append(_field_coverage(rows, name, kind="code"))
        for name in TEXT_IDENTITY_FIELDS:
            coverage.append(_field_coverage(rows, name, kind="text"))
        for name in DATE_FIELDS:
            coverage.append(_field_coverage(rows, name, kind="date"))
        for item in coverage:
            field_rows.append({"source_file": path.name, **item})

        interval_by_row = [_row_interval_counts(row) for row in rows]
        interval_totals = {
            key: sum(item[key] for item in interval_by_row)
            for key in interval_by_row[0]
        }
        unique_points = sorted({
            point for raw in (_get(row, "Ptomedicodi") for row in rows)
            if (point := _as_positive_int(raw, "record.Ptomedicodi")) is not None
        })
        point_catalog_hits = sorted(set(unique_points) & set(catalog))
        matched_central_records = 0
        matched_unit_records = 0
        matched_unit_parent_records = 0
        matched_unit_bad_parent_records = 0
        distinct_measurement_labels = Counter()
        for row in rows:
            for field in ("Tipoinfocodidesc", "Fenergnomb", "Tgenernomb", "Mediestado"):
                value = str(_get(row, field) or "").strip()
                if value:
                    aggregate_types[f"{path.name}:{field}"][value] += 1
            label = str(_get(row, "Tipoinfocodidesc") or "").strip().upper()
            if label:
                distinct_measurement_labels[label] += 1
            point_id = _as_positive_int(_get(row, "Ptomedicodi"), "record.Ptomedicodi")
            equipment_id = _as_positive_int(_get(row, "Equicodi"), "record.Equicodi")
            parent_id = _as_positive_int(_get(row, "Equipadre"), "record.Equipadre")
            if equipment_id in central_ids if equipment_id is not None else False:
                matched_central_records += 1
            if equipment_id in unit_parent_by_id if equipment_id is not None else False:
                matched_unit_records += 1
                expected_parent = unit_parent_by_id[equipment_id]
                if parent_id == expected_parent:
                    matched_unit_parent_records += 1
                else:
                    matched_unit_bad_parent_records += 1

            # One row per distinct source row signature; raw row values are never edited.
            if point_id is not None:
                catalog_row = catalog.get(point_id)
                point_rows.append({
                    "source_file": path.name,
                    "ptomedicodi": point_id,
                    "tipoinfocodidesc": str(_get(row, "Tipoinfocodidesc") or "").strip(),
                    "equicodi_source": _get(row, "Equicodi"),
                    "equipadre_source": _get(row, "Equipadre"),
                    "central_source": str(_get(row, "Central") or "").strip(),
                    "equinomb_source": str(_get(row, "Equinomb") or "").strip(),
                    "emprcodi_source": _get(row, "Emprcodi"),
                    "emprnomb_source": str(_get(row, "Emprnomb") or "").strip(),
                    "fenergnomb_source": str(_get(row, "Fenergnomb") or "").strip(),
                    "tgenernomb_source": str(_get(row, "Tgenernomb") or "").strip(),
                    "medifecha_source": str(_get(row, "Medifecha") or "").strip(),
                    "fechafila_source": str(_get(row, "FechaFila") or "").strip(),
                    "dateperiodo_source": str(_get(row, "DatePeriodo") or "").strip(),
                    "envio_fecha_periodo_act_source": str(_get(row, "EnvioFechaPeriodoAct") or "").strip(),
                    "catalog_exact_ptomedicodi_match": catalog_row is not None,
                    "catalog_equicodi": catalog_row["equicodi"] if catalog_row else "",
                    "catalog_point_name": catalog_row["point_name"] if catalog_row else "",
                    "catalog_point_description": catalog_row["point_description"] if catalog_row else "",
                    "exact_bridge_equicodi_central_match": equipment_id in central_ids if equipment_id is not None else False,
                    "exact_bridge_equicodi_unit_match": equipment_id in unit_parent_by_id if equipment_id is not None else False,
                    "unit_parent_matches_static_bridge": (
                        equipment_id in unit_parent_by_id and
                        parent_id == unit_parent_by_id[equipment_id]
                    ) if equipment_id is not None else False,
                })
        point_field = "POTENCIA ACTIVA GEN"
        active_records = sum(
            str(_get(row, "Tipoinfocodidesc") or "").strip().upper() == point_field
            for row in rows
        )
        reactive_records = sum(
            "REACT" in str(_get(row, "Tipoinfocodidesc") or "").strip().upper()
            for row in rows
        )
        summary = {
            "source_file": path.name,
            "raw_sha256": source_audit["sha256"],
            "record_count": len(rows),
            "unique_ptomedicodi": len(unique_points),
            "unique_point_catalog_exact_matches": len(point_catalog_hits),
            "point_catalog_exact_match_ids": ";".join(map(str, point_catalog_hits)),
            "active_power_record_count": active_records,
            "reactive_power_record_count": reactive_records,
            "measurement_label_counts": json.dumps(
                distinct_measurement_labels, ensure_ascii=False, sort_keys=True
            ),
            **interval_totals,
            "rows_with_equicodi_central_match": matched_central_records,
            "rows_with_equicodi_unit_match": matched_unit_records,
            "rows_with_unit_parent_match": matched_unit_parent_records,
            "rows_with_unit_parent_mismatch": matched_unit_bad_parent_records,
            "all_96_h_numeric_rows": sum(item["h_numeric"] == 96 for item in interval_by_row),
        }
        summaries.append(summary)
        for key, value in summary.items():
            if isinstance(value, (int, float)):
                aggregate_counts[key] += value

    output = Path(output_dir).expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    summary_path = output / "P02_COES_waMediciones_file_profile.csv"
    fields_path = output / "P02_COES_waMediciones_metadata_coverage.csv"
    points_path = output / "P02_COES_waMediciones_point_reconciliation.csv"
    pd.DataFrame(summaries).to_csv(summary_path, index=False, encoding="utf-8-sig")
    pd.DataFrame(field_rows).to_csv(fields_path, index=False, encoding="utf-8-sig")
    pd.DataFrame(point_rows).to_csv(points_path, index=False, encoding="utf-8-sig")

    total_records = sum(row["record_count"] for row in summaries)
    total_active = sum(row["active_power_record_count"] for row in summaries)
    total_reactive = sum(row["reactive_power_record_count"] for row in summaries)
    all_points = set()
    for row in point_rows:
        all_points.add(int(row["ptomedicodi"]))
    catalog_intersection = sorted(all_points & set(catalog))
    unit_match_count = sum(row["rows_with_equicodi_unit_match"] for row in summaries)
    central_match_count = sum(row["rows_with_equicodi_central_match"] for row in summaries)

    manifest = {
        "dataset_id": "P02_COES_WAMEDICIONES_METADATA_PROFILE",
        "status": "PROFILED_REQUIRES_SEMANTIC_AND_IDENTITY_REVIEW",
        "sources": source_files,
        "source_file_profiles": summaries,
        "records_total": total_records,
        "active_power_records_total": total_active,
        "reactive_power_records_total": total_reactive,
        "distinct_ptomedicodi_total": len(all_points),
        "point_catalog_exact_intersection_count": len(catalog_intersection),
        "point_catalog_exact_intersection_ids": catalog_intersection,
        "rows_with_equicodi_central_match": central_match_count,
        "rows_with_equicodi_unit_match": unit_match_count,
        "point_catalog": catalog_audit,
        "bridge_audit": bridge_audit,
        "metadata_coverage_output": str(fields_path),
        "point_reconciliation_output": str(points_path),
        "file_profile_output": str(summary_path),
        "metadata_values_are_informative_not_just_present": True,
        "h1_h96_timestamp_mapping_verified": False,
        "engineering_unit_verified": False,
        "interval_statistic_verified": False,
        "measurement_boundary_verified": False,
        "target_availability_verified": False,
        "daily_energy_derived": False,
        "gold_authorized": False,
        "training_authorized": False,
        "interpretation": (
            "A schema field is considered informative only when its value is populated "
            "and not a default zero/sentinel. Exact catalogue and equipment matches are "
            "reported, but they do not establish measurement boundary, H1-H96 semantics, "
            "or historical temporal-series identity."
        ),
        "limitations": [
            "No date is inferred from the requested fechaInicio year.",
            "H1-H96 values are profiled only; no units or interval statistic are assigned.",
            "No Ptomedicodi or Equicodi name-based/fuzzy matching is performed.",
            "No daily energy, Gold table or training dataset is generated.",
        ],
        "outputs": {
            summary_path.name: {"rows": len(summaries), "path": str(summary_path)},
            fields_path.name: {"rows": len(field_rows), "path": str(fields_path)},
            points_path.name: {"rows": len(point_rows), "path": str(points_path)},
        },
    }
    manifest_path = output / "P02_COES_waMediciones_metadata_profile_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    report_lines = [
        "# P02 — COES waMediciones H1–H96 metadata profile",
        "",
        f"**RAW records:** {total_records}",
        f"**Active power records:** {total_active}",
        f"**Reactive power records:** {total_reactive}",
        f"**Distinct Ptomedicodi:** {len(all_points)}",
        f"**Exact point-catalogue ID intersection:** {len(catalog_intersection)}",
        f"**Rows with exact central Equicodi match:** {central_match_count}",
        f"**Rows with exact unit Equicodi match:** {unit_match_count}",
        "",
        "## Field completeness",
        "",
        "| Source file | Field | Informative | Rows | Coverage |",
        "|---|---|---:|---:|---:|",
    ]
    report_lines.extend(
        f"| {row['source_file']} | {row['field']} | {row['informative']} | "
        f"{row['rows']} | {row['informative_pct']:.2f}% |"
        for row in field_rows
    )
    report_lines.extend([
        "",
        "## Interpretation",
        "",
        "This report distinguishes schema presence from populated values. Default zero",
        "codes and year-0001 date sentinels are not treated as identity or timestamps.",
        "The report does not establish H1–H96 units, statistic, calendar mapping, meter",
        "boundary or availability time. Gold and training remain HOLD.",
    ])
    report_path = output / "P02_COES_waMediciones_metadata_profile_report.md"
    report_path.write_text("\n".join(report_lines) + "\n", encoding="utf-8")
    manifest["outputs"][report_path.name] = {
        "rows": len(report_lines),
        "path": str(report_path),
    }
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    return {
        **manifest,
        "output_dir": str(output),
        "manifest_path": str(manifest_path),
        "report_path": str(report_path),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        action="append",
        type=Path,
        default=None,
        help="RAW JSON path; repeat this flag for multiple files.",
    )
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=DEFAULT_INPUT_DIR,
    )
    parser.add_argument(
        "--pattern",
        default="medidores_generacion_*.json",
    )
    parser.add_argument(
        "--point-catalog",
        type=Path,
        default=DEFAULT_CATALOG,
    )
    parser.add_argument("--no-point-catalog", action="store_true")
    parser.add_argument("--central-bridge", type=Path, default=DEFAULT_CENTRAL_BRIDGE)
    parser.add_argument("--unit-bridge", type=Path, default=DEFAULT_UNIT_BRIDGE)
    parser.add_argument("--no-static-bridges", action="store_true")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    paths = args.input if args.input else sorted(args.input_dir.glob(args.pattern))
    result = profile_wa_mediciones_files(
        paths,
        catalog_path=None if args.no_point_catalog else args.point_catalog,
        central_bridge_path=None if args.no_static_bridges else args.central_bridge,
        unit_bridge_path=None if args.no_static_bridges else args.unit_bridge,
        output_dir=args.output_dir,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
