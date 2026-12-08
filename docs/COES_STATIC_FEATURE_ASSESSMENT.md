# COES central static-feature assessment

**Scope:** 77 central technical sheets, SICOES ficha 31  
**Snapshot:** 2026-12-08  
**Decision state:** `CANDIDATE_ASSESSMENT_ONLY`  
**Training authorization:** `false`  
**Target authorization:** `TARGET_HOLD`

## 1. Reproducible execution

**Notebook interface:** [`notebooks/01_raw_bronze_silver.ipynb`](../notebooks/01_raw_bronze_silver.ipynb), sección 6 (SICOES). It orchestrates acquisition, extraction, profiling and engineering classification, then presents the aggregated results as pandas DataFrames and writes a local SHA-256 run manifest. Start Jupyter from the repository root:

```powershell
python -m pip install -e ".[dev]"
# Opcional: solo si vas a iniciar JupyterLab desde la terminal
python -m pip install jupyterlab
jupyter lab
```

Open notebook 01 and execute the SICOES section (or run all cells when the interval RAW inputs are also available). For a clean clone, `RUN_COES_ACQUISITION=True` downloads/reuses validated source evidence. Set `REFRESH_CENTRAL_PAGES=True` to refresh the central HTML and retry unit discovery. Do not enable RAW overwrite for ordinary replication.

The notebook is the analysis interface; scripts remain the reusable execution layer. The notebook reads no user-specific absolute paths. It shows only the variable-level aggregate matrix, not the central-level wide table. RAW files, intermediate CSVs and the run manifest remain local and are excluded from Git. The manifest records input/code/output hashes, runtime versions and gate states without embedding central measurements.

### CLI equivalent

Run after the RAW acquisition has completed:

Run after generating the central technical-sheet CSVs and their coverage profile:

```powershell
& .\.venv\Scripts\python.exe scripts/acquire_coes_hydro_static.py --extract-only
& .\.venv\Scripts\python.exe scripts/profile_coes_central_ficha.py
& .\.venv\Scripts\python.exe scripts/assess_coes_central_static_features.py
```

The assessment reads all four local source artefacts:

- `coes_hydro_central_ficha_wide.csv`
- `coes_hydro_central_ficha_coverage.csv`
- `coes_hydro_central_ficha_dictionary.csv`
- `coes_hydro_central_ficha_long.csv`

It checks that the wide table has 77 nonempty unique central identifiers and that its 44 `p<id>_` attributes align exactly with the coverage profile and dictionary. It independently recalculates non-missing, missing, numeric/text, zero, unique-value and coverage metrics from the wide table; a stale or inconsistent coverage file stops the assessment and requires rerunning the profile. It also reconciles long-form values against each central/property cell in the wide table, preserving repeated values and reporting any disagreement. Central rows in the long-form must cover the same central identifiers as the wide table; unit-level records are not accepted in this central-ficha audit.

Outputs:

- `coes_hydro_central_ficha_assessment.csv`: one row per COES attribute, with coverage, observed type, engineering interpretation, predictor role, decision, cardinality, long-form record/central counts and wide/long discrepancy count.
- `coes_hydro_static_feature_shortlist.csv`: conditional candidates only; this is not an approved modelling list.
- `coes_hydro_static_assessment_summary.json`: population and decision counts.

## 2. Population and availability evidence

The user-run profile established:

| Indicator | Result |
|---|---:|
| Central records | 77 |
| Unique, nonempty central IDs | 77 |
| COES attributes assessed | 44 |
| Complete (100%) coverage | 5 |
| High (90–99.9%) coverage | 2 |
| Moderate (70–89.9%) coverage | 1 |
| Low (30–69.9%) coverage | 1 |
| Sparse (greater than 0% and below 30%) | 25 |
| No observed values | 10 |
| Variables containing literal zero | 5 |
| Variables mixing numeric and text observations | 6 |

Coverage excludes blank cells, dashes and common missing-value tokens. A literal zero counts as an observation. Absence is not converted to zero.

