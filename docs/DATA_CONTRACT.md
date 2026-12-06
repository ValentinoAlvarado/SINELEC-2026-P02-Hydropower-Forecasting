# Contrato de datos y disponibilidad temporal

## Tabla de observaciones
Formato largo recomendado: una fila por entidad, variable y timestamp.

Campos obligatorios:
- `entity_id`: identificador estable de central/estación.
- `variable`: nombre canónico.
- `value`: valor numérico.
- `unit`: unidad explícita.
- `observed_at`: instante al que corresponde la medición.
- `available_at`: instante en que el dato estuvo disponible para el pronosticador.
- `source_id`: referencia al manifiesto de fuente.
- `quality_flag`: calidad original y transformación aplicada.

## Semántica que no debe colapsarse
- Caudal afluente: agua que ingresa a un embalse o sistema.
- Caudal turbinado: flujo que atraviesa turbinas.
- Caudal descargado: descarga por órganos hidráulicos; no asumir equivalencia con turbinado.
- Nivel de embalse: cota del espejo de agua, con datum.
- Volumen almacenado: volumen asociado a una curva nivel-volumen y versión batimétrica.
- Precipitación: acumulación/intensidad sobre estación o área y periodo definidos.
- Generación eléctrica: energía o potencia, distinguiendo magnitud, intervalo y unidad.
- Potencia instalada/efectiva: metadato técnico, no observación temporal de generación.

## Regla causal de disponibilidad
Para un origen de pronóstico `origin_time`, una feature observada solo es admisible si `available_at <= origin_time`. Un pronóstico externo solo es admisible si su emisión es anterior o igual a `origin_time`; conservar `issued_at`, `valid_time`, proveedor y versión. Nunca usar el dato observado posteriormente para reemplazar una previsión no disponible.

## Asociación estación-central
Cada vínculo debe tener: estación, central/sistema, cuenca, coordenadas, distancia o relación de red hidrográfica, variable, justificación, fuente, periodo de validez y estado PASS/FAIL/HOLD. La proximidad geográfica por sí sola no demuestra representatividad hidrológica.

## Estados
- PASS: evidencia primaria suficiente y validada.
- FAIL: contradicción, unidad inválida, fecha imposible o vínculo no defendible.
- HOLD: información ausente o insuficiente.

## Zona horaria y origen de pronóstico

- Los campos `observed_at` y `available_at` deben ser timestamps con offset explícito o normalizados a UTC mediante una zona IANA declarada y trazable.
- No interpretar silenciosamente fechas locales sin zona como UTC. Para datos naive, usar `normalize_source_timestamps` con la zona horaria verificada de la fuente; la función convierte a UTC y no modifica el DataFrame original.
- La configuración P02 declara timestamps diarios como inicio de intervalo. Para horizonte de un día, el origen de pronóstico es el instante inmediatamente anterior al inicio del intervalo objetivo. La disponibilidad de cada rezago/ventana debe comprobarse contra ese origen.
- La regla anterior requiere que el timestamp represente realmente el inicio del intervalo diario; si la fuente entrega hora de cierre, fecha de reporte o convención distinta, debe transformarse con un parser específico documentado antes de usar las features.

- En cada fold walk-forward, además de filtrar features, las etiquetas históricas de entrenamiento deben satisfacer `available_at <= origin_time`. Las observaciones objetivo del fold de prueba solo se usan para scoring posterior, nunca para ajustar el modelo.
