"""Create a hash-linked manifest for the COES static-ficha audit."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hydropower_forecasting.data.coes_static_audit_manifest import (  # noqa: E402
    build_static_audit_manifest,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--raw-dir", default="data/raw/coes/technical_sheets")
    parser.add_argument("--audit-dir", default="data/interim/coes/technical_sheets")
    parser.add_argument("--csv-output-dir", default="data/interim/coes/technical_sheet_exports")
    parser.add_argument("--output-dir", default="outputs/coes_static_ficha_audit")
    parser.add_argument("--timeout-seconds", type=int, default=60)
    parser.add_argument("--pause-seconds", type=float, default=0.8)
    parser.add_argument("--run-acquisition", action="store_true")
    parser.add_argument("--refresh-central-pages", action="store_true")
    args = parser.parse_args()
    result = build_static_audit_manifest(
        root=args.root,
        raw_dir=args.raw_dir,
        audit_dir=args.audit_dir,
        csv_output_dir=args.csv_output_dir,
        output_dir=args.output_dir,
        acquisition_parameters={
            "run_coes_acquisition": args.run_acquisition,
            "refresh_central_pages": args.refresh_central_pages,
            "timeout_seconds": args.timeout_seconds,
            "pause_seconds": args.pause_seconds,
        },
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
