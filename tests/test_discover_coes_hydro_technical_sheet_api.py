from scripts.discover_coes_hydro_technical_sheet_api import ASSETS, discover_text


def test_expected_coes_detail_scripts_are_pinned():
    assert len(ASSETS) == 2
    assert all("fichatecnicadetalle" in asset for asset in ASSETS)


def test_discovery_extracts_absolute_and_relative_url_literals():
    source = """
    $.ajax({ url: '/Portal/Equipamiento/Detalle', type: 'POST' });
    $.get("https://www.coes.org.pe/Portal/Equipamiento/Exportar");
    """
    result = discover_text(source, "fixture.js")
    assert "/Portal/Equipamiento/Detalle" in result["url_literals"]
    assert "https://www.coes.org.pe/Portal/Equipamiento/Exportar" in result["url_literals"]
    assert result["request_call_count"] == 2
    assert result["source"] == "fixture.js"


def test_discovery_does_not_invent_endpoint_when_none_is_present():
    result = discover_text("const title = 'Ficha técnica';", "empty.js")
    assert result["url_literals"] == []
    assert result["request_call_count"] == 0
