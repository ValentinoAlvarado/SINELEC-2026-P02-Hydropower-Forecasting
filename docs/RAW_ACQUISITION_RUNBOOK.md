# P02 — RAW acquisition and audit

## Role of the notebook

`notebooks/02_raw_acquisition.ipynb` is the **container and source-of-truth report for each acquisition run**. It executes the acquisition code, captures stdout/stderr and duration, inventories local RAW files with SHA-256, reads provider manifests, summarizes coverage signals and writes a per-run audit report. Python modules perform the mechanical HTTP/file work; the notebook is responsible for the complete human-readable audit.

The acquisition phase ends at immutable RAW. It does not build Bronze, Silver, Gold, analytical features, daily aggregations or train models.

## Local setup

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
python -m pip install ipykernel
```

Use an authorized COES session cookie only when the provider requires it:

```powershell
$env:COES_COOKIE = "<authorized COES session cookie>"
```

Never put cookies or tokens in notebook cells, YAML, logs, or Git.

## Run

Open `notebooks/02_raw_acquisition.ipynb` and execute all cells. The notebook's default source selection is `all` and invokes:

- COES SICOES monthly HTML acquisition;
- COES portal monthly original CSV acquisition;
- MINEM official CSV/XLSX acquisition;
- OSINERGMIN original ArcGIS GeoJSON acquisition.

The command-line equivalent is:

```powershell
python scripts/acquire_raw_sources.py --source all --date-from 2018-01-01 --date-to 2026-12-01 --portal-start 2018-01 --portal-end 2026-11
```

Use a single source choice for resuming a failed component without repeating other providers.

## Audit outputs

Every notebook run gets a unique directory:

`outputs/raw_acquisition/<run_id>/`

It contains:
- `run_parameters.json`: exact requested source selection, date windows and non-secret runtime settings;
- `orchestrator_execution.json`: command, start/end, duration and return code;
- `stdout.log` and `stderr.log`: full captured execution output;
- `raw_file_inventory.csv`: relative path, byte size, SHA-256 and local modification timestamp;
- `source_manifest_audit.csv`: source manifests, requested windows, pagination/resource counts and errors;
- `acquisition_audit_report.json`: consolidated summary, limitations and explicit statements that no transformations or training took place.

Original files and their source-native manifests are stored under `data/raw/`. The run-level script manifest is stored below `data/raw/_acquisition_runs/`. `data/raw/` is Git-ignored.

## Interpret results correctly

- COES SICOES HTML is retained byte-for-byte. An empty terminal page, short-page heuristic, or page limit is pagination evidence, not certification of all meter points or historical completeness.
- The current COES Portal CSV client validates an interval `fechahora` response. It does not establish that the file contains the portal's separate reported daily-energy total.
- MINEM capacity/company resources and the OSINERGMIN ArcGIS layer are source-native contextual metadata, not daily generation observations.
- ANA/SNIRH, SENAMHI station series, PISCO, ERA5-Land, SM2RAIN, GSMaP, IMERG and SEAS5 remain not acquired until the exact original data files and source provenance are present. Account, authorization, station/AOI, terms or license requirements must not be bypassed.

A source may be marked downloaded while its scientific coverage remains uncertified. SHA-256 verifies byte identity only. The notebook must keep acquisition status, archive status, coverage evidence and scientific approval as separate concepts.

## Reproducibility

Do not use GitHub Actions artifacts as the only RAW archive. Artifacts have retention limits; download and archive them locally or to an approved durable object store, then verify SHA-256. Never overwrite conflicting RAW files or delete existing local data to make a run pass.
