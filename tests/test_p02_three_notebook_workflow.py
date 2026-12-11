from __future__ import annotations

from pathlib import Path

import nbformat
import yaml


NOTEBOOK_01 = Path("notebooks/01_raw_bronze_silver.ipynb")
NOTEBOOK_02 = Path("notebooks/02_silver_gold.ipynb")
NOTEBOOK_03 = Path("notebooks/03_gold_model_evaluation.ipynb")
RETIRED_NOTEBOOKS = {
    Path("notebooks/01b_coes_static_ficha_audit.ipynb"),
    Path("notebooks/02b_coes_series_readiness.ipynb"),
    Path("notebooks/02c_coes_series_audit_review.ipynb"),
}


def cell_text(cell) -> str:
    return cell.source if isinstance(cell.source, str) else "".join(cell.source)


def notebook_source(path: Path, cell_type: str) -> str:
    notebook = nbformat.read(path, as_version=4)
    return "\n".join(
        cell_text(cell) for cell in notebook.cells if cell.cell_type == cell_type
    )


def test_notebook_01_contains_all_source_audit_workflows() -> None:
    code = notebook_source(NOTEBOOK_01, "code")
    markdown = notebook_source(NOTEBOOK_01, "markdown")

    required = (
        "scripts/run_coes_interval_workflow.py",
        "scripts/run_coes_static_ficha_audit.py",
        "scripts/run_coes_hydrology_ingestion.py",
        "configs/coes_hydrology_manual_exports.yaml",
        "scripts/acquire_coes_hydro_static.py",
        "--extract-only",
        "scripts/profile_coes_central_ficha.py",
        "scripts/assess_coes_central_static_features.py",
        "scripts/ingest_coes_technical_sheet_exports.py",
        "technical_sheet_exports_manifest.json",
        "scripts/audit_coes_charcani.py",
        "scripts/compare_coes_charcani.py",
        "scripts/run_coes_static_ficha_audit.py",
        "scripts/run_coes_hydrology_ingestion.py",
        "configs/coes_hydrology_manual_exports.yaml",
        "scripts/run_coes_interval_workflow.py",
        "configs/coes_interval_silver_2018_2026.yaml",
        "df_coes_assessment",
    )
    for marker in required:
        assert marker in code
    manifest_module = Path(
        "src/hydropower_forecasting/data/coes_static_audit_manifest.py"
    ).read_text(encoding="utf-8")
    interval_module = Path(
        "src/hydropower_forecasting/data/coes_interval_workflow.py"
    ).read_text(encoding="utf-8")
    assert "scripts/audit_coes_wide_exports.py" in interval_module
    assert "scripts/build_coes_interval_silver.py" in interval_module
    assert "scripts/audit_coes_partition_set.py" in code
    hydrology_module = Path(
        "src/hydropower_forecasting/data/coes_hydrology_workflow.py"
    ).read_text(encoding="utf-8")
    assert "def sha256_file" in manifest_module
    assert "_bronze_cache_valid" in interval_module
    assert "_silver_cache_valid" in interval_module
    assert "scripts/audit_coes_wide_exports.py" in interval_module
    assert "scripts/build_coes_interval_silver.py" in interval_module
    assert "scripts/convert_coes_hydrology_xlsx_to_csv.py" in hydrology_module
    assert "scripts/inventory_coes_hydrology_exports.py" in hydrology_module
    assert "scripts/build_coes_hydrology_daily_long.py" in hydrology_module
    assert "long_form_unique_centrals" not in code
    assert "sha256_local" not in code
    assert "def cached_outputs_are_valid" not in code
    assert "def bronze_cache_is_valid" not in code
    assert "def silver_cache_is_valid" not in code

    assert "fichas técnicas SICOES de centrales" in markdown
    assert "no se muestran ni se publican filas" in markdown.lower()
    assert "RUN_CHARCANI_AUDIT" in code


