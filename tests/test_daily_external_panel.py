from __future__ import annotations

import json

import pandas as pd
import pytest

from hydropower_forecasting.data.daily_external_panel import (
    DailyExternalPanelError,
    _load_registry,
    build_daily_external_candidate_panel,
    validate_external_records,
)


def observation_record(**overrides):
    record = {
        "dataset_id": "ana_snirh_station_observations",
        "source_id": "ana_snirh",
        "source_record_id": "ANA-001:2020-01-02",
        "entity_key": "canonical_plant_id",
        "entity_id": "plant:001",
        "spatial_id": "ANA-001",
        "spatial_id_type": "station_id",
        "source_spatial_id_type": "station_id",
        "source_spatial_ids": '["ANA-001"]',
        "crosswalk_id": "test-crosswalk",
        "crosswalk_version": "v1",
        "crosswalk_evidence_ref": "tests/evidence/test-crosswalk.csv",
        "entity_mapping_method": "documented_test_mapping",
        "variable": "streamflow",
        "value": 12.0,
        "unit": "m3/s",
        "observed_at": "2020-01-02T00:00:00Z",
        "available_at": "2020-01-02T12:00:00Z",
    }
    record.update(overrides)
    if "spatial_id" in overrides and "source_spatial_ids" not in overrides:
        record["source_spatial_ids"] = json.dumps([str(overrides["spatial_id"])])
    return record


def forecast_record(**overrides):
    record = {
        "dataset_id": "ecmwf_seas5_forecast",
        "source_id": "seas5",
        "source_record_id": "run1:member0:grid1:2020-01-03",
        "entity_key": "canonical_plant_id",
        "entity_id": "plant:001",
        "spatial_id": "grid:001",
        "spatial_id_type": "grid_cell_id",
        "source_spatial_id_type": "grid_cell_id",
        "source_spatial_ids": '["grid:001"]',
        "crosswalk_id": "test-crosswalk",
        "crosswalk_version": "v1",
        "crosswalk_evidence_ref": "tests/evidence/test-crosswalk.csv",
        "entity_mapping_method": "documented_test_mapping",
        "variable": "total_precipitation",
        "value": 2.0,
        "unit": "mm",
        "forecast_issue_at": "2020-01-02T00:00:00Z",
        "available_at": "2020-01-02T06:00:00Z",
        "ensemble_member": "0",
        "valid_time": "2020-01-03T00:00:00Z",
        "valid_date": "2020-01-03",
    }
    record.update(overrides)
    if "spatial_id" in overrides and "source_spatial_ids" not in overrides:
        record["source_spatial_ids"] = json.dumps([str(overrides["spatial_id"])])
    return record


def target_record(**overrides):
    record = {
        "canonical_unit_id": "unit:001",
        "canonical_plant_id": "plant:001",
        "target_date": "2020-01-03",
        "generation_energy_mwh": 100.0,
        "forecast_origin": "2020-01-03T00:00:00Z",
    }
    record.update(overrides)
    return record


def test_observation_requires_native_ids_crosswalk_and_availability():
    result = validate_external_records(pd.DataFrame([observation_record()]), "observation")
    assert result.iloc[0]["spatial_id"] == "ANA-001"
    assert result.iloc[0]["available_at"] > result.iloc[0]["observed_at"]
    assert result.iloc[0]["crosswalk_version"] == "v1"


def test_reject_observation_available_before_event():
    frame = pd.DataFrame([observation_record(
        observed_at="2020-01-02T00:00:00Z",
        available_at="2020-01-01T00:00:00Z",
    )])
    with pytest.raises(DailyExternalPanelError, match="available_at earlier"):
        validate_external_records(frame, "observation")


def test_candidate_target_without_canonical_plant_id_is_blocked(tmp_path):
    target = tmp_path / "target.csv"
    pd.DataFrame([{
        "source_series_id": "COES-SERIES-1",
        "date": "2020-01-01",
        "generation_energy_mwh_candidate": 123.0,
    }]).to_csv(target, index=False)
    with pytest.raises(DailyExternalPanelError, match="canonical_unit_id"):
        build_daily_external_candidate_panel(target, [], [], tmp_path / "out.csv")


def test_forecast_requires_issue_availability_member_and_valid_time():
    result = validate_external_records(pd.DataFrame([forecast_record()]), "forecast")
    assert result.iloc[0]["ensemble_member"] == "0"


