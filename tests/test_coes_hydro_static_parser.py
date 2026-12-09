from __future__ import annotations

from scripts.acquire_coes_hydro_static import parse_unit_links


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
