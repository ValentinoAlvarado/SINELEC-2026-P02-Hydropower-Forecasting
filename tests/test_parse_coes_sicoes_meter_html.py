from scripts.parse_coes_sicoes_meter_html import SICOESHTMLParseError, parse_sicoes_meter_html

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
    assert frame.total_energy_active_mwh.iloc[0] == "100"
    assert frame.raw_interval_value.iloc[0] == 0.5
    assert frame.interval_label.iloc[-1] == "23:45"

def test_rejects_unrecognized_table():
    try:
        parse_sicoes_meter_html("<table><tr><th>Fecha</th><th>Punto</th></tr></table>")
    except SICOESHTMLParseError:
        return
    raise AssertionError("Expected parse failure")
