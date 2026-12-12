"""Build a per-series COES documentary identity review queue."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hydropower_forecasting.data.coes_identity_review import build_identity_review  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--screening",
        default="data/processed/coes_series_audit_2018_2026/P02_COES_series_prioritization.csv",
    )
    parser.add_argument(
        "--crosswalk",
        default="data/reference/coes_official_crosswalk_sample_2026-12-08.csv",
    )
    parser.add_argument(
        "--rules",
        default="configs/coes_series_identity_candidate_rules.yaml",
    )
    parser.add_argument(
        "--output-dir",
        default="data/processed/coes_identity_review_2018_2026",
    )
    args = parser.parse_args()

    report = build_identity_review(
        ROOT / args.screening,
        ROOT / args.crosswalk,
        ROOT / args.rules,
        ROOT / args.output_dir,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
