"""Build daily QC profiles for COES wide exports without integrating power."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import yaml

from hydropower_forecasting.data.coes_wide_silver import build_wide_silver


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="configs/coes_wide_silver.yaml")
    parser.add_argument("--root", default=".")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    config = yaml.safe_load((root / args.config).read_text(encoding="utf-8"))
    report = build_wide_silver(
        [root / item for item in config["inputs"]],
        root / config["output_dir"],
        timestamp_column=config.get("timestamp_column", "fechahora"),
        diagnostic_shift_minutes=int(config.get("diagnostic_shift_minutes", 15)),
        thresholds_days=tuple(config.get("inactivity_thresholds_days", [1, 7, 30, 90])),
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
