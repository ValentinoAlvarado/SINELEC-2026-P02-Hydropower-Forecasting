# Aplicación del estándar de ingeniería de software SINELEC 2026

## Implementado en la rama de trabajo

- Paquete instalable con lógica reusable en `src/`; scripts CLI en `scripts/`; configuración YAML en `configs/`.
- Notebook único `notebooks/01_experimentation.ipynb`, que orquesta validación, construcción causal de features, evaluación point/quantile y exportación. No contiene implementaciones algorítmicas.
- Adquisición HTTPS con allowlist de hosts, reintentos, autenticación mediante variable de entorno, SHA-256, descarga incremental y manifiesto de procedencia.
- Rechazo de timestamps sin zona horaria explícita; la normalización de la hora local debe basarse en metadatos verificados de cada fuente.
- Features de generación con rezagos y ventanas móviles; el constructor causal usa disponibilidad publicada hasta el origen del pronóstico.
- Baselines persistence/seasonal-naive, Ridge, ExtraTrees y estimador cuantílico HistGradientBoosting.
- Walk-forward expansivo de un paso, métricas puntuales y probabilísticas, medición de cruces cuantílicos.
- Runner reusable `pipeline.experiment.run_experiment` compartido por `scripts/run_experiment.py` y el notebook; manifiestos con configuración, hashes, commit, versiones, hardware, fuentes, parámetros, folds, limitaciones y advertencias.
- Python objetivo 3.13.2; restricción `>=3.13,<3.14`. PyTorch opcional; no se incorpora torchvision.
- Los datos originales se conservan fuera de Git. Los archivos de datos no se alteran.

## Límites explícitos

- El descargador no contiene endpoints COES/ANA/SENAMHI inventados. La adquisición permanece HOLD hasta verificar mecanismo de descarga, semántica, unidades, licencia/condiciones y metadatos.
- El registro de centrales está vacío. El notebook no entrena hasta que `configs/plants.yaml` contenga entidades con `evidence_status: PASS`.
- El backtest implementado es un paso adelante por entidad; no es todavía un panel multi-central con covariables hidrológicas (escenario B).
- Los resultados nMAE/nRMSE se omiten hasta recibir un denominador explícito y dimensionalmente compatible con el target.
- Las pruebas sintéticas verifican código; no son evidencia empírica sobre centrales del SEIN.

## Estado de verificación

PASS (inspección de repositorio): cambios publicados en rama y diff comparado contra main.
HOLD: instalación local en Python 3.13.2, ejecución real de pytest, CLI y notebook. Una ejecución de GitHub Actions falló; los logs y artefactos no estuvieron disponibles para diagnosticar el paso. El workflow se amplió con diagnósticos y reporte JUnit, pero todavía no hay una nueva ejecución visible.
HOLD: adquisición de datos reales y validación científica de cohortes, asociaciones estación-central y régimen de regulación.
