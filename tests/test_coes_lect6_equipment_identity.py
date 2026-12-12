from scripts.audit_coes_lect6_equipment import flatten_payload, get_casefold, records
from scripts.build_coes_hydro_parent_child_crosswalk import get, norm_key, unwrap_equipment


def test_records_unwraps_collection_and_ignores_reference_rows():
    payload = {"d": [{"Ptomedicodi": 10, "Equicodi": 100}, {"$ref": "1"}]}
    assert records(payload) == [{"Ptomedicodi": 10, "Equicodi": 100}]


def test_get_casefold_is_case_insensitive():
    assert get_casefold({"CodigoEquipo": 123}, "codigoequipo") == 123


def test_flatten_payload_preserves_nested_field_paths():
    assert flatten_payload({"Equipo": {"Codigo": 123, "Nombre": "Turbina"}}) == {
        "Equipo.Codigo": 123,
        "Equipo.Nombre": "Turbina",
    }


def test_norm_key_ignores_punctuation_and_get_matches_normalized_key():
    assert norm_key("Equi-codi") == "equicodi"
    assert get({"Equi-codi": 123}, "EQUICODI") == 123


def test_unwrap_equipment_recursively_extracts_and_deduplicates_equipment():
    payload = {
        "d": [
            {
                "EQUICODI": 100,
                "EQUINOMB": "Central",
                "children": [{"Equicodi": 101, "EQUINOMB": "Unidad 1"}],
            },
            {"$ref": "1"},
        ]
    }
    rows = unwrap_equipment(payload)
    codes = {str(row.get("EQUICODI", row.get("Equicodi"))) for row in rows}
    assert codes == {"100", "101"}
