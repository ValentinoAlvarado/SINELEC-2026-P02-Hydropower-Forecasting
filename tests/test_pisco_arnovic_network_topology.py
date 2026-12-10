from __future__ import annotations
import pytest
from hydropower_forecasting.hydrology.network_topology import NetworkTopologyError, audit_network

def test_convergent_network_is_dag_with_one_outlet() -> None:
    result = audit_network([("A", "C", "1", "3"), ("B", "C", "2", "3"), ("C", None, "3", "4")], ["A", "B", "C"])
    audit = result["audit"]
    assert audit["dag"] is True
    assert audit["edge_count"] == 2
    assert audit["root_count"] == 2
    assert audit["outlet_count"] == 1
    assert audit["weak_component_count"] == 1
    assert audit["all_components_single_outlet"] is True
    assert audit["topology_status"] == "PASS"

def test_disconnected_components_are_reported_separately() -> None:
    result = audit_network([("A", None, "1", "2"), ("B", None, "3", "4")], ["A", "B"])
    assert result["audit"]["weak_component_count"] == 2
    assert result["audit"]["outlet_count"] == 2
    assert result["audit"]["topology_status"] == "PASS"

def test_directed_cycle_is_detected() -> None:
    result = audit_network([("A", "B", "1", "2"), ("B", "A", "2", "1")], ["A", "B"])
    assert result["audit"]["dag"] is False
    assert result["audit"]["cyclic_scc_count"] == 1
    assert result["audit"]["topology_status"] == "HOLD"

def test_node_link_mismatch_causes_hold() -> None:
    result = audit_network([("A", "B", "1", "9"), ("B", None, "2", "3")], ["A", "B"])
    assert result["audit"]["node_connection_mismatch_count"] == 1
    assert result["audit"]["topology_status"] == "HOLD"

def test_duplicate_comid_fails_closed() -> None:
    with pytest.raises(NetworkTopologyError, match="Duplicate river COMID"):
        audit_network([("A", None, "1", "2"), ("A", None, "2", "3")], ["A"])

def test_river_and_catchment_comid_sets_must_match() -> None:
    with pytest.raises(NetworkTopologyError, match="COMID sets differ"):
        audit_network([("A", None, "1", "2")], ["B"])
