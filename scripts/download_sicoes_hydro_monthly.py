"""Download COES SICOES meter-generation pages via the observed /lista POST.

Raw HTML responses are immutable. The browser-observed pagination field is
nroPagina; terminal-page detection is deliberately conservative because the
COES paging metadata contract has not yet been documented.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from datetime import date, datetime, timezone
from pathlib import Path

import requests

BASE_URL = "https://www.coes.org.pe/Portal/mediciones/medidoresgeneracion"
LIST_URL = BASE_URL + "/lista"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/158.0.0.0 Safari/537.36"


def filter_fingerprint(filters: dict[str, str]) -> str:
    canonical = json.dumps(filters, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]


def build_payload(start: date, end: date, *, companies: str, generation_type: str = "1",
                  central: str = "1", parameter: str = "1", page: int = 1) -> dict[str, str]:
    if end < start:
        raise ValueError("end date must be on or after start date")
    if page < 1:
        raise ValueError("page must be >= 1")
    ids = [item.strip() for item in companies.split(",") if item.strip()]
    if not ids:
        raise ValueError("companies must contain at least one ID")
    invalid_ids = [item for item in ids if not item.isdigit()]
    if invalid_ids:
        raise ValueError(
            "companies must contain numeric COES company IDs; invalid values: "
            + ", ".join(invalid_ids)
        )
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
    content_type = response.headers.get("Content-Type", "").casefold()
    body = response.content[:4096].lower()
    return response.status_code == 200 and "html" in content_type and b"<table" in body


class SICOESMeterListDownloader:
    def __init__(self, output_dir: Path, *, companies: str, generation_type: str = "1",
                 central: str = "1", parameter: str = "1", pause_seconds: float = 1.0,
                 timeout: int = 120, cookie: str | None = None, max_pages: int = 500):
        self.output_dir = Path(output_dir)
        self.companies = ",".join(x.strip() for x in companies.split(",") if x.strip())
        self.generation_type = generation_type
        self.central = central
        self.parameter = parameter
        self.pause_seconds = pause_seconds
        self.timeout = timeout
        self.cookie = cookie
        self.max_pages = max_pages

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
        landing = session.get(BASE_URL, timeout=self.timeout)
        landing.raise_for_status()
        return session

    def _request_page(self, session, start: date, end: date, page: int):
        payload = build_payload(start, end, companies=self.companies,
            generation_type=self.generation_type, central=self.central,
            parameter=self.parameter, page=page)
        response = session.post(LIST_URL, data=payload, headers={
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"
        }, timeout=self.timeout)
        if response.status_code >= 400:
            # Preserve server diagnostics; never include request headers or cookies.
            body = response.text[:3000]
            raise RuntimeError(
                f"COES /lista request failed: HTTP {response.status_code}; "
                f"Content-Type={response.headers.get('Content-Type')!r}; "
                f"response_bytes={len(response.content)}; "
                f"response_body_first_3000_chars={body!r}"
            )
        if not is_html_table_response(response):
            raise RuntimeError(
                "Unexpected /lista response; expected HTML table, got "
                f"HTTP {response.status_code}, {response.headers.get('Content-Type')!r}, "
                f"{len(response.content)} bytes"
            )
        return response, payload

    def run(self, start: date, end: date, *, max_pages: int | None = None) -> dict:
        if end < start:
            raise ValueError("end date must be on or after start date")
        page_limit = max_pages or self.max_pages
        if page_limit < 1:
            raise ValueError("max_pages must be >= 1")
        self.output_dir.mkdir(parents=True, exist_ok=True)
        filters = {
            "company_ids": self.companies,
            "generation_type_id": self.generation_type,
            "central_filter_id": self.central,
            "parameter_id": self.parameter,
        }
        fingerprint = filter_fingerprint(filters)
        session = self._new_session()
        pages, seen_hashes = [], set()
        status = "INCOMPLETE_PAGE_LIMIT"
        try:
            for page in range(1, page_limit + 1):
                response, payload = self._request_page(session, start, end, page)
                raw = response.content
                digest = hashlib.sha256(raw).hexdigest()
                if digest in seen_hashes:
                    # COES may repeat the final available page when nroPagina
                    # exceeds the result set. This is an operational stop,
                    # not proof that the acquired dataset is complete.
                    status = "STOPPED_ON_REPEATED_PAGE"
                    repeated_page = page
                    break
                seen_hashes.add(digest)
                stem = f"sicoes_meter_list_{start:%Y%m%d}_{end:%Y%m%d}_p{page:04d}_{fingerprint}"
                raw_path = self.output_dir / f"{stem}.html"
                manifest_path = self.output_dir / f"{stem}.manifest.json"
                if raw_path.exists() and raw_path.read_bytes() != raw:
                    raise FileExistsError(f"Refusing to overwrite different raw page: {raw_path}")
                raw_path.write_bytes(raw) if not raw_path.exists() else None
                manifest = {
                    "source": "COES SICOES Medidores de Generación /lista",
                    "endpoint": LIST_URL, "method": "POST",
                    "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
                    "window_start": start.isoformat(), "window_end": end.isoformat(),
                    "filters": filters, "filter_fingerprint": fingerprint,
                    "request_payload": payload, "page_number": page,
                    "response_status": response.status_code,
                    "response_content_type": response.headers.get("Content-Type"),
                    "raw_file": raw_path.name, "raw_bytes": len(raw),
                    "raw_sha256": digest, "transformations": [],
                }
                if manifest_path.exists():
                    old = json.loads(manifest_path.read_text(encoding="utf-8"))
                    if old.get("raw_sha256") != digest:
                        raise ValueError(f"Raw manifest mismatch: {manifest_path}")
                else:
                    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+"\n",
                                             encoding="utf-8")
                pages.append({"page": page, "raw_file": raw_path.name,
                              "manifest_file": manifest_path.name, "bytes": len(raw),
                              "sha256": digest})
                # Short-page stop is a heuristic only; no COES total-page contract
                # has been observed. A repeated hash or max-pages bound are explicit.
                if page > 1 and len(raw) < 512:
                    status = "COMPLETE_BY_SHORT_PAGE_HEURISTIC"
                    break
                if page == page_limit:
                    status = "INCOMPLETE_PAGE_LIMIT"
                    break
                time.sleep(self.pause_seconds)
        finally:
            session.close()
        summary = {
            "source": "COES SICOES Medidores de Generación /lista",
            "endpoint": LIST_URL, "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "requested_start": start.isoformat(), "requested_end": end.isoformat(),
            "filters": filters, "filter_fingerprint": fingerprint, "status": status,
            "pages_received": len(pages), "pages": pages,
            "repeated_page": locals().get("repeated_page"),
            "pagination_stop_reason": (
                "COES returned a byte-identical response to an earlier page"
                if status == "STOPPED_ON_REPEATED_PAGE" else None
            ),
            "pagination_contract": "nroPagina observed; identical response used as stop signal, completeness not certified",
            "training_authorized": False,
            "measurement_semantics": "HOLD: interval statistic, unit, boundary and availability not verified",
        }
        summary_path = self.output_dir / (
            f"sicoes_meter_list_{start:%Y%m%d}_{end:%Y%m%d}_{fingerprint}.summary.json")
        summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2)+"\n",
                                encoding="utf-8")
        return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date-from", required=True, type=date.fromisoformat)
    parser.add_argument("--date-to", required=True, type=date.fromisoformat)
    parser.add_argument("--companies", required=True)
    parser.add_argument("--generation-type", default="1")
    parser.add_argument("--central", default="1")
    parser.add_argument("--parameter", default="1")
    parser.add_argument("--output-dir", type=Path, default=Path("data/raw/coes/sicoes_meter_list"))
    parser.add_argument("--pause-seconds", type=float, default=1.0)
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--max-pages", type=int, default=500)
    parser.add_argument("--cookie-env", default="COES_COOKIE")
    args = parser.parse_args()
    if args.date_to < args.date_from:
        parser.error("--date-to must be on or after --date-from")
    downloader = SICOESMeterListDownloader(
        args.output_dir, companies=args.companies, generation_type=args.generation_type,
        central=args.central, parameter=args.parameter, pause_seconds=args.pause_seconds,
        timeout=args.timeout, cookie=os.getenv(args.cookie_env), max_pages=args.max_pages)
    result = downloader.run(args.date_from, args.date_to)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    # A repeated response is a normal stop condition, not proof of completeness.
    return 0 if result["status"] in {
        "COMPLETE_BY_SHORT_PAGE_HEURISTIC", "STOPPED_ON_REPEATED_PAGE"
    } else 2


if __name__ == "__main__":
    raise SystemExit(main())
