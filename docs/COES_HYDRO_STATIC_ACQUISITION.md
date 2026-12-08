# COES hydroelectric plant and generating-unit static attributes

## Scope

The acquisition uses the existing seed inventory in configs/coes_hydro_technical_sheets.json (77 central element IDs, ficha 31). It does not assume that the seed inventory is the complete current COES fleet.

Each central detail page is inspected for unit links of the form verDetalle('<unit ficha id>', '<unit element id>'). The Anashironi page supplied for this implementation exposes verDetalle('32', '24348'). Therefore, the unit ficha ID and unit element ID are read from each COES link; unit IDs are not guessed from central codes.

## Run

**Recommended:** open [`notebooks/01_raw_bronze_silver.ipynb`](../notebooks/01_raw_bronze_silver.ipynb), sección 6 (SICOES) from the repository root and execute all cells. The notebook runs the acquisition, deterministic extraction, profile and 44-variable engineering assessment, displays pandas DataFrames, and writes a local SHA-256 run manifest. On a clean clone, keep `RUN_COES_ACQUISITION=True`; set `REFRESH_CENTRAL_PAGES=True` to refresh central HTML and retry unit discovery. Open it with PyCharm/VS Code using the project kernel, or install `jupyterlab` and run `jupyter lab`. RAW and generated CSV files remain local and are not committed.

The equivalent CLI sequence is:

From the repository root, execute:

    .\.venv\Scripts\python.exe scripts/acquire_coes_hydro_static.py

A one-central smoke test is available:

    .\.venv\Scripts\python.exe scripts/acquire_coes_hydro_static.py --max-centrals 1

If the run reports zero units, do not treat that as a successful extraction. The
central HTML cache may be stale. Refresh only the 77 central HTML pages while retaining
validated central JSON responses, then discover and acquire the unit sheets:

    .\.venv\Scripts\python.exe scripts/acquire_coes_hydro_static.py --refresh-central-pages

This option updates central HTML pages without replacing validated central JSON.
The parser checks href values, inline event attributes such as onclick, and JavaScript
calls across the complete page.

Rebuild tables without new web requests after acquisition:

    .\.venv\Scripts\python.exe scripts/acquire_coes_hydro_static.py --extract-only

Generate the 44-variable completeness profile from the central wide CSV:

    .\.venv\Scripts\python.exe scripts/profile_coes_central_ficha.py

Build the engineering assessment and conditional predictor shortlist:

    .\.venv\Scripts\python.exe scripts/assess_coes_central_static_features.py

See `docs/COES_STATIC_FEATURE_ASSESSMENT.md` for the classification rules,
the initial physical interpretation, the version/availability gate and output contracts.

The profile writes `coes_hydro_central_ficha_coverage.csv` and
`coes_hydro_central_ficha_profile_summary.json`. Coverage excludes blanks,
dashes and common missing-value tokens; numeric zero remains an observed value.
The profile reports numeric candidates and text values separately and does not
approve any variable for model use.

The --overwrite option is deliberately opt-in. Existing JSON is reused only when its manifest identity and SHA-256 match. The script does not replace invalid or untracked RAW files automatically. A run that finds zero units is now marked INCOMPLETE_UNIT_DISCOVERY rather than successful.

## Output layout

- data/raw/coes/technical_sheets/: central HTML pages and central JSON responses.
- data/raw/coes/technical_sheets/json/: central JSON manifests.
- data/raw/coes/technical_sheets/unit_pages/: generating-unit HTML pages.
- data/raw/coes/technical_sheets/unit_json/: generating-unit JSON and manifests.
- data/raw/coes/technical_sheets/acquisition_static_summary.json: acquisition log.
- data/interim/coes/technical_sheets/coes_hydro_central_ficha_wide.csv: one row per central, readable field keys, and one column per technical attribute. This is the primary 77-central CSV.
- data/interim/coes/technical_sheets/coes_hydro_central_ficha_long.csv: one row per central technical attribute, preserving raw value, label, unit, hierarchy and source hash.
- data/interim/coes/technical_sheets/coes_hydro_central_ficha_dictionary.csv: field keys, COES property IDs, labels, declared units and central coverage.
- data/interim/coes/technical_sheets/coes_hydro_central_ficha_coverage.csv: non-missing value coverage, numeric/text candidates, zero counts and coverage bands for each central attribute.
- data/interim/coes/technical_sheets/coes_hydro_central_ficha_profile_summary.json: population checks and profile totals.
- data/interim/coes/technical_sheets/coes_hydro_technical_items_long.csv: all central and unit properties in long form.
- data/interim/coes/technical_sheets/coes_hydro_plant_static_candidates_wide.csv: one row per central using source property IDs as column keys.
- data/interim/coes/technical_sheets/coes_hydro_unit_static_candidates_wide.csv: one row per unit.
- data/interim/coes/technical_sheets/coes_hydro_static_candidate_dictionary.csv: property IDs, labels, declared units and coverage.
- data/interim/coes/technical_sheets/coes_hydro_unit_catalog.csv: discovered unit IDs and central associations.
- data/interim/coes/technical_sheets/coes_hydro_ficha_metadata.csv: ficha metadata and source hashes.
- data/interim/coes/technical_sheets/coes_hydro_equipment_long.csv: equipment/group relations.
- data/interim/coes/technical_sheets/coes_hydro_static_extraction_summary.json: final counts and status.

## Interpretation contract

Raw HTML/JSON is immutable evidence. Numeric parsing is only a candidate transformation; original text and units remain in the long-form table. A value such as 11 is not automatically interpreted as a valid date or engineering measurement. Repeated properties are retained as JSON arrays in the wide candidate table rather than silently overwritten.

Central-level attributes and unit-level attributes remain separate. Do not sum or average unit ratings into central attributes without a documented engineering rule. Attributes with validity dates are versioned rather than timeless. The primary central deliverable is coes_hydro_central_ficha_wide.csv: one row per acquired central (77 rows when all 77 central RAW JSON files are available and valid). Empty source cells remain empty; displayed text is preserved, and repeated values are serialized as JSON arrays instead of being silently overwritten. Section-only headings without non-empty values or property metadata (including headings with an empty Valor field) are excluded from the wide measurement columns. Blank technical properties remain when COES supplies property/concept metadata. Use the long file and dictionary to audit each field's meaning and coverage.

The outputs are STATIC_CANDIDATE_REQUIRES_ENGINEERING_REVIEW; they do not by themselves authorize AutoGluon static features or model training.

The script performs polite sequential acquisition with retry/backoff and a configurable pause. It stores only source data and generated metadata locally; no RAW responses or user-provided Excel workbook are committed to Git.
