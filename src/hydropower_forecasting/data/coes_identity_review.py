"""Build a conservative evidence-backed review queue for COES series identity.

Label patterns only shortlist candidates against a documented crosswalk sample.
They do not resolve a physical meter, generating unit, plant or metering boundary.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from pathlib import Path
from typing import Any

import pandas as pd
import yaml


SCREENING_REQUIRED = {
    "source_series_id",
    "source_series_label_candidate",
    "review_cohort",
    "complete_days",
    "profiled_days",
    "complete_day_share",
    "negative_intervals",
    "identity_status",
    "crosswalk_status",
}
CROSSWALK_REQUIRED = {
    "candidate_group",
    "screening_rows",
    "screening_result",
    "COES_evidence",
    "assessment",
    "source_url",
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _normalise(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return " ".join(text.upper().strip().split())


def _read_csv(path: Path, required: set[str], name: str) -> pd.DataFrame:
    if not path.is_file():
        raise FileNotFoundError(f"Missing {name}: {path}")
    frame = pd.read_csv(path, low_memory=False, keep_default_na=False)
    absent = sorted(required - set(frame.columns))
    if absent:
        raise ValueError(f"{name} missing columns: {absent}")
    return frame


def _load_rules(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise FileNotFoundError(f"Missing identity rule configuration: {path}")
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(config, dict) or not isinstance(config.get("rules"), list):
        raise ValueError("Identity rule configuration must contain a 'rules' list.")
    rules = config["rules"]
    seen_ids: set[str] = set()
    for rule in rules:
        if not isinstance(rule, dict):
            raise ValueError(f"Invalid identity rule: {rule!r}")
        for key in ("rule_id", "candidate_group", "label_regex", "technology_candidate"):
            if not rule.get(key):
                raise ValueError(f"Identity rule is missing {key}: {rule!r}")
        if rule["rule_id"] in seen_ids:
            raise ValueError(f"Duplicate identity rule_id: {rule['rule_id']}")
        seen_ids.add(rule["rule_id"])
        try:
            re.compile(str(rule["label_regex"]), flags=re.IGNORECASE)
        except re.error as exc:
            raise ValueError(f"Invalid regex in rule {rule['rule_id']}: {exc}") from exc
    return rules


def build_identity_review(
    screening_path: str | Path,
    crosswalk_path: str | Path,
    rules_path: str | Path,
    output_dir: str | Path,
) -> dict[str, Any]:
    """Create a per-series documentary review queue without promoting identities."""
    screening_path = Path(screening_path).expanduser().resolve()
    crosswalk_path = Path(crosswalk_path).expanduser().resolve()
    rules_path = Path(rules_path).expanduser().resolve()
    repository_root = Path(__file__).resolve().parents[3]
    builder_module_path = Path(__file__).resolve()
    builder_cli_path = repository_root / "scripts/build_coes_identity_review.py"
    output = Path(output_dir).expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)

    screening = _read_csv(screening_path, SCREENING_REQUIRED, "series prioritization")
    crosswalk = _read_csv(crosswalk_path, CROSSWALK_REQUIRED, "official crosswalk sample")
    rules = _load_rules(rules_path)

    if screening["source_series_id"].duplicated().any():
        raise ValueError("Series prioritization contains duplicate source_series_id values.")
    if crosswalk["candidate_group"].duplicated().any():
        raise ValueError("Official crosswalk sample contains duplicate candidate_group values.")

    evidence_by_group = {
        str(row["candidate_group"]): row
        for row in crosswalk.to_dict("records")
    }
    unknown_groups = sorted({
        str(rule["candidate_group"]) for rule in rules
        if str(rule["candidate_group"]) not in evidence_by_group
    })
    if unknown_groups:
        raise ValueError(
            "Identity rules reference candidate_group values absent from the official "
            f"crosswalk sample: {unknown_groups}"
        )

    compiled = [
        (
            rule,
            re.compile(str(rule["label_regex"]), flags=re.IGNORECASE),
            evidence_by_group[str(rule["candidate_group"])],
        )
        for rule in rules
    ]

    records: list[dict[str, Any]] = []
    for row in screening.to_dict("records"):
        label = str(row["source_series_label_candidate"])
        normalized = _normalise(label)
        matches = [
            (rule, evidence)
            for rule, pattern, evidence in compiled
            if pattern.search(normalized)
        ]
        matched_groups = sorted({str(rule["candidate_group"]) for rule, _ in matches})
        matched_rules = sorted({str(rule["rule_id"]) for rule, _ in matches})

        evidence = matches[0][1] if len(matched_groups) == 1 and matches else {}
        technology_values = sorted({
            str(rule["technology_candidate"]) for rule, _ in matches
        })
        if len(matched_groups) > 1 or len(technology_values) > 1:
            status = "HOLD_AMBIGUOUS_DOCUMENTARY_PATTERN_MATCH"
        elif not matches:
            status = "HOLD_NO_DOCUMENTARY_GROUP_MATCH"
        elif technology_values == ["BESS"]:
            status = "HOLD_BESS_TECHNOLOGY_CANDIDATE_KEEP_SEPARATE"
        else:
            status = "HOLD_HYDRO_CENTRAL_GROUP_CANDIDATE_NOT_METER_VERIFIED"

        actions = sorted({
            str(rule.get("review_action", "")) for rule, _ in matches
            if rule.get("review_action")
        })
        records.append({
            "source_series_id": row["source_series_id"],
            "source_series_label_candidate": label,
            "normalised_source_label": normalized,
            "review_cohort": row["review_cohort"],
            "complete_days": row["complete_days"],
            "profiled_days": row["profiled_days"],
            "complete_day_share": row["complete_day_share"],
            "negative_intervals": row["negative_intervals"],
            "matched_candidate_group": matched_groups[0] if len(matched_groups) == 1 else "",
            "matched_rule_ids": ";".join(matched_rules),
            "technology_candidate": technology_values[0] if len(technology_values) == 1 else "UNRESOLVED",
            "documentary_evidence": evidence.get("COES_evidence", ""),
            "documentary_assessment": evidence.get("assessment", ""),
            "source_url": evidence.get("source_url", ""),
            "recommended_identity_review": " ".join(actions),
            "identity_review_status": status,
            "point_id": "",
            "equipment_id": "",
            "unit_id": "",
            "plant_id": "",
            "measurement_boundary": "UNVERIFIED",
            "meter_statistic": "UNVERIFIED",
            "engineering_unit": "UNVERIFIED",
            "gold_authorized": False,
            "training_authorized": False,
        })

    review = pd.DataFrame(records)
    group_records: list[dict[str, Any]] = []
    for group, evidence in evidence_by_group.items():
        selected = review.loc[review["matched_candidate_group"].eq(group)]
        try:
            expected = int(str(evidence["screening_rows"]).replace(",", ""))
        except (TypeError, ValueError):
            expected = None
        observed = int(len(selected))
        group_records.append({
            "candidate_group": group,
            "documented_screening_rows": expected,
            "observed_label_pattern_matches": observed,
            "difference_observed_minus_documented": (
                observed - expected if expected is not None else ""
            ),
            "matched_source_series_ids": ";".join(selected["source_series_id"].astype(str)),
            "matched_source_labels": " || ".join(selected["source_series_label_candidate"].astype(str)),
            "documentary_evidence": evidence["COES_evidence"],
            "documentary_assessment": evidence["assessment"],
            "source_url": evidence["source_url"],
            "interpretation": (
                "Pattern matches are a review shortlist only; suffix-to-unit, meter ID, "
                "measurement boundary and quantity semantics remain unverified."
            ),
        })

    group_summary = pd.DataFrame(group_records)
    unmatched = review.loc[
        review["identity_review_status"].eq("HOLD_NO_DOCUMENTARY_GROUP_MATCH")
    ].copy()
    ambiguous = review.loc[
        review["identity_review_status"].eq("HOLD_AMBIGUOUS_DOCUMENTARY_PATTERN_MATCH")
    ].copy()

    outputs = {
        "review": output / "P02_COES_identity_review_candidates.csv",
        "groups": output / "P02_COES_identity_review_group_summary.csv",
        "unmatched": output / "P02_COES_identity_review_unmatched.csv",
        "ambiguous": output / "P02_COES_identity_review_ambiguous.csv",
    }
    review.to_csv(outputs["review"], index=False, encoding="utf-8-sig")
    group_summary.to_csv(outputs["groups"], index=False, encoding="utf-8-sig")
    unmatched.to_csv(outputs["unmatched"], index=False, encoding="utf-8-sig")
    ambiguous.to_csv(outputs["ambiguous"], index=False, encoding="utf-8-sig")

    status_counts = {
        str(key): int(value)
        for key, value in review["identity_review_status"].value_counts().items()
    }
    group_count_mismatches = int(
        group_summary["difference_observed_minus_documented"].astype(str)
        .replace("", "0").astype(int).ne(0).sum()
    )
    manifest = {
        "dataset_id": "P02_COES_DOCUMENTARY_IDENTITY_REVIEW",
        "status": "REVIEW_QUEUE_BUILT_NOT_IDENTITY_RESOLVED",
        "candidate_series_count": int(len(review)),
        "identity_review_status_counts": status_counts,
        "documentary_groups_in_crosswalk": int(len(group_summary)),
        "series_with_one_documentary_group_candidate": int(
            review["matched_candidate_group"].ne("").sum()
        ),
        "series_without_documentary_group_match": int(len(unmatched)),
        "ambiguous_series": int(len(ambiguous)),
        "documented_vs_observed_group_count_mismatches": group_count_mismatches,
        "physical_meter_identity_verified": False,
        "point_equipment_unit_plant_crosswalk_verified": False,
        "measurement_boundary_verified": False,
        "engineering_unit_verified": False,
        "daily_energy_derived": False,
        "gold_authorized": False,
        "training_authorized": False,
        "matching_policy": "EXPLICIT_CONFIGURED_REGEX_SHORTLIST_ONLY_NO_FUZZY_JOIN",
        "limitations": [
            "Configured label patterns are candidate selectors, not official identity proofs.",
            "Documentary crosswalk rows corroborate selected plant/company/unit context only.",
            "A label suffix such as MRO1 or MACHU1 is not accepted as an official unit ID.",
            "Unmatched labels remain in the output; they are not discarded.",
            "All point, equipment, unit, plant and boundary identifiers remain blank pending evidence.",
            "No engineering unit, statistic, timestamp convention or MWh target is inferred.",
        ],
        "input_files": {
            name: {
                "path": str(path),
                "bytes": path.stat().st_size,
                "sha256": _sha256(path),
            }
            for name, path in (
                ("screening", screening_path),
                ("crosswalk", crosswalk_path),
                ("rules", rules_path),
                ("builder_module", builder_module_path),
                ("builder_cli", builder_cli_path),
            )
        },
        "output_files": {
            name: {
                "path": str(path),
                "bytes": path.stat().st_size,
                "sha256": _sha256(path),
            }
            for name, path in outputs.items()
        },
    }
    manifest_path = output / "P02_COES_identity_review_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    report_lines = [
        "# P02 — Revisión documental de identidad de series COES",
        "",
        "**Estado:** REVIEW_QUEUE_BUILT_NOT_IDENTITY_RESOLVED",
        f"**Series procesadas:** {len(review)}",
        f"**Series con grupo documental candidato:** {manifest['series_with_one_documentary_group_candidate']}",
        f"**Series sin grupo documental candidato:** {len(unmatched)}",
        f"**Coincidencias ambiguas:** {len(ambiguous)}",
        "",
        "## Estados de revisión",
        "",
        "| Estado | Series |",
        "|---|---:|",
        *[
            f"| {key} | {value} |"
            for key, value in status_counts.items()
        ],
        "",
        "## Grupos documentales",
        "",
        "| Grupo | Esperadas en evidencia | Coincidencias por patrón | Diferencia |",
        "|---|---:|---:|---:|",
        *[
            f"| {r['candidate_group']} | {r['documented_screening_rows']} | "
            f"{r['observed_label_pattern_matches']} | "
            f"{r['difference_observed_minus_documented']} |"
            for r in group_records
        ],
        "",
        "Las diferencias de conteo son alertas de revisión; no se fuerzan coincidencias para hacerlas desaparecer.",
        "",
        "## Restricciones",
        "",
        "- Ninguna coincidencia de etiqueta confirma un medidor, unidad o central.",
        "- No se usa fuzzy matching ni se asignan identificadores oficiales automáticamente.",
        "- BESS permanece separado del conjunto hidroeléctrico.",
        "- Gold y entrenamiento permanecen desautorizados.",
    ]
    report_path = output / "P02_COES_identity_review_report.md"
    report_path.write_text("\n".join(report_lines) + "\n", encoding="utf-8")

    manifest["output_files"]["report"] = {
        "path": str(report_path),
        "bytes": report_path.stat().st_size,
        "sha256": _sha256(report_path),
    }
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {
        **manifest,
        "output_dir": str(output),
        "manifest_path": str(manifest_path),
        "report_path": str(report_path),
    }
