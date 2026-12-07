"""Build Gold from a verified official COES daily-energy table only."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import yaml

from hydropower_forecasting.data.coes_gold import build_gold_daily


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="configs/coes_gold.yaml")
    parser.add_argument("--root", default=".")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    config = yaml.safe_load((root / args.config).read_text(encoding="utf-8"))
    report = build_gold_daily(
        root / config["official_daily_energy_csv"],
        root / config["gold_csv"],
        root / config["status_json"],
        static_csv=root / config["static_dimension_csv"],
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["status"] == "BUILT" else 2


if __name__ == "__main__":
    raise SystemExit(main())
