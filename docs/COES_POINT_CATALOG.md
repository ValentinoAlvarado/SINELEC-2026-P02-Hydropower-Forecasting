# COES measurement-point catalogue audit

## Purpose

GET https://appserver.coes.org.pe/waMediciones/api/Mediciones returns a point catalogue with:

- Ptomedicodi: measurement-point identifier
- Ptomedielenomb: point label
- Ptomedidesc: point description
- Equicodi: equipment identifier
- Lastdate: last modification timestamp

A local probe on 2026-12-06 returned 177 rows. Examples included CH_SAN GABAN III (Ptomedicodi=65333, Equicodi=22468) and CARHUAQUERO_CS (Ptomedicodi=61800, Equicodi=23437). This is evidence of a point-to-equipment catalogue, not a complete generating-plant registry.

## Reproduce the recorded crosswalk

The exact historical meter inputs are not present in the current Git tree. The original POST snapshots can be restored locally, byte-for-byte, from commit 7fb407a9aa8925b47a0492360cd8d74c4b1830a6 using the Python recovery procedure in COES_MEDIDORES_GENERACION_RUNBOOK.md.

The recorded result is retained in docs/evidence/COES_POINT_CATALOG_CROSSWALK_2026-12-06.md: 177 catalogue records, 432 unique meter point IDs, zero exact matches and 432 unmatched IDs. The note contains SHA-256 values for the original payloads and the historical recovery commit.

To execute the probe after recovering those files into data/raw/coes/medidores_generation/:

~~~powershell
uv run python scripts/probe_coes_measurement_catalog.py --meter-file data/raw/coes/medidores_generation/coes_medidores_generacion_post_2024.json --meter-file data/raw/coes/medidores_generation/coes_medidores_generacion_post_2025.json
~~~

The script preserves the raw catalogue under data/raw/coes/measurement_points/ and writes a point-ID crosswalk, summary and SHA-256 manifest under data/interim/coes_point_catalog/. Keep these generated/raw objects local; do not commit the large JSON files.

## Interpretation limits

- Join is exact on Ptomedicodi; no fuzzy name matching is used.
- A successful match resolves only Ptomedicodi → Equicodi and point label.
- It does not prove the generating plant, company, measurement boundary, source quantity, engineering unit, time-zone/date convention, interval semantics or permission for research use.
- Lastdate is catalogue modification metadata, not proof that the point was active for every historical observation.
- Unmatched IDs remain visible; they are not dropped.
- 0001-01-01 placeholder dates are excluded from valid-date coverage.
- POTENCIA ACTIVA GEN and POTENCIA REACT GEN remain distinct categories. The word “potencia” is not sufficient to infer whether H1-H96 represent instantaneous power, average power, energy, or another reported value.

## Multi-source identity resolution still required

The next identity layer must reconcile the COES point/equipment catalogue against independent official inventories:

1. MINEM annual statistical publications and official generating-unit/plant listings.
2. OSINERGMIN plant inventory/GIS, including coordinates, installed/effective capacity, company and hydraulic characteristics.
3. ANA basin and hydrological-station information.
4. SENAMHI hydrometeorological station metadata and observations.

Those external datasets must be archived with retrieval date, source URL, licence/terms, schema, file hash and validity period. Candidate plant matches should use official identifiers first, then company/equipment and geographic evidence. Names alone are not proof. Every match must retain its evidence and confidence/status.

## Current gate

The current branch deliberately does not contain the full 177-record catalogue response or the large meter payloads. The compact historical note preserves the audit counts, no-match outcome and raw payload hashes; the original files remain recoverable from the cited Git history. No plant cohort is approved and no empirical training is authorized by this catalogue alone.
