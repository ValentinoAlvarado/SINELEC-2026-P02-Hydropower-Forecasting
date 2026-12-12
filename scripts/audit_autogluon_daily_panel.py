"""Run the mandatory daily panel QC for the AutoGluon TimeSeries profiles.

This CLI performs only validation and report persistence. It never repairs,
filters, imputes, promotes, or trains the input panel.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import pandas as pd  # noqa: E402

from hydropower_forecasting.models.timeseries_trainer import (  # noqa: E402
    _persist_quality_control,
    load_config,
    quality_control_panel,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        default="configs/experiment_daily_mwh_autogluon.yaml",
        help="Daily AutoGluon TimeSeries experiment YAML.",
    )
    parser.add_argument("--panel", default=None, help="Override data.training_table.")
    parser.add_argument("--root", default=".")
    args = parser.parse_args()

    root = Path(args.root).expanduser().resolve()
    config_path = Path(args.config).expanduser()
    if not config_path.is_absolute():
        config_path = root / config_path
    config = load_config(config_path)

    configured_panel = args.panel or config.get("data", {}).get("training_table")
    if not configured_panel:
        print(json.dumps({
            "status": "HOLD",
            "reason": "training_table_not_configured",
            "training_started": False,
        }, ensure_ascii=False, indent=2))
        return 2

    panel_path = Path(configured_panel).expanduser()
    if not panel_path.is_absolute():
        panel_path = root / panel_path
    if not panel_path.is_file():
        print(json.dumps({
            "status": "HOLD",
            "reason": "daily_multisource_training_panel_not_found",
            "panel": str(panel_path),
            "target": config.get("target", {}).get("variable"),
            "training_started": False,
        }, ensure_ascii=False, indent=2))
        return 2

    frame = pd.read_csv(panel_path, low_memory=False)
    report, diagnostics, gaps = quality_control_panel(frame, config)
    artifacts = _persist_quality_control(
        root,
        report,
        diagnostics,
        gaps,
        str(config.get("quality_control", {}).get(
            "report_root", "outputs/quality_control_daily"
        )),
    )
    result = {
        "status": report["status"],
        "model_ready": report.get("model_ready", False),
        "panel": str(panel_path),
        "rows": int(len(frame)),
        "entities": report.get("entities", 0),
        "blocking_issues": report.get("blocking_issues", []),
        "quality_control_artifacts": artifacts,
        "scientific_gates": config.get("scientific_gates", {}),
        "training_started": False,
        "policy": {
            "rows_dropped": report.get("rows_dropped", 0),
            "imputation_applied": False,
            "raw_input_modified": False,
        },
    }
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0 if report["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
