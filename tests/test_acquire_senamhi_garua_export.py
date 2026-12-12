from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from scripts.acquire_senamhi_garua_export import (
    GaruaAcquisitionError,
    acquire,
)


def _metadata(path: Path, *, station_id: str = "108047") -> Path:
    payload = {
        "station_id": station_id,
        "station_name": "ESTACION PRUEBA",
        "basin_id": "UNRESOLVED",
        "variable": "precipitation",
        "declared_unit": "mm",
        "declared_frequency": "daily",
        "source_timezone": "America/Lima",
        "requested_start": "2020-01-01",
        "requested_end": "2021-12-31",
        "date_column": "Fecha",
        "source_url": "https://observatorio.senamhi.gob.pe/investigadores/",
        "license_status": "SENAMHI_SOURCE_TERMS_NOT_YET_VERIFIED",
        "terms_reference": "https://observatorio.senamhi.gob.pe/investigadores/interoperabilidad/guia/",
        "period_evidence": "Garua CSV date field",
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _fake_runner(command, *, env, cwd, check, timeout):
    output = Path(env["GARUA_OUTPUT_DIR"])
    output.mkdir(parents=True, exist_ok=True)
    (output / "ESTACION-2020-2021.csv").write_text(
        "Fecha;Precipitacion\n01/01/2020;0.0\n02/01/2020;T\n31/12/2021;4.2\n",
        encoding="utf-8",
    )
    return subprocess.CompletedProcess(command, 0)


def test_garua_download_is_registered_immutably_with_actual_received_period(tmp_path):
    metadata = _metadata(tmp_path / "request.json")

    result = acquire(
        station_id="108047",
        metadata_path=metadata,
        output_root=tmp_path / "repository",
        executable_lookup=lambda _: "garua",
        runner=_fake_runner,
    )

    assert result["status"] == "ACQUIRED_RAW"
    assert result["received_period"] == {
        "start": "2020-01-01",
        "end": "2021-12-31",
    }
    assert result["row_count"] == 3
    raw_path = tmp_path / "repository" / result["raw"]["relative_path"]
    assert raw_path.is_file()
    assert raw_path.read_text(encoding="utf-8").startswith("Fecha;Precipitacion")
    manifest_path = tmp_path / "repository" / result["manifest_path"]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["access_method"] == "GARUA_0.32.0_LOCAL_BROWSER_INTERACTIVE_DOWNLOAD"
    assert manifest["availability"]["status"] == "NOT_ESTABLISHED"
    assert manifest["rights"]["license_status"] == "SENAMHI_SOURCE_TERMS_NOT_YET_VERIFIED"
    assert manifest["scientific_use_status"] == "HOLD"
    assert manifest["training_authorized"] is False


def test_garua_request_station_must_match_reviewed_metadata(tmp_path):
    metadata = _metadata(tmp_path / "request.json", station_id="108047")

    with pytest.raises(GaruaAcquisitionError, match="does not match"):
        acquire(
            station_id="999999",
            metadata_path=metadata,
            output_root=tmp_path / "repository",
            executable_lookup=lambda _: "garua",
            runner=_fake_runner,
        )


def test_garua_must_be_installed_on_local_machine(tmp_path):
    metadata = _metadata(tmp_path / "request.json")

    with pytest.raises(GaruaAcquisitionError, match="Install it locally"):
        acquire(
            station_id="108047",
            metadata_path=metadata,
            output_root=tmp_path / "repository",
            executable_lookup=lambda _: None,
            runner=_fake_runner,
        )


def test_garua_must_return_exactly_one_csv_for_one_station_period(tmp_path):
    metadata = _metadata(tmp_path / "request.json")

    def two_csv_runner(command, *, env, cwd, check, timeout):
        output = Path(env["GARUA_OUTPUT_DIR"])
        output.mkdir(parents=True, exist_ok=True)
        for name in ("first.csv", "second.csv"):
            (output / name).write_text(
                "Fecha;Precipitacion\n01/01/2020;1.0\n",
                encoding="utf-8",
            )
        return subprocess.CompletedProcess(command, 0)

    with pytest.raises(GaruaAcquisitionError, match="exactly one CSV"):
        acquire(
            station_id="108047",
            metadata_path=metadata,
            output_root=tmp_path / "repository",
            executable_lookup=lambda _: "garua",
            runner=two_csv_runner,
        )
