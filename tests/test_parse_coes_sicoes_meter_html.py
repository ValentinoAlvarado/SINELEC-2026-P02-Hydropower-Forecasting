import pandas as pd
from scripts.parse_coes_sicoes_meter_html import SICOESHTMLParseError, parse_sicoes_meter_html
from hydropower_forecasting.sources.coes_sicoes_html import parse_localized_number

def fixture():
    intervals = "".join(f"<th>{h:02d}:{m:02d}</th>" for h in range(24) for m in (0, 15, 30, 45))
    values = "".join(f"<td>{i}.5</td>" for i in range(96))
    return ("<table><thead><tr><th>Fecha</th><th>Punto de Medición</th><th>Empresa</th>"
        "<th>Central</th><th>Unidad</th><th>Total Energía Activa (MWh)</th>" + intervals +
        "</tr></thead><tbody><tr><td colspan=\"5\">TOTAL ENERGÍA (MWh)</td>" + "".join("<td>0,000</td>" for _ in range(97)) + "</tr><tr><td>01/11/2026</td><td>PT-001</td><td>Empresa A</td>"
        "<td>Central A</td><td>U1</td><td>100</td>" + values + "</tr></tbody></table>")

def test_extracts_96_intervals_and_keeps_raw_semantics():
    frame = parse_sicoes_meter_html(fixture())
    assert len(frame) == 96
    assert frame.measurement_date.iloc[0] == "01/11/2026"
    assert frame.measurement_point.iloc[0] == "PT-001"
    assert frame.measurement_point_source_header.iloc[0] == "Punto de Medición"
    assert frame.measurement_point_identifier_type.iloc[0] == "PORTAL_POINT_LABEL_IDENTIFIER_UNVERIFIED"
    assert frame.total_energy_active_mwh.iloc[0] == "100"
    assert frame.raw_interval_value.iloc[0] == 0.5
    assert frame.interval_label.iloc[-1] == "23:45"

def test_rejects_unrecognized_table():
    try:
        parse_sicoes_meter_html("<table><tr><th>Fecha</th><th>Punto</th></tr></table>")
    except SICOESHTMLParseError:
        return
    raise AssertionError("Expected parse failure")


def test_shared_localized_number_parser_handles_grouping_and_decimal_marks():
    assert parse_localized_number("1234,56") == 1234.56
    assert parse_localized_number("1.234,56") == 1234.56
    assert parse_localized_number("1,234.56") == 1234.56
    assert parse_localized_number("-2.500,125") == -2500.125
    assert pd.isna(parse_localized_number(""))
    assert pd.isna(parse_localized_number("not-a-number"))


def test_explicit_ptomedicodi_header_is_distinguished_from_generic_point_label():
    frame = parse_sicoes_meter_html(
        fixture().replace("Punto de Medición", "Ptomedicodi")
    )
    assert frame.measurement_point_source_header.iloc[0] == "Ptomedicodi"
    assert frame.measurement_point_identifier_type.iloc[0] == "EXPLICIT_PTOMEDICODI_HEADER"
