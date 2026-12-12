from __future__ import annotations

import io
import zipfile

import pytest

from scripts.acquire_ana_hydrographic_units import (
    AcquisitionError,
    _safe_extract_components,
)


def _archive(names: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in names.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def test_extracts_one_complete_shapefile_component_set():
    payload = _archive({
        "UnidadesHidrograficas/uh.shp": b"shp",
        "UnidadesHidrograficas/uh.shx": b"shx",
        "UnidadesHidrograficas/uh.dbf": b"dbf",
        "UnidadesHidrograficas/uh.prj": b"prj",
        "UnidadesHidrograficas/uh.cpg": b"UTF-8",
    })

    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        components = _safe_extract_components(archive)

    assert set(components) == {".shp", ".shx", ".dbf", ".prj", ".cpg"}
    assert components[".shp"] == b"shp"


def test_rejects_archive_path_traversal():
    payload = _archive({
        "../outside/uh.shp": b"shp",
        "../outside/uh.shx": b"shx",
        "../outside/uh.dbf": b"dbf",
        "../outside/uh.prj": b"prj",
    })

    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        with pytest.raises(AcquisitionError, match="Unsafe path"):
            _safe_extract_components(archive)


def test_rejects_archive_with_multiple_complete_shapefile_sets():
    payload = _archive({
        "one/uh.shp": b"shp",
        "one/uh.shx": b"shx",
        "one/uh.dbf": b"dbf",
        "one/uh.prj": b"prj",
        "two/uh2.shp": b"shp",
        "two/uh2.shx": b"shx",
        "two/uh2.dbf": b"dbf",
        "two/uh2.prj": b"prj",
    })

    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        with pytest.raises(AcquisitionError, match="exactly one complete shapefile"):
            _safe_extract_components(archive)
