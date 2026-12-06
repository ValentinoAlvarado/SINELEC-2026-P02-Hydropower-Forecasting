"""Audit official inventory downloads; never promotes metadata to model inputs."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import logging
import re
import unicodedata
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
LOG = logging.getLogger("p02.inventory_audit")
HINTS = {
    "plant": ("central", "planta", "nombre", "instalacion", "unidad"),
    "company": ("empresa", "titular", "razon social", "company"),
    "capacity": ("potencia", "capacidad", "mw", "mva"),
    "generation": ("generacion", "energia", "produccion", "mwh", "gwh"),
    "time": ("fecha", "periodo", "mes", "ano", "year", "date"),
    "hydrology": ("caudal", "nivel", "volumen", "precipitacion", "lluvia"),
}


class InventoryAuditError(RuntimeError):
    """Asset cannot be inspected without ambiguity."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def candidate_fields(columns: list[str]) -> dict[str, list[str]]:
    result = {}
    for concept, hints in HINTS.items():
        result[concept] = [
            str(column) for column in columns
            if any(hint in re.sub(r"[^a-z0-9]+", " ", unicodedata.normalize("NFKD", str(column).lower()).encode("ascii", "ignore").decode("ascii")) for hint in hints)
        ]
    return result


def read_csv(path: Path) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Read every CSV record, retaining ragged rows instead of dropping malformed lines."""
    errors = []
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            with path.open("r", encoding=encoding, newline="") as stream:
                sample = stream.read(65536)
                stream.seek(0)
                try:
                    dialect = csv.Sniffer().sniff(sample, delimiters=",;\\t|")
                    delimiter = dialect.delimiter
                except csv.Error:
                    delimiter = ";"
                reader = csv.reader(stream, delimiter=delimiter, strict=False)
                rows = list(reader)
            if not rows:
                raise InventoryAuditError("CSV is empty.")
            header = [str(value).strip() for value in rows[0]]
            body = rows[1:]
            width = max([len(header), *(len(row) for row in body)], default=len(header))
            if width == 0:
                raise InventoryAuditError("CSV has no columns.")
            original_width = len(header)
            if width > original_width:
                header.extend(f"__extra_field_{index}" for index in range(1, width - original_width + 1))
            ragged = []
            normalized = []
            for line_number, row in enumerate(body, start=2):
                if len(row) != original_width:
                    ragged.append({
                        "line_number": line_number,
                        "observed_fields": len(row),
                        "expected_fields": original_width,
                        "extra_fields": max(0, len(row) - original_width),
                        "missing_fields": max(0, original_width - len(row)),
                    })
                normalized.append(row + [""] * (width - len(row)))
            frame = pd.DataFrame(normalized, columns=header, dtype=str).fillna("")
            return frame, {
                "encoding": encoding,
                "delimiter": delimiter,
                "header_field_count": original_width,
                "normalized_field_count": width,
                "records_read": len(body),
                "ragged_record_count": len(ragged),
                "ragged_records_preview": ragged[:100],
                "ragged_records_preview_truncated": len(ragged) > 100,
                "record_width_policy": "preserve_all_records; pad short rows; expose extra columns",
            }
        except (UnicodeDecodeError, csv.Error, OSError, InventoryAuditError) as exc:
            errors.append(f"{encoding}: {exc}")
    raise InventoryAuditError("CSV parse failed: " + " | ".join(errors))


def audit_tabular(path: Path, record: dict[str, Any]) -> dict[str, Any]:
    sheets = []
    if path.suffix.lower() == ".csv":
        frame, parser = read_csv(path)
        sheets.append({
            "sheet": None,
            "row_count": len(frame),
            "column_count": len(frame.columns),
            "columns": [str(c) for c in frame.columns],
            "duplicate_rows": int(frame.duplicated().sum()),
            "empty_column_names": [i for i, c in enumerate(frame.columns) if not str(c).strip()],
            "empty_fraction_by_column": {
                str(c): float((frame[c].astype(str).str.strip() == "").mean())
                for c in frame.columns
            },
            "preview": frame.head(5).to_dict(orient="records"),
        })
    else:
        try:
            workbook = pd.ExcelFile(path, engine="openpyxl")
        except (OSError, ValueError, ImportError) as exc:
            raise InventoryAuditError(f"XLSX open failed: {exc}") from exc
        parser = {"engine": workbook.engine}
        for name in workbook.sheet_names:
            frame = pd.read_excel(
                workbook, sheet_name=name, header=None, dtype=object, keep_default_na=False
            )
            nonempty = frame.index[
                frame.astype(str).apply(lambda row: row.str.strip().ne("").any(), axis=1)
            ].tolist()
            first = nonempty[0] if nonempty else None
            header = [str(x).strip() for x in frame.iloc[first].tolist()] if first is not None else []
            sheets.append({
                "sheet": name,
                "row_count_including_header_candidates": len(frame),
                "column_count": len(frame.columns),
                "first_nonempty_row_index_zero_based": first,
                "candidate_header": header,
                "preview_first_8_rows": frame.head(8).astype(str).values.tolist(),
            })
    columns = []
    for sheet in sheets:
        columns.extend(sheet.get("columns", []))
        columns.extend(sheet.get("candidate_header", []))
    return {
        "source_id": record.get("source_id"),
        "filename": path.name,
        "format": path.suffix.lower().lstrip("."),
        "parser": parser,
        "sheets": sheets,
        "candidate_fields_only": candidate_fields(columns),
        "semantic_validation": "HOLD: confirm units, time basis, reporting period and entity meaning from source documentation",
    }


def audit_geojson(path: Path, record: dict[str, Any]) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InventoryAuditError(f"GeoJSON parse failed: {exc}") from exc
    if payload.get("type") != "FeatureCollection" or not isinstance(payload.get("features"), list):
        raise InventoryAuditError("Expected a GeoJSON FeatureCollection.")
    features = payload["features"]
    if not features:
        raise InventoryAuditError("GeoJSON contains no features.")
    rows = [feature.get("properties") or {} for feature in features]
    columns = sorted({key for row in rows for key in row})
    system_counts = {}
    names = {}
    for row in rows:
        system = str(row.get("TIPO_SISTEMA", "<missing>"))
        system_counts[system] = system_counts.get(system, 0) + 1
        name = re.sub(r"\s+", " ", str(row.get("NOMBRE") or "").strip()).casefold()
        if name:
            names[name] = names.get(name, 0) + 1
    return {
        "source_id": record.get("source_id"),
        "filename": path.name,
        "format": "geojson",
        "feature_count": len(features),
        "properties": columns,
        "system_type_counts_raw": system_counts,
        "duplicate_normalized_plant_names": {k: v for k, v in names.items() if v > 1},
        "null_fraction_by_property": {
            col: sum(row.get(col) in (None, "") for row in rows) / len(rows)
            for col in columns
        },
        "geometry_types": sorted({
            str((feature.get("geometry") or {}).get("type", "null")) for feature in features
        }),
        "candidate_fields_only": candidate_fields(columns),
        "source_vintage": record.get("source_vintage"),
        "rights_status": record.get("rights_status"),
        "semantic_validation": "HOLD: 2014 inventory; no COES point crosswalk; field units require source metadata",
    }


def audit_asset(raw_dir: Path, record: dict[str, Any]) -> dict[str, Any]:
    filename = str(record.get("filename") or "")
    if not filename or Path(filename).name != filename:
        raise InventoryAuditError(f"Unsafe/missing manifest filename: {filename!r}")
    path = raw_dir / filename
    if not path.is_file():
        raise InventoryAuditError(f"Missing raw asset: {path}")
    size, digest = path.stat().st_size, sha256_file(path)
    integrity = {
        "bytes_expected": record.get("bytes"),
        "bytes_actual": size,
        "sha256_expected": record.get("sha256"),
        "sha256_actual": digest,
        "integrity_pass": size == record.get("bytes") and digest == record.get("sha256"),
    }
    if not integrity["integrity_pass"]:
        raise InventoryAuditError(f"Size/SHA-256 mismatch: {filename}")
    suffix = path.suffix.lower()
    if suffix in {".csv", ".xlsx"}:
        detail = audit_tabular(path, record)
    elif suffix in {".geojson", ".json"}:
        detail = audit_geojson(path, record)
    else:
        raise InventoryAuditError(f"Unsupported format: {suffix}")
    return {"integrity": integrity, "inspection": detail}


def run_audit(summary_path: Path, raw_dir: Path, output_dir: Path) -> dict[str, Any]:
    if not summary_path.is_file():
        raise InventoryAuditError(f"Ingestion summary missing: {summary_path}")
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    records = [
        asset for result in summary.get("results", []) if result.get("status") == "PASS"
        for asset in result.get("records", [])
    ]
    if not records:
        raise InventoryAuditError("No PASS assets found in ingestion summary.")
    audited, errors = [], []
    for record in records:
        try:
            audited.append(audit_asset(raw_dir, record))
        except (OSError, ValueError, TypeError, KeyError, pd.errors.ParserError, InventoryAuditError) as exc:
            errors.append({
                "source_id": record.get("source_id"), "filename": record.get("filename"),
                "error": f"{type(exc).__name__}: {exc}",
            })
    report = {
        "audit_version": "0.1.0",
        "ingestion_overall_status": summary.get("overall_status"),
        "assets_declared": len(records),
        "assets_audited": len(audited),
        "asset_errors": errors,
        "integrity_status": "PASS" if not errors and len(audited) == len(records) else "HOLD",
        "scientific_use_status": "HOLD",
        "training_authorized": False,
        "canonical_plant_crosswalk_created": False,
        "assets": audited,
        "limitations": [
            "OSINERGMIN GIS is a 2014 inventory and has unresolved reuse-rights status.",
            "MINEM CSV/XLSX pairs are alternate formats of two datasets, not independent sources.",
            "Capacity and company directory are metadata, not generation time series.",
            "Candidate header matching is exploratory and does not establish physical units.",
            "No COES Ptomedicodi, basin, reservoir or hydrological station relationship is inferred.",
        ],
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "multisource_inventory_audit.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    lines = [
        "# P02 — auditoría del inventario multisource", "",
        f"- Recursos declarados: {len(records)}",
        f"- Recursos auditados: {len(audited)}",
        f"- Integridad: **{report['integrity_status']}**",
        "- Validez científica para entrenamiento: **HOLD**", "",
        "## Estructura de los recursos", "",
    ]
    for item in audited:
        detail = item["inspection"]
        lines += [
            f"### {detail['filename']}",
            f"- Fuente: {detail.get('source_id')}",
            f"- Formato: {detail.get('format')}",
            f"- SHA-256 verificado: {item['integrity']['integrity_pass']}",
        ]
        if "feature_count" in detail:
            lines.append(f"- Features GIS: {detail['feature_count']}")
            lines.append(f"- Tipos de sistema: {detail['system_type_counts_raw']}")
            lines.append(f"- Campos: {', '.join(detail['properties'])}")
        parser_info = detail.get("parser", {})
        if "ragged_record_count" in parser_info:
            lines.append(
                f"- Registros CSV con ancho irregular: {parser_info['ragged_record_count']} "
                "(conservados; revisar columnas adicionales/faltantes)"
            )
        for sheet in detail.get("sheets", []):
            lines.append(
                f"- Hoja {sheet.get('sheet')}: "
                f"{sheet.get('row_count', sheet.get('row_count_including_header_candidates'))} filas; "
                f"{sheet.get('column_count')} columnas"
            )
            cols = sheet.get("columns") or sheet.get("candidate_header") or []
            if cols:
                lines.append(f"- Encabezados/candidatos: {', '.join(map(str, cols))}")
        lines.append("")
    if errors:
        lines += ["## Errores", ""] + [
            f"- {e['filename']}: {e['error']}" for e in errors
        ]
    lines += ["## Límites", ""] + [f"- {x}" for x in report["limitations"]]
    (output_dir / "multisource_inventory_audit.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", default="data/manifests/external/multisource_ingestion_summary.json")
    parser.add_argument("--raw-dir", default="data/raw/external")
    parser.add_argument("--output-dir", default="outputs/multisource_inventory_audit")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        report = run_audit(ROOT / args.summary, ROOT / args.raw_dir, ROOT / args.output_dir)
    except (OSError, ValueError, TypeError, InventoryAuditError) as exc:
        LOG.error("HOLD: %s: %s", type(exc).__name__, exc)
        return 2
    LOG.info(
        "integrity=%s; audited=%d/%d; training_authorized=false",
        report["integrity_status"], report["assets_audited"], report["assets_declared"],
    )
    LOG.info("reports=%s", ROOT / args.output_dir)
    return 0 if report["integrity_status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
