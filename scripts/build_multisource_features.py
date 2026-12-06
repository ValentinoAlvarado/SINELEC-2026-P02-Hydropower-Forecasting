"""Attach lower-frequency covariates without temporal leakage.

Each covariate CSV must contain entity_id, available_at and one or more numeric
feature columns. Values are joined backward as-of to forecast_origin; future or
stale observations are never forward-filled.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]


def attach_covariates(target: pd.DataFrame, covariates: dict[str, pd.DataFrame],
                      max_age: dict[str, str]) -> pd.DataFrame:
    required_target = {"entity_id", "observed_at"}
    if not required_target.issubset(target.columns):
        raise ValueError(f"Target missing columns: {sorted(required_target - set(target.columns))}")
    result = target.copy()
    result["observed_at"] = pd.to_datetime(result["observed_at"], utc=True, errors="raise")
    result["forecast_origin"] = result["observed_at"] - pd.Timedelta(minutes=15)
    result = result.sort_values(["forecast_origin", "entity_id"]).reset_index(drop=True)
    for source_id, source in covariates.items():
        frame = source.copy()
        required = {"entity_id", "available_at"}
        if not required.issubset(frame.columns):
            raise ValueError(f"{source_id}: missing {sorted(required - set(frame.columns))}")
        frame["available_at"] = pd.to_datetime(frame["available_at"], utc=True, errors="raise")
        features = [c for c in frame.columns if c not in required | {"source_id"}]
        if not features:
            raise ValueError(f"{source_id}: no covariate columns found")
        if frame.duplicated(["entity_id", "available_at"]).any():
            raise ValueError(f"{source_id}: duplicate entity/available_at records")
        if any(not pd.api.types.is_numeric_dtype(frame[c]) for c in features):
            raise ValueError(f"{source_id}: covariate values must be numeric")
        left_parts = []
        for entity_id, left in result.groupby("entity_id", sort=False):
            right = frame.loc[frame["entity_id"].astype(str).eq(str(entity_id))].copy()
            if right.empty:
                left_parts.append(left)
                continue
            left = left.sort_values("forecast_origin")
            right = right.sort_values("available_at")
            joined = pd.merge_asof(
                left, right.drop(columns=["entity_id"]),
                left_on="forecast_origin", right_on="available_at",
                direction="backward", tolerance=pd.Timedelta(max_age[source_id]),
            )
            joined = joined.drop(columns=["available_at"])
            left_parts.append(joined)
        result = pd.concat(left_parts, ignore_index=True).sort_values(
            ["forecast_origin", "entity_id"]
        ).reset_index(drop=True)
        result = result.rename(columns={c: f"{source_id}__{c}" for c in features})
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="configs/multisource_feature_store.yaml")
    args = parser.parse_args()
    config = yaml.safe_load((ROOT / args.config).read_text(encoding="utf-8"))
    target_path = ROOT / config["target_dataset"]
    target = pd.read_csv(target_path)
    sources = {}
    ages = {}
    for item in config["covariate_files"]:
        path = ROOT / item["path"]
        if path.is_file():
            sources[item["source_id"]] = pd.read_csv(path)
            ages[item["source_id"]] = item["max_age"]
        elif item.get("required", False):
            raise FileNotFoundError(f"Required covariate file missing: {path}")
    if not sources:
        raise ValueError("No covariate CSVs found; refusing to build a falsely multisource dataset.")
    output = attach_covariates(target, sources, ages)
    destination = ROOT / config["output"]
    destination.parent.mkdir(parents=True, exist_ok=True)
    output.to_csv(destination, index=False)
    report = {
        "status": "BUILT_WITH_EXPLICIT_MISSINGNESS",
        "rows": len(output),
        "target": config["target"],
        "covariate_sources_attached": list(sources),
        "null_fraction_by_feature": output.isna().mean().to_dict(),
        "future_covariate_leakage": False,
        "alignment": "backward_asof on available_at <= forecast_origin",
        "output": str(destination.relative_to(ROOT)),
    }
    (destination.parent / "multisource_feature_manifest.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
