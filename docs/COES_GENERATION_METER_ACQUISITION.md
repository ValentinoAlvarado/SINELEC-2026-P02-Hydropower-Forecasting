# Comparación de snapshots COES por fecha solicitada

Después de ejecutar `probe_coes_generation_parameter_semantics.py`, comparar las respuestas conservadas:

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests\test_coes_generation_snapshot_diff.py
.\.venv\Scripts\python.exe scripts\probe_coes_generation_snapshot_diff.py --dates 2024-01-01,2024-06-01,2024-12-01
```

El informe `outputs/coes_generation_probe/snapshot_diff.json` compara identidades compuestas por código de punto, código de tipo de punto, descripción de medición y nombre. Informa identidades agregadas/eliminadas y cambios en los vectores H1-H96.

Esta comparación permite localizar exactamente qué registros cambian entre respuestas. No permite, por sí sola, concluir que cada respuesta representa el día solicitado: los H1-H96 podrían ser perfiles de referencia u otra estructura definida por el servicio. Tampoco determina unidades ni vincula un código a una central hidroeléctrica. El gate de entrenamiento permanece cerrado.
