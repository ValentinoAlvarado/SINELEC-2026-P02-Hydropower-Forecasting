"""Resumable monthly downloader for the public COES SICOES meter export.

Protocol adapted from ValentinoAlvarado/Gridvia_Analytics/src/sources/coes.py:
GET portal session -> POST /validarexportacion -> POST /exportar ->
GET /descargar?tipo=... . Filter identifiers are explicit CLI inputs: solar
company IDs and plant aliases from Gridvia are intentionally not reused.

Each response is stored byte-for-byte with a JSON manifest. No CSV rows are
filtered, dates imputed, or measurements transformed.
"""
from __future__ import annotations

import argparse
import calendar
import hashlib
import json
import os
import time
from datetime import date, datetime, timezone
from pathlib import Path

import requests

BASE_URL = "https://www.coes.org.pe/Portal/mediciones/medidoresgeneracion"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"


def month_windows(start: date, end: date):
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        first = date(year, month, 1)
        last = date(year, month, calendar.monthrange(year, month)[1])
        yield max(first, start), min(last, end)
        month += 1
        if month == 13:
            year += 1
            month = 1


def build_payload(start: date, end: date, *, companies: str,
                  generation_type: str, central: str, parameter_id: str,
                  export_type: str) -> dict[str, str]:
    return {
        "fechaInicial": start.strftime("%d/%m/%Y"),
        "fechaFinal": end.strftime("%d/%m/%Y"),
        "empresas": companies,
        "tiposGeneracion": generation_type,
        "central": central,
        "parametros": parameter_id,
        "tipo": export_type,
    }


def filter_fingerprint(filters: dict[str, str]) -> str:
    """Return a stable short digest for the exact SICOES filter selection."""
    canonical = json.dumps(
        filters, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]


def is_csv_response(response: requests.Response) -> bool:
    content_type = response.headers.get("Content-Type", "").casefold()
    body = response.content.lstrip()[:512].lower()
    looks_like_html = body.startswith(b"<!doctype html") or body.startswith(b"<html")
    return (
        response.status_code == 200
        and len(response.content) > 0
        and not looks_like_html
        and any(token in content_type for token in ("csv", "text", "octet", "excel"))
    )


