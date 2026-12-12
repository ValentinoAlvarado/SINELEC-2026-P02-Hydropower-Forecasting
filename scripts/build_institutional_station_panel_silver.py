"""Build basin-keyed Silver records from normalized ANA/SENAMHI station exports."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hydropower_forecasting.data.institutional_station_panel import (  # noqa: E402
    standardize_institutional_station_observations,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--normalized-silver", required=True, type=Path)
    parser.add_argument(
        "--crosswalk",
        default=Path("data/interim/institutional_crosswalk/institutional_crosswalk.csv"),
        type=Path,
    )
    parser.add_argument("--normalizer-sidecar", type=Path)
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args(argv)
    report = standardize_institutional_station_observations(
        args.normalized_silver,
        args.crosswalk,
        output_dir=args.output_dir,
        normalizer_sidecar_path=args.normalizer_sidecar,
        repo_root=ROOT,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "BUILT_CANDIDATE_SILVER" else 2


if __name__ == "__main__":
    raise SystemExit(main())
