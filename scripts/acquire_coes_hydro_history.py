"""Acquire COES SICOES hydro meter exports in resumable calendar-month windows."""
from __future__ import annotations
import argparse,json,os
from datetime import date
from pathlib import Path
from hydropower_forecasting.sources.base import AcquisitionWindow
from hydropower_forecasting.sources.coes_sicoes import COESSICOESSource

def main()->int:
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--date-from",type=date.fromisoformat,default=date(2000,1,1))
    p.add_argument("--date-to",type=date.fromisoformat,default=date.today())
    p.add_argument("--companies",default=os.getenv("COES_COMPANIES",""))
    p.add_argument("--output-dir",type=Path,default=Path("data/raw/coes/sicoes_meter_list"))
    p.add_argument("--pause-seconds",type=float,default=0.25)
    p.add_argument("--timeout",type=int,default=120)
    p.add_argument("--max-pages",type=int,default=500)
    a=p.parse_args()
    if not a.companies.strip(): p.error("Provide --companies or COES_COMPANIES with explicit numeric COES company IDs")
    s=COESSICOESSource(a.output_dir,companies=a.companies,pause_seconds=a.pause_seconds,timeout=a.timeout,cookie=os.getenv("COES_COOKIE"),max_pages=a.max_pages)
    m=s.acquire_history(AcquisitionWindow(a.date_from,a.date_to)); a.output_dir.mkdir(parents=True,exist_ok=True)
    target=a.output_dir/"historical_acquisition_manifest.json"
    target.write_text(json.dumps(m,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"months_requested":m["months_requested"],"acquisition_status":m["acquisition_status"],"manifest":str(target),"training_authorized":False},ensure_ascii=False,indent=2))
    return 0 if m["months_requested"] else 2
if __name__=="__main__": raise SystemExit(main())
