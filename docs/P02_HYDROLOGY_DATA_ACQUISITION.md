# P02 — Adquisición e integración de información hidrológica

## Prioridad de fuentes

### 1. COES SICOES — Histórico de Hidrología

Portal oficial: https://sicoes.coes.org.pe/Portal/Operacion/HistoricoHidrologia/Index

La interfaz consultada permite filtrar por empresa, cuenca, instalación, parámetros, punto de medición, tipo de información, resolución (hora, día, semana, mes o año) y periodo. Es la primera fuente a consultar para variables operativas relacionadas con las centrales del SEIN.

Procedimiento:
1. Seleccionar empresa, cuenca, instalación, parámetro y punto de medición. No elegir solo por el nombre de la central.
2. Empezar con resolución diaria y descargar resolución horaria cuando importe la dinámica intradiaria.
3. Guardar archivo original sin editar, URL, filtros, hora de descarga, formato, periodo, unidades, punto de medición y SHA-256.
4. Registrar si la serie es observada, estimada, reportada por el generador o pronosticada.
5. No combinar puntos distintos ni sumar caudales de afluentes sin topología y regla hidrológica documentadas.

El PR-41 fue aprobado por Resolución 196-2016-OS/CD y modificado por Resolución 020-2026-OS/CD (10-feb-2026). La modificación 2026 exige que el rango de tiempo de desplazamiento del agua desde cada embalse hasta la central se determine para cada rango de caudal y considerando avenida/estiaje. Por tanto, P02 no debe usar un retardo único fijo para todas las condiciones. La modificación también incorpora sólidos en suspensión del agua turbinada (frecuencia mensual, según información del generador) y precisa el caudal ecológico aprobado por ANA o autoridad competente.

Fuentes:
- PR-41 modificado en 2026: https://www.osinergmin.gob.pe/Resoluciones/pdf/2026/Osinergmin-020-2026-OS-CD.pdf
- Resolución original PR-41: https://www.osinergmin.gob.pe/seccion/centro_documental/PlantillaMarcoLegalBusqueda/Osinergmin-196-2016-OS-CD.pdf

### 2. ANA — SNIRH

Portal institucional: https://snirh.ana.gob.pe/observatoriosnirh/Index.aspx

Los catálogos SIG ANA ya descargados son inventarios de estaciones candidatas, no series históricas. No deben incorporarse como caudal, nivel ni precipitación. Para cada estación seleccionada se requiere un export de observaciones con estación, variable, unidad, frecuencia, periodo, zona horaria, flags, disponibilidad/publicación y condiciones de reutilización.

El importador y normalizador existentes se usan así:

    python scripts/import_institutional_export.py --source ana --file <RUTA_EXPORT_ANA> --metadata <RUTA_METADATA_JSON>

    python scripts/normalize_institutional_export.py --manifest <RUTA_MANIFEST> --observed-at-column <COLUMNA_EVENTO> --value-column <COLUMNA_VALOR> --source-timezone <ZONA_IANA>

Para habilitar unión con cuenca se requiere crosswalk estación→cuenca validado, evidencia hidrográfica/documental, vigencia temporal y revisor. Proximidad o semejanza de nombres no es evidencia suficiente.

### 3. SENAMHI — estaciones convencionales y automáticas

Portal: https://www.senamhi.gob.pe/?p=estaciones

SENAMHI describe datos convencionales diarios y automáticos horarios. Para P02, priorizar precipitación, temperatura máxima/mínima y, cuando exista, nivel o caudal en estaciones relevantes. El inventario de estaciones no es una observación.

Flujo:

    python scripts/import_institutional_export.py --source senamhi --file <RUTA_EXPORT> --metadata <RUTA_METADATA_JSON>

    python scripts/normalize_institutional_export.py --manifest <RUTA_MANIFEST> --observed-at-column <COLUMNA_EVENTO> --available-at-column <COLUMNA_DISPONIBILIDAD> --value-column <COLUMNA_VALOR> --source-timezone <ZONA_IANA>

Si el proveedor no entrega disponibilidad histórica, no se inventa a partir de observed_at. Se conserva como retrospectiva y se excluye del backtest causal.

### 4. SENAMHI PISCOp v3.0 — precipitación gridded

SENAMHI anunció públicamente PISCOp v3.0 el 28 de mayo de 2026; el artículo científico posterior declara el dataset públicamente disponible en NetCDF, escala diaria/mensual, cobertura 1981–2025 y resolución espacial 0.1°. Repositorio indicado por los autores: https://doi.org/10.6084/m9.figshare.32411886.v2.

