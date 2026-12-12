"""Trace portal-reported daily totals back to byte-preserved SICOES HTML pages.

This audit reads the existing daily profiles and original HTML pages referenced by
their source_files field. It uses per-profile SHA-256 values to disambiguate
duplicate basenames. It does not download, edit, impute, or authorize training.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pandas as pd

from hydropower_forecasting.sources.coes_sicoes_html import parse_sicoes_meter_html

ROOT = Path(__file__).resolve().parents[1]
KEYS = ["measurement_date", "measurement_point", "company", "central", "unit"]
PROFILE_TOTAL = "reported_total_energy_active_mwh"
SOURCE_TOTAL = "total_energy_active_mwh"


def _clean(value: object) -> str:
    if pd.isna(value):
        return ""
    return " ".join(str(value).strip().split())


def _date_key(value: object) -> str:
    text = _clean(value)
    if not text:
        return ""
    try:
        parsed = pd.to_datetime(text, format="mixed", errors="coerce", dayfirst=True)
    except TypeError:
        parsed = pd.to_datetime(text, errors="coerce", dayfirst=True)
    return "" if pd.isna(parsed) else parsed.date().isoformat()


def parse_localized_decimal(value: object) -> Decimal | None:
    """Parse decimal comma/point and grouping separators without guessing mixed forms."""
    text = _clean(value).replace(" ", "").replace("\u00a0", "")
    if not text:
        return None
    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        text = text.replace(",", ".")
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def parse_current_builder_style(value: object) -> Decimal | None:
    """Reproduce the current profile builder's comma-to-period-only conversion."""
    text = _clean(value).replace(",", ".")
    if not text:
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def _split_pipe(value: object) -> list[str]:
    return [part.strip() for part in _clean(value).split("|") if part.strip()]


def _profile_key(row: pd.Series) -> tuple[str, ...]:
    return (
        _date_key(row["measurement_date"]),
        *(_clean(row[column]) for column in KEYS[1:]),
    )


def _sha256(path: Path, cache: dict[Path, str]) -> str:
    if path not in cache:
        cache[path] = hashlib.sha256(path.read_bytes()).hexdigest()
    return cache[path]


def _resolve_page_candidate(
    paths: list[Path],
    expected_hashes: set[str],
    digest_cache: dict[Path, str],
) -> tuple[Path | None, str, list[str]]:
    """Resolve a basename by its profile-declared content hash, not by path order."""
    if not paths:
        return None, "NOT_FOUND", []
    candidates = sorted(paths, key=lambda item: str(item).casefold())
    candidate_hashes = {path: _sha256(path, digest_cache) for path in candidates}

    if expected_hashes:
        matches = [
            (path, digest)
            for path, digest in candidate_hashes.items()
            if digest in expected_hashes
        ]
        if not matches:
            return None, "HASH_MISMATCH", sorted(set(candidate_hashes.values()))
    else:
        matches = list(candidate_hashes.items())

    distinct_hashes = {digest for _, digest in matches}
    if len(distinct_hashes) > 1:
        return None, "AMBIGUOUS", sorted(distinct_hashes)

    # Multiple paths with exactly the same verified bytes are equivalent copies.
    selected = matches[0][0]
    return selected, "RESOLVED", sorted(distinct_hashes)


def _build_page_index(raw_root: Path, required_names: set[str]) -> dict[str, list[Path]]:
    found: dict[str, list[Path]] = {}
    if raw_root.exists():
        for path in raw_root.rglob("*.html"):
            if path.name in required_names:
                found.setdefault(path.name, []).append(path)
    return {name: sorted(paths, key=lambda item: str(item).casefold())
            for name, paths in found.items()}