def test_daily_panel_manifest_hashes_every_input_file(tmp_path):
    target = tmp_path / "target.csv"
    observations = tmp_path / "observations.csv"
    output = tmp_path / "candidate_panel.csv"
    pd.DataFrame([target_record()]).to_csv(target, index=False)
    pd.DataFrame([observation_record()]).to_csv(observations, index=False)

    report = build_daily_external_candidate_panel(target, [observations], [], output)
    manifest = json.loads(
        output.with_suffix(output.suffix + ".manifest.json").read_text(encoding="utf-8")
    )
    panel = pd.read_csv(output)

    assert report["status"] == "CANDIDATE_PANEL_NOT_GOLD"
    assert len(manifest["input_files"]) == 4
    assert {item["kind"] for item in manifest["input_files"]} == {
        "target", "observation", "builder_module", "builder_cli"
    }
    assert panel.loc[0, "ana_snirh_station_observations__streamflow__m3_s"] == 12.0
    assert manifest["gold_authorized"] is False


def test_forecast_uses_latest_issue_available_at_origin_and_only_its_members(tmp_path):
    target = tmp_path / "target.csv"
    forecast = tmp_path / "forecast.csv"
    output = tmp_path / "candidate_panel.csv"
    pd.DataFrame([target_record(
        forecast_origin="2020-01-02T09:00:00Z"
    )]).to_csv(target, index=False)
    rows = []
    for issue, available, values in (
        ("2020-01-02T00:00:00Z", "2020-01-02T06:00:00Z", (1.0, 3.0)),
        ("2020-01-02T06:00:00Z", "2020-01-02T08:00:00Z", (10.0, 20.0)),
    ):
        for member, value in enumerate(values):
            rows.append(forecast_record(
                source_record_id=f"{issue}:member{member}:grid1:2020-01-03",
                forecast_issue_at=issue,
                available_at=available,
                ensemble_member=str(member),
                value=value,
            ))
    pd.DataFrame(rows).to_csv(forecast, index=False)

    build_daily_external_candidate_panel(target, [], [forecast], output)
    panel = pd.read_csv(output)
    feature = "ecmwf_seas5_forecast__total_precipitation__mm__forecast"
    assert panel.loc[0, feature] == pytest.approx(15.0)
    assert panel.loc[0, feature + "__ensemble_members"] == 2
    assert pd.Timestamp(panel.loc[0, feature + "__issue_at"]) == pd.Timestamp("2020-01-02T06:00:00Z")


def test_reject_multiple_spatial_ids_per_entity_without_documented_aggregation(tmp_path):
    target = tmp_path / "target.csv"
    observations = tmp_path / "observations.csv"
    pd.DataFrame([target_record()]).to_csv(target, index=False)
    rows = [
        observation_record(
            source_record_id="station-a:2020-01-02",
            spatial_id="station-a",
            value=2.0,
        ),
        observation_record(
            source_record_id="station-b:2020-01-02",
            spatial_id="station-b",
            value=4.0,
        ),
    ]
    pd.DataFrame(rows).to_csv(observations, index=False)
    with pytest.raises(DailyExternalPanelError, match="multiple spatial IDs"):
        build_daily_external_candidate_panel(target, [observations], [], tmp_path / "out.csv")


def test_basin_covariates_join_through_declared_entity_key(tmp_path):
    target = tmp_path / "target.csv"
    observations = tmp_path / "observations.csv"
    output = tmp_path / "candidate_panel.csv"
    pd.DataFrame([target_record(basin_id="basin:mantaro")]).to_csv(target, index=False)
    row = observation_record(
        entity_key="basin_id",
        entity_id="basin:mantaro",
        crosswalk_id="ana-station-basin-v1",
        crosswalk_version="1.0",
        crosswalk_evidence_ref="docs/crosswalks/ana_station_basin.csv#ANA-001",
        entity_mapping_method="hydrographic_station_basin_link",
    )
    pd.DataFrame([row]).to_csv(observations, index=False)

    build_daily_external_candidate_panel(target, [observations], [], output)
    panel = pd.read_csv(output)
    assert panel.loc[0, "canonical_plant_id"] == "plant:001"
    assert panel.loc[0, "ana_snirh_station_observations__streamflow__m3_s"] == 12.0
    assert str(panel.loc[0, "ana_snirh_station_observations__streamflow__m3_s__crosswalk_version"]) == "1.0"


