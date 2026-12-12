"""Download monthly COES Portal generation exports for hydroelectric generation.

This adapts the proven Gridvia Analytics Portal workflow:
GET landing page -> POST validarexportacion -> POST exportar -> GET descargar.
The export form follows the field names used by the previously working COES portal
client (parametros and tipo); the downloaded period is validated independently.
Raw CSV responses are preserved unchanged with SHA-256 manifests. The script does
not infer plant identity, units, interval timestamps, or measurement boundaries.
"""

from __future__ import annotations

import argparse
import calendar
import csv
import hashlib
import json
import os
import time
from datetime import UTC, datetime, date
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://www.coes.org.pe/Portal/mediciones/medidoresgeneracion"
GENERATION_TYPE_HYDRO = "1"
COES_MEASUREMENT_GROUP = "1"
ACTIVE_POWER_PARAMETER = "1"  # COES portal option: Potencia Activa (MW)
DOWNLOAD_TYPE = "3"  # CSV export
DEFAULT_RAW_DIR = ROOT / "data" / "raw" / "coes" / "medidores_generacion_portal"

# Company identifiers retained from the working Gridvia export configuration.
# They are a query scope, not a plant crosswalk or a claim of complete coverage.
# Exact company-ID selection exposed by the COES portal with Empresa = TODOS
# Captured from the portal's selected hidden field; not a hand-maintained legacy list.
EMPRESAS = "14260,69,15214,11772,12439,11777,10481,12056,12362,13196,15478,12896,10628,15707,10420,12708,13165,10901,15571,12584,11480,11095,17,11153,58,19,10684,22,30,27,40,11228,23,24,2,11389,14173,11412,206,11544,11058,12097,10552,11429,12884,15624,15392,10725,11527,10647,15331,14973,11981,11840,11841,12974,10974,11258,11644,11444,11940,12364,11149,11528,12634,15849,12624,13726,12479,14807,11185,13,10916,13965,14537,67,108,11217,12480,15259,11102,13120,11218,11063,149,11323,10784,13966,15009,61,10913,10587,8,138,12758,11103,15080,10,15683,11410,14342,13984,167,10422,180,11146,15014,4,5,9,76,11563,10636,11129,11509,12096,11395,13783,18,48,10582,11064,47,11100,10755,12190,11053,10984,11101,11486,6,11567,10767,11894"


def resolve_cookie(
    cookie: str | None = None,
    environ: dict[str, str] | None = None,
    cookie_file: Path | None = None,
) -> str | None:
    """Resolve COES cookie: CLI value, canonical env, legacy env, then local ignored file."""
    environment = os.environ if environ is None else environ
    explicit = (cookie or "").strip()
    if explicit:
        return explicit
    canonical = environment.get("COES_COOKIE", "").strip()
    legacy = environment.get("COES_PORTAL_COOKIE", "").strip()
    if canonical and legacy and canonical != legacy:
        raise ValueError("COES_COOKIE and COES_PORTAL_COOKIE are both set but differ.")
    if canonical:
        return canonical
    if legacy:
        import warnings
        warnings.warn(
            "COES_PORTAL_COOKIE is deprecated; use COES_COOKIE instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        return legacy
    local_cookie_file = cookie_file or ROOT / "cookie.txt"
    if local_cookie_file.is_file():
        value = local_cookie_file.read_text(encoding="utf-8").strip()
        return value or None
    return None


def make_session(cookie: str | None = None) -> requests.Session:
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Origin": "https://www.coes.org.pe",
        "Referer": BASE,
        "X-Requested-With": "XMLHttpRequest",
    })
    manual_cookie = resolve_cookie(cookie)
    if manual_cookie:
        session.headers["Cookie"] = manual_cookie
    response = session.get(BASE, timeout=60)
    response.raise_for_status()
    return session


