# COES — reconocimiento de la tabla diaria de medidores (2026-12-07)

**Fecha de inspección:** 2026-12-07, America/Lima (vista del portal revisada aproximadamente a las 21:20).  
**Fuente:** [COES — Medidores de Generación](https://www.coes.org.pe/Portal/mediciones/medidoresgeneracion).  
**Estado:** `HOLD` — reconocimiento de esquema; no es una adquisición Bronze.

## 1. Alcance y naturaleza de la evidencia

Se inspeccionó el contenido renderizado de la página oficial en una pestaña de navegador conectada, en modo de solo lectura. La tabla mostraba registros con fecha `01/11/2026`. No se pudo ejecutar el botón de exportación ni conservar el CSV original desde esta sesión.

Por esa razón, este documento registra evidencia de interfaz y una comprobación aritmética exploratoria. No acredita un archivo descargado, una consulta con filtros reproducibles, una serie histórica completa, derechos de reutilización ni disponibilidad temporal. No existe aquí un archivo raw ni un SHA-256 asociado a esta observación.

## 2. Esquema visible

La tabla expone los siguientes campos:

| Campo visible | Observación |
|---|---|
| Fecha | En las filas inspeccionadas aparece `01/11/2026`. |
| Punto Medición | Código numérico visible en la fila. |
| Empresa | Nombre de la empresa generadora. |
| Central | Nombre de la central. |
| Unidad | Nombre/código de unidad generadora. |
| Total Energía Activa (MWh) | Campo candidato a energía diaria; su definición formal y frontera de medición aún no están demostradas. |
| `00:15` a `23:45`, y `00:00` | 96 columnas intradiarias de cuarto de hora. La selección de la interfaz mostraba el parámetro Potencia Activa (MW), pero no se conserva un export original con el contrato de columnas. |

La existencia de una columna denominada `Total Energía Activa (MWh)` es más prometedora para el target que el uso directo de potencia o despacho. No basta, sin embargo, para autorizar `generation_energy_mwh`: deben verificarse en un archivo original el criterio de agregación, el intervalo diario, la semántica del punto, la frontera física, la identidad unidad-central y `available_at`.

## 3. Comprobación de consistencia exploratoria

Se seleccionaron 118 filas cuyo campo `Central` coincidía con el patrón textual `C.H.`. Este filtro se usó únicamente para inspección; no constituye un censo oficial ni una cohorte aprobada.

| Control | Resultado |
|---|---:|
| Filas examinadas con el patrón | 118 |
| Valores intradiarios por fila | 96 |
| Filas con 96 valores numéricos | 118 |
| Filas con valores intradiarios ausentes/no numéricos | 0 |
| Filas cuyo total de energía era cero | 20 |
| Mediana de la discrepancia absoluta | 0.00025 MWh |
| Máxima discrepancia absoluta | 0.0035 MWh |
| Filas con discrepancia absoluta superior a 0.002 MWh | 3 |

Se calculó, de forma condicional, para cada fila:

```
E_integrada = 0.25 h × sum(P_00:15, ..., P_00:00)
delta       = Total_Energia_Activa_MWh - E_integrada
```

El cálculo interpreta las 96 columnas como potencia activa media en MW durante intervalos de 15 minutos. Bajo esa interpretación, el campo total de energía y la integral discreta son altamente consistentes; la discrepancia observada es compatible con redondeo de los valores publicados. Esta comprobación **no demuestra** que el parámetro represente la potencia media contractual en cada intervalo, ni que la frontera sea bornes de generador, barra de central o punto de conexión.

Ejemplos de filas visibles:

| Central / unidad | Punto | Total energía (MWh) | Integral condicional (MWh) |
|---|---:|---:|---:|
| C.H. Cañón del Pato / CPATO6 | 80 | 944.682 | 944.68275 |
| C.H. Charcani I / CHAR_I_G1 | 352 | 19.194 | 19.19525 |
| C.H. El Platanal / CH EL PLATANAL G1 | 435 | 614.358 | 614.35775 |
| C.H. Chimay / CHIMAY1 | 342 | 1664.137 | 1664.13650 |

Los 20 ceros no se interpretan como indisponibilidad, falla, ausencia de producción o ausencia de medición. Se necesita validar por separado calidad, códigos de traza, estado de unidad y cobertura temporal.

## 4. Relación con la Web API COES

La documentación oficial de [GET api/MedidoresGeneracion](https://appserver.coes.org.pe/waMediciones/Help/Api/GET-api-MedidoresGeneracion_fechaInicio) describe H1–H96 como intervalos de 15 minutos, desde H1=00:15 hasta H96=00:00. El esquema publicado no resuelve la unidad de los valores ni la identidad física completa de cada punto. No se debe equiparar esta respuesta API, la tabla de la página y las exportaciones CSV hasta conservar y reconciliar los tres contratos con claves exactas.

Esta tabla parece exponer más metadatos de identidad que los snapshots previos de Web API (punto, empresa, central y unidad). Hay que contrastar esos campos con un catálogo COES fechado y con documentación de medición. Una coincidencia de nombres no prueba la frontera eléctrica ni la relación con la unidad comercial/física.

## 5. Procedimiento mínimo de adquisición reproducible

Realizar primero una exportación pequeña, sin descargar años completos:

1. Abrir el portal oficial de [Medidores de Generación](https://www.coes.org.pe/Portal/mediciones/medidoresgeneracion).
2. Seleccionar fecha inicial y final iguales a `01/11/2026`.
3. Seleccionar tipo de generación `HIDROELÉCTRICA` y empresa `TODOS`; registrar literalmente los filtros efectivamente elegidos.
4. Consultar la tabla y conservar una captura de la pantalla de filtros y del resultado.
5. Usar la opción de exportación de la tabla principal y elegir CSV, si está disponible. No confundirla con el modal secundario de exportación de mediciones de potencia.
6. Comprobar que el CSV contiene como mínimo fecha, punto de medición, empresa, central, unidad y el campo `Total Energía Activa (MWh)`. Si no aparecen esos campos, conservarlo aparte y no importarlo como target diario.
7. Guardar el archivo sin editar en `data/raw/coes/energy_official_daily/`; registrar URL, filtros, fecha/hora de descarga con zona, nombre, tamaño, SHA-256, periodo solicitado y periodo realmente recibido.
8. Repetir para dos o tres fechas adicionales, incluida una fecha de cierre mensual, antes de intentar una extracción histórica.
9. Reconciliar punto–empresa–central–unidad con el catálogo de COES y solicitar la definición de magnitud, frontera, agregación diaria, códigos de ausencia y disponibilidad/publicación.
10. Solo después, construir el normalizador Silver y aplicar las compuertas existentes de Gold.

No se recomienda ejecutar todavía la descarga masiva de 2018–2026. Primero debe probarse que el CSV exportado preserva el campo de energía total y las claves necesarias.

## 6. Decisión

- **Clasificación:** `HOLD`.
- **Bronze:** no creado; no hay bytes originales ni checksum de esta inspección.
- **Silver:** no creado.
- **Gold:** no autorizado.
- **Entrenamiento:** no autorizado.
- **Próxima evidencia crítica:** exportación original CSV de la tabla principal, con filtros y metadatos reproducibles, acompañada de definición oficial del target y del límite de medición.
