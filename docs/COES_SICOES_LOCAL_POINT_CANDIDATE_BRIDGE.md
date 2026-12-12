# COES temporal series ↔ SICOES local measurement-point candidates

**Status:** `CANDIDATE_ONLY`  
**Gold/training:** `HOLD`  
**Purpose:** reuse already recovered local SICOES profiles to shortlist measurement-point codes for COES temporal series that already have an exact unit-ficha candidate.

## Why this stage exists

The local project has two complementary assets:

1. 2018–2026 quarter-hour COES temporal series, with deterministic source-series IDs and a conservative series→central/unit ficha candidate bridge.
2. A recovered SICOES daily meter-list export with `measurement_date`, `measurement_point`, `company`, `central`, `unit`, daily reported total and 96 interval fields.

These data were already on the operator's machine. This stage does not download data or call an API.

The unit-bridge producer carries the validated parent central label
from the central bridge into `static_central_name`. If that field is absent in
an older local output, regenerate the unit bridge before running this stage:

```powershell
python scripts/build_coes_series_unit_static_bridge.py
python scripts/build_coes_sicoes_unit_point_candidate_bridge.py
```

The SICOES candidate builder normalizes `static_central_name` to its internal
`candidate_central_name` field. Do not edit or rename the generated CSV manually.

The SICOES `measurement_point` value is retained exactly as supplied by the recovered HTML export. The builder does **not** rename it to `Ptomedicodi`, nor assert that it is the physical measurement point for the 2018–2026 temporal series. It creates a review candidate only.

## Run locally

From the repository root, after the existing COES series/unit bridge and SICOES HTML recovery have completed:

```powershell
python scripts/build_coes_sicoes_unit_point_candidate_bridge.py
```

Optional explicit paths:

```powershell
python scripts/build_coes_sicoes_unit_point_candidate_bridge.py `
  --unit-bridge data/processed/coes_series_static_bridge_2018_2026/P02_COES_series_unit_static_bridge.csv `
  --sicoes-profiles data/interim/coes/sicoes_probe/recovered_from_html/coes_sicoes_daily_source_profiles_recovered.csv `
  --output-dir data/processed/coes_sicoes_unit_point_candidates_2018_2026
```

## Match rule

The builder admits only unit-ficha bridge rows with status `ATTACHED_UNIT_STATIC_CANDIDATE_POINT_AND_METER_UNVERIFIED` and technology `HYDRO`.

It then requires exact normalized equality of all three fields:

- COES unit-ficha candidate company ↔ SICOES company;
- COES central-ficha candidate name ↔ SICOES central;
- explicitly configured COES unit alias ↔ SICOES unit.

Normalization removes accents, spaces and punctuation for deterministic equality. It is not fuzzy matching. One source series and exactly one distinct SICOES `measurement_point` value must remain for the tuple. Multiple series or multiple points are held as ambiguous. A parent central point is never substituted for a unit point.

## Outputs

The versioned files are written under `data/processed/coes_sicoes_unit_point_candidates_2018_2026/`:

- `P02_COES_SICOES_unit_point_candidates_<input-signature>.csv`
- `P02_COES_SICOES_unit_point_candidates_<input-signature>.json`
- `P02_COES_SICOES_unit_point_candidates_<input-signature>.md`

The CSV preserves the COES series ID, central/unit ficha candidate IDs, SICOES company/central/unit strings, original SICOES point-code value, profile date coverage, 96-slot completeness, missing/zero/positive/negative daily-total counts, source file names and SHA-256 values.

## Interpretation limits

- `MATCHED_EXACT_TRIPLE_CANDIDATE_POINT_UNVERIFIED` means only that one local SICOES point-code value occurs with an exact company/central/unit tuple that is already a COES unit-ficha candidate.
- It does not establish that the SICOES point field is the official `Ptomedicodi`, that the point is the same meter used by the 2018–2026 source series, or that the physical boundary is generator terminals, SSAA or SEIN connection.
- The local profile window is only the recovered SICOES date range (currently November 2026); it does not prove that the point identity is historically valid over 2018–2026.
- Source quantity, unit, interval statistic, daily-total semantics, historical `available_at` and source revision/vintage policy remain independent gates.
- The script never aggregates or derives daily MWh, never alters source rows and always writes `measurement_point_identity_verified=false`, `ptomedicodi_verified=false`, `measurement_boundary_verified=false`, `gold_authorized=false` and `training_authorized=false`.

## Evidence already visible in the local audit

The operator's 2026-12-12 audit preview contains these exact SICOES identity tuples:

| Company | Central | Unit | SICOES source point value | Profile coverage |
|---|---|---|---:|---|
| ELECTROPERU | C.H. MANTARO | MRO1 | 31 | 30/30 dates |
| ELECTROPERU | C.H. MANTARO | MRO2 | 32 | 30/30 dates |

For both rows, the missingness audit shows all 30 daily reported totals missing, even though all 96 intervals are numeric and their sum is positive. These are therefore useful identity/profile candidates, but they are not usable daily target labels without a documented total/interval definition. The new script checks the full local file and reports its hashes rather than assuming the preview contains the complete population.

