# Integración AutoGluon Tabular — ruta auxiliar

## Alcance

Este documento describe únicamente la ruta **AutoGluon Tabular** auxiliar. No es el modelo principal del paper P02 de generación hidroeléctrica diaria. El modelo diario principal utiliza AutoGluon TimeSeries (`TimeSeriesPredictor`) con los perfiles Chronos-2 y TemporalFusionTransformer descritos en [AUTOGLUON_TARGET_AND_COVARIATE_CONTRACT.md](AUTOGLUON_TARGET_AND_COVARIATE_CONTRACT.md) y [AUTOGLUON_DAILY_MODEL_MATRIX.md](AUTOGLUON_DAILY_MODEL_MATRIX.md). El flujo Tabular queda separado para proxies/experimentos que tengan un target tabular explícito; no sustituye el target diario MWh ni la integración hidrológica.

## Decisión de compatibilidad

La integración usa la distribución modular `autogluon.tabular==1.6.3` como extra opcional. La documentación oficial de AutoGluon 1.6.x declara soporte general para Python 3.10–3.13 y Windows; su guía específica de Windows recomienda Anaconda y Python 3.11. Por eso se incluye una matriz CI Windows/Linux con Python 3.13.2: la compatibilidad efectiva del entorno objetivo no se da por aprobada hasta que ese job termine correctamente.

Referencias del proveedor:
- Instalación modular: https://auto.gluon.ai/stable/install.html
- API TabularPredictor: https://auto.gluon.ai/stable/api/autogluon.tabular.TabularPredictor.html
- API fit: https://auto.gluon.ai/stable/api/autogluon.tabular.TabularPredictor.fit.html
- API predict: https://auto.gluon.ai/stable/api/autogluon.tabular.TabularPredictor.predict.html
- Repositorio y compatibilidad: https://github.com/autogluon/autogluon

No se instala `autogluon` completo ni `autogluon.timeseries`. La ruta P02 usa exclusivamente el estimador PyTorch `NN_TORCH`; LightGBM (`GBM`), CatBoost, XGBoost, FastAI y cualquier estimador CPU están prohibidos para este entrenamiento CUDA-only. PyTorch 2.10.0 y Torchvision 0.25.0 se fijan al índice CUDA 12.8 en `pyproject.toml` y `uv.lock`.

El runner consume `causal_features.csv` y los manifiestos creados por `pipeline.experiment.run_experiment`; no vuelve a implementar ingestión, limpieza, features ni particiones. La CLI ejecuta el runner existente una vez y el notebook pasa su resultado ya calculado.

## Definición probabilística

El predictor se construye con:
- `problem_type="quantile"`
- `eval_metric="pinball_loss"`
- `quantile_levels=[0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95]`

La API TabularPredictor reconoce `quantile` como problem type y `pinball_loss` como métrica predeterminada. El código llama `predict(..., as_pandas=False)` y exige una matriz bidimensional con una columna por nivel configurado; el seed se aplica a los generadores PyTorch CPU/CUDA por fold; la API documenta `as_pandas` como selector entre objeto pandas y `numpy.ndarray`. Si devuelve una serie puntual, el fold falla; nunca se interpreta un pronóstico puntual como probabilístico.

## Integridad de la partición temporal

Cada entidad se evalúa mediante el mismo expanding-window diario utilizado por `evaluation.walk_forward`:
1. Construir el origen con la función existente `_origin_time`.
2. Tomar únicamente observaciones anteriores al día objetivo.
3. Exigir `available_at <= origin_time` para etiquetas y features históricas.
4. Ordenar el train por `observed_at`.
5. Reservar la cola cronológica del train como `tuning_data` interno.
6. Entrenar AutoGluon en la parte temprana y usar la cola solo para selección interna.
7. Ejecutar `refit_full=True` para volver a ajustar el predictor con el train externo completo, todavía anterior al origen.
8. Predecir exclusivamente el registro del test externo de ese origen.

