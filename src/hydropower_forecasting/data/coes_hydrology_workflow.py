"""Orchestrate the COES SICOES historical hydrology raw-import workflow."""
from __future__ import annotations

import csv
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml


EXPECTED_WORKBOOK_STEMS = {
    "2018-2021_Caudal",
    "2022-2026_Caudal",
    "2018-2020_Volumen",
    "2021-2023_Volumen",
    "2024-2026_Volumen",
}


class COESHydrologyWorkflowError(RuntimeError):
    """COES historical hydrology import/validation workflow failed."""


def _resolve(root: Path, value: str | Path) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else root / path


def _run(
    command: list[str],
    root: Path,
    accepted_codes: tuple[int, ...],
    *,
    parse_json: bool = True,
) -> dict[str, Any]:
    process = subprocess.run(
        command, cwd=root, text=True, capture_output=True,
        encoding="utf-8", errors="replace",
    )
    if process.returncode not in accepted_codes:
        raise COESHydrologyWorkflowError(
            f"Command failed with code {process.returncode}: {' '.join(command)}\n"
            f"stdout: {process.stdout[-3000:]}\nstderr: {process.stderr[-3000:]}"
        )
    if not parse_json:
        return {
            "status": "COMMAND_COMPLETED",
            "stdout_tail": process.stdout[-2000:],
            "stderr_tail": process.stderr[-2000:],
        }
    try:
        payload = json.loads(process.stdout) if process.stdout.strip() else {}
    except json.JSONDecodeError as exc:
        raise COESHydrologyWorkflowError(
            f"Command did not return JSON: {' '.join(command)}\n{process.stdout[-2000:]}"
        ) from exc
    if not isinstance(payload, dict):
        raise COESHydrologyWorkflowError("COES hydrology command must return a JSON object.")
    return payload


def _resolve_manifest_local_path(value: str, root: Path, fallback: Path) -> Path:
    candidate = Path(value).expanduser() if value else fallback
    if not candidate.is_absolute():
        candidate = root / candidate
    if candidate.is_file():
        return candidate.resolve()
    portable = fallback if fallback.is_absolute() else root / fallback
    return portable.resolve()


