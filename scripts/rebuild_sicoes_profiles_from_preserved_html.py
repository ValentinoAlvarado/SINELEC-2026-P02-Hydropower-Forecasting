"""Rebuild SICOES source-native daily profiles from hash-verified preserved HTML.

This is a deterministic recovery step for profiles whose numeric parser lost
localized totals. Original HTML and existing profile files are never modified.
The recovered profile remains source-native and is not automatically Gold.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Direct execution (python scripts/<name>.py) puts only the scripts directory
# at sys.path[0]. Add the repository and src roots before project imports so
# both the scripts namespace and hydropower_forecasting package resolve.
for import_root in (ROOT, ROOT / "src"):
    resolved_import_root = str(import_root)
    if resolved_import_root not in sys.path:
        sys.path.insert(0, resolved_import_root)

import pandas as pd

from hydropower_forecasting.sources.coes_sicoes_html import parse_sicoes_meter_html
from scripts.build_sicoes_hydro_daily_profiles import IDENTITY, build_daily_profiles
PROFILE_TOTAL = "reported_total_energy_active_mwh"
LINEAGE_ALLOWED = {
    "SOURCE_HTML_TOTAL_PRESENT",
    "LIKELY_LOCALE_PARSER_LOSS",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _pipe_values(value: object) -> list[str]:
    if pd.isna(value):
        return []
    return [part.strip() for part in str(value).split("|") if part.strip()]


def _date_text(value: object) -> str:
    parsed = pd.to_datetime(str(value).strip(), format="mixed", errors="coerce", dayfirst=True)
    if pd.isna(parsed):
        parsed = pd.to_datetime(str(value).strip(), errors="coerce", dayfirst=True)
    if pd.isna(parsed):
        raise ValueError(f"Unparseable date in profile key: {value!r}")
    return parsed.date().isoformat()


def _key(row: pd.Series) -> tuple[str, ...]:
    return (
        _date_text(row["measurement_date"]),
        *(str(row[column]).strip() for column in IDENTITY[1:]),
    )


def _truthy(value: object) -> bool:
    return str(value).strip().lower() in {"true", "1", "yes", "y"}


def rebuild_profiles_from_lineage(
    profile_path: Path,
    lineage_csv_path: Path,
    lineage_report_path: Path,
    output_dir: Path,
    *,
    force: bool = False,
) -> dict:
    for path in (profile_path, lineage_csv_path, lineage_report_path):
        if not path.is_file():
            raise FileNotFoundError(path)

    profile_hash = sha256_file(profile_path)
    lineage_report = json.loads(lineage_report_path.read_text(encoding="utf-8"))
    if lineage_report.get("profile_input_sha256") != profile_hash:
        raise ValueError(
            "Lineage report was generated from a different profile file hash. "
            "Rerun the source-HTML lineage audit before rebuilding."
        )

    original = pd.read_csv(profile_path, dtype={"measurement_point": "string"})
    lineage = pd.read_csv(lineage_csv_path, dtype={"measurement_point": "string"})
    required_lineage = {
        *IDENTITY,
        "source_files_resolved",
        "source_html_paths_resolved",
        "source_html_total_status",
        "source_html_sha256_verified",
    }
    missing_columns = sorted(required_lineage - set(lineage.columns))
    if missing_columns:
        raise ValueError(f"Lineage CSV is missing columns: {missing_columns}")
    if len(original) != len(lineage):
        raise ValueError(
            f"Profile/lineage row-count mismatch: {len(original)} != {len(lineage)}"
        )

    original_keys = [_key(row) for _, row in original.iterrows()]
    lineage_keys = [_key(row) for _, row in lineage.iterrows()]
    if len(set(original_keys)) != len(original_keys):
        raise ValueError("Original profile contains duplicate exact identity/date keys.")
    if len(set(lineage_keys)) != len(lineage_keys):
        raise ValueError("Lineage output contains duplicate exact identity/date keys.")
    if set(original_keys) != set(lineage_keys):
        raise ValueError("Lineage output keys do not exactly match the source profiles.")

    statuses = lineage["source_html_total_status"].astype(str)
    unsupported = sorted(set(statuses) - LINEAGE_ALLOWED)
    if unsupported:
        raise ValueError(
            "Cannot rebuild while source lineage has unresolved statuses: "
            + ", ".join(unsupported)
        )
    if not lineage["source_html_sha256_verified"].map(_truthy).all():
        raise ValueError("At least one profile lacks verified source-HTML SHA-256 lineage.")

    # Every source path is checked again against the profile's own hash set.
    original_by_key = {
        _key(row): row for _, row in original.iterrows()
    }
    parsed_page_cache: dict[Path, pd.DataFrame] = {}
    parsed_page_keys: dict[Path, set[tuple[str, ...]]] = {}
    file_hash_cache: dict[Path, str] = {}
    page_hashes: dict[str, str] = {}

    print(
        f"[rebuild] Validando {len(lineage):,} perfiles y resolviendo HTML preservado...",
        flush=True,
    )
    for row_number, (_, lineage_row) in enumerate(lineage.iterrows(), start=1):
        key = _key(lineage_row)
        source_profile = original_by_key[key]
        filenames = _pipe_values(lineage_row["source_files_resolved"])
        paths = _pipe_values(lineage_row["source_html_paths_resolved"])
        expected_hashes = set(_pipe_values(source_profile.get("source_sha256s", "")))
        if not filenames or len(filenames) != len(paths):
            raise ValueError(f"Resolved source files/paths do not align for {key}.")
        if not expected_hashes:
            raise ValueError(f"Original profile has no source SHA-256 for {key}.")

        row_paths: list[Path] = []
        for filename, raw_path in zip(filenames, paths, strict=True):
            path = Path(raw_path)
            if not path.is_absolute():
                path = (ROOT / path).resolve()
            if not path.is_file():
                raise FileNotFoundError(f"Resolved HTML source no longer exists: {path}")
            if path.name != filename:
                raise ValueError(
                    f"Resolved HTML basename mismatch: {path.name!r} != {filename!r}"
                )
            digest = file_hash_cache.get(path)
            if digest is None:
                digest = sha256_file(path)
                file_hash_cache[path] = digest
            if digest not in expected_hashes:
                raise ValueError(
                    f"HTML source hash is not declared by the profile for {key}: {path}"
                )
            row_paths.append(path)
            page_hashes[str(path)] = digest

        for path in row_paths:
            if path not in parsed_page_cache:
                parsed = parse_sicoes_meter_html(path)
                required_source = [
                    *IDENTITY,
                    "interval_label",
                    "raw_interval_value",
                    "source_row_number",
                    "source_column_number",
                    "total_energy_active_mwh",
                ]
                missing_source = [
                    column for column in required_source if column not in parsed.columns
                ]
                if missing_source:
                    raise ValueError(
                        f"Parsed HTML lacks required fields {missing_source}: {path}"
                    )
                parsed = parsed.copy()
                parsed["source_file"] = path.name
                parsed["source_sha256"] = page_hashes[str(path)]
                parsed_page_cache[path] = parsed
                page_key_columns = ["measurement_date", *IDENTITY[1:]]
                parsed_page_keys[path] = {
                    (
                        _date_text(record["measurement_date"]),
                        *(str(record[column]).strip() for column in IDENTITY[1:]),
                    )
                    for _, record in parsed[page_key_columns].iterrows()
                }

            if key not in parsed_page_keys[path]:
                raise ValueError(
                    f"Exact profile key from lineage is absent from HTML page {path}: {key}"
                )

        if row_number % 250 == 0 or row_number == len(lineage):
            print(
                f"[rebuild] Perfiles verificados: {row_number:,}/{len(lineage):,}; "
                f"páginas HTML parseadas: {len(parsed_page_cache):,}",
                flush=True,
            )

    if not parsed_page_cache:
        raise ValueError("No preserved HTML pages were resolved for rebuilding.")

    print("[rebuild] Construyendo perfiles diarios desde las páginas validadas...", flush=True)
    staging = pd.concat(list(parsed_page_cache.values()), ignore_index=True)
    rebuilt, builder_report = build_daily_profiles(staging)

    rebuilt_keys = [_key(row) for _, row in rebuilt.iterrows()]
    if len(set(rebuilt_keys)) != len(rebuilt_keys):
        raise ValueError("Rebuilt profiles contain duplicate identity/date keys.")
    if set(rebuilt_keys) != set(original_keys):
        raise ValueError("Rebuilt profile keys do not match original profile keys.")

    original_index = original.copy()
    original_index["_key"] = original_keys
    rebuilt_index = rebuilt.copy()
    rebuilt_index["_key"] = rebuilt_keys
    compare = original_index[["_key", PROFILE_TOTAL]].merge(
        rebuilt_index[["_key", PROFILE_TOTAL]],
        on="_key",
        how="inner",
        suffixes=("_original", "_rebuilt"),
        validate="one_to_one",
    )
    original_numeric = pd.to_numeric(compare[f"{PROFILE_TOTAL}_original"], errors="coerce")
    rebuilt_numeric = pd.to_numeric(compare[f"{PROFILE_TOTAL}_rebuilt"], errors="coerce")
    previously_present = original_numeric.notna()
    if (rebuilt_numeric.loc[previously_present].isna()).any():
        raise ValueError("Rebuild lost a daily total that was previously numeric.")
    if not (
        original_numeric.loc[previously_present]
        .reset_index(drop=True)
        .sub(rebuilt_numeric.loc[previously_present].reset_index(drop=True))
        .abs()
        .le(1e-9)
        .all()
    ):
        raise ValueError("Rebuild changed one or more previously numeric daily totals.")

    original_missing = int(original_numeric.isna().sum())
    rebuilt_missing = int(rebuilt[PROFILE_TOTAL].isna().sum())
    recovered = int((original_numeric.isna() & rebuilt_numeric.notna()).sum())
    if rebuilt_missing != 0:
        raise ValueError(
            f"Rebuild still has {rebuilt_missing} missing daily totals; refusing completion."
        )
    if recovered != original_missing:
        raise ValueError(
            f"Recovered count {recovered} does not equal original missing count {original_missing}."
        )

    print("[rebuild] Validaciones completas; escribiendo artefactos de recuperación...", flush=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    staging_path = output_dir / "sicoes_meter_intervals_rebuilt_from_html.csv"
    profile_output_path = output_dir / "coes_sicoes_daily_source_profiles_recovered.csv"
    manifest_path = output_dir / "sicoes_html_rebuild_manifest.json"
    if not force and any(path.exists() for path in (staging_path, profile_output_path, manifest_path)):
        raise FileExistsError(
            f"Recovery outputs already exist under {output_dir}; use --force to replace them."
        )

    staging.to_csv(staging_path, index=False)
    rebuilt.to_csv(profile_output_path, index=False)
    page_records = [
        {"path": path, "sha256": digest}
        for path, digest in sorted(page_hashes.items())
    ]
    manifest = {
        "dataset_id": "COES_SICOES_DAILY_SOURCE_PROFILES_RECOVERED",
        "status": "REBUILT_FROM_SHA256_VERIFIED_PRESERVED_HTML",
        "original_profile_rows": int(len(original)),
        "rebuilt_profile_rows": int(len(rebuilt)),
        "unique_source_html_pages": int(len(parsed_page_cache)),
        "source_html_page_records": page_records,
        "original_numeric_total_rows": int(previously_present.sum()),
        "original_missing_total_rows": original_missing,
        "recovered_total_rows": recovered,
        "remaining_missing_total_rows": rebuilt_missing,
        "preserved_original_numeric_totals_unchanged": True,
        "profile_complete_rows": int(rebuilt["profile_complete"].sum()),
        "interval_staging_rows": int(len(staging)),
        "source_html_lineage_report_sha256": sha256_file(lineage_report_path),
        "source_html_lineage_csv_sha256": sha256_file(lineage_csv_path),
        "original_profile_sha256": profile_hash,
        "builder_report": builder_report,
        "outputs": {
            "staging_csv": {
                "path": str(staging_path),
                "sha256": sha256_file(staging_path),
                "bytes": staging_path.stat().st_size,
            },
            "recovered_profiles_csv": {
                "path": str(profile_output_path),
                "sha256": sha256_file(profile_output_path),
                "bytes": profile_output_path.stat().st_size,
            },
        },
        "engineering_decision": {
            "source_values_recovered": True,
            "measurement_unit_and_statistic": "NOT_INDEPENDENTLY_VERIFIED",
            "measurement_boundary": "NOT_VERIFIED",
            "daily_mwh_target": "NOT_AUTHORIZED",
            "gold_authorized": False,
            "training_authorized": False,
        },
    }
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {
        "status": manifest["status"],
        "original_profile_rows": len(original),
        "rebuilt_profile_rows": len(rebuilt),
        "original_missing_total_rows": original_missing,
        "recovered_total_rows": recovered,
        "remaining_missing_total_rows": rebuilt_missing,
        "unique_source_html_pages": len(parsed_page_cache),
        "staging_csv": str(staging_path),
        "recovered_profiles_csv": str(profile_output_path),
        "manifest": str(manifest_path),
        "gold_authorized": False,
        "training_authorized": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--profiles",
        type=Path,
        default=ROOT / "data/interim/coes/sicoes_probe/coes_sicoes_daily_source_profiles.csv",
    )
    parser.add_argument(
        "--lineage-csv",
        type=Path,
        default=ROOT / "outputs/sicoes_daily_total_source_html_lineage/sicoes_daily_total_source_html_lineage.csv",
    )
    parser.add_argument(
        "--lineage-report",
        type=Path,
        default=ROOT / "outputs/sicoes_daily_total_source_html_lineage/sicoes_daily_total_source_html_lineage_report.json",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "data/interim/coes/sicoes_probe/recovered_from_html",
    )
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    resolved = [
        path if path.is_absolute() else ROOT / path
        for path in (args.profiles, args.lineage_csv, args.lineage_report, args.output_dir)
    ]
    result = rebuild_profiles_from_lineage(
        resolved[0], resolved[1], resolved[2], resolved[3], force=args.force
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
