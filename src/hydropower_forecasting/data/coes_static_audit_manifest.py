"""Create a SHA-256 manifest for the COES central technical-sheet audit."""
from __future__ import annotations

import hashlib
import json
import platform
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd


class StaticAuditManifestError(ValueError):
    """Static ficha audit artifacts are incomplete or inconsistent."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _record(path: Path, root: Path) -> dict[str, Any]:
    resolved = path.resolve()
    return {
        "path": resolved.relative_to(root.resolve()).as_posix(),
        "bytes": resolved.stat().st_size,
        "sha256": sha256_file(resolved),
    }


def _git_revision(root: Path) -> str:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=root,
            text=True,
            capture_output=True,
            check=True,
        )
        return result.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "UNAVAILABLE"


def build_static_audit_manifest(
    *,
    root: str | Path,
    cohort_config: str | Path = "configs/coes_hydro_technical_sheets.json",
    raw_dir: str | Path = "data/raw/coes/technical_sheets",
    audit_dir: str | Path = "data/interim/coes/technical_sheets",
    csv_output_dir: str | Path = "data/interim/coes/technical_sheet_exports",
    output_dir: str | Path = "outputs/coes_static_ficha_audit",
    acquisition_parameters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    root = Path(root).expanduser().resolve()

    def resolve(value: str | Path) -> Path:
        candidate = Path(value).expanduser()
        return candidate if candidate.is_absolute() else root / candidate

    cohort_path = resolve(cohort_config)
    raw_path = resolve(raw_dir)
    audit_path = resolve(audit_dir)
    csv_path = resolve(csv_output_dir)
    output_path = resolve(output_dir)
    for path in (cohort_path, raw_path):
        if not path.exists():
            raise FileNotFoundError(path)
    cohort = json.loads(cohort_path.read_text(encoding="utf-8"))
    expected_centrals = len(cohort.get("elements", []))
    if expected_centrals < 1:
        raise StaticAuditManifestError("COES central seed inventory is empty.")

    legacy_json_files = sorted(
        path for path in raw_path.rglob("*.json")
        if path.stem.removeprefix("coes_hydro_").isdigit()
    )
    csv_files = sorted(path for path in raw_path.glob("*.csv") if path.is_file())
    if legacy_json_files:
        mode = "LEGACY_JSON_STATIC_AUDIT"
        profile_path = audit_path / "coes_hydro_central_ficha_profile_summary.json"
        assessment_path = audit_path / "coes_hydro_static_assessment_summary.json"
        legacy_outputs = [
            audit_path / "coes_hydro_central_ficha_coverage.csv",
            audit_path / "coes_hydro_central_ficha_assessment.csv",
            audit_path / "coes_hydro_static_feature_shortlist.csv",
            profile_path,
            assessment_path,
            raw_path / "acquisition_static_summary.json",
        ]
        missing_legacy = [path for path in legacy_outputs if not path.is_file()]
        extraction_summary_path = audit_path / "extraction_summary.json"

        if not missing_legacy:
            profile = json.loads(profile_path.read_text(encoding="utf-8"))
            assessment = json.loads(assessment_path.read_text(encoding="utf-8"))
            if (
                profile.get("central_rows") != expected_centrals
                or profile.get("technical_variables") != 44
                or assessment.get("variables_assessed") != 44
            ):
                raise StaticAuditManifestError(
                    "Legacy JSON static audit population/attribute count differs from the seed contract."
                )
            acquisition = json.loads(
                (raw_path / "acquisition_static_summary.json").read_text(encoding="utf-8")
            )
            unit_count = int(acquisition.get("extraction", {}).get("discovered_units", 0) or 0)
            unit_status = "DISCOVERED" if unit_count else "INCOMPLETE_UNIT_DISCOVERY"
            raw_records = [_record(path, root) for path in legacy_json_files]
            audit_records = [_record(path, root) for path in legacy_outputs]
            cohort_summary = {
                "expected_centrals": expected_centrals,
                "central_rows": int(profile["central_rows"]),
                "unique_central_ids": int(profile["central_id_unique"]),
                "population_status": profile["population_status"],
                "expected_attributes": 44,
                "attributes_assessed": int(assessment["variables_assessed"]),
            }
            decision_counts = assessment.get("decisions", {})
            coverage_bands = profile.get("coverage_bands", {})
            target_status = assessment.get("target_status", "TARGET_HOLD")
            approved_candidates = int(assessment.get("approved_candidates", 0))
        elif extraction_summary_path.is_file():
            # Current acquisition path: immutable central JSON -> structural long
            # form extraction. This is deliberately not the retired 44-attribute
            # wide-ficha assessment and must never approve predictors or training.
            extraction = json.loads(
                extraction_summary_path.read_text(encoding="utf-8")
            )
            extracted_files = int(extraction.get("files_extracted", 0) or 0)
            failed_files = int(extraction.get("files_failed", 0) or 0)
            unique_elements = int(extraction.get("unique_elements", 0) or 0)
            expected_elements = int(extraction.get("expected_catalog_elements", 0) or 0)
            if (
                extraction.get("status") != "EXTRACTED_REQUIRES_ENGINEERING_REVIEW"
                or failed_files != 0
                or extracted_files != expected_centrals
                or unique_elements != expected_centrals
                or expected_elements != expected_centrals
                or extraction.get("missing_catalog_element_ids")
                or extraction.get("unexpected_element_ids")
            ):
                raise StaticAuditManifestError(
                    "Current JSON extraction did not meet the 77-central source-identity contract: "
                    + json.dumps({
                        "status": extraction.get("status"),
                        "files_extracted": extracted_files,
                        "files_failed": failed_files,
                        "unique_elements": unique_elements,
                        "expected_catalog_elements": expected_elements,
                        "missing_catalog_element_ids": extraction.get("missing_catalog_element_ids"),
                        "unexpected_element_ids": extraction.get("unexpected_element_ids"),
                    }, ensure_ascii=False)
                )

            extraction_outputs = [
                extraction_summary_path,
                audit_path / "coes_hydro_technical_items_long.csv",
                audit_path / "coes_hydro_equipment_long.csv",
                audit_path / "coes_hydro_ficha_metadata.csv",
                audit_path / "coes_hydro_extraction_errors.csv",
            ]
            missing_outputs = [
                path for path in extraction_outputs
                if not path.is_file() or path.stat().st_size == 0
            ]
            if missing_outputs:
                raise StaticAuditManifestError(
                    "Current JSON extraction is missing structural outputs: "
                    + json.dumps([str(path) for path in missing_outputs])
                )

            metadata_path = audit_path / "coes_hydro_ficha_metadata.csv"
            metadata = pd.read_csv(metadata_path, dtype={"element_id": "string"})
            if "element_id" not in metadata.columns or len(metadata) != expected_centrals:
                raise StaticAuditManifestError(
                    "Extracted ficha metadata does not contain exactly one row per expected central."
                )
            central_ids = metadata["element_id"].dropna().astype(str).str.strip()
            if central_ids.nunique() != expected_centrals or (central_ids == "").any():
                raise StaticAuditManifestError(
                    "Extracted ficha metadata contains missing or duplicated central IDs."
                )

            unit_count = 0
            unit_status = "CENTRAL_EQUIPMENT_EXTRACTED_UNIT_FICHA_NOT_VALIDATED"
            raw_records = [_record(path, root) for path in legacy_json_files]
            audit_records = [_record(path, root) for path in extraction_outputs]
            cohort_summary = {
                "expected_centrals": expected_centrals,
                "central_rows": int(len(metadata)),
                "unique_central_ids": int(central_ids.nunique()),
                "population_status": "MATCHES_EXPECTED_SOURCE_IDENTITY",
                "technical_sheet_json_files_extracted": extracted_files,
                "technical_item_rows": int(extraction.get("item_rows", 0) or 0),
                "equipment_rows": int(extraction.get("equipment_rows", 0) or 0),
                "ficha_metadata_rows": int(extraction.get("metadata_rows", 0) or 0),
                "failed_source_files": failed_files,
            }
            decision_counts = {}
            coverage_bands = {}
            target_status = "TARGET_HOLD"
            approved_candidates = 0
            profile = {}
            assessment = {}
            mode = "STRUCTURAL_JSON_LONGFORM_AUDIT"
        else:
            raise StaticAuditManifestError(
                "Legacy JSON assessment outputs are absent and no current extraction_summary.json "
                "is available. Missing legacy outputs: "
                + json.dumps([str(path) for path in missing_legacy])
            )
    else:
        mode = "TECHNICAL_SHEET_CSV_AUDIT"
        csv_manifest_path = csv_path / "technical_sheet_exports_manifest.json"
        if not csv_manifest_path.is_file():
            raise StaticAuditManifestError(
                "No central JSON RAW and no technical-sheet CSV extraction manifest found."
            )
        csv_manifest = json.loads(csv_manifest_path.read_text(encoding="utf-8"))
        input_count = int(csv_manifest.get("input_file_count", 0))
        central_count = int(csv_manifest.get("central_count", 0))
        unit_count = int(csv_manifest.get("unit_count", 0))
        if input_count != expected_centrals * 2 or central_count != expected_centrals or unit_count < 1:
            raise StaticAuditManifestError(
                "Technical-sheet CSV manifest does not satisfy the central/unit population contract."
            )
        raw_records = [_record(path, root) for path in csv_files]
        if len(raw_records) != expected_centrals * 2:
            raise StaticAuditManifestError(
                f"Expected {expected_centrals * 2} input CSV files, found {len(raw_records)}."
            )
        audit_files = [csv_manifest_path]
        for name in (
            "central_dimension.csv", "unit_dimension.csv",
            "central_attributes_long.csv", "unit_attributes_long.csv",
            "attribute_dictionary.csv",
        ):
            item = csv_path / name
            if not item.is_file():
                raise StaticAuditManifestError(f"Required extracted static dimension is missing: {item}")
            audit_files.append(item)
        audit_records = [_record(path, root) for path in audit_files]
        cohort_summary = {
            "expected_centrals": expected_centrals,
            "central_rows": central_count,
            "generating_units": unit_count,
            "technical_sheet_csv_inputs": input_count,
            "central_attribute_fields": csv_manifest.get("central_attribute_fields"),
            "unit_attribute_fields": csv_manifest.get("unit_attribute_fields"),
        }
        decision_counts = {}
        coverage_bands = {}
        target_status = "TARGET_HOLD"
        approved_candidates = 0
        profile = {}
        assessment = {}

    code_candidates = [
        cohort_path,
        root / "configs/coes_hydro_technical_sheets.json",
        root / "scripts/acquire_coes_hydro_static.py",
        root / "scripts/profile_coes_central_ficha.py",
        root / "scripts/assess_coes_central_static_features.py",
        root / "scripts/ingest_coes_technical_sheet_exports.py",
        root / "scripts/run_coes_static_ficha_audit.py",
        root / "notebooks/01_raw_bronze_silver.ipynb",
        root / "pyproject.toml",
        root / "uv.lock",
    ]
    code_records = [_record(path, root) for path in code_candidates if path.is_file()]
    output_path.mkdir(parents=True, exist_ok=True)
    manifest = {
        "experiment": "P02_COES_CENTRAL_STATIC_FICHA_AUDIT",
        "mode": mode,
        "status": "MANIFEST_BUILT",
        "created_at_utc": datetime.now(UTC).isoformat(),
        "python_version": platform.python_version(),
        "pandas_version": pd.__version__,
        "repository_revision": _git_revision(root),
        "cohort": cohort_summary,
        "parameters": acquisition_parameters or {},
        "decision_counts": decision_counts,
        "coverage_bands": coverage_bands,
        "unit_discovery": {
            "status": unit_status if mode in {
                "LEGACY_JSON_STATIC_AUDIT", "STRUCTURAL_JSON_LONGFORM_AUDIT"
            } else "CSV_UNIT_DIMENSION_EXTRACTED",
            "units_discovered": unit_count,
            "interpretation": (
                "Zero means no validated unit-ficha population; equipment rows are reported separately."
                if mode == "STRUCTURAL_JSON_LONGFORM_AUDIT" else None
            ),
        },
        "gates": {
            "target_status": target_status,
            "approved_static_features": approved_candidates,
            "static_predictors_authorized": False,
            "historical_availability_verified": False,
            "measurement_point_identity_verified": False,
            "measurement_boundary_verified": False,
            "gold_authorized": False,
            "training_authorized": False,
        },
        "raw_files": raw_records,
        "code_files": code_records,
        "audit_outputs": audit_records,
        "data_policy": {
            "raw_files_committed": False,
            "intermediate_csvs_committed": False,
            "manifest_contains_central_measurements": False,
            "original_excel_modified": False,
        },
    }
    manifest_path = output_path / "run_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    return {
        "status": "MANIFEST_BUILT",
        "mode": mode,
        "manifest": str(manifest_path.relative_to(root)),
        "raw_files_hashed": len(raw_records),
        "code_files_hashed": len(code_records),
        "audit_outputs_hashed": len(audit_records),
        "central_count": cohort_summary["central_rows"],
        "unit_count": unit_count,
        "target_status": target_status,
        "training_authorized": False,
    }
