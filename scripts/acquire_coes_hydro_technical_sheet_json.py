"""Acquire raw JSON from the COES GenerarDetalleFichaTecnica endpoint."""
from __future__ import annotations
import argparse, hashlib, json, time
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin
import requests

ENDPOINT_PATH="/Portal/equipamiento/fichatecnica/GenerarDetalleFichaTecnica"
REQUIRED_FIELDS=("hfTipoElemento","hfTipoElementoId","hfCodigo","hfCodigoFicha")

class HiddenInputParser(HTMLParser):
    def __init__(self):
        super().__init__(); self.values={}
    def handle_starttag(self, tag, attrs):
        if tag.lower()!="input": return
        item=dict(attrs)
        if item.get("type","").lower()!="hidden": return
        key=item.get("id") or item.get("name")
        if key: self.values[key]=item.get("value","")

def parse_hidden_fields(html):
    parser=HiddenInputParser(); parser.feed(html); return parser.values

def build_payload(fields,id_elemento,id_ficha):
    missing=[k for k in REQUIRED_FIELDS if not fields.get(k)]
    if missing: raise ValueError("HTML is missing required hidden fields: "+", ".join(missing))
    if fields["hfCodigo"].strip()!=str(id_elemento): raise ValueError(f"HTML element id mismatch: expected {id_elemento}, got {fields['hfCodigo']}")
    if fields["hfCodigoFicha"].strip()!=str(id_ficha): raise ValueError(f"HTML ficha id mismatch: expected {id_ficha}, got {fields['hfCodigoFicha']}")
    return {"tipo":fields["hfTipoElemento"],"idTipo":fields["hfTipoElementoId"],"idElemento":str(id_elemento),"idFicha":str(id_ficha)}

def acquire(catalog_path,html_dir,output_dir,timeout=60.0,pause=0.8):
    catalog=json.loads(catalog_path.read_text(encoding="utf-8")); elements=catalog["elements"]
    if catalog.get("id_ficha")!=31 or len(elements)!=77: raise ValueError("Catalog contract requires id_ficha=31 and exactly 77 elements")
    output_dir.mkdir(parents=True,exist_ok=True); session=requests.Session()
    session.headers.update({"User-Agent":"Mozilla/5.0 (compatible; SINELEC-P02 research acquisition)","Accept":"application/json, text/javascript, */*; q=0.01","X-Requested-With":"XMLHttpRequest","Referer":"https://www.coes.org.pe/Portal/equipamiento/fichatecnica"})
    results=[]
    for element in elements:
        eid=int(element["id_elemento"]); stem=f"coes_hydro_{eid}"; hp=html_dir/f"{stem}.html"
        try:
            if not hp.exists(): raise FileNotFoundError(f"Missing source HTML: {hp}")
            payload=build_payload(parse_hidden_fields(hp.read_text(encoding="utf-8",errors="replace")),eid,int(catalog["id_ficha"]))
            page_url=f"https://www.coes.org.pe/Portal/equipamiento/fichatecnica/IndexDetalle?idFicha={catalog['id_ficha']}&idElemento={eid}"
            page=session.get(page_url,timeout=timeout); page.raise_for_status()
            response=session.post(urljoin(page.url,ENDPOINT_PATH),data=payload,timeout=timeout); response.raise_for_status()
            body=response.content; parsed=response.json()
            if not isinstance(parsed,dict): raise ValueError(f"Expected JSON object, received {type(parsed).__name__}")
            if str(parsed.get("Resultado"))=="-1": raise ValueError(f"COES rejected ficha request: {parsed.get('Mensaje')}")
            raw=output_dir/f"{stem}.json"; raw.write_bytes(body)
            manifest={"id_ficha":int(catalog["id_ficha"]),"id_elemento":eid,"name_from_inventory":element["name"],"company_from_inventory":element["company"],"source_page_url":page.url,"request_url":response.url,"request_method":"POST","request_payload":payload,"retrieved_at_utc":datetime.now(timezone.utc).isoformat(),"http_status":response.status_code,"content_type":response.headers.get("Content-Type"),"raw_file":raw.name,"raw_bytes":len(body),"raw_sha256":hashlib.sha256(body).hexdigest(),"top_level_keys":sorted(parsed),"resultado":parsed.get("Resultado"),"extraction_status":"RAW_JSON_SAVED_REQUIRES_FIELD_LEVEL_REVIEW"}
            (output_dir/f"{stem}.manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
            results.append({**manifest,"status":"SAVED"})
        except Exception as exc: results.append({"id_elemento":eid,"status":"FAILED","error":f"{type(exc).__name__}: {exc}"})
        time.sleep(pause)
    summary={"source":"COES GenerarDetalleFichaTecnica JSON","endpoint_path":ENDPOINT_PATH,"expected_elements":len(elements),"saved":sum(x["status"]=="SAVED" for x in results),"failed":[x for x in results if x["status"]=="FAILED"],"results":results}
    (output_dir/"acquisition_summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return summary

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument("--catalog",type=Path,default=Path("configs/coes_hydro_technical_sheets.json")); p.add_argument("--html-dir",type=Path,default=Path("data/raw/coes/technical_sheets")); p.add_argument("--output-dir",type=Path,default=Path("data/raw/coes/technical_sheets/json")); p.add_argument("--timeout",type=float,default=60); p.add_argument("--pause-seconds",type=float,default=.8); a=p.parse_args()
    r=acquire(a.catalog,a.html_dir,a.output_dir,a.timeout,a.pause_seconds); print(json.dumps({k:r[k] for k in ("expected_elements","saved","failed")},ensure_ascii=False)); return 1 if r["failed"] else 0
if __name__=="__main__": raise SystemExit(main())
