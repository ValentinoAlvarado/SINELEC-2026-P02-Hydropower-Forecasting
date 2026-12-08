# P02 — RAW acquisition

## Objective

Automate source acquisition and preserve source-native responses locally. This phase does
not parse files, normalize units, build Bronze/Silver/Gold, aggregate measurements, create
features, or train models. The notebook is only an orchestrator; acquisition logic belongs
to reusable adapters and scripts.

## Local setup

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

For endpoints requiring an authorized session, provide secrets through the shell, never
through notebook literals or Git:

```powershell
$env:COES_COOKIE = "<authorized COES session cookie, if required>"
$env:COES_COMPANY_IDS = "<explicit comma-separated portal company IDs>"
```

The selected company list is a query parameter, not evidence of complete meter coverage.

## Execute from Jupyter

Open `notebooks/02_raw_acquisition.ipynb` and run all cells. By default it runs the
configured COES acquisition adapters over the requested historical range. It requires no
manually downloaded ZIP package. It calls:

- COES SICOES monthly source-native HTML acquisition.
- COES hydro portal monthly CSV acquisition.

The adapters preserve original response bytes, source-specific manifests, HTTP metadata
where available and SHA-256. Existing files are never silently replaced. A conflicting
response is retained as a separate run or causes a safe failure, not an overwrite.

## CLI alternative

```powershell
python scripts/acquire_raw_sources.py --source all --date-from 2018-01-01 --date-to 2026-12-01 --portal-start 2018-01 --portal-end 2026-11
```

## Institutional and gridded data

Acquisition states and requirements are maintained in `configs/phase3_acquisition.yaml`
and `configs/multisource_sources.yaml`.

ANA/SNIRH and SENAMHI may require authorized account/export operations. CDS requires
credentials and accepted dataset terms. NASA/JAXA products require their respective
accounts and usage terms. These are not hardcoded around or silently bypassed. Once
credentials and approved AOIs/stations exist, add provider-native acquisition adapters
and invoke them through the same orchestration interface.

MINEM and OSINERGMIN source originals are available from previously generated GitHub
Actions artifacts; these should be downloaded and archived locally before artifact
retention expires. Do not assume that an artifact is a permanent archive.

## Data handling rules

- `data/raw/` stays local and Git-ignored.
- Run metadata goes to `data/raw/_acquisition_runs/<run_id>/acquisition_manifest.json`.
- Original source files, ZIP containers and provider manifests are preserved.
- Record source, exact endpoint/resource, requested parameters/window, retrieval time,
  response status/content type, bytes and SHA-256 where available.
- Never claim a source was acquired if access failed or only a catalogue was inspected.
- Do not build Bronze/Silver/Gold or train in this phase.
