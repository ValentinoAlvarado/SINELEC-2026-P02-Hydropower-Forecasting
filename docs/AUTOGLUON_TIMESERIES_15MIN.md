# P02 — AutoGluon-TimeSeries multivariable a 15 minutos

El runner scripts/train_autogluon_timeseries.py conecta la tabla multifuente aprobada con TimeSeriesPredictor. Las covariables numéricas se interpretan como past covariates: solo información histórica disponible. No se fabrican covariables meteorológicas futuras ni se usa reanálisis como pronóstico.

## Contrato de entrada
La tabla CSV debe contener entity_id, interval_end, active_power_mw_15min y al menos una covariable numérica. Cada entidad debe ser una serie completa, regular de 15 minutos, con al menos tres ventanas de pronóstico. Las últimas 96 observaciones por entidad se reservan como holdout cronológico.

## Bloqueos científicos
Deben estar explícitamente aprobadas las cuatro puertas: target_unit_confirmed, point_crosswalk_approved, source_availability_audited y training_authorized. Permanecen false en la configuración versionada mientras COES no valide unidad, fecha efectiva, punto y disponibilidad. El runner se bloquea de forma intencional.

## Instalación opcional

En el entorno CUDA del proyecto, instala AutoGluon-TimeSeries 1.6.3 con pip. Verifica PyTorch, CUDA y la GPU antes de entrenar. Esta dependencia se mantiene fuera del lockfile de la ruta Tabular existente hasta regenerar y validar uv.lock.

## Ejecución
PowerShell:
python scripts/train_autogluon_timeseries.py --config configs/experiment_15min_multisource.yaml

Genera holdout_forecasts.csv, quantile_metrics.csv y run_manifest.json. El modelo configurado es DeepAR con una GPU CUDA. Las métricas son diagnósticos predictivos; no prueban valor hidrológico incremental sin comparación con baselines.
