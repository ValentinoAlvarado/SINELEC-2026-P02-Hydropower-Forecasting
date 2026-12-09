#!/usr/bin/env python3
"""Diagnose COES central-page unit links and ListaEquipo/ListaGrupo payloads.

This diagnostic is read-only: it does not download, overwrite, or promote source data.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import yaml

from scripts.acquire_coes_hydro_static import parse_unit_links


PATTERNS = {
    "verDetalle": r"\bverDetalle\s*\(",
    "IndexDetalle": r"IndexDetalle",
    "idFicha": r"idFicha",
    "idElemento": r"idElemento",
    "onclick": r"\bonclick\s*=",
    "href": r"\bhref\s*=",
    "unidad": r"unidad(?:es)?",
    "generador": r"generador(?:es)?",
    "ListaEquipo": r"ListaEquipo",
    "ListaGrupo": r"ListaGrupo",
    "ajax_or_fetch": r"ajax|XMLHttpRequest|fetch\s*\(",
}

SNIPPET_PATTERNS = ("verDetalle", "idFicha", "idElemento", "onclick", "unidad", "generador")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _clip(value: Any, limit: int = 500) -> Any:
    if isinstance(value, str):
        return value if len(value) <= limit else value[:limit] + "…"
    if isinstance(value, dict):
        return {str(k): _clip(v, limit) for k, v in value.items()}
    if isinstance(value, list):
        return [_clip(v, limit) for v in value]
    return value


class InteractiveAttributeParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.items: list[dict[str, Any]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {str(k): v for k, v in attrs if v is not None}
        relevant = {
            key: value for key, value in values.items()
            if key.casefold() in {"href", "onclick", "id", "name", "role"}
            or key.casefold().startswith("data-")
        }
        if relevant and len(self.items) < 100:
            self.items.append({"tag": tag, "attributes": _clip(relevant, 300)})


def inspect_html(html_path: Path) -> dict[str, Any]:
    if not html_path.is_file():
        return {"exists": False, "path": str(html_path)}
    raw = html_path.read_bytes()
    html = raw.decode("utf-8", errors="replace")
    parser = InteractiveAttributeParser()
    parser.feed(html)
    counts = {name: len(re.findall(pattern, html, flags=re.IGNORECASE))
              for name, pattern in PATTERNS.items()}
    snippets: dict[str, list[str]] = {}
    for name in SNIPPET_PATTERNS:
        pattern = PATTERNS[name]
        matches = list(re.finditer(pattern, html, flags=re.IGNORECASE))[:3]
        if matches:
            snippets[name] = [
                " ".join(html[max(0, match.start() - 140):match.end() + 220].split())
                for match in matches
            ]
    return {
        "exists": True,
        "path": str(html_path),
        "bytes": len(raw),
        "sha256": _sha256(raw),
        "unit_links_detected_by_current_parser": parse_unit_links(html),
        "pattern_counts": counts,
        "interactive_attributes": parser.items,
        "keyword_snippets": snippets,
    }


def inspect_payload(json_path: Path) -> dict[str, Any]:
    if not json_path.is_file():
        return {"exists": False, "path": str(json_path)}
    raw = json_path.read_bytes()
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        return {
            "exists": True, "path": str(json_path), "bytes": len(raw),
            "sha256": _sha256(raw), "payload_type": type(payload).__name__,
        }

    collections: dict[str, Any] = {}
    for key in ("ListaEquipo", "ListaGrupo"):
        rows = payload.get(key) or []
        if isinstance(rows, list):
            collections[key] = {
                "row_count": len(rows),
                "row_keys": sorted({str(k) for row in rows if isinstance(row, dict) for k in row}),
                "rows": [_clip(row) for row in rows if isinstance(row, dict)],
            }
        else:
            collections[key] = {"value_type": type(rows).__name__, "value": _clip(rows)}

    ficha = payload.get("FichaTecnica") or {}
    return {
        "exists": True,
        "path": str(json_path),
        "bytes": len(raw),
        "sha256": _sha256(raw),
        "top_level_keys": sorted(payload),
        "ficha_tecnica_keys": sorted(ficha) if isinstance(ficha, dict) else [],
        "ficha_title": (
            ficha.get("Fteqnombre") or ficha.get("Titulo")
            if isinstance(ficha, dict) else None
        ),
        "collections": collections,
    }


def build_diagnostic(
    mapping_path: str | Path,
    raw_root: str | Path,
    output_path: str | Path | None = None,
) -> dict[str, Any]:
    mapping_file = Path(mapping_path).expanduser().resolve()
    raw = Path(raw_root).expanduser().resolve()
    config = yaml.safe_load(mapping_file.read_text(encoding="utf-8"))
    mappings = config.get("mappings") if isinstance(config, dict) else None
    if not isinstance(mappings, list):
        raise ValueError("Bridge config must contain a mappings list.")

    centrals = []
    for mapping in mappings:
        central_id = int(mapping["central_element_id"])
        html_path = raw / f"coes_hydro_{central_id}.html"
        json_path = raw / "json" / f"coes_hydro_{central_id}.json"
        centrals.append({
            "rule_id": mapping["rule_id"],
            "candidate_group": mapping["candidate_group"],
            "central_element_id": central_id,
            "html": inspect_html(html_path),
            "json": inspect_payload(json_path),
        })

    report = {
        "dataset_id": "P02_COES_UNIT_DISCOVERY_DIAGNOSTIC",
        "central_count": len(centrals),
        "unit_links_detected": sum(
            len(item["html"].get("unit_links_detected_by_current_parser", []))
            for item in centrals
        ),
        "lista_equipo_rows": sum(
            item["json"].get("collections", {}).get("ListaEquipo", {}).get("row_count", 0)
            for item in centrals
        ),
        "lista_grupo_rows": sum(
            item["json"].get("collections", {}).get("ListaGrupo", {}).get("row_count", 0)
            for item in centrals
        ),
        "centrals": centrals,
        "limitations": [
            "The diagnostic reports source structures; it does not infer unit ficha IDs from equipment codes.",
            "Equipment labels and element codes are not treated as official unit or meter identity.",
            "No source files are modified and no model/training authorization is changed.",
        ],
    }
    if output_path is not None:
        destination = Path(output_path).expanduser().resolve()
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        report["output_path"] = str(destination)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mapping",
        type=Path,
        default=Path("configs/coes_series_static_bridge.yaml"),
    )
    parser.add_argument(
        "--raw-root",
        type=Path,
        default=Path("data/raw/coes/technical_sheets"),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(
            "data/processed/coes_series_static_bridge_2018_2026/"
            "P02_COES_unit_discovery_diagnostic.json"
        ),
    )
    args = parser.parse_args()
    report = build_diagnostic(args.mapping, args.raw_root, args.output)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
