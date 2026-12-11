"""Orchestrate the daily external-covariate workflow used by P02.

Every transformation remains in its dedicated CLI/module. This module only
coordinates those entry points, enforces prerequisites, reuses hash-verified
candidate panels, and writes a machine-readable run report.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml


class DailyExternalWorkflowError(RuntimeError):
    """Daily external workflow configuration or execution failure."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fingerprint(kind: str, path: Path) -> dict[str, Any]:
    resolved = path.resolve()
    if not resolved.is_file():
        raise FileNotFoundError(resolved)
    return {
        "kind": kind,
        "path": str(resolved),
        "bytes": resolved.stat().st_size,
        "sha256": sha256_file(resolved),
    }


def _load_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _run_json(command: list[str], root: Path, *, accepted_codes: tuple[int, ...] = (0,)) -> dict[str, Any]:
    process = subprocess.run(
        command,
        cwd=root,
        text=True,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    output = process.stdout.strip()
    if process.returncode not in accepted_codes:
        raise DailyExternalWorkflowError(
            f"Command failed ({process.returncode}): {' '.join(command)}\n"
            f"stdout: {output[-3000:]}\nstderr: {process.stderr[-3000:]}"
        )
    try:
        payload = json.loads(output) if output else {}
    except json.JSONDecodeError as exc:
        raise DailyExternalWorkflowError(
            f"Command did not return JSON: {' '.join(command)}\n{output[-2000:]}"
        ) from exc
    if not isinstance(payload, dict):
        raise DailyExternalWorkflowError("Subprocess JSON result must be an object.")
    return payload


def _resolve(root: Path, value: str | Path) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else root / path


def _candidate_cache_valid(
    manifest_path: Path,
    output_path: Path,
    inputs: list[dict[str, Any]],
) -> bool:
    if not manifest_path.is_file() or not output_path.is_file():
        return False
    manifest = _load_json(manifest_path)
    return (
        manifest.get("status") == "CANDIDATE_PANEL_NOT_GOLD"
        and manifest.get("input_files") == inputs
        and output_path.stat().st_size == int(manifest.get("output_bytes", -1))
        and sha256_file(output_path) == manifest.get("output_sha256")
    )


def _geojson_positions(node: Any):
    if isinstance(node, dict):
        if "coordinates" in node:
            yield from _geojson_positions(node["coordinates"])
        elif "geometry" in node:
            yield from _geojson_positions(node["geometry"])
    elif isinstance(node, (list, tuple)):
        if len(node) >= 2 and all(isinstance(value, (int, float)) for value in node[:2]):
            yield float(node[0]), float(node[1])
        else:
            for item in node:
                yield from _geojson_positions(item)


def _era5_bounds_from_aoi(aoi_path: Path) -> tuple[float, float, float, float]:
    document = json.loads(aoi_path.read_text(encoding="utf-8"))
    if document.get("type") == "FeatureCollection":
        features = document.get("features") or []
    elif document.get("type") == "Feature":
        features = [document]
    else:
        raise DailyExternalWorkflowError("ERA5 AOI must be a GeoJSON Feature or FeatureCollection.")
    positions = [
        point
        for feature in features
        for point in _geojson_positions(feature.get("geometry") or {})
    ]
    if not positions:
        raise DailyExternalWorkflowError(f"ERA5 AOI has no polygon coordinates: {aoi_path}")
    west, east = min(x for x, _ in positions), max(x for x, _ in positions)
    south, north = min(y for _, y in positions), max(y for _, y in positions)
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise DailyExternalWorkflowError(
            f"ERA5 AOI bounds are invalid or cross the antimeridian: {(north, west, south, east)}"
        )
    return north, west, south, east


def _run_optional_stages(
    root: Path,
    python: str,
    config: dict[str, Any],
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "institutional_station_silver": [],
        "piscop_v3_acquisition": {"status": "SKIPPED_BY_CONFIGURATION"},
        "era5_land_acquisition": [],
        "gridded_hydromet_silver": [],
    }
    optional = config.get("optional_stages", {})

    station_cfg = optional.get("institutional_stations", {})
    normalized_files = station_cfg.get("normalized_silver_files", [])
    if normalized_files:
        crosswalk = _resolve(root, station_cfg.get(
            "crosswalk", "data/interim/institutional_crosswalk/institutional_crosswalk.csv"
        ))
        if not crosswalk.is_file():
            result["institutional_station_silver"].append({
                "status": "SKIPPED_CROSSWALK_NOT_FOUND",
                "crosswalk": str(crosswalk),
                "training_authorized": False,
            })
        else:
            output_dir = _resolve(root, station_cfg.get(
                "output_dir", "data/interim/external/silver/institutional_stations"
            ))
            for value in normalized_files:
                source = _resolve(root, value)
                if not source.is_file():
                    result["institutional_station_silver"].append({
                        "status": "SKIPPED_NORMALIZED_SILVER_NOT_FOUND",
                        "input": str(source),
                    })
                    continue
                report = _run_json([
                    python, "scripts/build_institutional_station_panel_silver.py",
                    "--normalized-silver", str(source),
                    "--crosswalk", str(crosswalk),
                    "--output-dir", str(output_dir),
                ], root, accepted_codes=(0, 2))
                result["institutional_station_silver"].append(report)
                if report.get("status") == "BUILT_CANDIDATE_SILVER" and report.get("rows_standardized", 0) > 0:
                    outputs = report.get("outputs") or {}
                    standardized = (outputs.get("standardized_silver") or {}).get("path")
                    if standardized:
                        config.setdefault("daily_external", {}).setdefault(
                            "observation_files", []
                        ).append(str(standardized))

    pisco_cfg = optional.get("piscop_v3", {})
    if pisco_cfg.get("enabled") is True:
        raw_dir = _resolve(root, pisco_cfg.get("raw_dir", "data/raw/pisco"))
        manifest_dir = _resolve(root, pisco_cfg.get("manifest_dir", "data/manifests/pisco"))
        result["piscop_v3_acquisition"] = _run_json([
            python, "scripts/acquire_piscop_v3.py",
            "--raw-dir", str(raw_dir),
            "--manifest-dir", str(manifest_dir),
        ], root, accepted_codes=(0, 2))

    era5_cfg = optional.get("era5_land", {})
    raw_dir = _resolve(root, era5_cfg.get("raw_dir", "data/raw/era5_land"))
    manifest_dir = _resolve(root, era5_cfg.get("manifest_dir", "data/manifests/era5_land"))
    for request in era5_cfg.get("requests", []):
        if "aoi" in request:
            bounds = _era5_bounds_from_aoi(_resolve(root, request["aoi"]))
        else:
            bounds = (
                float(request["north"]), float(request["west"]),
                float(request["south"]), float(request["east"]),
            )
        north, west, south, east = bounds
        report = _run_json([
            python, "scripts/acquire_era5_land.py",
            "--date-from", str(request["date_from"]),
            "--date-to", str(request["date_to"]),
            "--north", str(north), "--west", str(west),
            "--south", str(south), "--east", str(east),
            "--raw-dir", str(raw_dir),
            "--manifest-dir", str(manifest_dir),
        ], root, accepted_codes=(0, 2))
        result["era5_land_acquisition"].append(report)

    for request in optional.get("gridded_hydromet_silver", []):
        command = [
            python, "scripts/build_gridded_hydromet_silver.py",
            "--source-type", str(request["source_type"]),
            "--aoi", str(_resolve(root, request["aoi"])),
            "--variable", str(request["variable"]),
            "--temporal-mode", str(request["temporal_mode"]),
        ]
        for value in request.get("manifest_paths", []):
            command.extend(["--manifest", str(_resolve(root, value))])
        for value in request.get("manifest_dirs", []):
            command.extend(["--manifest-dir", str(_resolve(root, value))])
        if request.get("output_dir"):
            command.extend(["--output-dir", str(_resolve(root, request["output_dir"]))])
        if request.get("minimum_spatial_coverage") is not None:
            command.extend(["--minimum-spatial-coverage", str(request["minimum_spatial_coverage"])])
        report = _run_json(command, root, accepted_codes=(0, 2))
        result["gridded_hydromet_silver"].append(report)
    return result


def run_daily_external_workflow(
    root: str | Path,
    config_path: str | Path,
    *,
    python_executable: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    root = Path(root).resolve()
    config_path = _resolve(root, config_path).resolve()
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    if not isinstance(config, dict):
        raise DailyExternalWorkflowError("Workflow YAML must be a mapping.")
    python = python_executable or sys.executable
    target_cfg = config.get("target", {})
    daily_cfg = config.get("daily_external", {})
    paths_cfg = config.get("paths", {})

    # The optional processing stages are code-only; they are disabled unless
    # explicitly configured. Their resulting Silver files are added to the
    # corresponding input lists only after their own CLI reports success.
    optional_results = _run_optional_stages(root, python, config)

    base_gold = _resolve(root, target_cfg.get(
        "gold_csv", "data/processed/coes_gold_daily/gold_daily_generation.csv"
    ))
    base_status_path = _resolve(root, target_cfg.get(
        "status_json", "outputs/coes_gold_daily/build_status.json"
    ))
    registry_path = _resolve(root, daily_cfg.get(
        "registry", "configs/daily_external_sources.yaml"
    ))
    output_root = _resolve(root, paths_cfg.get("output_root", "data/interim/multisource"))
    origin_target_path = _resolve(root, paths_cfg.get(
        "origin_targets", "data/interim/multisource/daily_forecast_origin_targets.csv"
    ))
    panel_path = _resolve(root, paths_cfg.get(
        "candidate_panel", "data/interim/multisource/daily_external_candidate_panel.csv"
    ))
    panel_manifest_path = panel_path.with_suffix(panel_path.suffix + ".manifest.json")
    gold_panel_path = _resolve(root, paths_cfg.get(
        "gold_feature_panel", "data/processed/coes_gold_daily/gold_daily_forecasting_panel.csv"
    ))
    gold_status_path = _resolve(root, paths_cfg.get(
        "gold_feature_status", "outputs/coes_gold_daily/forecasting_panel_status.json"
    ))

    base_status = _load_json(base_status_path)
    origin_result: dict[str, Any] = {"status": "SKIPPED_BASE_GOLD_NOT_READY"}
    if (
        base_status.get("status") == "BUILT"
        and base_status.get("training_authorized") is True
        and base_gold.is_file()
    ):
        command = [
            python, "scripts/build_daily_forecast_origin_targets.py",
            "--gold", str(base_gold.relative_to(root)),
            "--output", str(origin_target_path.relative_to(root)),
            "--horizons", ",".join(map(str, target_cfg.get("horizons_days", [1, 3, 7, 14]))),
            "--timezone", str(target_cfg.get("timezone", "America/Lima")),
        ]
        if force or target_cfg.get("force_rebuild", False):
            command.append("--force")
        origin_result = _run_json(command, root)
    else:
        origin_result["base_gold_status"] = base_status.get("status", "MISSING")

    static_files = [_resolve(root, item) for item in daily_cfg.get("static_files", [])]
    observation_files = [_resolve(root, item) for item in daily_cfg.get("observation_files", [])]
    forecast_files = [_resolve(root, item) for item in daily_cfg.get("forecast_files", [])]
    entity_col = str(daily_cfg.get("target_entity_column", "canonical_unit_id"))
    date_col = str(daily_cfg.get("target_date_column", "target_date"))
    value_col = str(daily_cfg.get("target_value_column", "generation_energy_mwh"))
    target_required = set(target_cfg.get("required_entity_columns", ["canonical_unit_id", "canonical_plant_id"]))
    target_required.update({entity_col, date_col, value_col, "forecast_origin"})

    external: dict[str, Any] = {"status": "SKIPPED"}
    if origin_result.get("execution_status") not in {"BUILT", "REUSED_VALID_CACHE"}:
        external = {
            "status": "SKIPPED_BASE_GOLD_NOT_READY",
            "base_gold_status": base_status.get("status", "MISSING"),
        }
    else:
        all_paths = [origin_target_path, registry_path, *static_files, *observation_files, *forecast_files]
        missing = [str(path) for path in all_paths if not path.is_file()]
        if missing:
            external = {"status": "SKIPPED_INPUTS_NOT_AVAILABLE", "missing_paths": missing}
        elif not static_files and not observation_files and not forecast_files:
            external = {"status": "SKIPPED_EXTERNAL_RECORDS_NOT_CONFIGURED"}
        else:
            registry_doc = yaml.safe_load(registry_path.read_text(encoding="utf-8")) or {}
            sources = registry_doc.get("sources") or {}
            registry = {str(v.get("dataset_id")): {"registry_key": k, **v} for k, v in sources.items()}
            configured_ids: dict[str, set[str]] = {"static": set(), "observation": set(), "forecast": set()}
            for kind, files in (
                ("static", static_files), ("observation", observation_files), ("forecast", forecast_files)
            ):
                for file_path in files:
                    columns = __import__("pandas").read_csv(file_path, usecols=["dataset_id", "entity_key"])
                    configured_ids[kind].update(columns["dataset_id"].dropna().astype(str).unique())
                    unknown_ids = set(columns["dataset_id"].dropna().astype(str)) - set(registry)
                    if unknown_ids:
                        raise DailyExternalWorkflowError(f"Datasets absent from registry: {sorted(unknown_ids)}")
            unknown = sorted(set.union(*configured_ids.values()) - set(registry)) if any(configured_ids.values()) else []
            wrong_kind = sorted(
                dataset_id
                for kind, dataset_ids in configured_ids.items()
                for dataset_id in dataset_ids
                if str(registry[dataset_id].get("temporal_kind")) != kind
            )
            uncleared = sorted(
                dataset_id for dataset_id in set.union(*configured_ids.values())
                if registry[dataset_id].get("panel_eligible") is not True
            ) if any(configured_ids.values()) else []
            required_entity_cols = sorted({
                str(registry[dataset_id]["entity_link_id"])
                for dataset_id in set.union(*configured_ids.values())
            }) if any(configured_ids.values()) else []
            import pandas as pd
            target_columns = set(pd.read_csv(origin_target_path, nrows=0).columns)
            missing_target_columns = sorted(target_required | set(required_entity_cols) - target_columns)
            if wrong_kind or uncleared or unknown or missing_target_columns:
                external = {
                    "status": "BLOCKED_DATASET_REGISTRY_OR_READINESS",
                    "unknown_dataset_ids": unknown,
                    "wrong_kind_dataset_ids": wrong_kind,
                    "not_cleared_dataset_ids": uncleared,
                    "missing_target_columns": missing_target_columns,
                }
            else:
                inputs = [
                    fingerprint("target", origin_target_path),
                    *[fingerprint("static", path) for path in static_files],
                    *[fingerprint("observation", path) for path in observation_files],
                    *[fingerprint("forecast", path) for path in forecast_files],
                    fingerprint("registry", registry_path),
                    fingerprint("builder_module", root / "src/hydropower_forecasting/data/daily_external_panel.py"),
                    fingerprint("builder_cli", root / "scripts/build_daily_external_candidate_panel.py"),
                ]
                if not force and _candidate_cache_valid(panel_manifest_path, panel_path, inputs):
                    external = {**_load_json(panel_manifest_path), "execution_status": "REUSED_VALID_CACHE"}
                else:
                    command = [
                        python, "scripts/build_daily_external_candidate_panel.py",
                        "--target", str(origin_target_path.relative_to(root)),
                        "--registry", str(registry_path.relative_to(root)),
                        "--target-entity-column", entity_col,
                        "--target-date-column", date_col,
                        "--target-value-column", value_col,
                        "--output", str(panel_path.relative_to(root)),
                    ]
                    for path in static_files:
                        command.extend(["--static", str(path.relative_to(root))])
                    for path in observation_files:
                        command.extend(["--observation", str(path.relative_to(root))])
                    for path in forecast_files:
                        command.extend(["--forecast", str(path.relative_to(root))])
                    external = _run_json(command, root)
                    external["execution_status"] = "BUILT"

    promotion: dict[str, Any] = {"status": "SKIPPED"}
    if (
        external.get("execution_status") in {"BUILT", "REUSED_VALID_CACHE"}
        and panel_path.is_file() and panel_manifest_path.is_file()
        and base_status.get("status") == "BUILT"
    ):
        command = [
            python, "scripts/promote_daily_external_panel_to_gold.py",
            "--base-gold", str(base_gold.relative_to(root)),
            "--base-gold-status", str(base_status_path.relative_to(root)),
            "--origin-targets", str(origin_target_path.relative_to(root)),
            "--candidate-panel", str(panel_path.relative_to(root)),
            "--registry", str(registry_path.relative_to(root)),
            "--output", str(gold_panel_path.relative_to(root)),
            "--status", str(gold_status_path.relative_to(root)),
        ]
        promotion = _run_json(command, root, accepted_codes=(0, 2))
        promotion["execution_status"] = promotion.get("execution_status", promotion.get("status"))
    else:
        promotion = {
            "status": "SKIPPED_BASE_GOLD_NOT_READY",
            "base_gold_status": base_status.get("status", "MISSING"),
        }

    report = {
        "workflow_version": "1.0.0",
        "status": (
            "COMPLETED" if promotion.get("execution_status") in {"BUILT", "REUSED_VALID_CACHE"}
            else "HOLD"
        ),
        "base_gold_status": base_status.get("status", "MISSING"),
        "forecast_origin_targets": origin_result,
        "optional_processing": optional_results,
        "daily_external_candidate": external,
        "gold_feature_panel": promotion,
        "paths": {
            "base_gold": str(base_gold),
            "origin_targets": str(origin_target_path),
            "candidate_panel": str(panel_path),
            "gold_feature_panel": str(gold_panel_path),
        },
        "gold_authorized": bool(external.get("gold_authorized", False)),
        "training_authorized": False,
        "raw_inputs_modified": False,
    }
    report_path = _resolve(root, paths_cfg.get(
        "workflow_report", "outputs/daily_external_panel_workflow/workflow_report.json"
    ))
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    report["report_path"] = str(report_path)
    return report
