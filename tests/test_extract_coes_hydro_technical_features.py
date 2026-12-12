import json
from pathlib import Path

import pandas as pd

from scripts.extract_coes_hydro_technical_features import (
    clean_text, parse_coes_date, walk_items, extract
)


def test_clean_text_only_normalizes_explicit_null_tokens():
    assert clean_text("  N/A ") is None
    assert clean_text("  0 ") == "0"
    assert clean_text("Run of river") == "Run of river"


def test_parse_coes_microsoft_date():
    assert parse_coes_date("/Date(0)/") == "1970-01-01T00:00:00+00:00"
    assert parse_coes_date("06/11/2002") is None


def test_walk_items_preserves_nested_path():
    node = [{"Ftitcodi": 1, "Ftitnombre": "A", "ListaHijos": [
        {"Ftitcodi": 2, "Ftitnombre": "B", "ListaHijos": [],
         "Valor": "10", "Propunidad": "MW"}
    ]}]
    rows = list(walk_items(node))
    assert rows[0][0] == ("A", "B")
    assert rows[0][2]["Valor"] == "10"


def test_extract_creates_long_form_and_preserves_raw(tmp_path):
    inp, out = tmp_path / "in", tmp_path / "out"
    inp.mkdir()
    payload = {
        "Codigo": 0, "Elemento": None, "IdFicha": 31,
        "FichaTecnica": {"Fteqcodi": 31, "Fteqnombre": "Central Hidroeléctrica"},
        "ListaAllItems": [{"Ftitcodi": 1, "Ftitnombre": "DATOS",
            "ListaHijos": [{"Ftitcodi": 2, "Ftitnombre": "Potencia",
                "Propnomb": "Potencia efectiva", "Propunidad": "MW",
                "Valor": "12,5", "EsNumerico": True, "ListaHijos": []}]}],
        "ListaEquipo": [], "ListaGrupo": []
    }
    raw_path = inp / "coes_hydro_123.json"
    raw_path.write_text(json.dumps(payload), encoding="utf-8")
    (inp / "coes_hydro_123.manifest.json").write_text(json.dumps({
        "id_elemento": 123, "id_ficha": 31, "name_from_inventory": "CENTRAL X",
        "company_from_inventory": "EMPRESA X",
        "raw_sha256": __import__("hashlib").sha256(raw_path.read_bytes()).hexdigest()
    }), encoding="utf-8")
    # A manifest is JSON but must never be counted as a raw payload.
    (inp / "coes_hydro_123.manifest.manifest.json").write_text("{}", encoding="utf-8")
    summary = extract(inp, out, catalog_path=None)
    df = pd.read_csv(out / "coes_hydro_technical_items_long.csv")
    meta = pd.read_csv(out / "coes_hydro_ficha_metadata.csv")
    assert summary["files_found"] == 1
    assert summary["files_extracted"] == 1
    assert summary["unique_elements"] == 1
    assert meta.loc[0, "element_id"] == 123
    assert meta.loc[0, "element_name_raw"] == "CENTRAL X"
    assert df.loc[0, "element_id"] == 123
    assert df.loc[0, "value_raw"] == "12,5"
    assert df.loc[0, "value_numeric_candidate"] == 12.5
    assert df.loc[0, "unit_raw"] == "MW"


def test_extract_rejects_manifest_filename_identity_mismatch(tmp_path):
    inp, out = tmp_path / "in", tmp_path / "out"
    inp.mkdir()
    (inp / "coes_hydro_123.json").write_text(json.dumps({
        "Codigo": 0, "FichaTecnica": {}, "ListaAllItems": []
    }), encoding="utf-8")
    (inp / "coes_hydro_123.manifest.json").write_text(json.dumps({
        "id_elemento": 456
    }), encoding="utf-8")
    summary = extract(inp, out, catalog_path=None)
    assert summary["files_failed"] == 1
    assert "Manifest identity mismatch" in summary["errors"][0]["error"]
    assert summary["status"] == "INCOMPLETE_OR_INVALID_IDENTITY_REQUIRES_REVIEW"


def test_extract_uses_canonical_tree_instead_of_duplicated_all_items(tmp_path):
    inp, out = tmp_path / "in", tmp_path / "out"
    inp.mkdir()
    leaf = {
        "Ftitcodi": 1530, "Ftitnombre": "Potencia Efectiva de la Central",
        "Propnomb": "Potencia Efectiva", "Propunidad": "MW",
        "Valor": "19.768", "ListaHijos": []
    }
    tree = [{
        "Ftitcodi": 1500, "Ftitnombre": "DATOS DE LA CENTRAL",
        "ListaHijos": [leaf]
    }]
    all_items = [
        {"Ftitcodi": 1500, "Ftitnombre": "DATOS DE LA CENTRAL",
         "ListaHijos": [leaf]},
        leaf
    ]
    payload = {
        "Codigo": 0, "Elemento": None,
        "FichaTecnica": {"Fteqcodi": 31, "Fteqnombre": "Central Hidroeléctrica"},
        "ListaTreeItems": tree, "ListaAllItems": all_items,
        "ListaEquipo": [], "ListaGrupo": []
    }
    raw_path = inp / "coes_hydro_123.json"
    raw_path.write_text(json.dumps(payload), encoding="utf-8")
    (inp / "coes_hydro_123.manifest.json").write_text(json.dumps({
        "id_elemento": 123, "id_ficha": 31, "name_from_inventory": "CENTRAL X",
        "raw_sha256": __import__("hashlib").sha256(raw_path.read_bytes()).hexdigest()
    }), encoding="utf-8")

    summary = extract(inp, out, catalog_path=None)
    df = pd.read_csv(out / "coes_hydro_technical_items_long.csv")

    assert summary["files_extracted"] == 1
    assert len(df) == 1
    assert df.loc[0, "item_id"] == 1530
    assert df.loc[0, "section_path"] == "DATOS DE LA CENTRAL > Potencia Efectiva de la Central"
    assert df.loc[0, "source_collection"] == "ListaTreeItems"


def test_select_item_collection_falls_back_to_all_items():
    from scripts.extract_coes_hydro_technical_features import select_item_collection

    items = [{"Ftitcodi": 1, "Ftitnombre": "A", "ListaHijos": []}]
    name, selected = select_item_collection({"ListaTreeItems": [], "ListaAllItems": items})
    assert name == "ListaAllItems"
    assert selected is items



def test_walk_items_preserves_parent_value_and_descendant():
    tree = [{
        "Ftitcodi": 10, "Ftitnombre": "Grupo",
        "Propnomb": "Valor agregado", "Valor": "25", "Propunidad": "MW",
        "ListaHijos": [{
            "Ftitcodi": 11, "Ftitnombre": "Unidad",
            "Propnomb": "Potencia", "Valor": "12", "Propunidad": "MW",
            "ListaHijos": []
        }]
    }]
    rows = list(walk_items(tree))
    assert [row[2]["Ftitcodi"] for row in rows] == [10, 11]
    assert rows[0][0] == ("Grupo",)
    assert rows[1][0] == ("Grupo", "Unidad")
