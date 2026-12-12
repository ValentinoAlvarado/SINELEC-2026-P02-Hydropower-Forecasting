"""Run independent chronological AutoGluon Tabular experiments for D+1/D+3/D+7/D+14."""
from __future__ import annotations

import argparse
import hashlib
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


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def input_fingerprints(root: Path, gold_path: Path, config_path: Path) -> dict:
    return {
        "gold_csv": {
            "path": gold_path.resolve().relative_to(root.resolve()).as_posix(),
            "bytes": gold_path.stat().st_size,
            "sha256": sha256_file(gold_path),
        },
        "config": {
            "path": config_path.resolve().relative_to(root.resolve()).as_posix(),
            "bytes": config_path.stat().st_size,
            "sha256": sha256_file(config_path),
        },
    }


def find_reusable_completed_run(
    model_root: Path, fingerprints: dict, horizons: list[int]
) -> tuple[dict | None, Path | None]:
    """Reuse only a successful run with identical data/config and intact model folders."""
    if not model_root.is_dir():
        return None, None
    manifests = sorted(
        model_root.glob("*/run_manifest.json"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    for manifest_path in manifests:
        try:
            result = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if (
            result.get("status") != "COMPLETED"
            or result.get("training_performed") is not True
            or result.get("input_fingerprints") != fingerprints
        ):
            continue
        completed = {str(value) for value in (result.get("horizons") or {})}
        if not set(map(str, horizons)).issubset(completed):
            continue
        model_dirs = [manifest_path.parent / f"horizon_{int(horizon)}d" for horizon in horizons]
        if not all(path.is_dir() and any(path.iterdir()) for path in model_dirs):
            continue
        return result, manifest_path
    return None, None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="configs/autogluon_daily_tabular.yaml")
    parser.add_argument("--root", default=".")
    parser.add_argument(
        "--force", action="store_true",
        help="Train a new run even when a completed run matches the current data/config hashes.",
    )
    args = parser.parse_args()
    root = Path(args.root).resolve()
    config_path = root / args.config
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    gold_path = root / config["gold_csv"]
    readiness = training_readiness(
        str(gold_path),
        minimum_days_per_entity=int(config.get("minimum_days_per_entity", 365)),
    )
    if readiness["status"] != "READY":
        print(json.dumps(readiness, indent=2, ensure_ascii=False))
        return 2

    configured_horizons = [int(item) for item in config.get("horizons_days", [1, 3, 7, 14])]
    fingerprints = input_fingerprints(root, gold_path, config_path)
    model_root = root / config["model_root"]
    if not args.force:
        previous, previous_manifest = find_reusable_completed_run(
            model_root, fingerprints, configured_horizons
        )
        if previous is not None and previous_manifest is not None:
            reused = {
                **previous,
                "status": "REUSED_COMPLETED_RUN",
                "training_performed": False,
                "reused_completed_run": True,
                "reused_run_id": previous.get("run_id"),
                "reused_manifest": previous_manifest.relative_to(root).as_posix(),
                "input_fingerprints": fingerprints,
            }
            print(json.dumps(reused, indent=2, ensure_ascii=False, default=str))
            return 0

    frame = pd.read_csv(gold_path)
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid.uuid4().hex[:8]
    output_dir = model_root / run_id
    output_dir.mkdir(parents=True, exist_ok=False)
    horizons = {}
    try:
        for horizon in configured_horizons:
            examples = build_horizon_examples(frame, horizon_days=horizon)
            train, test = chronological_train_test(
                examples, test_fraction=float(config["validation"]["test_fraction"])
            )
            horizons[str(horizon)] = train_autogluon_horizon(
                train,
                test,
                output_dir=str(output_dir),
                time_limit=int(config["time_limit_seconds_per_training"]),
                seed=int(config.get("seed", 20261207)) + horizon,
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
            "input_fingerprints": fingerprints,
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
        "input_fingerprints": fingerprints,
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
