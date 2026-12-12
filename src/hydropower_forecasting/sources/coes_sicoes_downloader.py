"""Download COES SICOES meter-generation pages with checksum-verified monthly reuse.

Existing complete monthly exports are reused without an HTTP request. A month
stopped only because of max_pages can resume from the next unacquired page.
Conflicting or orphaned RAW files fail closed and are never overwritten.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import requests

from hydropower_forecasting.sources.coes_sicoes_html import is_empty_measurement_page

BASE_URL = "https://www.coes.org.pe/Portal/mediciones/medidoresgeneracion"
LIST_URL = BASE_URL + "/lista"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "Chrome/158.0.0.0 Safari/537.36"
)
TERMINAL_STATUSES = {
    "COMPLETE_BY_EMPTY_MEASUREMENT_PAGE",
    "COMPLETE_BY_SHORT_PAGE_HEURISTIC",
    "STOPPED_ON_REPEATED_PAGE",
}
VALID_STATUSES = TERMINAL_STATUSES | {"INCOMPLETE_PAGE_LIMIT"}


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def filter_fingerprint(filters: dict[str, str]) -> str:
    return hashlib.sha256(
        json.dumps(
            filters,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()[:12]


def build_payload(
    start: date,
    end: date,
    *,
    companies: str,
    generation_type: str = "1",
    central: str = "1",
    parameter: str = "1",
    page: int = 1,
) -> dict[str, str]:
    if end < start or page < 1:
        raise ValueError("Invalid date range or page.")
    ids = [item.strip() for item in companies.split(",") if item.strip()]
    if not ids or any(not item.isdigit() for item in ids):
        raise ValueError("companies must contain numeric COES company IDs.")
    return {
        "fechaInicial": start.strftime("%d/%m/%Y"),
        "fechaFinal": end.strftime("%d/%m/%Y"),
        "empresas": ",".join(ids),
        "tiposGeneracion": generation_type,
        "central": central,
        "parametro": parameter,
        "nroPagina": str(page),
    }


def is_html_table_response(response: requests.Response) -> bool:
    return (
        response.status_code == 200
        and "html" in response.headers.get("Content-Type", "").casefold()
        and b"<table" in response.content[:4096].lower()
    )


class SICOESMeterListDownloader:
    def __init__(
        self,
        output_dir: Path,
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
        self.output_dir = Path(output_dir)
        self.companies = ",".join(
            item.strip() for item in companies.split(",") if item.strip()
        )
        self.generation_type = generation_type
        self.central = central
        self.parameter = parameter
        self.pause_seconds = max(0.0, pause_seconds)
        self.timeout = timeout
        self.cookie = cookie
        self.max_pages = max_pages

    @property
    def filters(self) -> dict[str, str]:
        return {
            "company_ids": self.companies,
            "generation_type_id": self.generation_type,
            "central_filter_id": self.central,
            "parameter_id": self.parameter,
        }

    def _stem(self, start: date, end: date) -> str:
        return (
            f"sicoes_meter_list_{start:%Y%m%d}_{end:%Y%m%d}_"
            f"{filter_fingerprint(self.filters)}"
        )

    def _summary_path(self, start: date, end: date) -> Path:
        return self.output_dir / f"{self._stem(start, end)}.summary.json"

    def _page_paths(self, start: date, end: date, page: int) -> tuple[Path, Path]:
        stem = f"{self._stem(start, end)}_p{page:04d}"
        return self.output_dir / f"{stem}.html", self.output_dir / f"{stem}.manifest.json"

    def _new_session(self) -> requests.Session:
        session = requests.Session()
        session.headers.update({
            "User-Agent": USER_AGENT,
            "Origin": "https://www.coes.org.pe",
            "Referer": BASE_URL,
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "*/*",
        })
        if self.cookie:
            session.headers["Cookie"] = self.cookie
        response = session.get(BASE_URL, timeout=self.timeout)
        response.raise_for_status()
        return session

    def _request_page(
        self,
        session: requests.Session,
        start: date,
        end: date,
        page: int,
        *,
        payload: dict[str, str] | None = None,
    ) -> requests.Response:
        request_payload = payload or build_payload(
            start,
            end,
            companies=self.companies,
            generation_type=self.generation_type,
            central=self.central,
            parameter=self.parameter,
            page=page,
        )
        response = session.post(
            LIST_URL,
            data=request_payload,
            headers={"Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"},
            timeout=self.timeout,
        )
        if response.status_code >= 400:
            body = response.content[:1000].decode("utf-8", errors="replace")
            raise RuntimeError(
                f"COES /lista HTTP {response.status_code}; {len(response.content)} "
                f"bytes; body={body!r}"
            )
        if not is_html_table_response(response):
            raise RuntimeError(
                f"Unexpected COES response HTTP {response.status_code}, "
                f"{response.headers.get('Content-Type')!r}, {len(response.content)} bytes."
            )
        return response

    def _load_cached_summary(
        self,
        start: date,
        end: date,
        *,
        max_pages: int,
    ) -> dict[str, Any] | None:
        """Return a checksum-verified cache, or None when no reusable cache exists."""
        summary_path = self._summary_path(start, end)
        if not summary_path.is_file():
            orphaned = list(self.output_dir.glob(f"{self._stem(start, end)}_p*.html"))
            orphaned += list(self.output_dir.glob(f"{self._stem(start, end)}_p*.manifest.json"))
            if orphaned:
                raise FileExistsError(
                    "SICOES monthly page files exist without a summary manifest. "
                    "Preserve and inspect these files before retrying: "
                    + ", ".join(path.name for path in orphaned[:10])
                )
            return None

        try:
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError(f"Cannot read SICOES monthly summary: {summary_path}") from exc

        expected = {
            "requested_start": start.isoformat(),
            "requested_end": end.isoformat(),
            "filters": self.filters,
            "filter_fingerprint": filter_fingerprint(self.filters),
        }
        for key, value in expected.items():
            if summary.get(key) != value:
                raise ValueError(
                    f"SICOES monthly cache fingerprint mismatch for {key}: "
                    f"{summary.get(key)!r} != {value!r}. Existing RAW is unchanged."
                )

        status = str(summary.get("status") or "")
        pages = summary.get("pages")
        if status not in VALID_STATUSES or not isinstance(pages, list):
            raise ValueError(
                f"SICOES monthly cache has an unsupported status/page inventory: {status!r}."
            )
        if int(summary.get("pages_received", -1)) != len(pages):
            raise ValueError("SICOES monthly summary page count does not match its page inventory.")

        seen_pages: set[int] = set()
        seen_hashes: set[str] = set()
        for item in pages:
            page_number = int(item.get("page", 0))
            if page_number < 1 or page_number in seen_pages:
                raise ValueError("SICOES monthly summary has invalid or duplicate page numbers.")
            seen_pages.add(page_number)
            raw_path, meta_path = self._page_paths(start, end, page_number)
            if raw_path.name != item.get("raw_file") or meta_path.name != item.get("manifest_file"):
                raise ValueError(f"SICOES page path mismatch for page {page_number}.")
            if not raw_path.is_file() or not meta_path.is_file():
                raise FileNotFoundError(
                    f"SICOES cached page {page_number} has a missing RAW or sidecar file."
                )
            raw_hash = sha256_file(raw_path)
            metadata = json.loads(meta_path.read_text(encoding="utf-8"))
            expected_hash = str(item.get("sha256") or "")
            expected_bytes = int(item.get("bytes", -1))
            if (
                raw_path.stat().st_size != expected_bytes
                or raw_hash != expected_hash
                or metadata.get("raw_sha256") != expected_hash
                or int(metadata.get("raw_bytes", -1)) != expected_bytes
                or metadata.get("page_number") != page_number
                or metadata.get("window_start") != start.isoformat()
                or metadata.get("window_end") != end.isoformat()
                or metadata.get("filter_fingerprint") != filter_fingerprint(self.filters)
            ):
                raise ValueError(
                    f"SICOES cached page {page_number} failed SHA/metadata verification: {raw_path}."
                )
            if raw_hash in seen_hashes:
                raise ValueError("SICOES cached summary contains duplicate page content.")
            seen_hashes.add(raw_hash)

        if seen_pages != set(range(1, len(pages) + 1)):
            raise ValueError("SICOES cached pages are not a contiguous sequence from page 1.")

        summary = dict(summary)
        summary["execution_status"] = "REUSED_VALID_CACHE"
        summary["cache_verified_pages"] = len(pages)
        # A terminal page state is reusable. An incomplete page-limit state is
        # reusable only when the caller has not raised max_pages.
        if status == "INCOMPLETE_PAGE_LIMIT" and len(pages) < max_pages:
            summary["execution_status"] = "RESUME_REQUIRED"
            return summary
        return summary

    def load_cached_summary(
        self,
        start: date,
        end: date,
        *,
        max_pages: int | None = None,
    ) -> dict[str, Any] | None:
        """Public cache probe used by multi-month acquisition to avoid opening HTTP."""
        self.output_dir.mkdir(parents=True, exist_ok=True)
        return self._load_cached_summary(
            start,
            end,
            max_pages=max_pages or self.max_pages,
        )

    def _save_page(
        self,
        start: date,
        end: date,
        page: int,
        response: requests.Response,
    ) -> dict[str, Any]:
        raw = response.content
        digest = sha256_bytes(raw)
        raw_path, meta_path = self._page_paths(start, end, page)
        if raw_path.exists():
            if raw_path.read_bytes() != raw:
                raise FileExistsError(f"Refusing to overwrite different SICOES RAW page: {raw_path}")
        else:
            raw_path.write_bytes(raw)

        metadata = {
            "source": "COES SICOES Medidores de Generación /lista",
            "endpoint": LIST_URL,
            "method": "POST",
            "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
            "window_start": start.isoformat(),
            "window_end": end.isoformat(),
            "filters": self.filters,
            "filter_fingerprint": filter_fingerprint(self.filters),
            "request_payload": build_payload(
                start,
                end,
                companies=self.companies,
                generation_type=self.generation_type,
                central=self.central,
                parameter=self.parameter,
                page=page,
            ),
            "page_number": page,
            "response_status": response.status_code,
            "response_content_type": response.headers.get("Content-Type"),
            "raw_file": raw_path.name,
            "raw_bytes": len(raw),
            "raw_sha256": digest,
            "transformations": [],
        }
        if meta_path.exists():
            existing = json.loads(meta_path.read_text(encoding="utf-8"))
            if existing.get("raw_sha256") != digest:
                raise ValueError(f"SICOES RAW manifest mismatch: {meta_path}")
            if int(existing.get("raw_bytes", -1)) != len(raw):
                raise ValueError(f"SICOES RAW manifest byte count mismatch: {meta_path}")
        else:
            temp_meta = meta_path.with_suffix(meta_path.suffix + ".tmp")
            temp_meta.write_text(
                json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            temp_meta.replace(meta_path)
        return {
            "page": page,
            "raw_file": raw_path.name,
            "manifest_file": meta_path.name,
            "bytes": len(raw),
            "sha256": digest,
        }

    def _write_summary(
        self,
        start: date,
        end: date,
        *,
        status: str,
        pages: list[dict[str, Any]],
        repeated_page: int | None = None,
        empty_terminating_page: int | None = None,
        execution_status: str,
    ) -> dict[str, Any]:
        pagination_contract = (
            "nroPagina observed; repeated page is a stop signal; completeness not certified"
            if status == "STOPPED_ON_REPEATED_PAGE"
            else (
                "nroPagina observed; aggregate-only 96-slot page is an explicit terminal-page signal; "
                "not independent total-count verification"
                if status == "COMPLETE_BY_EMPTY_MEASUREMENT_PAGE"
                else (
                    "nroPagina observed; max_pages reached before any recognized terminal page; "
                    "resume from the next page after increasing max_pages"
                    if status == "INCOMPLETE_PAGE_LIMIT"
                    else "nroPagina observed; short-page heuristic is not independent total-count verification"
                )
            )
        )
        summary = {
            "source": "COES SICOES Medidores de Generación /lista",
            "endpoint": LIST_URL,
            "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "requested_start": start.isoformat(),
            "requested_end": end.isoformat(),
            "filters": self.filters,
            "filter_fingerprint": filter_fingerprint(self.filters),
            "status": status,
            "execution_status": execution_status,
            "pages_received": len(pages),
            "pages": pages,
            "repeated_page": repeated_page,
            "empty_terminating_page": empty_terminating_page,
            "pagination_stop_reason": (
                "COES returned a recognized 96-slot page containing aggregate footer rows but no meter observations"
                if status == "COMPLETE_BY_EMPTY_MEASUREMENT_PAGE"
                else (
                    "COES returned a byte-identical response to an earlier page"
                    if status == "STOPPED_ON_REPEATED_PAGE"
                    else None
                )
            ),
            "pagination_contract": pagination_contract,
            "pagination_completeness": (
                "EMPTY_TERMINAL_PAGE_OBSERVED"
                if status == "COMPLETE_BY_EMPTY_MEASUREMENT_PAGE"
                else (
                    "NOT_CERTIFIED"
                    if status in {"STOPPED_ON_REPEATED_PAGE", "INCOMPLETE_PAGE_LIMIT"}
                    else "SHORT_PAGE_HEURISTIC"
                )
            ),
            "training_authorized": False,
        }
        path = self._summary_path(start, end)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temporary.replace(path)
        return summary

    def run(
        self,
        start: date,
        end: date,
        *,
        max_pages: int | None = None,
        session: requests.Session | None = None,
        close_session: bool = True,
    ) -> dict[str, Any]:
        if end < start:
            raise ValueError("end date must be on or after start date.")
        limit = max_pages or self.max_pages
        if limit < 1:
            raise ValueError("max_pages must be >= 1.")
        self.output_dir.mkdir(parents=True, exist_ok=True)

        cached = self._load_cached_summary(start, end, max_pages=limit)
        if cached is not None and cached["execution_status"] != "RESUME_REQUIRED":
            return cached

        if cached is None:
            pages: list[dict[str, Any]] = []
            seen_hashes: set[str] = set()
            start_page = 1
        else:
            pages = list(cached["pages"])
            seen_hashes = {str(item["sha256"]) for item in pages}
            start_page = len(pages) + 1

        own_session = session is None
        active = session or self._new_session()
        status = "INCOMPLETE_PAGE_LIMIT"
        repeated_page = None
        empty_terminating_page = None
        try:
            for page in range(start_page, limit + 1):
                response = self._request_page(active, start, end, page)
                digest = sha256_bytes(response.content)
                if digest in seen_hashes:
                    status = "STOPPED_ON_REPEATED_PAGE"
                    repeated_page = page
                    break
                seen_hashes.add(digest)
                pages.append(self._save_page(start, end, page, response))

                if page > 1 and is_empty_measurement_page(response.content):
                    status = "COMPLETE_BY_EMPTY_MEASUREMENT_PAGE"
                    empty_terminating_page = page
                    break
                if page > 1 and len(response.content) < 512:
                    status = "COMPLETE_BY_SHORT_PAGE_HEURISTIC"
                    break
                if page == limit:
                    status = "INCOMPLETE_PAGE_LIMIT"
                    break
                if self.pause_seconds:
                    time.sleep(self.pause_seconds)
        finally:
            if close_session and own_session:
                active.close()

        execution_status = (
            "RESUMED_INCOMPLETE_CACHE"
            if cached is not None
            else "ACQUIRED"
        )
        return self._write_summary(
            start,
            end,
            status=status,
            pages=pages,
            repeated_page=repeated_page,
            empty_terminating_page=empty_terminating_page,
            execution_status=execution_status,
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date-from", required=True, type=date.fromisoformat)
    parser.add_argument("--date-to", required=True, type=date.fromisoformat)
    parser.add_argument("--companies", required=True)
    parser.add_argument("--generation-type", default="1")
    parser.add_argument("--central", default="1")
    parser.add_argument("--parameter", default="1")
    parser.add_argument("--output-dir", type=Path, default=Path("data/raw/coes/sicoes_meter_list"))
    parser.add_argument("--pause-seconds", type=float, default=0.25)
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--max-pages", type=int, default=500)
    parser.add_argument("--cookie-env", default="COES_COOKIE")
    args = parser.parse_args()
    if args.date_to < args.date_from:
        parser.error("--date-to must be on or after --date-from")
    downloader = SICOESMeterListDownloader(
        args.output_dir,
        companies=args.companies,
        generation_type=args.generation_type,
        central=args.central,
        parameter=args.parameter,
        pause_seconds=args.pause_seconds,
        timeout=args.timeout,
        cookie=os.getenv(args.cookie_env),
        max_pages=args.max_pages,
    )
    result = downloader.run(args.date_from, args.date_to)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] in {
        "COMPLETE_BY_EMPTY_MEASUREMENT_PAGE",
        "COMPLETE_BY_SHORT_PAGE_HEURISTIC",
        "STOPPED_ON_REPEATED_PAGE",
        "INCOMPLETE_PAGE_LIMIT",
    } else 2


if __name__ == "__main__":
    raise SystemExit(main())
