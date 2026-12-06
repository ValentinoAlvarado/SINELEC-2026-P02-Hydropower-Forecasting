"""Validate local P02 source tables and write an audit manifest."""
from __future__ import annotations
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from hydropower_forecasting.pipeline import run_pipeline  # noqa: E402

def main() -> int:
    result = run_pipeline(ROOT / "configs/experiment.yaml")
    print(result)
    return 0 if result["status"] in {"PASS", "HOLD"} else 1

if __name__ == "__main__":
    raise SystemExit(main())
