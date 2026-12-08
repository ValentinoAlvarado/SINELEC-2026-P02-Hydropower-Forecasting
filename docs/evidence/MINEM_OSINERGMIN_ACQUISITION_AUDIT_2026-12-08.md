# Adquisición y auditoría de calidad — MINEM / OSINERGMIN

**Corte:** 2026-12-07 America/Lima (2026-12-08 UTC).  
**Workflow:** [p02-multisource-ingestion #17](https://github.com/ValentinoAlvarado/SINELEC-2026-P02-Hydropower-Forecasting/actions/runs/47971561569).  
**HEAD:** `de2ad91474fcb9d25d073ae324454aa215c41f61`.  
**Estado de adquisición:** `ACQUIRED` para los cinco originales; `NORMALIZED` / `VALIDATED` no promovidos.

## 1. Integridad de adquisición

El workflow obtuvo HTTP 200 para dos paquetes MINEM (cuatro recursos) y el servicio ArcGIS OSINERGMIN (un recurso). El ZIP contiene cinco originales y seis manifiestos. La prueba de integridad del ZIP pasó; el SHA-256 del archivo ZIP es:

`60fb7d89531d05c9446e9ec99cfa49afbb2574d6abf8837d4f2c550ad6b82165`

Cada archivo raw fue hasheado desde sus bytes extraídos y comparado tanto con su manifiesto de descarga como con su miembro dentro del ZIP. Los cinco checksums coincidieron. Los originales permanecen en el artefacto temporal, no se versionaron en Git.

| Archivo | Bytes | SHA-256 |
|---|---:|---|
| MINEM capacidad CSV | 46,337 | `769b44e96f99bfd0abaa13d7aa666420dd78e2a5addb4e46fadb08719dcb01ff` |
| MINEM capacidad XLSX | 29,448 | `312133070be63e535cc6c84f4c29aff79ec9f3a835e6b1f5ed0b89fba9573e17` |
| MINEM directorio CSV | 725,041 | `7312f06cb138a5bbb712c37d130f9a1939a6222fda7e6b7d4a02715bd69ab9ca` |
| MINEM directorio XLSX | 536,847 | `d026730d3a22327fd47d79d7db9a97d941fcabd80ed5ec84e2b4238d84e9fa97` |
| OSINERGMIN hidro GeoJSON | 80,699 | `259c7ee0855bbcd0a024a4ce88c9751e8e3d16f93b6d47c664d551bd17cbba05` |

## 2. MINEM — capacidad instalada de generación eléctrica

Archivos: CSV CP1252 delimitado por `;` y XLSX `Hoja1`. Los dos contienen 482 filas de datos y seis columnas: `TIPO_DE_MERCADO`, `NOMBRE_DE_EMPRESA`, `ORIGEN`, `TIPO_DE_SISTEMA`, `NOMBRE_DE_CENTRAL`, `POTENCIA_INSTALADA`. Los contenidos de CSV y XLSX son equivalentes después de recortar espacios periféricos. El XLSX no tiene celdas vacías en sus 482×6 valores.

- 198 registros con `ORIGEN = Hidraúlico` (ortografía de la fuente).
- 146 clasificados como `Interconectado`, 52 como `Aislado`.
- 76 nombres de empresa y 196 nombres de central entre los registros hidráulicos.
- No hay columna de fecha, fecha de publicación, periodo de referencia ni vigencia.
- La unidad de `POTENCIA_INSTALADA` no se ha demostrado por un diccionario de datos adjunto.

**Conclusión:** adquisición completa de dos representaciones de inventario; no es generación efectiva ni una serie histórica. Mantener atributos en estado no verificado hasta obtener metadatos de unidad, fecha de referencia y claves oficiales.

## 3. MINEM — directorio empresarial del sector Energía y Minas

El XLSX contiene 8,840 filas de datos y siete columnas: `NO_DOCUMENTO`, `EMPRESA`, `EMAIL`, `DOMICILIO`, `REPRESENTANTE`, `TELEFONO`, `FUENTE`.

- 8,750 nombres empresariales únicos.
- 197 filas sin número de documento.
- Cuatro identificadores no vacíos aparecen duplicados.
- La fuente clasifica 8,643 filas como `MINERAS` y 197 como `HIDROCARBUROS`.
- El CSV contiene cuatro registros fuera del ancho esperado de siete campos: uno con nueve, uno con cinco, uno vacío y uno con tres campos.

El XLSX es preferible al CSV para lectura estructural, aunque no queda normalizado ni validado como padrón de generadores. Incluye campos de contacto personal/empresarial; deben excluirse de tablas derivadas salvo necesidad y base de uso explícitas. Este directorio no aporta una relación verificable con empresas COES generadoras.

## 4. OSINERGMIN — capa hidroeléctrica ArcGIS

- 125 features; 112 con `TIPO_SISTEMA=I` y 13 con `TIPO_SISTEMA=A`.
- Todos están etiquetados como `CENTRAL HIDROELECTRICA` y `ESTADO=ES`; la semántica del código `ES` necesita diccionario.
- Los 125 tienen `NOMBRE`, `EMPRESA`, `LATITUD` y `LONGITUD`.
- CRS solicitado/registrado: EPSG:4326.
- La geometría puntual concuerda con los atributos de latitud/longitud dentro de aproximadamente 5.1×10⁻⁹ grados.
- `POT_INST`: un nulo; 124 valores numéricos; mediana 1.996; máximo 98,316; tres valores mayores de 1,000.
- `POT_EFEC`: tres nulos; `CAUDAL_M3`: once nulos.

La descripción de la capa dice que el inventario representa centrales existentes en 2014. El diccionario de la capa declara `POT_INST` con alias `Potencial Instalado(MW)`, pero los valores observados incluyen tres registros >1,000 y un máximo de 98,316; la escala/unidad declarada debe reconciliarse con los registros antes de uso. El campo `PUEST_OPER` es `esriFieldTypeDate`; sus valores epoch-millisecond decodifican a fechas entre 1912-01-01 y 2025-07-23, lo que contradice la descripción de vintage 2014. `ESTADO=ES` significa `EN SERVICIO` según el dominio de códigos y aparece en los 125 features, pero no demuestra vigencia operativa actual al 2026.

La licencia no está explícita en el servicio. Mantener `rights_status=HOLD_FOR_REUSE_REVIEW`. La capa puede servir como evidencia histórica auxiliar, no como parque de centrales operativas actual ni crosswalk verificado. El diccionario se consultó en https://gisem.osinergmin.gob.pe/serverch/rest/services/Electricidad/Electricidad/MapServer/3?f=pjson.

## 5. Decisiones de integración

| Fuente | Adquisición | Silver | Uso científico |
|---|---|---|---|
| MINEM capacidad | `ACQUIRED` | `HOLD` — unidad y vigencia no documentadas | Contextual, no target ni generación |
| MINEM directorio | `ACQUIRED` | `HOLD` — identidad legal incompleta y fuera de sector generador | No asignar central por nombre |
| OSINERGMIN GIS 2014 | `ACQUIRED` | `HOLD` — vintage, unidad y licencia | Corroboración histórica solo |

No se creó ningún crosswalk por similitud de nombres. No se añadió dato a Gold ni se autorizó entrenamiento.

## 6. Reproducción y conservación

El registro compacto de adquisición con artifact ID, run ID, archivos, bytes y checksums está en:

`data/manifests/external/phase3_20261208_official_multisource_artifact.json`

El artefacto temporal expira el **2027-01-07 02:32:23 UTC**. Descargarlo y guardarlo en el almacenamiento de investigación antes de esa fecha; conservar el manifiesto y comprobar de nuevo cada SHA-256 después de copiarlo.

Los archivos raw no deben añadirse al repositorio Git. Para auditorías locales se pueden materializar en `data/raw/external/` (respetando .gitignore) y usar los paths internos al artefacto, nunca los paths absolutos temporales de GitHub Actions.