def test_notebook_02_contains_series_screening_review_and_gold_gate() -> None:
    code = notebook_source(NOTEBOOK_02, "code")
    markdown = notebook_source(NOTEBOOK_02, "markdown")
    for marker in (
        "scripts/analyze_coes_series_readiness.py",
        "scripts/build_coes_series_audit.py",
        "scripts/build_coes_static_temporal_bridge.py",
        "P02_COES_static_target_candidate_panel.csv.gz",
        "static_snapshot_asof_status",
        "scripts/build_coes_gold_daily.py",
        "df_series_screening",
        "df_series_priority",
        "RUN_SERIES_SCREENING",
        "RUN_SERIES_AUDIT",
        "scripts/audit_pisco_arnovic_external_geometry.py",
        "RUN_PISCO_GEOMETRY_AUDIT",
        "df_pisco_external_geometry",
    ):
        assert marker in code
    assert "02b_coes_series_readiness.ipynb" not in markdown
    assert "02c_coes_series_audit_review.ipynb" not in markdown


def test_all_three_notebooks_are_valid_and_python_cells_compile() -> None:
    for path in (NOTEBOOK_01, NOTEBOOK_02, NOTEBOOK_03):
        notebook = nbformat.read(path, as_version=4)
        nbformat.validate(notebook)
        for index, cell in enumerate(notebook.cells):
            if cell.cell_type == "code":
                assert cell.execution_count is None
                assert cell.outputs == []
                compile(cell_text(cell), f"{path}:cell-{index}", "exec")


def test_repository_has_exactly_three_experiment_notebooks() -> None:
    notebook_dir = Path("notebooks")
    actual = {path.name for path in notebook_dir.glob("*.ipynb")}
    expected = {
        NOTEBOOK_01.name,
        NOTEBOOK_02.name,
        NOTEBOOK_03.name,
    }
    assert actual == expected, f"Notebook inventory mismatch: {sorted(actual)}"
    assert all(not path.exists() for path in RETIRED_NOTEBOOKS)

def test_notebook_01_runs_five_partition_identity_audit_without_rebuilding_silver() -> None:
    code = notebook_source(NOTEBOOK_01, "code")
    markdown = notebook_source(NOTEBOOK_01, "markdown")
    assert "PARTITION_AUDIT_COMMAND" in code
    assert "scripts/audit_coes_partition_set.py" in code
    assert '"--skip-build"' in code
    assert "PARTITION_AUDIT_REPORT_PATH" in code
    assert "cinco particiones" in markdown.lower()
    assert "encabezados sean ids físicos" in markdown.lower()


def test_notebook_01_runs_sicoes_point_catalogue_reconciliation() -> None:
    code = notebook_source(NOTEBOOK_01, "code")
    markdown = notebook_source(NOTEBOOK_01, "markdown")
    assert "scripts/audit_coes_sicoes_point_reconciliation.py" in code
    assert "SICOES_POINT_RECONCILIATION_PATH" in code
    assert "sicoes_daily_total_vs_slot_sum.csv" in code
    assert "slot_total_abs_difference_median" in code
    assert "Ptomedicodi" in markdown
    assert "solo priorizan revisión" in markdown
    assert "no validan una serie" in markdown


def test_notebook_01_runs_schema_evolution_audit_from_existing_catalogues() -> None:
    code = notebook_source(NOTEBOOK_01, "code")
    markdown = notebook_source(NOTEBOOK_01, "markdown")
    assert "scripts/audit_coes_schema_evolution.py" in code
    assert "SCHEMA_EVOLUTION_REPORT_PATH" in code
    assert "schema_transition_events.csv" in code
    assert "duplicate_header_positions.csv" in code
    assert "header_encoding_suspects.csv" in code
    assert "candidate_series_partition_presence.csv" in code
    assert "duplicate_header_value_comparison.csv" in code
    assert "duplicate_header_value_difference_samples.csv" in code
    assert "nunca se aplican automáticamente" in markdown.lower()
    assert "no demuestra entrada/salida de servicio" in markdown.lower()


