"""Run independent chronological AutoGluon Tabular experiments for D+1/D+3/D+7."""
from __future__ import annotations

import argparse
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import yaml

from hydropower_forecasting.models.daily_tabular_forecaster import (
    build_horizon_examples,
    chronological_train_test,
    train_autogluon_horizon,
    training_readiness,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="configs/autogluon_daily_tabular.yaml")
    parser.add_argument("--root", default=".")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    config = yaml.safe_load((root / args.config).read_text(encoding="utf-8"))
    gold_path = root / config["gold_csv"]
    readiness = training_readiness(
        str(gold_path),
        minimum_days_per_entity=int(config.get("minimum_days_per_entity", 365)),
    )
    if readiness["status"] != "READY":
        print(json.dumps(readiness, indent=2, ensure_ascii=False))
        return 2
    frame = pd.read_csv(gold_path)
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid.uuid4().hex[:8]
    output_dir = root / config["model_root"] / run_id
    output_dir.mkdir(parents=True, exist_ok=False)
    horizons = {}
    try:
        for horizon in config.get("horizons_days", [1, 3, 7]):
            examples = build_horizon_examples(frame, horizon_days=int(horizon))
            train, test = chronological_train_test(
                examples, test_fraction=float(config["validation"]["test_fraction"])
            )
            horizons[str(horizon)] = train_autogluon_horizon(
                train,
                test,
                output_dir=str(output_dir),
                time_limit=int(config["time_limit_seconds_per_training"]),
                seed=int(config.get("seed", 20261207)) + int(horizon),
                presets=str(config.get("presets", "medium_quality")),
                eval_metric=str(config.get("eval_metric", "mean_absolute_error")),
            )
    except (ValueError, RuntimeError, ImportError) as exc:
        result = {
            **readiness,
            "status": "PARTIAL_BLOCKED" if horizons else "BLOCKED",
            "reason": str(exc),
            "training_performed": bool(horizons),
            "completed_horizons": sorted(horizons),
            "run_id": run_id,
        }
        (output_dir / "run_manifest.json").write_text(
            json.dumps(result, indent=2, ensure_ascii=False, default=str) + "\n",
            encoding="utf-8",
        )
        print(json.dumps(result, indent=2, ensure_ascii=False, default=str))
        return 2
    result = {
        **readiness,
        "status": "COMPLETED",
        "training_performed": True,
        "run_id": run_id,
        "horizons": horizons,
        "config": args.config,
        "time_limit_seconds_per_training": int(config["time_limit_seconds_per_training"]),
        "test_rows_passed_to_fit": False,
    }
    (output_dir / "run_manifest.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False, default=str) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(result, indent=2, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
