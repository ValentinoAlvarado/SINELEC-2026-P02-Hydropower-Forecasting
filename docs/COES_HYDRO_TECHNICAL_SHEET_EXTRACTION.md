# COES hydro technical-sheet extraction

## Acquisition state

The 77 detail pages were acquired as raw HTML. Their HTML contains an empty
`#detalle_ficha_tecnica` container and loads the detail view through two
JavaScript assets:

- `/Portal/Areas/Equipamiento/Content/Script/fichatecnica/fichatecnicadetalle.js?v=1.2.4`
- `/Portal/Areas/Equipamiento/Content/Script/fichatecnica/fichatecnicadetallevista.js?v=1.2.4`

The HTML snapshot alone does not contain the technical-sheet fields. Do not
parse it as if it were the rendered page and do not populate engineering
values from the inventory labels.

## Discover the live request contract

Run from the repository root in the project virtual environment:

```powershell
python scripts/discover_coes_hydro_technical_sheet_api.py
```

The script downloads and hashes both JavaScript assets, preserves them under
`data/raw/coes/technical_sheets/javascript_discovery/assets/`, and writes
`javascript_discovery_report.json` with URL literals and request-call contexts.

Review the actual request code and determine, for every request:
- HTTP method and exact URL;
- query/body parameter names and how `idFicha` and `idElemento` are supplied;
- response content type and schema;
- whether the response contains the complete ficha or only a partial view;
- pagination, related tabs, export endpoints, and linked documents.

Do not treat a URL literal as a verified endpoint until a live response has
been captured with its request parameters and response hash. Preserve every
response as raw data with a manifest.

## Required normalized output (subsequent extraction stage)

Use a long-form observation table rather than prematurely forcing all fields
into one static row:

| Field | Meaning |
|---|---|
| `plant_id` | Stable project crosswalk key; never infer from display name alone |
| `coes_element_id` | COES `idElemento` |
| `variable_code` | Source field identifier/label |
| `raw_value` | Original value exactly as published |
| `normalized_value` | Parsed numeric/category value, nullable |
| `unit` | Explicit source unit; never infer silently |
| `source_url` | Exact ficha or API URL |
| `retrieved_at_utc` | Retrieval timestamp |
| `valid_from`, `valid_to` | Engineering validity interval when supplied |
| `source_sha256` | Hash of raw source response |
| `extraction_status` | Parsed, ambiguous, missing, or manually reviewed |

Only after field-level review should the project publish a one-row-per-plant
static-feature table. Characteristics with changes or effective dates must
remain versioned and be joined as-of forecast origin, not copied into
AutoGluon's static table.

## Scientific safeguards

- The 77-row inventory is transcribed from user-provided screenshots and is
  not yet independently verified against the live COES catalogue.
- Never infer reservoir type, regulation regime, installed/effective power,
  head, storage capacity, or operating constraints from a plant name.
- Preserve missing/ambiguous fields as null and record the reason.
- A successful HTTP download is acquisition evidence, not engineering
  validation or permission to use a field as a model feature.
