from __future__ import annotations

import csv
from pathlib import Path

import pytest

from hydropower_forecasting.data.coes_meter_point_reconciliation import (
    reconcile_point_candidates,
)


def _write(path: Path, rows: list[dict[str, str]]) -> Path:
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return path


def _catalogue_row(series_id: str, point: str) -> dict[str, str]:
    return {
        "source_series_id": series_id,
        "source_series_label_candidate": f"COMPANY -{series_id.upper()}",
        "candidate_central_element_id": "277",
        "candidate_unit_element_id": "1001",
        "candidate_equicodi_from_unit_bridge": "1001",
        "unit_ptomedicodi_candidate": point,
        "unit_point_catalog_status": "CANDIDATE_UNIT_EQUIPMENT_POINT_BOUNDARY_UNVERIFIED",
        "series_to_ptomedicodi_link_status": "CANDIDATE_UNIT_POINT_EQUICODI_MATCH_BOUNDARY_UNVERIFIED",
        "catalog_point_name": "MANTARO MRO1",
    }


def _sicoes_row(series_id: str, point: str, status: str = "MATCHED_EXACT_TRIPLE_CANDIDATE_POINT_UNVERIFIED") -> dict[str, str]:
    return {
        "source_series_id": series_id,
        "source_series_label_candidate": f"COMPANY -{series_id.upper()}",
        "sicoes_measurement_point_source_value": point,
        "sicoes_measurement_point_source_header": "Ptomedicodi",
        "sicoes_measurement_point_identifier_type": "EXPLICIT_PTOMEDICODI_HEADER",
        "candidate_status": status,
    }


def _run(tmp_path: Path, catalogue_rows, sicoes_rows):
    catalogue = _write(tmp_path / "catalogue.csv", catalogue_rows)
    sicoes = _write(tmp_path / "sicoes.csv", sicoes_rows)
    return reconcile_point_candidates(catalogue, sicoes, tmp_path / "out")


def test_exact_point_code_agreement_is_candidate_not_verified(tmp_path):
    report = _run(
        tmp_path,
        [_catalogue_row("series_a", "901")],
        [_sicoes_row("series_a", "901")],
    )
    assert report["point_identity_corroborated_candidates"] == 1
    assert report["physical_meter_identity_verified"] is False
    assert report["measurement_boundary_verified"] is False
    assert report["gold_authorized"] is False


def test_point_code_disagreement_is_held(tmp_path):
    report = _run(
        tmp_path,
        [_catalogue_row("series_a", "901")],
        [_sicoes_row("series_a", "902")],
    )
    assert report["status_counts"] == {
        "HOLD_SICOES_POINT_DISAGREES_WITH_CATALOGUE_PTOMEDICODI": 1
    }


def test_missing_catalogue_or_sicoes_candidate_is_retained_as_hold(tmp_path):
    report = _run(
        tmp_path,
        [_catalogue_row("series_a", "")],
        [_sicoes_row("series_b", "901")],
    )
    assert report["source_series_rows"] == 2
    assert report["status_counts"]["HOLD_NO_UNIQUE_CATALOGUE_PTOMEDICODI_CANDIDATE"] == 1
    assert report["status_counts"]["HOLD_NO_CATALOGUE_UNIT_BRIDGE_ROW"] == 1


def test_reused_point_code_is_held_for_all_affected_series(tmp_path):
    report = _run(
        tmp_path,
        [_catalogue_row("series_a", "901"), _catalogue_row("series_b", "901")],
        [_sicoes_row("series_a", "901"), _sicoes_row("series_b", "901")],
    )
    assert report["point_identity_corroborated_candidates"] == 0
    assert report["status_counts"] == {
        "HOLD_PTOMEDICODI_REUSED_ACROSS_MULTIPLE_SOURCE_SERIES": 2
    }
    assert report["matched_point_ids_reused_across_series"] == ["901"]


def test_duplicate_series_ids_are_rejected_in_inputs(tmp_path):
    with pytest.raises(ValueError, match="duplicate source_series_id"):
        _run(
            tmp_path,
            [_catalogue_row("series_a", "901"), _catalogue_row("series_a", "901")],
            [_sicoes_row("series_a", "901")],
        )


