#!/usr/bin/env python3
"""Acquire COES plant and generating-unit technical sheets, preserving raw evidence.

Central sheets use idFicha=31. Their structured ListaEquipo collection exposes
child equipment through Equipadre/Equicodi and generator abbreviations (G1/GH1).
Equicodi is proposed as the unit idElemento for ficha idFicha=32, then verified
against COES' live detail page before its unit JSON is accepted. HTML verDetalle
parsing remains only as a compatibility fallback.

RAW HTML/JSON and SHA-256 manifests are preserved. CSV outputs are candidates for
engineering review, not automatically approved AutoGluon static features.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import time
import unicodedata
from collections import defaultdict
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

BASE_URL = "https://sicoes.coes.org.pe"
DETAIL_PATH = "/Portal/equipamiento/fichatecnica/IndexDetalle"
JSON_PATH = "/Portal/equipamiento/fichatecnica/GenerarDetalleFichaTecnica"
CENTRAL_FICHA_ID = 31
UNIT_FICHA_ID = 32
GENERATOR_ABBREVIATION_RE = re.compile(r"^GH?\d+$", re.IGNORECASE)
REQUIRED_HIDDEN = ("hfTipoElemento", "hfTipoElementoId", "hfCodigo", "hfCodigoFicha")
NULL_TOKENS = {"", "-", "—", "–", "na", "n/a", "n.a.", "none", "null", "s/d", "sin dato"}
UNIT_LINK_RE = re.compile(
    r"verDetalle\s*\(\s*['\"]?(?P<ficha>\d+)['\"]?\s*,\s*['\"]?(?P<element>\d+)['\"]?",
    re.IGNORECASE,
)


class HiddenInputParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.values: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "input":
            return
        item = dict(attrs)
        if item.get("type", "").lower() != "hidden":
            return
        key = item.get("id") or item.get("name")
        if key:
            self.values[str(key)] = str(item.get("value") or "")


class UnitLinkParser(HTMLParser):
    """Extract generating-unit element IDs from COES verDetalle(ficha, element) links."""

    def __init__(self) -> None:
        super().__init__()
        self.in_row = False
        self.in_cell = False
        self.cell_text = ""
        self.cells: list[str] = []
        self.hrefs: list[str] = []
        self.units: list[dict[str, Any]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        attrs_dict = dict(attrs)
        if tag == "tr":
            self.in_row = True
            self.cells = []
            self.hrefs = []
        elif self.in_row:
            # COES has exposed the unit action through href and inline event
            # attributes (for example onclick). Collect all attribute values.
            self.hrefs.extend(str(value) for value in attrs_dict.values() if value)
            if tag in {"td", "th"}:
                self.in_cell = True
                self.cell_text = ""

    def handle_data(self, data: str) -> None:
        if self.in_row and self.in_cell:
            self.cell_text += data

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in {"td", "th"} and self.in_row and self.in_cell:
            self.cells.append(" ".join(self.cell_text.split()))
            self.in_cell = False
        elif tag == "tr" and self.in_row:
            for reference in self.hrefs:
                for match in UNIT_LINK_RE.finditer(reference):
                    ficha_id = int(match.group("ficha"))
                    element_id = int(match.group("element"))
                    name = self.cells[1].strip() if len(self.cells) > 1 else ""
                    abbreviation = self.cells[2].strip() if len(self.cells) > 2 else ""
                    self.units.append({
                        "unit_ficha_id": ficha_id,
                        "unit_element_id": element_id,
                        "unit_name": name or None,
                        "unit_abbreviation": abbreviation or None,
                    })
            self.in_row = False
            self.in_cell = False
            self.cells = []
            self.hrefs = []


def parse_hidden_fields(html: str) -> dict[str, str]:
    parser = HiddenInputParser()
    parser.feed(html)
    return parser.values


def parse_unit_links(html: str) -> list[dict[str, Any]]:
    parser = UnitLinkParser()
    parser.feed(html)
    unique: dict[tuple[int, int], dict[str, Any]] = {}
    for row in parser.units:
        unique[(row["unit_ficha_id"], row["unit_element_id"])] = row

    # Fallback across the complete HTML: some SICOES pages place the JavaScript
    # action outside an anchor/table cell or inside a script block.
    for match in UNIT_LINK_RE.finditer(html):
        ficha_id = int(match.group("ficha"))
        element_id = int(match.group("element"))
        unique.setdefault((ficha_id, element_id), {
            "unit_ficha_id": ficha_id,
            "unit_element_id": element_id,
            "unit_name": None,
            "unit_abbreviation": None,
        })
    return [unique[key] for key in sorted(unique)]


def build_payload(hidden: dict[str, str], element_id: int, ficha_id: int) -> dict[str, str]:
    missing = [key for key in REQUIRED_HIDDEN if not hidden.get(key)]
    if missing:
        raise ValueError("La página COES no expone los campos ocultos requeridos: " + ", ".join(missing))
    if hidden["hfCodigo"].strip() != str(element_id):
        raise ValueError(
            f"Código de elemento inconsistente: esperado {element_id}, recibido {hidden['hfCodigo']!r}"
        )
    if hidden["hfCodigoFicha"].strip() != str(ficha_id):
        raise ValueError(
            f"Código de ficha inconsistente: esperado {ficha_id}, recibido {hidden['hfCodigoFicha']!r}"
        )
    return {
        "tipo": hidden["hfTipoElemento"],
        "idTipo": hidden["hfTipoElementoId"],
        "idElemento": str(element_id),
        "idFicha": str(ficha_id),
    }


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def make_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=4,
        connect=3,
        read=2,
        backoff_factor=1.0,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({"GET", "POST"}),
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (compatible; SINELEC-P02 research acquisition)",
        "Accept": "text/html,application/xhtml+xml,application/json,text/javascript,*/*;q=0.8",
    })
    return session


def read_catalog(path: Path) -> dict[str, Any]:
    catalog = json.loads(path.read_text(encoding="utf-8-sig"))
    if int(catalog.get("id_ficha", -1)) != CENTRAL_FICHA_ID:
        raise ValueError(f"El catálogo debe ser id_ficha={CENTRAL_FICHA_ID}.")
    elements = catalog.get("elements")
    if not isinstance(elements, list) or not elements:
        raise ValueError("El catálogo no contiene elementos centrales.")
    ids = [int(row["id_elemento"]) for row in elements]
    if len(ids) != len(set(ids)):
        raise ValueError("El catálogo contiene id_elemento duplicados.")
    if len(ids) != int(catalog.get("inventory_count", len(ids))):
        raise ValueError("inventory_count no coincide con el número de centrales.")
    return catalog


def _paths(raw_root: Path, entity_type: str, element_id: int) -> tuple[Path, Path, Path]:
    if entity_type == "central":
        page = raw_root / f"coes_hydro_{element_id}.html"
        raw_dir = raw_root / "json"
        raw = raw_dir / f"coes_hydro_{element_id}.json"
    elif entity_type == "unit":
        page = raw_root / "unit_pages" / f"coes_hydro_unit_{element_id}.html"
        raw_dir = raw_root / "unit_json"
        raw = raw_dir / f"coes_hydro_unit_{element_id}.json"
    else:
        raise ValueError(f"Tipo de elemento no admitido: {entity_type}")
    return page, raw, raw.with_name(raw.stem + ".manifest.json")


def _valid_cached_raw(raw_path: Path, manifest_path: Path, entity_type: str,
                      element_id: int, ficha_id: int) -> tuple[bool, dict[str, Any]]:
    if not raw_path.exists() or not manifest_path.exists():
        return False, {}
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        if int(manifest.get("id_elemento", -1)) != element_id:
            return False, manifest
        if int(manifest.get("id_ficha", -1)) != ficha_id:
            return False, manifest
        if manifest.get("entity_type") not in (None, entity_type):
            return False, manifest
        if manifest.get("raw_sha256") != sha256_file(raw_path):
            return False, manifest
        json.loads(raw_path.read_bytes())
        return True, manifest
    except Exception:
        return False, {}


def discover_unit_equipment_from_central_json(
    raw_root: str | Path,
    central_id: int,
) -> list[dict[str, Any]]:
    """Read child generating equipment from a validated central JSON payload.

    ListaEquipo carries the parent relation (Equipadre), COES equipment code
    (Equicodi), generator abbreviation, and equipment name. Equicodi is only
    proposed as the unit ficha idElemento; acquire_entity validates it against
    the live idFicha=32 page before the unit RAW is accepted.
    """
    root = Path(raw_root)
    _, central_raw_path, central_manifest_path = _paths(root, "central", central_id)
    valid, manifest = _valid_cached_raw(
        central_raw_path,
        central_manifest_path,
        "central",
        central_id,
        CENTRAL_FICHA_ID,
    )
    if not valid:
        raise ValueError(
            f"Central JSON/manifest is missing or invalid for unit discovery: {central_id}"
        )

    payload = json.loads(central_raw_path.read_bytes())
    equipment_rows = payload.get("ListaEquipo")
    if not isinstance(equipment_rows, list):
        return []

    source_json = central_raw_path.name
    source_sha256 = str(manifest["raw_sha256"])
    discovered: dict[int, dict[str, Any]] = {}
    for row in equipment_rows:
        if not isinstance(row, dict):
            continue
        try:
            parent_id = int(row.get("Equipadre"))
            unit_id = int(row.get("Equicodi"))
        except (TypeError, ValueError):
            continue
        if parent_id != int(central_id) or unit_id <= 0:
            continue

        abbreviation = str(row.get("Equiabrev") or "").strip()
        if not GENERATOR_ABBREVIATION_RE.fullmatch(abbreviation):
            continue

        candidate = {
            "unit_ficha_id": UNIT_FICHA_ID,
            "unit_element_id": unit_id,
            "unit_name": row.get("Equinomb") or row.get("Ecodigo") or abbreviation,
            "unit_abbreviation": row.get("Ecodigo") or abbreviation,
            "unit_coes_abbreviation": abbreviation,
            "unit_equicodi": unit_id,
            "unit_equipadre": parent_id,
            "unit_grupocodi": row.get("Grupocodi"),
            "unit_famcodi": row.get("Famcodi"),
            "unit_osinergcodi": row.get("Osinergcodi"),
            "unit_effective_power_candidate": row.get("Equipot"),
            "unit_operational_status": row.get("Equiestado"),
            "source_json_file": source_json,
            "source_json_sha256": source_sha256,
            "discovery_source": "CENTRAL_JSON_LISTA_EQUIPO",
        }
        previous = discovered.get(unit_id)
        if previous is not None and previous != candidate:
            raise ValueError(
                f"Duplicate Equicodi with conflicting ListaEquipo rows: {central_id}/{unit_id}"
            )
        discovered[unit_id] = candidate

    return [discovered[key] for key in sorted(discovered)]


def acquire_entity(session: requests.Session, raw_root: Path, entity_type: str,
                   element_id: int, ficha_id: int, name: str | None,
                   central_id: int | None, timeout: float, overwrite: bool,
                   refresh_page: bool = False) -> dict[str, Any]:
    page_path, raw_path, manifest_path = _paths(raw_root, entity_type, element_id)
    page_path.parent.mkdir(parents=True, exist_ok=True)
    raw_path.parent.mkdir(parents=True, exist_ok=True)

    cached_valid, cached_manifest = _valid_cached_raw(
        raw_path, manifest_path, entity_type, element_id, ficha_id
    )
    if raw_path.exists() and not cached_valid and not overwrite:
        raise FileExistsError(
            f"Ya existe {raw_path}, pero su manifiesto/identidad/SHA-256 no es válido. "
            "No se sobrescribe automáticamente; inspecciona el RAW o usa --overwrite deliberadamente."
        )
    page_refreshed = False
    if page_path.exists() and not overwrite and not refresh_page:
        page_bytes = page_path.read_bytes()
        page_text = page_bytes.decode("utf-8", errors="replace")
        page_url = f"{BASE_URL}{DETAIL_PATH}?idFicha={ficha_id}&idElemento={element_id}"
        page_status = cached_manifest.get("page_http_status")
    else:
        page_url = f"{BASE_URL}{DETAIL_PATH}?idFicha={ficha_id}&idElemento={element_id}"
        page_response = session.get(page_url, timeout=timeout)
        page_response.raise_for_status()
        page_bytes = page_response.content
        page_text = page_response.text
        page_status = page_response.status_code
        page_path.write_bytes(page_bytes)
        page_refreshed = True

    hidden = parse_hidden_fields(page_text)
    payload = build_payload(hidden, element_id, ficha_id)

    if cached_valid and not overwrite:
        raw_body = raw_path.read_bytes()
        json.loads(raw_body)
        if page_refreshed:
            cached_manifest.update({
                "page_http_status": page_status,
                "page_bytes": len(page_bytes),
                "page_sha256": sha256_bytes(page_bytes),
                "page_refreshed_at_utc": utc_now(),
            })
            manifest_path.write_text(
                json.dumps(cached_manifest, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        return {
            "entity_type": entity_type, "id_elemento": element_id,
            "central_id": central_id, "name": name, "status": "REUSED",
            "raw_file": str(raw_path).replace("\\", "/"),
            "raw_sha256": sha256_bytes(raw_body),
            "page_sha256": sha256_bytes(page_bytes),
            "unit_links": parse_unit_links(page_text) if entity_type == "central" else [],
            "page_refreshed": page_refreshed,
        }

    headers = {
        "X-Requested-With": "XMLHttpRequest",
        "Accept": "application/json, text/javascript, */*; q=0.01",
        "Referer": page_url,
    }
    api_url = urljoin(page_url, JSON_PATH)
    response = session.post(api_url, data=payload, headers=headers, timeout=timeout)
    response.raise_for_status()
    raw_body = response.content
    parsed = response.json()
    if not isinstance(parsed, dict):
        raise ValueError(f"Respuesta JSON inválida para {entity_type} {element_id}: {type(parsed).__name__}")
    if str(parsed.get("Resultado")) == "-1":
        raise ValueError(f"COES rechazó la ficha {element_id}: {parsed.get('Mensaje')}")
    if not (parsed.get("FichaTecnica") or parsed.get("ListaTreeItems") or parsed.get("ListaAllItems")):
        raise ValueError(f"La respuesta de {element_type_label(entity_type)} {element_id} no contiene ficha ni árbol técnico.")

    if raw_path.exists() and not overwrite:
        raise FileExistsError(f"Existe {raw_path} con manifiesto inválido; no se sobrescribe automáticamente.")
    raw_path.write_bytes(raw_body)
    manifest = {
        "source": "COES SICOES Ficha Técnica",
        "entity_type": entity_type,
        "id_ficha": ficha_id,
        "id_elemento": element_id,
        "central_id": central_id,
        "name_from_inventory_or_central_page": name,
        "source_page_url": page_url,
        "request_url": response.url,
        "request_method": "POST",
        "request_payload": payload,
        "retrieved_at_utc": utc_now(),
        "page_http_status": page_status,
        "api_http_status": response.status_code,
        "page_content_type": "text/html",
        "api_content_type": response.headers.get("Content-Type"),
        "page_file": str(page_path).replace("\\", "/"),
        "page_bytes": len(page_bytes),
        "page_sha256": sha256_bytes(page_bytes),
        "raw_file": str(raw_path).replace("\\", "/"),
        "raw_bytes": len(raw_body),
        "raw_sha256": sha256_bytes(raw_body),
        "top_level_keys": sorted(parsed.keys()),
        "ficha_title": (parsed.get("FichaTecnica") or {}).get("Fteqnombre"),
        "extraction_status": "RAW_JSON_SAVED_REQUIRES_ENGINEERING_REVIEW",
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "entity_type": entity_type, "id_elemento": element_id,
        "central_id": central_id, "name": name, "status": "DOWNLOADED",
        "raw_file": str(raw_path).replace("\\", "/"),
        "raw_sha256": manifest["raw_sha256"],
        "page_sha256": manifest["page_sha256"],
        "unit_links": parse_unit_links(page_text) if entity_type == "central" else [],
        "page_refreshed": page_refreshed,
    }


def element_type_label(entity_type: str) -> str:
    return "central" if entity_type == "central" else "unidad generadora"


def clean_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return None if text.casefold() in NULL_TOKENS else text


def parse_number_candidate(value: str | None) -> float | None:
    if value is None:
        return None
    text = value.strip().replace(" ", "").replace(",", ".")
    if not re.fullmatch(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?", text):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def resolve_unit(node: dict[str, Any]) -> str | None:
    for key in ("ItemUnidadDesc", "Ftpropunidad", "Propunidad", "Concepunid", "ItemUnidad"):
        value = clean_text(node.get(key))
        if value:
            return value
    return None


def select_item_collection(payload: dict[str, Any]) -> tuple[str, list[Any]]:
    tree = payload.get("ListaTreeItems")
    if isinstance(tree, list) and tree:
        return "ListaTreeItems", tree
    all_items = payload.get("ListaAllItems")
    if isinstance(all_items, list) and all_items:
        return "ListaAllItems", all_items
    return "ListaTreeItems", tree if isinstance(tree, list) else []


def walk_items(node: Any, path: tuple[str, ...] = (), parent_ids: tuple[Any, ...] = ()):
    if isinstance(node, list):
        for item in node:
            yield from walk_items(item, path, parent_ids)
        return
    if not isinstance(node, dict):
        return
    label = node.get("Ftitnombre") or node.get("title") or node.get("Propnomb") or node.get("Ftpropnomb") or ""
    current_path = path + ((str(label).strip(),) if str(label).strip() else ())
    item_id = node.get("Ftitcodi")
    current_ids = parent_ids + ((item_id,) if item_id is not None else ())
    children = node.get("ListaHijos")
    has_property_metadata = any(
        str(node.get(key) or "").strip()
        for key in ("Ftpropcodi", "Propcodi", "Concepcodi", "Propnomb", "Ftpropnomb", "Concepdesc")
    )
    # A blank Valor key alone is not enough: COES section headers can expose
    # Valor="" without representing an engineering attribute. Preserve blank
    # property values only when property/concept metadata identifies the row.
    has_nonempty_value = clean_text(node.get("Valor")) is not None
    if has_property_metadata or has_nonempty_value:
        yield current_path, current_ids, node
    if isinstance(children, list):
        for child in children:
            yield from walk_items(child, current_path, current_ids)


def slug(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text)
    normalized = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    return re.sub(r"[^A-Za-z0-9]+", "_", normalized).strip("_").lower() or "unnamed"


def central_field_key(
    section_path: str,
    label: str,
    property_id: Any,
    node_label: Any,
    item_id: Any,
) -> str:
    """Create a stable, readable CSV column key without inventing semantics."""
    display_label = str(label or node_label or "unnamed").strip()
    if property_id not in (None, "", 0, "0"):
        return f"p{slug(str(property_id))}_{slug(display_label)}"
    return (
        f"item_{slug(section_path or 'unsectioned')}_"
        f"{slug(display_label)}_{slug(str(item_id or 'unknown'))}"
    )


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = list(dict.fromkeys(key for row in rows for key in row.keys()))
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        if not fieldnames:
            stream.write("\n")
            return
        writer = csv.DictWriter(stream, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({
                key: json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list, tuple)) else value
                for key, value in row.items()
            })


def load_unit_catalog(raw_root: Path, output_dir: Path) -> list[dict[str, Any]]:
    path = output_dir / "coes_hydro_unit_catalog.csv"
    rows: list[dict[str, Any]] = []
    if path.exists():
        with path.open("r", encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
    if rows:
        return rows
    for html_path in sorted(raw_root.glob("coes_hydro_*.html")):
        match = re.fullmatch(r"coes_hydro_(\d+)\.html", html_path.name)
        if not match:
            continue
        central_id = int(match.group(1))
        for unit in parse_unit_links(html_path.read_text(encoding="utf-8", errors="replace")):
            rows.append({
                "central_id": central_id,
                **unit,
                "source_page_file": str(html_path).replace("\\", "/"),
                "source_page_sha256": sha256_file(html_path),
            })
    write_csv(path, rows)
    return rows


def extract_all(catalog: dict[str, Any], raw_root: Path, output_dir: Path) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    central_inventory = {int(row["id_elemento"]): row for row in catalog["elements"]}
    unit_catalog = load_unit_catalog(raw_root, output_dir)
    if not unit_catalog and not list(raw_root.glob("coes_hydro_*.html")):
        raise FileNotFoundError(
            "No existe catálogo de unidades ni HTML de las fichas centrales para descubrir "
            "los códigos idFicha/idElemento de las unidades generadoras."
        )
    unit_inventory: dict[int, dict[str, Any]] = {}
    for row in unit_catalog:
        unit_id = int(row["unit_element_id"])
        entry = unit_inventory.setdefault(unit_id, {
            "unit_id": unit_id,
            "unit_name": row.get("unit_name"),
            "unit_abbreviation": row.get("unit_abbreviation"),
            "unit_ficha_id": int(row["unit_ficha_id"]),
            "central_ids": set(),
        })
        entry["central_ids"].add(int(row["central_id"]))

    long_rows: list[dict[str, Any]] = []
    equipment_rows: list[dict[str, Any]] = []
    metadata_rows: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    feature_dictionary: dict[str, dict[str, Any]] = {}
    central_field_dictionary: dict[str, dict[str, Any]] = {}
    central_ficha_wide_by_id: dict[int, dict[str, Any]] = {}
    wide_by_type: dict[str, dict[int, dict[str, Any]]] = {"central": {}, "unit": {}}

    entity_files: list[tuple[str, int, Path, dict[str, Any]]] = []
    for entity_id, inventory_row in sorted(central_inventory.items()):
        _, raw_path, _ = _paths(raw_root, "central", entity_id)
        entity_files.append(("central", entity_id, raw_path, inventory_row))
    for entity_id, inventory_row in sorted(unit_inventory.items()):
        _, raw_path, _ = _paths(raw_root, "unit", entity_id)
        entity_files.append(("unit", entity_id, raw_path, inventory_row))

    for entity_type, entity_id, raw_path, inventory_row in entity_files:
        _, _, manifest_path = _paths(raw_root, entity_type, entity_id)
        if not raw_path.exists():
            errors.append({"entity_type": entity_type, "entity_id": entity_id, "error": "RAW_JSON_NOT_FOUND"})
            continue
        try:
            raw_bytes = raw_path.read_bytes()
            payload = json.loads(raw_bytes)
            if not isinstance(payload, dict):
                raise ValueError("La respuesta JSON no es un objeto.")
            manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig")) if manifest_path.exists() else {}
            if manifest and int(manifest.get("id_elemento", -1)) != entity_id:
                raise ValueError("id_elemento del manifiesto no coincide con el nombre del archivo.")
            actual_hash = sha256_bytes(raw_bytes)
            if manifest.get("raw_sha256") and manifest["raw_sha256"] != actual_hash:
                raise ValueError("SHA-256 del JSON no coincide con el manifiesto.")

            if entity_type == "central":
                central_id = entity_id
                entity_name = inventory_row.get("name")
                company = inventory_row.get("company")
                central_ids = [central_id]
            else:
                central_ids = sorted(inventory_row["central_ids"])
                central_id = central_ids[0] if len(central_ids) == 1 else None
                entity_name = inventory_row.get("unit_name")
                company = central_inventory.get(central_ids[0], {}).get("company") if central_ids else None

            ficha = payload.get("FichaTecnica") or {}
            ficha_id = manifest.get("id_ficha") or payload.get("IdFicha") or ficha.get("Fteqcodi")
            metadata_rows.append({
                "entity_type": entity_type,
                "entity_id": entity_id,
                "central_id": central_id,
                "central_ids": central_ids,
                "entity_name": entity_name,
                "company": company,
                "ficha_id": ficha_id,
                "ficha_name": ficha.get("Fteqnombre") or ficha.get("Titulo"),
                "ficha_status": ficha.get("Fteqestado"),
                "ficha_created_raw": ficha.get("Fteqfeccreacion"),
                "ficha_modified_raw": ficha.get("Fteqfecmodificacion"),
                "ficha_validity_raw": ficha.get("Fteqfecvigenciaext"),
                "source_file": raw_path.name,
                "source_sha256": actual_hash,
                "retrieved_at_utc": manifest.get("retrieved_at_utc"),
            })

            collection_name, collection = select_item_collection(payload)
            wide_row: dict[str, Any] = {
                "entity_type": entity_type,
                "entity_id": entity_id,
                "central_id": central_id,
                "central_ids": central_ids,
                "entity_name": entity_name,
                "company": company,
                "ficha_id": ficha_id,
                "source_file": raw_path.name,
                "source_sha256": actual_hash,
            }
            values_by_key: dict[str, list[str | None]] = defaultdict(list)
            central_values_by_key: dict[str, list[str | None]] = defaultdict(list)
            for hierarchy_path, hierarchy_ids, item in walk_items(collection):
                raw_value = item.get("Valor")
                label = str(item.get("Propnomb") or item.get("Ftpropnomb") or item.get("Concepdesc") or item.get("Ftitnombre") or "").strip()
                section_path = " > ".join(hierarchy_path)
                property_id = item.get("Ftpropcodi") or item.get("Propcodi")
                concept_id = item.get("Concepcodi")
                unit = resolve_unit(item)
                clean = clean_text(raw_value)
                field_key = central_field_key(
                    section_path, label, property_id, item.get("Ftitnombre"), item.get("Ftitcodi")
                )
                long_rows.append({
                    "entity_type": entity_type,
                    "entity_id": entity_id,
                    "central_id": central_id,
                    "central_ids": central_ids,
                    "entity_name": entity_name,
                    "company": company,
                    "ficha_id": ficha_id,
                    "section_path": section_path,
                    "section_path_json": hierarchy_path,
                    "hierarchy_item_ids": hierarchy_ids,
                    "item_id": item.get("Ftitcodi"),
                    "property_id": property_id,
                    "concept_id": concept_id,
                    "property_label_raw": label,
                    "field_key": field_key,
                    "node_label_raw": item.get("Ftitnombre"),
                    "value_raw": raw_value,
                    "value_clean": clean,
                    "value_numeric_candidate": parse_number_candidate(clean),
                    "value_formula_raw": item.get("ValorFormula"),
                    "unit_raw": unit,
                    "is_numeric_flag": item.get("EsNumerico"),
                    "origin_raw": item.get("OrigenDesc"),
                    "value_validity_raw": item.get("FechaVigenciaDesc"),
                    "is_current_flag": item.get("EsValorVigente"),
                    "source_collection": collection_name,
                    "source_file": raw_path.name,
                    "source_sha256": actual_hash,
                })

                key = f"property_{property_id}" if property_id not in (None, "", 0, "0") else "label_" + slug(section_path + "_" + label)
                values_by_key[key].append(clean)
                if entity_type == "central":
                    # Keep the displayed source text (including literal dashes);
                    # the long candidate table separately stores normalized values.
                    raw_display_value = None if raw_value is None else str(raw_value).strip()
                    central_values_by_key[field_key].append(raw_display_value)
                    field_entry = central_field_dictionary.setdefault(field_key, {
                        "field_key": field_key,
                        "property_id": property_id,
                        "field_labels": set(),
                        "section_paths": set(),
                        "declared_units": set(),
                        "central_ids_with_property": set(),
                        "central_ids_with_value": set(),
                    })
                    if label or item.get("Ftitnombre"):
                        field_entry["field_labels"].add(label or str(item.get("Ftitnombre")))
                    if section_path:
                        field_entry["section_paths"].add(section_path)
                    if unit:
                        field_entry["declared_units"].add(unit)
                    field_entry["central_ids_with_property"].add(entity_id)
                    if clean_text(raw_display_value) is not None:
                        field_entry["central_ids_with_value"].add(entity_id)
                dictionary = feature_dictionary.setdefault(key, {
                    "feature_key": key,
                    "property_id": property_id,
                    "property_labels": set(),
                    "section_path_examples": set(),
                    "declared_units": set(),
                    "central_ids_present": set(),
                    "unit_ids_present": set(),
                    "entity_types": set(),
                })
                if label:
                    dictionary["property_labels"].add(label)
                if section_path:
                    dictionary["section_path_examples"].add(section_path)
                if unit:
                    dictionary["declared_units"].add(unit)
                dictionary["entity_types"].add(entity_type)
                if entity_type == "central":
                    dictionary["central_ids_present"].add(entity_id)
                else:
                    dictionary["unit_ids_present"].add(entity_id)
                    dictionary["central_ids_present"].update(central_ids)

            for key, values in values_by_key.items():
                nonempty = [value for value in values if value is not None]
                wide_row[key] = nonempty[0] if len(nonempty) == 1 else (json.dumps(nonempty, ensure_ascii=False) if nonempty else None)
            wide_by_type[entity_type][entity_id] = wide_row

            if entity_type == "central":
                central_wide_row: dict[str, Any] = {
                    "central_id": entity_id,
                    "central_name": entity_name,
                    "company": company,
                    "ficha_id": ficha_id,
                    "source_file": raw_path.name,
                    "source_sha256": actual_hash,
                }
                for field_key, values in central_values_by_key.items():
                    observed = [value for value in values if value is not None]
                    if not observed:
                        central_wide_row[field_key] = None
                    elif len(observed) == 1:
                        central_wide_row[field_key] = observed[0]
                    else:
                        central_wide_row[field_key] = json.dumps(observed, ensure_ascii=False)
                central_ficha_wide_by_id[entity_id] = central_wide_row

            for collection_key in ("ListaEquipo", "ListaGrupo"):
                rows = payload.get(collection_key) or []
                if isinstance(rows, list):
                    for index, row in enumerate(rows):
                        if isinstance(row, dict):
                            equipment_rows.append({
                                "entity_type": entity_type,
                                "entity_id": entity_id,
                                "central_id": central_id,
                                "central_ids": central_ids,
                                "entity_name": entity_name,
                                "collection": collection_key,
                                "row_index": index,
                                "source_file": raw_path.name,
                                "source_sha256": actual_hash,
                                **row,
                            })
        except Exception as exc:
            errors.append({
                "entity_type": entity_type,
                "entity_id": entity_id,
                "error": f"{type(exc).__name__}: {exc}",
            })

    dictionary_rows = []
    for row in feature_dictionary.values():
        dictionary_rows.append({
            "feature_key": row["feature_key"],
            "property_id": row["property_id"],
            "property_labels": sorted(row["property_labels"]),
            "section_path_examples": sorted(row["section_path_examples"]),
            "declared_units": sorted(row["declared_units"]),
            "entity_types": sorted(row["entity_types"]),
            "n_centrals_present": len(row["central_ids_present"]),
            "central_ids_present": sorted(row["central_ids_present"]),
            "n_units_present": len(row["unit_ids_present"]),
            "unit_ids_present": sorted(row["unit_ids_present"]),
            "model_role": "STATIC_CANDIDATE_REQUIRES_ENGINEERING_REVIEW",
        })

    central_field_keys = list(central_field_dictionary)
    for row in central_ficha_wide_by_id.values():
        for field_key in central_field_keys:
            row.setdefault(field_key, None)

    central_ficha_long_rows = [row for row in long_rows if row["entity_type"] == "central"]
    central_ficha_dictionary_rows = [{
        "field_key": row["field_key"],
        "property_id": row["property_id"],
        "field_labels": sorted(row["field_labels"]),
        "section_paths": sorted(row["section_paths"]),
        "declared_units": sorted(row["declared_units"]),
        "n_centrals_present": len(row["central_ids_with_value"]),
        "central_ids_present": sorted(row["central_ids_with_value"]),
        "n_centrals_with_property": len(row["central_ids_with_property"]),
        "central_ids_with_property": sorted(row["central_ids_with_property"]),
        "n_centrals_with_value": len(row["central_ids_with_value"]),
        "central_ids_with_value": sorted(row["central_ids_with_value"]),
        "coverage_fraction": (
            len(row["central_ids_with_value"]) / len(central_inventory)
            if central_inventory else 0.0
        ),
        "model_role": "STATIC_CANDIDATE_REQUIRES_ENGINEERING_REVIEW",
    } for row in central_field_dictionary.values()]

    write_csv(output_dir / "coes_hydro_technical_items_long.csv", long_rows)
    write_csv(output_dir / "coes_hydro_central_ficha_long.csv", central_ficha_long_rows)
    write_csv(output_dir / "coes_hydro_central_ficha_wide.csv", list(central_ficha_wide_by_id.values()))
    write_csv(output_dir / "coes_hydro_central_ficha_dictionary.csv", central_ficha_dictionary_rows)
    write_csv(output_dir / "coes_hydro_equipment_long.csv", equipment_rows)
    write_csv(output_dir / "coes_hydro_ficha_metadata.csv", metadata_rows)
    write_csv(output_dir / "coes_hydro_plant_static_candidates_wide.csv", list(wide_by_type["central"].values()))
    write_csv(output_dir / "coes_hydro_unit_static_candidates_wide.csv", list(wide_by_type["unit"].values()))
    write_csv(output_dir / "coes_hydro_static_candidate_dictionary.csv", dictionary_rows)
    write_csv(output_dir / "coes_hydro_static_extraction_errors.csv", errors)

    unit_catalog_serialized = []
    for unit_id, row in sorted(unit_inventory.items()):
        unit_catalog_serialized.append({
            "unit_element_id": unit_id,
            "unit_ficha_id": row["unit_ficha_id"],
            "unit_name": row.get("unit_name"),
            "unit_abbreviation": row.get("unit_abbreviation"),
            "central_ids": sorted(row["central_ids"]),
        })
    write_csv(output_dir / "coes_hydro_unit_catalog.csv", unit_catalog_serialized)

    expected_centrals = set(central_inventory)
    extracted_centrals = set(wide_by_type["central"])
    expected_units = set(unit_inventory)
    extracted_units = set(wide_by_type["unit"])
    unit_discovery_gap = bool(expected_centrals) and not expected_units
    summary = {
        "source": "COES SICOES Fichas Técnicas de Central y Unidad de Generación",
        "central_ficha_id": CENTRAL_FICHA_ID,
        "expected_centrals": len(expected_centrals),
        "centrals_extracted": len(extracted_centrals),
        "centrals_missing": sorted(expected_centrals - extracted_centrals),
        "discovered_units": len(expected_units),
        "units_extracted": len(extracted_units),
        "units_missing": sorted(expected_units - extracted_units),
        "technical_item_rows": len(long_rows),
        "central_ficha_long_rows": len(central_ficha_long_rows),
        "central_ficha_wide_rows": len(central_ficha_wide_by_id),
        "central_ficha_fields": len(central_ficha_dictionary_rows),
        "candidate_static_features": len(dictionary_rows),
        "equipment_or_group_rows": len(equipment_rows),
        "extraction_errors": errors,
        "status": (
            "INCOMPLETE_UNIT_DISCOVERY" if unit_discovery_gap else
            "EXTRACTED_REQUIRES_ENGINEERING_REVIEW"
            if not errors and expected_centrals == extracted_centrals and expected_units == extracted_units
            else "INCOMPLETE_REQUIRES_REVIEW"
        ),
        "unit_discovery_warning": (
            "No se detectó ninguna unidad generadora en ListaEquipo ni en los enlaces HTML. "
            "La extracción no puede considerarse completa; revisar los RAW centrales."
            if unit_discovery_gap else None
        ),
        "warning": "Los valores son candidatos extraídos. Revisar semántica, unidades, granularidad, vigencia y comparabilidad. No promover automáticamente a static_features.",
        "outputs": [
            "coes_hydro_technical_items_long.csv",
            "coes_hydro_central_ficha_long.csv",
            "coes_hydro_central_ficha_wide.csv",
            "coes_hydro_central_ficha_dictionary.csv",
            "coes_hydro_equipment_long.csv",
            "coes_hydro_ficha_metadata.csv",
            "coes_hydro_plant_static_candidates_wide.csv",
            "coes_hydro_unit_static_candidates_wide.csv",
            "coes_hydro_static_candidate_dictionary.csv",
            "coes_hydro_unit_catalog.csv",
            "coes_hydro_static_extraction_errors.csv",
        ],
    }
    (output_dir / "coes_hydro_static_extraction_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return summary


def acquire_all(catalog: dict[str, Any], raw_root: Path, output_dir: Path,
                timeout: float, pause: float, overwrite: bool,
                max_centrals: int | None,
                refresh_central_pages: bool = False,
                unit_central_ids: set[int] | None = None) -> dict[str, Any]:
    raw_root.mkdir(parents=True, exist_ok=True)
    (raw_root / "json").mkdir(parents=True, exist_ok=True)
    (raw_root / "unit_pages").mkdir(parents=True, exist_ok=True)
    (raw_root / "unit_json").mkdir(parents=True, exist_ok=True)
    session = make_session()
    central_results: list[dict[str, Any]] = []
    unit_results: list[dict[str, Any]] = []
    unit_associations: dict[tuple[int, int], dict[str, Any]] = {}
    errors: list[dict[str, Any]] = []
    elements = catalog["elements"][:max_centrals] if max_centrals else catalog["elements"]

    for index, element in enumerate(elements, start=1):
        central_id = int(element["id_elemento"])
        try:
            result = acquire_entity(
                session, raw_root, "central", central_id, CENTRAL_FICHA_ID,
                element.get("name"), central_id, timeout, overwrite,
                refresh_page=refresh_central_pages,
            )
            central_results.append(result)
            if unit_central_ids is None or central_id in unit_central_ids:
                unit_links = discover_unit_equipment_from_central_json(raw_root, central_id)
                discovery_source = "ListaEquipo"
                if not unit_links:
                    unit_links = result.get("unit_links") or []
                    discovery_source = "HTML_LINK_FALLBACK"
            else:
                unit_links = []
                discovery_source = "NOT_REQUESTED"

            for unit in unit_links:
                key = (int(unit["unit_ficha_id"]), int(unit["unit_element_id"]))
                association = unit_associations.setdefault(key, {
                    **unit,
                    "central_ids": set(),
                    "source_page_files": set(),
                    "source_page_sha256s": set(),
                    "source_json_files": set(),
                    "source_json_sha256s": set(),
                })
                association["central_ids"].add(central_id)
                page_path, _, _ = _paths(raw_root, "central", central_id)
                association["source_page_files"].add(str(page_path).replace("\\", "/"))
                if page_path.exists():
                    association["source_page_sha256s"].add(sha256_file(page_path))
                source_json = unit.get("source_json_file")
                if source_json:
                    association["source_json_files"].add(str(source_json))
                source_hash = unit.get("source_json_sha256")
                if source_hash:
                    association["source_json_sha256s"].add(str(source_hash))

            result["unit_discovery_source"] = discovery_source
            result["unit_links"] = unit_links
            page_note = " (HTML actualizado; JSON RAW reutilizado)" if result.get("page_refreshed") and result["status"] == "REUSED" else ""
            print(
                f"CENTRAL [{index:02d}/{len(elements):02d}] {result['status']}{page_note}: "
                f"{central_id} | unidades={len(unit_links)} | fuente={discovery_source}",
                flush=True,
            )
        except Exception as exc:
            error = {"entity_type": "central", "id_elemento": central_id, "error": f"{type(exc).__name__}: {exc}"}
            errors.append(error)
            print(f"CENTRAL FAILED: {central_id} | {error['error']}", flush=True)
        if index < len(elements):
            time.sleep(max(0.0, pause))

    unit_catalog_rows: list[dict[str, Any]] = []
    units = sorted(unit_associations.items())
    for index, ((unit_ficha_id, unit_id), association) in enumerate(units, start=1):
        central_ids = sorted(association["central_ids"])
        central_id = central_ids[0] if len(central_ids) == 1 else None
        try:
            result = acquire_entity(
                session, raw_root, "unit", unit_id, unit_ficha_id,
                association.get("unit_name"), central_id, timeout, overwrite,
            )
            result["central_ids"] = central_ids
            unit_results.append(result)
            print(f"UNIT [{index:03d}/{len(units):03d}] {result['status']}: {unit_id} | {association.get('unit_name') or ''}", flush=True)
        except Exception as exc:
            error = {"entity_type": "unit", "id_elemento": unit_id, "central_ids": central_ids,
                     "error": f"{type(exc).__name__}: {exc}"}
            errors.append(error)
            print(f"UNIT FAILED: {unit_id} | {error['error']}", flush=True)
        for parent_id in central_ids:
            unit_catalog_rows.append({
                "central_id": parent_id,
                "unit_ficha_id": unit_ficha_id,
                "unit_element_id": unit_id,
                "unit_name": association.get("unit_name"),
                "unit_abbreviation": association.get("unit_abbreviation"),
                "source_page_files": json.dumps(sorted(association["source_page_files"]), ensure_ascii=False),
                "source_page_sha256s": json.dumps(sorted(association["source_page_sha256s"])),
                "source_json_files": json.dumps(sorted(association["source_json_files"]), ensure_ascii=False),
                "source_json_sha256s": json.dumps(sorted(association["source_json_sha256s"])),
                "discovery_source": association.get("discovery_source", "HTML_LINK_FALLBACK"),
                "unit_coes_abbreviation": association.get("unit_coes_abbreviation"),
                "unit_equicodi": association.get("unit_equicodi", unit_id),
                "unit_equipadre": association.get("unit_equipadre"),
                "unit_grupocodi": association.get("unit_grupocodi"),
                "unit_famcodi": association.get("unit_famcodi"),
                "unit_osinergcodi": association.get("unit_osinergcodi"),
                "unit_effective_power_candidate": association.get("unit_effective_power_candidate"),
                "unit_operational_status": association.get("unit_operational_status"),
            })
        if index < len(units):
            time.sleep(max(0.0, pause))

    write_csv(output_dir / "coes_hydro_unit_catalog.csv", unit_catalog_rows)
    acquisition_summary = {
        "source": "COES SICOES Fichas Técnicas",
        "central_ficha_id": CENTRAL_FICHA_ID,
        "central_inventory_count": len(catalog["elements"]),
        "centrals_attempted": len(elements),
        "centrals_downloaded": sum(row["status"] == "DOWNLOADED" for row in central_results),
        "centrals_reused": sum(row["status"] == "REUSED" for row in central_results),
        "units_discovered": len(units),
        "units_downloaded": sum(row["status"] == "DOWNLOADED" for row in unit_results),
        "units_reused": sum(row["status"] == "REUSED" for row in unit_results),
        "unit_discovery_source_counts": {
            source: sum(
                row.get("unit_discovery_source") == source for row in central_results
            )
            for source in ("ListaEquipo", "HTML_LINK_FALLBACK", "NOT_REQUESTED")
        },
        "unit_discovery_warning": (
            "No se detectó ninguna unidad generadora en las fichas centrales."
            if elements and not units else None
        ),
        "errors": errors,
        "central_results": central_results,
        "unit_results": unit_results,
        "unit_ficha_ids_observed": sorted({key[0] for key in unit_associations}),
    }
    (raw_root / "acquisition_static_summary.json").write_text(
        json.dumps(acquisition_summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return acquisition_summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=Path("configs/coes_hydro_technical_sheets.json"))
    parser.add_argument("--raw-root", type=Path, default=Path("data/raw/coes/technical_sheets"))
    parser.add_argument("--output-dir", type=Path, default=Path("data/interim/coes/technical_sheets"))
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--pause-seconds", type=float, default=0.8)
    parser.add_argument("--max-centrals", type=int, default=None,
                        help="Límite de centrales para una prueba inicial; omitir para todo el catálogo.")
    parser.add_argument("--overwrite", action="store_true",
                        help="Vuelve a consultar y reemplaza respuestas RAW; úsalo solo deliberadamente.")
    parser.add_argument("--refresh-central-pages", action="store_true",
                        help="Actualiza solo los HTML de fichas centrales; conserva/reutiliza JSON central validado.")
    parser.add_argument(
        "--unit-central-ids",
        type=str,
        default=None,
        help=(
            "IDs de centrales separados por comas para descubrir/adquirir sus unidades. "
            "Omitir para todas las centrales."
        ),
    )
    parser.add_argument("--extract-only", action="store_true",
                        help="No consulta COES; reconstruye las tablas desde los RAW y páginas ya existentes.")
    args = parser.parse_args()
    catalog = read_catalog(args.catalog)
    args.output_dir.mkdir(parents=True, exist_ok=True)

    unit_central_ids = None
    if args.unit_central_ids:
        try:
            unit_central_ids = {
                int(value.strip())
                for value in args.unit_central_ids.split(",")
                if value.strip()
            }
        except ValueError as exc:
            parser.error(f"--unit-central-ids debe contener IDs enteros separados por comas: {exc}")
        catalog_ids = {int(row["id_elemento"]) for row in catalog["elements"]}
        unknown_ids = sorted(unit_central_ids - catalog_ids)
        if unknown_ids:
            parser.error(f"--unit-central-ids contiene IDs ausentes del catálogo: {unknown_ids}")
        if not unit_central_ids:
            parser.error("--unit-central-ids no contiene ningún ID.")

    if args.extract_only:
        acquisition = None
    else:
        acquisition = acquire_all(
            catalog, args.raw_root, args.output_dir,
            args.timeout, args.pause_seconds, args.overwrite, args.max_centrals,
            args.refresh_central_pages, unit_central_ids,
        )

    extraction_catalog = catalog
    if args.max_centrals is not None:
        extraction_catalog = {**catalog, "elements": catalog["elements"][:args.max_centrals]}
    extraction = extract_all(extraction_catalog, args.raw_root, args.output_dir)
    result = {
        "acquisition": {
            "centrals_attempted": acquisition["centrals_attempted"],
            "units_discovered": acquisition["units_discovered"],
            "errors": len(acquisition["errors"]),
            "unit_discovery_warning": acquisition["unit_discovery_warning"],
        } if acquisition else "SKIPPED_EXTRACT_ONLY",
        "extraction": {
            "expected_centrals": extraction["expected_centrals"],
            "centrals_extracted": extraction["centrals_extracted"],
            "central_ficha_csv": {
                "expected_rows": extraction["expected_centrals"],
                "rows": extraction["central_ficha_wide_rows"],
                "attributes": extraction["central_ficha_fields"],
                "long_records": extraction["central_ficha_long_rows"],
                "status": (
                    "COMPLETE" if extraction["central_ficha_wide_rows"] == extraction["expected_centrals"]
                    else "INCOMPLETE"
                ),
                "wide_file": "coes_hydro_central_ficha_wide.csv",
                "long_file": "coes_hydro_central_ficha_long.csv",
                "dictionary_file": "coes_hydro_central_ficha_dictionary.csv",
            },
            "discovered_units": extraction["discovered_units"],
            "units_extracted": extraction["units_extracted"],
            "candidate_static_features": extraction["candidate_static_features"],
            "status": extraction["status"],
            "output_dir": str(args.output_dir),
        },
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if extraction["status"] == "EXTRACTED_REQUIRES_ENGINEERING_REVIEW" and (not acquisition or not acquisition["errors"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
