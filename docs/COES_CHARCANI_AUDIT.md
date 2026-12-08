# Auditoría COES — Charcani III, IV y V

## Alcance
Auditoría estructural de registros históricos COES para los puntos 151, 152 y 153. Se reproducen identidad registrada, perfiles MW H1-H48, frecuencia de ceros por slot y comparación MW/MVar en fechas críticas.

## Resultados observados
| Punto | Central en RAW | Días MW | Días con ceros | Días con 48 ceros | Slots cero |
|---:|---|---:|---:|---:|---:|
| 151 | C.H. CHARCANI III | 363 | 20 | 0 | 291 |
| 152 | C.H. CHARCANI IV | 321 | 16 | 0 | 276 |
| 153 | C.H. CHARCANI V | 365 | 5 | 0 | 27 |

Días con al menos 24 ceros: 151 el 2025-02-16 (42); 152 el 2025-01-22 (29), 2025-02-05 (45) y 2025-03-10 (38). En 152, H23 concentra 14 días con cero; la frecuencia aumenta principalmente entre H13 y H30.

## Límites científicos
- Un cero registrado no demuestra indisponibilidad, parada ni generación física nula.
- CDispatch no se equipara automáticamente con medición neta de central.
- No inferir semántica de agregación MW ni convertir MW a MWh sin documentación específica del endpoint/export.
- No imputar ni corregir valores.
- Los puntos permanecen UNVERIFIED; configs/plants.yaml permanece sin cohorte aprobada y el runner/AutoGluon bloqueados.
- CSV derivados van a data/interim (excluido de Git); RAW no se modifica ni versiona.

## Ejecución vigente
El notebook interactivo histórico notebooks/02_coes_charcani_audit.ipynb fue retirado durante la limpieza de outputs/notebooks y no forma parte del árbol actual. La funcionalidad sigue disponible en los módulos y puntos de entrada:

- python scripts/audit_coes_charcani.py
- python scripts/compare_coes_charcani.py
- python -m pytest -q tests/test_coes_charcani_audit.py

Salidas: daily_audit, summary, slot_zero_audit, identity y critical_dates. El notebook principal notebooks/01_experimentation.ipynb contiene ahora una sección opcional para invocar ambos scripts; se activa con P02_RUN_CHARCANI_AUDIT=1. Los originales CDispatch deben existir localmente bajo data/raw/coes/dispatch_year/.
