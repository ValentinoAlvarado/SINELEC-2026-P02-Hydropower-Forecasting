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
    is_common_horizon_support_error,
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
            project = config.get("project", {})
            required_horizons = list(
                project.get("forecast_horizon_steps")
                or project.get("sensitivity_horizons_steps")
                or [config.get("model", {}).get("prediction_length_steps", 1)]
            )
            optional_horizons = list(project.get("optional_forecast_horizon_steps", []))
            all_horizons = required_horizons + optional_horizons
            if (
                not required_horizons
                or any(not isinstance(value, int) or value < 1 for value in all_horizons)
                or len(set(all_horizons)) != len(all_horizons)
            ):
                raise TimeSeriesExperimentError(
                    "Required and optional predeclared horizons must be positive, unique integers."
                )

            # Probe the longest common evaluation window using the first required horizon.
            # If 14 days are not supported, retry the required horizons on the 7-day core window.
            common_anchor = max(all_horizons)
            core_anchor = max(required_horizons)
            first_horizon = required_horizons[0]
            horizon_results = []
            optional_results = []
            try:
                first_result = run_experiment(
                    config_path,
                    prediction_length_steps=first_horizon,
                    anchor_horizon_steps=common_anchor,
                )
            except (TimeSeriesExperimentError, FileNotFoundError, ValueError) as exc:
                if optional_horizons and is_common_horizon_support_error(exc):
                    common_anchor = core_anchor
                    optional_results = [{
                        "status": "NOT_RUN_INSUFFICIENT_COMMON_WINDOW",
                        "prediction_length_steps": value,
                        "reason": (
                            f"The panel does not support a common {max(all_horizons)}-day "
                            f"window; required horizons use the {core_anchor}-day window."
                        ),
                    } for value in optional_horizons]
                    try:
                        first_result = run_experiment(
                            config_path,
                            prediction_length_steps=first_horizon,
                            anchor_horizon_steps=core_anchor,
                        )
                    except (TimeSeriesExperimentError, FileNotFoundError, ValueError) as retry_exc:
                        first_result = {
                            "status": "BLOCKED",
                            "prediction_length_steps": first_horizon,
                            "reason": str(retry_exc),
                        }
                else:
                    first_result = {
                        "status": "BLOCKED",
                        "prediction_length_steps": first_horizon,
                        "reason": str(exc),
                    }
            horizon_results.append(first_result)

            # A failed QC/authorization gate applies to every horizon; do not refit repeatedly.
            if first_result.get("status") != "COMPLETED":
                inherited_status = first_result.get("status", "BLOCKED")
                for value in required_horizons[1:]:
                    horizon_results.append({
                        "status": inherited_status,
                        "prediction_length_steps": value,
                        "reason": (
                            "Not run independently because the first required horizon "
                            "did not pass shared QC/authorization."
                        ),
                    })
                if not optional_results:
                    optional_results = [{
                        "status": "NOT_RUN_REQUIRED_HORIZONS_HELD",
                        "prediction_length_steps": value,
                        "reason": "Shared QC/authorization did not pass.",
                    } for value in optional_horizons]
            else:
                for value in required_horizons[1:] + (
                    optional_horizons if common_anchor == max(all_horizons) else []
                ):
                    try:
                        run_result = run_experiment(
                            config_path,
                            prediction_length_steps=value,
                            anchor_horizon_steps=common_anchor,
                        )
                    except (TimeSeriesExperimentError, FileNotFoundError, ValueError) as exc:
                        run_result = {
                            "status": "BLOCKED",
                            "prediction_length_steps": value,
                            "reason": str(exc),
                        }
                    if value in required_horizons:
                        horizon_results.append(run_result)
                    else:
                        optional_results.append(run_result)

            required_statuses = [item.get("status") for item in horizon_results]
            overall_status = (
                "COMPLETED" if all(status == "COMPLETED" for status in required_statuses)
                else "HOLD" if any(status == "HOLD" for status in required_statuses)
                else "FAIL"
            )
            optional_complete = all(
                item.get("status") == "COMPLETED" for item in optional_results
            ) if optional_results else True
            result = {
                "status": overall_status,
                "profile": project.get("target_profile"),
                "frequency": project.get("target_frequency"),
                "required_horizons_steps": required_horizons,
                "optional_horizons_steps": optional_horizons,
                "common_origin_horizon_steps": common_anchor,
                "optional_horizons_complete": optional_complete,
                "horizon_runs": horizon_results,
                "optional_horizon_runs": optional_results,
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
