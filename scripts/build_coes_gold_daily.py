"""Build Gold from a verified daily-energy table; disabled config stays fail-closed."""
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

    # A missing source is represented by a deliberately nonexistent path so the
    # canonical builder emits its normal header-only HOLD dataset and manifest.
    source_value = config.get("official_daily_energy_csv")
    source_path = (
        root / source_value
        if source_value
        else root / "__COES_OFFICIAL_DAILY_ENERGY_SOURCE_NOT_CONFIGURED__.csv"
    )
    report = build_gold_daily(
        source_path,
        root / config["gold_csv"],
        root / config["status_json"],
        static_csv=root / config["static_dimension_csv"],
    )
    if config.get("enabled", True) is False:
        report["status"] = "HOLD"
        report["training_authorized"] = False
        report["disabled_reason"] = config.get(
            "disabled_reason", "Gold is disabled by configuration."
        )
        report["blockers"] = sorted(set(
            report.get("blockers", []) + ["gold_disabled_by_configuration"]
        ))
        status_path = root / config["status_json"]
        status_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["status"] == "BUILT" else 2


if __name__ == "__main__":
    raise SystemExit(main())
