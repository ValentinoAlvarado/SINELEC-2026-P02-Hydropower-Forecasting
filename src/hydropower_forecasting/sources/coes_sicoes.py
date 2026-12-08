"""COES SICOES monthly acquisition adapter with one reusable HTTP session."""
from __future__ import annotations
import calendar
from datetime import date
from pathlib import Path
from hydropower_forecasting.sources.base import AcquisitionWindow, DataSource
from hydropower_forecasting.sources.coes_sicoes_downloader import SICOESMeterListDownloader

class COESSICOESSource(DataSource):
    source_id = "coes_sicoes_generation_meters"
    def __init__(self, raw_dir: str | Path, *, companies: str, generation_type: str = "1", central: str = "1", parameter: str = "1", pause_seconds: float = 0.25, timeout: int = 120, cookie: str | None = None, max_pages: int = 500) -> None:
        super().__init__(raw_dir)
        if not companies.strip(): raise ValueError("Explicit COES company IDs are required")
        self.companies=companies
        self.filters={"generation_type":generation_type,"central":central,"parameter":parameter}
        self.pause_seconds,self.timeout,self.cookie,self.max_pages=pause_seconds,timeout,cookie,max_pages
    @staticmethod
    def monthly_windows(window: AcquisitionWindow) -> list[AcquisitionWindow]:
        result=[]; year,month=window.start.year,window.start.month
        while (year,month)<=(window.end.year,window.end.month):
            first=date(year,month,1); last=date(year,month,calendar.monthrange(year,month)[1])
            result.append(AcquisitionWindow(max(first,window.start),min(last,window.end)))
            if month==12: year,month=year+1,1
            else: month+=1
        return result
    def acquire(self,window:AcquisitionWindow)->dict:
        d=SICOESMeterListDownloader(self.raw_dir,companies=self.companies,generation_type=self.filters["generation_type"],central=self.filters["central"],parameter=self.filters["parameter"],pause_seconds=self.pause_seconds,timeout=self.timeout,cookie=self.cookie,max_pages=self.max_pages)
        return d.run(window.start,window.end)
    def acquire_history(self,window:AcquisitionWindow)->dict:
        d=SICOESMeterListDownloader(self.raw_dir,companies=self.companies,generation_type=self.filters["generation_type"],central=self.filters["central"],parameter=self.filters["parameter"],pause_seconds=self.pause_seconds,timeout=self.timeout,cookie=self.cookie,max_pages=self.max_pages)
        session=d._new_session(); monthly=[]; windows=self.monthly_windows(window)
        try:
            for i,part in enumerate(windows,1):
                print(f"[{i}/{len(windows)}] COES {part.start:%Y-%m} ...",flush=True)
                result=d.run(part.start,part.end,session=session,close_session=False); monthly.append(result)
                print(f"    {result['status']} | {result['pages_received']} páginas",flush=True)
        finally: session.close()
        statuses=[x.get("status","UNKNOWN") for x in monthly]
        all_empty_terminated=bool(monthly) and all(x=="COMPLETE_BY_EMPTY_MEASUREMENT_PAGE" for x in statuses)
        all_short_heuristic=bool(monthly) and all(x=="COMPLETE_BY_SHORT_PAGE_HEURISTIC" for x in statuses)
        acquisition_status=(
            "ALL_MONTHS_EMPTY_TERMINATED" if all_empty_terminated
            else "ALL_MONTHS_SHORT_PAGE_HEURISTIC" if all_short_heuristic
            else "INCOMPLETE_OR_UNCERTIFIED"
        )
        return {"source_id":self.source_id,"requested_start":window.start.isoformat(),"requested_end":window.end.isoformat(),"partition":"calendar_month","company_ids":self.companies,"filters":self.filters,"months_requested":len(monthly),"months":monthly,"acquisition_status":acquisition_status,"pagination_completeness_certified":False,"terminal_page_evidence":"EMPTY_AGGREGATE_ONLY_96_SLOT_PAGE" if all_empty_terminated else None,"date_resolved_payload_required":True,"measurement_semantics":"HOLD","training_authorized":False}
