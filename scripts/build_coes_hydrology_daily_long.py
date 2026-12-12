"""Build source-native daily COES SICOES hydrology long candidates."""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import re
import unicodedata
from collections import defaultdict
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = ROOT / "data/manifests/coes/hydrology_excel_to_csv_manifest.json"
DEFAULT_OUTPUT = ROOT / "data/interim/coes/hydrology_daily"
EXPECTED_STEMS = {
    "2018-2021_Caudal": "caudal",
    "2022-2026_Caudal": "caudal",
    "2018-2020_Volumen": "volumen",
    "2021-2023_Volumen": "volumen",
    "2024-2026_Volumen": "volumen",
}
METADATA_LABELS = {
    "PUNTO DE MEDICION": "measurement_point_name",
    "CODIGO": "measurement_point_code_source",
    "CUENCA": "basin",
    "EMPRESA": "company",
    "RECURSO": "resource",
    "EQUIPO": "equipment",
    "TIPO": "measurement_type",
    "FECHA-HORA/UNIDAD": "unit_source",
}
FIELDS = [
    "dataset_id", "measurement_variable", "observation_date",
    "measurement_point_code", "measurement_point_code_source",
    "measurement_point_name", "basin", "company", "resource", "equipment",
    "measurement_type", "unit", "value_source", "value_numeric", "source_cell_type", "quality_flag",
    "source_filename", "source_sheet", "source_row_number", "source_column_number",
    "source_csv_sha256",
]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def portable_path(value: str, root: Path, fallback: Path) -> Path:
    candidate = Path(value).expanduser() if value else fallback
    if not candidate.is_absolute():
        candidate = root / candidate
    if candidate.is_file():
        return candidate.resolve()
    return (fallback if fallback.is_absolute() else root / fallback).resolve()


def norm_label(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value.strip().upper())
    return "".join(ch for ch in normalized if not unicodedata.combining(ch))


def parse_date(value: str) -> date | None:
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(value.strip(), fmt).date()
        except ValueError:
            pass
    return None


def parse_decimal(value: str) -> str | None:
    """Parse an unambiguous decimal while preserving source values separately.

    Both Spanish-style (1.234,56) and English-style (1,234.56) grouping are
    supported. A single separator followed by exactly three digits is
    ambiguous (decimal versus thousands) and is deliberately held.
    """
    candidate = str(value).strip().replace("\u00a0", "").replace(" ", "")
    if not candidate:
        return None

    sign = ""
    if candidate[:1] in {"+", "-"}:
        sign, candidate = candidate[0], candidate[1:]
    if not candidate:
        return None

    if "," in candidate and "." in candidate:
        decimal_separator = "," if candidate.rfind(",") > candidate.rfind(".") else "."
        grouping_separator = "." if decimal_separator == "," else ","
        integer_part, fractional_part = candidate.rsplit(decimal_separator, 1)
        if not fractional_part.isdigit() or decimal_separator in integer_part:
            return None
        groups = integer_part.split(grouping_separator)
        if not groups[0].isdigit():
            return None
        if len(groups) > 1 and (
            not 1 <= len(groups[0]) <= 3
            or any(not group.isdigit() or len(group) != 3 for group in groups[1:])
        ):
            return None
        integer_digits = "".join(groups)
        normalized = f"{integer_digits}.{fractional_part}"
    elif "," in candidate or "." in candidate:
        separator = "," if "," in candidate else "."
        if candidate.count(separator) > 1:
            groups = candidate.split(separator)
            if (
                not 1 <= len(groups[0]) <= 3
                or any(not group.isdigit() or len(group) != 3 for group in groups[1:])
            ):
                return None
            normalized = "".join(groups)
        else:
            integer_part, fractional_part = candidate.split(separator, 1)
            if not integer_part.isdigit() or not fractional_part.isdigit():
                return None
            if len(fractional_part) == 3 and 1 <= len(integer_part) <= 3:
                return None
            normalized = f"{integer_part}.{fractional_part}"
    else:
        normalized = candidate
        # Accept ungrouped integer/scientific values only. Locale separators
        # have already been normalized above.
        try:
            number = Decimal(sign + normalized)
        except InvalidOperation:
            return None
        return format(number, "f") if number.is_finite() else None

    try:
        number = Decimal(sign + normalized)
    except InvalidOperation:
        return None
    return format(number, "f") if number.is_finite() else None


