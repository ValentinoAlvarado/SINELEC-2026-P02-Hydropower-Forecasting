from pathlib import Path

import yaml

from hydropower_forecasting.pipeline import run_pipeline


def test_pipeline_returns_hold_and_writes_manifest_when_data_missing(tmp_path: Path):
    root = tmp_path
    (root / "configs").mkdir()
    (root / "data" / "raw").mkdir(parents=True)
    config = {
        "data": {"raw_dir": "data/raw"},
        "execution": {"runs_dir": "outputs/runs"},
    }
    config_path = root / "configs" / "experiment.yaml"
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")

    result = run_pipeline(config_path)

    assert result["status"] == "HOLD"
    assert result["reason"] == "no_real_data_files"
    assert Path(result["manifest_path"]).is_file()