Previously inspected high-priority examples (the full assessment CSV recomputes all fields from the user's actual local CSVs):

| COES property | Label | Observed coverage | Preliminary interpretation |
|---|---|---:|---|
| `p46` | Potencia efectiva | 77/77 | Capacity-related static candidate; version and boundary still require verification |
| `p1483` | Potencia garantizada | 77/77 | Capacity/guarantee candidate; check definition and redundancy with effective power |
| `p932` | Rendimiento | 77/77 | High availability does not resolve the dimensional/semantic definition |
| `p330` | Servicios auxiliares | 76/77 | Potential operational parameter; clarify gross/net measurement boundary |
| `p941` | Potencia mínima | 76/77 | Operating constraint; validate applicability and effective date |
| `p1972` | Caudal turbinado a potencia efectiva | 9/77 | Hydraulically relevant but only usable for a clearly defined subpopulation at present |

The 44-column profile summary is not itself a variable-selection decision. In particular, the coverage band does not certify physical meaning, source validity or forecast-origin availability.

## 3. Engineering classification rules

The script applies explicit conservative rules to the label, field key, section and declared unit. It preserves original profile counts and does not impute values or convert raw strings to numeric model features.

| Attribute family | Typical COES fields / labels | Physical role | Preliminary decision |
|---|---|---|---|
| Effective, guaranteed and minimum power | `p46`, `p1483`, `p941` | Capacity and operating envelope | `CONDITIONAL_CANDIDATE`; verify MW, plant identity, measurement boundary, vintage and validity dates |
| Auxiliary services | `p330` | Own-use load / net-vs-gross boundary | `CONDITIONAL_CANDIDATE`; do not use until the target boundary is compatible |
| Performance / efficiency label | `p932` | Potential hydraulic-energy conversion indicator | `REQUIRES_ENGINEERING_REVIEW`; define numerator, denominator and unit before modelling |
| Central type | `p1488` | Plant technology / regulation category | `CONDITIONAL_CANDIDATE`; normalize category vocabulary and retain unknown/mixed values |
| Turbine counts by type | `p1967`–`p1971` and total count | Installed configuration | `CONDITIONAL_CANDIDATE`; validate arithmetic reconciliation, zero semantics and configuration vintage |
| Commercial operation date | `p1977` | Asset age / technology vintage | `CONDITIONAL_CANDIDATE`; derive age as of target date after date validation; do not feed raw date as a free-form category |
| Design flow and discharge constraints | e.g. `p1972`, irrigation restrictions and reservoir discharge fields | Hydraulic capability / competing water-use constraints | Conditional only after hydraulic linkage and adequate coverage; sparse fields are subset-only or held |
| Reservoir volume and travel time | annual, seasonal, weekly and daily/hourly regulation properties | Storage, regulation and routing | Conditional for a linked reservoir/plant subset; verify applicability, unit, time regime and validity |
| Suspended solids limit | `p2256` | Water-quality operating constraint | Engineering review; clarify concentration basis, units, monitoring provenance and applicability |
| CVSS cost | `p2257` | Economic/operating cost | Exclude from the first physical generation model; consider only in a separately justified dispatch/cost experiment |
| Company, operator, plant and reservoir names | name/denomination fields | Entity and crosswalk metadata | `METADATA_ONLY`; use for source joins, not direct model features |
| Bathymetry, hydraulic scheme, reservoir technical attachments and one-line diagrams | file/document fields | Documentary evidence | `METADATA_ONLY`; parse documents into separately validated physical attributes before use |

The CSV assessment contains the exact property label, declared unit, count, coverage percentage, missing count, zeros, candidate numeric/text counts, unique-value count, candidate numeric range, cardinality ratio, long-form row/central counts and wide/long disagreement count for every property. Dictionary/profile label, hierarchy and unit metadata are cross-checked. If labels or units are mixed across records, retain the review flag; do not silently harmonize. If the wide and long files disagree for a property, a conditional candidate is demoted to engineering review.

## 4. Predictor governance

No COES static feature is marked `APPROVED_CANDIDATE` by this script. Even a property with 100% coverage is only a candidate until the following are verified:

1. Source identity and COES property definition.
2. Physical unit and measurement/engineering meaning.
3. Plant identity crosswalk and spatial/hydraulic association where relevant.
4. `metadata_available_at <= forecast_origin`.
5. Validity interval covering the target date.
6. Whether the value can change because of uprating, rehabilitation, reservoir works or operating restrictions.
7. Whether it is redundant with another feature or a proxy for the target/dispatch process.

A capacity attribute may be considered as a scale normalizer only after the target has been approved; capacity is not energy and must never replace the MWh target. Auxiliary-services power must not be mixed with plant generation until the target's measurement boundary is resolved.

For low-coverage attributes, do not fill missing values with zero or treat missingness as physical absence. A sparse hydraulic property may remain valuable for a reservoir-matched or plant-subset study, but it is not an eligible global feature for the complete 77-central panel at the current coverage.

Names, company/operator labels and file-existence markers are not direct predictors. If useful, they should serve as keys to separately sourced, versioned crosswalks or document extraction workstreams.

## 5. Initial shortlist policy

The first baseline should avoid an indiscriminate 44-feature matrix.

- **Prioritize for engineering verification as conditional static candidates:** effective power (`p46`), guaranteed power (`p1483`), auxiliary services (`p330`), central type (`p1488`) and turbine configuration counts (`p1967`–`p1971`).
- **Keep under operational-constraint review:** minimum power (`p941`). Do not promote it to installed-capacity/static capability until its technical or contractual meaning and validity are established.
- **Hold for semantics:** performance (`p932`), including explicit dimensional and formula verification.
- **Subpopulation-only until coverage improves:** design/operating flows, reservoir storage, reservoir discharge, travel time and irrigation restrictions.
- **Keep out of the direct feature matrix:** names, company/operator identifiers, document markers and CVSS cost in the first physical generation model.

This is a verification order, not a claim that all listed variables are approved or available at every forecast origin. The generated `coes_hydro_static_feature_shortlist.csv` applies the same rulebook to the actual observed coverage and keeps non-candidates in the full assessment matrix.

## 6. Model and target gates remain closed

The repository target contract defines `generation_energy_mwh` / `gen_mwh` as MWh per verified plant-boundary operating day and remains `TARGET_HOLD`. The canonical target, plant/unit meter boundary, availability timestamp, point crosswalk and source-vintage semantics are not yet approved. `gold_authorized` and `training_authorized` remain false.

The central ficha extraction is complete for the 77-record seed inventory. Generating-unit discovery remains unresolved (zero discovered units in the latest recorded run). Do not infer unit features from central fichas or assume the 77-record seed is the full current SEIN hydro fleet.

## 7. Scope and limitations

This assessment is an auditable first-pass engineering review from COES ficha labels, declared units and observed completeness. It is not an independent validation of each technical-sheet value, a metrological certification, an operational availability proof or a feature-importance experiment. It does not replace source documentation, expert review or an as-of-origin backtest.
