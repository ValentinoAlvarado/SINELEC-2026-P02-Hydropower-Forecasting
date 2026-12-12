#!/usr/bin/env python3
"""Build a COES hydro-central -> equipment hierarchy crosswalk from cached LECT6 audit.

Run from repository root after audit_coes_lect6_equipment.py:
    python scripts/build_coes_hydro_parent_child_crosswalk.py

Uses official GET /Equipamiento?equipadre=<equicodi> (children by parent).
Does not infer parentage from company/name similarity.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE = "https://appserver.coes.org.pe/waEquipamiento/api"
RAW = Path("data/raw/coes/equipment_api")
CHILD_CACHE = RAW / "children"
OUT = Path("data/interim/coes_equipment_identity")
IDENTITY_CSV = OUT / "lect6_equipment_identity.csv"
EQUIPO_JSON = RAW / "Equipo.json"
FAMILIA_JSON = RAW / "Familia.json"
TIMEOUT = 45
WORKERS = 4


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def norm_key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value).casefold())


def get(row: dict[str, Any], *keys: str) -> Any:
    indexed = {norm_key(k): v for k, v in row.items()}
    for key in keys:
        if norm_key(key) in indexed:
            return indexed[norm_key(key)]
    return None


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def unwrap_equipment(payload: Any) -> list[dict[str, Any]]:
    """Recursively find equipment records in list/dict/ASP.NET wrapped payloads."""
    found: dict[str, dict[str, Any]] = {}

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            code = get(node, "EQUICODI", "Equicodi")
            if code is not None and str(code).strip().lower() != "none":
                found[str(code).strip()] = node
            for key, value in node.items():
                if key != "$ref" and isinstance(value, (dict, list)):
                    walk(value)
        elif isinstance(node, list):
            for value in node:
                if isinstance(value, (dict, list)):
                    walk(value)

    walk(payload)
    return list(found.values())


def query_children(parent_code: str) -> tuple[str, Any, str]:
    CHILD_CACHE.mkdir(parents=True, exist_ok=True)
    cache = CHILD_CACHE / f"equipadre_{parent_code}.json"
    if cache.exists():
        try:
            payload = load_json(cache)
            # Cache empty lists too; an empty result is a valid API response.
            return parent_code, payload, "CACHE"
        except (OSError, json.JSONDecodeError):
            pass

    url = f"{BASE}/Equipamiento?{urlencode({'equipadre': parent_code})}"
    req = Request(url, headers={
        "Accept": "application/json, text/json;q=0.9, */*;q=0.1",
        "User-Agent": "Mozilla/5.0 (compatible; COESHydroHierarchyAudit/1.0)",
        "Referer": "https://appserver.coes.org.pe/waEquipamiento/Help",
    })
    last_error = ""
    for attempt in range(3):
        try:
            with urlopen(req, timeout=TIMEOUT) as response:
                raw = response.read()
            text = raw.decode("utf-8-sig", errors="replace").strip()
            if not text:
                raise ValueError("respuesta vacía")
            if text.startswith("<"):
                raise ValueError("respuesta XML/error: " + text[:180])
            payload = json.loads(text)
            cache.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            return parent_code, payload, "DOWNLOADED"
        except HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")[:180]
            last_error = f"HTTP {exc.code}: {body}"
        except (URLError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
        if attempt < 2:
            time.sleep(1.5 * (attempt + 1))
    return parent_code, None, "FAILED: " + last_error


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write_csv(path: Path, rows: list[dict[str, Any]], fields: list[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if fields is None:
        fields = list(dict.fromkeys(k for row in rows for k in row))
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    for required in (IDENTITY_CSV, EQUIPO_JSON, FAMILIA_JSON):
        if not required.exists():
            raise FileNotFoundError(f"Falta {required}; ejecuta primero audit_coes_lect6_equipment.py")

    identity = read_csv(IDENTITY_CSV)
    equipo = unwrap_equipment(load_json(EQUIPO_JSON))
    familias = load_json(FAMILIA_JSON)
    if isinstance(familias, dict):
        fam_rows = unwrap_equipment(familias)
        if not fam_rows:
            for value in familias.values():
                if isinstance(value, list):
                    fam_rows = [x for x in value if isinstance(x, dict)]
                    if fam_rows:
                        break
    else:
        fam_rows = familias if isinstance(familias, list) else []

    family_names = {}
    for row in fam_rows:
        code = get(row, "FAMCODI")
        if code is not None:
            family_names[str(code)] = get(row, "FAMNOMB")

    master = {str(get(row, "EQUICODI")): row for row in equipo if get(row, "EQUICODI") is not None}
    hydro = [r for r in identity if "CENTRAL HIDROELÉCTRICA" in (r.get("COES_FAMNOMB") or "").upper()]
    if not hydro:
        raise RuntimeError("No se encontraron registros con familia CENTRAL HIDROELÉCTRICA en el CSV de identidad")

    observed_mw = {str(r.get("CodigoEquipo", "")).strip(): r for r in identity}
    parent_codes = sorted({str(r["CodigoEquipo"]).strip() for r in hydro})
    print(f"Centrales/equipos familia CENTRAL HIDROELÉCTRICA: {len(parent_codes)}")
    print("Consultando hijos con GET /Equipamiento?equipadre=<equicodi> ...")

    results: dict[str, tuple[Any, str]] = {}
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futures = {pool.submit(query_children, code): code for code in parent_codes}
        for future in as_completed(futures):
            code, payload, status = future.result()
            results[code] = (payload, status)

    edges: list[dict[str, Any]] = []
    crosswalk: list[dict[str, Any]] = []
    audit: list[dict[str, Any]] = []
    children_total = 0
    matched_observed = set()
    child_matched_observed = set()

    hydro_by_code = {str(r["CodigoEquipo"]): r for r in hydro}
    # A LECT6 measurement already attached to a COES equipment whose official
    # family is CENTRAL HIDROELÉCTRICA is recorded as a provisional self-link.
    for plant_code, plant in hydro_by_code.items():
        if plant_code in observed_mw:
            matched_observed.add(plant_code)
            crosswalk.append({
                "plant_equicodi": plant_code,
                "plant_name": plant.get("COES_EQUINOMB") or plant.get("NombreEquipo_LECT6"),
                "plant_company": plant.get("NombreEmpresa_LECT6"),
                "meter_equicodi": plant_code,
                "meter_equipment_name": plant.get("COES_EQUINOMB") or plant.get("NombreEquipo_LECT6"),
                "meter_family": "CENTRAL HIDROELÉCTRICA",
                "meter_company_code": plant.get("COES_EMPRCODI"),
                "meter_observed_rows": plant.get("mw_rows", 0),
                "first_date": plant.get("first_date", ""),
                "last_date": plant.get("last_date", ""),
                "mapping_status": "SELF_EQUIPMENT_FAMILY_HYDRO_CENTRAL",
                "mapping_source": "COES official Equipo + Familia classification; same CodigoEquipo in LECT6",
            })
    for parent_code in parent_codes:
        payload, status = results[parent_code]
        parent = hydro_by_code[parent_code]
        child_rows = unwrap_equipment(payload) if payload is not None else []
        children_total += len(child_rows)
        audit.append({
            "parent_equicodi": parent_code,
            "parent_name": parent.get("COES_EQUINOMB") or parent.get("NombreEquipo_LECT6"),
            "query_status": status,
            "child_records": len(child_rows),
            "observed_LECT6_child_matches": sum(str(get(c, "EQUICODI")) in observed_mw for c in child_rows),
        })

        for child in child_rows:
            child_code_value = get(child, "EQUICODI", "Equicodi")
            if child_code_value is None:
                continue
            child_code = str(child_code_value).strip()
            master_child = master.get(child_code, {})
            fam_code = get(child, "FAMCODI")
            if fam_code is None:
                fam_code = get(master_child, "FAMCODI")
            fam_name = family_names.get(str(fam_code))
            is_observed = child_code in observed_mw
            edge = {
                "parent_equicodi": parent_code,
                "parent_name": parent.get("COES_EQUINOMB") or parent.get("NombreEquipo_LECT6"),
                "parent_company": parent.get("NombreEmpresa_LECT6"),
                "child_equicodi": child_code,
                "child_name": get(child, "EQUINOMB", "EQUIABREV") or get(master_child, "EQUINOMB"),
                "child_family_code": fam_code,
                "child_family_name": fam_name,
                "child_company_code": get(child, "EMPRCODI") or get(master_child, "EMPRCODI"),
                "child_company_name": get(child, "EMPRNOMB"),
                "child_is_observed_in_LECT6_MW": is_observed,
                "child_observed_mw_rows": observed_mw.get(child_code, {}).get("mw_rows", 0) if is_observed else 0,
                "child_observed_first_date": observed_mw.get(child_code, {}).get("first_date", "") if is_observed else "",
                "child_observed_last_date": observed_mw.get(child_code, {}).get("last_date", "") if is_observed else "",
                "source": "COES GET Equipamiento?equipadre=<parent_equicodi>",
            }
            edges.append(edge)
            if is_observed:
                matched_observed.add(child_code)
                child_matched_observed.add(child_code)
                crosswalk.append({
                    "plant_equicodi": parent_code,
                    "plant_name": edge["parent_name"],
                    "plant_company": edge["parent_company"],
                    "meter_equicodi": child_code,
                    "meter_equipment_name": edge["child_name"],
                    "meter_family": fam_name,
                    "meter_company_code": edge["child_company_code"],
                    "meter_observed_rows": edge["child_observed_mw_rows"],
                    "first_date": edge["child_observed_first_date"],
                    "last_date": edge["child_observed_last_date"],
                    "mapping_status": "DIRECT_CHILD_MATCH",
                    "mapping_source": "COES official Equipamiento?equipadre response",
                })

    edge_path = OUT / "hydro_central_children.csv"
    crosswalk_path = OUT / "hydro_meter_plant_crosswalk_candidates.csv"
    audit_path = OUT / "hydro_parent_children_api_audit.csv"
    manifest_path = OUT / "hydro_parent_child_manifest.json"
    write_csv(edge_path, edges)
    write_csv(crosswalk_path, crosswalk)
    write_csv(audit_path, audit)

    manifest = {
        "status": "AUDIT_CREATED",
        "hydro_central_family_equipment_count": len(hydro),
        "parent_queries_attempted": len(parent_codes),
        "parent_queries_successful": sum(not row["query_status"].startswith("FAILED") for row in audit),
        "parent_queries_failed": sum(row["query_status"].startswith("FAILED") for row in audit),
        "direct_child_records_total": children_total,
        "observed_LECT6_MW_equipment_count": len(observed_mw),
        "observed_hydro_family_equipment_self_matches": len(set(hydro_by_code) & set(observed_mw)),
        "observed_LECT6_MW_equipment_direct_child_matches": len(child_matched_observed),
        "observed_LECT6_MW_equipment_with_self_or_direct_child_hydro_link": len(matched_observed),
        "observed_LECT6_MW_equipment_without_self_or_direct_child_hydro_link": len(set(observed_mw) - matched_observed),
        "outputs": {str(p): sha256(p) for p in (edge_path, crosswalk_path, audit_path)},
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n===== RESULTADO =====")
    print(f"Consultas padre exitosas: {manifest['parent_queries_successful']}/{len(parent_codes)}")
    print(f"Registros de hijos: {children_total}")
    print(f"Equipos medidos que son familia CENTRAL HIDROELÉCTRICA: {len(set(hydro_by_code) & set(observed_mw))}")
    print(f"Equipos MW medidos encontrados como hijos directos: {len(child_matched_observed)}")
    print(f"Equipos MW sin enlace propio/hijo con central hidro: {len(set(observed_mw) - matched_observed)}")
    print("\nArchivos:")
    for path in (edge_path, crosswalk_path, audit_path, manifest_path):
        print(path)
    print("\nSHA256 crosswalk:", sha256(crosswalk_path))
    print("\nNota: DIRECT_CHILD_MATCH es evidencia de relación padre-hijo declarada por COES; no implica todavía que la medición represente toda la central.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)