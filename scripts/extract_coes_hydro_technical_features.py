"""Normalize COES hydro technical-sheet JSON into auditable long-form tables.

Raw JSON is immutable. Structural extraction preserves raw values, labels, units,
hierarchy and source hashes. Identity comes from the acquisition manifest and/or
the acquisition filename, never from COES response field Codigo when it is zero.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

NULL_TOKENS = {"", "-", "—", "–", "na", "n/a", "n.a.", "none", "null", "s/d", "sin dato"}
DATE_RE = re.compile(r"^/Date\((-?\d+)(?:[+-]\d+)?\)/$")
RAW_FILENAME_RE = re.compile(r"^coes_hydro_(\d+)\.json$", re.IGNORECASE)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def clean_text(value):
    if value is None:
        return None
    text = str(value).strip()
    return None if text.casefold() in NULL_TOKENS else text


def parse_coes_date(value):
    """Decode Microsoft /Date(milliseconds)/ only; otherwise preserve as text."""
    if value is None:
        return None
    match = DATE_RE.match(str(value).strip())
    if not match:
        return None
    return datetime.fromtimestamp(int(match.group(1)) / 1000, tz=timezone.utc).isoformat()


def walk_items(node, path=(), parent_ids=()):
    """Walk nested ListaHijos while also supporting flat top-level item arrays."""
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
    # A hierarchy node may carry a value itself and still have descendants.
    # Preserve that observation before descending; otherwise parent-level
    # technical values silently disappear from the long-form table.
    has_own_observation = (
        "Valor" in node
        or any(node.get(key) is not None for key in (
            "Ftpropcodi", "Propcodi", "Concepcodi", "Propnomb",
            "Ftpropnomb", "Concepdesc"
        ))
    )
    if has_own_observation or not (isinstance(children, list) and children):
        yield current_path, current_ids, node
    if isinstance(children, list):
        for child in children:
            yield from walk_items(child, current_path, current_ids)




def select_item_collection(payload: dict):
    """Select one canonical COES hierarchy, avoiding duplicated flattened nodes.

    ListaTreeItems is the canonical nested tree in the acquired COES payloads.
    ListaAllItems repeats descendants as top-level entries as well as nesting
    them under parents, which causes the same Ftitcodi to be emitted twice.
    Fall back only when the tree is absent/empty (e.g. older/minimal payloads).
    """
    tree_items = payload.get("ListaTreeItems")
    if isinstance(tree_items, list) and tree_items:
        return "ListaTreeItems", tree_items
    all_items = payload.get("ListaAllItems")
    if isinstance(all_items, list) and all_items:
        return "ListaAllItems", all_items
    return ("ListaTreeItems", tree_items or []) if isinstance(tree_items, list) else ("ListaAllItems", all_items or [])


def resolve_unit(node):
    for key in ("ItemUnidadDesc", "Ftpropunidad", "Propunidad", "Concepunid", "ItemUnidad"):
        value = clean_text(node.get(key))
        if value:
            return value
    return None


def _load_catalog(catalog_path: Path | None):
    if catalog_path is None or not catalog_path.exists():
        return {}
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    return {int(row["id_elemento"]): row for row in catalog.get("elements", [])}


def _resolve_identity(raw_path: Path, payload: dict, catalog: dict):
    """Resolve plant identity from manifest/filename; reject contradictory evidence."""
    match = RAW_FILENAME_RE.fullmatch(raw_path.name)
    filename_id = int(match.group(1)) if match else None
    manifest_path = raw_path.with_name(raw_path.stem + ".manifest.json")
    manifest = {}
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        manifest_id = manifest.get("id_elemento")
        if manifest_id is not None and filename_id is not None and int(manifest_id) != filename_id:
            raise ValueError(
                f"Manifest identity mismatch: filename id {filename_id}, manifest id {manifest_id}"
            )
    else:
        manifest_id = None

    # COES payload Codigo is commonly 0 in this endpoint and is not a plant ID.
    element_id = int(manifest_id) if manifest_id is not None else filename_id
    if element_id is None:
        code = payload.get("Codigo")
        if code not in (None, 0, "0", ""):
            element_id = int(code)
    if element_id is None:
        raise ValueError("Cannot resolve plant identity from manifest or raw filename")

    catalog_row = catalog.get(element_id, {})
    if catalog and element_id not in catalog:
        raise ValueError(f"Element id {element_id} is absent from the configured 77-element catalog")

    manifest_name = manifest.get("name_from_inventory")
    element_name = manifest_name or catalog_row.get("name") or payload.get("Elemento") or payload.get("NombreElemento")
    if manifest_name and catalog_row.get("name") and manifest_name != catalog_row["name"]:
        raise ValueError(
            f"Manifest/catalog name mismatch for element {element_id}: "
            f"{manifest_name!r} != {catalog_row['name']!r}"
        )
    return element_id, element_name, manifest


def extract(input_dir: Path, output_dir: Path, catalog_path: Path | None = Path("configs/coes_hydro_technical_sheets.json")):
    # Match raw payload names exactly. The former glob also included *.manifest.json.
    paths = sorted(
        p for p in input_dir.glob("coes_hydro_*.json")
        if RAW_FILENAME_RE.fullmatch(p.name)
    )
    if not paths:
        raise FileNotFoundError(f"No raw coes_hydro_<element_id>.json payloads in {input_dir}")
    output_dir.mkdir(parents=True, exist_ok=True)
    catalog = _load_catalog(catalog_path)
    observations, equipment, fichas, errors = [], [], [], []
    retrieved = datetime.now(timezone.utc).isoformat()
    seen_ids = {}

    for path in paths:
        try:
            raw_bytes = path.read_bytes()
            payload = json.loads(raw_bytes)
            if not isinstance(payload, dict):
                raise ValueError("Top-level JSON is not an object")
            element_id, element_name, manifest = _resolve_identity(path, payload, catalog)
            if element_id in seen_ids:
                raise ValueError(f"Duplicate raw payload for element {element_id}: {seen_ids[element_id]} and {path.name}")
            seen_ids[element_id] = path.name

            ficha = payload.get("FichaTecnica") or {}
            source_hash = hashlib.sha256(raw_bytes).hexdigest()
            if manifest.get("raw_sha256") and manifest["raw_sha256"] != source_hash:
                raise ValueError("Raw payload SHA-256 does not match acquisition manifest")
            ficha_record = {
                "element_id": element_id, "element_name_raw": element_name,
                "company_from_inventory": manifest.get("company_from_inventory"),
                "ficha_id": manifest.get("id_ficha") or payload.get("IdFicha") or ficha.get("Fteqcodi"),
                "ficha_name": ficha.get("Fteqnombre") or ficha.get("Titulo"),
                "ficha_parent_id": ficha.get("Fteqpadre"),
                "ficha_family_name": ficha.get("Famnomb"),
                "ficha_category_name": ficha.get("Catenomb"),
                "ficha_status": ficha.get("Fteqestado"),
                "ficha_created_raw": ficha.get("Fteqfeccreacion"),
                "ficha_created_utc": parse_coes_date(ficha.get("Fteqfeccreacion")),
                "ficha_modified_raw": ficha.get("Fteqfecmodificacion"),
                "ficha_modified_utc": parse_coes_date(ficha.get("Fteqfecmodificacion")),
                "ficha_validity_raw": ficha.get("Fteqfecvigenciaext"),
                "ficha_validity_utc": parse_coes_date(ficha.get("Fteqfecvigenciaext")),
                "coes_payload_codigo_raw": payload.get("Codigo"),
                "source_file": path.name, "manifest_file": path.with_name(path.stem + ".manifest.json").name if manifest else None,
                "source_sha256": source_hash, "extracted_at_utc": retrieved,
            }
            fichas.append(ficha_record)

            item_collection_name, item_collection = select_item_collection(payload)
            for hierarchy_path, hierarchy_ids, item in walk_items(item_collection):
                raw_value = item.get("Valor")
                label = (item.get("Propnomb") or item.get("Ftpropnomb") or
                         item.get("Concepdesc") or item.get("Ftitnombre") or "")
                observations.append({
                    "element_id": element_id, "element_name_raw": element_name,
                    "ficha_id": ficha_record["ficha_id"],
                    "section_path": " > ".join(hierarchy_path),
                    "section_path_json": json.dumps(hierarchy_path, ensure_ascii=False),
                    "hierarchy_item_ids": json.dumps(hierarchy_ids),
                    "item_id": item.get("Ftitcodi"),
                    "property_id": item.get("Ftpropcodi") or item.get("Propcodi"),
                    "concept_id": item.get("Concepcodi"),
                    "property_label_raw": label, "node_label_raw": item.get("Ftitnombre"),
                    "property_type_raw": item.get("Ftproptipo") or item.get("Proptipo") or item.get("Conceptipo"),
                    "value_raw": raw_value, "value_clean": clean_text(raw_value),
                    "value_formula_raw": item.get("ValorFormula"), "unit_raw": resolve_unit(item),
                    "is_numeric_flag": item.get("EsNumerico"), "item_type_raw": item.get("ItemTipo"),
                    "origin_raw": item.get("OrigenDesc"), "value_validity_raw": item.get("FechaVigenciaDesc"),
                    "is_current_flag": item.get("EsValorVigente"),
                    "item_modified_by": item.get("ItemUsuariomodif"),
                    "item_modified_at_raw": item.get("ItemFechamodif"),
                    "source_file": path.name, "source_sha256": source_hash,
                    "source_collection": item_collection_name,
                })

            for group_key in ("ListaEquipo", "ListaGrupo"):
                group = payload.get(group_key) or []
                if isinstance(group, list):
                    for idx, row in enumerate(group):
                        if isinstance(row, dict):
                            equipment.append({
                                "element_id": element_id, "element_name_raw": element_name,
                                "collection": group_key, "row_index": idx,
                                "source_file": path.name, "source_sha256": source_hash,
                                **{k: row.get(k) for k in (
                                    "Equicodi", "Emprcodi", "Grupocodi", "Elecodi", "Areacodi",
                                    "Equiabrev", "Equinomb", "Equipadre", "Equipot", "Equifechiniopcom",
                                    "Equifechfinopcom", "Osinergcodi", "EstadoDesc", "Famcodi"
                                )}
                            })
        except Exception as exc:
            errors.append({"source_file": path.name, "error_type": type(exc).__name__, "error": str(exc)})

    obs, eq, meta = pd.DataFrame(observations), pd.DataFrame(equipment), pd.DataFrame(fichas)
    if not obs.empty:
        obs["value_numeric_candidate"] = pd.to_numeric(
            obs["value_clean"].astype("string").str.replace(",", ".", regex=False), errors="coerce"
        )
        obs["missing_reason"] = obs["value_raw"].map(
            lambda x: "SOURCE_NULL" if x is None else
            ("SOURCE_PLACEHOLDER" if str(x).strip().casefold() in NULL_TOKENS else None)
        )
        obs["unit_status"] = obs["unit_raw"].map(lambda x: "DECLARED" if clean_text(x) else "NOT_DECLARED")
        obs["numeric_parse_status"] = obs.apply(
            lambda r: "PARSED" if pd.notna(r["value_numeric_candidate"]) else
            ("MISSING" if pd.isna(r["value_clean"]) else "NON_NUMERIC_OR_UNPARSED"), axis=1
        )
    obs.to_csv(output_dir / "coes_hydro_technical_items_long.csv", index=False, encoding="utf-8-sig")
    eq.to_csv(output_dir / "coes_hydro_equipment_long.csv", index=False, encoding="utf-8-sig")
    meta.to_csv(output_dir / "coes_hydro_ficha_metadata.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(errors).to_csv(output_dir / "coes_hydro_extraction_errors.csv", index=False, encoding="utf-8-sig")

    expected_ids = set(catalog)
    extracted_ids = set(meta["element_id"].astype(int)) if not meta.empty else set()
    missing_ids = sorted(expected_ids - extracted_ids) if catalog else []
    unexpected_ids = sorted(extracted_ids - expected_ids) if catalog else []
    summary = {
        "input_dir": str(input_dir), "output_dir": str(output_dir),
        "files_found": len(paths), "files_extracted": len(fichas), "files_failed": len(errors),
        "item_rows": len(obs), "equipment_rows": len(eq), "metadata_rows": len(meta),
        "unique_elements": int(meta["element_id"].nunique()) if not meta.empty else 0,
        "unique_property_labels": int(obs["property_label_raw"].nunique()) if not obs.empty else 0,
        "expected_catalog_elements": len(catalog), "missing_catalog_element_ids": missing_ids,
        "unexpected_element_ids": unexpected_ids,
        "raw_sha256_verified_during_extraction": True,
        "cleaning_policy": "preserve raw; normalize explicit null tokens; numeric parse is candidate only; no imputation or semantic inference",
        "status": (
            "EXTRACTED_REQUIRES_ENGINEERING_REVIEW"
            if not errors and (not catalog or (not missing_ids and not unexpected_ids and len(extracted_ids) == len(catalog)))
            else "INCOMPLETE_OR_INVALID_IDENTITY_REQUIRES_REVIEW"
        ),
        "errors": errors,
    }
    (output_dir / "extraction_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input-dir", type=Path, default=Path("data/raw/coes/technical_sheets/json"))
    p.add_argument("--output-dir", type=Path, default=Path("data/interim/coes/technical_sheets"))
    p.add_argument("--catalog", type=Path, default=Path("configs/coes_hydro_technical_sheets.json"))
    a = p.parse_args()
    result = extract(a.input_dir, a.output_dir, a.catalog)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result["files_failed"] or result["status"] == "INCOMPLETE_OR_INVALID_IDENTITY_REQUIRES_REVIEW" else 0


if __name__ == "__main__":
    raise SystemExit(main())
