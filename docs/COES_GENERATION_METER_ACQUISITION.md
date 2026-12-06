# COES Medidores de Generación — adquisición inicial

## Fuente oficial

- Endpoint: GET https://appserver.coes.org.pe/waMediciones/api/MedidoresGeneracion?fechaInicio=YYYY-01-01
- Ayuda oficial: https://appserver.coes.org.pe/waMediciones/Help
- Contrato del endpoint: https://appserver.coes.org.pe/waMediciones/Help/Api/GET-api-MedidoresGeneracion_fechaInicio

La documentación de COES describe H1-H96 como intervalos de 15 minutos: H1 corresponde a 00:15 y H96 a 00:00.

## Respuesta real observada (2024/2025)

La API respondió HTTP 200 y entregó 954 registros para 2024 y 973 para 2025. El JSON usa nombres sensibles a mayúsculas/minúsculas: `Ptomedicodi`, `TptoMediCodi`, `h1`...`h96`, `tipoinfocodidesc` y `tptomedinomb`. El perfilador normaliza las claves solo para analizarlas; conserva intactos los archivos brutos.

## Prueba de semántica del parámetro fechaInicio

Ejecutar:

```powershell
.\.venv\Scripts\python.exe scripts\probe_coes_generation_parameter_semantics.py --dates 2024-01-01,2024-06-01,2024-12-01
```

El script conserva una respuesta JSON por fecha y compara SHA-256, cantidad de registros, códigos de punto y descripciones de medición. Si las tres respuestas son idénticas byte por byte, eso constituye evidencia de que el parámetro podría seleccionar una colección anual/estática, pero no demuestra por sí solo la semántica temporal completa. Si difieren, se deben inspeccionar los JSON originales; la diferencia tampoco demuestra que cada fila tenga timestamp.

La prueba nunca asigna fechas a H1-H96 ni declara unidades, centrales o disponibilidad para entrenamiento. El informe mantiene `training_ready: false` en todos los casos.

## Ejecución automatizada

El workflow `.github/workflows/coes-data-probe.yml` se ejecuta al publicar cambios del extractor en `feature/p02-autogluon` y admite ejecución manual. Los años predeterminados son 2024 y 2025. Las respuestas originales se conservan sin transformación y se publican como artefactos de GitHub Actions durante 30 días. Cada archivo recibe SHA-256.

## Límites científicos

La documentación describe las posiciones temporales, pero no establece la unidad de ingeniería de los valores de intervalo. Los códigos/nombres de punto de medición no demuestran por sí solos que cada punto corresponda a una central hidroeléctrica. Tampoco basta para definir el target diario de energía.

Por tanto, esta adquisición no infiere MW/MWh, no agrega intervalos a energía diaria, no genera observaciones canónicas, no modifica la cohorte aprobada y no inicia entrenamiento.

## Puerta de promoción

Se debe verificar identidad punto-central, tipo de magnitud, unidades, asociación fecha-intervalo, licencia/condiciones de uso y construcción del target diario. Solo entonces se incorporan observaciones a `data/raw` con manifiestos y se habilita el pipeline experimental.

No confundir este endpoint con `api/Mediciones?lectcodi=6` (CDispatch): son operaciones distintas.
