from pathlib import Path
import sys
from hydropower_forecasting.pipeline import run_pipeline

ROOT = Path(__file__).resolve().parents[1]
result = run_pipeline(ROOT / "configs/experiment.yaml")
print(result)
sys.exit(0 if result["status"] in {"PASS", "HOLD"} else 1)
