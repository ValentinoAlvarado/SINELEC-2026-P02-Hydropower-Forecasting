# COES Bronze/Silver catalog reconciliation

## Purpose

This diagnostic reconciles the compact Bronze positional catalogue against the
source-column mappings recorded in the Silver series catalogue. It also compares
the source-file SHA-256 and byte counts recorded by both manifests.

It is designed to run locally after the five COES exports have been audited and
Silver has been built. It does not need the RAW CSV files to be re-read.

## Run

From the repository root, using the active project virtual environment:

\`\`\`powershell
python scripts/analyze_coes_series_readiness.py
\`\`\`

Paths can be overridden:

\`\`\`powershell
python scripts/analyze_coes_series_readiness.py \`
  --bronze-dir data/interim/coes_wide/bronze_2018_2026 \`
  --silver-dir data/processed/coes_interval_silver_2018_2026 \`
  --output-dir data/processed/coes_series_screening_2018_2026
\`\`\`

## Outputs

The output directory contains:

- \`coes_bronze_silver_column_reconciliation.csv\`: each Bronze file/column
  position matched to its Silver candidate mapping.
- \`coes_candidate_identity_audit.csv\`: deterministic candidate-ID hash checks,
  mapping counts, source-file coverage and header consistency.
- \`coes_partition_provenance_audit.csv\`: byte-count and SHA-256 reconciliation
  between Bronze and Silver manifests.
- \`coes_silver_mappings_without_bronze.csv\`: Silver mappings with no matching
  Bronze file/column position.
- \`coes_catalog_reconciliation_manifest.json\`: reconciliation status, hashes,
  counts and limitations.
- \`coes_series_screening.csv\`, \`coes_series_yearly_coverage.csv\`,
  \`coes_series_review_queue.csv\` and \`coes_series_screening_manifest.json\`:
  multi-axis Silver coverage and quality screening.

## Interpretation and restrictions

A lineage PASS establishes only that source file/column positions and deterministic
header-candidate keys reconcile between Bronze and Silver. It does **not** establish
the physical meter, generating unit, plant, unit of measure, interval statistic,
measurement boundary, timestamp semantics or export-filter provenance.

A HOLD is a review result, not a reason to delete observations. The diagnostic
never alters RAW or Silver inputs, removes zero/negative/missing values, imputes
data, derives MWh/day, promotes a plant crosswalk, authorizes Gold or enables model
training. Those gates remain independent and closed.
