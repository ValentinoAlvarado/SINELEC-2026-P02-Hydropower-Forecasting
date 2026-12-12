from __future__ import annotations

from scripts.acquire_coes_hydro_static import (
    discover_unit_equipment_from_central_json,
    parse_unit_links,
)


def test_parse_unit_links_accepts_quoted_ids():
    html = """
    <table><tr>
      <td>Unidad</td><td>GENERADOR CHIMAY 1</td><td>CHIMAYG1</td>
      <td><a onclick="verDetalle('32', '24348')">Ver ficha</a></td>
    </tr></table>
    """
    links = parse_unit_links(html)

    assert links == [{
        "unit_ficha_id": 32,
        "unit_element_id": 24348,
        "unit_name": "GENERADOR CHIMAY 1",
        "unit_abbreviation": "CHIMAYG1",
    }]


def test_parse_unit_links_accepts_unquoted_numeric_ids():
    html = """
    <table><tr>
      <td>Unidad</td><td>GENERADOR MANTARO 1</td><td>MRO1</td>
      <td><a onclick="verDetalle(32, 24348)">Ver ficha</a></td>
    </tr></table>
    """
    links = parse_unit_links(html)

    assert links == [{
        "unit_ficha_id": 32,
        "unit_element_id": 24348,
        "unit_name": "GENERADOR MANTARO 1",
        "unit_abbreviation": "MRO1",
    }]


def test_parse_unit_links_accepts_whitespace_and_mixed_quotes():
    html = '<script>verDetalle( "32" , 24348 );</script>'
    links = parse_unit_links(html)

    assert links == [{
        "unit_ficha_id": 32,
        "unit_element_id": 24348,
        "unit_name": None,
        "unit_abbreviation": None,
    }]



def test_discovers_child_generating_units_from_validated_lista_equipo(tmp_path):
    import hashlib
    import json

    raw_root = tmp_path / "raw"
    json_dir = raw_root / "json"
    json_dir.mkdir(parents=True)
    raw_path = json_dir / "coes_hydro_277.json"
    manifest_path = json_dir / "coes_hydro_277.manifest.json"

    payload = {
        "ListaEquipo": [
            {
                "Equicodi": 1,
                "Equipadre": 277,
                "Equiabrev": "G1",
                "Equinomb": "MRO1",
                "Ecodigo": "MRO1",
                "Grupocodi": 101,
                "Famcodi": 2,
                "Osinergcodi": "G0036",
                "Equipot": 107.231,
                "Equiestado": "A",
            },
            {
                "Equicodi": 2,
                "Equipadre": 277,
                "Equiabrev": "G2",
                "Equinomb": "MRO2",
                "Ecodigo": "MRO2",
            },
            {
                "Equicodi": 3,
                "Equipadre": 277,
                "Equiabrev": "TX1",
                "Equinomb": "TRANSFORMADOR AUXILIAR",
            },
            {
                "Equicodi": 4,
                "Equipadre": 999,
                "Equiabrev": "G1",
                "Equinomb": "OTHER PLANT UNIT",
            },
        ]
    }
    raw_bytes = json.dumps(payload).encode("utf-8")
    raw_path.write_bytes(raw_bytes)
    manifest_path.write_text(
        json.dumps({
            "entity_type": "central",
            "id_elemento": 277,
            "id_ficha": 31,
            "raw_sha256": hashlib.sha256(raw_bytes).hexdigest(),
        }),
        encoding="utf-8",
    )

    units = discover_unit_equipment_from_central_json(raw_root, 277)

    assert len(units) == 2
    assert [row["unit_element_id"] for row in units] == [1, 2]
    assert all(row["unit_ficha_id"] == 32 for row in units)
    assert units[0]["unit_name"] == "MRO1"
    assert units[0]["unit_coes_abbreviation"] == "G1"
    assert units[0]["unit_osinergcodi"] == "G0036"
    assert units[0]["unit_equipadre"] == 277
    assert units[0]["discovery_source"] == "CENTRAL_JSON_LISTA_EQUIPO"


def test_lista_equipo_discovery_rejects_invalid_central_manifest(tmp_path):
    import json

    raw_root = tmp_path / "raw"
    json_dir = raw_root / "json"
    json_dir.mkdir(parents=True)
    (json_dir / "coes_hydro_277.json").write_text(
        json.dumps({"ListaEquipo": []}),
        encoding="utf-8",
    )
    (json_dir / "coes_hydro_277.manifest.json").write_text(
        json.dumps({
            "entity_type": "central",
            "id_elemento": 999,
            "id_ficha": 31,
            "raw_sha256": "invalid",
        }),
        encoding="utf-8",
    )

    import pytest

    with pytest.raises(ValueError, match="missing or invalid"):
        discover_unit_equipment_from_central_json(raw_root, 277)
