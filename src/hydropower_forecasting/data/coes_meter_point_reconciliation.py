"""Reconcile COES point-catalogue candidates against SICOES profile point values.

Exact equality between two independently sourced point candidates is corroborating
evidence only. It does not establish historical validity or electrical metering
boundary, and it never authorizes Gold or training.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

CATALOGUE_REQUIRED = {
    "source_series_id",
    "source_series_label_candidate",
    "candidate_central_element_id",
    "candidate_unit_element_id",
    "candidate_equicodi_from_unit_bridge",
    "unit_ptomedicodi_candidate",
    "unit_point_catalog_status",
    "series_to_ptomedicodi_link_status",
}
SICOES_REQUIRED = {
    "source_series_id",
    "source_series_label_candidate",
    "sicoes_measurement_point_source_value",
    "candidate_status",
}
CATALOGUE_MATCH_STATUS = "CANDIDATE_UNIT_POINT_EQUICODI_MATCH_BOUNDARY_UNVERIFIED"
SICOES_MATCH_STATUS = "MATCHED_EXACT_TRIPLE_CANDIDATE_POINT_UNVERIFIED"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_csv(path: str | Path, required: set[str], label: str) -> list[dict[str, str]]:
    source = Path(path).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"Missing {label}: {source}")
    with source.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        headers = set(reader.fieldnames or [])
        missing = sorted(required - headers)
        if missing:
            raise ValueError(f"{label} is missing columns: {missing}")
        rows = list(reader)
    ids = [str(row.get("source_series_id") or "").strip() for row in rows]
    if any(not value for value in ids):
        raise ValueError(f"{label} contains an empty source_series_id.")
    duplicates = sorted(value for value, count in Counter(ids).items() if count > 1)
    if duplicates:
        raise ValueError(f"{label} contains duplicate source_series_id values: {duplicates[:10]}")
    return rows


def _positive_integer(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    if not re.fullmatch(r"\d+", text):
        return None
    number = int(text)
    return str(number) if number > 0 else None


def reconcile_point_candidates(
    catalogue_candidates_path: str | Path,
    sicoes_candidates_path: str | Path,
    output_dir: str | Path,
) -> dict[str, Any]:
    """Compare unit-ficha→Equicodi→Ptomedicodi candidates with exact SICOES tuple candidates."""
    catalogue_path = Path(catalogue_candidates_path).expanduser().resolve()
    sicoes_path = Path(sicoes_candidates_path).expanduser().resolve()
    output = Path(output_dir).expanduser().resolve()
    catalogue_rows = _read_csv(catalogue_path, CATALOGUE_REQUIRED, "COES catalogue point candidates")
    sicoes_rows = _read_csv(sicoes_path, SICOES_REQUIRED, "SICOES exact-triple point candidates")
    catalogue_by_id = {row["source_series_id"].strip(): row for row in catalogue_rows}
    sicoes_by_id = {row["source_series_id"].strip(): row for row in sicoes_rows}

    records: list[dict[str, Any]] = []
    for series_id in sorted(set(catalogue_by_id) | set(sicoes_by_id)):
        cat = catalogue_by_id.get(series_id, {})
        sic = sicoes_by_id.get(series_id, {})
        catalogue_point = _positive_integer(cat.get("unit_ptomedicodi_candidate"))
        sicoes_point = _positive_integer(sic.get("sicoes_measurement_point_source_value"))
        catalogue_status = str(cat.get("series_to_ptomedicodi_link_status") or "MISSING").strip()
        sicoes_status = str(sic.get("candidate_status") or "MISSING").strip()

        if not cat:
            status = "HOLD_NO_CATALOGUE_UNIT_BRIDGE_ROW"
            reason = "No unit-ficha to point-catalogue candidate row exists for this source series."
        elif catalogue_status != CATALOGUE_MATCH_STATUS or catalogue_point is None:
            status = "HOLD_NO_UNIQUE_CATALOGUE_PTOMEDICODI_CANDIDATE"
            reason = "The unit Equicodi does not resolve to exactly one Ptomedicodi in the current catalogue."
        elif not sic:
            status = "HOLD_NO_SICOES_EXACT_TRIPLE_CANDIDATE"
            reason = "No SICOES company/central/unit exact-triple candidate exists for this series."
        elif sicoes_status != SICOES_MATCH_STATUS or sicoes_point is None:
            status = "HOLD_SICOES_EXACT_TRIPLE_NOT_UNIQUE_OR_INVALID"
            reason = f"SICOES candidate status is {sicoes_status}; no unique positive point code is admitted."
        elif catalogue_point != sicoes_point:
            status = "HOLD_SICOES_POINT_DISAGREES_WITH_CATALOGUE_PTOMEDICODI"
            reason = "The SICOES source point value differs from the Ptomedicodi linked to the unit Equicodi."
        else:
            status = "CANDIDATE_POINT_ID_AGREEMENT_BOUNDARY_AND_VALIDITY_UNVERIFIED"
            reason = (
                "SICOES exact company/central/unit candidate has the same numeric point code as "
                "the catalogue Ptomedicodi reached through the unit Equicodi."
            )

        records.append({
            "source_series_id": series_id,
            "source_series_label_candidate": (
                cat.get("source_series_label_candidate")
                or sic.get("source_series_label_candidate")
                or ""
            ),
            "candidate_central_element_id": cat.get("candidate_central_element_id", ""),
            "candidate_unit_element_id": cat.get("candidate_unit_element_id", ""),
            "candidate_equicodi": cat.get("candidate_equicodi_from_unit_bridge", ""),
            "catalogue_ptomedicodi_candidate": catalogue_point or "",
            "catalogue_point_name_candidate": cat.get("catalog_point_name", ""),
            "catalogue_link_status": catalogue_status,
            "sicoes_point_source_value": sicoes_point or "",
            "sicoes_candidate_status": sicoes_status,
            "comparison_status": status,
            "comparison_reason": reason,
            "physical_meter_identity_verified": False,
            "measurement_boundary_verified": False,
            "historical_validity_verified": False,
            "gold_authorized": False,
            "training_authorized": False,
        })

    point_use_counts = Counter(
        row["catalogue_ptomedicodi_candidate"]
        for row in records
        if row["comparison_status"] == "CANDIDATE_POINT_ID_AGREEMENT_BOUNDARY_AND_VALIDITY_UNVERIFIED"
    )
    reused_points = sorted(point for point, count in point_use_counts.items() if count > 1)
    for row in records:
        point = row["catalogue_ptomedicodi_candidate"]
        if (
            point in reused_points
            and row["comparison_status"] == "CANDIDATE_POINT_ID_AGREEMENT_BOUNDARY_AND_VALIDITY_UNVERIFIED"
        ):
            row["comparison_status"] = "HOLD_PTOMEDICODI_REUSED_ACROSS_MULTIPLE_SOURCE_SERIES"
            row["comparison_reason"] = (
                "Both sources agree on this point code, but it is assigned to multiple source series; "
                "resolve possible shared boundary, duplicate channel or overlapping series before promotion."
            )

    output.mkdir(parents=True, exist_ok=True)
    output_path = output / "P02_COES_catalogue_vs_sicoes_point_reconciliation.csv"
    fields = list(records[0]) if records else sorted(
        CATALOGUE_REQUIRED | SICOES_REQUIRED
    )
    with output_path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(records)

    counts = {
        str(status): int(count)
        for status, count in Counter(row["comparison_status"] for row in records).items()
    }
    input_fingerprints = {
        "catalogue_point_candidates": {
            "path": str(catalogue_path),
            "bytes": catalogue_path.stat().st_size,
            "sha256": sha256_file(catalogue_path),
        },
        "sicoes_exact_triple_candidates": {
            "path": str(sicoes_path),
            "bytes": sicoes_path.stat().st_size,
            "sha256": sha256_file(sicoes_path),
        },
    }
    manifest = {
        "dataset_id": "P02_COES_CATALOGUE_SICOES_POINT_CANDIDATE_RECONCILIATION",
        "status": "CANDIDATE_RECONCILIATION_ONLY",
        "source_series_rows": len(records),
        "catalogue_input_series": len(catalogue_rows),
        "sicoes_input_series": len(sicoes_rows),
        "status_counts": counts,
        "matched_point_ids_reused_across_series": reused_points,
        "point_identity_corroborated_candidates": counts.get(
            "CANDIDATE_POINT_ID_AGREEMENT_BOUNDARY_AND_VALIDITY_UNVERIFIED", 0
        ),
        "physical_meter_identity_verified": False,
        "measurement_boundary_verified": False,
        "historical_validity_verified": False,
        "target_available_at_verified": False,
        "gold_authorized": False,
        "training_authorized": False,
        "matching_policy": (
            "EXACT_SOURCE_SERIES_ID_JOIN; EXACT_POSITIVE_INTEGER_EQUALITY BETWEEN "
            "SICOES_POINT_SOURCE_VALUE AND CATALOGUE_PTOMEDICODI_CANDIDATE; "
            "REUSED POINT IDS ARE HELD; NO FUZZY MATCHING"
        ),
        "limitations": [
            "The SICOES point value is not asserted to be Ptomedicodi until the operator's field semantics are confirmed.",
            "The point catalogue is a current snapshot and does not establish historical point/equipment validity.",
            "Exact point-code agreement does not establish the physical metering boundary.",
            "No source availability vintage is inferred from retrieved_at.",
            "This output is a candidate reconciliation, not a validated institutional crosswalk.",
        ],
        "input_fingerprints": input_fingerprints,
        "output": {
            "path": str(output_path),
            "bytes": output_path.stat().st_size,
            "sha256": sha256_file(output_path),
        },
    }
    manifest_path = output / "P02_COES_catalogue_vs_sicoes_point_reconciliation_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    report_path = output / "P02_COES_catalogue_vs_sicoes_point_reconciliation.md"
    report_lines = [
        "# P02 — Conciliación de puntos COES: catálogo vs SICOES",
        "",
        f"- Series comparadas: {len(records)}",
        f"- Candidatos con igualdad exacta de código: {manifest['point_identity_corroborated_candidates']}",
        f"- Códigos reutilizados entre series: {len(reused_points)}",
        "- Identidad física del medidor verificada: no",
        "- Frontera de medición verificada: no",
        "- Gold/entrenamiento autorizados: no",
        "",
        "| Estado | Series |",
        "|---|---:|",
    ]
    report_lines.extend(f"| {status} | {count} |" for status, count in sorted(counts.items()))
    report_lines.extend([
        "",
        "La igualdad exacta entre el código de punto aportado por SICOES y el Ptomedicodi ",
        "derivado del Equicodi de la ficha es corroboración candidata. No sustituye la ",
        "evidencia de frontera física ni de vigencia histórica.",
    ])
    report_path.write_text("\n".join(report_lines) + "\n", encoding="utf-8")
    manifest["report_path"] = str(report_path)
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {**manifest, "manifest_path": str(manifest_path), "report_path": str(report_path)}
