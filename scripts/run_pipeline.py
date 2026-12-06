"""Run the P02 data audit from the repository root."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hydropower_forecasting.pipeline import run_pipeline

parser = argparse.ArgumentParser(description="Audit P02 inputs and create a run manifest.")
parser.add_argument("--config", default="configs/experiment.yaml")
args = parser.parse_args()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
result = run_pipeline(ROOT / args.config)
logging.getLogger(__name__).info("Run result: %s", result)
if result["status"] != "PASS":
    raise SystemExit(f"{result['status']}: {result.get('reason', result.get('errors'))}")
