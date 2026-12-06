import json

from scripts.probe_coes_generation_snapshot_diff import compare_snapshots


def _snapshot(label, rows):
    indexed = {}
    for row in rows:
        identity = (
            str(row.get("Ptomedicodi", "")),
            str(row.get("TptoMediCodi", "")),
            str(row.get("tipoinfocodidesc", "")),
            str(row.get("tptomedinomb", "")),
        )
        indexed.setdefault(identity, []).append(row)
    return {"label": label, "rows_by_identity": indexed}


def test_detects_added_removed_points_and_interval_vector_changes():
    first = _snapshot("jan", [
        {"Ptomedicodi": "A", "TptoMediCodi": 1, "tipoinfocodidesc": "ACTIVE",
         "tptomedinomb": "Plant A", "h1": 1},
        {"Ptomedicodi": "B", "TptoMediCodi": 1, "tipoinfocodidesc": "ACTIVE",
         "tptomedinomb": "Plant B", "h1": 2},
    ])
    second = _snapshot("jun", [
        {"Ptomedicodi": "A", "TptoMediCodi": 1, "tipoinfocodidesc": "ACTIVE",
         "tptomedinomb": "Plant A", "h1": 3},
        {"Ptomedicodi": "C", "TptoMediCodi": 1, "tipoinfocodidesc": "ACTIVE",
         "tptomedinomb": "Plant C", "h1": 4},
    ])
    result = compare_snapshots([first, second])
    diff = result["comparisons"][0]
    assert diff["added_identity_count"] == 1
    assert diff["removed_identity_count"] == 1
    assert diff["changed_interval_vector_count"] == 1
    assert result["assessment"]["training_ready"] is False


def test_identical_snapshot_does_not_claim_temporal_semantics():
    row = {"Ptomedicodi": "A", "TptoMediCodi": 1,
           "tipoinfocodidesc": "ACTIVE", "tptomedinomb": "Plant A", "h1": 1}
    result = compare_snapshots([_snapshot("jan", [row]), _snapshot("jun", [row])])
    assert result["comparisons"][0]["changed_interval_vector_count"] == 0
    assert result["assessment"]["timestamp_semantics"] == "NOT ESTABLISHED"