def parse_excel_numeric(value: str) -> str | None:
    """Parse the canonical decimal text produced from a numeric Excel cell."""
    candidate = str(value).strip()
    if not candidate:
        return None
    try:
        number = Decimal(candidate)
    except InvalidOperation:
        return None
    return format(number, "f") if number.is_finite() else None


def is_ambiguous_numeric_format(value: str) -> bool:
    """Detect text values whose lone three-digit separator has two valid meanings."""
    candidate = str(value).strip().replace("\u00a0", "").replace(" ", "")
    if candidate[:1] in {"+", "-"}:
        candidate = candidate[1:]
    return bool(re.fullmatch(r"\d{1,3}[,.]\d{3}", candidate))


def read_numeric_cell_positions(path: Path) -> set[tuple[int, int]]:
    positions: set[tuple[int, int]] = set()
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        required = {
            "row_index_zero_based",
            "column_index_zero_based",
            "cell_type",
        }
        if not required.issubset(set(reader.fieldnames or [])):
            raise ValueError(
                f"Numeric-cell sidecar {path} misses columns: {sorted(required - set(reader.fieldnames or []))}"
            )
        for row in reader:
            row_index = int(row["row_index_zero_based"])
            column_index = int(row["column_index_zero_based"])
            cell_type = str(row.get("cell_type") or "").strip().upper()
            if row_index < 0 or column_index < 0 or cell_type not in {"INTEGER", "FLOAT"}:
                raise ValueError(f"Invalid numeric-cell sidecar row in {path}: {row!r}")
            positions.add((row_index, column_index))
    return positions


