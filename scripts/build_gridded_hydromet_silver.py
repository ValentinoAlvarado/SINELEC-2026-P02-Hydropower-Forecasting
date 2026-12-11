"""Inspect and build basin-level Silver from verified PISCOp/ERA5-Land NetCDF manifests."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hydropower_forecasting.data.gridded_hydromet_silver import (  # noqa: E402
    build_gridded_hydromet_silver,
    inspect_gridded_inputs,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-type", required=True, choices=("piscop_v3", "era5_land"))
    parser.add_argument("--manifest", action="append", default=[], help="Source manifest JSON; repeat for monthly ERA5 files.")
    parser.add_argument(
        "--manifest-dir", action="append", default=[],
        help="Directory containing source manifest JSON files. Defaults to the source-specific directory.",
    )
    parser.add_argument("--inspect", action="store_true", help="Verify hashes and list NetCDF variables; does not write Silver.")
    parser.add_argument("--aoi", type=Path, help="WGS84 GeoJSON basin polygons with entity_id and basin_id properties.")
    parser.add_argument("--variable", help="Exact NetCDF data-variable name; never inferred.")
    parser.add_argument(
        "--temporal-mode",
        choices=("daily_value", "hourly_mean", "accumulation_at_00utc"),
        help="Explicit source time semantics; mandatory when not inspecting.",
    )
    parser.add_argument("--minimum-spatial-coverage", type=float, default=0.95)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--time-coordinate", help="Exact NetCDF time coordinate/dimension name.")
    parser.add_argument("--latitude-coordinate", help="Exact NetCDF latitude coordinate name.")
    parser.add_argument("--longitude-coordinate", help="Exact NetCDF longitude coordinate name.")
    parser.add_argument(
        "--use-manifest-daily-time-fallback",
        action="store_true",
        help="Explicitly use PISCOp manifest start/end/count when its Z1 axis lacks CF time units; output remains HOLD.",
    )
    parser.add_argument(
        "--allow-unverified-license-candidate-silver",
        action="store_true",
        help="Permit internal candidate Silver under an inferred/unverified PISCOp licence; never authorizes Gold/training/redistribution.",
    )
    args = parser.parse_args(argv)
    if not args.manifest and not args.manifest_dir:
        default_dir = {
            "piscop_v3": ROOT / "data" / "manifests" / "pisco",
            "era5_land": ROOT / "data" / "manifests" / "era5_land",
        }[args.source_type]
        args.manifest_dir = [str(default_dir)]

    try:
        if args.inspect:
            result = inspect_gridded_inputs(
                args.source_type,
                args.manifest or None,
                args.manifest_dir or None,
                ROOT,
                time_coordinate=args.time_coordinate,
                latitude_coordinate=args.latitude_coordinate,
                longitude_coordinate=args.longitude_coordinate,
            )
        else:
            if args.aoi is None or not args.variable or not args.temporal_mode:
                parser.error("--aoi, --variable, and --temporal-mode are required unless --inspect is used.")
            result = build_gridded_hydromet_silver(
                source_type=args.source_type,
                variable=args.variable,
                temporal_mode=args.temporal_mode,
                aoi_path=args.aoi,
                manifest_paths=args.manifest or None,
                manifest_dirs=args.manifest_dir or None,
                output_dir=args.output_dir,
                repo_root=ROOT,
                minimum_spatial_coverage=args.minimum_spatial_coverage,
                time_coordinate=args.time_coordinate,
                latitude_coordinate=args.latitude_coordinate,
                longitude_coordinate=args.longitude_coordinate,
                allow_manifest_daily_time_fallback=args.use_manifest_daily_time_fallback,
                allow_unverified_license_candidate_silver=args.allow_unverified_license_candidate_silver,
            )
    except Exception as exc:
        print(
            json.dumps({
                "status": "BLOCKED_OR_FAILED",
                "error_type": type(exc).__name__,
                "error": str(exc),
                "raw_modified": False,
                "training_authorized": False,
            }, ensure_ascii=False, indent=2),
            file=sys.stderr,
        )
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
