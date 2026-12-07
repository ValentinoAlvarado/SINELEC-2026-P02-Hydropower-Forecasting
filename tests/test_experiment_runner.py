import json
from pathlib import Path

import pandas as pd
import yaml

from hydropower_forecasting.pipeline import run_experiment


def test_experiment_runner_writes_hold_manifest_without_real_data(tmp_path: Path):
    root = tmp_path
    (root / "configs").mkdir()
    (root / "data" / "raw").mkdir(parents=True)
    (root / "data" / "manifests").mkdir(parents=True)
    (root / "outputs" / "runs").mkdir(parents=True)
    external_manifest = root / "data" / "manifests" / "external" / "source.json"
    external_manifest.parent.mkdir(parents=True)
    external_manifest.write_text(
        json.dumps({"source_id": "OSINERGMIN-TEST", "sha256": "fixture"}),
        encoding="utf-8",
    )
    config = {
        "project": {"id": "SINELEC-2026-P02", "random_seed": 7},
        "data": {"raw_dir": "data/raw", "manifests_dir": "data/manifests"},
        "execution": {"runs_dir": "outputs/runs"},
    }
    config_path = root / "configs" / "experiment.yaml"
    plants_path = root / "configs" / "plants.yaml"
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    plants_path.write_text(yaml.safe_dump({"plants": []}), encoding="utf-8")
    result = run_experiment(config_path, plants_path)
    assert result["status"] == "HOLD"
    assert result["reason"] == "no_real_data_files"
    assert Path(result["manifest_path"]).is_file()
    manifest = json.loads(Path(result["manifest_path"]).read_text(encoding="utf-8"))
    assert manifest["source_manifests"] == [
        {"source_id": "OSINERGMIN-TEST", "sha256": "fixture"}
    ]


def test_experiment_runner_rejects_incomplete_plant_evidence(tmp_path: Path):
    root = tmp_path
    (root / "configs").mkdir()
    (root / "data" / "raw").mkdir(parents=True)
    (root / "data" / "manifests").mkdir(parents=True)
    config = {
        "project": {
            "id": "SINELEC-2026-P02",
            "random_seed": 7,
            "target_variable": "generation_energy_mwh",
            "target_unit": "MWh",
        },
        "data": {"raw_dir": "data/raw", "manifests_dir": "data/manifests"},
        "execution": {"runs_dir": "outputs/runs"},
    }
    config_path = root / "configs" / "experiment.yaml"
    plants_path = root / "configs" / "plants.yaml"
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    plants_path.write_text(
        yaml.safe_dump({"plants": [{"entity_id": "P1", "evidence_status": "PASS"}]}),
        encoding="utf-8",
    )
    pd.DataFrame(
        [
            {
                "entity_id": "P1",
                "variable": "generation_energy_mwh",
                "value": 1.0,
                "unit": "MWh",
                "observed_at": "2026-01-01T00:00:00Z",
                "available_at": "2026-01-01T01:00:00Z",
                "source_id": "COES-EXPORT-1",
            }
        ]
    ).to_csv(root / "data" / "raw" / "observations.csv", index=False)
    result = run_experiment(config_path, plants_path)
    assert result["status"] == "HOLD"
    assert result["reason"] == "no_complete_evidence_approved_plants"
