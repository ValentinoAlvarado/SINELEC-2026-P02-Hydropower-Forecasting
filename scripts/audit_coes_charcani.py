"""Run reproducible structural audit for COES Charcani points 151-153."""
import argparse
from pathlib import Path
from hydropower_forecasting.data.coes_audit import run_audit

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir",type=Path,default=Path("data/raw/coes/dispatch_year"))
    parser.add_argument("--output-dir",type=Path,default=Path("data/interim/coes_dispatch_year"))
    args=parser.parse_args()
    outputs=run_audit(args.raw_dir,args.output_dir)
    for key,path in outputs.items():
        print("{}: {}".format(key,path))
    print("Structural audit only: zeros are not proof of outage or physical zero generation.")
    return 0

if __name__=="__main__":
    raise SystemExit(main())
