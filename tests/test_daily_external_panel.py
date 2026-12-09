from __future__ import annotations

import pandas as pd
import pytest

from hydropower_forecasting.data.daily_external_panel import (
    DailyExternalPanelError,
    build_daily_external_candidate_panel,
    validate_external_records,
)


def test_observation_requires_source_and_spatial_ids_and_availability():
    frame = pd.DataFrame([{
        "dataset_id": "ana_snirh_station_observations",
        "source_id": "ana_snirh",
        "source_record_id": "ANA-001:2020-01-01",
        "entity_id": "plant:001",
        "spatial_id": "ANA-001",
        "entity_key": "canonical_plant_id",
        "spatial_id_type": "station_id",
        "crosswalk_id": "test-crosswalk",
        "crosswalk_version": "v1",
        "crosswalk_evidence_ref": "tests/evidence/test-crosswalk.csv",
        "entity_mapping_method": "documented_test_mapping",
        "variable": "streamflow",
        "value": 10.0,
        "unit": "m3/s",
        "observed_at": "2020-01-01T00:00:00Z",
        "available_at": "2020-01-02T00:00:00Z",
    }])
    result = validate_external_records(frame, "observation")
    assert result.iloc[0]["spatial_id"] == "ANA-001"
    assert result.iloc[0]["available_at"] > result.iloc[0]["observed_at"]


def test_reject_observation_available_before_event():
    frame = pd.DataFrame([{
        "dataset_id": "ana_snirh_station_observations",
        "source_id": "ana_snirh",
        "source_record_id": "ANA-001:2020-01-01",
        "entity_id": "plant:001",
        "spatial_id": "ANA-001",
        "entity_key": "canonical_plant_id",
        "spatial_id_type": "station_id",
        "crosswalk_id": "test-crosswalk",
        "crosswalk_version": "v1",
        "crosswalk_evidence_ref": "tests/evidence/test-crosswalk.csv",
        "entity_mapping_method": "documented_test_mapping",
        "variable": "streamflow",
        "value": 10.0,
        "unit": "m3/s",
        "observed_at": "2020-01-02T00:00:00Z",
        "available_at": "2020-01-01T00:00:00Z",
    }])
    with pytest.raises(DailyExternalPanelError, match="available_at earlier"):
        validate_external_records(frame, "observation")


def test_candidate_target_without_canonical_plant_id_is_blocked(tmp_path):
    target = tmp_path / "target.csv"
    pd.DataFrame([{
        "source_series_id": "COES-SERIES-1",
        "date": "2020-01-01",
        "generation_energy_mwh_candidate": 123.0,
    }]).to_csv(target, index=False)
    with pytest.raises(DailyExternalPanelError, match="canonical_plant_id"):
        build_daily_external_candidate_panel(
            target, [], [], tmp_path / "out.csv"
        )


def test_forecast_requires_issue_availability_member_and_valid_time():
    frame = pd.DataFrame([{
        "dataset_id": "ecmwf_seas5_forecast",
        "source_id": "seas5",
        "source_record_id": "run1:member0:grid1:2020-01-02",
        "entity_id": "plant:001",
        "spatial_id": "grid:001",
        "entity_key": "canonical_plant_id",
        "spatial_id_type": "grid_cell_id",
        "crosswalk_id": "test-crosswalk",
        "crosswalk_version": "v1",
        "crosswalk_evidence_ref": "tests/evidence/test-crosswalk.csv",
        "entity_mapping_method": "documented_test_mapping",
        "variable": "precipitation",
        "value": 2.0,
        "unit": "mm",
        "forecast_issue_at": "2020-01-01T00:00:00Z",
        "available_at": "2020-01-01T06:00:00Z",
        "ensemble_member": "0",
        "valid_time": "2020-01-02T00:00:00Z",
    }])
    result = validate_external_records(frame, "forecast")
    assert result.iloc[0]["ensemble_member"] == "0"