def test_direct_sicoes_point_lookup_reports_catalogue_equicodi_match(tmp_path):
    import json

    catalogue_json = tmp_path / "point_catalogue.json"
    catalogue_json.write_text(
        json.dumps([{
            "Ptomedicodi": 901,
            "Ptomedielenomb": "MANTARO MRO1",
            "Ptomedidesc": "MANTARO GENERADOR",
            "Equicodi": 1001,
            "Lastdate": "2026-12-01T00:00:00-05:00",
        }]),
        encoding="utf-8",
    )
    catalogue = _write(tmp_path / "catalogue.csv", [_catalogue_row("series_a", "")])
    sicoes = _write(tmp_path / "sicoes.csv", [_sicoes_row("series_a", "901")])

    report = reconcile_point_candidates(
        catalogue, sicoes, tmp_path / "out", point_catalogue_path=catalogue_json
    )
    assert report["sicoes_point_values_found_in_current_catalogue"] == 1
    assert report["sicoes_point_values_with_matching_unit_equicodi"] == 1
    assert report["direct_point_catalogue_status_counts"] == {
        "CANDIDATE_SICOES_POINT_AND_UNIT_EQUI_CODI_AGREE": 1
    }


def test_direct_sicoes_point_lookup_holds_catalogue_equicodi_mismatch(tmp_path):
    import json

    catalogue_json = tmp_path / "point_catalogue.json"
    catalogue_json.write_text(
        json.dumps([{
            "Ptomedicodi": 901,
            "Ptomedielenomb": "MANTARO CENTRAL",
            "Ptomedidesc": "CENTRAL",
            "Equicodi": 277,
            "Lastdate": "",
        }]),
        encoding="utf-8",
    )
    catalogue = _write(tmp_path / "catalogue.csv", [_catalogue_row("series_a", "")])
    sicoes = _write(tmp_path / "sicoes.csv", [_sicoes_row("series_a", "901")])

    report = reconcile_point_candidates(
        catalogue, sicoes, tmp_path / "out", point_catalogue_path=catalogue_json
    )
    assert report["sicoes_point_values_found_in_current_catalogue"] == 1
    assert report["sicoes_point_values_with_equicodi_mismatch"] == 1
    assert report["direct_point_catalogue_status_counts"] == {
        "HOLD_SICOES_POINT_CATALOGUE_EQUI_CODI_MISMATCH": 1
    }



def test_generic_punto_de_medicion_header_is_not_treated_as_ptomedicodi(tmp_path):
    import json

    catalogue_json = tmp_path / "point_catalogue.json"
    catalogue_json.write_text(
        json.dumps([{
            "Ptomedicodi": 901,
            "Ptomedielenomb": "MANTARO MRO1",
            "Ptomedidesc": "MANTARO GENERADOR",
            "Equicodi": 1001,
            "Lastdate": "2026-12-01T00:00:00-05:00",
        }]),
        encoding="utf-8",
    )
    catalogue = _write(tmp_path / "catalogue.csv", [_catalogue_row("series_a", "")])
    sicoes_row = _sicoes_row("series_a", "901")
    sicoes_row["sicoes_measurement_point_source_header"] = "Punto de Medición"
    sicoes_row["sicoes_measurement_point_identifier_type"] = (
        "PORTAL_POINT_LABEL_IDENTIFIER_UNVERIFIED"
    )
    sicoes = _write(tmp_path / "sicoes.csv", [sicoes_row])

    report = reconcile_point_candidates(
        catalogue, sicoes, tmp_path / "out", point_catalogue_path=catalogue_json
    )
    import pandas as pd
    result = pd.read_csv(
        report["output"]["path"], dtype=str, keep_default_na=False
    ).iloc[0]

    assert result["direct_point_catalogue_status"] == (
        "HOLD_SICOES_FIELD_NOT_EXPLICIT_PTOMEDICODI"
    )
    assert result["sicoes_point_found_in_current_catalogue"] == "False"
    assert result["sicoes_point_source_value"] == "901"
    assert result["sicoes_point_source_header"] == "Punto de Medición"
    assert report["sicoes_point_values_found_in_current_catalogue"] == 0
