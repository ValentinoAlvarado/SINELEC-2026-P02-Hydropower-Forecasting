"""Run the conservative COES meter-to-CDispatch candidate crosswalk."""
import argparse
from pathlib import Path

from hydropower_forecasting.data.coes_medidores_crosswalk import run_crosswalk


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--meter-file", type=Path, required=True,
                        help="Official COES MedidoresGeneracion JSON or CSV export")
    parser.add_argument("--dispatch-dir", type=Path, default=Path("data/raw/coes/dispatch_year"))
    parser.add_argument("--output-dir", type=Path, default=Path("data/interim/coes_medidores_generation"))
    args = parser.parse_args()
    result = run_crosswalk(args.meter_file, args.dispatch_dir, args.output_dir)
    print(result.to_string(index=False))
    print(f"Outputs: {args.output_dir}")
    print("All candidate mappings remain HOLD / UNVERIFIED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