def read_matrix(path: Path) -> list[list[str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        return [[str(value).strip() if value is not None else "" for value in row]
                for row in csv.reader(stream)]


def find_layout(rows: list[list[str]]) -> tuple[int, dict[str, int]]:
    metadata_rows: dict[str, int] = {}
    for row_index, row in enumerate(rows[:40]):
        if len(row) > 1:
            key = norm_label(row[1])
            if key in METADATA_LABELS:
                metadata_rows[METADATA_LABELS[key]] = row_index
    missing = sorted(set(METADATA_LABELS.values()) - set(metadata_rows))
    if missing:
        raise ValueError(f"COES report metadata rows missing: {missing}")
    date_header_row = metadata_rows["unit_source"]
    first_data_row = next(
        (i for i in range(date_header_row + 1, len(rows))
         if len(rows[i]) > 1 and parse_date(rows[i][1])),
        None,
    )
    if first_data_row is None:
        raise ValueError("No daily date rows found after FECHA-HORA/UNIDAD.")
    return first_data_row, metadata_rows


def reported_period(rows: list[list[str]]) -> tuple[str | None, str | None]:
    for row in rows[:8]:
        labels = [norm_label(value) for value in row]
        if len(labels) >= 5 and labels[1] == "FECHA INICIO:" and labels[3] == "FECHA FIN:":
            start, end = parse_date(row[2]), parse_date(row[4])
            return (start.isoformat() if start else None, end.isoformat() if end else None)
    return None, None


def canonical_code(value: str) -> str:
    value = value.strip()
    return re.sub(r"\.0+$", "", value) if re.fullmatch(r"\d+\.0+", value) else value


def parse_sheet(
    rows: list[list[str]], *, source_filename: str, source_sheet: str,
    category: str, csv_sha256: str,
    numeric_cell_positions: set[tuple[int, int]] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    first_data_row, meta_indexes = find_layout(rows)
    meta_rows = {field: rows[index] for field, index in meta_indexes.items()}
    points = []
    for col in range(2, max(map(len, rows))):
        name = meta_rows["measurement_point_name"][col].strip() if col < len(meta_rows["measurement_point_name"]) else ""
        code_source = meta_rows["measurement_point_code_source"][col].strip() if col < len(meta_rows["measurement_point_code_source"]) else ""
        if not name and not code_source:
            continue
        if not code_source:
            raise ValueError(f"Blank measurement code at column {col + 1}.")
        point = {
            field: (row[col].strip() if col < len(row) else "")
            for field, row in meta_rows.items()
        }
        point["measurement_point_code"] = canonical_code(code_source)
        points.append((col, point))
    if not points:
        raise ValueError("No measurement points discovered in COES header matrix.")

    records: list[dict[str, Any]] = []
    dates: list[date] = []
    invalid_dates: list[int] = []
    blank_values = non_numeric = ambiguous_numeric_values = 0
    typed_numeric_values = string_parsed_numeric_values = 0
    numeric_cell_positions = numeric_cell_positions or set()
    for row_index in range(first_data_row, len(rows)):
        row = rows[row_index]
        if not any(cell.strip() for cell in row):
            continue
        day = parse_date(row[1] if len(row) > 1 else "")
        if day is None:
            invalid_dates.append(row_index + 1)
            continue
        dates.append(day)
        for col, point in points:
            raw = row[col].strip() if col < len(row) else ""
            source_cell_is_numeric = (row_index, col) in numeric_cell_positions
            numeric = (
                parse_excel_numeric(raw)
                if source_cell_is_numeric
                else parse_decimal(raw)
            )
            if not raw:
                flag = "SOURCE_BLANK"
                blank_values += 1
            elif numeric is None and not source_cell_is_numeric and is_ambiguous_numeric_format(raw):
                flag = "AMBIGUOUS_NUMERIC_FORMAT_HOLD"
                ambiguous_numeric_values += 1
            elif numeric is None:
                flag = "NON_NUMERIC_SOURCE_VALUE"
                non_numeric += 1
            else:
                flag = "SOURCE_VALUE_PRESERVED"
                if source_cell_is_numeric:
                    typed_numeric_values += 1
                else:
                    string_parsed_numeric_values += 1
            records.append({
                "dataset_id": f"COES_SICOES_HYDRO_{category.upper()}_DAILY",
                "measurement_variable": category,
                "observation_date": day.isoformat(),
                "measurement_point_code": point["measurement_point_code"],
                "measurement_point_code_source": point["measurement_point_code_source"],
                "measurement_point_name": point["measurement_point_name"],
                "basin": point["basin"],
                "company": point["company"],
                "resource": point["resource"],
                "equipment": point["equipment"],
                "measurement_type": point["measurement_type"],
                "unit": point["unit_source"],
                "value_source": raw,
                "value_numeric": numeric if numeric is not None else "",
                "source_cell_type": "EXCEL_NUMERIC" if source_cell_is_numeric else "TEXT_OR_UNTYPED",
                "quality_flag": flag,
                "source_filename": source_filename,
                "source_sheet": source_sheet,
                "source_row_number": row_index + 1,
                "source_column_number": col + 1,
                "source_csv_sha256": csv_sha256,
            })
    if not dates:
        raise ValueError(f"No valid dates in {source_filename}/{source_sheet}.")

    header_start, header_end = reported_period(rows)
    actual_start, actual_end = min(dates).isoformat(), max(dates).isoformat()
    stem_years = re.findall(r"(?<!\d)(?:19|20)\d{2}", Path(source_filename).stem)
    filename_hint_mismatch = bool(
        len(stem_years) >= 2 and
        (str(min(dates).year) != stem_years[0] or str(max(dates).year) != stem_years[-1])
    )
    summary = {
        "source_filename": source_filename,
        "source_sheet": source_sheet,
        "category": category,
        "reported_start": header_start,
        "reported_end": header_end,
        "actual_start": actual_start,
        "actual_end": actual_end,
        "filename_period_hint_mismatch": filename_hint_mismatch,
        "report_period_matches_data_axis": header_start == actual_start and header_end == actual_end,
        "date_rows": len(dates),
        "measurement_points": len(points),
        "observation_rows": len(records),
        "blank_values": blank_values,
        "non_numeric_values": non_numeric,
        "ambiguous_numeric_values": ambiguous_numeric_values,
        "typed_numeric_values": typed_numeric_values,
        "string_parsed_numeric_values": string_parsed_numeric_values,
        "invalid_date_rows": invalid_dates,
        "unit_values": sorted({p["unit_source"] for _, p in points}),
        "companies": sorted({p["company"] for _, p in points if p["company"]}),
        "basins": sorted({p["basin"] for _, p in points if p["basin"]}),
        "point_codes": sorted({p["measurement_point_code"] for _, p in points}),
        "variable_label": "streamflow_or_operational_discharge" if category == "caudal" else "reservoir_volume",
        "csv_sha256": csv_sha256,
    }
    return records, summary


DUPLICATE_AUDIT_FIELDS = [
    "observation_date",
    "measurement_point_code",
    "occurrence_count",
    "extra_duplicate_rows",
    "reconciliation_status",
    "unique_numeric_values_json",
    "source_lineage_json",
]


def _numeric_signature(record: dict[str, Any]) -> tuple[str, str]:
    if record.get("quality_flag") != "SOURCE_VALUE_PRESERVED":
        return ("QUALITY_HOLD", str(record.get("quality_flag") or "UNKNOWN"))
    value = str(record.get("value_numeric") or "").strip()
    if not value:
        return ("QUALITY_HOLD", str(record.get("quality_flag") or "UNKNOWN"))
    try:
        normalized = Decimal(value).normalize()
    except InvalidOperation:
        return ("QUALITY_HOLD", str(record.get("quality_flag") or "UNKNOWN"))
    if not normalized.is_finite():
        return ("QUALITY_HOLD", str(record.get("quality_flag") or "UNKNOWN"))
    return ("NUMERIC", format(normalized, "f"))


def write_duplicate_reconciliation_report(
    records: list[dict[str, Any]],
    *,
    category: str,
    output_dir: Path,
    manifest_sha256: str,
) -> dict[str, Any]:
    """Publish key-level duplicate evidence without dropping or consolidating source rows."""
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        grouped[(
            str(record["observation_date"]),
            str(record["measurement_point_code"]),
        )].append(record)

    audit_rows: list[dict[str, Any]] = []
    identical_groups = conflicting_numeric_groups = review_groups = 0
    duplicate_extra_rows = 0
    for (observation_date, point_code), group in sorted(grouped.items()):
        if len(group) < 2:
            continue
        duplicate_extra_rows += len(group) - 1
        signatures = {_numeric_signature(record) for record in group}
        if all(kind == "NUMERIC" for kind, _ in signatures) and len(signatures) == 1:
            reconciliation_status = "IDENTICAL_NUMERIC_VALUES_NOT_DEDUPLICATED"
            identical_groups += 1
        elif all(kind == "NUMERIC" for kind, _ in signatures):
            reconciliation_status = "CONFLICTING_NUMERIC_VALUES_REVIEW_REQUIRED"
            conflicting_numeric_groups += 1
        else:
            reconciliation_status = "NONNUMERIC_OR_QUALITY_HOLD_REVIEW_REQUIRED"
            review_groups += 1

        numeric_values = sorted(
            {value for kind, value in signatures if kind == "NUMERIC"}
        )
        lineage = [
            {
                "source_filename": record.get("source_filename"),
                "source_sheet": record.get("source_sheet"),
                "source_row_number": record.get("source_row_number"),
                "source_column_number": record.get("source_column_number"),
                "value_source": record.get("value_source"),
                "value_numeric": record.get("value_numeric"),
                "source_cell_type": record.get("source_cell_type"),
                "quality_flag": record.get("quality_flag"),
                "source_csv_sha256": record.get("source_csv_sha256"),
            }
            for record in group
        ]
        audit_rows.append({
            "observation_date": observation_date,
            "measurement_point_code": point_code,
            "occurrence_count": len(group),
            "extra_duplicate_rows": len(group) - 1,
            "reconciliation_status": reconciliation_status,
            "unique_numeric_values_json": json.dumps(
                numeric_values, ensure_ascii=False, separators=(",", ":")
            ),
            "source_lineage_json": json.dumps(
                lineage, ensure_ascii=False, separators=(",", ":")
            ),
        })

    audit_dir = output_dir / "duplicate_reconciliation"
    audit_dir.mkdir(parents=True, exist_ok=True)
    report_path = audit_dir / (
        f"coes_hydrology_{category}_duplicate_groups_{manifest_sha256[:12]}.csv"
    )
    temporary = report_path.with_suffix(report_path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=DUPLICATE_AUDIT_FIELDS)
        writer.writeheader()
        writer.writerows(audit_rows)
    generated_sha256 = sha256_file(temporary)
    execution_status = "BUILT"
    if report_path.is_file():
        if sha256_file(report_path) != generated_sha256:
            temporary.unlink(missing_ok=True)
            raise FileExistsError(
                "A manifest-versioned COES duplicate audit already exists with "
                f"different content: {report_path}"
            )
        temporary.unlink(missing_ok=True)
        execution_status = "REUSED_IDENTICAL"
    else:
        temporary.replace(report_path)

    return {
        "duplicate_key_groups": len(audit_rows),
        "duplicate_extra_rows": duplicate_extra_rows,
        "identical_value_key_groups": identical_groups,
        "conflicting_numeric_value_key_groups": conflicting_numeric_groups,
        "non_numeric_or_quality_hold_key_groups": review_groups,
        "duplicate_reconciliation_report": str(report_path),
        "duplicate_reconciliation_report_sha256": sha256_file(report_path),
        "duplicate_reconciliation_report_execution_status": execution_status,
        "source_rows_deduplicated": 0,
    }


def build_daily_long(manifest_path: Path, output_dir: Path, root: Path = ROOT) -> dict[str, Any]:
    manifest_sha256 = sha256_file(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest.get("files"), list):
        raise ValueError("Conversion manifest must contain a files array.")

    records_by_category: dict[str, list[dict[str, Any]]] = defaultdict(list)
    source_reports, sheet_reports, integrity_errors = [], [], []
    for source in manifest["files"]:
        filename = str(source.get("source_filename") or "")
        category = EXPECTED_STEMS.get(Path(filename).stem)
        if category is None:
            source_reports.append({"source_filename": filename, "status": "UNCLASSIFIED"})
            continue
        xlsx = portable_path(
            str(source.get("preserved_original_path") or ""),
            root, Path("data/raw/coes/hydrology/xlsx") / filename,
        )
        xlsx_ok = xlsx.is_file() and sha256_file(xlsx) == source.get("source_sha256")
        if not xlsx_ok:
            integrity_errors.append({"file": filename, "kind": "xlsx_missing_or_sha256_mismatch"})

        for sheet in source.get("sheets") or []:
            csv_name = Path(str(sheet.get("csv_path") or "")).name
            csv_path = portable_path(
                str(sheet.get("csv_path") or ""),
                root, Path("data/raw/coes/hydrology/csv") / csv_name,
            )
            if not csv_path.is_file():
                integrity_errors.append({"file": csv_name, "kind": "csv_missing"})
                sheet_reports.append({"source_filename": filename, "source_sheet": sheet.get("sheet_name"), "status": "CSV_MISSING"})
                continue
            actual_hash = sha256_file(csv_path)
            if actual_hash != sheet.get("csv_sha256"):
                integrity_errors.append({"file": csv_name, "kind": "csv_sha256_mismatch"})
                sheet_reports.append({"source_filename": filename, "source_sheet": sheet.get("sheet_name"), "status": "CSV_SHA256_MISMATCH"})
                continue
            numeric_cell_positions: set[tuple[int, int]] = set()
            numeric_cells_path_text = str(sheet.get("numeric_cells_path") or "").strip()
            if numeric_cells_path_text:
                numeric_cells_name = Path(numeric_cells_path_text).name
                numeric_cells_path = portable_path(
                    numeric_cells_path_text,
                    root,
                    Path("data/raw/coes/hydrology/csv") / numeric_cells_name,
                )
                expected_numeric_sha = str(sheet.get("numeric_cells_sha256") or "").lower()
                if not numeric_cells_path.is_file():
                    integrity_errors.append({
                        "file": numeric_cells_name,
                        "kind": "numeric_cell_sidecar_missing",
                    })
                    sheet_reports.append({
                        "source_filename": filename,
                        "source_sheet": sheet.get("sheet_name"),
                        "status": "NUMERIC_CELL_SIDECAR_MISSING",
                    })
                    continue
                actual_numeric_sha = sha256_file(numeric_cells_path)
                if len(expected_numeric_sha) != 64 or actual_numeric_sha != expected_numeric_sha:
                    integrity_errors.append({
                        "file": numeric_cells_name,
                        "kind": "numeric_cell_sidecar_sha256_mismatch",
                    })
                    sheet_reports.append({
                        "source_filename": filename,
                        "source_sheet": sheet.get("sheet_name"),
                        "status": "NUMERIC_CELL_SIDECAR_SHA256_MISMATCH",
                    })
                    continue
                try:
                    numeric_cell_positions = read_numeric_cell_positions(numeric_cells_path)
                except (OSError, ValueError, TypeError) as exc:
                    integrity_errors.append({
                        "file": numeric_cells_name,
                        "kind": f"numeric_cell_sidecar_invalid:{type(exc).__name__}",
                    })
                    sheet_reports.append({
                        "source_filename": filename,
                        "source_sheet": sheet.get("sheet_name"),
                        "status": "NUMERIC_CELL_SIDECAR_INVALID",
                    })
                    continue
                declared_numeric_count = sheet.get("numeric_cell_count")
                if declared_numeric_count is not None and int(declared_numeric_count) != len(numeric_cell_positions):
                    integrity_errors.append({
                        "file": numeric_cells_name,
                        "kind": "numeric_cell_count_mismatch",
                    })
                    sheet_reports.append({
                        "source_filename": filename,
                        "source_sheet": sheet.get("sheet_name"),
                        "status": "NUMERIC_CELL_COUNT_MISMATCH",
                    })
                    continue

            records, summary = parse_sheet(
                read_matrix(csv_path), source_filename=filename,
                source_sheet=str(sheet.get("sheet_name") or ""),
                category=category, csv_sha256=actual_hash,
                numeric_cell_positions=numeric_cell_positions,
            )
            summary.update({
                "csv_filename": csv_name,
                "csv_verified": True,
                "xlsx_verified": xlsx_ok,
                "numeric_cell_sidecar": numeric_cells_path_text or None,
                "numeric_cell_count_verified": len(numeric_cell_positions),
            })
            summary.update({"csv_filename": csv_name, "csv_verified": True, "xlsx_verified": xlsx_ok})
            records_by_category[category].extend(records)
            sheet_reports.append(summary)
        source_reports.append({
            "source_filename": filename, "category": category,
            "xlsx_exists": xlsx.is_file(), "xlsx_sha256_verified": xlsx_ok,
            "sheets": len(source.get("sheets") or []),
        })

    output_dir.mkdir(parents=True, exist_ok=True)
    datasets = []
    for category in ("caudal", "volumen"):
        records = records_by_category.get(category, [])
        if not records:
            datasets.append({"dataset_id": f"COES_SICOES_HYDRO_{category.upper()}_DAILY", "variable": category, "status": "NO_VALID_ROWS", "rows": 0})
            continue
        seen: dict[tuple[str, str], str] = {}
        duplicate_keys = conflicting_duplicates = 0
        for row in records:
            key = (row["observation_date"], row["measurement_point_code"])
            if key in seen:
                duplicate_keys += 1
                if seen[key] != row["value_source"]:
                    conflicting_duplicates += 1
            else:
                seen[key] = row["value_source"]

        duplicate_audit = write_duplicate_reconciliation_report(
            records,
            category=category,
            output_dir=output_dir,
            manifest_sha256=manifest_sha256,
        )

        output = output_dir / f"coes_hydrology_{category}_daily_long.csv.gz"
        temporary = output.with_suffix(output.suffix + ".tmp")
        with temporary.open("wb") as compressed_file:
            with gzip.GzipFile(
                filename="",
                mode="wb",
                fileobj=compressed_file,
                compresslevel=6,
                mtime=0,
            ) as compressed_stream:
                with io.TextIOWrapper(
                    compressed_stream,
                    encoding="utf-8",
                    newline="",
                ) as stream:
                    writer = csv.DictWriter(stream, fieldnames=FIELDS)
                    writer.writeheader()
                    writer.writerows(records)
        generated_sha = sha256_file(temporary)
        execution_status = "BUILT"
        previous_output_path = None
        if output.is_file():
            existing_sha = sha256_file(output)
            if existing_sha == generated_sha:
                temporary.unlink(missing_ok=True)
                execution_status = "REUSED_IDENTICAL_DAILY_LONG"
            else:
                # Keep the prior candidate immutable. New source-manifest versions
                # receive a fingerprinted output path instead of overwriting it.
                previous_output_path = str(output)
                versioned_name = (
                    f"{output.name[:-len('.csv.gz')]}_{manifest_sha256[:12]}.csv.gz"
                    if output.name.endswith(".csv.gz")
                    else f"{output.stem}_{manifest_sha256[:12]}{output.suffix}"
                )
                versioned_output = output.with_name(versioned_name)
                if versioned_output.is_file():
                    if sha256_file(versioned_output) == generated_sha:
                        temporary.unlink(missing_ok=True)
                        output = versioned_output
                        execution_status = "REUSED_IDENTICAL_VERSIONED_DAILY_LONG"
                    else:
                        temporary.unlink(missing_ok=True)
                        raise FileExistsError(
                            "A manifest-versioned COES daily-long candidate already exists "
                            f"with different content: {versioned_output}"
                        )
                else:
                    temporary.replace(versioned_output)
                    output = versioned_output
                    execution_status = "BUILT_NEW_VERSION_PRESERVED_PREVIOUS"
        else:
            temporary.replace(output)
        duplicate_holds = duplicate_keys > 0 or conflicting_duplicates > 0
        ambiguous_values = sum(
            r["quality_flag"] == "AMBIGUOUS_NUMERIC_FORMAT_HOLD" for r in records
        )
        status = (
            "BUILT_WITH_INTEGRITY_HOLD"
            if integrity_errors
            else "BUILT_WITH_NUMERIC_FORMAT_REVIEW_HOLDS"
            if ambiguous_values > 0
            else "BUILT_WITH_DUPLICATE_RECONCILIATION_HOLD"
            if duplicate_holds
            else "BUILT_CANDIDATE"
        )
        datasets.append({
            "dataset_id": f"COES_SICOES_HYDRO_{category.upper()}_DAILY",
            "variable": category,
            "status": status,
            "execution_status": execution_status,
            "source_conversion_manifest_sha256": manifest_sha256,
            "rows": len(records),
            "source_files": sorted({r["source_filename"] for r in records}),
            "date_min": min(r["observation_date"] for r in records),
            "date_max": max(r["observation_date"] for r in records),
            "measurement_points": len({r["measurement_point_code"] for r in records}),
            "companies": sorted({r["company"] for r in records if r["company"]}),
            "basins": sorted({r["basin"] for r in records if r["basin"]}),
            "units": sorted({r["unit"] for r in records if r["unit"]}),
            "numeric_values": sum(r["quality_flag"] == "SOURCE_VALUE_PRESERVED" for r in records),
            "blank_values": sum(r["quality_flag"] == "SOURCE_BLANK" for r in records),
            "non_numeric_values": sum(r["quality_flag"] == "NON_NUMERIC_SOURCE_VALUE" for r in records),
            "ambiguous_numeric_values": ambiguous_values,
            "typed_excel_numeric_values": sum(r["source_cell_type"] == "EXCEL_NUMERIC" and r["quality_flag"] == "SOURCE_VALUE_PRESERVED" for r in records),
            "string_parsed_numeric_values": sum(r["source_cell_type"] == "TEXT_OR_UNTYPED" and r["quality_flag"] == "SOURCE_VALUE_PRESERVED" for r in records),
            "duplicate_date_point_keys": duplicate_keys,
            "conflicting_duplicate_date_point_keys": conflicting_duplicates,
            **duplicate_audit,
            "output_path": str(output),
            "previous_output_path": previous_output_path,
            "output_bytes": output.stat().st_size,
            "output_sha256": sha256_file(output),
            "gold_authorized": False,
            "training_authorized": False,
        })

    warnings = [
        {
            "source_filename": s["source_filename"],
            "reported_start": s.get("reported_start"),
            "reported_end": s.get("reported_end"),
            "actual_start": s.get("actual_start"),
            "actual_end": s.get("actual_end"),
            "filename_period_hint_mismatch": s.get("filename_period_hint_mismatch"),
        }
        for s in sheet_reports
        if s.get("filename_period_hint_mismatch") or not s.get("report_period_matches_data_axis", False)
    ]
    report = {
        "schema_version": "1.0",
        "dataset_id": "COES_SICOES_HISTORICAL_HYDROLOGY_DAILY_LONG_CANDIDATES",
        "created_at_utc": datetime.now(UTC).isoformat(),
        "conversion_manifest_path": str(manifest_path.resolve()),
        "conversion_manifest_sha256": manifest_sha256,
        "source_system": "COES SICOES - Reporte Ejecutado Historico - Diario",
        "status": (
            "BUILT_WITH_INTEGRITY_HOLDS"
            if integrity_errors
            else "BUILT_WITH_NUMERIC_FORMAT_REVIEW_HOLDS"
            if any(item.get("ambiguous_numeric_values", 0) > 0 for item in datasets)
            else "BUILT_WITH_DATA_RECONCILIATION_HOLDS"
            if any(
                item.get("duplicate_date_point_keys", 0) > 0
                or item.get("conflicting_duplicate_date_point_keys", 0) > 0
                for item in datasets
            )
            else "BUILT_WITH_PERIOD_RECONCILIATION_HOLDS"
            if warnings
            else "BUILT_CANDIDATE"
        ),
        "source_reports": source_reports,
        "sheets": sheet_reports,
        "datasets": datasets,
        "duplicate_reconciliation_reports": [
            {
                "variable": item["variable"],
                "path": item.get("duplicate_reconciliation_report"),
                "sha256": item.get("duplicate_reconciliation_report_sha256"),
                "duplicate_key_groups": item.get("duplicate_key_groups", 0),
                "source_rows_deduplicated": item.get("source_rows_deduplicated", 0),
            }
            for item in datasets
            if item.get("duplicate_reconciliation_report")
        ],
        "integrity_errors": integrity_errors,
        "filename_vs_report_period_warnings": warnings,
        "interpretation": "Long-format daily candidates preserve source point, type, unit, raw values and provenance. Plant crosswalk, available_at, causal eligibility and forecasting use remain HOLD.",
        "gold_authorized": False,
        "training_authorized": False,
    }
    report_path = output_dir / "coes_hydrology_daily_build_manifest.json"
    report["manifest_path"] = str(report_path)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    p.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    p.add_argument("--project-root", type=Path, default=ROOT)
    args = p.parse_args()
    root = args.project_root.resolve()
    manifest = args.manifest if args.manifest.is_absolute() else root / args.manifest
    output = args.output_dir if args.output_dir.is_absolute() else root / args.output_dir
    if not manifest.is_file():
        raise FileNotFoundError(f"COES hydrology conversion manifest not found: {manifest}")
    report = build_daily_long(manifest, output, root)
    print(json.dumps({
        "status": report["status"],
        "datasets": report["datasets"],
        "integrity_errors": report["integrity_errors"],
        "period_warnings": report["filename_vs_report_period_warnings"],
        "manifest": report["manifest_path"],
        "gold_authorized": False,
        "training_authorized": False,
    }, ensure_ascii=False, indent=2))
    return 1 if report["status"] != "BUILT_CANDIDATE" else 0


if __name__ == "__main__":
    raise SystemExit(main())