def test_multiple_plants_can_share_basin_without_duplicate_or_lost_rows(tmp_path):
    target = tmp_path / "target.csv"
    observations = tmp_path / "observations.csv"
    output = tmp_path / "candidate_panel.csv"
    targets = [
        target_record(canonical_plant_id="plant:001", basin_id="basin:mantaro"),
        target_record(canonical_unit_id="unit:002", canonical_plant_id="plant:002", basin_id="basin:mantaro"),
    ]
    pd.DataFrame(targets).to_csv(target, index=False)
    row = observation_record(
        entity_key="basin_id",
        entity_id="basin:mantaro",
        crosswalk_id="ana-station-basin-v1",
        crosswalk_version="1.0",
        crosswalk_evidence_ref="docs/crosswalks/ana_station_basin.csv#ANA-001",
        entity_mapping_method="hydrographic_station_basin_link",
    )
    pd.DataFrame([row]).to_csv(observations, index=False)

    build_daily_external_candidate_panel(target, [observations], [], output)
    panel = pd.read_csv(output).sort_values("canonical_plant_id")
    assert len(panel) == 2
    assert panel["canonical_plant_id"].tolist() == ["plant:001", "plant:002"]
    assert panel["canonical_unit_id"].tolist() == ["unit:001", "unit:002"]
    assert panel["ana_snirh_station_observations__streamflow__m3_s"].tolist() == [12.0, 12.0]


def test_registry_enforces_dataset_identity_and_join_contract(tmp_path):
    registry = tmp_path / "registry.yaml"
    registry.write_text(
        "sources:\n"
        "  ana:\n"
        "    dataset_id: ana_snirh_station_observations\n"
        "    source_id: ana_snirh\n"
        "    data_class: time_varying\n"
        "    panel_eligible: true\n"
        "    temporal_kind: observation\n"
        "    max_event_age: 72h\n"
        "    spatial_id: station_id\n"
        "    entity_link_id: basin_id\n"
        "    variables: [streamflow]\n",
        encoding="utf-8",
    )
    frame = pd.DataFrame([observation_record(
        source_id="wrong_source",
        entity_key="basin_id",
    )])
    registry_entries, _ = _load_registry(registry)
    with pytest.raises(DailyExternalPanelError, match="source_id does not match registry"):
        validate_external_records(frame, "observation", registry=registry_entries)


def test_forecast_origin_must_precede_target_date_in_lima(tmp_path):
    target = tmp_path / "target.csv"
    observations = tmp_path / "observations.csv"
    pd.DataFrame([target_record(
        forecast_origin="2020-01-03T12:00:00Z"
    )]).to_csv(target, index=False)
    pd.DataFrame([observation_record()]).to_csv(observations, index=False)
    with pytest.raises(DailyExternalPanelError, match="must precede its target_date"):
        build_daily_external_candidate_panel(target, [observations], [], tmp_path / "out.csv")


def test_gridded_basin_aggregation_retains_native_cell_ids():
    from hydropower_forecasting.data.daily_external_panel import _load_registry

    registry = {
        "senamhi_piscop_v3_daily_precipitation": {
            "dataset_id": "senamhi_piscop_v3_daily_precipitation",
            "source_id": "piscop_v3",
            "temporal_kind": "observation",
            "data_class": "time_varying",
            "panel_eligible": True,
            "max_event_age": "72h",
            "spatial_id": "grid_cell_id",
            "panel_spatial_id_types": ["basin_aoi_id"],
            "entity_link_id": "basin_id",
            "variables": ["precipitation"],
        }
    }
    frame = pd.DataFrame([{
        "dataset_id": "senamhi_piscop_v3_daily_precipitation",
        "source_id": "piscop_v3",
        "source_record_id": "piscop-v3:basin-mantaro:2020-01-02",
        "entity_key": "basin_id",
        "entity_id": "basin:mantaro",
        "spatial_id": "AOI-MANTARO-v1",
        "spatial_id_type": "basin_aoi_id",
        "source_spatial_id_type": "grid_cell_id",
        "source_spatial_ids": '["cell-001", "cell-002", "cell-003"]',
        "crosswalk_id": "piscop-mantaro-aoi",
        "crosswalk_version": "1.0",
        "crosswalk_evidence_ref": "docs/aoi/mantaro.geojson#sha256:abc",
        "entity_mapping_method": "area_weighted_basin_aoi_v1",
        "variable": "precipitation",
        "value": 8.5,
        "unit": "mm",
        "observed_at": "2020-01-02T00:00:00Z",
        "available_at": "2020-01-03T00:00:00Z",
    }])
    result = validate_external_records(frame, "observation", registry=registry)
    assert result.iloc[0]["spatial_id"] == "AOI-MANTARO-v1"
    assert json.loads(result.iloc[0]["source_spatial_ids"]) == [
        "cell-001", "cell-002", "cell-003"
    ]