El test externo nunca se pasa a `fit`, `tuning_data`, calibración, selección de modelo ni ajuste de hiperparámetros. La comparación con baselines se hace por intersección de `entity_id`, `timestamp`, `origin_time` y `actual`.

AutoGluon bagging/stacking con divisiones internas aleatorias no es compatible con el protocolo temporal aprobado. Por ello la configuración exige `num_bag_folds=0` y `num_stack_levels=0`; se usa una validación interna cronológica explícita. Estos parámetros quedan visibles en YAML y en el manifiesto, pero valores distintos se rechazan hasta diseñar y validar un esquema de folds temporales para AutoGluon.

## Columnas excluidas

Los únicos predictores admitidos son los generados por el constructor causal existente:
- rezagos de `generation_energy_mwh`;
- medias móviles causales;
- `day_of_week`, `month`, `day_of_year`.

Se excluyen del predictor:
- target;
- `entity_id`, `plant_id`, `acquisition_id`;
- `source_id`, `record_id`, `measurement_id`;
- `observed_at`, `available_at`, `origin_time`, `timestamp`;
- nombres de archivo, IDs de run/fold y etiquetas de partición.

La central se procesa en una llamada independiente. Por tanto, no se utiliza un identificador de central como predictor ni se permite que un identificador de adquisición filtre la etiqueta.

## Métricas y artefactos

Las métricas externas se calculan fuera de AutoGluon con las funciones científicas existentes o sus definiciones equivalentes: MAE, RMSE, Pinball Loss, WQL, cobertura, anchura y tasa de cruces cuantílicos. El leaderboard de AutoGluon es un diagnóstico de selección interna y no reemplaza las métricas externas.

Por run se guardan:
- `training_manifest.json`;
- predicciones cuantílicas por entidad;
- leaderboard por entidad/fold;
- modelos persistidos en subdirectorios únicos;
- comparación con los baselines en timestamps comunes;
- hashes SHA-256 de archivos de entrada y configuraciones.

La importancia de variables es opcional y, si se habilita, se calcula con el tuning interno; nunca con el test externo.

## Ejecución

```powershell
uv sync --python .\.venv\Scripts\python.exe --extra dev --extra autogluon --extra torch
python -m pip check
python -m pytest -q
.\.venv\Scripts\python.exe scripts/train_autogluon.py --config configs/autogluon.yaml
```

Si falta AutoGluon, datos CSV reales, metadatos válidos, manifiesto por cada CSV con source_version/licencia/unidades/fecha/URL/sha256, correspondencia de source_id, centrales con evidencia PASS o folds elegibles, la CLI devuelve `BLOCKED` y deja un manifiesto sin métricas científicas.

## Limitaciones conocidas

- Entrenar un predictor por entidad y por origen diario puede ser costoso. `time_limit` aplica a cada fold, no al experimento completo.
- La compatibilidad declarada del proveedor no significa que el entorno local haya sido probado.
- No hay evidencia empírica hasta disponer de datos hidroeléctricos validados y ejecutar el pipeline en el entorno objetivo.
- La configuración por defecto no activa importancia de variables; debe habilitarse conscientemente.

## Auditoría CUDA persistida

El trainer exige que `predictor.model_names()` incluya `NeuralNetTorch` y que `torch.cuda.max_memory_allocated()` supere la memoria asignada antes del fit. Cada modelo guarda `cuda_training_audit.json` en su directorio, con dispositivo, versión PyTorch, runtime CUDA, modelos ajustados y memoria pico. La prueba unitaria verifica la persistencia del artefacto; la prueba real `test_real_autogluon_quantile_fit_predict_and_reload` valida el flujo completo en una GPU disponible.

El notebook `notebooks/01_experimentation.ipynb` mantiene `df` como DataFrame de observaciones que superaron `validate_observations` y utiliza los mismos servicios del paquete invocados por los scripts CLI.