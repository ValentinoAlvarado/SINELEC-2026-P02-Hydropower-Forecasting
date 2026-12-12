# Validación local CUDA — P02

**Fecha de registro:** 2026-12-06  
**Rama de la prueba original:** feature/p02-autogluon  
**Prueba:** test_real_autogluon_quantile_fit_predict_and_reload

## Resultado observado

La salida de auditoría proporcionada por el responsable del proyecto corresponde al test de integración real de AutoGluon, no al test unitario con CUDA simulada.

| Campo | Valor |
|---|---|
| GPU | NVIDIA GeForce RTX 4060 Laptop GPU |
| Dispositivo | cuda:0 |
| PyTorch | 2.9.0+cu128 |
| Runtime CUDA | 12.8 |
| AutoGluon Tabular | 1.6.3 (versión del entorno local verificada por separado) |
| Tipo de problema | quantile |
| Cuantiles del fixture | 0.1, 0.5, 0.9 |
| Fit completado | true |
| Modelos ajustados | NeuralNetTorch, WeightedEnsemble_L2, NeuralNetTorch_FULL, WeightedEnsemble_L2_FULL |
| Memoria asignada antes del fit | 0 bytes |
| Memoria CUDA pico | 19,299,840 bytes (aprox. 18.405 MiB) |
| Auditoría | verified: true |

El registro estructurado está en evidence/cuda_training_audit_local.json.

## Alcance de la evidencia

La prueba completó el ajuste, la predicción cuantílica, la recarga del predictor y las aserciones de persistencia de la auditoría. La inclusión de NeuralNetTorch y el incremento de memoria CUDA demuestran uso de CUDA durante el fit bajo el contrato implementado.

Esta evidencia no demuestra que todas las operaciones de AutoGluon se ejecutaran exclusivamente en GPU. Tampoco constituye un experimento hidroeléctrico: el test utiliza un fixture sintético para verificar el motor, no observaciones del SEIN.

## Notebook

La ejecución local documentada el 2026-12-06 corresponde a una versión anterior del notebook con 17 celdas y 7 celdas de código. El notebook actual vuelve a incluir las capacidades originales de inventario, auditoría, experimento base y AutoGluon, y añade orquestación optativa de SICOES, Charcani y COES Bronze–Silver–Gold.

La versión actual se valida mediante scripts/validate_notebook_syntax.py: nbformat 4.5 y análisis AST de todas las celdas Python. Esta validación comprueba estructura y sintaxis; no implica ejecutar adquisiciones externas ni entrenar modelos.

## Procedencia

Los valores se transcribieron de la salida de terminal compartida por el responsable del proyecto el 2026-12-06. El JSON versionado es una transcripción identificada como tal, no el archivo bruto original ni una evidencia firmada.

## Bloqueo científico vigente

La validación del motor CUDA no libera los HOLD científicos. No ejecutar ni reportar resultados empíricos del SEIN hasta aprobar fuentes primarias, identidad de centrales y puntos de medición, semántica temporal, unidades, licencias, disponibilidad y cohorte hidroeléctrica.
