"""Build an auditable unified Silver table from the five COES 15-minute CSVs."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hydropower_forecasting.data.coes_interval_silver import (  # noqa: E402
    build_coes_interval_silver,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="configs/coes_interval_silver_2018_2026.yaml")
    parser.add_argument("--root", default=".")
    args = parser.parse_args()

    root = Path(args.root).expanduser().resolve()
    config_path = root / args.config
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    if not isinstance(config, dict):
        raise ValueError(f"Expected a YAML mapping in {config_path}")

    files = [root / item for item in config["inputs"]]
    report = build_coes_interval_silver(
        files,
        root / config["output_dir"],
        timestamp_column=str(config.get("timestamp_column", "fechahora")),
        interval_minutes=int(config.get("interval_minutes", 15)),
        diagnostic_shift_minutes=int(config.get("diagnostic_shift_minutes", 15)),
        zero_run_review_intervals=int(config.get("zero_run_review_intervals", 4)),
        daily_zero_ratio_review_threshold=float(
            config.get("daily_zero_ratio_review_threshold", 0.25)
        ),
        decimal_separator=str(config.get("decimal_separator", ".")),
    )
    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    return 0 if report["duplicate_timestamp_count"] == 0 and report["cadence_error_count"] == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