def _require_single_month(start_ddmmyyyy: str, end_ddmmyyyy: str) -> None:
    start = datetime.strptime(start_ddmmyyyy, "%d/%m/%Y").date()
    end = datetime.strptime(end_ddmmyyyy, "%d/%m/%Y").date()
    if start > end:
        raise ValueError("COES request start date must not follow end date.")
    if (start.year, start.month) != (end.year, end.month):
        raise ValueError(
            "COES portal requests are limited to one calendar month; "
            f"received {start:%d/%m/%Y} .. {end:%d/%m/%Y}."
        )
    if start.day != 1 or end.day != calendar.monthrange(end.year, end.month)[1]:
        raise ValueError("COES monthly request must cover the complete calendar month.")


def build_payload(start_ddmmyyyy: str, end_ddmmyyyy: str) -> dict[str, str]:
    """Exact COES form fields; every request is constrained to one full month."""
    _require_single_month(start_ddmmyyyy, end_ddmmyyyy)
    return {
        "fechaInicial": start_ddmmyyyy,
        "fechaFinal": end_ddmmyyyy,
        "empresas": EMPRESAS,
        "tiposGeneracion": GENERATION_TYPE_HYDRO,
        "central": COES_MEASUREMENT_GROUP,
        "parametros": ACTIVE_POWER_PARAMETER,
        "tipo": DOWNLOAD_TYPE,
    }


def build_export_payload(start_ddmmyyyy: str, end_ddmmyyyy: str) -> dict[str, str]:
    payload = build_payload(start_ddmmyyyy, end_ddmmyyyy)
    payload["tipo"] = DOWNLOAD_TYPE
    return payload


def es_csv(response: requests.Response) -> bool:
    content_type = response.headers.get("Content-Type", "").lower()
    return (
        response.status_code == 200
        and len(response.content) > 2000
        and ("csv" in content_type or "text" in content_type or "octet" in content_type)
    )


class COESValidationError(RuntimeError):
    def __init__(self, response: requests.Response):
        self.response = response
        self.status_code = response.status_code
        self.detail = response.text
        super().__init__(
            f"COES validation failed: HTTP {self.status_code}; "
            f"Content-Type={response.headers.get('Content-Type', '')!r}; "
            f"bytes={len(response.content)}"
        )


class COESExportError(RuntimeError):
    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        self.detail = detail
        super().__init__(f"COES export failed: HTTP {status_code}; response={detail!r}")


def download_month(
    session: requests.Session, year: int, month: int
) -> requests.Response:
    last_day = calendar.monthrange(year, month)[1]
    start = f"01/{month:02d}/{year}"
    end = f"{last_day:02d}/{month:02d}/{year}"
    form_headers = {
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"
    }
    payload = build_payload(start, end)
    # COES portal's established export flow uses this endpoint. ValidarParametro
    # is a separate UI validation request and does not prepare the downloadable CSV.
    export_payload = build_export_payload(start, end)
    validation = session.post(
        BASE + "/validarexportacion",
        headers=form_headers,
        data=export_payload,
        timeout=120,
    )
    if not 200 <= validation.status_code < 300:
        raise COESValidationError(validation)

    export = session.post(
        BASE + "/exportar",
        headers=form_headers,
        data=export_payload,
        timeout=120,
    )
    if not 200 <= export.status_code < 300:
        detail = export.text[:1000].replace("\\r", " ").replace("\\n", " ")
        raise COESExportError(export.status_code, detail)
    response = session.get(
        BASE + "/descargar",
        params={"tipo": DOWNLOAD_TYPE},
        timeout=120,
    )
    response.coes_validation_status = validation.status_code
    response.coes_export_status = export.status_code
    return response


