from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from scripts.restore_p02_action_artifacts import (
    ArtifactRestoreError,
    restore_archive,
)


def test_restore_archive_maps_artifact_root_and_is_idempotent(tmp_path):
    archive = tmp_path / "artifact.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED) as output:
        output.writestr("raw/ana/station.csv", "station_id,value\nA,1\n")
        output.writestr("interim/ana/station_candidates.csv", "station_id\nA\n")
        output.writestr("manifests/ana/manifest.json", "{}\n")
        output.writestr("unrelated/readme.txt", "ignore\n")
    first = restore_archive(
        archive, tmp_path / "repo", prefixes=("raw/", "interim/", "manifests/")
    )
    assert first["restored_file_count"] == 3
    assert (tmp_path / "repo/data/raw/ana/station.csv").is_file()
    second = restore_archive(
        archive, tmp_path / "repo", prefixes=("raw/", "interim/", "manifests/")
    )
    assert second["identical_file_count"] == 3


def test_restore_archive_refuses_to_overwrite_conflicting_raw(tmp_path):
    archive = tmp_path / "artifact.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED) as output:
        output.writestr("raw/pisco/source.nc", b"artifact-bytes")
    target = tmp_path / "repo/data/raw/pisco/source.nc"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"different-local-raw")
    with pytest.raises(ArtifactRestoreError, match="conflicts"):
        restore_archive(archive, tmp_path / "repo", prefixes=("raw/",))
    assert target.read_bytes() == b"different-local-raw"


def test_restore_archive_rejects_zip_path_traversal(tmp_path):
    archive = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED) as output:
        output.writestr("../outside.txt", "malicious")
    with pytest.raises(ArtifactRestoreError, match="Unsafe ZIP member"):
        restore_archive(archive, tmp_path / "repo", prefixes=("raw/",))



def test_restore_archive_preserves_conflicting_interim_and_restores_other_members(tmp_path):
    archive = tmp_path / "artifact.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED) as output:
        output.writestr("interim/coes/technical_sheets/summary.csv", "artifact-version\n")
        output.writestr("raw/ana/stations.csv", "station_id,value\nA,2\n")
    target = tmp_path / "repo/data/interim/coes/technical_sheets/summary.csv"
    target.parent.mkdir(parents=True)
    target.write_text("local-reviewed-version\n", encoding="utf-8")

    result = restore_archive(
        archive, tmp_path / "repo", prefixes=("raw/", "interim/", "manifests/")
    )

    assert target.read_text(encoding="utf-8") == "local-reviewed-version\n"
    assert (tmp_path / "repo/data/raw/ana/stations.csv").is_file()
    assert result["restored_file_count"] == 1
    assert result["conflict_file_count"] == 1
    assert result["conflicts"][0]["resolution"] == "LOCAL_FILE_PRESERVED_ARTIFACT_MEMBER_SKIPPED"


def test_raw_conflict_is_preflighted_before_any_archive_member_is_restored(tmp_path):
    archive = tmp_path / "artifact.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED) as output:
        output.writestr("raw/ana/conflict.csv", "artifact\n")
        output.writestr("raw/ana/new.csv", "new\n")
    conflict = tmp_path / "repo/data/raw/ana/conflict.csv"
    conflict.parent.mkdir(parents=True)
    conflict.write_text("local\n", encoding="utf-8")

    with pytest.raises(ArtifactRestoreError, match="No files from this archive were restored"):
        restore_archive(archive, tmp_path / "repo", prefixes=("raw/",))

    assert not (tmp_path / "repo/data/raw/ana/new.csv").exists()
    assert conflict.read_text(encoding="utf-8") == "local\n"



def test_restore_archive_refreshes_verified_ana_derived_file_and_keeps_other_conflicts(
    tmp_path,
):
    archive = tmp_path / "artifact.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED) as output:
        output.writestr(
            "interim/ana/hydrographic_units/ana_hydrographic_units_idep_candidate_aois.geojson",
            '{"type":"FeatureCollection","features":[{"id":"new-official"}]}\n',
        )
        output.writestr(
            "interim/coes/technical_sheets/coes_hydro_equipment_long.csv",
            "artifact-coes-table\n",
        )

    root = tmp_path / "repo"
    ana_target = (
        root / "data/interim/ana/hydrographic_units/"
        "ana_hydrographic_units_idep_candidate_aois.geojson"
    )
    ana_target.parent.mkdir(parents=True)
    ana_target.write_text('{"type":"FeatureCollection","features":[{"id":"local-invalid"}]}\n')
    old_ana_bytes = ana_target.read_bytes()
    import hashlib
    old_ana_hash = hashlib.sha256(old_ana_bytes).hexdigest()

    coes_target = root / "data/interim/coes/technical_sheets/coes_hydro_equipment_long.csv"
    coes_target.parent.mkdir(parents=True)
    coes_target.write_text("local-reviewed-coes-table\n")

    result = restore_archive(
        archive, root, prefixes=("raw/", "interim/", "manifests/")
    )

    assert b"new-official" in ana_target.read_bytes()
    backup = root / result["backed_up_replacements"][0]["backup_path"]
    assert backup.read_bytes() == old_ana_bytes
    assert result["backed_up_replacement_count"] == 1
    assert result["backed_up_replacements"][0]["backup_sha256"] == old_ana_hash
    assert coes_target.read_text() == "local-reviewed-coes-table\n"
    assert result["conflict_file_count"] == 1
    assert result["conflicts"][0]["path"].endswith("coes_hydro_equipment_long.csv")
