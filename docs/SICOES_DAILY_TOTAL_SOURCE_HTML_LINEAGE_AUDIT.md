# SICOES daily total source-HTML lineage audit

## Purpose

Trace daily-profile total values back to the preserved HTML pages named in each
profile's `source_files` field. The audit checks source-page existence,
SHA-256 provenance, exact profile identity keys, raw total text and a robust
localized-number interpretation. It is designed to distinguish a blank source
field from a value potentially lost during profile construction.

## Why this audit reads HTML directly

The row-level profile CSV retains the source page names and hashes, but the
previously assumed staging CSV path may not exist in every acquisition layout.
This audit does not depend on that staging file. It searches the selected raw
root recursively for the exact source basenames already recorded in the
profiles, parses each referenced page once, and matches:
measurement_date, measurement_point, company, central and unit.

## Run

From the repository root:

    python scripts/audit_sicoes_daily_total_source_html_lineage.py

Custom paths:

    python scripts/audit_sicoes_daily_total_source_html_lineage.py --profiles data/interim/coes/sicoes_probe/coes_sicoes_daily_source_profiles.csv --raw-root data/raw/coes/sicoes_meter_list --output-dir outputs/sicoes_daily_total_source_html_lineage

The default raw root is `data`, searched recursively, so existing acquisition
layouts do not need to be renamed.

## Outputs

- `sicoes_daily_total_source_html_lineage.csv`: one row per daily profile, with raw source total values, resolved page names, SHA-256 verification and lineage status.
- `sicoes_daily_total_source_html_lineage_report.json`: aggregate counts and engineering constraints.

## Main statuses

| Status | Meaning |
|---|---|
| `SOURCE_HTML_TOTAL_BLANK` | The preserved HTML row has a blank total field. |
| `LIKELY_LOCALE_PARSER_LOSS` | HTML contains a parseable value that the current comma-to-period-only builder conversion cannot parse, while the profile total is missing. |
| `SOURCE_HTML_NONEMPTY_PROFILE_TOTAL_MISSING` | HTML has a nonempty value but the profile total is missing for another reason requiring investigation. |
| `SOURCE_HTML_TOTAL_NONEMPTY_UNPARSEABLE` | The raw HTML total is nonempty but cannot be parsed by the conservative localized-number parser. |
| `SOURCE_HTML_PROFILE_KEY_NOT_FOUND` | The exact profile identity key was not found in its declared HTML pages. |
| `SOURCE_HTML_SHA256_MISMATCH` | The resolved source page hash differs from the hashes declared in the profile. |
| `SOURCE_HTML_FILE_NOT_FOUND` | A declared HTML basename is absent under the selected raw root. |
| `SOURCE_HTML_TOTAL_CONFLICT_WITHIN_PROFILE` | Different total texts appear for the same date/point identity. |

`LIKELY_LOCALE_PARSER_LOSS` is a diagnostic classification, not automatic
permission to rewrite any dataset. Review raw examples and verify formatting
against the original page before changing the profile builder.

## Controls

- No raw HTML or profile file is modified.
- No daily MWh reconstruction or unit conversion is performed.
- No fuzzy joins or inferred plant identity are used.
- Source-page hashes are checked where the profile contains hash provenance.
- Gold promotion and model training remain unauthorized.