def test_daily_panel_manifest_hashes_every_input_file(tmp_path):
    target = tmp_path / "target.csv"
    observations = tmp_path / "observations.csv"
    output = tmp_path / "candidate_panel.csv"
    pd.DataFrame([{
        "canonical_plant_id": "plant:001",
        "target_date": "2020-01-03",
        "generation_energy_mwh": 100.0,
        "forecast_origin": "2020-01-03T00:00:00Z",
    }]).to_csv(target, index=False)
    pd.DataFrame([{
        "dataset_id": "ana_snirh_station_observations",
        "source_id": "ana_snirh",
        "source_record_id": "ANA-001:2020-01-02",
        "entity_id": "plant:001",
        "spatial_id": "ANA-001",
        "entity_key": "canonical_plant_id",
        "spatial_id_type": "station_id",
        "crosswalk_id": "test-crosswalk",
        "crosswalk_version": "v1",
        "crosswalk_evidence_ref": "tests/evidence/test-crosswalk.csv",
        "entity_mapping_method": "documented_test_mapping",
        "variable": "streamflow",
        "value": 12.0,
        "unit": "m3/s",
        "observed_at": "2020-01-02T00:00:00Z",
        "available_at": "2020-01-02T12:00:00Z",
    }]).to_csv(observations, index=False)

    report = build_daily_external_candidate_panel(
        target, [observations], [], output
    )
    manifest = __import__("json").loads(
        output.with_suffix(output.suffix + ".manifest.json").read_text(encoding="utf-8")
    )
    panel = pd.read_csv(output)

    assert report["status"] == "CANDIDATE_PANEL_NOT_GOLD"
    assert len(manifest["input_files"]) == 2
    assert {item["kind"] for item in manifest["input_files"]} == {"target", "observation"}
    assert panel.loc[0, "ana_snirh_station_observations__streamflow__m3_s"] == 12.0
    assert manifest["gold_authorized"] is False


def test_forecast_uses_latest_issue_available_at_origin_and_only_its_members(tmp_path):
    target = tmp_path / "target.csv"
    forecast = tmp_path / "forecast.csv"
    output = tmp_path / "candidate_panel.csv"
    pd.DataFrame([{
        "canonical_plant_id": "plant:001",
        "target_date": "2020-01-03",
        "generation_energy_mwh": 100.0,
        "forecast_origin": "2020-01-02T09:00:00Z",
    }]).to_csv(target, index=False)
    rows = []
    for issue, available, values in (
        ("2020-01-02T00:00:00Z", "2020-01-02T06:00:00Z", (1.0, 3.0)),
        ("2020-01-02T06:00:00Z", "2020-01-02T08:00:00Z", (10.0, 20.0)),
    ):
        for member, value in enumerate(values):
            rows.append({
                "dataset_id": "ecmwf_seas5_forecast",
                "source_id": "seas5",
                "source_record_id": f"{issue}:member{member}:grid1:2020-01-03",
                "entity_id": "plant:001",
                "spatial_id": "grid:001",
        "entity_key": "canonical_plant_id",
        "spatial_id_type": "grid_cell_id",
        "crosswalk_id": "test-crosswalk",
        "crosswalk_version": "v1",
        "crosswalk_evidence_ref": "tests/evidence/test-crosswalk.csv",
        "entity_mapping_method": "documented_test_mapping",
        "entity_key": "canonical_plant_id",
        "spatial_id_type": "grid_cell_id",
        "crosswalk_id": "test-crosswalk",
        "crosswalk_version": "v1",
        "crosswalk_evidence_ref": "tests/evidence/test-crosswalk.csv",
        "entity_mapping_method": "documented_test_mapping",
                "variable": "precipitation",
                "value": value,
                "unit": "mm",
                "forecast_issue_at": issue,
                "available_at": available,
                "ensemble_member": str(member),
                "valid_time": "2020-01-03T00:00:00Z",
            })
    pd.DataFrame(rows).to_csv(forecast, index=False)

    build_daily_external_candidate_panel(target, [], [forecast], output)
    panel = pd.read_csv(output)
    feature = "ecmwf_seas5_forecast__precipitation__mm__forecast"
    assert panel.loc[0, feature] == pytest.approx(15.0)
    assert panel.loc[0, feature + "__ensemble_members"] == 2
    assert pd.Timestamp(panel.loc[0, feature + "__issue_at"]) == pd.Timestamp("2020-01-02T06:00:00Z")


