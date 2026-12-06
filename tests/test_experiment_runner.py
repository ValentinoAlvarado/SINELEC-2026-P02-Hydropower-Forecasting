from pathlib import Path
import yaml
from hydropower_forecasting.pipeline import run_experiment

def test_experiment_runner_writes_hold_manifest_without_real_data(tmp_path: Path):
    root = tmp_path
    (root / "configs").mkdir()
    (root / "data" / "raw").mkdir(parents=True)
    (root / "data" / "manifests").mkdir(parents=True)
    (root / "outputs" / "runs").mkdir(parents=True)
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
