# COES LECT6 equipment identity audit

**Admission status: HOLD.** This work establishes equipment-catalogue relationships and produces auditable plant/equipment candidates. It does not approve a hydropower cohort or a generation-energy target.

## Why this audit exists

The project has two distinct COES data models that must not be mixed:

- `GET /waMediciones/api/Mediciones?lectcodi=6` returns CDispatch executed profiles with 48 half-hour slots (`H1`–`H48`).
- `GET /waMediciones/api/MedidoresGeneracion` is a separate generation-meter resource with 96 quarter-hour slots (`H1`–`H96`).

See [`COES_MEASUREMENT_SEMANTICS.md`](COES_MEASUREMENT_SEMANTICS.md). The LECT6 records include `CodigoEquipo`, while the official equipment API exposes `EQUICODI` and `FAMCODI`. This audit uses exact identifiers rather than fuzzy names.

## Execution

Run from the repository root, after the weekly LECT6 JSON files and point catalogue have been acquired:

```powershell
python scripts/audit_coes_lect6_equipment.py
python scripts/build_coes_hydro_parent_child_crosswalk.py
```

The first script:

1. Reuses or retrieves COES `Equipo` and `Familia` catalogues.
2. Reads the weekly `coes_dispatch_lect6_*.json` files and inventories equipment with `Tipoinfoabrev=MW`.
3. Joins `CodigoEquipo` exactly to `EQUICODI` and adds official family metadata.
4. Retrieves each observed equipment detail through the parameterized `Equipamiento` endpoint. It deliberately never calls the unfiltered `/Equipamiento` endpoint.
5. Writes an identity inventory, detail-query audit and SHA-256 manifest.

The second script:

1. Selects records classified by COES as `CENTRAL HIDROELÉCTRICA`.
2. Queries `GET /waEquipamiento/api/Equipamiento?equipadre=<EQUICODI>` for direct children.
3. Compares returned child equipment codes with equipment observed in LECT6 MW records.
4. Writes direct parent-child evidence, candidate point-to-plant links, request audit and hashes.

Both scripts cache raw API responses under `data/raw/coes/equipment_api/`. Generated CSVs and manifests are written under `data/interim/coes_equipment_identity/`. The downloaded raw responses and generated audit outputs are not intended to be committed to Git.

## Recorded execution evidence

The repository owner executed `audit_coes_lect6_equipment.py` locally. The terminal output reported:

| Check | Observed result |
|---|---:|
| Weekly LECT6 files read | 417 |
| Distinct MW equipment codes | 185 |
| Exact `CodigoEquipo` → `EQUICODI` matches | 185 / 185 |
| Equipment detail queries successful | 185 / 185 |
| COES point catalogue rows | 177 |
| Equipment classified as `CENTRAL HIDROELÉCTRICA` | 82 |
| Generator equipment classified as `GENERADOR TERMOELÉCTRICO` | 58 |
| Equipment classified as `CENTRAL TERMOELÉCTRICA` | 16 |
| Equipment classified as `CENTRAL SOLAR` | 13 |
| Equipment classified as `CENTRAL EOLICA` | 10 |
| Equipment classified as `GENERADOR EOLICO` | 4 |
| Equipment classified as `GENERADOR SOLAR` | 2 |

The resulting identity CSV SHA-256 reported in the terminal was:

`9f903197ece86d2d4b1880842eab1ee221f5a9838934ecce1e3f8c55e306b425`

This is execution evidence supplied by the repository owner; generated local data files are not included in this commit.

## Interpretation and scientific limits

- The 185/185 match establishes an exact equipment-catalogue identifier match for the observed LECT6 equipment. It is not an independent confirmation of a generating-unit meter boundary.
- The 82 rows classified as `CENTRAL HIDROELÉCTRICA` are COES equipment-family classifications. Do not treat this count as an approved sample of 82 independent plants.
- `DIRECT_CHILD_MATCH` in the second output means the COES equipment hierarchy query returned that equipment as a direct child of a hydro-family equipment record. It is a candidate identity relationship, not proof that the child's MW is a complete plant-level net-generation measurement.
- `SELF_EQUIPMENT_FAMILY_HYDRO_CENTRAL` records a LECT6 equipment code whose own official family is `CENTRAL HIDROELÉCTRICA`; it remains provisional as a measurement-boundary mapping.
- The `equipadre` hierarchy script is a separate execution stage. Its API results must be reviewed before using any candidate crosswalk. An unsuccessful/empty API response is not evidence that the plant has no generating units.
- Family and equipment metadata do not verify whether H1–H48 values are instantaneous power, interval-average power, dispatch estimates, or another statistic.
- No MW-to-MWh conversion, daily target construction, missing-value imputation, cohort approval, or model training is authorized by these scripts.

## Outputs

| Output | Purpose |
|---|---|
| `lect6_equipment_identity.csv` | LECT6 MW equipment joined to official COES `Equipo` and `Familia` data |
| `equipment_detail_api_audit.csv` | Per-equipment detail-query status and errors |
| `build_manifest.json` | Counts, endpoint policy and SHA-256 hashes |
| `hydro_central_children.csv` | Direct COES hierarchy parent-child rows |
| `hydro_meter_plant_crosswalk_candidates.csv` | Candidate associations between hydro-family parent equipment and LECT6 MW equipment |
| `hydro_parent_children_api_audit.csv` | Per-parent query status and returned-row counts |
| `hydro_parent_child_manifest.json` | Crosswalk counts and SHA-256 hashes |

COES API help: <https://appserver.coes.org.pe/waEquipamiento/Help>