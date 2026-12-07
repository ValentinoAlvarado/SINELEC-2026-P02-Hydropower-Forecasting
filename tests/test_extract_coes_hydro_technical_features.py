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
        "Codigo": 123, "Elemento": "CENTRAL X", "IdFicha": 31,
        "FichaTecnica": {"Fteqcodi": 31, "Fteqnombre": "Central Hidroeléctrica"},
        "ListaAllItems": [{"Ftitcodi": 1, "Ftitnombre": "DATOS",
            "ListaHijos": [{"Ftitcodi": 2, "Ftitnombre": "Potencia",
                "Propnomb": "Potencia efectiva", "Propunidad": "MW",
                "Valor": "12,5", "EsNumerico": True, "ListaHijos": []}]}],
        "ListaEquipo": [], "ListaGrupo": []
    }
    (inp / "coes_hydro_123.json").write_text(json.dumps(payload), encoding="utf-8")
    summary = extract(inp, out)
    df = pd.read_csv(out / "coes_hydro_technical_items_long.csv")
    assert summary["files_extracted"] == 1
    assert df.loc[0, "value_raw"] == "12,5"
    assert df.loc[0, "value_numeric_candidate"] == 12.5
    assert df.loc[0, "unit_raw"] == "MW"
