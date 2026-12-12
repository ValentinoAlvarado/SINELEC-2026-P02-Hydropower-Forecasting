from __future__ import annotations
from collections import Counter, deque
from typing import Any, Iterable

class NetworkTopologyError(ValueError):
    """Invalid source identifiers or cross-layer network contract."""

def _id(value: Any) -> str | None:
    if value is None:
        return None
    value = str(value).strip()
    return value or None

def audit_network(rows: Iterable[tuple[Any, Any, Any, Any]], catchment_ids: Iterable[Any]) -> dict[str, Any]:
    """Audit (COMID, NextDownID, from_node, to_node) records.

    Directed edges point from upstream segments to downstream segments.
    """
    nodes: dict[str, dict[str, str | None]] = {}
    row_count = 0
    for raw_comid, raw_next, raw_from, raw_to in rows:
        row_count += 1
        comid = _id(raw_comid)
        if comid is None:
            raise NetworkTopologyError("River record has null/empty COMID.")
        if comid in nodes:
            raise NetworkTopologyError(f"Duplicate river COMID: {comid}")
        nodes[comid] = {"comid": comid, "next_down_id": _id(raw_next),
                        "from_node": _id(raw_from), "to_node": _id(raw_to)}
    if not nodes:
        raise NetworkTopologyError("River network contains no records.")
    catchments = {_id(value) for value in catchment_ids}
    catchments.discard(None)
    missing, extra = sorted(set(nodes) - catchments), sorted(catchments - set(nodes))
    if missing or extra:
        raise NetworkTopologyError(f"River/catchment COMID sets differ: missing={len(missing)}, extra={len(extra)}")

    edges, unresolved, mismatches, self_loops = [], [], [], []
    for source in sorted(nodes):
        record = nodes[source]
        target = record["next_down_id"]
        if target is None:
            unresolved.append({"source": source, "target": None, "reason": "NULL_OR_EMPTY"})
            continue
        if target not in nodes:
            unresolved.append({"source": source, "target": target, "reason": "TARGET_NOT_IN_NETWORK"})
            continue
        if source == target:
            self_loops.append(source)
        downstream = nodes[target]
        if record["to_node"] != downstream["from_node"]:
            mismatches.append({"source": source, "target": target,
                               "source_to_node": record["to_node"],
                               "target_from_node": downstream["from_node"]})
        edges.append((source, target))

    outgoing = {node: [] for node in nodes}
    incoming = {node: [] for node in nodes}
    undirected = {node: set() for node in nodes}
    for source, target in edges:
        outgoing[source].append(target)
        incoming[target].append(source)
        undirected[source].add(target)
        undirected[target].add(source)
    indegree = {node: len(incoming[node]) for node in nodes}
    outdegree = {node: len(outgoing[node]) for node in nodes}
    roots = sorted(node for node in nodes if indegree[node] == 0)
    outlets = sorted(node for node in nodes if outdegree[node] == 0)

    visited, components = set(), []
    for start in sorted(nodes):
        if start in visited:
            continue
        queue, members = deque([start]), []
        visited.add(start)
        while queue:
            current = queue.popleft()
            members.append(current)
            for neighbor in sorted(undirected[current]):
                if neighbor not in visited:
                    visited.add(neighbor)
                    queue.append(neighbor)
        components.append(sorted(members))
    components.sort(key=lambda group: (-len(group), group[0]))
    inventory = []
    for number, members in enumerate(components, 1):
        headwaters = sorted(node for node in members if indegree[node] == 0)
        component_outlets = sorted(node for node in members if outdegree[node] == 0)
        inventory.append({"component_id": f"PAC-{number:04d}", "segment_count": len(members),
            "headwater_count": len(headwaters), "outlet_count": len(component_outlets),
            "outlet_comids": component_outlets, "headwater_comids": headwaters,
            "members": members, "single_outlet_valid": len(component_outlets) == 1})

    # Kahn's algorithm detects cycles without recursive traversal depth limits.
    remaining = indegree.copy()
    queue = deque(sorted(node for node in nodes if remaining[node] == 0))
    processed = 0
    while queue:
        current = queue.popleft()
        processed += 1
        for target in outgoing[current]:
            remaining[target] -= 1
            if remaining[target] == 0:
                queue.append(target)
    residual = {node for node, degree in remaining.items() if degree > 0}
    cycles, globally_seen = [], set()
    for start in sorted(residual):
        if start in globally_seen:
            continue
        path, positions, current = [], {}, start
        while current is not None and current in residual and current not in globally_seen:
            if current in positions:
                cycles.append(path[positions[current]:])
                break
            positions[current] = len(path)
            path.append(current)
            current = outgoing[current][0] if outgoing[current] else None
        globally_seen.update(path)
    cycles.sort(key=lambda cycle: min(cycle))

    dag = processed == len(nodes)
    single_outlet = all(item["single_outlet_valid"] for item in inventory)
    max_outdegree_valid = max(outdegree.values(), default=0) <= 1
    passed = dag and not self_loops and not mismatches and single_outlet and max_outdegree_valid
    audit = {
        "source_river_rows": row_count, "node_count": len(nodes),
        "catchment_comid_count": len(catchments), "edge_count": len(edges),
        "unresolved_nextdown_count": len(unresolved), "unresolved_nextdown": unresolved,
        "self_loop_count": len(self_loops), "self_loops": self_loops,
        "node_connection_mismatch_count": len(mismatches), "node_connection_mismatches": mismatches,
        "root_count": len(roots), "roots": roots, "outlet_count": len(outlets), "outlets": outlets,
        "weak_component_count": len(components), "weak_component_sizes": [len(x) for x in components],
        "cyclic_scc_count": len(cycles), "cyclic_sccs": cycles,
        "cycle_residual_node_count": len(residual), "dag": dag, "kahn_processed_nodes": processed,
        "max_outdegree": max(outdegree.values(), default=0), "max_outdegree_valid": max_outdegree_valid,
        "all_components_single_outlet": single_outlet,
        "in_degree_distribution": dict(sorted(Counter(indegree.values()).items())),
        "out_degree_distribution": dict(sorted(Counter(outdegree.values()).items())),
        "topology_status": "PASS" if passed else "HOLD"}
    return {"nodes": [nodes[key] for key in sorted(nodes)],
            "edges": [{"source": a, "target": b} for a, b in edges],
            "component_inventory": inventory, "audit": audit}
