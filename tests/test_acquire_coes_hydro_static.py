import csv
import hashlib
import json

import pandas as pd

from scripts.acquire_coes_hydro_static import (
    _paths,
    build_payload,
    extract_all,
    parse_number_candidate,
    parse_unit_links,
    walk_items,
)


def test_parse_unit_links_extracts_ficha_32_and_unit_code():
    html = """
    <table>
      <tr><th>Código</th><th>Nombre</th><th>Abreviatura</th></tr>
      <tr><td>24348</td><td>ANASHIRONI G1</td><td>G1</td>
          <td><a href="javascript:verDetalle('32', '24348');">Ver Contenido</a></td></tr>
    </table>
    """
    assert parse_unit_links(html) == [{
        "unit_ficha_id": 32,
        "unit_element_id": 24348,
        "unit_name": "ANASHIRONI G1",
        "unit_abbreviation": "G1",
    }]


def test_parse_unit_links_reads_inline_onclick_handler():
    html = """
    <table><tr><td>24348</td><td>ANASHIRONI G1</td><td>G1</td>
      <td><button onclick="verDetalle('32', '24348')">Ver ficha</button></td>
    </tr></table>
    """
    assert parse_unit_links(html) == [{
        "unit_ficha_id": 32,
        "unit_element_id": 24348,
        "unit_name": "ANASHIRONI G1",
        "unit_abbreviation": "G1",
    }]


def test_parse_unit_links_falls_back_to_javascript_outside_table_rows():
    html = """
    <script>
      function openUnit() { verDetalle('32', '24348'); }
    </script>
    """
    assert parse_unit_links(html) == [{
        "unit_ficha_id": 32,
        "unit_element_id": 24348,
        "unit_name": None,
        "unit_abbreviation": None,
    }]


def test_parse_unit_links_deduplicates_same_unit_link():
    html = """
    <tr><td>1</td><td>UNIT A</td><td>A</td><td><a href="javascript:verDetalle('32','99');">Open</a></td></tr>
    <tr><td>1</td><td>UNIT A</td><td>A</td><td><a href="javascript:verDetalle('32','99');">Open</a></td></tr>
    """
    assert len(parse_unit_links(html)) == 1


def test_build_payload_checks_hidden_identity_and_ficha():
    hidden = {
        "hfTipoElemento": "5",
        "hfTipoElementoId": "2",
        "hfCodigo": "24348",
        "hfCodigoFicha": "32",
    }
    assert build_payload(hidden, 24348, 32) == {
        "tipo": "5", "idTipo": "2", "idElemento": "24348", "idFicha": "32"
    }


def test_build_payload_rejects_mismatched_element_id():
    hidden = {
        "hfTipoElemento": "5", "hfTipoElementoId": "2",
        "hfCodigo": "24349", "hfCodigoFicha": "32",
    }
    try:
        build_payload(hidden, 24348, 32)
    except ValueError as exc:
        assert "inconsistente" in str(exc)
    else:
        raise AssertionError("Expected identity mismatch to fail closed")


def test_numeric_candidate_does_not_parse_dates_or_ranges():
    assert parse_number_candidate("21,04946") == 21.04946
    assert parse_number_candidate("11") == 11.0
    assert parse_number_candidate("01/01/2018") is None
    assert parse_number_candidate("10 - 20") is None
    assert parse_number_candidate("-") is None


def test_walk_items_skips_section_headers_but_keeps_blank_property_nodes():
    tree = [{
        "Ftitcodi": 1,
        "Ftitnombre": "DATOS GENERALES",
        "Valor": "",
        "ListaHijos": [],
    }, {
        "Ftitcodi": 2,
        "Ftitnombre": "Potencia garantizada",
        "Ftpropcodi": 1483,
        "Valor": "",
        "Propunidad": "MW",
        "ListaHijos": [],
    }]
    rows = list(walk_items(tree))
    assert len(rows) == 1
    assert rows[0][2]["Ftpropcodi"] == 1483
    assert rows[0][2]["Valor"] == ""


def test_walk_items_preserves_parent_values_and_hierarchy():
    tree = [{
        "Ftitcodi": 10,
        "Ftitnombre": "DATOS DE LA UNIDAD",
        "Valor": "25",
        "Propnomb": "Potencia agregada",
        "ListaHijos": [{
            "Ftitcodi": 11,
            "Ftitnombre": "Potencia efectiva",
            "Valor": "21.04946",
            "Propnomb": "Potencia efectiva",
            "Propunidad": "MW",
            "ListaHijos": [],
        }],
    }]
    rows = list(walk_items(tree))
    assert len(rows) == 2
    assert rows[0][0] == ("DATOS DE LA UNIDAD",)
    assert rows[1][0] == ("DATOS DE LA UNIDAD", "Potencia efectiva")


