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
    args = parser.parse_args()
    config_path = Path(args.config).expanduser()
    if not config_path.is_absolute():
        config_path = ROOT / config_path
    try:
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
