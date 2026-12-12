import pytest
from scripts.acquire_coes_hydro_technical_sheet_json import build_payload, parse_hidden_fields

def test_parse_hidden_fields():
    html='<input type="hidden" id="hfTipoElemento" value="3"><input type="hidden" name="hfTipoElementoId" value="7"><input type="hidden" id="hfCodigo" value="277"><input type="hidden" id="hfCodigoFicha" value="31">'
    got=parse_hidden_fields(html)
    assert got["hfTipoElemento"]=="3" and got["hfTipoElementoId"]=="7"

def test_build_payload():
    fields={"hfTipoElemento":"3","hfTipoElementoId":"7","hfCodigo":"277","hfCodigoFicha":"31"}
    assert build_payload(fields,277,31)=={"tipo":"3","idTipo":"7","idElemento":"277","idFicha":"31"}

def test_missing_hidden_field_rejected():
    with pytest.raises(ValueError,match="missing required hidden fields"): build_payload({"hfCodigo":"277"},277,31)

def test_element_mismatch_rejected():
    fields={"hfTipoElemento":"3","hfTipoElementoId":"7","hfCodigo":"278","hfCodigoFicha":"31"}
    with pytest.raises(ValueError,match="element id mismatch"): build_payload(fields,277,31)
