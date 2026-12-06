# P02 — auditoría del inventario multisource

- Recursos declarados: 5
- Recursos auditados: 4
- Integridad: **HOLD**
- Validez científica para entrenamiento: **HOLD**

## Estructura de los recursos

### osinergmin_hydro_plants_2014.geojson
- Fuente: osinergmin_hydro_plants_2014
- Formato: geojson
- SHA-256 verificado: True
- Features GIS: 125
- Tipos de sistema: {'I': 112, 'A': 13}
- Campos: ALTITUD, CAUDAL_M3, DEPARTAMENTO, DISTRITO, EMPRESA, ESTADO, FICHA, FUENTE_ENER, FUENTE_I, LATITUD, LONGITUD, NOMBRE, OBJECTID, POT_EFEC, POT_INST, PROVINCIA, PUEST_OPER, SALTO, SISTEMA, TIPO_CENTRAL, TIPO_SISTEMA, TIPO_TURBINA

### minem_capacity_1_9_Capacidad_Instalada_de_Generaci_n_El_ctrica.csv
- Fuente: minem_capacity_1
- Formato: csv
- SHA-256 verificado: True
- Hoja None: 482 filas; 6 columnas
- Encabezados/candidatos: TIPO_DE_MERCADO, NOMBRE_DE_EMPRESA, ORIGEN, TIPO_DE_SISTEMA, NOMBRE_DE_CENTRAL, POTENCIA_INSTALADA

### minem_capacity_2_9_Capacidad_Instalada_de_Generaci_n_El_ctrica.xlsx
- Fuente: minem_capacity_2
- Formato: xlsx
- SHA-256 verificado: True
- Hoja Hoja1: 483 filas; 6 columnas
- Encabezados/candidatos: TIPO_DE_MERCADO, NOMBRE_DE_EMPRESA, ORIGEN, TIPO_DE_SISTEMA, NOMBRE_DE_CENTRAL, POTENCIA_INSTALADA

### minem_company_directory_2_10_Directorio_de_Empresas_del_Sector_en_Energ_as_y_minas.xlsx
- Fuente: minem_company_directory_2
- Formato: xlsx
- SHA-256 verificado: True
- Hoja Hoja1: 8841 filas; 7 columnas
- Encabezados/candidatos: NO_DOCUMENTO, EMPRESA, EMAIL, DOMICILIO, REPRESENTANTE, TELEFONO, FUENTE

## Errores

- minem_company_directory_1_10_Directorio_de_Empresas_del_Sector_en_Energ_as_y_minas.csv: InventoryAuditError: CSV parse failed: utf-8-sig: 'utf-8' codec can't decode byte 0xb0 in position 345: invalid start byte | cp1252: Expected 7 fields in line 1852, saw 9 | latin-1: Expected 7 fields in line 1852, saw 9
## Límites

- OSINERGMIN GIS is a 2014 inventory and has unresolved reuse-rights status.
- MINEM CSV/XLSX pairs are alternate formats of two datasets, not independent sources.
- Capacity and company directory are metadata, not generation time series.
- Candidate header matching is exploratory and does not establish physical units.
- No COES Ptomedicodi, basin, reservoir or hydrological station relationship is inferred.
