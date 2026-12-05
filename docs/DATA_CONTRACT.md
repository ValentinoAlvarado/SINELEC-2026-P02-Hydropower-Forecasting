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
