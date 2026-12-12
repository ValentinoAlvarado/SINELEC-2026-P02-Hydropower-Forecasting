"""Promote an origin-aware external candidate panel to the Gold forecast-feature view.

The daily target fact remains separate (one row per unit-day). This view has
multiple rows per unit/day when forecast origins or horizons differ. Promotion
requires a BUILT official Gold target, an intact candidate manifest, cleared
source datasets, and exact label agreement with the target fact table.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
from typing import Any

import pandas as pd
import yaml


class GoldForecastPanelPromotionError(ValueError):
    """Candidate external panel does not satisfy the Gold promotion contract."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _fingerprint(path: Path) -> dict[str, Any]:
    return {
        "path": str(path.resolve()),
        "bytes": path.stat().st_size,
        "sha256": sha256_file(path),
    }


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise GoldForecastPanelPromotionError(f"Expected JSON object in {path}.")
    return payload


def _load_registry(path: Path) -> dict[str, dict[str, Any]]:
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("sources"), dict):
        raise GoldForecastPanelPromotionError("Registry must contain a sources mapping.")
    registry = {}
    for source_key, entry in payload["sources"].items():
        dataset_id = str(entry.get("dataset_id") or "")
        if not dataset_id or dataset_id in registry:
            raise GoldForecastPanelPromotionError(f"Invalid/duplicate dataset_id in registry: {source_key}")
        registry[dataset_id] = {"registry_key": source_key, **entry}
    return registry


def _assert_inputs_intact(candidate_manifest: dict[str, Any]) -> None:
    records = candidate_manifest.get("input_files") or []
    if not records:
        raise GoldForecastPanelPromotionError("Candidate manifest has no input-file provenance.")
    for record in records:
        path = Path(str(record.get("path", "")))
        if not path.is_file():
            raise GoldForecastPanelPromotionError(f"Candidate input file is missing: {path}")
        if (
            path.stat().st_size != int(record.get("bytes", -1))
            or sha256_file(path) != record.get("sha256")
        ):
            raise GoldForecastPanelPromotionError(f"Candidate input hash/size changed: {path}")


