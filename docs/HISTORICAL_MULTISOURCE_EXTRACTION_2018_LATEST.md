# P02 — extracción histórica multisource (2018–último mes completo)

## Extracción prioritaria: potencia activa hidroeléctrica

Para construir la serie objetivo de generación, ejecutar únicamente el descargador específico:

```powershell
python scripts/extract_coes_hydro_active_power.py --start-year 2018 --start-month 1 --end-year 2026 --end-month 11
```

Este comando replica la selección observada en el portal COES: tipo HIDROELÉCTRICA, empresa TODOS y parámetro Potencia Activa (MW). No solicita potencia reactiva, despacho ni inventarios. Conserva los CSV raw y el manifiesto SHA-256. La lista de empresas se actualizó con los identificadores que el portal expuso en la selección TODOS.

El antiguo orquestador multisource queda reservado para una fase posterior y no debe usarse para generar la serie objetivo.

## Ejecución coordinada (adquisición complementaria)

Desde la raíz del repositorio:

```powershell
python scripts/extract_coes_hydro_active_power.py --start-year 2018 --start-month 1 --end-year 2026 --end-month 11
```

El runner ejecuta de forma independiente:

1. COES Portal — exportación mensual de medidores de generación con filtro hidroeléctrico, enero de 2018 a noviembre de 2026.
2. COES waMediciones — respuesta anual JSON de medidores de generación, años 2018–2026.
3. COES Mediciones — despacho ejecutado, años 2018–2026, solo cuando se activa `--include-dispatch`.
4. OSINERGMIN y MINEM — inventarios contextuales oficiales, solo cuando se activa `--include-context`.

El informe agregado se escribe en:

`data/manifests/extraction_2018_latest/extraction_run.json`

Ejecutar sin `--include-dispatch` o `--include-context` permite aislar las fuentes COES de medidores.

## Alcance y límites conocidos

| Fuente | Granularidad de extracción | Qué representa | Restricción |
|---|---|---|---|
| COES Portal medidores | Mes | Exportación filtrada por tipo hidroeléctrico | La lista de empresas heredada de Gridvia no acredita cobertura completa del SEIN |
| COES waMediciones | Año | Registros DTO H1–H96 | Respuesta HTTP/JSON no acredita cobertura temporal, unidad ni fecha por registro |
| COES Mediciones | Ventanas de hasta 7 días | Despacho ejecutado | No equivale automáticamente a generación medida en bornes de central |
| OSINERGMIN GIS | Cosecha actual del servicio | Inventario hidroeléctrico con vintage explícito 2014 | No es inventario operativo actual ni serie temporal |
| MINEM datos abiertos | Recursos publicados vigentes | Capacidad/directorio/recursos contextuales | No son observaciones subdiarias de generación |
| SENAMHI | Exportación por estación/variable | Series hidrometeorológicas | La descarga histórica puede requerir cuenta autorizada y selección de estaciones |
| ANA SNIRH | Exportación por estación/variable | Series hidrológicas | Requiere selección de cuenca, estación, variable y metadatos |
| COES Histórico Hidrología | Consulta por filtros | Variables hidrológicas por instalación/punto | La interfaz publica filtros, pero aún no hay contrato de exportación/API automatizable validado |

## Fechas y política de cobertura

- El intervalo por defecto termina en noviembre de 2026 porque es el último mes calendario completo al 7 de diciembre de 2026. Se puede cambiar con `--end-month`.
- No consultar diciembre parcial como si fuera un mes completo.
- Los endpoints anuales se consultan hasta el año solicitado; el informe no presume que un año en curso esté completo.
- Un HTTP 200, un archivo no vacío o un proceso con código cero no prueban cobertura completa.
- Las fuentes se mantienen separadas; no unir ni agregar generación, despacho, hidrología y meteorología sin crosswalk y reglas temporales verificadas.

## Inmutabilidad y reejecución

- Los descargadores COES conservan respuestas originales y manifiestos/hash.
- El descargador de despacho ahora rechaza sobrescribir un chunk raw distinto; un chunk idéntico se reutiliza.
- Los descargadores de medidores rechazan reemplazar una respuesta anual distinta.
- El Portal omite archivos mensuales existentes y calcula hash; verificar que cada archivo existente provenga de una adquisición válida antes de tratarlo como cobertura.
- Nunca guardar cookies, contraseñas ni tokens en Git.
- Los datos raw están excluidos de Git.

## ANA y SENAMHI: adquisición pendiente por estación

No se automatiza el inicio de sesión ni se eluden controles de acceso. Para completar estas dos fuentes:

1. Definir el conjunto de centrales/cuencas del estudio.
2. Seleccionar estaciones hidrológicas y meteorológicas con evidencia de relación hidrográfica.
3. Descargar cada variable para el periodo disponible desde enero de 2018 hasta el último dato publicado.
4. Conservar el archivo original y su SHA-256.
5. Registrar código/nombre de estación, coordenadas, cuenca, variable, unidad, frecuencia, zona horaria, datum, periodo y licencia/términos.
6. Registrar explícitamente los periodos sin observaciones.

No usar estaciones por simple proximidad geográfica.

## Condición de cierre

El runner es un orquestador de adquisición, no un validador científico. El estado global debe permanecer HOLD hasta comprobar:

- inventario de todos los archivos esperados por año/mes;
- respuesta válida y contenido correspondiente al periodo solicitado;
- ausencia de meses/años faltantes;
- cobertura real de empresas/puntos COES;
- unidades y semántica de cada variable;
- metadatos de estación y central;
- permisos de reutilización;
- timestamps, zona horaria y frecuencia;
- correspondencia de puntos con centrales y estaciones.

La extracción multisource no autoriza entrenamiento. No convertir fuentes contextuales o despacho en targets de generación medida.
