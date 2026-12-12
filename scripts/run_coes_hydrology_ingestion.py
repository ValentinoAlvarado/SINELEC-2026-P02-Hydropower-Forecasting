"""Run the COES SICOES hydrology conversion, inventory and daily-long stages."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hydropower_forecasting.data.coes_hydrology_workflow import (  # noqa: E402
    COESHydrologyWorkflowError,
    run_coes_hydrology_workflow,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--config", default="configs/coes_hydrology_manual_exports.yaml")
    parser.add_argument(
        "--source-dir",
        type=Path,
        help="Explicit directory of the five original COES XLSX workbooks; used only when conversion manifest is absent.",
    )
    args = parser.parse_args()
    try:
        result = run_coes_hydrology_workflow(
            args.root,
            args.config,
            python_executable=sys.executable,
            source_dir_override=args.source_dir,
        )
    except (OSError, ValueError, KeyError, TypeError, COESHydrologyWorkflowError) as exc:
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
    return 0 if (
        result.get("status") in {"COMPLETED", "BUILT", "BUILT_CANDIDATE"}
        or str(result.get("status", "")).startswith("BUILT_WITH_")
    ) else 2


if __name__ == "__main__":
    raise SystemExit(main())