def promote_daily_external_panel(
    *,
    base_gold_path: str | Path,
    base_gold_status_path: str | Path,
    origin_targets_path: str | Path,
    candidate_panel_path: str | Path,
    registry_path: str | Path,
    output_path: str | Path,
    status_path: str | Path,
) -> dict[str, Any]:
    base_gold_path = Path(base_gold_path).resolve()
    base_gold_status_path = Path(base_gold_status_path).resolve()
    origin_targets_path = Path(origin_targets_path).resolve()
    candidate_panel_path = Path(candidate_panel_path).resolve()
    registry_path = Path(registry_path).resolve()
    output_path = Path(output_path).resolve()
    status_path = Path(status_path).resolve()
    candidate_manifest_path = candidate_panel_path.with_suffix(
        candidate_panel_path.suffix + ".manifest.json"
    )

    inputs = {
        "base_gold": _fingerprint(base_gold_path),
        "base_gold_status": _fingerprint(base_gold_status_path),
        "origin_targets": _fingerprint(origin_targets_path),
        "candidate_panel": _fingerprint(candidate_panel_path),
        "candidate_manifest": _fingerprint(candidate_manifest_path),
        "registry": _fingerprint(registry_path),
    }
    if status_path.is_file() and output_path.is_file():
        try:
            previous = _read_json(status_path)
            if (
                previous.get("status") == "GOLD_FEATURE_PANEL_BUILT_REVIEW_REQUIRED"
                and previous.get("promotion_contract_version") == 1
                and previous.get("input_files") == inputs
                and output_path.stat().st_size == int(previous.get("output_bytes", -1))
                and sha256_file(output_path) == previous.get("output_sha256")
            ):
                return {**previous, "execution_status": "REUSED_VALID_CACHE"}
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            pass

    base_status = _read_json(base_gold_status_path)
    if base_status.get("status") != "BUILT" or base_status.get("training_authorized") is not True:
        raise GoldForecastPanelPromotionError(
            "Base daily COES Gold is not BUILT/training-authorized. Forecast feature Gold stays HOLD."
        )
    candidate_manifest = _read_json(candidate_manifest_path)
    if candidate_manifest.get("status") != "CANDIDATE_PANEL_NOT_GOLD":
        raise GoldForecastPanelPromotionError("Input candidate panel is not in candidate state.")
    if candidate_manifest.get("gold_authorized") is not False:
        raise GoldForecastPanelPromotionError("Candidate manifest must retain gold_authorized=false.")
    if sha256_file(candidate_panel_path) != candidate_manifest.get("output_sha256"):
        raise GoldForecastPanelPromotionError("Candidate panel SHA-256 differs from its manifest.")
    if candidate_panel_path.stat().st_size != int(candidate_manifest.get("output_bytes", -1)):
        raise GoldForecastPanelPromotionError("Candidate panel byte size differs from its manifest.")
    _assert_inputs_intact(candidate_manifest)

    registry = _load_registry(registry_path)
    attached = candidate_manifest.get("attached_sources") or []
    if not attached:
        raise GoldForecastPanelPromotionError(
            "No external dataset/variable was attached; refusing to label a target-only table as multisource Gold."
        )
    dataset_ids = sorted({str(item["dataset_id"]) for item in attached})
    unknown = sorted(set(dataset_ids) - set(registry))
    if unknown:
        raise GoldForecastPanelPromotionError(f"Attached dataset IDs are absent from registry: {unknown}")
    uncleared = sorted(
        dataset_id for dataset_id in dataset_ids
        if registry[dataset_id].get("panel_eligible") is not True
    )
    if uncleared:
        raise GoldForecastPanelPromotionError(
            f"Attached datasets are not explicitly cleared for Gold: {uncleared}"
        )

    gold = pd.read_csv(base_gold_path, low_memory=False, dtype={
        "canonical_unit_id": "string", "canonical_plant_id": "string"
    })
    origins = pd.read_csv(origin_targets_path, low_memory=False, dtype={
        "canonical_unit_id": "string", "canonical_plant_id": "string"
    })
    panel = pd.read_csv(candidate_panel_path, low_memory=False, dtype={
        "canonical_unit_id": "string", "canonical_plant_id": "string"
    })
    required_gold = {
        "canonical_unit_id", "canonical_plant_id", "date", "generation_energy_mwh",
        "energy_unit", "quality_flag", "target_source", "available_at",
    }
    missing_gold = sorted(required_gold - set(gold.columns))
    if missing_gold:
        raise GoldForecastPanelPromotionError(f"Base Gold misses required columns: {missing_gold}")
    required_panel = {
        "canonical_unit_id", "canonical_plant_id", "target_date", "forecast_origin",
        "horizon_days", "generation_energy_mwh", "target_available_at",
        "energy_unit", "quality_flag", "target_source",
    }
    missing_panel = sorted(required_panel - set(panel.columns))
    if missing_panel:
        raise GoldForecastPanelPromotionError(f"Candidate panel misses required columns: {missing_panel}")
    if panel.empty or origins.empty or gold.empty:
        raise GoldForecastPanelPromotionError("Base Gold, origin targets and candidate panel must be non-empty.")
    if not gold["quality_flag"].astype(str).str.upper().eq("VERIFIED").all():
        raise GoldForecastPanelPromotionError("Base Gold contains non-VERIFIED target rows.")
    if not panel["quality_flag"].astype(str).str.upper().eq("VERIFIED").all():
        raise GoldForecastPanelPromotionError("Candidate panel contains non-VERIFIED target rows.")
    if not panel["target_source"].astype(str).eq("COES_OFFICIAL_DAILY_ENERGY").all():
        raise GoldForecastPanelPromotionError("Candidate panel target source is not official daily COES energy.")
    if not panel["energy_unit"].astype(str).str.upper().eq("MWH/DAY").all():
        raise GoldForecastPanelPromotionError("Candidate panel target unit must be MWh/day.")

    gold["date"] = pd.to_datetime(gold["date"], errors="raise").dt.date
    panel["target_date"] = pd.to_datetime(panel["target_date"], errors="raise").dt.date
    origins["target_date"] = pd.to_datetime(origins["target_date"], errors="raise").dt.date
    panel["forecast_origin"] = pd.to_datetime(panel["forecast_origin"], utc=True, errors="raise")
    panel["target_available_at"] = pd.to_datetime(panel["target_available_at"], utc=True, errors="raise")
    gold["generation_energy_mwh"] = pd.to_numeric(gold["generation_energy_mwh"], errors="raise")
    panel["generation_energy_mwh"] = pd.to_numeric(panel["generation_energy_mwh"], errors="raise")

    if gold.duplicated(["canonical_unit_id", "date"]).any():
        raise GoldForecastPanelPromotionError("Base Gold must be unique by canonical_unit_id × date.")
    panel_key = ["canonical_unit_id", "target_date", "forecast_origin", "horizon_days"]
    if panel.duplicated(panel_key).any():
        raise GoldForecastPanelPromotionError("Candidate panel contains duplicate unit/date/origin/horizon keys.")

    gold_labels = gold[[
        "canonical_unit_id", "date", "generation_energy_mwh", "canonical_plant_id"
    ]].rename(columns={"date": "target_date", "generation_energy_mwh": "_gold_label",
                       "canonical_plant_id": "_gold_plant_id"})
    check = panel.merge(
        gold_labels,
        on=["canonical_unit_id", "target_date"],
        how="left",
        validate="many_to_one",
    )
    if check["_gold_label"].isna().any():
        raise GoldForecastPanelPromotionError("Candidate panel contains labels absent from the base Gold target.")
    if not check["generation_energy_mwh"].sub(check["_gold_label"]).abs().le(1e-9).all():
        raise GoldForecastPanelPromotionError("Candidate panel target values differ from verified base Gold.")
    if not check["canonical_plant_id"].astype(str).eq(check["_gold_plant_id"].astype(str)).all():
        raise GoldForecastPanelPromotionError("Candidate panel canonical_plant_id differs from base Gold.")

    origin_key = ["canonical_unit_id", "target_date", "forecast_origin", "horizon_days"]
    origin_lookup = origins.copy()
    origin_lookup["forecast_origin"] = pd.to_datetime(origin_lookup["forecast_origin"], utc=True, errors="raise")
    if origin_lookup.duplicated(origin_key).any():
        raise GoldForecastPanelPromotionError("Forecast-origin target source contains duplicate keys.")
    candidate_keys = panel[origin_key].sort_values(origin_key).reset_index(drop=True)
    origin_keys = origin_lookup[origin_key].sort_values(origin_key).reset_index(drop=True)
    if not candidate_keys.equals(origin_keys):
        raise GoldForecastPanelPromotionError(
            "Candidate panel row keys differ from the cached forecast-origin target table."
        )
    if (panel["target_available_at"] <= panel["forecast_origin"]).any():
        raise GoldForecastPanelPromotionError("Candidate target label was available at/before forecast origin.")
    origin_local_date = panel["forecast_origin"].dt.tz_convert("America/Lima").dt.date
    if (origin_local_date >= panel["target_date"]).any():
        raise GoldForecastPanelPromotionError("Forecast origin does not precede target date in America/Lima.")

    feature_columns = []
    for item in attached:
        dataset_id = str(item["dataset_id"])
        variable = str(item["variable"])
        unit = str(item["unit"])
        slug = lambda value: re.sub(r"[^a-zA-Z0-9]+", "_", value).strip("_").lower()
        prefix = f"{slug(dataset_id)}__{slug(variable)}__{slug(unit)}"
        feature = f"{prefix}__forecast" if item["kind"] == "forecast" else prefix
        if feature not in panel.columns:
            raise GoldForecastPanelPromotionError(
                f"Declared attached feature column not found: {feature}"
            )
        if panel[feature].notna().sum() == 0:
            raise GoldForecastPanelPromotionError(
                f"Attached dataset feature has no matched values: {feature}"
            )
        feature_columns.append(feature)

    coverage = {
        feature: {
            "nonmissing": int(panel[feature].notna().sum()),
            "rows": int(len(panel)),
            "coverage_fraction": float(panel[feature].notna().mean()),
        }
        for feature in sorted(set(feature_columns))
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    panel["gold_feature_panel_status"] = "PROMOTED_GOLD_FEATURE_PANEL"
    panel.to_csv(output_path, index=False)
    report = {
        "dataset_id": "P02_COES_GOLD_DAILY_FORECASTING_PANEL",
        "promotion_contract_version": 1,
        "status": "GOLD_FEATURE_PANEL_BUILT_REVIEW_REQUIRED",
        "rows": int(len(panel)),
        "unit_count": int(panel["canonical_unit_id"].nunique()),
        "target_count": int(panel[["canonical_unit_id", "target_date"]].drop_duplicates().shape[0]),
        "forecast_origin_count": int(panel["forecast_origin"].nunique()),
        "horizon_counts": {
            str(key): int(value)
            for key, value in panel["horizon_days"].value_counts().sort_index().items()
        },
        "dataset_ids": dataset_ids,
        "model_feature_columns": sorted(set(feature_columns)),
        "feature_coverage": coverage,
        "input_files": inputs,
        "output": str(output_path),
        "output_bytes": output_path.stat().st_size,
        "output_sha256": sha256_file(output_path),
        "training_authorized": False,
        "training_blocker": "Training requires independent review of feature coverage, variable semantics, vintages and temporal availability.",
    }
    status_path.parent.mkdir(parents=True, exist_ok=True)
    status_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-gold", default="data/processed/coes_gold_daily/gold_daily_generation.csv")
    parser.add_argument("--base-gold-status", default="outputs/coes_gold_daily/build_status.json")
    parser.add_argument("--origin-targets", default="data/interim/multisource/daily_forecast_origin_targets.csv")
    parser.add_argument("--candidate-panel", default="data/interim/multisource/daily_external_candidate_panel.csv")
    parser.add_argument("--registry", default="configs/daily_external_sources.yaml")
    parser.add_argument("--output", default="data/processed/coes_gold_daily/gold_daily_forecasting_panel.csv")
    parser.add_argument("--status", default="outputs/coes_gold_daily/forecasting_panel_status.json")
    args = parser.parse_args()
    try:
        report = promote_daily_external_panel(
            base_gold_path=args.base_gold,
            base_gold_status_path=args.base_gold_status,
            origin_targets_path=args.origin_targets,
            candidate_panel_path=args.candidate_panel,
            registry_path=args.registry,
            output_path=args.output,
            status_path=args.status,
        )
    except (OSError, ValueError, KeyError, TypeError) as exc:
        report = {
            "dataset_id": "P02_COES_GOLD_DAILY_FORECASTING_PANEL",
            "status": "HOLD",
            "reason": str(exc),
            "training_authorized": False,
        }
        status_path = Path(args.status)
        status_path.parent.mkdir(parents=True, exist_ok=True)
        status_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8"
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
