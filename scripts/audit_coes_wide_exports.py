"""Run the Bronze audit for the independent COES wide-export source."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import yaml

from hydropower_forecasting.data.coes_wide_exports import (
    audit_coes_wide_exports,
    write_bronze_outputs,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="configs/coes_wide_exports.yaml")
    parser.add_argument("--root", default=".")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    config = yaml.safe_load((root / args.config).read_text(encoding="utf-8"))
    files = [root / item for item in config["inputs"]]
    report, catalog = audit_coes_wide_exports(
        files,
        timestamp_column=config.get("timestamp_column", "fechahora"),
        expected_interval_minutes=int(config.get("expected_interval_minutes", 15)),
        expected_intervals_per_day=int(config.get("expected_intervals_per_day", 96)),
        decimal_separator=config.get("decimal_separator", "."),
    )
    manifest, catalog_path = write_bronze_outputs(report, catalog, root / config["output_dir"])
    print(json.dumps({
        "status": report["bronze_integrity"],
        "manifest": str(manifest.relative_to(root)),
        "series_catalog": str(catalog_path.relative_to(root)),
        "series": len(catalog),
        "files": report["file_count"],
        "gold_authorized": False,
    }, indent=2))
    return 0 if report["bronze_integrity"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
