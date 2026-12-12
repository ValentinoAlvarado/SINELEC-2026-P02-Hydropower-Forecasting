"""Acquire ANA's official Pfafstetter hydrographic-unit polygons as candidate AOIs.

The script preserves the original ZIP, validates its checksum and shapefile CRS,
and creates an unlinked candidate GeoJSON/CSV. It deliberately does not assign
COES plants or units to basins; that requires an independently reviewed crosswalk.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

import requests
import shapefile
from pyproj import CRS

ROOT = Path(__file__).resolve().parents[1]
SOURCE_URL = "https://geosnirh.ana.gob.pe/Repositorio/Shape/UnidadesHidrograficas.zip"
CATALOGUE_URL = "https://catalogo.geoidep.gob.pe/metadatos/srv/api/records/7479fd98-28a4-4a33-8ee8-01b55dfc1108"
SOURCE_DATASET_ID = "ana_pfafstetter_hydrographic_units_2008"
EXPECTED_CRS = CRS.from_epsg(4326)
CANDIDATE_FIELDS = [
    "source_dataset_id",
    "source_object_id",
    "source_hydrographic_unit_code",
    "source_hydrographic_unit_name",
    "level_1",
    "level_2",
    "level_3",
    "level_4",
    "level_5",
    "level_6",
    "level_7",
    "aoi_id",
    "crosswalk_status",
    "canonical_basin_id",
    "basin_id",
    "entity_id",
    "crosswalk_id",
    "crosswalk_version",
    "crosswalk_evidence_ref",
    "entity_mapping_method",
    "geometry_status",
]


class AcquisitionError(RuntimeError):
    """ANA hydrographic-unit source or geometry validation failed."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_extract_components(archive: zipfile.ZipFile) -> dict[str, bytes]:
    components: dict[str, dict[str, bytes]] = {}
    for name in archive.namelist():
        member = PurePosixPath(name)
        if member.is_absolute() or ".." in member.parts or "\\\\" in name or ":" in member.parts[0]:
            raise AcquisitionError(f"Unsafe path in ANA shapefile archive: {name!r}")
        suffix = member.suffix.casefold()
        if suffix in {".shp", ".shx", ".dbf", ".prj", ".cpg"}:
            key = member.stem.casefold()
            current = components.setdefault(key, {})
            if isinstance(current, dict):
                current[suffix] = archive.read(name)
    candidates = [
        files for files in components.values()
        if all(extension in files for extension in (".shp", ".shx", ".dbf", ".prj"))
    ]
    if len(candidates) != 1:
        raise AcquisitionError(
            "Expected exactly one complete shapefile set (.shp/.shx/.dbf/.prj); "
            f"found {len(candidates)}."
        )
    return candidates[0]


def _shape_reader(components: dict[str, bytes]) -> tuple[shapefile.Reader, str]:
    try:
        projection = components[".prj"].decode("utf-8", errors="strict")
        crs = CRS.from_wkt(projection)
    except (UnicodeDecodeError, ValueError) as exc:
        raise AcquisitionError("ANA shapefile has an unreadable .prj projection.") from exc
    if not crs.equals(EXPECTED_CRS):
        raise AcquisitionError(
            f"Expected ANA hydrographic units in EPSG:4326; received {crs.to_string()}."
        )
    reader = shapefile.Reader(
        shp=io.BytesIO(components[".shp"]),
        shx=io.BytesIO(components[".shx"]),
        dbf=io.BytesIO(components[".dbf"]),
    )
    return reader, crs.to_string()


def _field_map(reader: shapefile.Reader) -> dict[str, str]:
    names = [str(field[0]) for field in reader.fields[1:]]
    mapped = {name.casefold(): name for name in names}
    required = {"codigo", "nombre", "nivel1", "nivel2", "nivel3", "nivel4", "nivel5", "nivel6", "nivel7"}
    absent = sorted(required - set(mapped))
    if absent:
        raise AcquisitionError(f"ANA shapefile missing expected Pfafstetter fields: {absent}")
    return mapped


