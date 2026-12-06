# Running the COES meter crosswalk

## 1. Acquire the measurement-point catalogue and join point IDs

After the generation-meter response files are available locally, run:

```powershell
uv run python scripts/probe_coes_measurement_catalog.py `
  --meter-file "outputs/coes_generation_probe/coes_medidores_generacion_2024.json" `
  --meter-file "outputs/coes_generation_probe/coes_medidores_generacion_2025.json"
```

This retrieves `GET /api/Mediciones`, preserves the unmodified response under
`data/raw/coes/measurement_points/`, and writes the exact-key crosswalk,
summary and SHA-256 manifest under `data/interim/coes_point_catalog/`.

A successful `Ptomedicodi` match resolves only the catalogue's point-to-equipment
relationship (`Equicodi`). It does not prove plant, company, measurement boundary
or engineering units. Unmatched IDs remain in the output.

## 2. Crosswalk the date-resolved generation-meter export against CDispatch

After downloading the official 2025 `MedidoresGeneracion` export from COES/SICOES,
keep the original file unchanged and run:

```powershell
uv run python scripts/crosswalk_coes_medidores.py --meter-file "data/raw/coes/medidores_generation/MedidoresGeneracion_2025.json"
```

For CSV, change the extension and path. The CDispatch input defaults to
`data/raw/coes/dispatch_year`; override it with `--dispatch-dir` if needed.

Outputs are written to `data/interim/coes_medidores_generation/`:

- `medidores_generation_raw_manifest.json`: SHA-256, byte count, record count and schema fingerprint.
- `medidores_generation_identity.csv`: distinct source identity metadata.
- `medidores_generation_coverage.csv`: record/date/96-slot coverage by exact point code.
- `medidores_generation_charcani_crosswalk.csv`: exact point/date overlap for 151/152/153.
- `medidores_generation_semantics_report.md`: run result and limitations.

The crosswalk deliberately leaves every candidate at `HOLD_UNVERIFIED`. An exact
point/date match is not proof of common measurement boundary or semantics.
It does not infer units, resample 15-minute slots, convert MW/MWh, impute zeros,
or train models. Preserve original exports and request metadata.
