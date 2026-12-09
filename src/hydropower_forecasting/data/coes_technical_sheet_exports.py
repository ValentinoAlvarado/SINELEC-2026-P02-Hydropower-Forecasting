"""Parse COES technical-sheet CSV exports into auditable central/unit dimensions.

The exported CSV files are snapshots. This module preserves raw values and source
provenance; it does not certify historical predictor availability or meter identity.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import unicodedata
from pathlib import Path
from typing import Any

import pandas as pd

NULL_TOKENS = {"", "-", "—", "–", "na", "n/a", "n.a.", "none", "null", "s/d"}
NUMERIC_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _cell(row: list[str], index: int) -> str:
    return str(row[index]).strip() if index < len(row) and row[index] is not None else ""


def _read_rows(path: Path) -> list[list[str]]:
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as stream:
        return [[str(value).strip() if value is not None else "" for value in row]
                for row in csv.reader(stream)]


def _is_id(value: str) -> bool:
    return bool(re.fullmatch(r"\d{1,10}", value.strip())) and int(value) > 0


def _kind(rows: list[list[str]], path: Path) -> str:
    title = " ".join(" ".join(row[:3]) for row in rows[:8]).casefold()
    filename = path.stem.casefold()
    if "unidad de generaci" in title or "unidades de generaci" in title or "unidades" in filename:
        return "unit"
    if "central hidroel" in title or "centrales" in filename:
        return "central"
    raise ValueError(f"Cannot classify COES technical sheet: {path.name}")


def _consultation_date(rows: list[list[str]]) -> str:
    for row in rows[:8]:
        if _cell(row, 0).casefold().startswith("fecha de consulta"):
            value = _cell(row, 1)
            if not value:
                return ""
            parsed = pd.to_datetime(value, dayfirst=True, errors="coerce")
            return parsed.isoformat() if not pd.isna(parsed) else value
    return ""


def _first_values(rows: list[list[str]], label: str, start_col: int, stop_col: int) -> list[str]:
    target = _normalize(label)
    for row in rows[6:]:
        labels = [_cell(row, i) for i in range(2, min(7, len(row)), 2)]
        for item in labels:
            if item and _normalize(item) == target:
                return [_cell(row, col) for col in range(start_col, min(stop_col, len(row)))]
    return []


def _values_for_columns(rows: list[list[str]], label: str, columns: list[int]) -> list[str]:
    target = _normalize(label)
    for row in rows[6:]:
        labels = [_cell(row, i) for i in range(2, min(7, len(row)), 2)]
        if any(item and _normalize(item) == target for item in labels):
            return [_cell(row, column) for column in columns]
    return [""] * len(columns)


def _normalize(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"[^A-Z0-9]+", "", text.upper())


def _slug(value: str) -> str:
    text = unicodedata.normalize("NFKD", value)
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_").lower()
    return text or "unnamed"


def _header_ids(rows: list[list[str]], start_col: int) -> list[tuple[int, int]]:
    if len(rows) < 5:
        raise ValueError("Technical sheet is too short to contain its COES equipment ID row.")
    found = []
    for index, value in enumerate(rows[4][start_col:], start=start_col):
        if _is_id(value):
            found.append((index, int(value)))
    if not found:
        raise ValueError("No numeric COES equipment ID found in ficha header row.")
    ids = [value for _, value in found]
    if len(ids) != len(set(ids)):
        raise ValueError(f"Duplicate COES equipment IDs in ficha header: {ids}")
    return found


def _section_heading(row: list[str]) -> str:
    first, second = _cell(row, 0), _cell(row, 1)
    if first.isdigit() and second and not any(_cell(row, i) for i in range(2, len(row))):
        return second
    return ""


def _attribute_parts(row: list[str], max_pair_start: int) -> tuple[list[str], list[str]]:
    codes, labels = [], []
    for code_col in range(1, max_pair_start + 1, 2):
        code, label = _cell(row, code_col), _cell(row, code_col + 1)
        if code or label:
            if label:
                labels.append(label)
            if code:
                codes.append(code)
    return codes, labels


def _field_records(
    rows: list[list[str]], kind: str, value_columns: list[tuple[int, int]],
    entity_meta: dict[str, Any], source_file: str, source_hash: str,
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    section = ""
    max_pair_start = 3 if kind == "central" else 5
    for row_number, row in enumerate(rows[6:], start=7):
        heading = _section_heading(row)
        if heading:
            section = heading
            continue
        codes, labels = _attribute_parts(row, max_pair_start)
        if not labels:
            continue
        label_path = " > ".join(([section] if section else []) + labels)
        code_path = " > ".join(codes)
        attribute_label = labels[-1]
        field_key = f"{kind}__{_slug(section)}__{_slug('_'.join(codes))}__{_slug('_'.join(labels))}"
        unit_col = 5 if kind == "central" else 7
        unit_value = _cell(row, unit_col)
        for column_index, entity_id in value_columns:
            raw = _cell(row, column_index)
            numeric_text = raw.replace(",", ".")
            numeric = float(numeric_text) if NUMERIC_RE.fullmatch(numeric_text) else None
            null_flag = raw.casefold() in NULL_TOKENS
            records.append({
                **entity_meta,
                "entity_id": int(entity_id),
                "entity_type": kind,
                "section": section,
                "code_path": code_path,
                "attribute_label": attribute_label,
                "attribute_path": label_path,
                "field_key": field_key,
                "declared_unit": unit_value,
                "raw_value": raw,
                "value_numeric_candidate": numeric,
                "value_status": "SOURCE_PLACEHOLDER_OR_EMPTY" if null_flag else (
                    "NUMERIC_CANDIDATE" if numeric is not None else "TEXT_CANDIDATE"
                ),
                "source_file": source_file,
                "source_sha256": source_hash,
                "source_row_number": row_number,
            })
    return records


def _wide_dimension(long_frame: pd.DataFrame, entity_id_column: str, metadata_columns: list[str]) -> pd.DataFrame:
    if long_frame.empty:
        return pd.DataFrame(columns=[entity_id_column, *metadata_columns])
    metadata = long_frame.groupby(entity_id_column, as_index=False, sort=True)[metadata_columns].first()
    conflicts = long_frame.groupby([entity_id_column, "field_key"])["raw_value"].nunique(dropna=False)
    if (conflicts > 1).any():
        examples = conflicts[conflicts > 1].head(10).to_dict()
        raise ValueError(f"Conflicting repeated ficha attribute keys; examples={examples}")
    values = long_frame.drop_duplicates([entity_id_column, "field_key"])[
        [entity_id_column, "field_key", "raw_value"]
    ]
    wide = values.pivot(index=entity_id_column, columns="field_key", values="raw_value").reset_index()
    wide.columns.name = None
    return metadata.merge(wide, on=entity_id_column, how="left", validate="one_to_one")


def _outputs_valid(output_dir: Path, manifest_path: Path, input_records: list[dict[str, Any]],
                   expected_central_ids: set[int] | None) -> bool:
    if not manifest_path.is_file():
        return False
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("input_files") != input_records:
            return False
        if expected_central_ids is not None and set(manifest.get("central_ids", [])) != expected_central_ids:
            return False
        outputs = manifest.get("outputs", [])
        if not outputs:
            return False
        for item in outputs:
            path = output_dir / item["path"]
            if (not path.is_file() or path.stat().st_size != item["bytes"]
                    or sha256_file(path) != item["sha256"]):
                return False
        return True
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return False


def ingest_technical_sheet_exports(
    input_dir: str | Path,
    output_dir: str | Path,
    catalog_path: str | Path | None = None,
    expected_central_count: int = 77,
    force: bool = False,
) -> dict[str, Any]:
    """Parse the 77 central sheets and 77 multi-unit sheets into dimensions."""
    source = Path(input_dir).expanduser().resolve()
    output = Path(output_dir).expanduser().resolve()
    if not source.is_dir():
        raise FileNotFoundError(f"Technical-sheet CSV directory does not exist: {source}")
    files = sorted(source.glob("*.csv"))
    if len(files) != expected_central_count * 2:
        raise ValueError(
            f"Expected {expected_central_count * 2} CSV sheets (central + unit per workbook); found {len(files)}."
        )
    input_records = [
        {"path": p.name, "bytes": p.stat().st_size, "sha256": sha256_file(p)}
        for p in files
    ]
    expected_ids: set[int] | None = None
    if catalog_path:
        catalog = json.loads(Path(catalog_path).read_text(encoding="utf-8"))
        expected_ids = {int(item["id_elemento"]) for item in catalog.get("elements", [])}
        if len(expected_ids) != expected_central_count:
            raise ValueError("Catalog central count does not match expected_central_count.")

    output.mkdir(parents=True, exist_ok=True)
    manifest_path = output / "technical_sheet_exports_manifest.json"
    if not force and _outputs_valid(output, manifest_path, input_records, expected_ids):
        cached = json.loads(manifest_path.read_text(encoding="utf-8"))
        return {**cached, "status": "REUSED_VALID_CACHE", "cache_hit": True,
                "output_dir": str(output)}

    classified: dict[str, list[tuple[Path, list[list[str]]]]] = {"central": [], "unit": []}
    file_stems: dict[str, dict[str, Path]] = {}
    for path in files:
        rows = _read_rows(path)
        kind = _kind(rows, path)
        classified[kind].append((path, rows))
        prefix = path.stem.split("__", 1)[0]
        file_stems.setdefault(_normalize(prefix), {})[kind] = path

    if len(classified["central"]) != expected_central_count or len(classified["unit"]) != expected_central_count:
        raise ValueError(
            f"Expected {expected_central_count} central and unit sheets; found "
            f"{len(classified['central'])} central and {len(classified['unit'])} unit."
        )

    central_entities: list[dict[str, Any]] = []
    central_long: list[dict[str, Any]] = []
    central_by_exact_name: dict[tuple[str, str], list[dict[str, Any]]] = {}
    central_by_prefix: dict[str, list[dict[str, Any]]] = {}
    for path, rows in classified["central"]:
        ids = _header_ids(rows, 2)
        if len(ids) != 1:
            raise ValueError(f"Central ficha must contain exactly one central ID: {path.name}")
        _, central_id = ids[0]
        company_values = _first_values(rows, "Empresa", 6, 7)
        plant_values = _first_values(rows, "Central", 6, 7)
        company = company_values[0] if company_values else ""
        plant_name = plant_values[0] if plant_values else ""
        consultation = _consultation_date(rows)
        digest = sha256_file(path)
        entity = {
            "central_element_id": central_id,
            "central_name": plant_name,
            "company": company,
            "consultation_datetime": consultation,
            "ficha_type": "CENTRAL_HYDROELECTRIC",
            "source_file": path.name,
            "source_sha256": digest,
        }
        central_entities.append(entity)
        central_by_exact_name.setdefault((_normalize(company), _normalize(plant_name)), []).append(entity)
        central_by_prefix.setdefault(_normalize(path.stem.split("__", 1)[0]), []).append(entity)
        central_long.extend(_field_records(rows, "central", [(6, central_id)], entity, path.name, digest))

    central_ids = [int(item["central_element_id"]) for item in central_entities]
    if len(central_ids) != len(set(central_ids)):
        raise ValueError("Duplicate central_element_id values across central CSV sheets.")
    if expected_ids is not None:
        actual, expected = set(central_ids), expected_ids
        if actual != expected:
            raise ValueError(
                f"Central IDs differ from catalog: missing={sorted(expected-actual)}, "
                f"unexpected={sorted(actual-expected)}"
            )

    unit_entities: list[dict[str, Any]] = []
    unit_long: list[dict[str, Any]] = []
    unit_source_records: list[dict[str, Any]] = []
    for path, rows in classified["unit"]:
        header_ids = _header_ids(rows, 8)
        prefix = _normalize(path.stem.split("__", 1)[0])
        parent_candidates = central_by_prefix.get(prefix, [])
        if len(parent_candidates) != 1:
            company_values = _first_values(rows, "Empresa", 8, len(rows[4]))
            plant_values = _first_values(rows, "Central", 8, len(rows[4]))
            exact_key = (_normalize(company_values[0] if company_values else ""),
                         _normalize(plant_values[0] if plant_values else ""))
            parent_candidates = central_by_exact_name.get(exact_key, [])
        if len(parent_candidates) != 1:
            raise ValueError(
                f"Cannot uniquely pair unit sheet {path.name} to a central ficha; "
                f"prefix_matches={len(central_by_prefix.get(prefix, []))}."
            )
        parent = parent_candidates[0]
        central_id = int(parent["central_element_id"])
        header_columns = [column for column, _ in header_ids]
        company = _values_for_columns(rows, "Empresa", header_columns)
        unit_labels = _values_for_columns(rows, "Código de la Unidad", header_columns)
        consultation = _consultation_date(rows)
        digest = sha256_file(path)
        if any(not value for value in unit_labels):
            raise ValueError(f"One or more unit IDs have no COES unit label in {path.name}.")
        for (column_index, unit_id), unit_label in zip(header_ids, unit_labels):
            unit_code = unit_label.split("(", 1)[0].strip()
            unit_entity = {
                "central_element_id": central_id,
                "central_name": parent["central_name"],
                "company": company[header_columns.index(column_index)] or parent["company"],
                "unit_element_id": int(unit_id),
                "unit_name": unit_label,
                "unit_code_candidate": unit_code,
                "consultation_datetime": consultation,
                "ficha_type": "GENERATING_UNIT",
                "source_file": path.name,
                "source_sha256": digest,
            }
            unit_entities.append(unit_entity)
            unit_long.extend(_field_records(
                rows, "unit", [(column_index, int(unit_id))], unit_entity, path.name, digest
            ))
        unit_source_records.append({"source_file": path.name, "central_element_id": central_id,
                                    "unit_ids": [int(value) for _, value in header_ids]})

    unit_ids = [int(item["unit_element_id"]) for item in unit_entities]
    if len(unit_ids) != len(set(unit_ids)):
        duplicates = pd.Series(unit_ids).value_counts()
        raise ValueError(f"Unit element IDs are not globally unique: {duplicates[duplicates>1].index.tolist()}")

    central_meta_columns = ["central_name", "company", "consultation_datetime", "ficha_type", "source_file", "source_sha256"]
    unit_meta_columns = ["central_element_id", "central_name", "company", "unit_name", "unit_code_candidate", "consultation_datetime", "ficha_type", "source_file", "source_sha256"]
    central_long_frame = pd.DataFrame(central_long)
    unit_long_frame = pd.DataFrame(unit_long)
    central_dimension = _wide_dimension(central_long_frame, "entity_id", central_meta_columns)
    central_dimension = central_dimension.rename(columns={"entity_id": "central_element_id"})
    unit_dimension = _wide_dimension(unit_long_frame, "entity_id", unit_meta_columns)
    unit_dimension = unit_dimension.rename(columns={"entity_id": "unit_element_id"})
    dictionary = pd.concat([
        central_long_frame.assign(entity_type="central")[["entity_type", "field_key", "section", "code_path", "attribute_label", "attribute_path", "declared_unit"]],
        unit_long_frame.assign(entity_type="unit")[["entity_type", "field_key", "section", "code_path", "attribute_label", "attribute_path", "declared_unit"]],
    ], ignore_index=True).drop_duplicates(["entity_type", "field_key", "declared_unit"])

    outputs = {
        "central_dimension.csv": central_dimension,
        "unit_dimension.csv": unit_dimension,
        "central_attributes_long.csv": central_long_frame,
        "unit_attributes_long.csv": unit_long_frame,
        "attribute_dictionary.csv": dictionary,
    }
    output_records = []
    for name, frame in outputs.items():
        target = output / name
        temporary = target.with_suffix(target.suffix + ".tmp")
        frame.to_csv(temporary, index=False, encoding="utf-8-sig")
        os.replace(temporary, target)
        output_records.append({"path": name, "bytes": target.stat().st_size, "sha256": sha256_file(target)})

    manifest = {
        "dataset_id": "P02_COES_TECHNICAL_SHEET_CSV_DIMENSIONS",
        "status": "EXTRACTED_STATIC_SNAPSHOT_NOT_HISTORICALLY_VINTAGED",
        "input_dir": str(source),
        "input_file_count": len(files),
        "input_files": input_records,
        "central_count": len(central_dimension),
        "unit_count": len(unit_dimension),
        "central_ids": sorted(central_ids),
        "unit_ids": sorted(unit_ids),
        "unit_sheet_parent_pairs": unit_source_records,
        "central_attribute_rows": len(central_long_frame),
        "unit_attribute_rows": len(unit_long_frame),
        "central_attribute_fields": int(central_long_frame["field_key"].nunique()),
        "unit_attribute_fields": int(unit_long_frame["field_key"].nunique()),
        "consultation_dates": sorted({str(item["consultation_datetime"]) for item in central_entities + unit_entities if item["consultation_datetime"]}),
        "outputs": output_records,
        "static_predictors_authorized": False,
        "historical_availability_verified": False,
        "physical_meter_identity_verified": False,
        "measurement_boundary_verified": False,
        "policy": "RAW_VALUES_PRESERVED; SNAPSHOT_ONLY; NO_IMPUTATION; NO_FUZZY_IDENTITY; NO_HISTORICAL_ASOF_PROMOTION",
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {**manifest, "status": "BUILT", "cache_hit": False, "output_dir": str(output)}
