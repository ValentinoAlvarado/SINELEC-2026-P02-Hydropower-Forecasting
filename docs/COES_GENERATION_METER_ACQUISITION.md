# COES Medidores de Generación — adquisición inicial

## Fuente oficial

- Endpoint: GET https://appserver.coes.org.pe/waMediciones/api/MedidoresGeneracion?fechaInicio=YYYY-01-01
- Ayuda oficial: https://appserver.coes.org.pe/waMediciones/Help
- Contrato del endpoint: https://appserver.coes.org.pe/waMediciones/Help/Api/GET-api-MedidoresGeneracion_fechaInicio

La documentación de COES describe H1-H96 como intervalos de 15 minutos: H1 corresponde a 00:15 y H96 a 00:00. El esquema publicado incluye PTOMEDICODI y Tipoinfocodidesc.

## Ejecución automatizada

El workflow .github/workflows/coes-data-probe.yml se ejecuta al publicar cambios del extractor en feature/p02-autogluon y también admite ejecución manual desde GitHub Actions. Los años predeterminados son 2024 y 2025.

Las respuestas originales se conservan sin transformación y se publican como artefactos de GitHub Actions durante 30 días. Cada archivo recibe SHA-256. Los datos brutos no se incorporan al historial Git.

## Límites

La documentación consultada describe las posiciones temporales, pero no establece la unidad de ingeniería de los valores de intervalo. El código de punto de medición no demuestra por sí solo la identidad de una central hidroeléctrica. Tampoco basta para definir el target diario de energía.

Por tanto, esta adquisición no:
- infiere MW, MWh, kW ni kvarh;
- agrega intervalos a energía diaria;
- genera observaciones canónicas de entrenamiento;
- modifica la cohorte aprobada; ni
- inicia entrenamiento.

## Puerta de promoción

Tras inspeccionar las respuestas reales se debe verificar identidad punto-central, tipo de magnitud activa/reactiva, unidades, asociación fecha-intervalo, licencia/condiciones de uso y construcción del target diario. Solo entonces se incorporan observaciones a data/raw con manifiestos y se habilita el pipeline experimental.

No confundir este endpoint con api/Mediciones?lectcodi=6 (CDispatch): son operaciones distintas.
