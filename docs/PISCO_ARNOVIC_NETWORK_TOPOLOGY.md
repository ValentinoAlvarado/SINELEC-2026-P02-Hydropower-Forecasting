# PISCO-ARNOVIC v1.1 — Hydrographic network topology

## Purpose

This workflow creates a reproducible, fail-closed topology audit for the river-network and catchment GeoPackages distributed with PISCO-ARNOVIC v1.1. It is a data-validation step, not hydrological calibration or plant-to-basin assignment.

## Graph contract

- Node key: COMID.
- Directed edge: COMID to NextDownID.
- Edge orientation: upstream segment to downstream segment.
- Cross-layer polygon association: exact COMID equality.
- Node continuity: source to_node must equal downstream from_node.
- Null or out-of-network NextDownID values are reported as unresolved; no target is inferred.

## Validation

The audit reports unresolved downstream references, self-loops, node-link mismatches, weakly connected components, headwaters, outlets, degree distributions and directed cycles. Kahn's topological algorithm detects cycles without recursive traversal depth limits.

A topology PASS requires an acyclic graph, no self-loops, no node-link mismatches, maximum out-degree no greater than one, and exactly one terminal outlet in every weakly connected component. PASS means internal topology checks passed only. A weakly connected component is not automatically a hydrological basin.

## Run

From the repository root with the project environment active:

    python scripts/audit_pisco_arnovic_network.py

Optional input and output paths are available through --catchments, --rivers and --output-dir. The script uses Python's standard library and does not require GeoPandas, Shapely, NetworkX or GIS binaries.

## Outputs (local, not committed)

- network_graph.json
- network_topology_audit.json
- network_edges.csv
- component_inventory.csv
- component_inventory_summary.json
- network_validation_report.md

Derived outputs are intentionally excluded from version control because they are generated from local RAW GeoPackages. The code, tests and runbook are versioned.

## Scientific limitations and gates

1. Attribute-level node continuity does not prove geometric line endpoint coincidence or terrain-consistent flow direction.
2. Weakly connected components are not necessarily hydrological basins.
3. A component outlet is not automatically a generating-plant intake, powerhouse or discharge point.
4. Plant-to-COMID association requires authoritative coordinates, CRS checks, spatial tolerance analysis and documentary evidence. Ambiguous candidates remain HOLD.
5. Upstream catchment aggregation requires a validated plant-to-network crosswalk.
6. PISCO-ARNOVIC flow is modelled discharge, not observed streamflow. Negative values and calibration limitations remain subject to the source manifest review gate. This audit does not authorize Gold or training admission.
7. Historical forecasting covariates require vintage and availability evidence.

## Tests

    pytest tests/test_pisco_arnovic_network_topology.py -q

Synthetic tests cover convergent drainage, disconnected components, cycles, node-link mismatches, duplicate identifiers and cross-layer COMID integrity.
