from __future__ import annotations

import json

from scripts.diagnose_coes_unit_discovery import build_diagnostic


def test_diagnostic_reports_unit_links_and_equipment_rows(tmp_path):
    raw_root = tmp_path / "raw"
    (raw_root / "json").mkdir(parents=True)
    (raw_root / "coes_hydro_277.html").write_text(
        '<a onclick="verDetalle(32, 24348)">Unidad MRO1</a>',
        encoding="utf-8",
    )
    payload = {
        "FichaTecnica": {"Fteqnombre": "Ficha técnica de central"},
        "ListaEquipo": [{"Equicodi": 9001, "Equiabrev": "MRO1"}],
        "ListaGrupo": [{"Grupocodi": 77, "Grupnombre": "Grupo 1"}],
    }
    (raw_root / "json" / "coes_hydro_277.json").write_text(
        json.dumps(payload), encoding="utf-8"
    )
    mapping = tmp_path / "mapping.yaml"
    mapping.write_text(
        """mappings:
  - rule_id: MANTARO_MRO
    candidate_group: "ELECTROPERU -MRO1..MRO7"
    technology_candidate: HYDRO
    central_element_id: 277
    expected_central_tokens: [MANTARO]
    expected_company_tokens: [ELECTROPERU]
""",
        encoding="utf-8",
    )

    report = build_diagnostic(mapping, raw_root, tmp_path / "out.json")

    assert report["unit_links_detected"] == 1
    assert report["lista_equipo_rows"] == 1
    assert report["lista_grupo_rows"] == 1
    central = report["centrals"][0]
    assert central["html"]["pattern_counts"]["verDetalle"] == 1
    assert central["json"]["collections"]["ListaEquipo"]["rows"][0]["Equiabrev"] == "MRO1"
    assert (tmp_path / "out.json").is_file()