def audit_source_lineage(profiles: pd.DataFrame, raw_root: Path) -> tuple[pd.DataFrame, dict]:
    required = [*KEYS, PROFILE_TOTAL, "source_files"]
    absent = [column for column in required if column not in profiles.columns]
    if absent:
        raise ValueError(f"Profile CSV is missing required columns: {absent}")
    if profiles.empty:
        raise ValueError("Profile CSV contains no rows.")

    frame = profiles.copy()
    for column in KEYS:
        frame[column] = frame[column].map(_clean)
    if frame["measurement_point"].eq("").any():
        raise ValueError("Blank measurement_point values are not admissible.")

    required_names: set[str] = set()
    for value in frame["source_files"]:
        required_names.update(_split_pipe(value))
    page_index = _build_page_index(raw_root, required_names)
    digest_cache: dict[Path, str] = {}

    # Parse each distinct, hash-resolved page once.
    page_records: dict[tuple[str, str], dict[tuple[str, ...], list[str]]] = {}
    page_errors: dict[tuple[str, str], str] = {}
    resolution_stats: dict[str, dict] = {}

    audit_rows: list[dict] = []
    for _, profile in frame.iterrows():
        key = _profile_key(profile)
        filenames = _split_pipe(profile["source_files"])
        expected_hashes = set(_split_pipe(profile.get("source_sha256s", "")))
        found_names: list[str] = []
        found_paths: list[str] = []
        raw_values: list[str] = []
        row_page_errors: list[str] = []
        hash_mismatches: list[str] = []
        ambiguous_names: list[str] = []
        missing_names: list[str] = []
        resolution_details: list[str] = []
        row_hash_verified = bool(expected_hashes)

        for name in filenames:
            candidates = page_index.get(name, [])
            path, resolution_status, candidate_digests = _resolve_page_candidate(
                candidates, expected_hashes, digest_cache
            )
            stats = resolution_stats.setdefault(name, {
                "candidate_paths": len(candidates),
                "resolved": 0,
                "identical_duplicate_copies": 0,
                "ambiguous": 0,
                "hash_mismatch": 0,
                "not_found": 0,
            })
            if resolution_status == "AMBIGUOUS":
                ambiguous_names.append(name)
                stats["ambiguous"] = 1
                resolution_details.append(
                    f"{name}:AMBIGUOUS:{','.join(candidate_digests)}"
                )
                row_hash_verified = False
                continue
            if resolution_status == "NOT_FOUND":
                missing_names.append(name)
                stats["not_found"] = 1
                resolution_details.append(f"{name}:NOT_FOUND")
                row_hash_verified = False
                continue
            if resolution_status == "HASH_MISMATCH":
                hash_mismatches.append(name)
                stats["hash_mismatch"] = 1
                resolution_details.append(
                    f"{name}:HASH_MISMATCH:{','.join(candidate_digests)}"
                )
                row_hash_verified = False
                continue

            assert path is not None
            stats["resolved"] = 1
            if len(candidates) > 1:
                stats["identical_duplicate_copies"] = 1
            found_names.append(name)
            found_paths.append(str(path))
            digest = _sha256(path, digest_cache)
            page_key = (name, digest)

            if page_key not in page_records and page_key not in page_errors:
                try:
                    parsed = parse_sicoes_meter_html(path)
                    missing_fields = [
                        column for column in KEYS + [SOURCE_TOTAL]
                        if column not in parsed.columns
                    ]
                    if missing_fields:
                        raise ValueError(
                            f"HTML parser did not expose columns: {missing_fields}"
                        )
                    groups: dict[tuple[str, ...], list[str]] = {}
                    for _, record in parsed.iterrows():
                        source_key = (
                            _date_key(record["measurement_date"]),
                            *(_clean(record[column]) for column in KEYS[1:]),
                        )
                        groups.setdefault(source_key, []).append(
                            _clean(record[SOURCE_TOTAL])
                        )
                    page_records[page_key] = groups
                except Exception as exc:
                    page_errors[page_key] = f"{type(exc).__name__}: {exc}"

            if page_key in page_errors:
                row_page_errors.append(f"{name}: {page_errors[page_key]}")
                continue

            values = page_records[page_key].get(key)
            if values is not None:
                raw_values.extend(values)

        unique_values = sorted(set(raw_values))
        nonempty_values = sorted({value for value in raw_values if value})
        profile_raw = _clean(profile[PROFILE_TOTAL])
        robust_values = {
            value: parse_localized_decimal(value) for value in nonempty_values
        }
        simple_values = {
            value: parse_current_builder_style(value) for value in nonempty_values
        }

        if ambiguous_names:
            status = "SOURCE_FILE_BASENAME_AMBIGUOUS"
        elif missing_names:
            status = "SOURCE_HTML_FILE_NOT_FOUND"
        elif hash_mismatches:
            status = "SOURCE_HTML_SHA256_MISMATCH"
        elif row_page_errors:
            status = "SOURCE_HTML_PARSE_ERROR"
        elif not found_names:
            status = "SOURCE_HTML_NOT_RESOLVED"
        elif not raw_values:
            status = "SOURCE_HTML_PROFILE_KEY_NOT_FOUND"
        elif len(unique_values) > 1:
            status = "SOURCE_HTML_TOTAL_CONFLICT_WITHIN_PROFILE"
        elif not nonempty_values:
            status = "SOURCE_HTML_TOTAL_BLANK"
        elif any(value is None for value in robust_values.values()):
            status = "SOURCE_HTML_TOTAL_NONEMPTY_UNPARSEABLE"
        elif (
            not profile_raw
            and any(
                robust_values[value] is not None and simple_values[value] is None
                for value in nonempty_values
            )
        ):
            status = "LIKELY_LOCALE_PARSER_LOSS"
        elif not profile_raw:
            status = "SOURCE_HTML_NONEMPTY_PROFILE_TOTAL_MISSING"
        else:
            status = "SOURCE_HTML_TOTAL_PRESENT"

        audit_rows.append({
            **dict(zip(KEYS, key)),
            "profile_reported_total_raw": profile_raw,
            "profile_total_status": "MISSING" if not profile_raw else "NONEMPTY",
            "source_files_declared": "|".join(filenames),
            "source_files_resolved": "|".join(found_names),
            "source_html_paths_resolved": "|".join(found_paths),
            "source_html_raw_total_values": " | ".join(unique_values),
            "source_html_nonempty_total_values": " | ".join(nonempty_values),
            "source_html_interval_rows_for_profile": len(raw_values),
            "source_html_value_count": len(unique_values),
            "source_html_total_status": status,
            "source_html_sha256_verified": bool(
                row_hash_verified and found_names and not hash_mismatches
            ),
            "source_html_page_errors": " | ".join(row_page_errors),
            "source_html_unresolved_files": "|".join(
                missing_names + ambiguous_names + hash_mismatches
            ),
            "source_html_resolution_details": " | ".join(resolution_details),
        })

    audit = pd.DataFrame(audit_rows)
    counts = audit["source_html_total_status"].value_counts().to_dict()
    missing_profile = audit.loc[audit["profile_total_status"].eq("MISSING")]
    recovered_candidates = missing_profile.loc[
        missing_profile["source_html_total_status"].eq("LIKELY_LOCALE_PARSER_LOSS")
    ]
    raw_blank = missing_profile.loc[
        missing_profile["source_html_total_status"].eq("SOURCE_HTML_TOTAL_BLANK")
    ]
    report = {
        "audit_id": "SICOES_DAILY_TOTAL_SOURCE_HTML_LINEAGE_AUDIT",
        "status": "COMPLETED_SOURCE_HTML_TRACE_ONLY",
        "profile_rows": int(len(audit)),
        "referenced_html_files": int(len(required_names)),
        "resolved_html_files": int(sum(item["resolved"] > 0 for item in resolution_stats.values())),
        "html_files_with_identical_duplicate_copies": int(
            sum(item["identical_duplicate_copies"] > 0
                for item in resolution_stats.values())
        ),
        "html_files_still_ambiguous_after_hash_resolution": int(
            sum(item["ambiguous"] > 0 for item in resolution_stats.values())
        ),
        "html_files_with_hash_mismatch": int(
            sum(item["hash_mismatch"] > 0 for item in resolution_stats.values())
        ),
        "html_files_not_found": int(
            sum(item["not_found"] > 0 for item in resolution_stats.values())
        ),
        "html_parse_errors": int(len(page_errors)),
        "source_status_counts_all_profiles": {
            str(k): int(v) for k, v in counts.items()
        },
        "profile_total_missing_rows": int(len(missing_profile)),
        "missing_profile_rows_with_likely_locale_parser_loss": int(
            len(recovered_candidates)
        ),
        "missing_profile_rows_with_blank_total_in_html": int(len(raw_blank)),
        "missing_profile_rows_with_nonempty_html_total_but_other_status": int(
            len(missing_profile) - len(recovered_candidates) - len(raw_blank)
        ),
        "sha256_verified_profile_rows": int(
            audit["source_html_sha256_verified"].sum()
        ),
        "engineering_decision": {
            "raw_html_is_provenance_authority_for_this_audit": True,
            "rewrite_existing_profiles": False,
            "daily_mwh_target": "NOT_AUTHORIZED",
            "gold_authorized": False,
            "training_authorized": False,
        },
        "limitations": [
            "A parseable HTML field only proves that text is present in the preserved export; its physical unit and metering boundary remain unverified.",
            "This audit does not rewrite profiles or staging data.",
            "Multiple distinct raw total strings within a profile are flagged as conflicts.",
            "Source-page SHA-256 is used to disambiguate duplicate basenames and verify provenance when available.",
            "Exact source keys are used; no fuzzy or inferred identity matching is performed.",
        ],
    }
    return audit, report


