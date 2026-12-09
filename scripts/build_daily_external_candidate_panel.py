"""Build a causal daily external-covariate candidate panel."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hydropower_forecasting.data.daily_external_panel import (  # noqa: E402
    build_daily_external_candidate_panel,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", required=True)
    parser.add_argument("--observation", action="append", default=[])
    parser.add_argument("--forecast", action="append", default=[])
    parser.add_argument("--output", default="data/interim/multisource/daily_external_candidate_panel.csv")
    args = parser.parse_args()
    result = build_daily_external_candidate_panel(
        args.target, args.observation, args.forecast, ROOT / args.output
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