def static_record(**overrides):
    record = {
        "dataset_id": "copernicus_dem_glo30_basin_morphometry_v1",
        "source_id": "copernicus_dem_glo30",
        "source_record_id": "dem-v1:basin-mantaro:elevation-mean",
        "entity_key": "basin_id",
        "entity_id": "basin:mantaro",
        "spatial_id": "AOI-MANTARO-v1",
        "spatial_id_type": "basin_aoi_id",
        "source_spatial_id_type": "grid_cell_id",
        "source_spatial_ids": '["cell-001", "cell-002"]',
        "crosswalk_id": "dem-basin-aoi-v1",
        "crosswalk_version": "1.0",
        "crosswalk_evidence_ref": "docs/aoi/mantaro.geojson#sha256:abc",
        "entity_mapping_method": "area_weighted_basin_aoi_v1",
        "variable": "elevation_mean",
        "value": 3450.0,
        "unit": "m",
        "valid_from": "1900-01-01",
        "valid_to": "",
        "available_at": "2020-01-01T00:00:00Z",
    }
    record.update(overrides)
    return record


def test_static_attribute_joins_by_entity_validity_and_origin_availability(tmp_path):
    target = tmp_path / "target.csv"
    static = tmp_path / "static.csv"
    output = tmp_path / "candidate_panel.csv"
    pd.DataFrame([target_record(basin_id="basin:mantaro")]).to_csv(target, index=False)
    pd.DataFrame([static_record()]).to_csv(static, index=False)

    report = build_daily_external_candidate_panel(
        target, [], [], output, static_paths=[static]
    )
    panel = pd.read_csv(output)
    feature = "copernicus_dem_glo30_basin_morphometry_v1__elevation_mean__m"
    assert report["data_classes_attached"] == ["static"]
    assert panel.loc[0, feature] == 3450.0
    assert panel.loc[0, feature + "__valid_from"] == "1900-01-01"
    assert str(panel.loc[0, feature + "__crosswalk_version"]) == "1.0"


def test_static_attribute_is_not_available_before_release_or_outside_validity(tmp_path):
    target = tmp_path / "target.csv"
    static = tmp_path / "static.csv"
    output = tmp_path / "candidate_panel.csv"
    pd.DataFrame([
        target_record(
            canonical_plant_id="plant:001",
            basin_id="basin:mantaro",
            target_date="2020-01-03",
            forecast_origin="2020-01-02T09:00:00Z",
        ),
        target_record(
            canonical_plant_id="plant:001",
            basin_id="basin:mantaro",
            target_date="2020-01-03",
            forecast_origin="2020-01-02T18:00:00Z",
        ),
    ]).to_csv(target, index=False)
    pd.DataFrame([
        static_record(
            source_record_id="dem-v1:basin-mantaro:elev:late-release",
            available_at="2020-01-02T10:00:00Z",
        ),
        static_record(
            source_record_id="dem-v1:basin-mantaro:elev:expired",
            value=3400.0,
            valid_from="2000-01-01",
            valid_to="2019-12-31",
            available_at="2010-01-01T00:00:00Z",
        ),
    ]).to_csv(static, index=False)

    build_daily_external_candidate_panel(
        target, [], [], output, static_paths=[static]
    )
    panel = pd.read_csv(output).sort_values("forecast_origin")
    feature = "copernicus_dem_glo30_basin_morphometry_v1__elevation_mean__m"
    assert pd.isna(panel.iloc[0][feature])
    assert panel.iloc[1][feature] == 3450.0


def test_registry_blocks_uncleared_static_or_time_varying_dataset():
    registry = {
        "dataset-static": {
            "dataset_id": "dataset-static",
            "source_id": "source",
            "temporal_kind": "static",
            "data_class": "static",
            "panel_eligible": False,
            "spatial_id": "basin_aoi_id",
            "entity_link_id": "basin_id",
            "variables": ["elevation_mean"],
        }
    }
    with pytest.raises(DailyExternalPanelError, match="not cleared for panel use"):
        validate_external_records(pd.DataFrame([static_record(
            dataset_id="dataset-static",
            source_id="source",
            spatial_id="AOI-MANTARO-v1",
            source_spatial_id_type="basin_aoi_id",
            entity_key="basin_id",
            variable="elevation_mean",
        )]), "static", registry=registry)


