"""Run the COES wide-export Bronze audit and 15-minute Silver build."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hydropower_forecasting.data.coes_interval_workflow import (  # noqa: E402
    COESIntervalWorkflowError,
    run_coes_interval_workflow,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--bronze-config", default="configs/coes_wide_exports_2018_2026.yaml")
    parser.add_argument("--silver-config", default="configs/coes_interval_silver_2018_2026.yaml")
    parser.add_argument("--skip-bronze", action="store_true")
    parser.add_argument("--skip-silver", action="store_true")
    parser.add_argument("--force-bronze", action="store_true")
    parser.add_argument("--force-silver", action="store_true")
    args = parser.parse_args()
    try:
        result = run_coes_interval_workflow(
            args.root,
            bronze_config_path=args.bronze_config,
            silver_config_path=args.silver_config,
            python_executable=sys.executable,
            run_bronze=not args.skip_bronze,
            run_silver=not args.skip_silver,
            force_bronze=args.force_bronze,
            force_silver=args.force_silver,
        )
    except (OSError, ValueError, KeyError, TypeError, COESIntervalWorkflowError) as exc:
        result = {
            "status": "FAIL",
            "error_type": type(exc).__name__,
            "reason": str(exc),
            "gold_authorized": False,
            "training_authorized": False,
        }
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0 if result.get("status") in {"PASS", "HOLD", "REVIEW"} else 2


if __name__ == "__main__":
    raise SystemExit(main())