def test_notebook_01_uses_versioned_cli_workflows() -> None:
    code = notebook_source(NOTEBOOK_01, "code")
    interval_module = Path(
        "src/hydropower_forecasting/data/coes_interval_workflow.py"
    ).read_text(encoding="utf-8")
    assert "def run_static_audit_cli(" in code
    assert "scripts/run_coes_interval_workflow.py" in code
    assert "scripts/run_coes_static_ficha_audit.py" in code
    assert "scripts/run_coes_hydrology_ingestion.py" in code
    assert "scripts/build_coes_daily_energy_candidates.py" in code
    assert "sha256_for_cache" not in code
    assert "def bronze_cache_is_valid" not in code
    assert "_bronze_cache_valid" in interval_module




def test_notebook_02_builds_exact_equicodi_point_candidates_without_promoting_identity() -> None:
    code = notebook_source(NOTEBOOK_02, "code")
    markdown = notebook_source(NOTEBOOK_02, "markdown")
    bridge_module = Path(
        "src/hydropower_forecasting/data/coes_measurement_point_bridge.py"
    ).read_text(encoding="utf-8")
    assert "scripts/build_coes_measurement_point_bridge.py" in code
    assert "FORCE_REBUILD_POINT_CATALOG_BRIDGE = False" in code
    assert 'POINT_CATALOG_BRIDGE_RESULT.get("execution_status") in {"BUILT", "REUSED_VALID_CACHE"}' in code
    assert "P02_COES_series_unit_point_candidate_bridge.csv" in code
    assert '"unit_equicodi_candidate"' in code
    assert '"candidate_equicodi_from_unit_bridge"' in code
    assert "EXACT_INTEGER_MATCH" in bridge_module
    assert "measurement_boundary_verified" in bridge_module
    assert "punto de unidad ausente" in markdown.lower()
    assert "punto de central" in markdown.lower()

def test_notebook_02_runs_manual_identity_crosswalk_validation_against_exact_point_bridge() -> None:
    code = notebook_source(NOTEBOOK_02, "code")
    markdown = notebook_source(NOTEBOOK_02, "markdown")
    assert "scripts/validate_coes_meter_identity_crosswalk.py" in code
    assert '"--point-bridge"' in code
    assert "COES_IDENTITY_CROSSWALK_PATH" in code
    assert "COES_IDENTITY_VALIDATION_PATH" in code
    assert '"candidate_series_count"' in code
    assert "IDENTITY_CROSSWALK_VALIDATED" in markdown
    assert "todas las filas `hold`" in markdown.lower()

def test_notebook_02_orchestrates_daily_external_panel_through_cli() -> None:
    code = notebook_source(NOTEBOOK_02, "code")
    markdown = notebook_source(NOTEBOOK_02, "markdown")
    module = Path(
        "src/hydropower_forecasting/data/daily_external_workflow.py"
    ).read_text(encoding="utf-8")
    config = yaml.safe_load(
        Path("configs/daily_external_panel_workflow.yaml").read_text(encoding="utf-8")
    )
    assert "scripts/run_daily_external_panel_workflow.py" in code
    assert "configs/daily_external_panel_workflow.yaml" in code
    assert "FORCE_REBUILD_DAILY_EXTERNAL_WORKFLOW" in code
    assert "_candidate_cache_valid" in module
    assert "source_spatial_ids" in Path(
        "src/hydropower_forecasting/data/daily_external_panel.py"
    ).read_text(encoding="utf-8")
    assert config["daily_external"]["static_files"] == []
    assert config["daily_external"]["observation_files"] == []
    assert config["daily_external"]["forecast_files"] == []
    assert config["optional_stages"]["piscop_v3"]["enabled"] is False
    assert "crosswalk" in markdown.lower() and "evidencia" in markdown.lower()
    assert "disponibilidad" in markdown.lower()


