"""Acquire COES ficha-tecnica JavaScript dependencies and map client-side API calls.

The detail HTML is a dynamic shell. This script preserves the exact JavaScript
assets referenced by it and emits a reviewable endpoint-discovery report.
It does not guess API parameters or claim that a candidate endpoint is verified.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

import requests

BASE = "https://www.coes.org.pe"
ASSETS = (
    "/Portal/Areas/Equipamiento/Content/Script/fichatecnica/fichatecnicadetalle.js?v=1.2.4",
    "/Portal/Areas/Equipamiento/Content/Script/fichatecnica/fichatecnicadetallevista.js?v=1.2.4",
)
URL_LITERAL = re.compile(r"""(?P<quote>['"`])(?P<url>(?:https?://|/)[^'"`\s]+)(?P=quote)""")
AJAX_CALL = re.compile(r"\$\.ajax\s*\(|\$\.(?:get|post)\s*\(|\bfetch\s*\(", re.I)
DYNAMIC_MARKERS = re.compile(
    r"ajax|fetch\s*\(|url\s*:|method\s*:|type\s*:|contentType|dataType|"
    r"btnExportarReporte|detalle_ficha_tecnica|idElemento|idFicha",
    re.I,
)


def discover_text(text: str, source: str = "inline") -> dict:
    urls = sorted({m.group("url") for m in URL_LITERAL.finditer(text)})
    calls = []
    for match in AJAX_CALL.finditer(text):
        start, end = max(0, match.start() - 250), min(len(text), match.end() + 900)
        calls.append({"offset": match.start(), "context": text[start:end]})
    markers = []
    for match in DYNAMIC_MARKERS.finditer(text):
        line = text.count("\n", 0, match.start()) + 1
        markers.append({"line": line, "token": match.group(0)})
    return {"source": source, "url_literals": urls, "request_call_count": len(calls),
            "request_calls": calls, "dynamic_markers": markers}


def acquire(output_dir: Path, timeout: float = 45.0) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0 (compatible; SINELEC-P02 research)",
                            "Accept": "application/javascript,text/javascript,*/*"})
    assets_dir = output_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    records, failures = [], []
    for asset in ASSETS:
        url = urljoin(BASE, asset)
        try:
            response = session.get(url, timeout=timeout)
            response.raise_for_status()
            body = response.content
            name = Path(asset.split("?", 1)[0]).name
            path = assets_dir / name
            path.write_bytes(body)
            text = body.decode(response.encoding or "utf-8", errors="replace")
            analysis = discover_text(text, source=url)
            record = {"url": response.url, "http_status": response.status_code,
                      "content_type": response.headers.get("Content-Type"),
                      "saved_file": str(path).replace("\\", "/"), "bytes": len(body),
                      "sha256": hashlib.sha256(body).hexdigest(), **analysis}
            records.append(record)
        except Exception as exc:
            failures.append({"url": url, "error": f"{type(exc).__name__}: {exc}"})
    report = {
        "source": "COES public Ficha Técnica - Central Hidroeléctrica",
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "assets_expected": len(ASSETS), "assets_saved": len(records),
        "failures": failures, "assets": records,
        "interpretation": (
            "URL literals and request-call contexts are discovery leads only. "
            "Verify HTTP method, parameters, response schema and element identity "
            "against live requests before implementing extraction."
        ),
    }
    (output_dir / "javascript_discovery_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path,
                        default=Path("data/raw/coes/technical_sheets/javascript_discovery"))
    parser.add_argument("--timeout", type=float, default=45.0)
    args = parser.parse_args()
    report = acquire(args.output_dir, args.timeout)
    print(json.dumps({k: report[k] for k in ("assets_expected", "assets_saved", "failures")},
                     ensure_ascii=False))
    return 1 if report["failures"] or report["assets_saved"] != report["assets_expected"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
