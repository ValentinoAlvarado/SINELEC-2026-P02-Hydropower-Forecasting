from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sqlite3
from collections import defaultdict
from pathlib import Path
from typing import Any


def gpkg_wkb_offset(blob: bytes) -> int:
    """Return the WKB offset in a GeoPackage geometry blob."""
    if len(blob) < 8 or blob[:2] != b"GP":
        raise ValueError("Invalid GeoPackage geometry header.")
    flags = blob[3]
    envelope_code = (flags >> 1) & 0b111
    envelope_doubles = {0: 0, 1: 4, 2: 6, 3: 6, 4: 8}.get(envelope_code)
    if envelope_doubles is None:
        raise ValueError(f"Unsupported GeoPackage envelope code: {envelope_code}")
    offset = 8 + envelope_doubles * 8
    if len(blob) <= offset:
        raise ValueError("GeoPackage geometry blob has no WKB payload.")
    return offset


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def haversine_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    lon1, lat1, lon2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    dlon, dlat = lon2 - lon1, lat2 - lat1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 6_371_008.8 * 2 * math.asin(math.sqrt(h))


def geometry_endpoints(blob: bytes) -> list[tuple[float, float, int, str]]:
    try:
        from shapely import wkb
    except ImportError as exc:
        raise RuntimeError(
            "Shapely is required for geometry validation. Install the hydromet extra: "
            'python -m pip install -e ".[hydromet]"'
        ) from exc
    geometry = wkb.loads(blob[gpkg_wkb_offset(blob):])
    lines = list(geometry.geoms) if hasattr(geometry, "geoms") else [geometry]
    endpoints: list[tuple[float, float, int, str]] = []
    for part_index, line in enumerate(lines):
        if not hasattr(line, "coords") or len(line.coords) < 2:
            continue
        coords = line.coords
        endpoints.extend([
            (float(coords[0][0]), float(coords[0][1]), part_index, "START"),
            (float(coords[-1][0]), float(coords[-1][1]), part_index, "END"),
        ])
    if not endpoints:
        raise ValueError("Geometry contains no usable line endpoints.")
    return endpoints