def _convert(
    reader: shapefile.Reader,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    fields = _field_map(reader)
    features = []
    catalogue = []
    seen_source_ids: set[str] = set()
    for index, shape_record in enumerate(reader.iterShapeRecords(), start=1):
        props = shape_record.record.as_dict()
        code = str(props.get(fields["codigo"]) or "").strip()
        name = str(props.get(fields["nombre"]) or "").strip()
        if not code or not name:
            raise AcquisitionError(
                f"ANA polygon feature {index} lacks CODIGO or NOMBRE; refusing incomplete basin identity."
            )
        object_id_field = next(
            (fields[key] for key in ("objectid_1", "objectid") if key in fields),
            None,
        )
        object_id = str(props.get(object_id_field)) if object_id_field else str(index)
        source_id = f"{code}:{object_id}"
        if source_id in seen_source_ids:
            raise AcquisitionError(f"Duplicate source polygon identity: {source_id}")
        seen_source_ids.add(source_id)
        geometry = shape_record.shape.__geo_interface__
        if geometry.get("type") not in {"Polygon", "MultiPolygon"}:
            raise AcquisitionError(f"Unexpected geometry type for ANA unit {source_id}.")
        aoi_id = f"ana_uh_{code}_{object_id}"
        levels = {
            f"level_{level}": str(props.get(fields[f"nivel{level}"]) or "")
            for level in range(1, 8)
        }
        feature_properties = {
            "source_dataset_id": SOURCE_DATASET_ID,
            "source_object_id": object_id,
            "source_hydrographic_unit_code": code,
            "source_hydrographic_unit_name": name,
            **levels,
            "aoi_id": aoi_id,
            "crosswalk_status": "CANDIDATE",
            "canonical_basin_id": "",
            "basin_id": code,
            "entity_id": "",
            "crosswalk_id": "",
            "crosswalk_version": "",
            "crosswalk_evidence_ref": "",
            "entity_mapping_method": "",
            "geometry_status": "OFFICIAL_ANA_PFAFSTETTER_POLYGON_NOT_LINKED_TO_COES",
        }
        features.append({
            "type": "Feature",
            "id": aoi_id,
            "properties": feature_properties,
            "geometry": geometry,
        })
        catalogue.append(feature_properties)
    if not features:
        raise AcquisitionError("ANA shapefile contains no hydrographic polygon features.")
    return {
        "type": "FeatureCollection",
        "name": "ANA_PFAFSTETTER_HYDROGRAPHIC_UNITS_CANDIDATE_AOIS",
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
        "features": features,
    }, catalogue


def acquire(
    *,
    raw_dir: Path,
    output_dir: Path,
    manifest_dir: Path,
    timeout: int = 180,
) -> dict[str, Any]:
    raw_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_dir.mkdir(parents=True, exist_ok=True)
    raw_path = raw_dir / "ana_unidades_hidrograficas_pfafstetter.zip"
    geojson_path = output_dir / "ana_hydrographic_unit_candidate_aois.geojson"
    csv_path = output_dir / "ana_hydrographic_unit_candidate_catalog.csv"
    manifest_path = manifest_dir / "ana_hydrographic_units_manifest.json"

    if raw_path.exists() and manifest_path.exists() and geojson_path.exists() and csv_path.exists():
        cached = json.loads(manifest_path.read_text(encoding="utf-8"))
        raw_record = cached.get("raw", {})
        output_records = cached.get("outputs", {})
        if (
            raw_record.get("sha256") == sha256_file(raw_path)
            and output_records.get("geojson", {}).get("sha256") == sha256_file(geojson_path)
            and output_records.get("catalog_csv", {}).get("sha256") == sha256_file(csv_path)
        ):
            cached["execution_status"] = "REUSED_VALID_CACHE"
            return cached
        raise AcquisitionError("Existing ANA basin RAW/outputs do not match the prior manifest; preserve and inspect.")

    if raw_path.exists() or manifest_path.exists() or geojson_path.exists() or csv_path.exists():
        raise AcquisitionError("Partial ANA basin cache exists; inspect it manually before retrying.")

    session = requests.Session()
    session.headers["User-Agent"] = "SINELEC-P02/ANA-hydrographic-units-acquisition"
    with tempfile.NamedTemporaryFile(dir=raw_dir, suffix=".part", delete=False) as temp:
        partial = Path(temp.name)
    try:
        with session.get(SOURCE_URL, stream=True, timeout=timeout) as response:
            response.raise_for_status()
            with partial.open("wb") as target:
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        target.write(chunk)
        if partial.stat().st_size == 0 or not zipfile.is_zipfile(partial):
            raise AcquisitionError("ANA hydrographic-unit URL did not return a valid non-empty ZIP.")
        raw_sha = sha256_file(partial)
        with zipfile.ZipFile(partial) as archive:
            bad_member = archive.testzip()
            if bad_member:
                raise AcquisitionError(f"Corrupt ZIP member in ANA download: {bad_member}")
            components = _safe_extract_components(archive)
        reader, crs_name = _shape_reader(components)
        try:
            geojson, catalogue = _convert(reader)
        finally:
            reader.close()
        os.replace(partial, raw_path)
    finally:
        session.close()
        if partial.exists():
            partial.unlink()

    geojson_tmp = geojson_path.with_suffix(".geojson.tmp")
    geojson_tmp.write_text(json.dumps(geojson, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(geojson_tmp, geojson_path)
    csv_tmp = csv_path.with_suffix(".csv.tmp")
    with csv_tmp.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=CANDIDATE_FIELDS, extrasaction="raise")
        writer.writeheader()
        writer.writerows(catalogue)
    os.replace(csv_tmp, csv_path)

    manifest = {
        "dataset_id": SOURCE_DATASET_ID,
        "source_id": "ana_snirh",
        "provider": "Autoridad Nacional del Agua (ANA)",
        "source_url": SOURCE_URL,
        "catalogue_metadata_url": CATALOGUE_URL,
        "retrieved_at_utc": datetime.now(UTC).isoformat(),
        "official_method": "Pfafstetter",
        "cartographic_scale": "1:100000",
        "source_reference_crs": crs_name,
        "declared_use_restriction": "Sin restricciones de uso (ANA GeoIDEP metadata catalogue)",
        "feature_count": len(catalogue),
        "unique_hydrographic_unit_codes": len({
            row["source_hydrographic_unit_code"] for row in catalogue
        }),
        "raw": {
            "path": str(raw_path.resolve()),
            "bytes": raw_path.stat().st_size,
            "sha256": raw_sha,
            "immutable": True,
        },
        "outputs": {
            "geojson": {
                "path": str(geojson_path.resolve()),
                "bytes": geojson_path.stat().st_size,
                "sha256": sha256_file(geojson_path),
            },
            "catalog_csv": {
                "path": str(csv_path.resolve()),
                "bytes": csv_path.stat().st_size,
                "sha256": sha256_file(csv_path),
            },
        },
        "scientific_use_status": "CANDIDATE_AOI_GEOMETRY_ONLY",
        "crosswalk_status": "NOT_LINKED_TO_COES_CENTRALS_OR_UNITS",
        "gold_authorized": False,
        "training_authorized": False,
        "limitations": [
            "Official ANA hydrographic polygons are geometries, not evidence that a COES plant drains to a specific polygon.",
            "The source native CODIGO and Pfafstetter hierarchy are preserved; canonical basin IDs are intentionally blank.",
            "Do not edit canonical_basin_id or crosswalk_status to VALIDATED without independent basin membership/river-network/engineering evidence.",
        ],
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {**manifest, "execution_status": "BUILT"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw/ana/hydrographic_units"))
    parser.add_argument("--output-dir", type=Path, default=Path("data/interim/ana/hydrographic_units"))
    parser.add_argument("--manifest-dir", type=Path, default=Path("data/manifests/ana"))
    parser.add_argument("--timeout", type=int, default=180)
    args = parser.parse_args(argv)
    try:
        result = acquire(
            raw_dir=args.raw_dir,
            output_dir=args.output_dir,
            manifest_dir=args.manifest_dir,
            timeout=args.timeout,
        )
    except (AcquisitionError, OSError, requests.RequestException, zipfile.BadZipFile) as exc:
        print(json.dumps({
            "status": "HOLD_OR_FAILED",
            "error_type": type(exc).__name__,
            "error": str(exc),
            "raw_modified": False,
            "training_authorized": False,
        }, ensure_ascii=False, indent=2))
        return 2
    print(json.dumps({
        "status": result["execution_status"],
        "feature_count": result["feature_count"],
        "unique_hydrographic_unit_codes": result["unique_hydrographic_unit_codes"],
        "manifest": str(args.manifest_dir / "ana_hydrographic_units_manifest.json"),
        "crosswalk_status": result["crosswalk_status"],
        "training_authorized": False,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
