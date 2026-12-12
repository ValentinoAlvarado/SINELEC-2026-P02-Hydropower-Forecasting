"""Probe SICOES, preserve raw HTML and create source-native daily profiles."""
from __future__ import annotations
import argparse, hashlib, json, os, sys
from datetime import date, datetime, timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from build_sicoes_hydro_daily_profiles import build_daily_profiles
from download_coes_hydro_portal import EMPRESAS
from download_sicoes_hydro_monthly import SICOESMeterListDownloader
from parse_coes_sicoes_meter_html import is_empty_measurement_page, parse_sicoes_meter_html

def sha(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""): h.update(chunk)
    return h.hexdigest()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--date-from",required=True,type=date.fromisoformat)
    p.add_argument("--date-to",required=True,type=date.fromisoformat)
    p.add_argument("--raw-dir",default="data/raw/coes/sicoes_meter_list")
    p.add_argument("--output-dir",default="data/interim/coes/sicoes_probe")
    p.add_argument("--pause-seconds",type=float,default=0.25)
    p.add_argument("--timeout",type=int,default=120)
    p.add_argument("--max-pages",type=int,default=100)
    a=p.parse_args()
    if a.date_to<a.date_from: p.error("--date-to must be >= --date-from")
    raw=ROOT/a.raw_dir; out=ROOT/a.output_dir
    raw.mkdir(parents=True,exist_ok=True); out.mkdir(parents=True,exist_ok=True)
    d=SICOESMeterListDownloader(raw,companies=EMPRESAS,generation_type="1",central="1",parameter="1",
        pause_seconds=a.pause_seconds,timeout=a.timeout,cookie=os.getenv("COES_COOKIE"),max_pages=a.max_pages)
    acquisition=d.run(a.date_from,a.date_to)
    frames=[]; parse_errors=[]
    for page in acquisition.get("pages",[]):
        path=raw/page["raw_file"]
        if acquisition.get("empty_terminating_page") == page["page"] or is_empty_measurement_page(path):
            continue
        try:
            frame=parse_sicoes_meter_html(path)
            frame.insert(0,"source_page_number",int(page["page"]))
            frame.insert(1,"source_file",path.name)
            frame.insert(2,"source_sha256",sha(path))
            frames.append(frame)
        except Exception as exc:
            parse_errors.append({"page":page["page"],"file":path.name,"error_type":type(exc).__name__,"error":str(exc)})
    report={
        "source_id":"COES_SICOES_GENERATION_METERS",
        "generated_at_utc":datetime.now(timezone.utc).isoformat(),
        "requested_window":{"start":a.date_from.isoformat(),"end":a.date_to.isoformat()},
        "company_scope":"all company IDs exposed by current COES portal selector",
        "company_id_count":len([x for x in EMPRESAS.split(",") if x.strip()]),
        "filters":{"generation_type_id":"1","central_filter_id":"1","parameter_id":"1"},
        "acquisition":acquisition,
        "raw_pages":[{"file":x["raw_file"],"bytes":x["bytes"],"sha256":x["sha256"],"manifest":x["manifest_file"],"page":x["page"]} for x in acquisition.get("pages",[])],
        "parsed_page_errors":parse_errors,
        "parsed_interval_rows":int(sum(len(x) for x in frames)),
        "daily_profile":None,
        "target_semantics":"HOLD_SOURCE_NATIVE_VALUES_ONLY",
        "target_training_authorized":False
    }
    if frames:
        import pandas as pd
        staging=pd.concat(frames,ignore_index=True)
        staging_path=out/"coes_sicoes_interval_staging.csv"
        staging.to_csv(staging_path,index=False)
        report["staging_file"]=staging_path.name
        report["staging_sha256"]=sha(staging_path)
        try:
            profiles, profile_report=build_daily_profiles(staging)
            profile_path=out/"coes_sicoes_daily_source_profiles.csv"
            profiles.to_csv(profile_path,index=False)
            profile_report.update({"output_file":profile_path.name,"output_sha256":sha(profile_path)})
            (out/"coes_sicoes_daily_source_profiles.manifest.json").write_text(json.dumps(profile_report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
            report["daily_profile"]=profile_report
        except Exception as exc:
            report["daily_profile_error"]={"error_type":type(exc).__name__,"error":str(exc)}
    report["status"]="SOURCE_NATIVE_PROFILE_BUILT" if report["daily_profile"] else ("RAW_ACQUIRED_PARSE_OR_PROFILE_HOLD" if report["raw_pages"] else "NO_RAW_PAGES")
    report_path=out/"coes_sicoes_probe_report.json"
    report_path.write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str)+"\n",encoding="utf-8")
    print(json.dumps({"status":report["status"],"pages":len(report["raw_pages"]),"parsed_interval_rows":report["parsed_interval_rows"],
        "daily_profile_rows":report["daily_profile"]["rows"] if report["daily_profile"] else 0,
        "pagination_status":acquisition.get("status"),"parse_errors":parse_errors,
        "daily_profile_error":report.get("daily_profile_error"),"training_authorized":False},ensure_ascii=False,indent=2,default=str))
    return 0 if report["raw_pages"] else 2

if __name__=="__main__": raise SystemExit(main())
