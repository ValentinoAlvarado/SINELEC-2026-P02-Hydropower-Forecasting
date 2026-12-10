from __future__ import annotations
import argparse
import csv
import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from hydropower_forecasting.hydrology.network_topology import audit_network


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def table_columns(connection: sqlite3.Connection, schema: str, table: str) -> set[str]:
    return {str(row[1]) for row in connection.execute(f'PRAGMA {schema}.table_info("{table}")')}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Audit PISCO-ARNOVIC v1.1 river/catchment topology.")
    parser.add_argument("--catchments", type=Path, default=Path("data/raw/pisco_arnovic_v1_1/cat_pisco_arnovic_v1.1.gpkg"))
    parser.add_argument("--rivers", type=Path, default=Path("data/raw/pisco_arnovic_v1_1/riv_pisco_arnovic_v1.1.gpkg"))
    parser.add_argument("--output-dir", type=Path, default=Path("outputs/hydrology/pisco_arnovic_network"))
    return parser


def run(catchments: Path, rivers: Path, output_dir: Path) -> dict[str, Any]:
    catchments, rivers = catchments.resolve(), rivers.resolve()
    for path in (catchments, rivers):
        if not path.is_file():
            raise FileNotFoundError(path)
    connection = sqlite3.connect(":memory:")
    try:
        connection.execute("ATTACH DATABASE ? AS catdb", (str(catchments),))
        connection.execute("ATTACH DATABASE ? AS rivdb", (str(rivers),))
        contracts = {
            "catdb": ("cat_pisco_arnovic_v1.1", {"COMID"}),
            "rivdb": ("riv_pisco_arnovic_v1.1", {"COMID", "NextDownID", "from_node", "to_node"}),
        }
        for schema, (table, required) in contracts.items():
            missing = required - table_columns(connection, schema, table)
            if missing:
                raise ValueError(f"Missing columns in {schema}.{table}: {sorted(missing)}")
        river_rows = connection.execute('''
            SELECT COMID, NextDownID, from_node, to_node
            FROM rivdb."riv_pisco_arnovic_v1.1" ORDER BY CAST(COMID AS TEXT)
        ''').fetchall()
        catchment_ids = [row[0] for row in connection.execute('''
            SELECT COMID FROM catdb."cat_pisco_arnovic_v1.1" WHERE COMID IS NOT NULL
        ''')]
    finally:
        connection.close()

    result = audit_network(river_rows, catchment_ids)
    audit, output_dir = result["audit"], output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    provenance = {
        "dataset": "PISCO-ARNOVIC v1.1",
        "catchments_path": catchments.as_posix(),
        "catchments_sha256": sha256_file(catchments),
        "rivers_path": rivers.as_posix(),
        "rivers_sha256": sha256_file(rivers),
        "edge_semantics": "COMID to NextDownID; upstream segment to downstream segment",
    }
    graph = {
        "dataset": "PISCO-ARNOVIC v1.1", "directed": True, "node_key": "COMID",
        "edge_key": "NextDownID", "edge_semantics": provenance["edge_semantics"],
        "nodes": result["nodes"], "edges": result["edges"],
    }
    (output_dir / "network_graph.json").write_text(json.dumps(graph, indent=2) + "\\n", encoding="utf-8")
    audit["provenance"] = provenance
    (output_dir / "network_topology_audit.json").write_text(json.dumps(audit, indent=2) + "\\n", encoding="utf-8")

    lookup = {item["comid"]: item for item in result["nodes"]}
    with (output_dir / "network_edges.csv").open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.writer(stream)
        writer.writerow(["source_comid", "target_comid", "source_to_node", "target_from_node", "node_connection_valid"])
        for edge in result["edges"]:
            a, b = lookup[edge["source"]], lookup[edge["target"]]
            writer.writerow([a["comid"], b["comid"], a["to_node"], b["from_node"], a["to_node"] == b["from_node"]])

    fields = ["component_id", "segment_count", "headwater_count", "outlet_count",
              "outlet_comids", "headwater_comids", "single_outlet_valid"]
    with (output_dir / "component_inventory.csv").open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for item in result["component_inventory"]:
            writer.writerow({key: (";".join(item[key]) if key in {"outlet_comids", "headwater_comids"} else item[key]) for key in fields})

    summary = {
        "component_count": len(result["component_inventory"]),
        "total_segments": audit["node_count"],
        "single_outlet_components": sum(x["single_outlet_valid"] for x in result["component_inventory"]),
        "multiple_or_missing_outlet_components": sum(not x["single_outlet_valid"] for x in result["component_inventory"]),
        "largest_component_segments": result["component_inventory"][0]["segment_count"],
        "largest_component_share": result["component_inventory"][0]["segment_count"] / audit["node_count"],
        "topology_status": audit["topology_status"],
    }
    (output_dir / "component_inventory_summary.json").write_text(json.dumps(summary, indent=2) + "\\n", encoding="utf-8")

    report = (
        "# PISCO-ARNOVIC v1.1 — Network topology audit\\n\\n"
        f"- Nodes: {audit['node_count']}\\n- Directed edges: {audit['edge_count']}\\n"
        f"- Unresolved downstream references: {audit['unresolved_nextdown_count']}\\n"
        f"- Weak components: {audit['weak_component_count']}\\n- Headwaters: {audit['root_count']}\\n"
        f"- Outlets: {audit['outlet_count']}\\n- DAG: {audit['dag']}\\n"
        f"- Cyclic components: {audit['cyclic_scc_count']}\\n- Node-link mismatches: {audit['node_connection_mismatch_count']}\\n"
        f"- Exactly one outlet per component: {audit['all_components_single_outlet']}\\n"
        f"- Topology status: **{audit['topology_status']}**\\n\\n"
        "## Interpretation and limitations\\n\\n"
        "This checks internal identifier and directed-link consistency. It does not validate geometric line continuity, "
        "terrain-derived flow direction, hydrological realism, plant locations or plant-specific contributing catchments. "
        "A weakly connected component is not automatically a basin.\\n\\n"
        "PISCO-ARNOVIC streamflow is modelled output, not observed discharge. This audit does not authorize training admission.\\n\\n"
        f"Catchment GeoPackage SHA-256: {provenance['catchments_sha256']}\\n"
        f"River GeoPackage SHA-256: {provenance['rivers_sha256']}\\n"
    )
    (output_dir / "network_validation_report.md").write_text(report, encoding="utf-8")
    return {"audit": audit, "summary": summary, "output_dir": output_dir}


def main() -> int:
    args = build_parser().parse_args()
    result = run(args.catchments, args.rivers, args.output_dir)
    audit = result["audit"]
    print("=== PISCO-ARNOVIC NETWORK TOPOLOGY AUDIT ===")
    for key in ("node_count", "edge_count", "unresolved_nextdown_count", "self_loop_count",
                "node_connection_mismatch_count", "dag", "cyclic_scc_count", "weak_component_count",
                "root_count", "outlet_count", "max_outdegree", "all_components_single_outlet", "topology_status"):
        print(f"{key}: {audit[key]}")
    print(f"Artifacts: {result['output_dir']}")
    return 0 if audit["topology_status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
