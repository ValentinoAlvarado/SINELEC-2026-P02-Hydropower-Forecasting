# COES series documentary identity review

## Purpose

Create a reproducible review queue that links the 230 screened source-series labels
to the small set of central/company/unit groups already supported by documentary
COES evidence in \`data/reference/coes_official_crosswalk_sample_2026-12-08.csv\`.

The configured regular expressions are deliberately explicit and auditable. They
are not fuzzy matching, and a match is only a shortlist for human/evidence review.

## Run

After \`scripts/build_coes_series_audit.py\`:

\`\`\`powershell
python scripts/build_coes_identity_review.py
\`\`\`

The script reads compact CSV/YAML files only. It does not open the five original
15-minute CSV exports or redownload COES technical sheets.

## Outputs

Under \`data/processed/coes_identity_review_2018_2026/\`:

- \`P02_COES_identity_review_candidates.csv\`: one row per candidate series.
- \`P02_COES_identity_review_group_summary.csv\`: observed pattern matches versus
  the count recorded in the documentary crosswalk sample.
- \`P02_COES_identity_review_unmatched.csv\`: series with no configured documentary
  group candidate.
- \`P02_COES_identity_review_ambiguous.csv\`: labels matching multiple groups.
- \`P02_COES_identity_review_report.md\`: compact review report.
- \`P02_COES_identity_review_manifest.json\`: hashes, counts and limitations.

## Interpretation

A pattern match does not prove that a series is a physical meter, generating unit
or plant. A suffix such as MRO1 or MACHU1 is not treated as an official unit ID.
All official ID fields remain empty until a dated COES source provides an exact
mapping. The BESS Yarucaya series is kept separate from hydro generation.

A series without a documentary group match remains in the output as unresolved.
Count mismatches between the sample's stated number of rows and observed label
matches are surfaced; they are not repaired by broadening patterns or fuzzy joins.

This step does not resolve measurement boundary, MW/MWh units, interval statistic,
timestamp availability, parent-child double counting, daily energy, Gold or training.
Those gates remain closed.
