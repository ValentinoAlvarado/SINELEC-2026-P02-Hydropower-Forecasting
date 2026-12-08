# Running the COES meter crosswalk

## 1. Reproduce the historical point-catalogue crosswalk

The original catalogue audit used the POST meter snapshots for 2024 and 2025. Those raw snapshots were deliberately removed from the current Git tree during generated-output cleanup; they remain recoverable byte-for-byte from historical commit 7fb407a9aa8925b47a0492360cd8d74c4b1830a6.

To reproduce that exact historical run, restore the files to a local RAW directory (not to the former outputs folder and do not commit them):

~~~powershell
@'
from pathlib import Path
import subprocess

commit = "7fb407a9aa8925b47a0492360cd8d74c4b1830a6"
repo = Path.cwd()
destination = repo / "data/raw/coes/medidores_generation"
destination.mkdir(parents=True, exist_ok=True)

artifacts = [
    "coes_medidores_generacion_post_2024.json",
    "coes_medidores_generacion_post_2025.json",
]
for name in artifacts:
    historical_path = f"outputs/coes_generation_probe/{name}"
    payload = subprocess.check_output(
        ["git", "show", f"{commit}:{historical_path}"],
        cwd=repo,
    )
    (destination / name).write_bytes(payload)
    print(name, len(payload), "bytes")
'@ | python -
~~~

Then run the catalogue probe against those exact POST snapshots:

~~~powershell
uv run python scripts/probe_coes_measurement_catalog.py --meter-file "data/raw/coes/medidores_generation/coes_medidores_generacion_post_2024.json" --meter-file "data/raw/coes/medidores_generation/coes_medidores_generacion_post_2025.json"
~~~

This retrieves GET /api/Mediciones, preserves the catalogue response under
data/raw/coes/measurement_points/, and writes the exact-key crosswalk,
summary and SHA-256 manifest under data/interim/coes_point_catalog/.

The historical run is already summarized in
docs/evidence/COES_POINT_CATALOG_CROSSWALK_2026-12-06.md: 177 catalogue IDs,
432 distinct meter IDs, zero exact matches and 432 unresolved crosswalk rows.
The original payload hashes are recorded there. Do not treat a newly acquired
response as the same historical snapshot.

A successful Ptomedicodi match resolves only the catalogue's point-to-equipment
relationship (Equicodi). It does not prove plant, company, measurement boundary
or engineering units. Unmatched IDs remain in the output.

## 2. Crosswalk a new date-resolved generation-meter export against CDispatch

For a newly acquired date-resolved official 2025 MedidoresGeneracion export,
keep the original unchanged under data/raw/coes/medidores_generation/ and run:

~~~powershell
uv run python scripts/crosswalk_coes_medidores.py --meter-file "data/raw/coes/medidores_generation/MedidoresGeneracion_2025.json"
~~~

For CSV, change the extension and path. The CDispatch input defaults to
data/raw/coes/dispatch_year; override it with --dispatch-dir if needed.

Outputs are written to data/interim/coes_medidores_generation/:

- medidores_generation_raw_manifest.json: SHA-256, byte count, record count and schema fingerprint.
- medidores_generation_identity.csv: distinct source identity metadata.
- medidores_generation_coverage.csv: record/date/96-slot coverage by exact point code.
- medidores_generation_charcani_crosswalk.csv: exact point/date overlap for 151/152/153.
- medidores_generation_semantics_report.md: run result and limitations.

The crosswalk deliberately leaves every candidate at HOLD_UNVERIFIED. An exact
point/date match is not proof of common measurement boundary or semantics.
It does not infer units, resample 15-minute slots, convert MW/MWh, impute zeros,
or train models. Preserve original exports and request metadata.
