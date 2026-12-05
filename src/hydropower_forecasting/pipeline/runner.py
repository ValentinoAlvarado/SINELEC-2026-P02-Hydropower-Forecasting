from __future__ import annotations
from pathlib import Path
import pandas as pd
import yaml
from hydropower_forecasting.validation.temporal import validate_observations

def run_pipeline(config_path: str | Path) -> dict:
    config_path = Path(config_path)
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    raw_dir = (config_path.parent.parent / config["data"]["raw_dir"]).resolve()
    files = sorted(raw_dir.glob("*.csv")) if raw_dir.exists() else []
    if not files:
        return {"status": "HOLD", "reason": "no_real_data_files", "raw_files": 0}
    frames = [pd.read_csv(path) for path in files]
    data = pd.concat(frames, ignore_index=True)
    errors = validate_observations(data)
    if errors:
        return {"status": "FAIL", "errors": errors, "rows": len(data)}
    return {"status": "PASS", "rows": len(data), "entities": int(data.entity_id.nunique())}
