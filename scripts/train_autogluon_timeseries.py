"""Run one source-gated AutoGluon-TimeSeries target profile."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hydropower_forecasting.models.timeseries_trainer import (  # noqa: E402
    TimeSeriesExperimentError,
    load_config,
    run_experiment,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        default="configs/experiment_daily_mwh_autogluon.yaml",
        help="One target profile YAML. Defaults to the primary daily-MWh paper target.",
    )
    parser.add_argument(
        "--prediction-length-steps",
        type=int,
        default=None,
        help="Override the profile horizon only when listed in its preconfigured horizon set.",
    )
    parser.add_argument(
        "--all-horizons",
        action="store_true",
        help="Run every predeclared horizon sequentially from the same forecast origin.",
    )
    args = parser.parse_args()
    if args.all_horizons and args.prediction_length_steps is not None:
        parser.error("--all-horizons cannot be combined with --prediction-length-steps.")
    config_path = Path(args.config).expanduser()
    if not config_path.is_absolute():
        config_path = ROOT / config_path
    try:
        if args.all_horizons:
            config = load_config(config_path)
            horizons = (
                config.get("project", {}).get("sensitivity_horizons_steps")
                or config.get("project", {}).get("forecast_horizon_steps")
                or [config.get("model", {}).get("prediction_length_steps", 1)]
            )
            if not horizons or any(not isinstance(value, int) or value < 1 for value in horizons):
                raise TimeSeriesExperimentError("The profile has no valid predeclared horizons.")
            horizon_results = []
            for horizon in horizons:
                try:
                    horizon_results.append(
                        run_experiment(config_path, prediction_length_steps=horizon)
                    )
                except (TimeSeriesExperimentError, FileNotFoundError, ValueError) as exc:
                    horizon_results.append({
                        "status": "BLOCKED",
                        "prediction_length_steps": horizon,
                        "reason": str(exc),
                    })
            statuses = [item.get("status") for item in horizon_results]
            overall_status = (
                "COMPLETED" if all(status == "COMPLETED" for status in statuses)
                else "HOLD" if any(status == "HOLD" for status in statuses)
                else "FAIL"
            )
            result = {
                "status": overall_status,
                "profile": config.get("project", {}).get("target_profile"),
                "frequency": config.get("project", {}).get("target_frequency"),
                "common_origin_horizon_steps": max(horizons),
                "horizon_runs": horizon_results,
            }
        else:
            result = run_experiment(
                config_path,
                prediction_length_steps=args.prediction_length_steps,
            )
    except (TimeSeriesExperimentError, FileNotFoundError, ValueError) as exc:
        print(json.dumps({"status": "BLOCKED", "reason": str(exc)}, indent=2))
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False, default=str))
    return 0 if result.get("status") == "COMPLETED" else 2


if __name__ == "__main__":
    raise SystemExit(main())