Artículo y declaración de disponibilidad:
Anuncio oficial SENAMHI (28-may-2026): https://www.gob.pe/institucion/senamhi/noticias/1398654-piscop-v3-0-la-nueva-referencia-de-datos-de-precipitacion-para-la-gestion-hidrica-y-el-monitoreo-climatico-en-el-peru
Artículo científico/data availability: https://www.mdpi.com/2306-5338/13/11/306

El proyecto ya contiene un adquiridor con controles de identidad, versión, licencia declarada por el registro, checksum y cobertura:

    python scripts/acquire_piscop_v3.py

    python scripts/build_gridded_hydromet_silver.py --source-type piscop_v3 --manifest data/manifests/pisco/piscop_v3_daily.json --inspect

Para la agregación espacial se necesita AOI oficial de cuenca WGS84 y crosswalk cuenca↔AOI aprobado. No se inventan polígonos ni se asigna una cuenca por cercanía. El constructor preserva los IDs de las celdas contribuyentes.

Limitación crítica: la primera comunicación pública oficial de SENAMHI localizada para PISCOp v3.0 es del 28 de mayo de 2026. Cobertura 1981–2025 no demuestra que cada valor estuviera disponible en los orígenes de pronóstico de 2018–2025. No se retrodata available_at = observed_at. Para backtests anteriores a la publicación, PISCOp v3.0 es diagnóstico retrospectivo/ablación no causal, salvo evidencia de una versión realmente disponible en ese momento.

### 5. ERA5-Land — reanálisis

ERA5-Land es reanálisis, no pronóstico ni observación de estación. La descarga requiere credenciales CDS y AOI; mantener versión, variables, unidades, celdas y checksum.

No se deben mezclar los acumulados a 00 UTC con el día civil peruano por truncamiento. Los acumulados a 00 UTC corresponden al periodo de acumulación anterior; Perú está en UTC−5. La agregación diaria local debe implementar la partición temporal correcta. Mientras no se valide, ERA5-Land permanece fuera del panel causal.

## Contrato mínimo de cada serie hidrológica

Cada observación Silver debe preservar:
- identidad de dataset/producto y versión;
- identificador nativo de estación o punto;
- variable y definición;
- valor y unidad declarada;
- observed_at y available_at cuando ambas tengan evidencia;
- zona horaria de la fuente;
- checksum y manifest RAW;
- clasificación (aforo observado, estimación reportada, gridded analysis, reanalysis o forecast);
- crosswalk estación/punto→cuenca con método, versión, evidencia, vigencia y revisor;
- flags originales y control de calidad.

Mantener panel_eligible: false en configs/daily_external_sources.yaml hasta satisfacer dichos contratos. Un catálogo o un NetCDF descargable no demuestra disponibilidad histórica causal.

## Diseño de variables y retardos

- Separar caudal natural, caudal turbinado y caudal estimado.
- Separar nivel de embalse (msnm) y volumen (hm³).
- Mantener precipitación observada y gridded en datasets distintos.
- No sumar estaciones, afluentes, celdas o embalses sin agregación hidrológica aprobada.
- Los retardos físicos embalse→central deben depender del caudal y de la estación climática según el PR-41 modificado. Almacenar rangos documentados por tramo/régimen; no usar un shift global de 1, 2 o 3 días.
- En cada origen de pronóstico, una observación solo se utiliza cuando observed_at y available_at no son posteriores al origen. Sin disponibilidad histórica probada, se conserva para análisis retrospectivo y no como covariable causal.

## Estado tras la intervención

| Fuente | Qué existe | Insumo indispensable | Elegibilidad |
|---|---|---|---|
| COES Histórico Hidrología | Portal y filtros oficiales identificados; no hay export RAW en los artefactos revisados | Export por punto/variable/periodo con unidades y disponibilidad | HOLD |
| ANA | Catálogos de estaciones, no observaciones | Export histórico autorizado + crosswalk estación-cuenca | HOLD |
| SENAMHI | Adaptador/normalizador listos | Export autorizado + metadatos/latencia | HOLD |
| PISCOp v3.0 | Adquiridor reproducible; dataset público declarado | NetCDF descargado, AOI oficial y evidencia temporal | Retrospectivo; no causal prepublicación |
| ERA5-Land | Adquiridor/constructor preparados | CDS RAW + AOI + día local correcto + disponibilidad | HOLD |

No se declara una serie hidrológica adquirida cuando solo se dispone de catálogo de estaciones.
