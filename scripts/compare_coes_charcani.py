"""Compare COES MW/MVar profiles on selected diagnostic dates."""
import argparse
from pathlib import Path

from hydropower_forecasting.data.coes_audit import (
    compare_critical_dates,
    load_point_records,
    point_identity,
)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir",type=Path,default=Path("data/raw/coes/dispatch_year"))
    parser.add_argument("--output-dir",type=Path,default=Path("data/interim/coes_dispatch_year"))
    args=parser.parse_args()
    args.output_dir.mkdir(parents=True,exist_ok=True)
    records=load_point_records(args.raw_dir)
    identity=point_identity(records)
    critical=compare_critical_dates(records)
    identity.to_csv(args.output_dir/"charcani_151_152_153_identity.csv",index=False)
    critical.to_csv(args.output_dir/"charcani_151_152_153_critical_dates.csv",index=False)
    print(identity.to_string(index=False))
    print(critical.to_string(index=False))
    print("MW and MVar remain separate; no MW-to-MWh conversion is performed.")
    return 0

if __name__=="__main__":
    raise SystemExit(main())
