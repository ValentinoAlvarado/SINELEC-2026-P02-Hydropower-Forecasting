# Validación local CUDA — P02

**Fecha de registro:** 2026-12-06  
**Rama:** `feature/p02-autogluon`  
**Prueba:** `test_real_autogluon_quantile_fit_predict_and_reload`

## Resultado observado

La salida de auditoría proporcionada por el responsable del proyecto corresponde al test de integración real de AutoGluon, no al test unitario con CUDA simulada.

| Campo | Valor |
|---|---|
| GPU | NVIDIA GeForce RTX 4060 Laptop GPU |
| Dispositivo | `cuda:0` |
| PyTorch | `2.9.0+cu128` |
| Runtime CUDA | `12.8` |
| AutoGluon Tabular | `1.6.3` (versión del entorno local verificada por separado) |
| Tipo de problema | `quantile` |
| Cuantiles del fixture | 0.1, 0.5, 0.9 |
| Fit completado | `true` |
| Modelos ajustados | `NeuralNetTorch`, `WeightedEnsemble_L2`, `NeuralNetTorch_FULL`, `WeightedEnsemble_L2_FULL` |
| Memoria asignada antes del fit | 0 bytes |
| Memoria CUDA pico | 19,299,840 bytes (aprox. 18.405 MiB) |
| Auditoría | `verified: true` |

El registro estructurado completo está en [evidence/cuda_training_audit_local.json](evidence/cuda_training_audit_local.json).

## Alcance de la evidencia

La prueba completó el ajuste, la predicción cuantílica, la recarga del predictor y las aserciones de persistencia de la auditoría. La inclusión de `NeuralNetTorch` y el incremento de memoria CUDA demuestran uso de CUDA durante el fit bajo el contrato implementado.

Esta evidencia **no** demuestra que todas las operaciones de AutoGluon se ejecutaran exclusivamente en GPU. Tampoco constituye un experimento hidroeléctrico: el test utiliza un fixture sintético para verificar el motor, no observaciones del SEIN. Los tres cuantiles aquí registrados pertenecen a la configuración del test y no sustituyen los siete cuantiles definidos para el experimento de producción.

## Procedencia

Los valores se transcribieron de la salida de terminal compartida por el responsable del proyecto el 2026-12-06. El archivo original estaba en el directorio temporal de Pytest de Windows y no fue copiado directamente al repositorio durante este cambio. Por ello, el JSON versionado es una **transcripción identificada como tal**, no el archivo bruto original ni una evidencia firmada.

## Estado de validación complementario

- El responsable reportó 16/16 pruebas en `tests/test_autogluon.py` y 44/44 en la suite completa.
- El notebook `notebooks/01_experimentation.ipynb` se inspeccionó y su estructura nbformat 4.5 es válida: 17 celdas, incluidas 7 celdas de código. Las celdas de código no tienen ejecuciones ni salidas guardadas; la ejecución integral del notebook sigue pendiente.
- Para el commit anterior no había ejecuciones de GitHub Actions ni checks asociados. La nueva actualización del PR debe producir una ejecución de CI; no se presupone su resultado.

## Bloqueo científico vigente

La validación del motor CUDA no libera los HOLD científicos. No ejecutar ni reportar resultados empíricos del SEIN hasta aprobar fuentes primarias, identidad de centrales y puntos de medición, semántica temporal, unidades, licencias, disponibilidad y cohorte hidroeléctrica.