def validate_csv_period(content: bytes, year: int, month: int) -> tuple[str, str, int]:
    """Return first/last timestamps and row count; reject exports outside the requested month."""
    try:
        text = content.decode("utf-8-sig")
        reader = csv.DictReader(text.splitlines())
        if not reader.fieldnames:
            raise ValueError("CSV has no header")
        timestamp_column = next(
            (name for name in reader.fieldnames if name.strip().lower() == "fechahora"),
            None,
        )
        if timestamp_column is None:
            raise ValueError(f"CSV has no 'fechahora' column; columns={reader.fieldnames[:8]!r}")
        timestamps: list[datetime] = []
        for row in reader:
            raw = (row.get(timestamp_column) or "").strip()
            if not raw:
                continue
            timestamps.append(datetime.strptime(raw, "%d/%m/%Y %H:%M"))
        if not timestamps:
            raise ValueError("CSV contains no parseable timestamps")
    except (UnicodeDecodeError, csv.Error, ValueError) as exc:
        raise RuntimeError(f"CSV period validation failed: {exc}") from exc

    first, last = min(timestamps), max(timestamps)
    if any((stamp.year, stamp.month) != (year, month) for stamp in timestamps):
        raise RuntimeError(
            f"CSV period mismatch: requested {year:04d}-{month:02d}, "
            f"received {first:%Y-%m-%d %H:%M} .. {last:%Y-%m-%d %H:%M}"
        )
    return first.isoformat(sep=" "), last.isoformat(sep=" "), len(timestamps)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest().upper()


def month_sequence(start_year: int, start_month: int, end_year: int, end_month: int):
    year, month = start_year, start_month
    while (year, month) <= (end_year, end_month):
        yield year, month
        month += 1
        if month == 13:
            year += 1
            month = 1