class SICOESHydroDownloader:
    def __init__(self, output_dir: Path, *, companies: str,
                 generation_type: str, central: str, parameter_id: str,
                 export_type: str = "3",
                 pause_seconds: float = 2.5, timeout: int = 120,
                 cookie: str | None = None):
        self.output_dir = Path(output_dir)
        self.companies = companies
        self.generation_type = generation_type
        self.central = central
        self.parameter_id = parameter_id
        self.export_type = export_type
        self.pause_seconds = pause_seconds
        self.timeout = timeout
        self.cookie = cookie
        self.base_session = None

    def _new_session(self):
        session = requests.Session()
        session.headers.update({
            "User-Agent": USER_AGENT,
            "Origin": "https://www.coes.org.pe",
            "Referer": BASE_URL,
            "X-Requested-With": "XMLHttpRequest",
        })
        if self.cookie:
            session.headers["Cookie"] = self.cookie
        session.get(BASE_URL, timeout=60)
        return session

    def _download_window(self, session, start: date, end: date):
        payload = build_payload(
            start, end, companies=self.companies,
            generation_type=self.generation_type, central=self.central,
            parameter_id=self.parameter_id, export_type=self.export_type,
        )
        form_headers = {
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"
        }
        validation = session.post(
            BASE_URL + "/validarexportacion", headers=form_headers,
            data=payload, timeout=self.timeout,
        )
        validation.raise_for_status()
        export = session.post(
            BASE_URL + "/exportar", headers=form_headers,
            data=payload, timeout=self.timeout,
        )
        export.raise_for_status()
        response = session.get(
            BASE_URL + "/descargar", params={"tipo": self.export_type},
            timeout=self.timeout,
        )
        return response, payload, validation.status_code, export.status_code

    def run(self, start: date, end: date) -> list[dict]:
        if end < start:
            raise ValueError("end date must be on or after start date")
        self.output_dir.mkdir(parents=True, exist_ok=True)
        session = self._new_session()
        results = []
        for window_start, window_end in month_windows(start, end):
            expected_filters = {
                "company_ids": self.companies,
                "generation_type_id": self.generation_type,
                "central_filter_id": self.central,
                "parameter_id": self.parameter_id,
                "export_type": self.export_type,
            }
            filter_digest = filter_fingerprint(expected_filters)
            stem = (
                f"sicoes_hydro_{window_start:%Y%m%d}_{window_end:%Y%m%d}"
                f"_{filter_digest}"
            )
            raw_path = self.output_dir / f"{stem}.csv"
            manifest_path = self.output_dir / f"{stem}.manifest.json"
            if raw_path.is_file() and manifest_path.is_file():
                try:
                    cached_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                    cache_matches = (
                        cached_manifest.get("window_start") == window_start.isoformat()
                        and cached_manifest.get("window_end") == window_end.isoformat()
                        and cached_manifest.get("filters") == expected_filters
                        and cached_manifest.get("raw_sha256")
                        == hashlib.sha256(raw_path.read_bytes()).hexdigest()
                    )
                except (OSError, json.JSONDecodeError, TypeError):
                    cache_matches = False
                if cache_matches:
                    results.append({**cached_manifest, "cache": "HIT"})
                    continue

            last_error = None
            for attempt in (1, 2):
                try:
                    response, payload, validation_status, export_status = self._download_window(
                        session, window_start, window_end
                    )
                    if not is_csv_response(response):
                        raise RuntimeError(
                            f"Export did not return a CSV (HTTP {response.status_code}, "
                            f"Content-Type={response.headers.get('Content-Type')!r}, "
                            f"bytes={len(response.content)})"
                        )
                    raw_path.write_bytes(response.content)
                    digest = hashlib.sha256(response.content).hexdigest()
                    manifest = {
                        "source": "COES SICOES Medidores de Generación",
                        "source_url": BASE_URL,
                        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
                        "window_start": window_start.isoformat(),
                        "window_end": window_end.isoformat(),
                        "filters": expected_filters,
                        "filter_fingerprint": filter_digest,
                        "http": {
                            "download_status": response.status_code,
                            "validation_status": validation_status,
                            "export_status": export_status,
                            "content_type": response.headers.get("Content-Type"),
                        },
                        "raw_file": raw_path.name,
                        "raw_bytes": len(response.content),
                        "raw_sha256": digest,
                        "date_semantics": "query window only; CSV Medifecha values remain authoritative",
                        "transformations": [],
                    }
                    manifest_path.write_text(
                        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8",
                    )
                    results.append({**manifest, "cache": "MISS"})
                    last_error = None
                    break
                except Exception as exc:
                    last_error = f"{type(exc).__name__}: {exc}"
                    if attempt == 1:
                        session.close()
                        session = self._new_session()
            if last_error:
                failure = {
                    "window_start": window_start.isoformat(),
                    "window_end": window_end.isoformat(),
                    "status": "FAILED",
                    "error": last_error,
                }
                results.append(failure)
                (self.output_dir / f"{stem}.failure.json").write_text(
                    json.dumps(failure, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
            time.sleep(self.pause_seconds)

        summary = {
            "source": "COES SICOES Medidores de Generación",
            "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "requested_start": start.isoformat(),
            "requested_end": end.isoformat(),
            "downloaded_windows": sum(x.get("status") != "FAILED" for x in results),
            "failed_windows": [x for x in results if x.get("status") == "FAILED"],
            "results": results,
            "raw_preservation": "byte-for-byte; each successful CSV has a SHA-256 manifest",
        }
        (self.output_dir / "acquisition_summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date-from", required=True, type=date.fromisoformat)
    parser.add_argument("--date-to", required=True, type=date.fromisoformat)
    parser.add_argument("--companies", required=True,
                        help="COES company IDs copied from the SICOES filter; comma-separated")
    parser.add_argument("--generation-type", required=True,
                        help="Exact COES generation-type ID selected in SICOES")
    parser.add_argument("--central", required=True,
                        help="Exact COES central-filter value selected in SICOES")
    parser.add_argument("--parameter", required=True,
                        help="Exact COES meter parameter ID selected in the SICOES parameter filter")
    parser.add_argument("--export-type", default="3",
                        help="COES export format ID; Gridvia uses 3 for CSV")
    parser.add_argument("--output-dir", type=Path,
                        default=Path("data/raw/coes/sicoes_generation_meter"))
    parser.add_argument("--pause-seconds", type=float, default=2.5)
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--cookie-env", default="COES_COOKIE",
                        help="Environment variable containing an optional session cookie")
    args = parser.parse_args()
    if args.date_to < args.date_from:
        parser.error("--date-to must be on or after --date-from")
    downloader = SICOESHydroDownloader(
        args.output_dir, companies=args.companies,
        generation_type=args.generation_type, central=args.central,
        parameter_id=args.parameter, export_type=args.export_type,
        pause_seconds=args.pause_seconds,
        timeout=args.timeout, cookie=os.getenv(args.cookie_env),
    )
    results = downloader.run(args.date_from, args.date_to)
    print(json.dumps({
        "windows": len(results),
        "failed": sum(x.get("status") == "FAILED" for x in results),
        "output_dir": str(args.output_dir),
    }, ensure_ascii=False))
    return 2 if any(x.get("status") == "FAILED" for x in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
