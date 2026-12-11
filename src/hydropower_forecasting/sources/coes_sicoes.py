"""COES SICOES monthly acquisition adapter with verified local month reuse."""
from __future__ import annotations

import calendar
from datetime import date
from pathlib import Path
from typing import Any

from hydropower_forecasting.sources.base import AcquisitionWindow, DataSource
from hydropower_forecasting.sources.coes_sicoes_downloader import SICOESMeterListDownloader


class COESSICOESSource(DataSource):
    source_id = "coes_sicoes_generation_meters"

    def __init__(
        self,
        raw_dir: str | Path,
        *,
        companies: str,
        generation_type: str = "1",
        central: str = "1",
        parameter: str = "1",
        pause_seconds: float = 0.25,
        timeout: int = 120,
        cookie: str | None = None,
        max_pages: int = 500,
    ) -> None:
        super().__init__(raw_dir)
        if not companies.strip():
            raise ValueError("Explicit COES company IDs are required.")
        self.companies = companies
        self.filters = {
            "generation_type": generation_type,
            "central": central,
            "parameter": parameter,
        }
        self.pause_seconds = pause_seconds
        self.timeout = timeout
        self.cookie = cookie
        self.max_pages = max_pages

    @staticmethod
    def monthly_windows(window: AcquisitionWindow) -> list[AcquisitionWindow]:
        result: list[AcquisitionWindow] = []
        year, month = window.start.year, window.start.month
        while (year, month) <= (window.end.year, window.end.month):
            first = date(year, month, 1)
            last = date(year, month, calendar.monthrange(year, month)[1])
            result.append(AcquisitionWindow(max(first, window.start), min(last, window.end)))
            if month == 12:
                year, month = year + 1, 1
            else:
                month += 1
        return result

    def _downloader(self) -> SICOESMeterListDownloader:
        return SICOESMeterListDownloader(
            self.raw_dir,
            companies=self.companies,
            generation_type=self.filters["generation_type"],
            central=self.filters["central"],
            parameter=self.filters["parameter"],
            pause_seconds=self.pause_seconds,
            timeout=self.timeout,
            cookie=self.cookie,
            max_pages=self.max_pages,
        )

    def acquire(self, window: AcquisitionWindow) -> dict[str, Any]:
        return self._downloader().run(window.start, window.end)

    def acquire_history(self, window: AcquisitionWindow) -> dict[str, Any]:
        downloader = self._downloader()
        windows = self.monthly_windows(window)
        cache_probe = getattr(downloader, "load_cached_summary", None)
        cache_results = (
            [
                cache_probe(part.start, part.end, max_pages=self.max_pages)
                for part in windows
            ]
            if callable(cache_probe)
            else [None] * len(windows)
        )
        needs_network = any(
            result is None or result.get("execution_status") == "RESUME_REQUIRED"
            for result in cache_results
        )
        session = downloader._new_session() if needs_network else None
        monthly: list[dict[str, Any]] = []
        try:
            for index, part in enumerate(windows, start=1):
                cached = cache_results[index - 1]
                print(
                    f"[{index}/{len(windows)}] COES {part.start:%Y-%m} ...",
                    flush=True,
                )
                if cached is not None and cached.get("execution_status") != "RESUME_REQUIRED":
                    result = cached
                else:
                    result = downloader.run(
                        part.start,
                        part.end,
                        session=session,
                        close_session=False,
                    )
                monthly.append(result)
                print(
                    f"    {result['status']} | {result['pages_received']} páginas | "
                    f"{result.get('execution_status', 'UNKNOWN')}",
                    flush=True,
                )
        finally:
            if session is not None:
                session.close()

        statuses = [item.get("status", "UNKNOWN") for item in monthly]
        all_empty_terminated = bool(monthly) and all(
            item == "COMPLETE_BY_EMPTY_MEASUREMENT_PAGE" for item in statuses
        )
        all_short_heuristic = bool(monthly) and all(
            item == "COMPLETE_BY_SHORT_PAGE_HEURISTIC" for item in statuses
        )
        acquisition_status = (
            "ALL_MONTHS_EMPTY_TERMINATED"
            if all_empty_terminated
            else "ALL_MONTHS_SHORT_PAGE_HEURISTIC"
            if all_short_heuristic
            else "INCOMPLETE_OR_UNCERTIFIED"
        )
        execution_statuses = [
            item.get("execution_status", "UNKNOWN") for item in monthly
        ]
        return {
            "source_id": self.source_id,
            "requested_start": window.start.isoformat(),
            "requested_end": window.end.isoformat(),
            "partition": "calendar_month",
            "company_ids": self.companies,
            "filters": self.filters,
            "months_requested": len(monthly),
            "months": monthly,
            "months_reused": execution_statuses.count("REUSED_VALID_CACHE"),
            "months_resumed": execution_statuses.count("RESUMED_INCOMPLETE_CACHE"),
            "months_newly_acquired": execution_statuses.count("ACQUIRED"),
            "acquisition_status": acquisition_status,
            "pagination_completeness_certified": False,
            "terminal_page_evidence": (
                "EMPTY_AGGREGATE_ONLY_96_SLOT_PAGE" if all_empty_terminated else None
            ),
            "date_resolved_payload_required": True,
            "measurement_semantics": "HOLD",
            "training_authorized": False,
        }
