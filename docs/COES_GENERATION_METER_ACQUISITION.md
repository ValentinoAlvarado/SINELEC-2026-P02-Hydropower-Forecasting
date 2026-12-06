# COES generation-meter acquisition and metadata validation

## Existing GET probe

The preserved GET snapshots contain 954 records (2024) and 973 records (2025).
They expose `Ptomedicodi`, `TptoMediCodi`, `tipoinfocodidesc`,
`tptomedinomb` and H1-H96. In the 2024 payload, the only point label is
`MEDIDA ELECTRICA`; it does not identify a plant. The GET endpoint's official
help defines H1=00:15 through H96=00:00 as 15-minute intervals, but does not
define the engineering unit or identify the plant for each point code.

Official GET contract:
https://appserver.coes.org.pe/waMediciones/Help/Api/GET-api-MedidoresGeneracion_fechaInicio

## Next probe: documented POST metadata contract

COES also documents a POST variant for the same route. Its published response
schema includes fields absent from the preserved GET response, notably
`Medifecha`, `Central`, `Equinomb`, `Emprnomb`, `Fenergnomb`,
`Tgenernomb`, `Tipoinfocodi`, and `TptoMediCodi`.

Official POST contract:
https://appserver.coes.org.pe/waMediciones/Help/Api/POST-api-MedidoresGeneracion_fechaInicio

Run from the repository root:

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests\test_coes_generation_post_metadata.py
.\.venv\Scripts\python.exe scripts\probe_coes_generation_post_metadata.py --dates 2024-01-01,2025-01-01
```

The script preserves the POST response and writes per-year audit JSON plus
`post_metadata_probe_summary.json`. It extracts candidate associations between
`Ptomedicodi` and the returned central/equipment/company metadata. These are
candidates only: validate them against COES primary records before promoting
any plant into `configs/plants.yaml`.

## Scientific gates

- H1-H96 are documented as 96 quarter-hour intervals.
- The unit of the returned values is not established by the GET/POST help schema.
- The exact temporal meaning of each POST row must be checked against
  `Medifecha`, `FechaFila`, `DatePeriodo` and the applicable COES procedure.
- A returned `Central` label is metadata evidence, not by itself proof of
  hydropower technology or a stable historical point-to-plant mapping.
- Do not derive daily MWh, build canonical training observations, or run
  AutoGluon until plant identity, temporal semantics, target unit and data
  continuity are validated.