def _validate_conversion_manifest(
    manifest_path: Path,
    root: Path,
) -> tuple[bool, dict[str, Any]]:
    if not manifest_path.is_file():
        return False, {"reason": "CONVERSION_MANIFEST_NOT_FOUND"}
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        files = manifest.get("files") if isinstance(manifest, dict) else None
        if not isinstance(files, list):
            return False, {"reason": "MANIFEST_FILES_ARRAY_MISSING"}
        by_stem = {
            Path(str(item.get("source_filename") or "")).stem: item
            for item in files if isinstance(item, dict)
        }
        missing = sorted(EXPECTED_WORKBOOK_STEMS - set(by_stem))
        if missing:
            return False, {"reason": "EXPECTED_SOURCE_WORKBOOKS_MISSING", "missing": missing}

        errors: list[dict[str, str]] = []
        for stem in sorted(EXPECTED_WORKBOOK_STEMS):
            source = by_stem[stem]
            filename = str(source.get("source_filename") or "")
            original = _resolve_manifest_local_path(
                str(source.get("preserved_original_path") or ""),
                root,
                Path("data/raw/coes/hydrology/xlsx") / filename,
            )
            expected_xlsx_sha = str(source.get("source_sha256") or "").lower()
            if not original.is_file() or len(expected_xlsx_sha) != 64:
                errors.append({"file": filename, "kind": "original_missing_or_manifest_hash_missing"})
                continue
            digest = hashlib.sha256(original.read_bytes()).hexdigest()
            if digest != expected_xlsx_sha:
                errors.append({"file": filename, "kind": "original_sha256_mismatch"})

            sheets = source.get("sheets")
            if not isinstance(sheets, list) or not sheets:
                errors.append({"file": filename, "kind": "sheet_manifest_missing"})
                continue
            for sheet in sheets:
                csv_name = Path(str(sheet.get("csv_path") or "")).name
                csv_path = _resolve_manifest_local_path(
                    str(sheet.get("csv_path") or ""),
                    root,
                    Path("data/raw/coes/hydrology/csv") / csv_name,
                )
                expected_csv_sha = str(sheet.get("csv_sha256") or "").lower()
                if not csv_path.is_file() or len(expected_csv_sha) != 64:
                    errors.append({"file": csv_name, "kind": "csv_missing_or_manifest_hash_missing"})
                elif hashlib.sha256(csv_path.read_bytes()).hexdigest() != expected_csv_sha:
                    errors.append({"file": csv_name, "kind": "csv_sha256_mismatch"})

                numeric_cells_text = str(sheet.get("numeric_cells_path") or "").strip()
                numeric_cells_sha = str(sheet.get("numeric_cells_sha256") or "").lower()
                if not numeric_cells_text or len(numeric_cells_sha) != 64:
                    errors.append({
                        "file": csv_name,
                        "kind": "numeric_cell_type_sidecar_missing_from_manifest",
                    })
                else:
                    numeric_cells_name = Path(numeric_cells_text).name
                    numeric_cells_path = _resolve_manifest_local_path(
                        numeric_cells_text,
                        root,
                        Path("data/raw/coes/hydrology/csv") / numeric_cells_name,
                    )
                    if not numeric_cells_path.is_file():
                        errors.append({
                            "file": numeric_cells_name,
                            "kind": "numeric_cell_type_sidecar_missing",
                        })
                    elif hashlib.sha256(numeric_cells_path.read_bytes()).hexdigest() != numeric_cells_sha:
                        errors.append({
                            "file": numeric_cells_name,
                            "kind": "numeric_cell_type_sidecar_sha256_mismatch",
                        })
        if errors:
            return False, {"reason": "MANIFEST_SOURCE_INTEGRITY_FAILED", "errors": errors}
        return True, {
            "reason": "MANIFEST_AND_ALL_SOURCE_CHECKSUMS_VALID",
            "workbook_count": len(EXPECTED_WORKBOOK_STEMS),
        }
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        return False, {"reason": f"{type(exc).__name__}: {exc}"}


def _reusable_daily_manifest(
    path: Path,
    root: Path,
    conversion_manifest_path: Path,
) -> dict[str, Any] | None:
    """Reuse daily outputs only when datasets and duplicate-lineage audits are complete."""
    if not path.is_file():
        return None
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
        source_manifest_sha = hashlib.sha256()
        with conversion_manifest_path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                source_manifest_sha.update(block)
        if manifest.get("conversion_manifest_sha256") != source_manifest_sha.hexdigest():
            return None
        datasets = manifest.get("datasets")
        if not isinstance(datasets, list) or not datasets:
            return None

        required_audit_fields = {
            "observation_date",
            "measurement_point_code",
            "occurrence_count",
            "extra_duplicate_rows",
            "reconciliation_status",
            "unique_numeric_values_json",
            "source_lineage_json",
        }
        for dataset in datasets:
            if int(dataset.get("rows", 0) or 0) <= 0:
                continue
            output_text = str(dataset.get("output_path") or "").strip()
            expected_sha = str(dataset.get("output_sha256") or "").strip().lower()
            expected_bytes = int(dataset.get("output_bytes", -1))
            if not output_text or len(expected_sha) != 64:
                return None
            output_path = Path(output_text).expanduser()
            if not output_path.is_absolute():
                output_path = root / output_path
            if (
                not output_path.is_file()
                or output_path.stat().st_size != expected_bytes
            ):
                return None
            digest = hashlib.sha256()
            with output_path.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
            if digest.hexdigest() != expected_sha:
                return None

            # Older daily manifests predate the duplicate-lineage audit. They must
            # be rebuilt once; reusing their data files would silently skip the new
            # mandatory reconciliation deliverable.
            audit_text = str(
                dataset.get("duplicate_reconciliation_report") or ""
            ).strip()
            audit_sha = str(
                dataset.get("duplicate_reconciliation_report_sha256") or ""
            ).strip().lower()
            if not audit_text or len(audit_sha) != 64:
                return None
            audit_path = Path(audit_text).expanduser()
            if not audit_path.is_absolute():
                audit_path = root / audit_path
            if not audit_path.is_file():
                return None
            audit_digest = hashlib.sha256()
            with audit_path.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    audit_digest.update(block)
            if audit_digest.hexdigest() != audit_sha:
                return None
            if int(dataset.get("source_rows_deduplicated", -1)) != 0:
                return None
            with audit_path.open("r", encoding="utf-8-sig", newline="") as stream:
                reader = csv.DictReader(stream)
                if not required_audit_fields.issubset(set(reader.fieldnames or [])):
                    return None

        manifest["execution_status"] = "REUSED_VALID_DAILY_MANIFEST"
        return manifest
    except (OSError, ValueError, TypeError, json.JSONDecodeError, csv.Error):
        return None


