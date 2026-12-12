from __future__ import annotations

import pandas as pd
import pytest

from hydropower_forecasting.data.static_multisource_silver import (
    StaticSilverError,
    build_capacity_silver,
    build_company_directory_silver,
    build_osinergmin_silver,
    normalize_name,
)


def test_normalize_name_removes_accents_and_punctuation():
    assert normalize_name("C.H. Cañón del Pato S.A.") == "C H CANON DEL PATO S A"


def test_capacity_silver_does_not_infer_capacity_unit_or_validity():
    source = pd.DataFrame([{
        "TIPO_DE_MERCADO": "Mercado Libre",
        "NOMBRE_DE_EMPRESA": "Empresa A",
        "ORIGEN": "Hidraúlico",
        "TIPO_DE_SISTEMA": "Interconectado",
        "NOMBRE_DE_CENTRAL": "Central A",
        "POTENCIA_INSTALADA": "12.5",
    }])
    silver = build_capacity_silver(source, source_file="capacity.xlsx", source_sha256="abc")
    assert silver.loc[0, "capacity_value_source"] == 12.5
    assert bool(silver.loc[0, "is_hydraulic_source_label"])
    assert silver.loc[0, "capacity_unit_status"] == "UNVERIFIED_SOURCE_COLUMN_HAS_NO_UNIT"
    assert silver.loc[0, "validity_period_status"] == "NOT_PROVIDED_BY_SOURCE"
    assert silver.loc[0, "identity_status"] == "UNVERIFIED"


def test_company_directory_silver_redacts_contact_fields():
    source = pd.DataFrame([{
        "NO_DOCUMENTO": "20100000001",
        "EMPRESA": "Empresa A",
        "FUENTE": "MINERAS",
        "EMAIL": "private@example.org",
        "DOMICILIO": "Some address",
        "REPRESENTANTE": "Person",
        "TELEFONO": "999999999",
    }])
    silver = build_company_directory_silver(source, source_file="directory.xlsx", source_sha256="abc")
    assert not {"EMAIL", "DOMICILIO", "REPRESENTANTE", "TELEFONO"}.intersection(silver.columns)
    assert bool(silver.loc[0, "contact_fields_redacted"])
    assert silver.loc[0, "identity_status"] == "UNVERIFIED_NOT_GENERATOR_REGISTER"


def test_osinergmin_silver_keeps_vintage_and_current_status_unverified():
    payload = {
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "id": 1,
            "geometry": {"type": "Point", "coordinates": [-75.0, -10.0]},
            "properties": {
                "OBJECTID": 1, "EMPRESA": "Empresa A", "NOMBRE": "Central A",
                "TIPO_CENTRAL": "CENTRAL HIDROELECTRICA", "TIPO_SISTEMA": "I",
                "LATITUD": -10.0, "LONGITUD": -75.0, "POT_INST": 1234,
                "POT_EFEC": None, "CAUDAL_M3": None, "SALTO": "12",
                "PUEST_OPER": 1735689600000, "ESTADO": "ES",
            },
        }],
    }
    silver = build_osinergmin_silver(payload, source_file="inventory.geojson", source_sha256="abc")
    assert silver.loc[0, "put_into_operation_date_utc"] == "2025-01-01"
    assert silver.loc[0, "source_vintage"].startswith("2014")
    assert silver.loc[0, "installed_capacity_status"] == "HOLD_SCALE_RECONCILIATION"
    assert silver.loc[0, "current_operational_validity"] == "NOT_ESTABLISHED"
    assert silver.loc[0, "rights_status"] == "HOLD_FOR_REUSE_REVIEW"


def test_osinergmin_requires_feature_collection():
    with pytest.raises(StaticSilverError):
        build_osinergmin_silver({}, source_file="bad.geojson", source_sha256="abc")
