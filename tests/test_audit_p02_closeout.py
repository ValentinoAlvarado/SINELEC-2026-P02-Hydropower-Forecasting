from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

from scripts.audit_p02_closeout import audit_project, inspect_normalized_observations, inspect_target_approval


def _write_csv(path: Path, headers: list[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=headers)
        writer.writeheader()
        writer.writerows(rows)


def _register(root: Path) -> None:
    _write_csv(
        root / "data/reference/required_external_data_register.csv",
        ["requirement_id", "priority", "required_dataset", "current_evidence"],
        [
            {"requirement_id": "REQ-001", "priority": "P0", "required_dataset": "target", "current_evidence": "none"},
            {"requirement_id": "REQ-002", "priority": "P0", "required_dataset": "ANA flow", "current_evidence": "none"},
            {"requirement_id": "REQ-003", "priority": "P0", "required_dataset": "ANA level", "current_evidence": "none"},
            {"requirement_id": "REQ-004", "priority": "P0", "required_dataset": "COES hydro", "current_evidence": "none"},
            {"requirement_id": "REQ-005", "priority": "P0", "required_dataset": "rain", "current_evidence": "none"},
            {"requirement_id": "REQ-006", "priority": "P0", "required_dataset": "temperature", "current_evidence": "none"},
            {"requirement_id": "REQ-007", "priority": "P0", "required_dataset": "identity", "current_evidence": "none"},
            {"requirement_id": "REQ-008", "priority": "P0", "required_dataset": "basin", "current_evidence": "none"},
        ],
    )


def test_empty_project_fails_closed_and_does_not_authorize_training(tmp_path: Path):
    _register(tmp_path)
    report = audit_project(tmp_path)

    assert report["status"] == "HOLD_EXTERNAL_DATA_OR_EVIDENCE_REQUIRED"
    assert report["gates"]["gold_authorized"] is False
    assert report["gates"]["training_authorized"] is False
    assert report["gates"]["target_approved"] is False
    assert report["summary"]["p0"] == 8
    assert report["summary"]["held"] == 8


def test_normalized_observation_requires_matching_variable_and_complete_available_at(tmp_path: Path):
    csv_path = tmp_path / "data/interim/multisource/ana_snirh/STA-01/flow.csv"
    _write_csv(
        csv_path,
        ["station_id", "value", "unit", "observed_at", "available_at"],
        [{"station_id": "STA-01", "value": "12.3", "unit": "m3/s", "observed_at": "2025-01-01T00:00:00Z", "available_at": "2025-01-02T10:00:00Z"}],
    )
    digest = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    sidecar = csv_path.with_name("flow.manifest.json")
    sidecar.write_text(json.dumps({
        "source_id": "ana_snirh",
        "dataset_id": "ana_observed_streamflow",
        "station_id": "STA-01",
        "variable": "streamflow",
        "unit": "m3/s",
        "output": "data/interim/multisource/ana_snirh/STA-01/flow.csv",
        "output_sha256": digest,
    }), encoding="utf-8")

    result = inspect_normalized_observations(tmp_path, "ana", ("streamflow", "caudal"))

    assert result["series_count"] == 1
    assert result["rows"] == 1
    assert result["usable_for_causal_panel"] is True
    assert result["available_at_missing_rows"] == 0


def test_normalized_observation_with_missing_available_at_is_held(tmp_path: Path):
    csv_path = tmp_path / "data/interim/multisource/ana_snirh/STA-01/flow.csv"
    _write_csv(
        csv_path,
        ["station_id", "value", "unit", "observed_at", "available_at"],
        [{"station_id": "STA-01", "value": "12.3", "unit": "m3/s", "observed_at": "2025-01-01T00:00:00Z", "available_at": ""}],
    )
    digest = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    csv_path.with_name("flow.manifest.json").write_text(json.dumps({
        "source_id": "ana_snirh", "dataset_id": "ana_streamflow", "station_id": "STA-01",
        "variable": "streamflow", "unit": "m3/s", "output": str(csv_path), "output_sha256": digest,
    }), encoding="utf-8")

    result = inspect_normalized_observations(tmp_path, "ana", ("streamflow",))

    assert result["series_count"] == 1
    assert result["usable_for_causal_panel"] is False
    assert result["available_at_missing_rows"] == 1


def test_target_approval_requires_all_evidence_and_matching_artifact_hash(tmp_path: Path):
    artifact = tmp_path / "data/processed/target.csv"
    artifact.parent.mkdir(parents=True)
    artifact.write_text("canonical_unit_id,date,generation_energy_mwh\nU1,2025-01-01,10\n", encoding="utf-8")
    digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
    checks = {
        key: {"passed": True, "evidence_reference": f"evidence/{key}.pdf"}
        for key in (
            "physical_identity_verified", "measurement_quantity_verified", "unit_verified",
            "boundary_verified", "daily_coverage_verified", "availability_verified", "rights_review_passed",
        )
    }
    approval_path = tmp_path / "data/manifests/coes_daily_energy_approval.json"
    approval_path.parent.mkdir(parents=True)
    approval_path.write_text(json.dumps({
        "checks": checks, "reviewer": "reviewer-1", "reviewed_at": "2026-12-12T12:00:00Z",
        "target_artifact": {
            "path": "data/processed/target.csv", "sha256": digest, "source": "COES",
            "variable": "generation_energy_mwh", "unit": "MWh/day", "timezone": "America/Lima",
            "temporal_support": "[D 00:00, D+1 00:00)",
        },
    }), encoding="utf-8")

    result = inspect_target_approval(tmp_path)

    assert result["approved"] is True
    assert result["failed_checks"] == []


def test_target_approval_rejects_modified_target_artifact(tmp_path: Path):
    artifact = tmp_path / "data/processed/target.csv"
    artifact.parent.mkdir(parents=True)
    artifact.write_text("original", encoding="utf-8")
    checks = {
        key: {"passed": True, "evidence_reference": f"evidence/{key}.pdf"}
        for key in (
            "physical_identity_verified", "measurement_quantity_verified", "unit_verified",
            "boundary_verified", "daily_coverage_verified", "availability_verified", "rights_review_passed",
        )
    }
    approval_path = tmp_path / "data/manifests/coes_daily_energy_approval.json"
    approval_path.parent.mkdir(parents=True)
    approval_path.write_text(json.dumps({
        "checks": checks, "reviewer": "reviewer-1", "reviewed_at": "2026-12-12T12:00:00Z",
        "target_artifact": {
            "path": "data/processed/target.csv", "sha256": "0" * 64, "source": "COES",
            "variable": "generation_energy_mwh", "unit": "MWh/day", "timezone": "America/Lima",
            "temporal_support": "[D 00:00, D+1 00:00)",
        },
    }), encoding="utf-8")

    result = inspect_target_approval(tmp_path)

    assert result["approved"] is False
    assert result["artifact_sha256_verified"] is False