def run_coes_hydrology_workflow(
    root: str | Path,
    config_path: str | Path,
    *,
    python_executable: str | None = None,
    source_dir_override: str | Path | None = None,
) -> dict[str, Any]:
    root = Path(root).expanduser().resolve()
    config_path = _resolve(root, config_path).resolve()
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    if not isinstance(config, dict):
        raise COESHydrologyWorkflowError("Workflow configuration must be a YAML mapping.")
    python = python_executable or sys.executable

    source_dir = (
        Path(source_dir_override).expanduser().resolve()
        if source_dir_override is not None
        else _resolve(root, config["source_dir"])
    )
    conversion_manifest = _resolve(root, config["conversion_manifest"])
    inventory_dir = _resolve(root, config["inventory_dir"])
    inventory_json = inventory_dir / "coes_hydrology_raw_inventory.json"
    inventory_csv = inventory_dir / "coes_hydrology_sheet_inventory.csv"
    daily_output_dir = _resolve(root, config["daily_output_dir"])
    daily_manifest = daily_output_dir / "coes_hydrology_daily_build_manifest.json"

    converter = root / "scripts/convert_coes_hydrology_xlsx_to_csv.py"
    inventory_script = root / "scripts/inventory_coes_hydrology_exports.py"
    daily_builder = root / "scripts/build_coes_hydrology_daily_long.py"
    manifest_valid, manifest_validation = _validate_conversion_manifest(
        conversion_manifest, root
    )
    conversion_ready = manifest_valid
    conversion_result: dict[str, Any] = {
        "status": "REUSED_EXISTING_CONVERSION_MANIFEST" if manifest_valid else "CONVERSION_MANIFEST_REBUILD_REQUIRED",
        "validation": manifest_validation,
    }
    if not manifest_valid:
        if source_dir.is_dir():
            backup_path = None
            if conversion_manifest.is_file():
                previous_sha = hashlib.sha256(conversion_manifest.read_bytes()).hexdigest()
                backup_path = conversion_manifest.with_name(
                    f"{conversion_manifest.stem}.stale-{previous_sha[:12]}{conversion_manifest.suffix}"
                )
                if not backup_path.exists():
                    shutil.copy2(conversion_manifest, backup_path)
            conversion_result = _run([
                python, str(converter),
                "--source-dir", str(source_dir),
                "--project-root", str(root),
            ], root, (0,), parse_json=False)
            conversion_ready, post_validation = _validate_conversion_manifest(
                conversion_manifest, root
            )
            conversion_result.update({
                "status": (
                    "REBUILT_AND_VERIFIED"
                    if conversion_ready
                    else "REBUILD_COMPLETED_BUT_MANIFEST_FAILED_VALIDATION"
                ),
                "previous_manifest_backup": str(backup_path) if backup_path else None,
                "previous_manifest_validation": manifest_validation,
                "validation": post_validation,
            })
        else:
            conversion_result = {
                "status": "HOLD_CONVERSION_MANIFEST_INVALID_SOURCE_DIRECTORY_MISSING",
                "source_dir": str(source_dir),
                "previous_manifest_validation": manifest_validation,
                "conversion_manifest": str(conversion_manifest),
                "gold_authorized": False,
                "training_authorized": False,
            }
    
    inventory_result: dict[str, Any] = {"status": "SKIPPED_INVENTORY_SCRIPT_NOT_FOUND"}
    if conversion_ready and inventory_script.is_file():
        inventory_result = _run([
            python, str(inventory_script),
            "--manifest", str(conversion_manifest),
            "--output-dir", str(inventory_dir),
            "--project-root", str(root),
        ], root, (0, 1))

    inventory_report = {}
    if conversion_ready and inventory_json.is_file():
        inventory_report = json.loads(inventory_json.read_text(encoding="utf-8"))

    daily_result: dict[str, Any] = {"status": "HOLD_CONVERSION_MANIFEST_NOT_FOUND"}
    daily_manifest_doc = {}
    if conversion_ready and conversion_manifest.is_file() and daily_builder.is_file():
        cached_daily = _reusable_daily_manifest(
            daily_manifest, root, conversion_manifest
        )
        if cached_daily is not None:
            daily_manifest_doc = cached_daily
            daily_result = {
                "status": cached_daily.get("status", "REUSED_VALID_DAILY_MANIFEST"),
                "execution_status": "REUSED_VALID_DAILY_MANIFEST",
                "manifest": str(daily_manifest),
            }
        else:
            daily_result = _run([
                python, str(daily_builder),
                "--manifest", str(conversion_manifest),
                "--output-dir", str(daily_output_dir),
                "--project-root", str(root),
            ], root, (0, 1))
            if daily_manifest.is_file():
                daily_manifest_doc = json.loads(daily_manifest.read_text(encoding="utf-8"))
    elif not daily_builder.is_file():
        daily_result = {"status": "FAIL_DAILY_BUILDER_SCRIPT_NOT_FOUND"}

    if daily_manifest_doc:
        datasets = daily_manifest_doc.get("datasets", [])
        status = daily_manifest_doc.get("status", daily_result.get("status", "HOLD"))
    else:
        datasets = []
        status = "HOLD"

    report = {
        "workflow_version": "1.0.0",
        "status": status,
        "source_dir": str(source_dir),
        "conversion_manifest": str(conversion_manifest),
        "conversion": conversion_result,
        "inventory": inventory_result,
        "inventory_report": {
            "status": inventory_report.get("status", inventory_result.get("status")),
            "source_file_count": inventory_report.get("source_file_count", 0),
            "sheet_count": inventory_report.get("sheet_count", 0),
            "xlsx_originals_verified": inventory_report.get("xlsx_originals_verified", 0),
            "csv_sheets_verified": inventory_report.get("csv_sheets_verified", 0),
            "caudal_candidate_data_rows": inventory_report.get("caudal_candidate_data_rows", 0),
            "volumen_candidate_data_rows": inventory_report.get("volumen_candidate_data_rows", 0),
            "missing_expected_files": inventory_report.get("missing_expected_files", []),
            "hash_errors": inventory_report.get("hash_errors", []),
        },
        "daily_build": {
            "status": daily_result.get("status"),
            "manifest": str(daily_manifest) if daily_manifest.is_file() else None,
            "datasets": datasets,
            "integrity_errors": daily_manifest_doc.get("integrity_errors", []),
            "filename_vs_report_period_warnings": daily_manifest_doc.get(
                "filename_vs_report_period_warnings", []
            ),
            "gold_authorized": daily_manifest_doc.get("gold_authorized", False),
            "training_authorized": daily_manifest_doc.get("training_authorized", False),
        },
        "outputs": {
            "inventory_json": str(inventory_json) if inventory_json.is_file() else None,
            "inventory_csv": str(inventory_csv) if inventory_csv.is_file() else None,
            "daily_output_dir": str(daily_output_dir),
        },
        "source_policy": {
            "xlsx_originals_modified": False,
            "source_semantics_verified": False,
            "measurement_points_aggregated": False,
            "gold_authorized": False,
            "training_authorized": False,
        },
    }
    report_path = _resolve(root, config.get(
        "workflow_report", "outputs/coes_hydrology_ingestion/workflow_report.json"
    ))
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    report["report_path"] = str(report_path)
    return report
