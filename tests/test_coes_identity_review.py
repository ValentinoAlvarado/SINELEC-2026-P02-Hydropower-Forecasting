from __future__ import annotations

from pathlib import Path

import pandas as pd
import yaml

from hydropower_forecasting.data.coes_identity_review import build_identity_review


def _write_inputs(tmp_path):
    screening = tmp_path / "screening.csv"
    crosswalk = tmp_path / "crosswalk.csv"
    rules = tmp_path / "rules.yaml"

    pd.DataFrame([
        {
            "source_series_id": "s_mro1", "source_series_label_candidate": "ELECTROPERU -MRO1",
            "review_cohort": "A1_FULL_SPAN_COMPLETE", "complete_days": 3226,
            "profiled_days": 3226, "complete_day_share": 1.0, "negative_intervals": 0,
            "identity_status": "UNVERIFIED", "crosswalk_status": "UNMAPPED",
        },
        {
            "source_series_id": "s_bess", "source_series_label_candidate": "HUAURA POWER GROUP -BESS-YARUCAYA",
            "review_cohort": "X_BESS_SIGNED_POWER", "complete_days": 1000,
            "profiled_days": 1000, "complete_day_share": 1.0, "negative_intervals": 100,
            "identity_status": "UNVERIFIED", "crosswalk_status": "UNMAPPED",
        },
        {
            "source_series_id": "s_yarucaya1", "source_series_label_candidate": "HUAURA POWER GROUP -YARUCAYAG1",
            "review_cohort": "A1_FULL_SPAN_COMPLETE", "complete_days": 3226,
            "profiled_days": 3226, "complete_day_share": 1.0, "negative_intervals": 0,
            "identity_status": "UNVERIFIED", "crosswalk_status": "UNMAPPED",
        },
        {
            "source_series_id": "s_unknown", "source_series_label_candidate": "UNKNOWN HYDRO LABEL",
            "review_cohort": "B_PARTIAL_HISTORY", "complete_days": 10,
            "profiled_days": 20, "complete_day_share": 0.5, "negative_intervals": 0,
            "identity_status": "UNVERIFIED", "crosswalk_status": "UNMAPPED",
        },
    ]).to_csv(screening, index=False)

    mantaro_group = "ELECTROPERU -MRO1..MRO7"
    yarucaya_group = "HUAURA POWER GROUP -YARUCAYAG1/G2; BESS-YARUCAYA"
    pd.DataFrame([
        {
            "candidate_group": mantaro_group, "screening_rows": 7,
            "screening_result": "2018-01-01 to 2026-10-31",
            "COES_evidence": "COES technical sheet: C.H. Mantaro, ELECTROPERU, 7 units, code 277",
            "assessment": "Central/company/unit count corroborated; suffix and meter unresolved",
            "source_url": "https://example.org/mantaro",
        },
        {
            "candidate_group": yarucaya_group, "screening_rows": 3,
            "screening_result": "Hydro G1/G2 and BESS separated",
            "COES_evidence": "COES event report distinguishes hydro plant and solar/BESS assets",
            "assessment": "Technology-level corroboration; exact meter/unit mapping remains pending",
            "source_url": "https://example.org/yarucaya",
        },
    ]).to_csv(crosswalk, index=False)

    config = {
        "policy": {"fuzzy_matching": False},
        "rules": [
            {
                "rule_id": "MANTARO_MRO",
                "candidate_group": mantaro_group,
                "label_regex": r"(?=.*ELECTROPERU)(?=.*\bMRO\s*[-_]?\s*[1-7]\b)",
                "technology_candidate": "HYDRO",
                "review_action": "Verify official unit mapping",
            },
            {
                "rule_id": "YARUCAYA_HYDRO",
                "candidate_group": yarucaya_group,
                "label_regex": r"(?=.*HUAURA)(?=.*YARUCAYA)(?!.*\bBESS\b)(?=.*YARUCAYA\s*[-_]?\s*G?[12]\b)",
                "technology_candidate": "HYDRO",
                "review_action": "Verify hydro G1/G2 identity",
            },
            {
                "rule_id": "YARUCAYA_BESS",
                "candidate_group": yarucaya_group,
                "label_regex": r"(?=.*HUAURA)(?=.*YARUCAYA)(?=.*\bBESS\b)",
                "technology_candidate": "BESS",
                "review_action": "Keep BESS separate",
            },
        ],
    }
    rules.write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf-8")
    return screening, crosswalk, rules


def test_documentary_label_match_remains_unverified_and_bess_is_separate(tmp_path):
    screening, crosswalk, rules = _write_inputs(tmp_path)
    output = tmp_path / "out"

    report = build_identity_review(screening, crosswalk, rules, output)

    rows = pd.read_csv(
        output / "P02_COES_identity_review_candidates.csv",
        keep_default_na=False,
    )
    mro = rows.loc[rows["source_series_id"].eq("s_mro1")].iloc[0]
    bess = rows.loc[rows["source_series_id"].eq("s_bess")].iloc[0]
    yarucaya = rows.loc[rows["source_series_id"].eq("s_yarucaya1")].iloc[0]
    unknown = rows.loc[rows["source_series_id"].eq("s_unknown")].iloc[0]

    assert mro["identity_review_status"] == "HOLD_HYDRO_CENTRAL_GROUP_CANDIDATE_NOT_METER_VERIFIED"
    assert mro["plant_id"] == ""
    assert mro["unit_id"] == ""
    assert mro["gold_authorized"] in (False, 0, "False")
    assert bess["identity_review_status"] == "HOLD_BESS_TECHNOLOGY_CANDIDATE_KEEP_SEPARATE"
    assert bess["technology_candidate"] == "BESS"
    assert yarucaya["identity_review_status"] == "HOLD_HYDRO_CENTRAL_GROUP_CANDIDATE_NOT_METER_VERIFIED"
    assert yarucaya["technology_candidate"] == "HYDRO"
    assert unknown["identity_review_status"] == "HOLD_NO_DOCUMENTARY_GROUP_MATCH"
    assert report["candidate_series_count"] == 4
    assert report["physical_meter_identity_verified"] is False
    assert report["training_authorized"] is False


def test_configured_rule_must_reference_documented_crosswalk_group(tmp_path):
    screening, crosswalk, rules = _write_inputs(tmp_path)
    config = yaml.safe_load(rules.read_text(encoding="utf-8"))
    config["rules"][0]["candidate_group"] = "NONEXISTENT GROUP"
    rules.write_text(yaml.safe_dump(config), encoding="utf-8")

    try:
        build_identity_review(screening, crosswalk, rules, tmp_path / "out")
    except ValueError as exc:
        assert "absent from the official crosswalk sample" in str(exc)
    else:
        raise AssertionError("Expected missing evidence group to be rejected")

def test_repository_identity_rules_reference_documented_crosswalk_groups():
    """Keep production regex rules synchronized with the documentary CSV keys."""
    root = Path(__file__).resolve().parents[1]
    crosswalk_path = root / "data" / "reference" / "coes_official_crosswalk_sample_2026-12-08.csv"
    rules_path = root / "configs" / "coes_series_identity_candidate_rules.yaml"

    crosswalk = pd.read_csv(crosswalk_path, keep_default_na=False)
    config = yaml.safe_load(rules_path.read_text(encoding="utf-8"))

    documented_groups = set(crosswalk["candidate_group"].astype(str))
    configured_groups = {
        str(rule["candidate_group"]) for rule in config["rules"]
    }

    assert configured_groups <= documented_groups, (
        "Identity rules reference candidate_group values absent from the "
        f"official crosswalk sample: {sorted(configured_groups - documented_groups)}"
    )

