"""Run the reproducible P02 experiment from the repository root."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from hydropower_forecasting.pipeline import run_experiment


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="configs/experiment.yaml")
    parser.add_argument("--plants", default="configs/plants.yaml")
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    result = run_experiment(ROOT / args.config, ROOT / args.plants)
    print(result)
    return (
        0
        if result["status"] == "COMPLETED_RAW_METRICS_ONLY"
        else 2
        if result["status"] == "HOLD"
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
