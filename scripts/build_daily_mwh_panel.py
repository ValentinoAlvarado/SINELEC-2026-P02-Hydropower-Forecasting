"""Build the primary daily MWh panel from verified COES intervals and as-of hydrology."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hydropower_forecasting.data.daily_panel import (  # noqa: E402
    DailyPanelError,
    build_daily_panel,
)
from hydropower_forecasting.models.timeseries_trainer import (  # noqa: E402
    _persist_quality_control,
    load_config,
    quality_control_panel,
)


def _write_status(status_root: Path, result: dict[str, Any]) -> Path:
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ") + "_" + uuid.uuid4().hex[:8]
    output = status_root / run_id
    output.mkdir(parents=True, exist_ok=False)
    target = output / "build_status.json"
    target.write_text(json.dumps(result, indent=2, ensure_ascii=False, default=str) + "\n",
                      encoding="utf-8")
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="configs/build_daily_mwh_panel.yaml")
    args = parser.parse_args()
    config_path = Path(args.config).expanduser()
    if not config_path.is_absolute():
        config_path = ROOT / config_path
    try:
        config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        if not isinstance(config, dict):
            raise DailyPanelError("Builder config must be a YAML mapping.")
        if config.get("enabled", True) is False:
            result = {
                "status": "HOLD",
                "reason": config.get("disabled_reason", "Legacy interval-power panel is disabled."),
                "panel_written": False,
                "training_authorized": False,
                "canonical_builder": "scripts/build_coes_gold_daily.py",
            }
            result["status_path"] = str(
                _write_status(ROOT / config.get("status_root", "outputs/daily_panel_build"), result).relative_to(ROOT)
            )
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 2
        gates = config.get("scientific_gates", {})
        failed = [name for name, approved in gates.items() if approved is not True]
        target_contract = config.get("target", {})
        for field in (
            "unit_status",
            "power_statistic_status",
            "measurement_boundary_status",
            "target_availability_semantics_status",
        ):
            if str(target_contract.get(field, "UNVERIFIED")).upper() != "VERIFIED":
                failed.append(f"target.{field}")
        source_specs = config.get("covariates", [])
        for item in source_specs:
            if str(item.get("crosswalk_status", "UNVERIFIED")).upper() != "VERIFIED":
                failed.append(f"covariates.{item.get('source_id')}.crosswalk_status")
        failed = sorted(set(failed))

        # Report data readiness even when scientific gates are still closed.
        # This avoids masking absent local inputs behind the first HOLD condition.
        paths = config.get("data", {})
        required_inputs = [
            ("approved_cohort", paths.get("cohort_file")),
            ("coes_interval_target", paths.get("interval_target_file")),
        ]
        required_inputs.extend(
            (f"covariate:{item.get('source_id', 'unknown')}", item.get("path"))
            for item in source_specs
            if item.get("required", True)
        )
        missing_inputs = []
        for label, configured_path in required_inputs:
            if not configured_path:
                missing_inputs.append({"name": label, "path": None, "reason": "path_not_configured"})
                continue
            input_path = Path(configured_path).expanduser()
            if not input_path.is_absolute():
                input_path = ROOT / input_path
            if not input_path.is_file():
                missing_inputs.append({
                    "name": label,
                    "path": str(input_path),
                    "reason": "required_file_missing",
                })

        status_root = ROOT / config.get("status_root", "outputs/daily_panel_build")
        if failed:
            result = {
                "status": "HOLD",
                "reason": "daily_panel_source_contracts_unverified",
                "unmet_gates": failed,
                "missing_inputs": missing_inputs,
                "input_readiness": "MISSING_REQUIRED_INPUTS" if missing_inputs else "REQUIRED_INPUTS_PRESENT",
                "blocking_conditions": (
                    (["scientific_gates_unmet"] if failed else [])
                    + (["required_inputs_missing"] if missing_inputs else [])
                ),
                "panel_written": False,
                "scientific_gates": gates,
            }
            result["status_path"] = str(_write_status(status_root, result).relative_to(ROOT))
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 2

        paths = config["data"]
        cohort_path = ROOT / paths["cohort_file"]
        intervals_path = ROOT / paths["interval_target_file"]
        required_paths = [cohort_path, intervals_path]
        covariate_files = {}
        for item in source_specs:
            source_path = ROOT / item["path"]
            if source_path.is_file():
                covariate_files[item["source_id"]] = pd.read_csv(source_path)
            elif item.get("required", True):
                raise FileNotFoundError(f"Required daily covariate file missing: {source_path}")
        for path in required_paths:
            if not path.is_file():
                raise FileNotFoundError(f"Required daily panel input missing: {path}")

        cohort = pd.read_csv(cohort_path, dtype={"entity_id": "string"})
        intervals = pd.read_csv(intervals_path)
        panel, report = build_daily_panel(
            cohort,
            intervals,
            covariate_files,
            source_specs,
            timezone=str(config.get("timezone", "America/Lima")),
            interval_minutes=int(config.get("target", {}).get("interval_minutes", 15)),
        )
        destination = ROOT / paths["output_file"]
        destination.parent.mkdir(parents=True, exist_ok=True)
        panel.to_csv(destination, index=False)

        experiment_config = load_config(ROOT / config["quality_control"]["experiment_config"])
        qc_report, diagnostics, calendar_gaps = quality_control_panel(
            panel, experiment_config
        )
        qc_artifacts = _persist_quality_control(
            ROOT,
            qc_report,
            diagnostics,
            calendar_gaps,
            str(config["quality_control"].get(
                "report_root", "outputs/quality_control_daily"
            )),
        )
        input_paths = {
            "builder_config": config_path,
            "approved_cohort": cohort_path,
            "coes_interval_target": intervals_path,
            **{
                f"covariate:{item['source_id']}": ROOT / item["path"]
                for item in source_specs
                if item["source_id"] in covariate_files
            },
        }
        input_provenance = {
            label: {
                "path": str(source_path.relative_to(ROOT)),
                "sha256": hashlib.sha256(source_path.read_bytes()).hexdigest(),
                "bytes": source_path.stat().st_size,
            }
            for label, source_path in input_paths.items()
        }
        status_by_qc = {
            "PASS": "BUILT_QC_PASS",
            "HOLD": "BUILT_QC_HOLD",
            "FAIL": "BUILT_QC_FAIL",
        }
        result = {
            **report,
            "status": status_by_qc[qc_report["status"]],
            "panel_build_status": "BUILT_WITH_MISSINGNESS_PRESERVED",
            "output_file": str(destination.relative_to(ROOT)),
            "output_sha256": hashlib.sha256(destination.read_bytes()).hexdigest(),
            "input_provenance": input_provenance,
            "quality_control_status": qc_report["status"],
            "quality_control_model_ready": qc_report["model_ready"],
            "quality_control_artifacts": qc_artifacts,
            "scientific_gates": gates,
            "training_authorized": False,
        }
        result["status_path"] = str(
            _write_status(status_root, result).relative_to(ROOT)
        )
        print(json.dumps(result, indent=2, ensure_ascii=False, default=str))
        return 0 if qc_report["status"] == "PASS" else 2
    except (OSError, KeyError, TypeError, ValueError, DailyPanelError) as exc:
        result = {"status": "FAIL", "reason": str(exc), "panel_written": False}
        try:
            result["status_path"] = str(
                _write_status(ROOT / "outputs/daily_panel_build", result).relative_to(ROOT)
            )
        except OSError:
            pass
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
