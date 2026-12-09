# COES static ficha CSV → temporal series integration

**Implemented:** 2026-12-09  
**Branch:** \`feature/coes-meter-export-ingestion-gate\`

## Local source input

The 154 CSV exports created from the 77 Excel workbooks are read from:

\`data/raw/coes/technical_sheets/\`

Expected input population:

- 77 central sheets (\`CENTRALES\`);
- 77 generating-unit sheets (\`UNIDADES DE GENERACIÓN\`);
- 154 CSV files total.

The parser uses the COES equipment IDs embedded in the sheet headers. It pairs the unit sheet to its central sheet using the common workbook filename prefix; if that is unavailable, it accepts only a unique exact normalized (company, central name) pair. It does not use fuzzy matching.

The CSVs and original Excel workbooks remain local and are not committed to Git.

## Notebook 01 — static dimension extraction

Run \`notebooks/01_raw_bronze_silver.ipynb\`. Its CSV ingestion section calls:

\`\`\`powershell
python scripts/ingest_coes_technical_sheet_exports.py
\`\`\`

The default command validates all 154 files against \`configs/coes_hydro_technical_sheets.json\` and writes local derived products to \`data/interim/coes/technical_sheet_exports/\`:

| Product | Grain | Contents |
|---|---|---|
| \`central_dimension.csv\` | one row per central ID | Central ficha attributes, as exported |
| \`unit_dimension.csv\` | one row per unit ID | Unit ficha attributes, central parent, unit name/code |
| \`central_attributes_long.csv\` | one row per central attribute | Section, hierarchy, COES code, label, declared unit, raw value and numeric candidate |
| \`unit_attributes_long.csv\` | one row per unit attribute | Same metadata for generating-unit fichas |
| \`attribute_dictionary.csv\` | one row per entity-type/field definition | Field key, hierarchy and declared unit |
| \`technical_sheet_exports_manifest.json\` | one manifest | Input/output SHA-256, 77 central IDs, unit IDs, counts and limitations |

Raw values are preserved. Empty cells and placeholders are not imputed. Numeric parsing is a separate candidate field; a declared unit is not treated as independent metrological verification.

The manifest and output checksums are checked before parsing. If every input hash and output hash is unchanged, the command returns \`REUSED_VALID_CACHE\`; pass \`--force\` only when a deliberate rebuild is required.

## Notebook 02 — static-to-temporal integration

Run \`notebooks/02_silver_gold.ipynb\` after Notebook 01. It creates/reuses the documentary series identity review and calls:

\`\`\`powershell
python scripts/build_coes_static_temporal_bridge.py
\`\`\`

The join is conservative and retains every temporal series row:

1. \`source_series_id\` is carried from the COES 15-minute Silver catalogue and documentary identity review.
2. A unique configured group/rule resolves the candidate central ID. The central ID, company and central name are checked against the extracted central dimension.
3. When the previous COES unit bridge exists and its series label/group/rule fields still match the current identity review, its already validated unit COES ID is joined to \`unit_dimension.csv\`. Otherwise, the code falls back to the explicit configured suffix-to-unit-code alias and requires an exact match under the mapped central.
4. BESS is explicitly excluded from the hydro static join.
5. Daily target candidates are joined by \`source_series_id\` to produce the candidate panel.

Outputs under \`data/processed/coes_static_temporal_bridge_2018_2026/\`:

- \`P02_COES_series_static_candidate_crosswalk.csv\`: one row per source series, including unmatched/held series and the reason for each status;
- \`P02_COES_series_static_candidate_features.csv\`: crosswalk plus central and unit ficha snapshot attributes;
- \`P02_COES_static_target_candidate_panel.csv.gz\`: daily target candidates joined to those static attributes, when the Notebook 01 daily candidate table exists;
- \`P02_COES_static_temporal_candidate_manifest.json\`: hashes, counts, status breakdown and scientific gates.

The bridge is cached by SHA-256 of the identity review, both static dimensions, mapping files, optional validated unit bridge and optional daily target input. A matching valid cache is reused.

## Interpretation and restrictions

This integration provides a **static ficha snapshot + temporal series candidate panel**, not a validated training dataset.

- The fichas were consulted in December 2026. Their presence in a current download does not establish that each attribute was known at every forecast origin from 2018 through 2026. The output labels static snapshot vintage as unverified.
- A series-to-unit candidate association is not a physical meter identity. Point ID, meter, measurement boundary, interval statistic and engineering unit remain unverified.
- The daily energy column remains \`generation_energy_mwh_candidate\`, derived under the explicit assumption that each of 96 readings is interval-average active power in MW over 15 minutes. The assumption is not promoted to verified metrology by this join.
- No static predictor is authorized for historical model training until its as-of availability and validity are established.
- \`gold_authorized=False\` and \`training_authorized=False\` remain enforced. No AutoGluon training is triggered by these notebooks.

The 15-minute Silver master panel is not rewritten by this integration. The static-temporal feature table has one row per temporal series; the daily candidate panel expands those features to series-date rows without collapsing or summing series.
