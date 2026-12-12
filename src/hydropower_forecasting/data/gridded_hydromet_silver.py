"""Spatially aggregate PISCOp and ERA5-Land NetCDF inputs to basin-level Silver.

The processor is deliberately fail-closed: AOIs must be supplied as WGS84 GeoJSON,
all input bytes must match their acquisition manifests, source units are preserved,
and no plant crosswalk or historical availability timestamp is inferred.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from hydropower_forecasting.data.institutional_crosswalk import HYDRO_METHODS


class GriddedHydrometError(ValueError):
    """A gridded hydrometeorological input cannot pass its data contract."""


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _manifest_paths(
    manifest_paths: list[str | Path] | None,
    manifest_dirs: list[str | Path] | None,
) -> list[Path]:
    paths = [Path(item).expanduser().resolve() for item in (manifest_paths or [])]
    for directory in manifest_dirs or []:
        folder = Path(directory).expanduser().resolve()
        if not folder.is_dir():
            raise FileNotFoundError(f"Manifest directory does not exist: {folder}")
        paths.extend(
            item for item in sorted(folder.glob("*.json"))
            if item.name not in {"acquisition_status.json", "acquisition_error.json"}
        )
    unique = list(dict.fromkeys(paths))
    if not unique:
        raise GriddedHydrometError("Provide at least one --manifest or --manifest-dir.")
    missing = [str(path) for path in unique if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"Manifest files do not exist: {missing}")
    return unique


def _load_verified_inputs(
    manifest_paths: list[Path],
    source_type: str,
    repo_root: Path,
    *,
    require_verified_license: bool = True,
) -> list[dict[str, Any]]:
    if source_type not in {"piscop_v3", "era5_land"}:
        raise GriddedHydrometError(f"Unsupported source_type: {source_type}")
    inputs: list[dict[str, Any]] = []
    seen: set[Path] = set()
    for manifest_path in manifest_paths:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        source_id = str(manifest.get("source_id") or "")
        dataset_id = str(manifest.get("dataset_id") or "")
        if source_type == "piscop_v3":
            if dataset_id != "senamhi_piscop_v3_daily_precipitation":
                raise GriddedHydrometError(
                    f"Unexpected PISCOp manifest dataset_id in {manifest_path}: {dataset_id!r}"
                )
            if source_id != "senamhi_piscop_v3_daily_precipitation":
                raise GriddedHydrometError(
                    f"Unexpected PISCOp manifest source_id in {manifest_path}: {source_id!r}"
                )
            license_status = (manifest.get("license") or {}).get("status")
            if require_verified_license and license_status != "VERIFIED_ALLOWLISTED_FROM_FIGSHARE_RECORD":
                raise GriddedHydrometError(
                    "PISCOp source manifest has no verified allow-listed file licence; "
                    f"observed status={license_status!r}."
                )
        elif (
            dataset_id != "era5_land_reanalysis"
            or not source_id.startswith("era5_land_")
            or manifest.get("product") != "reanalysis-era5-land"
        ):
            raise GriddedHydrometError(
                f"Unexpected ERA5-Land manifest identity in {manifest_path}: {source_id!r}"
            )

        raw = manifest.get("raw") or {}
        relative_path = raw.get("relative_path")
        expected_sha = str(raw.get("sha256") or "").lower()
        if not relative_path or len(expected_sha) != 64:
            raise GriddedHydrometError(f"Manifest lacks raw path/SHA-256: {manifest_path}")
        raw_text = str(relative_path).strip()
        raw_path = Path(raw_text).expanduser()
        normalized = raw_text.replace(chr(92), "/")
        normalized_parts = normalized.split("/")
        is_windows_absolute = (
            len(normalized_parts) > 1 and normalized_parts[0].endswith(":")
        )
        is_absolute = raw_path.is_absolute() or normalized.startswith("/") or is_windows_absolute
        resolved_repo_root = repo_root.expanduser().resolve()

        if is_absolute:
            if raw_path.is_file():
                # An explicitly absolute path is authoritative when it exists.
                raw_path = raw_path.resolve()
            else:
                # Acquisition manifests produced on GitHub Actions may contain
                # stale runner paths. Recover only their repository-relative data/
                # suffix; never substitute an unrelated file from the CWD.
                data_positions = [
                    index for index, part in enumerate(normalized_parts)
                    if part.casefold() == "data"
                ]
                if not data_positions:
                    raise FileNotFoundError(
                        f"Manifest RAW file is missing and its absolute path has no "
                        f"recoverable repository data/ suffix: {raw_text}"
                    )
                relative_suffix = Path(*normalized_parts[data_positions[-1]:])
                raw_path = (resolved_repo_root / relative_suffix).resolve()
                if not raw_path.is_relative_to(resolved_repo_root):
                    raise GriddedHydrometError(
                        f"Manifest RAW relocation escaped the repository root: {raw_text}"
                    )
        else:
            # Relative manifest paths are always rooted at repo_root. Calling
            # Path.is_file() before joining repo_root is unsafe: the process CWD
            # may contain a different file with the same relative path (for
            # example, the operator's full PISCOp NetCDF during isolated tests).
            raw_path = (resolved_repo_root / raw_path).resolve()
            if not raw_path.is_relative_to(resolved_repo_root):
                raise GriddedHydrometError(
                    f"Manifest RAW path escaped the repository root: {raw_text}"
                )

        if not raw_path.is_file():
            raise FileNotFoundError(f"Manifest RAW file is missing: {raw_path}")
        if raw_path in seen:
            raise GriddedHydrometError(f"Duplicate NetCDF input in manifests: {raw_path}")
        seen.add(raw_path)
        actual_sha = sha256_file(raw_path)
        if actual_sha != expected_sha:
            raise GriddedHydrometError(
                f"SHA-256 mismatch for {raw_path}: expected {expected_sha}, received {actual_sha}"
            )
        expected_bytes = raw.get("bytes")
        if expected_bytes is not None and raw_path.stat().st_size != int(expected_bytes):
            raise GriddedHydrometError(f"Byte-size mismatch for {raw_path}")
        inputs.append({
            "manifest_path": manifest_path,
            "manifest_sha256": sha256_file(manifest_path),
            "manifest": manifest,
            "source_id": source_id,
            "raw_path": raw_path,
            "raw_sha256": actual_sha,
            "license_status": (manifest.get("license") or {}).get("status"),
            "license_eligible": (
                source_type != "piscop_v3"
                or (manifest.get("license") or {}).get("status")
                == "VERIFIED_ALLOWLISTED_FROM_FIGSHARE_RECORD"
            ),
        })
    return sorted(inputs, key=lambda item: str(item["raw_path"]))


def _load_aois(path: Path) -> list[dict[str, Any]]:
    try:
        from shapely.geometry import shape
    except ImportError as exc:
        raise GriddedHydrometError("Install the hydromet extra: shapely>=2.0 and pyproj>=3.6.") from exc

    document = json.loads(path.read_text(encoding="utf-8"))
    if document.get("type") == "FeatureCollection":
        features = document.get("features") or []
    elif document.get("type") == "Feature":
        features = [document]
    else:
        raise GriddedHydrometError("AOI must be a GeoJSON Feature or FeatureCollection (WGS84).")
    if not features:
        raise GriddedHydrometError(
            "AOI has no features. Add official basin polygons; the repository does not invent catchments."
        )

    result = []
    seen_entities: set[str] = set()
    seen_aoi_ids: set[str] = set()
    for index, feature in enumerate(features):
        if feature.get("type") != "Feature" or not feature.get("geometry"):
            raise GriddedHydrometError(f"AOI feature {index} is not a GeoJSON feature with geometry.")
        properties = feature.get("properties") or {}
        entity_id = str(properties.get("entity_id") or "").strip()
        basin_id = str(properties.get("basin_id") or "").strip()
        aoi_id = str(properties.get("aoi_id") or basin_id).strip()
        crosswalk_status = str(properties.get("crosswalk_status") or "").strip().upper()
        crosswalk_id = str(properties.get("crosswalk_id") or "").strip()
        crosswalk_version = str(properties.get("crosswalk_version") or "").strip()
        crosswalk_evidence_ref = str(properties.get("crosswalk_evidence_ref") or "").strip()
        entity_mapping_method = str(properties.get("entity_mapping_method") or "").strip()
        if not entity_id or not basin_id or not aoi_id:
            raise GriddedHydrometError(
                f"AOI feature {index} requires properties.entity_id, basin_id, and aoi_id (or basin_id)."
            )
        if crosswalk_status != "VALIDATED":
            raise GriddedHydrometError(
                f"AOI feature {index} must declare crosswalk_status=VALIDATED; "
                "candidate or held basin mappings are not panel-eligible."
            )
        if entity_mapping_method.lower() not in HYDRO_METHODS:
            raise GriddedHydrometError(
                f"AOI feature {index} has an unsupported hydrographic/documentary "
                f"entity_mapping_method: {entity_mapping_method!r}."
            )
        missing_crosswalk = [
            name for name, value in (
                ("crosswalk_id", crosswalk_id),
                ("crosswalk_version", crosswalk_version),
                ("crosswalk_evidence_ref", crosswalk_evidence_ref),
                ("entity_mapping_method", entity_mapping_method),
            ) if not value
        ]
        if missing_crosswalk:
            raise GriddedHydrometError(
                f"AOI feature {index} requires explicit, versioned basin mapping evidence: {missing_crosswalk}."
            )
        if entity_id in seen_entities or aoi_id in seen_aoi_ids:
            raise GriddedHydrometError(f"Duplicate AOI entity_id/aoi_id: {entity_id!r}/{aoi_id!r}")
        seen_entities.add(entity_id)
        seen_aoi_ids.add(aoi_id)
        geometry = shape(feature["geometry"])
        if geometry.geom_type not in {"Polygon", "MultiPolygon"} or geometry.is_empty:
            raise GriddedHydrometError(f"AOI {aoi_id} must be a non-empty Polygon/MultiPolygon.")
        if not geometry.is_valid:
            raise GriddedHydrometError(
                f"AOI {aoi_id} is invalid. Repair the official geometry explicitly; no silent make_valid is applied."
            )
        min_x, min_y, max_x, max_y = geometry.bounds
        if min_x < -180 or max_x > 180 or min_y < -90 or max_y > 90:
            raise GriddedHydrometError(
                f"AOI {aoi_id} coordinates are outside WGS84 longitude/latitude bounds."
            )
        result.append({
            "aoi_id": aoi_id,
            "entity_id": entity_id,
            "basin_id": basin_id,
            "crosswalk_status": crosswalk_status,
            "crosswalk_id": crosswalk_id,
            "crosswalk_version": crosswalk_version,
            "crosswalk_evidence_ref": crosswalk_evidence_ref,
            "entity_mapping_method": entity_mapping_method,
            "geometry": geometry,
        })
    return result


def _ascending_edges(values: np.ndarray, label: str) -> tuple[np.ndarray, np.ndarray]:
    centers = np.asarray(values, dtype=float)
    if centers.ndim != 1 or centers.size < 2 or not np.isfinite(centers).all():
        raise GriddedHydrometError(f"{label} coordinate must be a finite one-dimensional grid with >=2 cells.")
    order = np.argsort(centers, kind="stable")
    sorted_centers = centers[order]
    differences = np.diff(sorted_centers)
    if np.any(differences <= 0):
        raise GriddedHydrometError(f"{label} coordinate contains duplicate grid-cell centers.")
    edges = np.empty(sorted_centers.size + 1, dtype=float)
    edges[1:-1] = (sorted_centers[:-1] + sorted_centers[1:]) / 2.0
    edges[0] = sorted_centers[0] - differences[0] / 2.0
    edges[-1] = sorted_centers[-1] + differences[-1] / 2.0
    return order, edges


def _geodesic_area(geometry: Any, geod: Any) -> float:
    if geometry.is_empty:
        return 0.0
    if geometry.geom_type in {"Polygon", "MultiPolygon"}:
        return abs(float(geod.geometry_area_perimeter(geometry)[0]))
    if geometry.geom_type == "GeometryCollection":
        return sum(_geodesic_area(part, geod) for part in geometry.geoms)
    return 0.0


def _spatial_weights(
    latitude: np.ndarray,
    longitude: np.ndarray,
    geometry: Any,
    *,
    allow_no_intersection: bool = False,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, float, float]:
    try:
        from pyproj import Geod
        from shapely.geometry import box
    except ImportError as exc:
        raise GriddedHydrometError("Install the hydromet extra: shapely>=2.0 and pyproj>=3.6.") from exc

    lat_order, lat_edges = _ascending_edges(latitude, "latitude")
    lon_values = ((np.asarray(longitude, dtype=float) + 180.0) % 360.0) - 180.0
    lon_order, lon_edges = _ascending_edges(lon_values, "longitude")
    if np.any((np.asarray(latitude, dtype=float) < -90) | (np.asarray(latitude, dtype=float) > 90)):
        raise GriddedHydrometError("Latitude grid centres fall outside [-90, 90].")

    min_x, min_y, max_x, max_y = geometry.bounds
    geod = Geod(ellps="WGS84")
    basin_area = _geodesic_area(geometry, geod)
    if basin_area <= 0:
        raise GriddedHydrometError("AOI has no positive geodesic area.")

    y_indices: list[int] = []
    x_indices: list[int] = []
    weights: list[float] = []

    # Restrict the cell scan to grid rows/columns overlapping the AOI bounds.
    # This is an exact broad-phase filter: the same polygon/cell intersection
    # and geodesic area calculation below remains the final acceptance test.
    latitude_lower = np.maximum(lat_edges[:-1], -90.0)
    latitude_upper = np.minimum(lat_edges[1:], 90.0)
    longitude_lower = np.maximum(lon_edges[:-1], -180.0)
    longitude_upper = np.minimum(lon_edges[1:], 180.0)
    candidate_y = np.flatnonzero(
        (latitude_upper > min_y) & (latitude_lower < max_y)
    )
    candidate_x = np.flatnonzero(
        (longitude_upper > min_x) & (longitude_lower < max_x)
    )

    for sorted_y in candidate_y:
        original_y = lat_order[sorted_y]
        y0 = float(latitude_lower[sorted_y])
        y1 = float(latitude_upper[sorted_y])
        for sorted_x in candidate_x:
            original_x = lon_order[sorted_x]
            x0 = float(longitude_lower[sorted_x])
            x1 = float(longitude_upper[sorted_x])
            cell = box(x0, y0, x1, y1)
            if not geometry.intersects(cell):
                continue
            area = _geodesic_area(geometry.intersection(cell), geod)
            if area > 0:
                y_indices.append(int(original_y))
                x_indices.append(int(original_x))
                weights.append(area)
    if not weights:
        if allow_no_intersection:
            return (
                np.asarray([], dtype=int),
                np.asarray([], dtype=int),
                np.asarray([], dtype=np.float64),
                basin_area,
                0.0,
            )
        raise GriddedHydrometError(
            "AOI does not intersect the NetCDF grid. Check longitude convention, AOI CRS, and dataset coverage."
        )
    weight_array = np.asarray(weights, dtype=np.float64)
    grid_coverage = min(1.0, float(weight_array.sum() / basin_area))
    return (
        np.asarray(y_indices, dtype=int),
        np.asarray(x_indices, dtype=int),
        weight_array,
        basin_area,
        grid_coverage,
    )


def _coordinate_names(
    dataset: Any,
    time_coordinate: str | None,
    latitude_coordinate: str | None,
    longitude_coordinate: str | None,
) -> tuple[str, str, str, str, str, str]:
    def resolve(
        explicit: str | None,
        candidates: tuple[str, ...],
        label: str,
        *,
        allow_dimension_only: bool = False,
    ) -> tuple[str, str]:
        name = explicit
        if name is None:
            matches = [item for item in candidates if item in dataset.variables]
            if len(matches) != 1:
                raise GriddedHydrometError(
                    f"Cannot resolve {label} coordinate uniquely; candidates found: {matches}. "
                    "Pass its explicit coordinate name."
                )
            name = matches[0]
        if name not in dataset.variables:
            if allow_dimension_only and name in dataset.dims:
                return name, name
            raise GriddedHydrometError(f"Coordinate {name!r} not found for {label}.")
        coordinate = dataset[name]
        if coordinate.ndim != 1 or len(coordinate.dims) != 1:
            raise GriddedHydrometError(f"{label} coordinate {name!r} must be one-dimensional.")
        return name, coordinate.dims[0]

    time_name, time_dim = resolve(
        time_coordinate, ("time", "valid_time"), "time", allow_dimension_only=True
    )
    lat_name, lat_dim = resolve(latitude_coordinate, ("latitude", "lat"), "latitude")
    lon_name, lon_dim = resolve(longitude_coordinate, ("longitude", "lon"), "longitude")
    if len({time_dim, lat_dim, lon_dim}) != 3:
        raise GriddedHydrometError("Time, latitude, and longitude must use three distinct dimensions.")
    return time_name, lat_name, lon_name, time_dim, lat_dim, lon_dim


def _resolve_time_axis(
    dataset: Any,
    input_record: dict[str, Any],
    time_name: str,
    *,
    allow_manifest_daily_fallback: bool,
) -> tuple[pd.DatetimeIndex, str]:
    """Resolve source time without silently treating integer coordinate indices as dates."""
    coordinate = dataset[time_name] if time_name in dataset.variables else None
    attrs = coordinate.attrs or {} if coordinate is not None else {}
    encoding = coordinate.encoding or {} if coordinate is not None else {}
    units = str(attrs.get("units") or encoding.get("units") or "").strip()
    calendar = str(attrs.get("calendar") or encoding.get("calendar") or "").strip()
    values = np.asarray(coordinate.values) if coordinate is not None else np.asarray([])
    is_datetime_coordinate = bool(
        coordinate is not None and np.issubdtype(values.dtype, np.datetime64)
    )
    # CF time coordinates must declare a unit relative to an epoch/reference.
    # Attributes such as "days", "index", or "1" do not define calendar dates.
    is_cf_time_units = bool(re.match(
        r"^(?:seconds?|minutes?|hours?|days?|milliseconds?|microseconds?|nanoseconds?)\s+since\s+\S",
        units,
        flags=re.IGNORECASE,
    ))
    if is_cf_time_units and not is_datetime_coordinate:
        raise GriddedHydrometError(
            f"CF time coordinate {time_name!r} declares units={units!r} "
            f"but was not decoded to datetime64 (calendar={calendar!r})."
        )
    if is_datetime_coordinate:
        times = pd.DatetimeIndex(pd.to_datetime(values, utc=True, errors="coerce"))
        if times.isna().any():
            raise GriddedHydrometError(
                f"CF time coordinate {time_name!r} contains invalid values in {input_record['raw_path'].name}."
            )
        if times.has_duplicates or not times.is_monotonic_increasing:
            raise GriddedHydrometError(
                f"CF time coordinate {time_name!r} is duplicate or non-monotonic."
            )
        return times, "CF_COORDINATE"

    if not allow_manifest_daily_fallback:
        raise GriddedHydrometError(
            f"Time coordinate {time_name!r} has no CF units/datetime values. "
            "For a source with an independently validated daily manifest axis, pass "
            "--use-manifest-daily-time-fallback explicitly."
        )
    if input_record.get("manifest", {}).get("dataset_id") != "senamhi_piscop_v3_daily_precipitation":
        raise GriddedHydrometError(
            "Manifest daily-time fallback is restricted to the acquired PISCOp v3 product."
        )
    coverage = input_record["manifest"].get("coverage") or {}
    start_text = coverage.get("received_start")
    end_text = coverage.get("received_end")
    declared_count = coverage.get("time_count")
    if not start_text or not end_text or declared_count is None:
        raise GriddedHydrometError(
            "PISCOp manifest lacks received_start, received_end, or time_count for daily-axis fallback."
        )
    start = pd.Timestamp(start_text)
    end = pd.Timestamp(end_text)
    if start.tzinfo is None:
        start = start.tz_localize("UTC")
    else:
        start = start.tz_convert("UTC")
    if end.tzinfo is None:
        end = end.tz_localize("UTC")
    else:
        end = end.tz_convert("UTC")
    if start != start.normalize() or end != end.normalize() or end < start:
        raise GriddedHydrometError("PISCOp manifest start/end are not ordered UTC-midnight dates.")
    expected_count = int((end - start) / pd.Timedelta(days=1)) + 1
    actual_count = int(dataset.sizes[time_name] if time_name in dataset.sizes else dataset.sizes.get(time_name, -1))
    if expected_count != int(declared_count) or expected_count != actual_count:
        raise GriddedHydrometError(
            "PISCOp manifest daily-axis contract does not match NetCDF dimension: "
            f"date_count={expected_count}, manifest_time_count={declared_count}, netcdf_time_count={actual_count}."
        )
    times = pd.date_range(start, periods=actual_count, freq="D")
    return pd.DatetimeIndex(times), "MANIFEST_DAILY_AXIS_FALLBACK_HOLD"


def _weighted_grid_series(
    data_array: Any,
    time_dim: str,
    lat_dim: str,
    lon_dim: str,
    y_indices: np.ndarray,
    x_indices: np.ndarray,
    weights: np.ndarray,
    basin_area: float,
    minimum_coverage: float,
    batch_size: int = 64,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    import xarray as xr

    subset = data_array.isel({
        lat_dim: xr.DataArray(y_indices, dims=("cell",)),
        lon_dim: xr.DataArray(x_indices, dims=("cell",)),
    }).transpose(time_dim, "cell")
    means = np.full(subset.sizes[time_dim], np.nan, dtype=np.float64)
    coverage = np.zeros(subset.sizes[time_dim], dtype=np.float64)
    valid_cells = np.zeros(subset.sizes[time_dim], dtype=np.int32)
    for start in range(0, subset.sizes[time_dim], batch_size):
        stop = min(start + batch_size, subset.sizes[time_dim])
        values = np.asarray(subset.isel({time_dim: slice(start, stop)}).values)
        values = np.asarray(np.ma.filled(values, np.nan), dtype=np.float64)
        valid = np.isfinite(values)
        weighted_sum = np.where(valid, values, 0.0) @ weights
        valid_area = valid.astype(np.float64) @ weights
        batch_means = np.divide(
            weighted_sum,
            valid_area,
            out=np.full(stop - start, np.nan, dtype=np.float64),
            where=valid_area > 0,
        )
        means[start:stop] = batch_means
        coverage[start:stop] = np.clip(valid_area / basin_area, 0.0, 1.0)
        valid_cells[start:stop] = valid.sum(axis=1)
    means[coverage < minimum_coverage] = np.nan
    return means, coverage, valid_cells


def _aggregate_file(
    input_record: dict[str, Any],
    aoi: dict[str, Any],
    source_type: str,
    variable: str,
    temporal_mode: str,
    minimum_coverage: float,
    *,
    time_coordinate: str | None = None,
    latitude_coordinate: str | None = None,
    longitude_coordinate: str | None = None,
    allow_manifest_daily_time_fallback: bool = False,
) -> list[dict[str, Any]]:
    try:
        import xarray as xr
    except ImportError as exc:
        raise GriddedHydrometError("Install the hydromet extra: xarray and netCDF4 are required.") from exc

    raw_path = input_record["raw_path"]
    dataset_id = {
        "piscop_v3": "senamhi_piscop_v3_daily_precipitation",
        "era5_land": "era5_land_reanalysis",
    }[source_type]
    source_id = source_type
    with xr.open_dataset(raw_path, decode_cf=True, mask_and_scale=True) as dataset:
        if variable not in dataset.data_vars:
            available = sorted(dataset.data_vars)
            raise GriddedHydrometError(
                f"Variable {variable!r} is absent in {raw_path.name}; available data variables: {available}"
            )
        time_name, lat_name, lon_name, time_dim, lat_dim, lon_dim = _coordinate_names(
            dataset, time_coordinate, latitude_coordinate, longitude_coordinate
        )
        data_array = dataset[variable]
        extra_dims = [
            dim for dim in data_array.dims
            if dim not in {time_dim, lat_dim, lon_dim}
        ]
        for dim in extra_dims:
            if data_array.sizes[dim] != 1:
                raise GriddedHydrometError(
                    f"{variable} has unresolved extra dimension {dim!r} of size {data_array.sizes[dim]}; "
                    "select or reconcile it explicitly before Silver."
                )
            data_array = data_array.isel({dim: 0}, drop=True)
        if set(data_array.dims) != {time_dim, lat_dim, lon_dim}:
            raise GriddedHydrometError(
                f"{variable} must use only time/latitude/longitude dimensions; found {data_array.dims}"
            )
        units = str(data_array.attrs.get("units") or "").strip()
        if not units:
            raise GriddedHydrometError(f"{variable} has no declared NetCDF units; no unit may be inferred.")
        latitude = np.asarray(dataset[lat_name].values, dtype=float)
        longitude = np.asarray(dataset[lon_name].values, dtype=float)
        y_indices, x_indices, weights, basin_area, grid_coverage = _spatial_weights(
            latitude, longitude, aoi["geometry"]
        )
        normalized_longitude = ((longitude + 180.0) % 360.0) - 180.0
        source_grid_cell_ids = [
            f"lat={latitude[int(y)]:.8f},lon={normalized_longitude[int(x)]:.8f}"
            for y, x in zip(y_indices, x_indices, strict=True)
        ]
        if len(source_grid_cell_ids) != len(set(source_grid_cell_ids)):
            raise GriddedHydrometError("Grid-cell identifiers are not unique within the AOI.")
        source_spatial_ids_json = json.dumps(source_grid_cell_ids, separators=(",", ":"))
        times, time_axis_status = _resolve_time_axis(
            dataset,
            input_record,
            time_name,
            allow_manifest_daily_fallback=allow_manifest_daily_time_fallback,
        )
        if len(times) != int(data_array.sizes[time_dim]):
            raise GriddedHydrometError("Resolved time-axis length differs from the NetCDF data dimension.")
        means, coverage, valid_cells = _weighted_grid_series(
            data_array, time_dim, lat_dim, lon_dim,
            y_indices, x_indices, weights, basin_area, minimum_coverage,
        )
        vintage_status = (
            input_record["manifest"].get("temporal_availability") or {}
        ).get("availability_status", "NOT_ESTABLISHED")
        rows: list[dict[str, Any]] = []

        def append_row(
            event_time: pd.Timestamp,
            source_valid_time: pd.Timestamp,
            value: float | None,
            spatial_coverage: float,
            n_valid_cells: int,
            n_source_timesteps: int,
            temporal_flag: str,
        ) -> None:
            valid_value = value is not None and np.isfinite(value)
            spatial_ok = spatial_coverage >= minimum_coverage
            temporal_value_eligible = temporal_flag in {"PASS", "PASS_MANIFEST_TIME_FALLBACK"}
            flag = (
                "PASS_SCREENING_NOT_CAUSAL"
                if valid_value and spatial_ok and temporal_flag == "PASS"
                else "HOLD_TIME_AXIS_MANIFEST_FALLBACK"
                if valid_value and spatial_ok and temporal_flag == "PASS_MANIFEST_TIME_FALLBACK"
                else temporal_flag if temporal_flag not in {"PASS", "PASS_MANIFEST_TIME_FALLBACK"}
                else "HOLD_LOW_SPATIAL_COVERAGE"
            )
            record_key = "|".join([
                dataset_id,
                source_id,
                str(input_record["source_id"]),
                str(aoi["aoi_id"]),
                variable,
                source_valid_time.isoformat(),
                str(input_record["raw_sha256"]),
                temporal_mode,
            ])
            source_record_id = hashlib.sha256(record_key.encode("utf-8")).hexdigest()
            rows.append({
                "dataset_id": dataset_id,
                "source_id": source_id,
                "source_record_id": source_record_id,
                "source_record_id_method": "sha256(dataset_id|source_id|product_source_id|aoi_id|variable|source_valid_time|raw_sha256|temporal_mode)",
                "entity_key": "basin_id",
                "entity_id": aoi["entity_id"],
                "spatial_id": aoi["aoi_id"],
                "spatial_id_type": "basin_aoi_id",
                "source_spatial_id_type": "grid_cell_id",
                "source_spatial_ids": source_spatial_ids_json,
                "crosswalk_status": aoi["crosswalk_status"],
                "crosswalk_id": aoi["crosswalk_id"],
                "crosswalk_version": aoi["crosswalk_version"],
                "crosswalk_evidence_ref": aoi["crosswalk_evidence_ref"],
                "entity_mapping_method": aoi["entity_mapping_method"],
                "aoi_id": aoi["aoi_id"],
                "basin_id": aoi["basin_id"],
                "product_source_id": input_record["source_id"],
                "variable": variable,
                "value": float(value) if valid_value and spatial_ok and temporal_value_eligible else np.nan,
                "unit": units,
                "observed_at": event_time.isoformat(),
                "available_at": "",
                "source_valid_time": source_valid_time.isoformat(),
                "temporal_mode": temporal_mode,
                "temporal_timezone": "UTC",
                "spatial_method": "WGS84_geodesic_fractional_cell_area_weighted_mean",
                "spatial_coverage_fraction": float(spatial_coverage),
                "grid_coverage_fraction": float(grid_coverage),
                "n_grid_cells_intersecting_aoi": int(len(weights)),
                "n_valid_grid_cells": int(n_valid_cells),
                "n_source_timesteps": int(n_source_timesteps),
                "source_file": raw_path.name,
                "source_sha256": input_record["raw_sha256"],
                "source_vintage_status": vintage_status,
                "time_axis_status": time_axis_status,
                "source_license_status": input_record.get("license_status") or "NOT_DECLARED",
                "source_license_eligible": bool(input_record.get("license_eligible")),
                "quality_flag": flag,
                "training_authorized": False,
            })

        if source_type == "piscop_v3":
            normalized_days = times.normalize()
            if normalized_days.has_duplicates or (
                len(normalized_days) > 1
                and not np.all(np.diff(normalized_days.asi8) == pd.Timedelta(days=1).value)
            ):
                raise GriddedHydrometError(
                    f"PISCOp daily time axis is not unique and continuous in {raw_path.name}."
                )
            for index, stamp in enumerate(times):
                value = means[index] if np.isfinite(means[index]) else None
                append_row(
                    stamp.normalize(), stamp, value, coverage[index], valid_cells[index], 1,
                    "PASS_MANIFEST_TIME_FALLBACK" if time_axis_status == "MANIFEST_DAILY_AXIS_FALLBACK_HOLD" else "PASS"
                )
        elif temporal_mode == "hourly_mean":
            normalized_days = times.normalize()
            for day in normalized_days.unique():
                positions = np.flatnonzero(normalized_days == day)
                actual = times[positions]
                expected = pd.date_range(day, periods=24, freq="h")
                temporal_flag = (
                    "PASS" if len(positions) == 24 and actual.equals(expected)
                    else "HOLD_INCOMPLETE_OR_IRREGULAR_UTC_DAY"
                )
                spatial_coverage = float(np.min(coverage[positions])) if len(positions) else 0.0
                n_valid = int(np.min(valid_cells[positions])) if len(positions) else 0
                value: float | None = None
                if temporal_flag == "PASS" and np.isfinite(means[positions]).all():
                    value = float(np.mean(means[positions]))
                append_row(
                    day, actual[-1], value, spatial_coverage, n_valid, len(positions), temporal_flag
                )
        elif temporal_mode == "accumulation_at_00utc":
            positions = [
                index for index, stamp in enumerate(times)
                if stamp.hour == 0 and stamp.minute == 0 and stamp.second == 0
            ]
            if not positions:
                raise GriddedHydrometError(
                    f"No 00:00 UTC accumulation records in {raw_path.name}."
                )
            for index in positions:
                stamp = times[index]
                value = means[index] if np.isfinite(means[index]) else None
                append_row(
                    stamp.normalize() - pd.Timedelta(days=1),
                    stamp, value, coverage[index], valid_cells[index], 1, "PASS"
                )
        else:
            raise GriddedHydrometError(f"Unsupported temporal_mode {temporal_mode!r}.")
    return rows


def inspect_gridded_inputs(
    source_type: str,
    manifest_paths: list[str | Path] | None = None,
    manifest_dirs: list[str | Path] | None = None,
    repo_root: str | Path | None = None,
    *,
    time_coordinate: str | None = None,
    latitude_coordinate: str | None = None,
    longitude_coordinate: str | None = None,
) -> list[dict[str, Any]]:
    try:
        import xarray as xr
    except ImportError as exc:
        raise GriddedHydrometError("Install the hydromet extra before inspecting NetCDF files.") from exc
    root = Path(repo_root).resolve() if repo_root else Path(__file__).resolve().parents[3]
    entries = _load_verified_inputs(
        _manifest_paths(manifest_paths, manifest_dirs),
        source_type,
        root,
        require_verified_license=False,
    )
    results = []
    for item in entries:
        with xr.open_dataset(item["raw_path"], decode_cf=True, mask_and_scale=True) as dataset:
            results.append({
                "source_id": item["source_id"],
                "file": item["raw_path"].name,
                "sha256_verified": item["raw_sha256"],
                "license_status": item.get("license_status"),
                "silver_license_gate": "PASS" if item.get("license_eligible") else "HOLD",
                "dimensions": {name: int(size) for name, size in dataset.sizes.items()},
                "requested_coordinate_overrides": {
                    "time": time_coordinate,
                    "latitude": latitude_coordinate,
                    "longitude": longitude_coordinate,
                },
                "coordinates": {
                    name: {"dimensions": list(dataset[name].dims), "units": dataset[name].attrs.get("units")}
                    for name in dataset.coords
                },
                "data_variables": {
                    name: {
                        "dimensions": list(value.dims),
                        "shape": list(value.shape),
                        "units": value.attrs.get("units"),
                        "standard_name": value.attrs.get("standard_name"),
                        "long_name": value.attrs.get("long_name"),
                    }
                    for name, value in dataset.data_vars.items()
                },
            })
    return results


def build_gridded_hydromet_silver(
    *,
    source_type: str,
    variable: str,
    temporal_mode: str,
    aoi_path: str | Path,
    manifest_paths: list[str | Path] | None = None,
    manifest_dirs: list[str | Path] | None = None,
    output_dir: str | Path | None = None,
    repo_root: str | Path | None = None,
    minimum_spatial_coverage: float = 0.95,
    time_coordinate: str | None = None,
    latitude_coordinate: str | None = None,
    longitude_coordinate: str | None = None,
    allow_manifest_daily_time_fallback: bool = False,
    allow_unverified_license_candidate_silver: bool = False,
) -> dict[str, Any]:
    if source_type == "piscop_v3" and temporal_mode != "daily_value":
        raise GriddedHydrometError("PISCOp v3 daily data must use temporal_mode=daily_value.")
    if source_type == "era5_land" and temporal_mode not in {"hourly_mean", "accumulation_at_00utc"}:
        raise GriddedHydrometError(
            "ERA5-Land requires explicit temporal_mode=hourly_mean or accumulation_at_00utc."
        )
    if not 0 < minimum_spatial_coverage <= 1:
        raise GriddedHydrometError("minimum_spatial_coverage must be in (0, 1].")
    root = Path(repo_root).resolve() if repo_root else Path(__file__).resolve().parents[3]
    dataset_id = {
        "piscop_v3": "senamhi_piscop_v3_daily_precipitation",
        "era5_land": "era5_land_reanalysis",
    }[source_type]
    source_id = source_type
    manifests = _manifest_paths(manifest_paths, manifest_dirs)
    inputs = _load_verified_inputs(
        manifests,
        source_type,
        root,
        require_verified_license=not allow_unverified_license_candidate_silver,
    )
    aoi_file = Path(aoi_path).expanduser().resolve()
    if not aoi_file.is_file():
        raise FileNotFoundError(f"AOI GeoJSON does not exist: {aoi_file}")
    aois = _load_aois(aoi_file)
    aoi_sha = sha256_file(aoi_file)

    recipe = {
        "source_type": source_type,
        "variable": variable,
        "temporal_mode": temporal_mode,
        "time_coordinate": time_coordinate,
        "latitude_coordinate": latitude_coordinate,
        "longitude_coordinate": longitude_coordinate,
        "allow_manifest_daily_time_fallback": allow_manifest_daily_time_fallback,
        "allow_unverified_license_candidate_silver": allow_unverified_license_candidate_silver,
        "aoi_sha256": aoi_sha,
        "minimum_spatial_coverage": minimum_spatial_coverage,
        "inputs": [
            {
                "source_id": item["source_id"],
                "raw_sha256": item["raw_sha256"],
                "manifest_sha256": item["manifest_sha256"],
            }
            for item in inputs
        ],
        "spatial_method": "WGS84_geodesic_fractional_cell_area_weighted_mean",
        "unit_conversion": "NONE",
        "imputation": "NONE",
        "builder_module_sha256": sha256_file(Path(__file__)),
        "builder_contract_version": "1.1.0",
    }
    signature = hashlib.sha256(
        json.dumps(recipe, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    destination_dir = (
        Path(output_dir).expanduser().resolve()
        if output_dir else root / "data" / "interim" / "external" / "gridded_silver" / source_type
    )
    destination_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{source_type}_{variable}_{signature[:12]}"
    output_path = destination_dir / f"{stem}.csv"
    sidecar_path = destination_dir / f"{stem}.manifest.json"

    if output_path.exists() or sidecar_path.exists():
        if output_path.is_file() and sidecar_path.is_file():
            cached = json.loads(sidecar_path.read_text(encoding="utf-8"))
            if (
                cached.get("recipe_signature") == signature
                and cached.get("output", {}).get("sha256") == sha256_file(output_path)
            ):
                return {
                    "status": "REUSED",
                    "output": str(output_path),
                    "manifest": str(sidecar_path),
                    "rows": cached.get("rows"),
                    "recipe_signature": signature,
                }
        raise FileExistsError(
            f"Output path already exists with different or unverifiable provenance: {output_path}"
        )

    rows: list[dict[str, Any]] = []
    for item in inputs:
        for aoi in aois:
            rows.extend(_aggregate_file(
                item, aoi, source_type, variable, temporal_mode, minimum_spatial_coverage,
                time_coordinate=time_coordinate,
                latitude_coordinate=latitude_coordinate,
                longitude_coordinate=longitude_coordinate,
                allow_manifest_daily_time_fallback=allow_manifest_daily_time_fallback,
            ))
    if not rows:
        raise GriddedHydrometError("No Silver records were produced.")
    frame = pd.DataFrame.from_records(rows)
    if frame.duplicated(["entity_id", "observed_at"]).any():
        duplicates = frame.loc[
            frame.duplicated(["entity_id", "observed_at"], keep=False),
            ["entity_id", "observed_at", "source_file"],
        ].head(12).to_dict("records")
        raise GriddedHydrometError(
            f"Multiple NetCDF files produced duplicate entity/day keys: {duplicates}"
        )
    frame = frame.sort_values(["entity_id", "observed_at", "source_file"]).reset_index(drop=True)
    frame.to_csv(output_path, index=False, na_rep="")
    output_sha = sha256_file(output_path)
    output_record = {
        "path": output_path.resolve().relative_to(root).as_posix()
        if output_path.resolve().is_relative_to(root) else str(output_path.resolve()),
        "bytes": output_path.stat().st_size,
        "sha256": output_sha,
    }
    summary = {
        "dataset_id": dataset_id,
        "source_id": source_id,
        "status": "BUILT",
        "source_type": source_type,
        "variable": variable,
        "unit": sorted(frame["unit"].dropna().astype(str).unique().tolist()),
        "temporal_mode": temporal_mode,
        "temporal_timezone": "UTC",
        "rows": len(frame),
        "entities": int(frame["entity_id"].nunique()),
        "basins": int(frame["basin_id"].nunique()),
        "date_start": str(frame["observed_at"].min()),
        "date_end": str(frame["observed_at"].max()),
        "quality_counts": frame["quality_flag"].value_counts(dropna=False).to_dict(),
        "recipe_signature": signature,
        "recipe": recipe,
        "aois": [
            {
                "aoi_id": item["aoi_id"],
                "entity_id": item["entity_id"],
                "basin_id": item["basin_id"],
                "crosswalk_status": item["crosswalk_status"],
                "crosswalk_id": item["crosswalk_id"],
                "crosswalk_version": item["crosswalk_version"],
                "crosswalk_evidence_ref": item["crosswalk_evidence_ref"],
                "entity_mapping_method": item["entity_mapping_method"],
            }
            for item in aois
        ],
        "availability_status": "NOT_ESTABLISHED",
        "available_at_populated": False,
        "time_axis_statuses": sorted(frame["time_axis_status"].dropna().astype(str).unique().tolist()),
        "source_license_statuses": sorted(frame["source_license_status"].dropna().astype(str).unique().tolist()),
        "source_license_eligible": bool(frame["source_license_eligible"].all()),
        "candidate_silver_only": bool(allow_unverified_license_candidate_silver),
        "source_license_approval_required": not bool(frame["source_license_eligible"].all()),
        "plant_crosswalk_status": "NOT_PROVIDED",
        "unit_conversion_applied": False,
        "imputation_applied": False,
        "gold_authorized": False,
        "training_authorized": False,
        "scientific_gate": (
            "HOLD: verify basin-to-plant hydrological crosswalk, source vintage/availability, "
            "product quality, and variable semantics before model use."
        ),
        "output": output_record,
    }
    sidecar_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "status": "BUILT",
        "output": str(output_path),
        "manifest": str(sidecar_path),
        "rows": len(frame),
        "entities": int(frame["entity_id"].nunique()),
        "quality_counts": summary["quality_counts"],
        "recipe_signature": signature,
        "training_authorized": False,
        "gold_authorized": False,
        "source_license_eligible": bool(frame["source_license_eligible"].all()),
    }
