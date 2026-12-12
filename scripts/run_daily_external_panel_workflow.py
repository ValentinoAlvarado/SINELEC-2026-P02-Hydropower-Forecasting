"""Execute the configured, evidence-gated daily external panel workflow."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hydropower_forecasting.data.daily_external_workflow import (  # noqa: E402
    DailyExternalWorkflowError,
    run_daily_external_workflow,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="configs/daily_external_panel_workflow.yaml")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--force", action="store_true", help="Bypass verified candidate/origin caches.")
    args = parser.parse_args()
    try:
        report = run_daily_external_workflow(
            args.root,
            args.config,
            python_executable=sys.executable,
            force=args.force,
        )
    except (OSError, ValueError, KeyError, TypeError, DailyExternalWorkflowError) as exc:
        report = {
            "status": "FAIL",
            "error_type": type(exc).__name__,
            "reason": str(exc),
            "training_authorized": False,
            "raw_inputs_modified": False,
        }
        print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    return 0 if report.get("status") == "COMPLETED" else 2


if __name__ == "__main__":
    raise SystemExit(main())
