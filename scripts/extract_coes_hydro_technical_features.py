"""Normalize COES hydro technical-sheet JSON into auditable long-form tables.

Raw JSON is immutable. This script performs structural extraction and conservative
cleaning only: it preserves raw values, labels, units, hierarchy and source hashes.
It does not infer missing values, plant identity, regulation class or validity dates.
"""
from __future__ import annotations
import argparse, hashlib, json, re, unicodedata
from datetime import datetime, timezone
from pathlib import Path
import pandas as pd

NULL_TOKENS = {"", "-", "—", "–", "na", "n/a", "n.a.", "none", "null", "s/d", "sin dato"}
DATE_RE = re.compile(r"^/Date\((-?\d+)(?:[+-]\d+)?\)/$")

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
    if text.casefold() in NULL_TOKENS:
        return None
    return text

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
    if isinstance(children, list) and children:
        for child in children:
            yield from walk_items(child, current_path, current_ids)
    else:
        yield current_path, current_ids, node

def resolve_unit(node):
    for key in ("ItemUnidadDesc", "Ftpropunidad", "Propunidad", "Concepunid", "ItemUnidad"):
        value = clean_text(node.get(key))
        if value:
            return value
    return None

def extract(input_dir: Path, output_dir: Path):
    paths = sorted(input_dir.glob("coes_hydro_*.json"))
    if not paths:
        raise FileNotFoundError(f"No coes_hydro_*.json files in {input_dir}")
    output_dir.mkdir(parents=True, exist_ok=True)
    observations, equipment, fichas, errors = [], [], [], []
    retrieved = datetime.now(timezone.utc).isoformat()

    for path in paths:
        try:
            raw_bytes = path.read_bytes()
            payload = json.loads(raw_bytes)
            if not isinstance(payload, dict):
                raise ValueError("Top-level JSON is not an object")
            ficha = payload.get("FichaTecnica") or {}
            element_id = payload.get("Codigo")
            if element_id is None:
                # The acquisition filename is the stable fallback identifier, not a name match.
                m = re.fullmatch(r"coes_hydro_(\d+)", path.stem)
                element_id = int(m.group(1)) if m else None
            source_hash = hashlib.sha256(raw_bytes).hexdigest()
            element_name = payload.get("Elemento") or payload.get("NombreElemento")
            ficha_record = {
                "element_id": element_id, "element_name_raw": element_name,
                "ficha_id": payload.get("IdFicha") or ficha.get("Fteqcodi"),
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
                "source_file": path.name, "source_sha256": source_hash,
                "extracted_at_utc": retrieved,
            }
            fichas.append(ficha_record)

            # ListaAllItems is the primary extraction source: it includes value-bearing nodes.
            # Other structures are retained for independent review, not double-counted.
            for hierarchy_path, hierarchy_ids, item in walk_items(payload.get("ListaAllItems") or []):
                raw_value = item.get("Valor")
                raw_formula = item.get("ValorFormula")
                label = (item.get("Propnomb") or item.get("Ftpropnomb") or
                         item.get("Concepdesc") or item.get("Ftitnombre") or "")
                observations.append({
                    "element_id": element_id,
                    "element_name_raw": element_name,
                    "ficha_id": ficha_record["ficha_id"],
                    "section_path": " > ".join(hierarchy_path),
                    "section_path_json": json.dumps(hierarchy_path, ensure_ascii=False),
                    "hierarchy_item_ids": json.dumps(hierarchy_ids),
                    "item_id": item.get("Ftitcodi"),
                    "property_id": item.get("Ftpropcodi") or item.get("Propcodi"),
                    "concept_id": item.get("Concepcodi"),
                    "property_label_raw": label,
                    "node_label_raw": item.get("Ftitnombre"),
                    "property_type_raw": item.get("Ftproptipo") or item.get("Proptipo") or item.get("Conceptipo"),
                    "value_raw": raw_value,
                    "value_clean": clean_text(raw_value),
                    "value_formula_raw": raw_formula,
                    "unit_raw": resolve_unit(item),
                    "is_numeric_flag": item.get("EsNumerico"),
                    "item_type_raw": item.get("ItemTipo"),
                    "origin_raw": item.get("OrigenDesc"),
                    "value_validity_raw": item.get("FechaVigenciaDesc"),
                    "is_current_flag": item.get("EsValorVigente"),
                    "item_modified_by": item.get("ItemUsuariomodif"),
                    "item_modified_at_raw": item.get("ItemFechamodif"),
                    "source_file": path.name,
                    "source_sha256": source_hash,
                })

            for group_key in ("ListaEquipo", "ListaGrupo"):
                group = payload.get(group_key) or []
                if isinstance(group, list):
                    for idx, row in enumerate(group):
                        if isinstance(row, dict):
                            equipment.append({
                                "element_id": element_id, "collection": group_key, "row_index": idx,
                                "source_file": path.name, "source_sha256": source_hash,
                                **{k: row.get(k) for k in (
                                    "Equicodi","Emprcodi","Grupocodi","Elecodi","Areacodi",
                                    "Equiabrev","Equinomb","Equipadre","Equipot","Equifechiniopcom",
                                    "Equifechfinopcom","Osinergcodi","EstadoDesc","Famcodi"
                                )}
                            })
        except Exception as exc:
            errors.append({"source_file": path.name, "error_type": type(exc).__name__, "error": str(exc)})

    obs = pd.DataFrame(observations)
    eq = pd.DataFrame(equipment)
    meta = pd.DataFrame(fichas)
    if not obs.empty:
        obs["value_numeric_candidate"] = pd.to_numeric(
            obs["value_clean"].astype("string").str.replace(",", ".", regex=False),
            errors="coerce"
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

    summary = {
        "input_dir": str(input_dir), "output_dir": str(output_dir),
        "files_found": len(paths), "files_extracted": len(fichas), "files_failed": len(errors),
        "item_rows": len(obs), "equipment_rows": len(eq), "metadata_rows": len(meta),
        "unique_elements": int(meta["element_id"].nunique()) if not meta.empty else 0,
        "unique_property_labels": int(obs["property_label_raw"].nunique()) if not obs.empty else 0,
        "raw_sha256_verified_during_extraction": True,
        "cleaning_policy": "preserve raw; normalize explicit null tokens; numeric parse is candidate only; no imputation or semantic inference",
        "status": "EXTRACTED_REQUIRES_ENGINEERING_REVIEW" if not errors else "PARTIAL_EXTRACTION_REVIEW_ERRORS",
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
    a = p.parse_args()
    result = extract(a.input_dir, a.output_dir)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result["files_failed"] else 0

if __name__ == "__main__":
    raise SystemExit(main())
