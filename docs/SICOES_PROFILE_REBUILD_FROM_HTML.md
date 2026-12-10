# Rebuild SICOES source-native profiles from preserved HTML

## Purpose

Rebuild the existing November 2026 daily profiles from their byte-preserved
source HTML pages after a localized-number conversion defect was identified.
The operation does not reacquire SICOES and does not overwrite the existing
profile CSV or the original HTML pages.

## Prerequisite

Run the SHA-256 lineage audit first:

    python scripts/audit_sicoes_daily_total_source_html_lineage.py

The rebuild requires:
- the lineage report to reference the exact SHA-256 of the current original profile CSV;
- every profile key to match the lineage output exactly;
- every source page to be resolved and hash-verified;
- only `SOURCE_HTML_TOTAL_PRESENT` or `LIKELY_LOCALE_PARSER_LOSS` statuses;
- no source HTML parse errors, conflicting totals or missing profile keys.

## Run

    python scripts/rebuild_sicoes_profiles_from_preserved_html.py

Output directory:

    data/interim/coes/sicoes_probe/recovered_from_html/

Outputs:

- `sicoes_meter_intervals_rebuilt_from_html.csv`: reparsed interval staging with raw source total text and page provenance.
- `coes_sicoes_daily_source_profiles_recovered.csv`: rebuilt daily source-native profiles.
- `sicoes_html_rebuild_manifest.json`: input/output hashes, recovery counts and explicit engineering holds.

Use `--force` only to replace a previous recovery output after reviewing it:

    python scripts/rebuild_sicoes_profiles_from_preserved_html.py --force

## Recovery controls

- Every resolved source page is re-hashed and must match a hash declared by the original profile.
- The profile/lineage input SHA-256 must match.
- Exact measurement_date, point, company, central and unit keys must match.
- Previously numeric daily totals must remain numerically unchanged.
- The script fails closed unless every originally missing total is recovered.
- Original profiles and original HTML files are not modified.
- The recovered total remains a source-reported field; physical unit, measurement statistic and meter boundary are not certified.
- Gold and model training remain unauthorized.