def run_audit(profile_path: Path, raw_root: Path, output_dir: Path) -> dict:
    if not profile_path.is_file():
        raise FileNotFoundError(f"Daily source profiles not found: {profile_path}")
    profiles = pd.read_csv(profile_path, dtype={"measurement_point": "string"})
    audit, report = audit_source_lineage(profiles, raw_root)
    output_dir.mkdir(parents=True, exist_ok=True)
    audit_path = output_dir / "sicoes_daily_total_source_html_lineage.csv"
    report_path = output_dir / "sicoes_daily_total_source_html_lineage_report.json"
    audit.to_csv(audit_path, index=False)
    report.update({
        "profile_input_file": str(profile_path),
        "profile_input_sha256": hashlib.sha256(profile_path.read_bytes()).hexdigest(),
        "raw_root": str(raw_root),
        "output_csv": str(audit_path),
        "output_report": str(report_path),
    })
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--profiles", type=Path,
        default=ROOT / "data/interim/coes/sicoes_probe/coes_sicoes_daily_source_profiles.csv",
    )
    parser.add_argument(
        "--raw-root", type=Path,
        default=ROOT / "data",
        help="Root searched recursively for the exact HTML filenames in source_files.",
    )
    parser.add_argument(
        "--output-dir", type=Path,
        default=ROOT / "outputs/sicoes_daily_total_source_html_lineage",
    )
    args = parser.parse_args()
    profiles = args.profiles if args.profiles.is_absolute() else ROOT / args.profiles
    raw_root = args.raw_root if args.raw_root.is_absolute() else ROOT / args.raw_root
    output = args.output_dir if args.output_dir.is_absolute() else ROOT / args.output_dir
    run_audit(profiles, raw_root, output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