def test_observation_older_than_configured_max_age_is_not_carried_forward(tmp_path):
    target = tmp_path / "target.csv"
    observations = tmp_path / "observations.csv"
    registry = tmp_path / "registry.yaml"
    output = tmp_path / "candidate_panel.csv"
    pd.DataFrame([target_record(
        target_date="2020-01-10",
        forecast_origin="2020-01-10T00:00:00Z"
    )]).to_csv(target, index=False)
    pd.DataFrame([observation_record(
        observed_at="2020-01-02T00:00:00Z",
        available_at="2020-01-02T12:00:00Z",
    )]).to_csv(observations, index=False)
    registry.write_text(
        "sources:\n"
        "  ana:\n"
        "    dataset_id: ana_snirh_station_observations\n"
        "    source_id: ana_snirh\n"
        "    data_class: time_varying\n"
        "    panel_eligible: true\n"
        "    temporal_kind: observation\n"
        "    spatial_id: station_id\n"
        "    entity_link_id: canonical_plant_id\n"
        "    variables: [streamflow]\n"
        "    max_event_age: 24h\n",
        encoding="utf-8",
    )

    build_daily_external_candidate_panel(
        target, [observations], [], output, registry_path=registry
    )
    panel = pd.read_csv(output)
    feature = "ana_snirh_station_observations__streamflow__m3_s"
    assert pd.isna(panel.loc[0, feature])
    assert pd.isna(panel.loc[0, feature + "__observed_at"])


def test_panel_eligible_observation_requires_explicit_max_event_age():
    registry = {
        "ana_snirh_station_observations": {
            "dataset_id": "ana_snirh_station_observations",
            "source_id": "ana_snirh",
            "data_class": "time_varying",
            "panel_eligible": True,
            "temporal_kind": "observation",
            "spatial_id": "station_id",
            "entity_link_id": "canonical_plant_id",
            "variables": ["streamflow"],
        }
    }
    with pytest.raises(DailyExternalPanelError, match="max_event_age"):
        validate_external_records(
            pd.DataFrame([observation_record()]), "observation", registry=registry
        )


def test_target_allows_same_plant_and_target_date_at_different_origins(tmp_path):
    target = tmp_path / "target.csv"
    observations = tmp_path / "observations.csv"
    output = tmp_path / "candidate_panel.csv"
    pd.DataFrame([
        target_record(forecast_origin="2020-01-02T00:00:00Z"),
        target_record(forecast_origin="2020-01-02T12:00:00Z"),
    ]).to_csv(target, index=False)
    pd.DataFrame([observation_record()]).to_csv(observations, index=False)

    build_daily_external_candidate_panel(target, [observations], [], output)
    panel = pd.read_csv(output)
    assert len(panel) == 2
    assert panel["target_date"].nunique() == 1
    assert panel["forecast_origin"].nunique() == 2


def test_observation_staleness_uses_registry_threshold(tmp_path):
    target = tmp_path / "target.csv"
    observations = tmp_path / "observations.csv"
    registry = tmp_path / "registry.yaml"
    output = tmp_path / "candidate_panel.csv"
    pd.DataFrame([
        target_record(
            target_date="2020-01-05",
            forecast_origin="2020-01-02T18:00:00Z",
        ),
        target_record(
            target_date="2020-01-05",
            forecast_origin="2020-01-04T12:00:00Z",
        ),
    ]).to_csv(target, index=False)
    pd.DataFrame([observation_record(
        observed_at="2020-01-02T00:00:00Z",
        available_at="2020-01-02T12:00:00Z",
    )]).to_csv(observations, index=False)
    registry.write_text(
        "sources:\n"
        "  ana:\n"
        "    dataset_id: ana_snirh_station_observations\n"
        "    source_id: ana_snirh\n"
        "    data_class: time_varying\n"
        "    panel_eligible: true\n"
        "    temporal_kind: observation\n"
        "    max_event_age: 24h\n"
        "    spatial_id: station_id\n"
        "    entity_link_id: canonical_plant_id\n"
        "    variables: [streamflow]\n",
        encoding="utf-8",
    )

    build_daily_external_candidate_panel(
        target, [observations], [], output, registry_path=registry
    )
    panel = pd.read_csv(output).sort_values("forecast_origin")
    feature = "ana_snirh_station_observations__streamflow__m3_s"
    assert panel.iloc[0][feature] == 12.0
    assert pd.isna(panel.iloc[1][feature])
