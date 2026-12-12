"""Reconcile COES meter-point identity candidates from existing local evidence.

The command reuses existing Bronze/Silver and COES technical-sheet artifacts.
It does not modify RAW sources, download hydrology observations, validate a
physical metering boundary, or authorize Gold/training.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
DEFAULT_POINT_CATALOG_CANDIDATES = (
    Path("data/raw/coes/medidores_generacion/measurement_points.json"),
    Path("data/raw/coes/measurement_points/coes_measurement_points.json"),
    Path("data/raw/coes/measurement_point_catalogue/coes_measurement_points.json"),
)
DEFAULT_SICOES_PROFILE_CANDIDATES = (
    Path("data/interim/coes/sicoes_probe/recovered_from_html/coes_sicoes_daily_source_profiles_recovered.csv"),
    Path("data/p02-coes-sicoes-meter-list/interim/coes/sicoes_probe/coes_sicoes_daily_source_profiles.csv"),
    Path("data/interim/coes/sicoes_probe/coes_sicoes_daily_source_profiles.csv"),
    Path("data/interim/coes/sicoes_probe/coes_sicoes_daily_source_profiles_recovered.csv"),
)


def _existing_candidate(root: Path, values: tuple[Path, ...]) -> Path | None:
    existing = [
        root / value
        for value in values
        if (root / value).is_file() and (root / value).stat().st_size > 0
    ]
    return max(existing, key=lambda path: path.stat().st_mtime) if existing else None


def _run_stage(root: Path, stages: list[dict[str, Any]], name: str, args: list[str]) -> dict[str, Any]:
    command = [sys.executable, *args]
    result = subprocess.run(
        command,
        cwd=root,
        text=True,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    stage = {
        "name": name,
        "command": args,
        "return_code": result.returncode,
        "status": "SUCCESS" if result.returncode == 0 else "FAILED",
        "stdout": result.stdout,
        "stderr": result.stderr,
    }
    stages.append(stage)
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f"{name} failed (exit {result.returncode}): {detail[-3000:]}")
    return _last_json_object(result.stdout, name)


def _last_json_object(value: str, label: str) -> dict[str, Any]:
    decoder = json.JSONDecoder()
    starts = [index for index, char in enumerate(value) if char == "{"]
    for start in reversed(starts):
        try:
            payload, end = decoder.raw_decode(value[start:])
        except json.JSONDecodeError:
            continue
        if not value[start + end :].strip() and isinstance(payload, dict):
            return payload
    raise RuntimeError(f"{label} did not print a final JSON object.")


def _write_report(path: Path, report: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def run_identity_pipeline(
    root: str | Path = ROOT,
    *,
    point_catalog: str | Path | None = None,
    sicoes_profiles: str | Path | None = None,
    skip_sicoes_point_bridge: bool = False,
) -> dict[str, Any]:
    project_root = Path(root).expanduser().resolve()
    output_dir = project_root / "outputs/coes_generation_identity_pipeline"
    report_path = output_dir / "identity_pipeline_report.json"
    stages: list[dict[str, Any]] = []
    selected_point_catalog: Path | None = (
        (project_root / point_catalog).expanduser().resolve() if point_catalog else
        _existing_candidate(project_root, DEFAULT_POINT_CATALOG_CANDIDATES)
    )
    selected_sicoes_profiles: Path | None = (
        (project_root / sicoes_profiles).expanduser().resolve() if sicoes_profiles else
        _existing_candidate(project_root, DEFAULT_SICOES_PROFILE_CANDIDATES)
    )

    try:
        silver_manifest = project_root / "data/processed/coes_interval_silver_2018_2026/silver_manifest.json"
        bronze_manifest = project_root / "data/interim/coes_wide/bronze_2018_2026/bronze_manifest.json"
        if not silver_manifest.is_file() or not bronze_manifest.is_file():
            _run_stage(
                project_root, stages, "build_or_reuse_coes_bronze_silver",
                ["scripts/run_coes_interval_workflow.py"],
            )

        _run_stage(
            project_root, stages, "screen_existing_silver_series",
            ["scripts/analyze_coes_series_readiness.py"],
        )
        _run_stage(
            project_root, stages, "build_documentary_series_audit",
            ["scripts/build_coes_series_audit.py"],
        )
        _run_stage(
            project_root, stages, "build_identity_review_queue",
            ["scripts/build_coes_identity_review.py"],
        )
        _run_stage(
            project_root, stages, "attach_central_static_ficha_candidates",
            ["scripts/build_coes_series_static_bridge.py"],
        )
        _run_stage(
            project_root, stages, "attach_unit_static_ficha_candidates",
            ["scripts/build_coes_series_unit_static_bridge.py"],
        )

        if selected_point_catalog is None:
            _run_stage(
                project_root, stages, "acquire_or_reuse_point_catalogue",
                ["scripts/acquire_coes_measurement_points.py"],
            )
            selected_point_catalog = project_root / DEFAULT_POINT_CATALOG_CANDIDATES[0]
        if not selected_point_catalog.is_file():
            raise FileNotFoundError(
                f"COES measurement-point catalogue is missing: {selected_point_catalog}"
            )

        point_bridge_args = [
            "scripts/build_coes_measurement_point_bridge.py",
            "--point-catalog", str(selected_point_catalog),
        ]
        _run_stage(
            project_root, stages, "link_unit_equicodi_to_ptomedicodi",
            point_bridge_args,
        )

        sicoes_candidate_path = None
        if not skip_sicoes_point_bridge and selected_sicoes_profiles is not None:
            if not selected_sicoes_profiles.is_file():
                raise FileNotFoundError(f"SICOES profiles are missing: {selected_sicoes_profiles}")
            sicoes_result = _run_stage(
                project_root, stages, "link_unit_candidates_to_sicoes_exact_triples",
                [
                    "scripts/build_coes_sicoes_unit_point_candidate_bridge.py",
                    "--unit-bridge",
                    "data/processed/coes_series_static_bridge_2018_2026/P02_COES_series_unit_static_bridge.csv",
                    "--sicoes-profiles",
                    str(selected_sicoes_profiles),
                ],
            )
            sicoes_candidate_path = Path(
                str((sicoes_result.get("output") or {}).get("path") or "")
            )
            if not sicoes_candidate_path.is_absolute():
                sicoes_candidate_path = project_root / sicoes_candidate_path

        point_bridge_path = project_root / (
            "data/processed/coes_measurement_point_bridge_2018_2026/"
            "P02_COES_series_unit_point_candidate_bridge.csv"
        )
        reconciliation = None
        if sicoes_candidate_path is not None and sicoes_candidate_path.is_file():
            from hydropower_forecasting.data.coes_meter_point_reconciliation import (
                reconcile_point_candidates,
            )
            reconciliation = reconcile_point_candidates(
                point_bridge_path,
                sicoes_candidate_path,
                output_dir / "point_id_reconciliation",
                point_catalogue_path=selected_point_catalog,
            )
        report = {
            "dataset_id": "P02_COES_GENERATION_IDENTITY_PIPELINE",
            "status": (
                "CANDIDATE_ID_RECONCILIATION_COMPLETED_GOLD_HOLD"
                if reconciliation is not None
                else "CATALOGUE_IDENTITY_CANDIDATES_BUILT_SICOES_CROSSCHECK_SKIPPED"
            ),
            "stages": [
                {
                    "name": stage["name"],
                    "return_code": stage["return_code"],
                    "status": stage["status"],
                }
                for stage in stages
            ],
            "point_catalogue": str(selected_point_catalog),
            "sicoes_profiles": str(selected_sicoes_profiles) if selected_sicoes_profiles else None,
            "point_id_reconciliation": reconciliation,
            "physical_meter_identity_verified": False,
            "measurement_boundary_verified": False,
            "historical_validity_verified": False,
            "target_available_at_verified": False,
            "gold_authorized": False,
            "training_authorized": False,
            "limitations": [
                "Exact series-to-unit aliases are configured evidence-backed candidates, not blanket identity approvals.",
                "Exact Equicodi-to-Ptomedicodi catalogue joins identify current point candidates only.",
                "SICOES point agreement is corroborating candidate evidence and does not establish the point field's historical semantics.",
                "No point/plant measurement boundary or historical validity is promoted by this pipeline.",
            ],
            "stage_logs": stages,
            "report_path": str(report_path),
        }
        _write_report(report_path, report)
        return report
    except Exception as exc:
        report = {
            "dataset_id": "P02_COES_GENERATION_IDENTITY_PIPELINE",
            "status": "FAILED",
            "error_type": type(exc).__name__,
            "error": str(exc),
            "stages": [
                {
                    "name": stage["name"],
                    "return_code": stage["return_code"],
                    "status": stage["status"],
                }
                for stage in stages
            ],
            "stage_logs": stages,
            "point_catalogue": str(selected_point_catalog) if selected_point_catalog else None,
            "sicoes_profiles": str(selected_sicoes_profiles) if selected_sicoes_profiles else None,
            "physical_meter_identity_verified": False,
            "measurement_boundary_verified": False,
            "gold_authorized": False,
            "training_authorized": False,
            "report_path": str(report_path),
        }
        _write_report(report_path, report)
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--point-catalog", type=Path, default=None)
    parser.add_argument("--sicoes-profiles", type=Path, default=None)
    parser.add_argument("--skip-sicoes-point-bridge", action="store_true")
    args = parser.parse_args(argv)
    report = run_identity_pipeline(
        args.root,
        point_catalog=args.point_catalog,
        sicoes_profiles=args.sicoes_profiles,
        skip_sicoes_point_bridge=args.skip_sicoes_point_bridge,
    )
    print(json.dumps({
        "status": report["status"],
        "stages": report["stages"],
        "point_catalogue": report["point_catalogue"],
        "sicoes_profiles": report["sicoes_profiles"],
        "point_id_reconciliation": (
            {
                "status_counts": report["point_id_reconciliation"]["status_counts"],
                "point_identity_corroborated_candidates": report["point_id_reconciliation"]["point_identity_corroborated_candidates"],
                "direct_point_catalogue_status_counts": report["point_id_reconciliation"]["direct_point_catalogue_status_counts"],
                "sicoes_point_values_found_in_current_catalogue": report["point_id_reconciliation"]["sicoes_point_values_found_in_current_catalogue"],
                "sicoes_point_values_with_matching_unit_equicodi": report["point_id_reconciliation"]["sicoes_point_values_with_matching_unit_equicodi"],
                "sicoes_point_values_with_equicodi_mismatch": report["point_id_reconciliation"]["sicoes_point_values_with_equicodi_mismatch"],
                "matched_point_ids_reused_across_series": report["point_id_reconciliation"]["matched_point_ids_reused_across_series"],
                "output": report["point_id_reconciliation"]["output"],
                "manifest_path": report["point_id_reconciliation"]["manifest_path"],
                "report_path": report["point_id_reconciliation"]["report_path"],
            } if report.get("point_id_reconciliation") else None
        ),
        "gold_authorized": False,
        "training_authorized": False,
        "report_path": report["report_path"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
