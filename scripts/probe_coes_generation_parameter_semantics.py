"""Compare COES MedidoresGeneracion responses for multiple dates in one year.

This is a source-contract probe only. It does not infer timestamps, units, plant
identity, energy semantics, or training readiness.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API_ROOT = "https://appserver.coes.org.pe/waMediciones/api/MedidoresGeneracion"
DEFAULT_DATES = ("2024-01-01", "2024-06-01", "2024-12-01")


def parse_rows(payload: bytes) -> list[dict]:
    value = json.loads(payload.decode("utf-8-sig"))
    if isinstance(value, dict):
        keys = {str(key).casefold(): key for key in value}
        for wrapper in ("data", "value", "d"):
            if wrapper in keys:
                value = value[keys[wrapper]]
                break
    if not isinstance(value, list):
        raise ValueError(f"Expected JSON array, received {type(value).__name__}")
    return [row for row in value if isinstance(row, dict) and "$ref" not in row]


def profile_payload(payload: bytes) -> dict:
    rows = parse_rows(payload)
    point_codes = {
        str(next((v for k, v in row.items() if str(k).casefold() == "ptomedicodi"), "")).strip()
        for row in rows
    }
    point_codes.discard("")
    descriptions: dict[str, int] = {}
    for row in rows:
        value = next((v for k, v in row.items() if str(k).casefold() == "tipoinfocodidesc"), None)
        if value is not None:
            label = str(value).strip()
            descriptions[label] = descriptions.get(label, 0) + 1
    return {
        "record_count": len(rows),
        "distinct_point_codes": len(point_codes),
        "point_codes_sha256": hashlib.sha256(
            "\n".join(sorted(point_codes)).encode("utf-8")
        ).hexdigest(),
        "measurement_descriptions": descriptions,
        "raw_bytes": len(payload),
        "raw_sha256": hashlib.sha256(payload).hexdigest(),
    }


def fetch_date(date_value: str, output_dir: Path, timeout: int = 300) -> dict:
    date = datetime.strptime(date_value, "%Y-%m-%d").date()
    url = f"{API_ROOT}?{urlencode({'fechaInicio': date_value})}"
    request = Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "SINELEC-P02-source-contract-probe/1.0"},
    )
    with urlopen(request, timeout=timeout) as response:
        payload = response.read()
        status = response.status
        content_type = response.headers.get("Content-Type", "")
    profile = profile_payload(payload)
    filename = f"coes_medidores_generacion_parameter_{date_value}.json"
    (output_dir / filename).write_bytes(payload)
    return {
        "requested_date": date_value,
        "requested_year": date.year,
        "endpoint": url,
        "http_status": status,
        "content_type": content_type,
        "raw_file": filename,
        **profile,
    }


def build_report(results: list[dict], created_at: str | None = None) -> dict:
    successful = [item for item in results if item.get("http_status") == 200]
    hashes = {item.get("raw_sha256") for item in successful}
    profiles = {
        (
            item.get("record_count"),
            item.get("distinct_point_codes"),
            item.get("point_codes_sha256"),
            json.dumps(item.get("measurement_descriptions", {}), sort_keys=True),
        )
        for item in successful
    }
    comparable = len(successful) == len(results) and len(results) > 1
    identical = comparable and len(hashes) == 1
    same_profile = comparable and len(profiles) == 1
    return {
        "source": "COES Medidores de Generación API",
        "created_at_utc": created_at or datetime.now(UTC).isoformat(),
        "results": results,
        "assessment": {
            "all_requests_succeeded": len(successful) == len(results),
            "raw_responses_identical": identical if comparable else None,
            "profiles_identical": same_profile if comparable else None,
            "interpretation": (
                "Responses for the tested dates are byte-identical. This is evidence "
                "that fechaInicio may select an annual/static collection, but does not "
                "prove the API's complete temporal semantics."
                if identical else
                "Responses differ or the comparison is incomplete. Inspect preserved "
                "raw responses; differences alone do not establish row-level timestamps."
                if comparable else
                "Insufficient successful responses for comparison."
            ),
            "training_ready": False,
            "timestamp_semantics": "NOT ESTABLISHED",
            "unit_semantics": "NOT ESTABLISHED",
            "plant_identity": "NOT ESTABLISHED",
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dates", default=",".join(DEFAULT_DATES),
                        help="Comma-separated ISO dates within the same year")
    parser.add_argument("--output-dir", default="outputs/coes_generation_probe")
    args = parser.parse_args()
    dates = [item.strip() for item in args.dates.split(",") if item.strip()]
    if len(dates) < 2:
        parser.error("At least two dates are required")
    try:
        parsed = [datetime.strptime(item, "%Y-%m-%d").date() for item in dates]
    except ValueError as exc:
        parser.error(str(exc))
    if len({item.year for item in parsed}) != 1:
        parser.error("All dates must belong to the same year")
    if len(set(dates)) != len(dates):
        parser.error("Dates must be unique")

    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for date_value in dates:
        try:
            results.append(fetch_date(date_value, output_dir))
        except (HTTPError, URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
            results.append({
                "requested_date": date_value,
                "http_status": None,
                "error": f"{type(exc).__name__}: {exc}",
            })
    report = build_report(results)
    (output_dir / "parameter_semantics_probe.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["assessment"]["all_requests_succeeded"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