def test_extract_all_builds_central_and_unit_static_candidates(tmp_path):
    raw_root = tmp_path / "raw"
    output_dir = tmp_path / "interim"
    central_id = 24347
    unit_id = 24348
    catalog = {
        "id_ficha": 31,
        "inventory_count": 1,
        "elements": [{"id_elemento": central_id, "name": "C.H. ANASHIRONI", "company": "VARI ENERGIA S.A.C."}],
    }
    central_payload = {
        "FichaTecnica": {"Fteqnombre": "Central Hidroeléctrica"},
        "ListaTreeItems": [{
            "Ftitcodi": 1, "Ftitnombre": "DATOS DE LA CENTRAL", "ListaHijos": [{
                "Ftitcodi": 2, "Propnomb": "Potencia efectiva", "Valor": "21.04946",
                "Propunidad": "MW", "Ftpropcodi": 150, "ListaHijos": []
            }]
        }],
        "ListaEquipo": [],
        "ListaGrupo": [],
    }
    unit_payload = {
        "FichaTecnica": {"Fteqnombre": "Ficha Técnica por Unidad de Generación Hidroeléctrica"},
        "ListaTreeItems": [{
            "Ftitcodi": 3, "Ftitnombre": "DATOS DE LA UNIDAD", "ListaHijos": [{
                "Ftitcodi": 4, "Propnomb": "Potencia nominal", "Valor": "20",
                "Propunidad": "MW", "Ftpropcodi": 250, "ListaHijos": []
            }]
        }],
        "ListaEquipo": [],
        "ListaGrupo": [],
    }

    for kind, element_id, ficha_id, payload, parent_id in [
        ("central", central_id, 31, central_payload, central_id),
        ("unit", unit_id, 32, unit_payload, central_id),
    ]:
        _, raw_path, manifest_path = _paths(raw_root, kind, element_id)
        raw_path.parent.mkdir(parents=True, exist_ok=True)
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        raw_path.write_bytes(body)
        manifest_path.write_text(json.dumps({
            "entity_type": kind,
            "id_elemento": element_id,
            "id_ficha": ficha_id,
            "central_id": parent_id,
            "raw_sha256": hashlib.sha256(body).hexdigest(),
            "retrieved_at_utc": "2026-12-08T00:00:00+00:00",
        }), encoding="utf-8")

    output_dir.mkdir(parents=True, exist_ok=True)
    with (output_dir / "coes_hydro_unit_catalog.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=[
            "central_id", "unit_ficha_id", "unit_element_id", "unit_name", "unit_abbreviation"
        ])
        writer.writeheader()
        writer.writerow({
            "central_id": central_id,
            "unit_ficha_id": 32,
            "unit_element_id": unit_id,
            "unit_name": "ANASHIRONI G1",
            "unit_abbreviation": "G1",
        })

    result = extract_all(catalog, raw_root, output_dir)
    assert result["status"] == "EXTRACTED_REQUIRES_ENGINEERING_REVIEW"
    assert result["centrals_extracted"] == 1
    assert result["units_extracted"] == 1

    plant = pd.read_csv(output_dir / "coes_hydro_plant_static_candidates_wide.csv")
    unit = pd.read_csv(output_dir / "coes_hydro_unit_static_candidates_wide.csv")
    long = pd.read_csv(output_dir / "coes_hydro_technical_items_long.csv")
    central_wide = pd.read_csv(
        output_dir / "coes_hydro_central_ficha_wide.csv",
        dtype={"p150_potencia_efectiva": str},
    )
    central_long = pd.read_csv(output_dir / "coes_hydro_central_ficha_long.csv")
    central_dictionary = pd.read_csv(output_dir / "coes_hydro_central_ficha_dictionary.csv")
    assert plant.loc[0, "entity_id"] == central_id
    assert unit.loc[0, "entity_id"] == unit_id
    assert unit.loc[0, "central_id"] == central_id
    assert set(long["entity_type"]) == {"central", "unit"}
    assert len(central_wide) == 1
    assert central_wide.loc[0, "central_id"] == central_id
    assert "p150_potencia_efectiva" in central_wide.columns
    assert central_wide.loc[0, "p150_potencia_efectiva"] == "21.04946"
    assert len(central_long) == 1
    assert central_long.loc[0, "field_key"] == "p150_potencia_efectiva"
    assert len(central_dictionary) == 1
    assert central_dictionary.loc[0, "n_centrals_present"] == 1
    assert central_dictionary.loc[0, "n_centrals_with_property"] == 1
    assert central_dictionary.loc[0, "n_centrals_with_value"] == 1
