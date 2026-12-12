# SENAMHI — adquisición local de observaciones con Garúa 0.32.0

## Objetivo

Obtener CSV históricos originales de estaciones del SENAMHI desde la interfaz oficial usando Garúa, manteniendo la sesión de navegador local. Esta vía se utiliza cuando la API de interoperabilidad requiere cuenta/API key/IP autorizada.

- Garúa: https://github.com/danyneyra/garua
- Documentación CLI: https://garua.danyneyra.dev/usage/cli/
- Guía de descarga: https://garua.danyneyra.dev/guides/descargar-datos/
- Changelog (v0.32.0, 28-nov-2026): https://garua.danyneyra.dev/changelog/
- Observatorio SENAMHI: https://observatorio.senamhi.gob.pe/investigadores/

La versión 0.32.0 migró las descargas al nuevo portal de estaciones SENAMHI. Garúa busca estaciones y descarga series por estación y periodo. Para descargar abre un navegador local; cuando SENAMHI presenta Cloudflare Turnstile, la verificación se completa en ese navegador. El proyecto P02 no automatiza ni evita ese control.

## Instalación local (Windows / PowerShell)

Con el entorno .venv de P02 activo:

~~~powershell
python -m pip install "garua==0.32.0"
garua --health
~~~

Verifica que Chrome esté instalado y accesible para Garúa. Busca estaciones por nombre o código:

~~~powershell
garua --search Mantaro
garua --search Huaytapallana
garua --search La Oroya
garua --search Machupicchu
~~~

Revisa el código exacto, nombre oficial, tipo de estación y periodo disponible antes de registrar la solicitud. La búsqueda por nombre es solo un mecanismo de descubrimiento, no prueba la vinculación de una estación con una central o cuenca.

## Preparar la solicitud

Copia el archivo templates/senamhi_garua_request_template.json a una ruta bajo data/requests/senamhi/. Sustituye:
- station_id: código exacto que devuelve Garúa/SENAMHI;
- station_name: nombre oficial de la ficha;
- variable: una variable por solicitud (por ejemplo precipitación);
- declared_unit: unidad explícita de la ficha/CSV;
- declared_frequency: hourly o daily;
- date_column: nombre exacto de la columna temporal del CSV;
- requested_start y requested_end: fechas solicitadas en ISO;
- source_timezone: zona IANA confirmada en la ficha del proveedor;
- license_status: deja SENAMHI_SOURCE_TERMS_NOT_YET_VERIFIED si los términos no están acreditados.

No rellenes con suposiciones unidad, zona horaria, frecuencia o fecha de publicación. Si la metadata de la estación no las declara, deja la solicitud en HOLD y obtén la ficha oficial.

## Descargar y registrar el RAW

~~~powershell
python scripts/acquire_senamhi_garua_export.py --station <CODIGO_EXACTO> --metadata data/requests/senamhi/<CODIGO>_<VARIABLE>.json
~~~

El wrapper invoca Garúa en modo period para el rango de años indicado. Garúa abre el navegador local si lo necesita. Completa cualquier validación solicitada por SENAMHI en la ventana que abre Garúa. No cierres la ventana hasta que el CLI termine y escriba el CSV.

El adaptador:
1. exige que el código CLI coincida con el JSON revisado;
2. fija GARUA_OUTPUT_DIR en un directorio temporal aislado;
3. requiere exactamente un CSV de salida;
4. verifica la columna de fecha configurada y calcula el periodo recibido real;
5. registra el CSV sin modificarlo en data/raw/external/senamhi_hydrometeorology/;
6. conserva estación, variable, unidad/frecuencia declaradas, rango pedido/recibido, método de acceso, fecha de adquisición y SHA-256 en data/manifests/external/senamhi_hydrometeorology/.

## Normalización Silver

Después de inspeccionar las columnas del CSV y completar el request metadata:

~~~powershell
python scripts/normalize_institutional_export.py --manifest <MANIFEST_RAW> --observed-at-column <COLUMNA_FECHA> --value-column <COLUMNA_VARIABLE> --source-timezone <ZONA_IANA>
~~~

Si el proveedor aporta una columna de publicación/disponibilidad validada, usa --available-at-column. Si no la aporta, available_at permanece vacío. No se reemplaza por el momento de descarga ni por observed_at.

El normalizador admite trace_code y missing_code explícitos. En particular, el código T en precipitación representa traza; no debe convertirse a cero. Los códigos S/D permanecen como faltantes si así lo confirma el CSV original.

## Criterio de admisión

La descarga se etiqueta ACQUIRED_RAW, no PANEL_READY. Para pasar a Silver/Gold todavía se requiere:
- validar el esquema/unidad/frecuencia y control de calidad;
- resolver derechos/términos de reutilización;
- aprobar station→basin/river reach→central mediante evidencia hidrográfica/topológica, no nearest-neighbour;
- establecer available_at para evaluación causal, cuando sea necesario;
- revisar vacíos, duplicados, trazas, cambios de estación y periodo efectivo.

La observación histórica de estación se mantiene separada de PISCOp gridded precipitation y de PISCO-ARNOVIC simulated streamflow.
