from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

import pytest

from scripts.prepare_phase3_static_silver import (
    RestoreError,
    _silver_cache_valid,
    stage_acquired_sources,
    write_ingestion_summary,
)


def _record(source_id: str, filename: str, payload: bytes) -> dict:
    return {
        "source_id": source_id,
        "filename": filename,
        "path_in_artifact": f"raw/external/{filename}",
        "bytes": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
        "source_url": "https://example.invalid/source",
        "retrieved_at_utc": "2026-12-08T00:00:00Z",
    }


def test_stages_existing_raw_files_without_network_or_overwrite(tmp_path):
    restore = tmp_path / "restore_phase3"
    restore.mkdir()
    contents = {
        "minem_capacity.xlsx": b"capacity bytes",
        "osinergmin.geojson": b"geojson bytes",
    }
    records = []
    for source_id, (filename, payload) in enumerate(contents.items(), start=1):
        (restore / filename).write_bytes(payload)
        records.append(_record(f"source_{source_id}", filename, payload))

    raw_dir = tmp_path / "data" / "raw" / "external"
    staged = stage_acquired_sources(
        {"source_files": records},
        search_roots=[restore],
        raw_dir=raw_dir,
    )

    assert len(staged) == 2
    assert all(item["status"] == "ACQUIRED_REUSED_NO_NETWORK" for item in staged)
    for filename, payload in contents.items():
        assert (raw_dir / filename).read_bytes() == payload

    # A second call reuses canonical RAW bytes.
    staged_again = stage_acquired_sources(
        {"source_files": records},
        search_roots=[restore],
        raw_dir=raw_dir,
    )
    assert all(item["local_source"] == "CANONICAL_RAW_REUSED" for item in staged_again)


def test_stages_source_from_existing_zip_without_extracting_archive(tmp_path):
    payload = b"restored source bytes"
    filename = "minem_capacity.csv"
    archive = tmp_path / "restore_phase3.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zipped:
        zipped.writestr(f"artifact/raw/external/{filename}", payload)

    raw_dir = tmp_path / "data" / "raw" / "external"
    staged = stage_acquired_sources(
        {"source_files": [_record("minem_capacity_1", filename, payload)]},
        search_roots=[archive],
        raw_dir=raw_dir,
    )

    assert (raw_dir / filename).read_bytes() == payload
    assert staged[0]["local_source"].startswith("STAGED_FROM:")
    assert "restore_phase3.zip!artifact/raw/external/" in staged[0]["local_source"]
    assert len(list(tmp_path.glob("*.zip"))) == 1


def test_existing_canonical_raw_with_wrong_hash_is_never_overwritten(tmp_path):
    raw_dir = tmp_path / "data" / "raw" / "external"
    raw_dir.mkdir(parents=True)
    (raw_dir / "minem_capacity.csv").write_bytes(b"local changed bytes")
    record = _record("minem_capacity_1", "minem_capacity.csv", b"official bytes")

    with pytest.raises(RestoreError, match="was not overwritten"):
        stage_acquired_sources(
            {"source_files": [record]},
            search_roots=[],
            raw_dir=raw_dir,
        )

    assert (raw_dir / "minem_capacity.csv").read_bytes() == b"local changed bytes"


def test_missing_source_reports_blocker_instead_of_redownloading(tmp_path):
    record = _record("missing_source", "missing.csv", b"not present")
    with pytest.raises(RestoreError, match="not found in existing local restores"):
        stage_acquired_sources(
            {"source_files": [record]},
            search_roots=[tmp_path],
            raw_dir=tmp_path / "data" / "raw" / "external",
        )


def test_static_silver_cache_checks_inputs_and_every_output_checksum(tmp_path):
    output_dir = tmp_path / "silver"
    output_dir.mkdir()
    output = output_dir / "silver.csv"
    output.write_text("record\n1\n", encoding="utf-8")
    output_sha = hashlib.sha256(output.read_bytes()).hexdigest()
    inputs = [{"source_id": "minem", "sha256": "a" * 64}]
    manifest = {
        "input_sha256_by_source_id": {"minem": "a" * 64},
        "output_files": [{
            "file": output.name,
            "bytes": output.stat().st_size,
            "sha256": output_sha,
        }],
    }
    (output_dir / "silver_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    assert _silver_cache_valid(output_dir, inputs)
    assert not _silver_cache_valid(
        output_dir, [{"source_id": "minem", "sha256": "b" * 64}]
    )

    output.write_text("tampered\n", encoding="utf-8")
    assert not _silver_cache_valid(output_dir, inputs)


def test_ingestion_summary_preserves_verified_source_hashes(tmp_path):
    payload = b"verified source"
    record = _record("minem_capacity_1", "capacity.csv", payload)
    destination = tmp_path / "multisource_ingestion_summary.json"
    write_ingestion_summary(
        {"storage": {"artifact_name": "artifact", "archive_sha256": "a" * 64}},
        [{
            "source_id": record["source_id"],
            "filename": record["filename"],
            "bytes": record["bytes"],
            "sha256": record["sha256"],
            "status": "ACQUIRED_REUSED_NO_NETWORK",
        }],
        destination,
    )
    summary = json.loads(destination.read_text(encoding="utf-8"))
    actual = summary["results"][0]["records"][0]
    assert actual["filename"] == "capacity.csv"
    assert actual["sha256"] == record["sha256"]
    assert summary["training_authorized"] is False
    assert summary["forecasting_authorized"] is False
