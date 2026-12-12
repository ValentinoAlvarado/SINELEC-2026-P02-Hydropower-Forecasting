# P02 — caché de pipeline y target diario candidato desde Silver

## Propósito

Evitar repetir adquisiciones y transformaciones pesadas cuando los archivos locales ya existen y siguen siendo válidos. La caché no se decide únicamente por la existencia de un CSV: se comprueban manifiestos, hashes de entradas y hashes de salidas.

## RAW y SICOES

La adquisición SICOES conserva RAW y manifiestos SHA-256 por elemento. El downloader valida identidad de elemento, ficha, JSON y SHA-256 antes de reutilizar un RAW. Un RAW existente pero con manifiesto inválido no se sobrescribe automáticamente. La opción de refrescar HTML es independiente y queda desactivada por defecto.

## BRONZE y SILVER

Notebook 01 valida las cinco particiones RAW y después evalúa:

- BRONZE: manifiesto, hashes actuales de las cinco entradas, parámetros de intervalos y checksums de las salidas.
- SILVER: manifiesto, hashes actuales de las cinco entradas, umbrales/fecha candidata y checksums de las salidas.

Cuando la caché es válida, la celda informa REUSED_VALID_CACHE y no invoca el builder. Por tanto, no vuelve a escanear los cinco CSV ni a regenerar el panel comprimido.

Los interruptores para reconstrucción deliberada son:

- FORCE_REBUILD_BRONZE = False
- FORCE_REBUILD_SILVER = False

Cámbialos a True solo para reconstruir el nivel correspondiente después de modificar deliberadamente su lógica o configuración. Un RAW modificado, una salida ausente o un SHA-256 incorrecto invalida automáticamente la caché.

## Target diario candidato

El script scripts/build_coes_daily_energy_candidates.py consume el panel Silver y la tabla de calidad diaria ya generados. No descarga RAW, no ejecuta BRONZE y no vuelve a construir SILVER.

La fórmula implementada es:

generation_energy_mwh_candidate = 0.25 × sum(P_i)

Se calcula únicamente cuando el día tiene 96 intervalos numéricos, únicos y regulares, y no contiene intervalos negativos pendientes de revisión. No se imputan faltantes ni se calculan sumas parciales. Los demás días permanecen vacíos con un estado de HOLD explícito.

**Supuesto físico registrado:** cada P_i representa potencia activa media en MW durante un intervalo exacto de 15 minutos. La salida registra el supuesto, pero no falsifica la verificación de la unidad, la estadística, la identidad del punto ni la frontera de medición.

Salidas, en data/processed/coes_interval_silver_2018_2026/:

- coes_daily_energy_candidates.csv
- coes_daily_energy_candidates_manifest.json

El identificador de entidad es provisionalmente source_series_id. Hasta resolver el crosswalk punto–central–unidad, estos valores no se renombran como target oficial de central ni autorizan Gold o entrenamiento.

Ejecución desde PowerShell:

```powershell
& .\.venv\Scripts\python.exe scripts\build_coes_daily_energy_candidates.py
```

La segunda ejecución devuelve REUSED cuando los hashes de Silver coinciden y el archivo candidato conserva su checksum. Solo una reconstrucción deliberada necesita:

```powershell
& .\.venv\Scripts\python.exe scripts\build_coes_daily_energy_candidates.py --force
```

## Control de calidad

Los tests cubren la integración de 96 valores, el HOLD de días incompletos/negativos y la reutilización de la salida candidata. La validación del notebook comprueba sintaxis y formato; la CI no sustituye la ejecución sobre los RAW del entorno local.
