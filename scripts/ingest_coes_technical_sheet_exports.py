#!/usr/bin/env python3
"""Ingest the 154 locally exported COES central/unit ficha CSV files."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from hydropower_forecasting.data.coes_technical_sheet_exports import ingest_technical_sheet_exports  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", default="data/raw/coes/technical_sheets")
    parser.add_argument("--output-dir", default="data/interim/coes/technical_sheet_exports")
    parser.add_argument("--catalog", default="configs/coes_hydro_technical_sheets.json")
    parser.add_argument("--expected-centrals", type=int, default=77)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    result = ingest_technical_sheet_exports(
        ROOT / args.input_dir, ROOT / args.output_dir, ROOT / args.catalog,
        expected_central_count=args.expected_centrals, force=args.force,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