def run(rivers: Path, audit_json: Path, output_dir: Path) -> dict[str, Any]:
    rivers, audit_json, output_dir = rivers.resolve(), audit_json.resolve(), output_dir.resolve()
    for path in (rivers, audit_json):
        if not path.is_file():
            raise FileNotFoundError(path)
    audit_payload = json.loads(audit_json.read_text(encoding="utf-8"))
    unresolved = audit_payload.get("unresolved_nextdown", [])
    grouped: dict[str, list[str]] = defaultdict(list)
    for item in unresolved:
        target = item.get("target")
        source = item.get("source")
        if target and target != "-1" and source:
            grouped[str(target)].append(str(source))

    connection = sqlite3.connect(rivers.as_uri() + "?mode=ro", uri=True)
    try:
        rows = connection.execute(
            'SELECT CAST(COMID AS TEXT), CAST(NextDownID AS TEXT), '
            'CAST(from_node AS TEXT), CAST(to_node AS TEXT), geom '
            'FROM "riv_pisco_arnovic_v1.1"'
        ).fetchall()
    finally:
        connection.close()

    by_comid = {
        str(comid): (
            str(next_id) if next_id is not None else None,
            str(from_node) if from_node is not None else None,
            str(to_node) if to_node is not None else None,
            geom,
        )
        for comid, next_id, from_node, to_node, geom in rows
    }

    # Calibrate geometric endpoint sides against internal links whose node IDs
    # are known to satisfy source.to_node == downstream.from_node.
    endpoint_cache: dict[str, list[tuple[float, float, int, str]]] = {}
    def endpoints_for(comid: str) -> list[tuple[float, float, int, str]]:
        if comid not in endpoint_cache:
            endpoint_cache[comid] = geometry_endpoints(by_comid[comid][3])
        return endpoint_cache[comid]

    internal_rows = []
    for source, record in sorted(by_comid.items()):
        target = record[0]
        if target is None or target not in by_comid:
            continue
        source_node, target_node = record[2], by_comid[target][1]
        exact_pairs = []
        for a in endpoints_for(source):
            for b in endpoints_for(target):
                if (a[0], a[1]) == (b[0], b[1]):
                    exact_pairs.append((a, b))
        unique_pair = exact_pairs[0] if len(exact_pairs) == 1 else None
        internal_rows.append({
            "source_comid": source,
            "target_comid": target,
            "source_to_node": source_node,
            "target_from_node": target_node,
            "node_ids_match": source_node == target_node,
            "exact_endpoint_match_count": len(exact_pairs),
            "source_endpoint_sides": ";".join(sorted({a[3] for a, _ in exact_pairs})),
            "target_endpoint_sides": ";".join(sorted({b[3] for _, b in exact_pairs})),
            "source_endpoint_parts": ";".join(str(x) for x in sorted({a[2] for a, _ in exact_pairs})),
            "target_endpoint_parts": ";".join(str(x) for x in sorted({b[2] for _, b in exact_pairs})),
            "unique_source_side": unique_pair[0][3] if unique_pair else None,
            "unique_target_side": unique_pair[1][3] if unique_pair else None,
            "geometry_match_status": (
                "UNIQUE_EXACT_ENDPOINT_MATCH" if len(exact_pairs) == 1
                else "NO_EXACT_ENDPOINT_MATCH" if not exact_pairs
                else "MULTIPLE_EXACT_ENDPOINT_MATCHES"
            ),
        })

    internal_csv = output_dir / "internal_link_endpoint_orientation.csv"
    output_dir.mkdir(parents=True, exist_ok=True)
    internal_fields = list(internal_rows[0]) if internal_rows else [
        "source_comid", "target_comid", "source_to_node", "target_from_node",
        "node_ids_match", "exact_endpoint_match_count", "source_endpoint_sides",
        "target_endpoint_sides", "source_endpoint_parts", "target_endpoint_parts",
        "unique_source_side", "unique_target_side", "geometry_match_status",
    ]
    with internal_csv.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=internal_fields)
        writer.writeheader()
        writer.writerows(internal_rows)

    internal_summary = {
        "internal_directed_link_count": len(internal_rows),
        "node_id_consistent_link_count": sum(row["node_ids_match"] for row in internal_rows),
        "links_with_unique_exact_endpoint_match": sum(row["geometry_match_status"] == "UNIQUE_EXACT_ENDPOINT_MATCH" for row in internal_rows),
        "links_with_no_exact_endpoint_match": sum(row["geometry_match_status"] == "NO_EXACT_ENDPOINT_MATCH" for row in internal_rows),
        "links_with_multiple_exact_endpoint_matches": sum(row["geometry_match_status"] == "MULTIPLE_EXACT_ENDPOINT_MATCHES" for row in internal_rows),
        "unique_side_pair_distribution": {},
    }
    side_counts: dict[str, int] = defaultdict(int)
    for row in internal_rows:
        if row["geometry_match_status"] == "UNIQUE_EXACT_ENDPOINT_MATCH":
            side_counts[f'{row["unique_source_side"]}->{row["unique_target_side"]}'] += 1
    internal_summary["unique_side_pair_distribution"] = dict(sorted(side_counts.items()))

    output_rows = []
    for target, sources in sorted(grouped.items()):
        source_records = [by_comid[source] for source in sorted(set(sources)) if source in by_comid]
        shared_nodes = sorted({record[2] for record in source_records if record[2] is not None})
        endpoint_sets = [(source, endpoints_for(source))
                         for source in sorted(set(sources)) if source in by_comid]
        pair_distances = []
        exact_endpoint_match_count = 0
        for i, (source_a, endpoints_a) in enumerate(endpoint_sets):
            for source_b, endpoints_b in endpoint_sets[i + 1:]:
                endpoint_comparisons = [
                    (haversine_m((a[0], a[1]), (b[0], b[1])), a, b)
                    for a in endpoints_a
                    for b in endpoints_b
                ]
                distance, closest_a, closest_b = min(endpoint_comparisons, key=lambda item: item[0])
                exact_matches = sum((a[0], a[1]) == (b[0], b[1])
                                    for a in endpoints_a for b in endpoints_b)
                exact_endpoint_match_count += exact_matches
                pair_distances.append(
                    (source_a, source_b, distance, closest_a, closest_b, exact_matches)
                )
        min_pair = min(pair_distances, key=lambda item: item[2]) if pair_distances else None
        output_rows.append({
            "external_target_comid": target,
            "source_segment_count": len(set(sources)),
            "shared_to_node_count": len(shared_nodes),
            "shared_to_node": ";".join(shared_nodes),
            "source_pair_count": len(pair_distances),
            "minimum_endpoint_pair_distance_m": round(min_pair[2], 9) if min_pair else None,
            "closest_source_pair": f"{min_pair[0]}|{min_pair[1]}" if min_pair else None,
            "closest_endpoint_a_lon": min_pair[3][0] if min_pair else None,
            "closest_endpoint_a_lat": min_pair[3][1] if min_pair else None,
            "closest_endpoint_a_part": min_pair[3][2] if min_pair else None,
            "closest_endpoint_a_side": min_pair[3][3] if min_pair else None,
            "closest_endpoint_b_lon": min_pair[4][0] if min_pair else None,
            "closest_endpoint_b_lat": min_pair[4][1] if min_pair else None,
            "closest_endpoint_b_part": min_pair[4][2] if min_pair else None,
            "closest_endpoint_b_side": min_pair[4][3] if min_pair else None,
            "exact_endpoint_match_count": exact_endpoint_match_count,
            "has_exact_endpoint_match": exact_endpoint_match_count > 0,
            "geometry_status": "PAIRWISE_DISTANCE_COMPUTED" if min_pair else "INSUFFICIENT_SOURCE_SEGMENTS",
        })

    output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = output_dir / "external_downstream_geometry_audit.csv"
    with csv_path.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(output_rows[0]) if output_rows else [
            "external_target_comid", "source_segment_count", "shared_to_node_count",
            "shared_to_node", "source_pair_count", "minimum_endpoint_pair_distance_m",
            "closest_source_pair", "closest_endpoint_a_lon", "closest_endpoint_a_lat",
            "closest_endpoint_a_part", "closest_endpoint_a_side",
            "closest_endpoint_b_lon", "closest_endpoint_b_lat",
            "closest_endpoint_b_part", "closest_endpoint_b_side", "exact_endpoint_match_count",
            "has_exact_endpoint_match", "geometry_status"])
        writer.writeheader()
        writer.writerows(output_rows)

    result = {
        "dataset": "PISCO-ARNOVIC v1.1",
        "method": "Minimum haversine distance between any endpoints of source line geometries sharing an external NextDownID; exact coordinate equality is counted separately.",
        "crs_assumption": "EPSG:4326, as declared by the source GeoPackage.",
        "threshold_m": None,
        "interpretation": "Exploratory geometric proximity only; distances retain nine decimal places and exact coordinate matches are counted separately. No pass/fail threshold is imposed. It does not prove the missing target geometry or hydrological correctness.",
        "external_target_count": len(output_rows),
        "targets_with_multiple_sources": sum(row["source_segment_count"] > 1 for row in output_rows),
        "targets_with_pairwise_geometry_measurement": sum(row["source_pair_count"] > 0 for row in output_rows),
        "targets_without_pairwise_geometry_measurement": sum(row["source_pair_count"] == 0 for row in output_rows),
        "internal_link_orientation_calibration": internal_summary,
        "internal_orientation_csv": internal_csv.name,
        "rivers_sha256": sha256_file(rivers),
        "topology_audit_sha256": sha256_file(audit_json),
        "results": output_rows,
    }
    (output_dir / "external_downstream_geometry_audit.json").write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8")
    report = [
        "# PISCO-ARNOVIC — External downstream geometry audit",
        "",
        f"- External target COMIDs analysed: {result['external_target_count']}",
        f"- Targets with pairwise geometry measurements: {result['targets_with_pairwise_geometry_measurement']}",
        f"- Targets without pairwise measurements: {result['targets_without_pairwise_geometry_measurement']}",
        "- Distance: minimum endpoint-to-endpoint haversine distance among source segments sharing an external NextDownID, retained to nine decimal places.",
        "- Exact matches: coordinate pairs with identical longitude and latitude are counted separately from distance-based proximity.",
        f"- Internal orientation calibration: {internal_summary['internal_directed_link_count']} directed links; {internal_summary['links_with_unique_exact_endpoint_match']} have exactly one shared endpoint coordinate.",
        f"- Unique endpoint-side pairs: {json.dumps(internal_summary['unique_side_pair_distribution'], sort_keys=True)}.",
        "- The internal calibration is descriptive; it does not automatically assign external source endpoints to to_node.",
        "- Threshold: none; results are descriptive and must not be interpreted as PASS/FAIL.",
        "",
        "## Limitations",
        "",
        "This audit compares source-segment endpoints only. It cannot inspect the absent target segment, establish which multipart endpoint corresponds to from_node/to_node, prove line direction, or validate terrain flow. A small distance is evidence of geometric proximity, not proof of hydrological continuity.",
        "",
        f"Rivers GeoPackage SHA-256: {result['rivers_sha256']}",
        f"Topology audit SHA-256: {result['topology_audit_sha256']}",
    ]
    (output_dir / "external_downstream_geometry_audit.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Measure geometry proximity for external PISCO-ARNOVIC downstream links.")
    parser.add_argument("--rivers", type=Path, default=Path("data/raw/pisco_arnovic_v1_1/riv_pisco_arnovic_v1.1.gpkg"))
    parser.add_argument("--topology-audit", type=Path, default=Path("outputs/hydrology/pisco_arnovic_network/network_topology_audit.json"))
    parser.add_argument("--output-dir", type=Path, default=Path("outputs/hydrology/pisco_arnovic_network"))
    args = parser.parse_args()
    result = run(args.rivers, args.topology_audit, args.output_dir)
    print(json.dumps({key: value for key, value in result.items() if key != "results"}, indent=2))
    print(f"Artifacts: {args.output_dir.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
