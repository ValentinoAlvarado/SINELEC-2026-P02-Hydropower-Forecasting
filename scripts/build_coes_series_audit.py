"""Build the P02 COES candidate-series audit from Silver screening outputs."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hydropower_forecasting.data.coes_series_audit import build_coes_series_audit  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screening-dir", default="data/processed/coes_series_screening_2018_2026")
    parser.add_argument("--crosswalk", default="data/reference/coes_official_crosswalk_sample_2026-12-08.csv")
    parser.add_argument("--output-dir", default="data/processed/coes_series_audit_2018_2026")
    parser.add_argument("--snapshot-date", default="2026-12-08")
    args = parser.parse_args()
    report = build_coes_series_audit(
        ROOT / args.screening_dir,
        ROOT / args.crosswalk,
        ROOT / args.output_dir,
        snapshot_date=args.snapshot_date,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
