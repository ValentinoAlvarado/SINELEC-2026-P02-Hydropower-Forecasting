"""Download the 77 COES hydro technical-sheet pages without manual browsing.

Preserves each HTTP response as HTML with URL, retrieval timestamp, status,
content type, byte count and SHA-256. This first acquisition pass deliberately
does not infer or normalize engineering fields from a dynamic HTML shell.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

BASE_URL = "https://www.coes.org.pe/Portal/equipamiento/fichatecnica/IndexDetalle"
CATALOG = Path("configs/coes_hydro_technical_sheets.json")


def build_url(id_elemento: int, id_ficha: int = 31) -> str:
    return f"{BASE_URL}?idFicha={id_ficha}&idElemento={id_elemento}"


def acquire(catalog_path: Path, output_dir: Path, pause: float = 0.8) -> dict:
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    elements = catalog["elements"]
    if catalog.get("id_ficha") != 31 or len(elements) != 77:
        raise ValueError("Catalog contract requires id_ficha=31 and exactly 77 elements")
    output_dir.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (compatible; SINELEC-P02 research acquisition)",
        "Accept": "text/html,application/xhtml+xml",
    })
    results = []
    for element in elements:
        element_id = int(element["id_elemento"])
        url = build_url(element_id, catalog["id_ficha"])
        stem = f"coes_hydro_{element_id}"
        html_path = output_dir / f"{stem}.html"
        manifest_path = output_dir / f"{stem}.manifest.json"
        try:
            response = session.get(url, timeout=60)
            response.raise_for_status()
            body = response.content
            html_path.write_bytes(body)
            record = {
                "id_ficha": catalog["id_ficha"],
                "id_elemento": element_id,
                "name_from_inventory": element["name"],
                "company_from_inventory": element["company"],
                "source_url": response.url,
                "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
                "http_status": response.status_code,
                "content_type": response.headers.get("Content-Type"),
                "raw_file": html_path.name,
                "raw_bytes": len(body),
                "raw_sha256": hashlib.sha256(body).hexdigest(),
                "extraction_status": "RAW_HTML_SAVED_REQUIRES_CONTENT_INSPECTION",
            }
            manifest_path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            results.append({**record, "status": "SAVED"})
        except Exception as exc:
            results.append({"id_elemento": element_id, "source_url": url, "status": "FAILED",
                            "error": f"{type(exc).__name__}: {exc}"})
        time.sleep(pause)
    summary = {
        "source": "COES Ficha Técnica - Central Hidroeléctrica",
        "id_ficha": catalog["id_ficha"],
        "expected_elements": len(elements),
        "saved": sum(x["status"] == "SAVED" for x in results),
        "failed": [x for x in results if x["status"] == "FAILED"],
        "results": results,
    }
    (output_dir / "acquisition_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=CATALOG)
    parser.add_argument("--output-dir", type=Path, default=Path("data/raw/coes/technical_sheets"))
    parser.add_argument("--pause-seconds", type=float, default=0.8)
    args = parser.parse_args()
    result = acquire(args.catalog, args.output_dir, args.pause_seconds)
    print(json.dumps({k: result[k] for k in ("expected_elements", "saved", "failed")}, ensure_ascii=False))
    return 1 if result["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