def test_reject_multiple_spatial_ids_per_entity_without_documented_aggregation(tmp_path):
    target = tmp_path / "target.csv"
    observations = tmp_path / "observations.csv"
    pd.DataFrame([{
        "canonical_plant_id": "plant:001",
        "target_date": "2020-01-03",
        "generation_energy_mwh": 100.0,
        "forecast_origin": "2020-01-03T00:00:00Z",
    }]).to_csv(target, index=False)
    pd.DataFrame([
        {
            "dataset_id": "senamhi_station_observations",
            "source_id": "senamhi",
            "source_record_id": "station-a:2020-01-02",
            "entity_id": "plant:001",
            "spatial_id": "station-a",
        "entity_key": "canonical_plant_id",
        "spatial_id_type": "station_id",
        "crosswalk_id": "test-crosswalk",
        "crosswalk_version": "v1",
        "crosswalk_evidence_ref": "tests/evidence/test-crosswalk.csv",
        "entity_mapping_method": "documented_test_mapping",
            "variable": "precipitation",
            "value": 2.0,
            "unit": "mm",
            "observed_at": "2020-01-02T00:00:00Z",
            "available_at": "2020-01-02T12:00:00Z",
        },
        {
            "dataset_id": "senamhi_station_observations",
            "source_id": "senamhi",
            "source_record_id": "station-b:2020-01-02",
            "entity_id": "plant:001",
            "spatial_id": "station-b",
        "entity_key": "canonical_plant_id",
        "spatial_id_type": "station_id",
        "crosswalk_id": "test-crosswalk",
        "crosswalk_version": "v1",
        "crosswalk_evidence_ref": "tests/evidence/test-crosswalk.csv",
        "entity_mapping_method": "documented_test_mapping",
            "variable": "precipitation",
            "value": 4.0,
            "unit": "mm",
            "observed_at": "2020-01-02T00:00:00Z",
            "available_at": "2020-01-02T12:00:00Z",
        },
    ]).to_csv(observations, index=False)

    with pytest.raises(DailyExternalPanelError, match="multiple spatial IDs"):
        build_daily_external_candidate_panel(target, [observations], [], tmp_path / "out.csv")


def test_basin_covariates_join_through_declared_entity_key(tmp_path):
    target = tmp_path / "target.csv"
    observations = tmp_path / "observations.csv"
    output = tmp_path / "candidate_panel.csv"
    pd.DataFrame([{
        "canonical_plant_id": "plant:001",
        "basin_id": "basin:mantaro",
        "target_date": "2020-01-03",
        "generation_energy_mwh": 100.0,
        "forecast_origin": "2020-01-03T00:00:00Z",
    }]).to_csv(target, index=False)
    pd.DataFrame([{
        "dataset_id": "ana_snirh_station_observations",
        "source_id": "ana_snirh",
        "source_record_id": "ANA-001:2020-01-02",
        "entity_key": "basin_id",
        "entity_id": "basin:mantaro",
        "spatial_id": "ANA-001",
        "spatial_id_type": "station_id",
        "crosswalk_id": "ana-station-basin-v1",
        "crosswalk_version": "1.0",
        "crosswalk_evidence_ref": "docs/crosswalks/ana_station_basin.csv#ANA-001",
        "entity_mapping_method": "hydrographic_station_basin_link",
        "variable": "streamflow",
        "value": 12.0,
        "unit": "m3/s",
        "observed_at": "2020-01-02T00:00:00Z",
        "available_at": "2020-01-02T12:00:00Z",
    }]).to_csv(observations, index=False)

    build_daily_external_candidate_panel(target, [observations], [], output)
    panel = pd.read_csv(output)
    assert panel.loc[0, "canonical_plant_id"] == "plant:001"
    assert panel.loc[0, "ana_snirh_station_observations__streamflow__m3_s"] == 12.0
    assert panel.loc[0, "ana_snirh_station_observations__streamflow__m3_s__crosswalk_version"] == "1.0"


def test_registry_enforces_dataset_identity_and_join_contract(tmp_path):
    registry = tmp_path / "registry.yaml"
    registry.write_text(
        "sources:\n"
        "  ana:\n"
        "    dataset_id: ana_snirh_station_observations\n"
        "    source_id: ana_snirh\n"
        "    temporal_kind: observation\n"
        "    spatial_id: station_id\n"
        "    entity_link_id: basin_id\n"
        "    variables: [streamflow]\n",
        encoding="utf-8",
    )
    frame = pd.DataFrame([{
        "dataset_id": "ana_snirh_station_observations",
        "source_id": "wrong_source",
        "source_record_id": "ANA-001:2020-01-02",
        "entity_key": "basin_id",
        "entity_id": "basin:mantaro",
        "spatial_id": "ANA-001",
        "spatial_id_type": "station_id",
        "crosswalk_id": "ana-crosswalk",
        "crosswalk_version": "1.0",
        "crosswalk_evidence_ref": "docs/crosswalks/ana.csv#ANA-001",
        "entity_mapping_method": "hydrographic_link",
        "variable": "streamflow",
        "value": 12.0,
        "unit": "m3/s",
        "observed_at": "2020-01-02T00:00:00Z",
        "available_at": "2020-01-02T12:00:00Z",
    }])
    from hydropower_forecasting.data.daily_external_panel import _load_registry

    registry_entries, _ = _load_registry(registry)
    with pytest.raises(DailyExternalPanelError, match="source_id does not match registry"):
        validate_external_records(frame, "observation", registry=registry_entries)
