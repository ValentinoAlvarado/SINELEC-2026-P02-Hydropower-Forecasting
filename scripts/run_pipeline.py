from pathlib import Path
import argparse
from hydropower_forecasting.pipeline import run_pipeline

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("--config", default="configs/experiment.yaml")
args = parser.parse_args()
result = run_pipeline(ROOT / args.config)
print(result)
if result["status"] == "HOLD":
    raise SystemExit("HOLD: acquire and validate real data before model training.")
