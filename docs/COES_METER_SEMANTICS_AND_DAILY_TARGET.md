# COES Medidores de Generación: semántica e integración diaria

## Decisión

Las cinco particiones wide de 15 minutos siguen siendo SILVER de valores nativos candidatos. No se convierten automáticamente a MWh/día. La resolución temporal y la integración regulatoria de 15 minutos están documentadas; la unidad, el parámetro realmente seleccionado, el sentido entregada/recibida y la frontera de medición de cada serie local deben verificarse con su export original y metadata.

## Evidencia primaria

1. SICOES — Medidores de Generación: https://sicoes.coes.org.pe/Portal/mediciones/medidoresgeneracion
   La interfaz expone filtros por rango de fechas, empresa, tipo de generación, central y parámetro, y formatos de exportación Excel horizontal, Excel vertical y CSV. Conservar el archivo original, filtros y fecha de descarga.

2. COES Web API — POST api/MedidoresGeneracion: https://appserver.coes.org.pe/waMediciones/Help/Api/POST-api-MedidoresGeneracion_fechaInicio
   El DTO MeMedicion96DTO documenta Medifecha, Tipoinfocodi, Ptomedielenomb, Ptomedicodi, Central, Equicodi, Equinomb, Emprcodi, Emprnomb, Meditotal y H1…H96. La documentación enumera los campos, pero no declara la unidad física de H1–H96.

3. COES Web API — GET api/MedidoresGeneracion: https://appserver.coes.org.pe/waMediciones/Help/Api/GET-api-MedidoresGeneracion_fechaInicio
   La descripción define H1=00:15, H2=00:30, H3=00:45, H4=01:00 y continúa hasta H96=00:00. Identifica intervalos de cuarto de hora, pero no la unidad ni el estadístico físico.

4. Osinergmin — Resolución 173-2024-OS/CD, PR-20: https://cdn.www.gob.pe/uploads/document/file/7092541/6098155-resolucion-173-2024-os-cd.pdf
   El procedimiento contempla energía activa entregada y recibida, energía reactiva en cuatro cuadrantes y registro con intervalos de integración de 15 minutos. Esto respalda la medición de energía integrada por intervalo; no prueba el parámetro ni unidad de los cinco CSV locales.

## Interpretación temporal

Cuando el export confirme que H1–H96 son marcas de fin de intervalo en hora local de Perú:
- H1 termina a las 00:15 del día D.
- H96 termina a las 00:00 del día D+1.
- El día D se compone de los 96 intervalos que terminan en (D 00:00, D+1 00:00].
- La llave Silver calculada como timestamp_fin menos 15 minutos, en America/Lima, es coherente con esa convención.

Solo se promoverá esta regla después de confirmar que el timestamp real del CSV representa el fin del intervalo y usa hora local. Se requieren 96 marcas únicas, regulares y numéricamente válidas. No se imputan huecos ni se suman días parciales.

## Conversión física: energía no es potencia

| Magnitud confirmada por intervalo | Unidad | Energía diaria |
|---|---|---|
| Energía activa entregada | Wh | suma / 1 000 000 MWh |
| Energía activa entregada | kWh | suma / 1 000 MWh |
| Energía activa entregada | MWh | suma en MWh |
| Potencia activa media | MW | 0.25 × suma en MWh |
| Potencia activa media | kW | 0.00025 × suma en MWh |

La expresión 0.25 × suma(P_i) no se aplica si H1–H96 ya representan energía por intervalo. Tampoco se decide por el tamaño numérico. La clase del parámetro y la unidad deben proceder del export y su documentación.

Para el target hidroeléctrico se admite el registro activo entregado confirmado. El registro recibido, la energía reactiva y la potencia instantánea no se mezclan con generación de energía activa.

## Frontera de medición

El tipo de parámetro no identifica por sí solo el punto de medición. Cada serie debe documentar si corresponde a bornes de generación, servicios auxiliares, punto de conexión u otra frontera definida por COES. Una frontera distinta representa una variable física distinta; no se netean ni combinan registros sin definición documentada.

Los identificadores que proporciona el DTO permiten un cruce auditable: Ptomedicodi, Ptomedielenomb, Emprcodi, Emprnomb, Equicodi, Equinomb y Central. La etiqueta CSV no basta para asignar una unidad. Debe enlazarse el source_series_id exacto de Silver con el punto oficial y el código de equipo/unidad, y después con los identificadores canónicos del proyecto.

Los códigos de las fichas técnicas se conservan como evidencia separada: no se presume que sean equivalentes a Equicodi o Ptomedicodi. Series BESS y registros de energía recibida permanecen fuera del target hidroeléctrico. Coincidencia textual o proximidad no validan identidad.

## Disponibilidad temporal

retrieved_at (momento de descarga) no equivale a available_at (momento en que el valor se publicó y pudo conocerse). Para un backtest causal se requiere evidencia de disponibilidad histórica. Sin ella, available_at queda vacío y la serie solo puede servir como perfil retrospectivo.

## Implementación

- scripts/build_coes_daily_energy_candidates.py ya no calcula MWh con una suposición implícita. Sin --semantics-manifest devuelve HOLD_SOURCE_SEMANTICS_NOT_VERIFIED y valores nulos.
- configs/coes_interval_semantics.template.yaml es una plantilla sin aprobación. Debe copiarse, completarse con evidencia primaria y revisarse antes de establecer review_status: VERIFIED.
- templates/coes_meter_identity_crosswalk_template.csv registra cada source_series_id contra Ptomedicodi/Equicodi/Emprcodi, punto/central, unidad y frontera.
- scripts/validate_coes_meter_identity_crosswalk.py exige cobertura exacta de las series priorizadas y valida métodos/evidencias sin promover Gold ni entrenamiento.
- Con el manifiesto aprobado, el generador suma energía por intervalo con conversión de unidad o integra potencia media. Aun así, identidad sigue sin mapear, disponibilidad no establecida, Gold no autorizado y entrenamiento no autorizado.
- El constructor Gold continúa exigiendo target diario con identidad, cantidad, frontera, trazabilidad y disponibilidad verificadas.

Ejemplo, solo después de aprobar el manifiesto:

    python scripts/build_coes_daily_energy_candidates.py --semantics-manifest configs/coes_interval_semantics.approved.yaml

## Estado de los cinco archivos locales

| Elemento | Estado |
|---|---|
| 96 intervalos de 15 min en la arquitectura COES | Documentado por la API |
| Integración de energía activa/reactiva en 15 min | Respaldada por PR-20 |
| Parámetro activo entregado seleccionado en los cinco CSV | Pendiente de verificar |
| Unidad física de H1–H96 | Pendiente de metadata/export |
| Timestamp como fin de intervalo y zona horaria del CSV | Pendiente de contrastar con RAW |
| Punto de medida/frontera por serie | Pendiente de mapeo documental |
| 230 identidades candidatas | No promovidas |
| available_at histórico | No establecido |

No existe todavía un target Gold autorizado. Esta intervención evita producir MWh/día aparentemente plausibles pero no sustentados.
