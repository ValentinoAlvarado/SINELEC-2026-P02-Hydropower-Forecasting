"""Create audited source-native Silver profiles from COES SICOES pages."""
from __future__ import annotations
import argparse, json
from pathlib import Path
from hydropower_forecasting.data.coes_sicoes_silver import CoesSicoesSilverError, build_coes_sicoes_silver

def main() -> int:
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--profile-csv',default='data/interim/coes/sicoes_probe/coes_sicoes_daily_source_profiles.csv')
    p.add_argument('--probe-report',default='data/interim/coes/sicoes_probe/coes_sicoes_probe_report.json')
    p.add_argument('--raw-dir',default='data/raw/coes/sicoes_meter_list')
    p.add_argument('--output-dir',default='data/interim/coes/silver')
    a=p.parse_args()
    try:
        report=build_coes_sicoes_silver(profile_csv=Path(a.profile_csv),probe_report_json=Path(a.probe_report),raw_dir=Path(a.raw_dir),output_dir=Path(a.output_dir))
    except (OSError,KeyError,ValueError,CoesSicoesSilverError) as e:
        print(json.dumps({'status':'FAIL','error_type':type(e).__name__,'error':str(e),'training_authorized':False},ensure_ascii=False,indent=2))
        return 2
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return 0
if __name__=='__main__': raise SystemExit(main())