def download_range(
    start_year: int,
    start_month: int,
    end_year: int,
    end_month: int,
    raw_dir: Path = DEFAULT_RAW_DIR,
    pause_seconds: float = 2.5,
    cookie: str | None = None,
) -> dict:
    raw_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = raw_dir / "download_manifest.json"
    manifest = {
        "source": "COES Portal / mediciones / medidoresgeneracion",
        "endpoint": BASE,
        "generation_type": "1",
        "generation_type_label": "HIDROELÉCTRICA (portal filter; verify via browser request)",
        "download_type": DOWNLOAD_TYPE,
        "retrieved_at_utc": datetime.now(UTC).isoformat(),
        "query_scope": "COES portal Empresa=TODOS selected company IDs; completeness of hydro meter coverage not established",
        "files": [],
        "request_granularity": "one complete calendar month per validation/export/download cycle",
        "status": "HOLD",
    }
    session = make_session(cookie)

    for year, month in month_sequence(start_year, start_month, end_year, end_month):
        output = raw_dir / f"hydro_{year}_{month:02d}.csv"
        if output.exists() and output.stat().st_size > 2000:
            try:
                first_timestamp, last_timestamp, row_count = validate_csv_period(
                    output.read_bytes(), year, month
                )
            except Exception as exc:
                raise RuntimeError(
                    f"Existing raw file is not valid for requested period {year}-{month:02d}: {output}: {exc}"
                ) from exc
            manifest["files"].append({
                "year": year, "month": month, "file": str(output.relative_to(ROOT)),
                "bytes": output.stat().st_size, "sha256": sha256_file(output),
                "first_timestamp": first_timestamp, "last_timestamp": last_timestamp,
                "rows": row_count, "status": "EXISTING_UNMODIFIED",
            })
            print(f"{year}-{month:02d}: existing and period-validated, skip")
            continue

        response = None
        try:
            response = download_month(session, year, month)
            if not es_csv(response):
                preview = response.content[:500].decode("utf-8", errors="replace")
                raise RuntimeError(
                    f"Response is not accepted as CSV: download HTTP {response.status_code}; "
                    f"Content-Type={response.headers.get('Content-Type')!r}; "
                    f"bytes={len(response.content)}; preview={preview!r}"
                )
            first_timestamp, last_timestamp, row_count = validate_csv_period(
                response.content, year, month
            )
            # Exclusive creation prevents accidental replacement of a raw source file.
            with output.open("xb") as stream:
                stream.write(response.content)
            item = {
                "year": year, "month": month, "file": str(output.relative_to(ROOT)),
                "bytes": len(response.content), "sha256": sha256_file(output),
                "content_type": response.headers.get("Content-Type", ""),
                "validation_http_status": getattr(response, "coes_validation_status", None),
                "export_http_status": getattr(response, "coes_export_status", None),
                "download_http_status": response.status_code,
                "first_timestamp": first_timestamp,
                "last_timestamp": last_timestamp,
                "rows": row_count,
                "status": "DOWNLOADED",
            }
            manifest["files"].append(item)
            print(f"{year}-{month:02d}: OK ({len(response.content):,} bytes)")
        except FileExistsError:
            raise RuntimeError(f"Raw file appeared during download; refusing overwrite: {output}")
        except Exception as exc:
            failure = {
                "year": year, "month": month, "status": "FAILED", "error": str(exc)
            }
            if isinstance(exc, COESValidationError):
                diagnostic_path = raw_dir / f"diagnostic_validation_{year}_{month:02d}.html"
                diagnostic_path.write_bytes(exc.response.content)
                safe_headers = {
                    key: value for key, value in exc.response.headers.items()
                    if key.lower() not in {"set-cookie", "cookie", "authorization"}
                }
                failure.update({
                    "validation_http_status": exc.status_code,
                    "validation_url": exc.response.url,
                    "validation_content_type": exc.response.headers.get("Content-Type", ""),
                    "validation_response_bytes": len(exc.response.content),
                    "validation_response_file": str(diagnostic_path),
                    "validation_response_headers": safe_headers,
                })
                print(f"Validation diagnostic saved: {diagnostic_path}")
            elif isinstance(exc, COESExportError):
                failure.update({
                    "validation_http_status": 200,
                    "export_http_status": exc.status_code,
                    "export_response": exc.detail,
                })
            if response is not None:
                failure.update({
                    "validation_http_status": getattr(response, "coes_validation_status", None),
                    "export_http_status": getattr(response, "coes_export_status", None),
                    "download_http_status": response.status_code,
                    "content_type": response.headers.get("Content-Type", ""),
                    "response_bytes": len(response.content),
                })
            manifest["files"].append(failure)
            print(f"{year}-{month:02d}: FAILED — {exc}")
            # Stop at the first failure instead of repeating a known-bad request.
            break
        finally:
            time.sleep(pause_seconds)

    manifest["completed_at_utc"] = datetime.now(UTC).isoformat()
    manifest["downloaded_months"] = sum(
        item["status"] == "DOWNLOADED" for item in manifest["files"]
    )
    manifest["existing_months"] = sum(
        item["status"] == "EXISTING_UNMODIFIED" for item in manifest["files"]
    )
    manifest["failed_months"] = sum(
        item["status"] == "FAILED" for item in manifest["files"]
    )
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    session.close()
    print(f"Manifest: {manifest_path}")
    return manifest


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start-year", type=int, default=2018)
    parser.add_argument("--start-month", type=int, default=1)
    parser.add_argument("--end-year", type=int, default=2026)
    parser.add_argument("--end-month", type=int, default=5)
    parser.add_argument("--raw-dir", type=Path, default=DEFAULT_RAW_DIR)
    parser.add_argument("--pause", type=float, default=2.5)
    parser.add_argument(
        "--cookie",
        default=None,
        help="Optional COES session cookie. Preferred environment variable: COES_COOKIE; COES_PORTAL_COOKIE remains a deprecated alias.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    for year, month in (
        (args.start_year, args.start_month),
        (args.end_year, args.end_month),
    ):
        if not 1 <= month <= 12:
            raise SystemExit(f"Invalid month: {month}")
        if year < 2000 or year > 2100:
            raise SystemExit(f"Invalid year: {year}")
    if (args.start_year, args.start_month) > (args.end_year, args.end_month):
        raise SystemExit("Start month must not be after end month.")

    result = download_range(
        args.start_year, args.start_month, args.end_year, args.end_month,
        raw_dir=args.raw_dir, pause_seconds=args.pause, cookie=args.cookie,
    )
    return 0 if result["failed_months"] == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