def test_notebook_03_exposes_explicit_training_reuse_and_force_switch() -> None:
    code = notebook_source(NOTEBOOK_03, "code")
    markdown = notebook_source(NOTEBOOK_03, "markdown")
    trainer = Path("scripts/train_coes_daily_tabular.py").read_text(encoding="utf-8")
    assert "FORCE_RETRAIN = False" in code
    assert 'training_command.append("--force")' in code
    assert "REUSED_COMPLETED_RUN" in trainer
    assert "input_fingerprints" in trainer
    assert "find_reusable_completed_run" in trainer
    assert "FORCE_RETRAIN=True" in markdown
    assert "WeightedEnsemble" in markdown
    assert "fine_tuning_eligibility" in markdown or ">100 series" in markdown
    assert "'best_model': manifest.get('best_model')" in code
    assert "'candidate_variants': manifest.get('model_hyperparameter_variant_count')" in code
    assert "'active_candidates': manifest.get('model_hyperparameter_active_variant_count')" in code
    assert "'candidate_filter_status'" in code
    assert "'weighted_ensemble_models'" in code
    assert "'num_val_windows': manifest.get('num_val_windows')" in code



def test_external_registry_has_distinct_stable_product_and_vintage_ids() -> None:
    import yaml

    registry = yaml.safe_load(
        Path("configs/daily_external_sources.yaml").read_text(encoding="utf-8")
    )
    sources = registry["sources"]
    dataset_ids = [item["dataset_id"] for item in sources.values()]
    assert len(dataset_ids) == len(set(dataset_ids))
    assert all(item.get("source_id") for item in sources.values())
    assert all(item.get("spatial_id") and item.get("entity_link_id") for item in sources.values())
    imerg_ids = {
        item["dataset_id"] for item in sources.values()
        if item.get("source_id") == "imerg"
    }
    assert imerg_ids == {
        "gpm_imerg_v07_early",
        "gpm_imerg_v07_late",
        "gpm_imerg_v07_final",
    }
    assert sources["seas5"]["temporal_kind"] == "forecast"
    assert sources["coes_daily_target"]["temporal_kind"] == "target"



def test_notebooks_keep_static_and_time_varying_covariates_separate() -> None:
    import yaml

    registry = yaml.safe_load(
        Path("configs/daily_external_sources.yaml").read_text(encoding="utf-8")
    )
    sources = registry["sources"]
    assert sources["copernicus_dem_basin_morphometry"]["temporal_kind"] == "static"
    assert sources["copernicus_dem_basin_morphometry"]["data_class"] == "static"
    assert sources["ana_snirh"]["temporal_kind"] == "observation"
    assert sources["ana_snirh"]["data_class"] == "time_varying"
    assert sources["seas5"]["temporal_kind"] == "forecast"
    assert sources["coes_daily_target"]["data_class"] == "target_series"
    for entry in sources.values():
        assert entry.get("panel_eligible") is False


def test_daily_external_workflow_keeps_static_observed_and_forecast_inputs_separate() -> None:
    config = yaml.safe_load(
        Path("configs/daily_external_panel_workflow.yaml").read_text(encoding="utf-8")
    )
    module = Path(
        "src/hydropower_forecasting/data/daily_external_workflow.py"
    ).read_text(encoding="utf-8")
    cli = Path("scripts/run_daily_external_panel_workflow.py").read_text(encoding="utf-8")
    assert set(config["daily_external"]) >= {
        "static_files", "observation_files", "forecast_files"
    }
    assert "for path in static_files" in module
    assert "for path in observation_files" in module
    assert "for path in forecast_files" in module
    assert '"--static"' in module
    assert '"--observation"' in module
    assert '"--forecast"' in module
    assert "run_daily_external_workflow" in cli
