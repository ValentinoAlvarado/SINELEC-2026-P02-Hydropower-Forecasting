# COES generation-meter acquisition and metadata validation

## Historical GET probe

The original GET snapshots contained 954 records (2024) and 973 records (2025). They exposed Ptomedicodi, TptoMediCodi, tipoinfocodidesc, tptomedinomb and H1-H96. The official GET help defines H1=00:15 through H96=00:00 as 15-minute intervals, but does not define the engineering unit or identify the plant for each point code.

The raw GET/POST snapshots and audits were removed from the current tree as generated/raw outputs, but their historical byte hashes and counts are preserved in docs/evidence/COES_POINT_CATALOG_CROSSWALK_2026-12-06.md. The parent commit 7fb407a9aa8925b47a0492360cd8d74c4b1830a6 contains the original files; do not regenerate different responses and call them the same snapshots.

Official GET contract:
https://appserver.coes.org.pe/waMediciones/Help/Api/GET-api-MedidoresGeneracion_fechaInicio

## Portal daily-energy candidate — reconnaissance only (2026-12-07)

A read-only inspection of the COES [Medidores de Generación portal](https://www.coes.org.pe/Portal/mediciones/medidoresgeneracion) showed a table with Fecha, Punto Medición, Empresa, Central, Unidad, Total Energía Activa (MWh) and 96 quarter-hour columns. The table is a candidate path for a directly reported daily active-energy target. A one-day structural/consistency check is recorded in:

- docs/evidence/COES_DAILY_ENERGY_PORTAL_RECONNAISSANCE_2026-12-07.md

This reconnaissance is not a raw export. No source bytes or SHA-256 were obtained in that inspection. The day boundary, aggregation definition, physical measurement boundary, exact filter state, point identity, publication timestamp and historical coverage remain to be confirmed from an original CSV and applicable COES documentation. The field label alone does not authorize `generation_energy_mwh`.

Do not confuse the portal's main results-table export with the separate modal used by the existing `download_coes_hydro_portal.py` flow. The current monthly downloader validates a `fechahora` CSV contract for interval active-power data; it is not proof that the portal's daily-energy column is present in that file.

## Documented POST metadata contract

The published POST schema includes Medifecha, Central, Equinomb, Emprnomb, Fenergnomb, Tgenernomb, Tipoinfocodi and TptoMediCodi. The preserved payload-level audit found that most date and identity fields were null or sentinel values, with Emprcodi and Equicodi equal to zero. Therefore, the POST variant did not solve the crosswalk or temporal problem in the actual response.

Official POST contract:
https://appserver.coes.org.pe/waMediciones/Help/Api/POST-api-MedidoresGeneracion_fechaInicio

## Re-run acquisition

Run from the repository root:

- .venv/Scripts/python.exe -m pytest -q tests/test_coes_generation_post_metadata.py
- .venv/Scripts/python.exe scripts/probe_coes_generation_post_metadata.py --dates 2024-01-01,2025-01-01

Original raw outputs should remain local/ignored unless an approved archival destination is used. The compact versioned crosswalk evidence is the reproducible record of the historical run.

## Scientific gates

- H1-H96 are documented as 96 quarter-hour intervals.
- The unit of the returned values is not established by the GET/POST help schema.
- The exact temporal meaning of each POST row must be checked against Medifecha, FechaFila, DatePeriodo and the applicable COES procedure.
- A returned Central label is metadata evidence, not by itself proof of hydropower technology or a stable historical point-to-plant mapping.
- Do not derive daily MWh, build canonical training observations, or run AutoGluon until plant identity, temporal semantics, target unit and data continuity are validated.
