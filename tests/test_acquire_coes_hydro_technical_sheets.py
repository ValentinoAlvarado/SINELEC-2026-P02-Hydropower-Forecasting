import json
from pathlib import Path

from scripts.acquire_coes_hydro_technical_sheets import build_url


def test_coes_hydro_sheet_url_contract():
    assert build_url(277) == (
        "https://www.coes.org.pe/Portal/equipamiento/fichatecnica/IndexDetalle"
        "?idFicha=31&idElemento=277"
    )


def test_inventory_contains_77_unique_hydro_elements():
    catalog = json.loads(Path("configs/coes_hydro_technical_sheets.json").read_text(encoding="utf-8"))
    ids = [row["id_elemento"] for row in catalog["elements"]]
    assert catalog["id_ficha"] == 31
    assert catalog["inventory_count"] == 77
    assert len(ids) == 77
    assert len(set(ids)) == 77
    assert 277 in ids
    assert {1195, 1196, 1197, 1199}.issubset(ids)
