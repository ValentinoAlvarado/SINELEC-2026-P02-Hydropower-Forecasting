"""Validate physical evidence before promoting institutional crosswalk links."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from hydropower_forecasting.data.institutional_crosswalk import (
    ALLOWED_STATUS,
    ALL_RELATIONSHIPS,
    ASSET_RELATIONSHIPS,
    COES_RELATIONSHIPS,
    HYDRO_METHODS,
    IDENTIFIER_METHODS,
    STATION_RELATIONSHIPS,
    validate_rows,
)

ROOT = Path(__file__).resolve().parents[1]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        default="data/interim/institutional_crosswalk/institutional_crosswalk.csv",
    )
    parser.add_argument("--output", default="outputs/institutional_crosswalk_audit.json")
    args = parser.parse_args(argv)
    source_path = ROOT / args.input
    rows = []
    if source_path.is_file():
        with source_path.open("r", encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
    report = validate_rows(rows)
    report["input"] = args.input
    report["crosswalk_file_present"] = source_path.is_file()
    destination = ROOT / args.output
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["crosswalk_status"] == "VALIDATED" else 2


if __name__ == "__main__":
    raise SystemExit(main())
