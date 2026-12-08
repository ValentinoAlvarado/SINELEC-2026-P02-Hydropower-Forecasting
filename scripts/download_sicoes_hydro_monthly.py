"""Download COES SICOES meter-generation pages; reuse sessions for bulk history."""
from __future__ import annotations
import argparse,hashlib,json,os,time
from datetime import date,datetime,timezone
from pathlib import Path
import requests
try:
    from .parse_coes_sicoes_meter_html import is_empty_measurement_page
except ImportError:
    from parse_coes_sicoes_meter_html import is_empty_measurement_page
BASE_URL="https://www.coes.org.pe/Portal/mediciones/medidoresgeneracion"
LIST_URL=BASE_URL+"/lista"
USER_AGENT="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/158.0.0.0 Safari/537.36"

def filter_fingerprint(filters:dict[str,str])->str:
    return hashlib.sha256(json.dumps(filters,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()[:12]
def build_payload(start:date,end:date,*,companies:str,generation_type:str="1",central:str="1",parameter:str="1",page:int=1)->dict[str,str]:
    if end<start or page<1: raise ValueError("Invalid date range or page")
    ids=[x.strip() for x in companies.split(",") if x.strip()]
    if not ids or any(not x.isdigit() for x in ids): raise ValueError("companies must contain numeric COES company IDs")
    return {"fechaInicial":start.strftime("%d/%m/%Y"),"fechaFinal":end.strftime("%d/%m/%Y"),"empresas":",".join(ids),"tiposGeneracion":generation_type,"central":central,"parametro":parameter,"nroPagina":str(page)}
def is_html_table_response(r:requests.Response)->bool:
    return r.status_code==200 and "html" in r.headers.get("Content-Type","").casefold() and b"<table" in r.content[:4096].lower()

class SICOESMeterListDownloader:
    def __init__(self,output_dir:Path,*,companies:str,generation_type:str="1",central:str="1",parameter:str="1",pause_seconds:float=0.25,timeout:int=120,cookie:str|None=None,max_pages:int=500):
        self.output_dir=Path(output_dir); self.companies=",".join(x.strip() for x in companies.split(",") if x.strip())
        self.generation_type=generation_type; self.central=central; self.parameter=parameter
        self.pause_seconds=max(0.0,pause_seconds); self.timeout=timeout; self.cookie=cookie; self.max_pages=max_pages
    def _new_session(self)->requests.Session:
        s=requests.Session(); s.headers.update({"User-Agent":USER_AGENT,"Origin":"https://www.coes.org.pe","Referer":BASE_URL,"X-Requested-With":"XMLHttpRequest","Accept":"*/*"})
        if self.cookie: s.headers["Cookie"]=self.cookie
        r=s.get(BASE_URL,timeout=self.timeout); r.raise_for_status(); return s
    def _request_page(self,session:requests.Session,start:date,end:date,page:int,*,payload:dict[str,str]|None=None)->requests.Response:
        payload=payload or build_payload(start,end,companies=self.companies,generation_type=self.generation_type,central=self.central,parameter=self.parameter,page=page)
        r=session.post(LIST_URL,data=payload,headers={"Content-Type":"application/x-www-form-urlencoded; charset=UTF-8"},timeout=self.timeout)
        if r.status_code>=400:
            body=r.content[:1000].decode("utf-8",errors="replace")
            raise RuntimeError(f"COES /lista HTTP {r.status_code}; {len(r.content)} bytes; body={body!r}")
        if not is_html_table_response(r):
            raise RuntimeError(f"Unexpected COES response HTTP {r.status_code}, {r.headers.get('Content-Type')!r}, {len(r.content)} bytes")
        return r
    def run(self,start:date,end:date,*,max_pages:int|None=None,session:requests.Session|None=None,close_session:bool=True)->dict:
        if end<start: raise ValueError("end date must be on or after start date")
        limit=max_pages or self.max_pages
        if limit<1: raise ValueError("max_pages must be >= 1")
        self.output_dir.mkdir(parents=True,exist_ok=True)
        filters={"company_ids":self.companies,"generation_type_id":self.generation_type,"central_filter_id":self.central,"parameter_id":self.parameter}
        fp=filter_fingerprint(filters); own=session is None; active=session or self._new_session()
        pages=[]; seen=set(); status="INCOMPLETE_PAGE_LIMIT"
        try:
            for page in range(1,limit+1):
                payload=build_payload(start,end,companies=self.companies,generation_type=self.generation_type,central=self.central,parameter=self.parameter,page=page)
                r=self._request_page(active,start,end,page,payload=payload)
                raw=r.content; digest=hashlib.sha256(raw).hexdigest()
                if digest in seen: status="STOPPED_ON_REPEATED_PAGE"; repeated=page; break
                seen.add(digest)
                stem=f"sicoes_meter_list_{start:%Y%m%d}_{end:%Y%m%d}_p{page:04d}_{fp}"
                raw_path=self.output_dir/f"{stem}.html"; meta_path=self.output_dir/f"{stem}.manifest.json"
                if raw_path.exists() and raw_path.read_bytes()!=raw: raise FileExistsError(f"Refusing to overwrite different raw page: {raw_path}")
                if not raw_path.exists(): raw_path.write_bytes(raw)
                meta={"source":"COES SICOES Medidores de Generación /lista","endpoint":LIST_URL,"method":"POST","retrieved_at_utc":datetime.now(timezone.utc).isoformat(),"window_start":start.isoformat(),"window_end":end.isoformat(),"filters":filters,"filter_fingerprint":fp,"request_payload":payload,"page_number":page,"response_status":r.status_code,"response_content_type":r.headers.get("Content-Type"),"raw_file":raw_path.name,"raw_bytes":len(raw),"raw_sha256":digest,"transformations":[]}
                if meta_path.exists():
                    old=json.loads(meta_path.read_text(encoding="utf-8"))
                    if old.get("raw_sha256")!=digest: raise ValueError(f"Raw manifest mismatch: {meta_path}")
                else: meta_path.write_text(json.dumps(meta,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
                pages.append({"page":page,"raw_file":raw_path.name,"manifest_file":meta_path.name,"bytes":len(raw),"sha256":digest})
                if page > 1 and is_empty_measurement_page(raw):
                    status = "COMPLETE_BY_EMPTY_MEASUREMENT_PAGE"
                    empty_terminating_page = page
                    break
                if page > 1 and len(raw) < 512:
                    status = "COMPLETE_BY_SHORT_PAGE_HEURISTIC"
                    break
                if page == limit:
                    status = "INCOMPLETE_PAGE_LIMIT"
                    break
                if self.pause_seconds: time.sleep(self.pause_seconds)
        finally:
            if close_session and own: active.close()
        summary={"source":"COES SICOES Medidores de Generación /lista","endpoint":LIST_URL,"created_at_utc":datetime.now(timezone.utc).isoformat(),"requested_start":start.isoformat(),"requested_end":end.isoformat(),"filters":filters,"filter_fingerprint":fp,"status":status,"pages_received":len(pages),"pages":pages,"repeated_page":locals().get("repeated"),"empty_terminating_page":locals().get("empty_terminating_page"),"pagination_stop_reason":("COES returned a recognized 96-slot page containing aggregate footer rows but no meter observations" if status=="COMPLETE_BY_EMPTY_MEASUREMENT_PAGE" else ("COES returned a byte-identical response to an earlier page" if status=="STOPPED_ON_REPEATED_PAGE" else None)),"pagination_contract":("nroPagina observed; repeated page is a stop signal; completeness not certified" if status=="STOPPED_ON_REPEATED_PAGE" else ("nroPagina observed; aggregate-only 96-slot page is an explicit terminal-page signal; not independent total-count verification" if status=="COMPLETE_BY_EMPTY_MEASUREMENT_PAGE" else "nroPagina observed; short-page heuristic is not independent total-count verification")),"pagination_completeness":("EMPTY_TERMINAL_PAGE_OBSERVED" if status=="COMPLETE_BY_EMPTY_MEASUREMENT_PAGE" else ("NOT_CERTIFIED" if status in {"STOPPED_ON_REPEATED_PAGE","INCOMPLETE_PAGE_LIMIT"} else "SHORT_PAGE_HEURISTIC")),"training_authorized":False,"measurement_semantics":"HOLD: interval statistic, unit, boundary and availability not verified"}
        (self.output_dir/f"sicoes_meter_list_{start:%Y%m%d}_{end:%Y%m%d}_{fp}.summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        return summary
def main()->int:
    p=argparse.ArgumentParser(description=__doc__); p.add_argument("--date-from",required=True,type=date.fromisoformat); p.add_argument("--date-to",required=True,type=date.fromisoformat); p.add_argument("--companies",required=True); p.add_argument("--generation-type",default="1"); p.add_argument("--central",default="1"); p.add_argument("--parameter",default="1"); p.add_argument("--output-dir",type=Path,default=Path("data/raw/coes/sicoes_meter_list")); p.add_argument("--pause-seconds",type=float,default=0.25); p.add_argument("--timeout",type=int,default=120); p.add_argument("--max-pages",type=int,default=500); p.add_argument("--cookie-env",default="COES_COOKIE")
    a=p.parse_args()
    if a.date_to<a.date_from: p.error("--date-to must be on or after --date-from")
    d=SICOESMeterListDownloader(a.output_dir,companies=a.companies,generation_type=a.generation_type,central=a.central,parameter=a.parameter,pause_seconds=a.pause_seconds,timeout=a.timeout,cookie=os.getenv(a.cookie_env),max_pages=a.max_pages)
    result=d.run(a.date_from,a.date_to); print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if result["status"] in {"COMPLETE_BY_EMPTY_MEASUREMENT_PAGE","COMPLETE_BY_SHORT_PAGE_HEURISTIC","STOPPED_ON_REPEATED_PAGE"} else 2
if __name__=="__main__": raise SystemExit(main())
