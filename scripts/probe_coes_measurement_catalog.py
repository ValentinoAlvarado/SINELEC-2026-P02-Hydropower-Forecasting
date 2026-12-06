"""Fetch the COES measurement-point catalogue and crosswalk meter point IDs."""
from __future__ import annotations

import argparse
from pathlib import Path

from hydropower_forecasting.data.coes_point_catalog import run_catalog_probe


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--meter-file", type=Path, action="append", required=True,
        help="Generation-meter JSON file; repeat for multiple years/snapshots.",
    )
    parser.add_argument(
        "--raw-dir", type=Path, default=Path("data/raw/coes/measurement_points"),
    )
    parser.add_argument(
        "--output-dir", type=Path, default=Path("data/interim/coes_point_catalog"),
    )
    parser.add_argument(
        "--url",
        default="https://appserver.coes.org.pe/waMediciones/api/Mediciones",
        help="COES measurement-point catalogue endpoint.",
    )
    args = parser.parse_args()
    summary = run_catalog_probe(args.meter_file, args.raw_dir, args.output_dir, args.url)
    print("COES point catalogue crosswalk")
    for key, value in summary.items():
        print(f"{key}: {value}")
    print("All matches remain point-to-equipment only; plant identity and units are unverified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
