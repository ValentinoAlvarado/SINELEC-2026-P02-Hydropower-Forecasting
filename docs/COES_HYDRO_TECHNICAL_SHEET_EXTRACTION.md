# COES hydro technical sheets — acquisition, CSV extraction and static dimensions

## Sources

The repository keeps two complementary forms of COES technical-sheet evidence:

1. Raw JSON obtained from the COES technical-sheet endpoint. These payloads preserve the response hierarchy, equipment lists and ficha metadata.
2. User-exported CSV sheets from 77 Excel workbooks. Each workbook contributes a \`CENTRALES\` sheet and a \`UNIDADES DE GENERACIÓN\` sheet, for 154 CSV files in total.

The 77-element inventory is source evidence transcribed from COES inventory screens. The extractor validates central IDs against \`configs/coes_hydro_technical_sheets.json\`; it fails closed when the IDs do not match.

## Existing JSON acquisition and extraction

Raw JSON is preserved locally with SHA-256 manifests. The deterministic JSON extractor remains available:

\`\`\`powershell
python scripts/extract_coes_hydro_technical_features.py
\`\`\`

Its outputs under \`data/interim/coes/technical_sheets/\` include:

- \`coes_hydro_technical_items_long.csv\`: hierarchy-preserving central/unit technical items;
- \`coes_hydro_equipment_long.csv\`: COES \`ListaEquipo\` / \`ListaGrupo\` records;
- \`coes_hydro_ficha_metadata.csv\`: ficha metadata and source provenance;
- \`extraction_summary.json\` and \`coes_hydro_extraction_errors.csv\`.

This path is still used by the existing COES unit-ID bridge where its source hashes and parent relationships are available. It is not replaced by the workbook CSV parser.

## CSV workbook extraction — integrated in Notebook 01

Place the 154 converted files in:

\`data/raw/coes/technical_sheets/\`

The expected filenames produced by the batch conversion retain the workbook basename and sheet name, for example:

- \`20581__CENTRALES.csv\`
- \`20581__UNIDADES DE GENERACIÓN.csv\`

The parser is invoked from \`notebooks/01_raw_bronze_silver.ipynb\` and can also run directly:

\`\`\`powershell
python scripts/ingest_coes_technical_sheet_exports.py
\`\`\`

The command requires 154 CSV files, exactly 77 central sheets and 77 unit sheets, and validates the 77 central equipment IDs against the inventory config. A unit sheet is paired to its central sheet by the common workbook filename prefix; if the prefix cannot resolve a unique parent, only an exact unique normalized company/central-name pair is accepted.

Derived outputs are written locally to \`data/interim/coes/technical_sheet_exports/\`:

| File | Grain | Description |
|---|---|---|
| \`central_dimension.csv\` | Central ID | Wide central attributes and ficha provenance |
| \`unit_dimension.csv\` | Unit ID | Wide unit attributes, central parent, COES unit code and provenance |
| \`central_attributes_long.csv\` | Central/attribute | Hierarchy, code, label, declared unit and raw value |
| \`unit_attributes_long.csv\` | Unit/attribute | Same fields at generating-unit grain |
| \`attribute_dictionary.csv\` | Entity type/field | Field keys, hierarchy and declared units |
| \`technical_sheet_exports_manifest.json\` | Run | Input/output hashes, central/unit IDs, counts and limitations |

The long tables preserve the raw cell text and separately store numeric parse candidates. Empty values and placeholders are not imputed. The declared unit is preserved but not treated as metrological verification. Input and output SHA-256 values are checked before each run; matching hashes return \`REUSED_VALID_CACHE\`. Use \`--force\` only for a deliberate rebuild.

## Series integration — Notebook 02

After Notebook 01 has produced the static dimensions and Silver daily target candidates, \`notebooks/02_silver_gold.ipynb\`:

- creates/reuses the documentary identity review of the 230 COES source series;
- resolves candidate central IDs using the explicit central mapping config and verifies central name/company tokens against the CSV dimension;
- reuses the existing exact COES unit bridge when its source series labels/groups/rules still agree with the current identity review, and joins its unit ID to the CSV unit dimension;
- otherwise uses the configured exact suffix-to-unit-code rule; no fuzzy matching is applied;
- retains unmatched series with explicit HOLD statuses and excludes BESS from the hydro static join;
- joins the daily energy candidates to static features by \`source_series_id\`.

The resulting files under \`data/processed/coes_static_temporal_bridge_2018_2026/\` are:

- \`P02_COES_series_static_candidate_crosswalk.csv\`;
- \`P02_COES_series_static_candidate_features.csv\`;
- \`P02_COES_static_target_candidate_panel.csv.gz\` (when the daily candidate target exists);
- \`P02_COES_static_temporal_candidate_manifest.json\`.

See \`docs/COES_STATIC_TEMPORAL_CSV_INTEGRATION.md\` for the complete runbook.

## Cleaning and modeling policy

Raw JSON/CSV are not modified. Explicit source values and source hashes remain available in long form. Numeric parsing is a candidate transformation only; it does not prove comparable physical quantities. No imputation, fuzzy identity matching, inferred capacity/head/flow, or invented validity interval is performed.

The CSV fichas carry a consultation timestamp in December 2026. They are current snapshots, not historical versions. An attribute present in a current ficha must not automatically be used as a feature at forecast origins in 2018–2026. Historical availability and validity require separate evidence and an as-of join.

The local Notebook 02 execution on 2026-12-09 attached 21 of the 230 temporal series to 21 distinct unit ficha IDs across six central ficha IDs. One BESS series was excluded and 208 series remained HOLD because no unique documentary rule was configured. The association uses the existing exact unit bridge (configured alias, COES parent/Equipadre, Equicodi, ficha 32, unit metadata and RAW hashes), then joins the unit element ID to the CSV unit dimension. This is a unit-ficha association candidate, not a Ptomedicodi or physical meter identity. The new `scripts/build_coes_unit_target_candidates.py` builds a unit-grain daily MWh candidate panel for only these mapped series; it refuses to aggregate multiple series to one unit and preserves unresolved point, physical boundary and `available_at` statuses. Gold and model training remain HOLD until those point-specific gates pass.\n