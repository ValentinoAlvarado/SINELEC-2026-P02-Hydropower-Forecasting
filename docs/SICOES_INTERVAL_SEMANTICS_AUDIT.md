# SICOES 96-slot interval semantics — engineering gate

## Scope

This document records the evidence for the 96 daily fields exported by SICOES.
It does not certify the physical unit, statistical meaning, meter boundary, or
plant identity of those values.

## Source-schema evidence

The COES Medidores de Generación API documents a Demanda96DTO response with
96 fields H1 through H96. The documented labels begin H1=00:15, H2=00:30,
H3=00:45, H4=01:00 and end H96=00:00. This is a quarter-hour sequence
consistent with interval-ending labels.

Primary source:
https://appserver.coes.org.pe/waMediciones/Help/Api/GET-api-MedidoresGeneracion_fechaInicio

Osinergmin Resolution 173-2024-OS/CD (PR-20) provides regulatory context for
15-minute integration intervals. This supports the temporal resolution, but
does not define the unit or statistic of H1..H96 for every SICOES export.
https://cdn.www.gob.pe/uploads/document/file/7092541/6098155-resolucion-173-2024-os-cd.pdf

## Evidence from the operator-run profile audit

- 5,100 daily profiles from 170 measurement points over 30 days.
- 5,100 profiles with 96 numeric values and 96 distinct interval labels.
- 3,879 positive reported daily totals; 659 missing, 507 zero, 55 negative.
- Median ratio sum(H1..H96) / reported daily total: 4.000000.
- 3,765 positive-total profiles within 4 ± 0.001; 114 outside tolerance.

A ratio near four is consistent with the hypothesis that the 96 values are
quarter-hour average power and the daily total is energy:
E_day = 0.25 h * sum(P_i). It is not proof. Scale factors, formatting
conventions, or another source definition could produce a similar pattern.
The portal daily-total label is not independent metrological validation.

## Engineering decision

| Question | Status |
|---|---|
| 96-field quarter-hour structure | Supported by COES API schema |
| Label convention | H1=00:15 … H96=00:00 |
| Unit of H1..H96 | UNVERIFIED |
| Statistic: interval mean, interval energy, instantaneous sample | UNVERIFIED |
| Meaning, unit and boundary of daily total | UNVERIFIED beyond portal label |
| Point-to-unit/plant identity | UNVERIFIED |
| Daily MWh reconstruction | NOT AUTHORIZED |
| Gold dataset / model training | NOT AUTHORIZED |

Do not use Simpson or trapezoidal quadrature while the measurement statistic is
unknown. If values are interval-average power, energy is a block sum (0.25 h
per interval), not numerical quadrature over instantaneous samples. If values
are interval energy, sum only after unit confirmation. If values are
instantaneous samples, an explicit sample-time convention is required first.

## Operator command

Run from the repository root:

    python scripts/audit_sicoes_interval_semantics.py

Optional explicit paths:

    python scripts/audit_sicoes_interval_semantics.py --input data/interim/coes/sicoes_probe/coes_sicoes_daily_source_profiles.csv --output-dir outputs/sicoes_interval_semantics_audit --ratio-tolerance 0.001

Outputs:
- sicoes_interval_semantics_audit.json
- sicoes_interval_semantics_profile_audit.csv
- sicoes_interval_semantics_exceptions.csv

The script classifies missing, zero, negative, incomplete and positive-total
outlier profiles. It does not impute, aggregate daily energy, or authorize
training. Confirm the decimal-comma convention against the original export
before treating ratios as metrological evidence.

## Required documentary check

Obtain the COES data dictionary or SICOES parameter metadata for the exact
parameter/filter used to export the CSV. It must explicitly state:
1. Physical quantity and unit of H1..H96.
2. Whether each value is interval energy, interval-average power, or an
   instantaneous measurement.
3. Interval boundary and timestamp convention.
4. Meaning, unit and measurement boundary of the reported daily total.
5. Active/reactive parameter identity and meter-point association.

Until all five are evidenced for the actual export configuration, keep
target_semantics=UNVERIFIED_SOURCE_NATIVE_VALUES,
daily_mwh_aggregation=NOT_AUTHORIZED and training_authorized=false.

## Follow-up residual check from the 2026-11 operator audit

The operator evaluated all 3,879 profiles with positive portal-reported totals
using the absolute residual R = abs(sum(H1..H96) - 4 * reported_total).
All 3,879 were at or below 0.05; the largest observed residual was 0.027.
No positive-total profile exceeded 0.05.

This result changes the interpretation of the 114 ratio outliers: they are
outliers only under the narrow ratio tolerance (4 ± 0.001), not under the
provisional absolute-residual screen. Their observed residuals are compatible
with a hypothetical three-decimal rounding envelope:
96 * 0.0005 + 4 * 0.0005 = 0.05.

That envelope is not an approved metrological tolerance. The source export's
actual decimal resolution and number-format convention still need documentary
confirmation. Do not mark these profiles as physically validated.

Related result: docs/SICOES_DAILY_TARGET_AVAILABILITY_AUDIT.md.
Next task: run scripts/audit_sicoes_daily_target_availability.py against the
already-acquired daily profiles to quantify total-field coverage by exact
measurement-point/company/central/unit series.
