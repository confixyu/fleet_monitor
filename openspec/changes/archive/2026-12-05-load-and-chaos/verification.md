# Verification

Verificación del 2026-12-05 con el sistema levantado (ingesta, Kafka, procesador y base de datos) y los tokens de `make load-tokens`.

## Corrida corta (tarea 1.1)

`make load VUS=20 DURATION=1m INTERVAL_S=5`: aparecen los tres tipos (209 válidas, 18 duplicadas, 13 con error), todos los umbrales pasan, 0 respuestas `5xx`. `make verify-load` termina con código 0 (418 filas frente a 418 puntos aceptados).

Los códigos esperados del catálogo se confirmaron contra la ingesta: coinciden con `docs/05-data/api.md` (JSON roto `400`; latitud, campo ausente, fecha futura, 501 puntos y `vehicle_id` en el cuerpo `422`; firma alterada y sin token `401`).

## Corrida por defecto (tarea 3.1)

`make load` (200 vehículos, 5 min, intervalo de 10 s, 2 puntos por lote, `DUPLICATE_SHARE=0.1`, `ERROR_SHARE=0.05`) y después `make verify-load`.

| Medida | Resultado |
|---|---|
| Peticiones | 5.998 en total (19,4/s); todas las comprobaciones de `check` pasan (5.998 de 5.998) |
| Válidas | 5.109 (85,2 %) |
| Duplicadas | 608 (10,1 %), todas `202` |
| Con error | 281 (4,7 %), todas con su `4xx` esperado |
| p95 de las válidas | 7,9 ms (umbral 300 ms) |
| Respuestas `5xx` | 0 |
| Umbrales de k6 | Todos pasan |
| Puntos aceptados (`points_accepted`) | 10.218 (los duplicados y los errores no suman) |
| Filas de `telemetry_points` desde el inicio de la corrida | 10.218: **coinciden, sin pérdidas ni duplicados** |
| Detenciones con más de una alerta | 0 |
| Lag del procesador al verificar | 0 |

`make verify-load` termina con código 0.

## Verificación de que falla (tarea 2.1)

Con una copia temporal de `summary.json` con `points_accepted` + 1 (`SUMMARY_FILE=<copia>`), `verify.py` informa 10.219 esperados frente a 10.218 obtenidos y sale con código 1. El original no se tocó.

## Defectos encontrados durante la verificación

- **El error de latitud con un solo punto malo respondía `202`.** La ingesta rechaza por punto (`out_of_range`) y acepta el resto del lote; el lote con errores habría metido puntos en la base sin contarlos en `points_accepted`. Corrección: el caso pone `lat: 91` en todos los puntos, de modo que se rechaza el lote entero (`422`).
- **La primera corrida por defecto fallaba por 4 filas (10.232 frente a 10.236).** `started_at` se calculaba como la hora del resumen menos la duración y llegaba unos instantes tarde, así que los primeros lotes caían antes de la ventana. Los procesadores insertaron exactamente 10.236 filas (1.172 duplicados descartados = 586 duplicados x 2 puntos), es decir, no se perdió nada. Corrección: `started_at` es la hora de la primera petición más temprana (métrica `first_request_ms`); la corrida repetida coincide exacta.
- La primera corrida por defecto (10.236 puntos) se descartó por ese motivo; las cifras de arriba son de la segunda.

## Pruebas

El change no tiene pruebas automáticas (la corrida es la prueba, como indica `tasks.md`). Las tareas 1.1 y 2.1 se escribieron junto con su verificación: el fallo de `verify.py` con el resumen adulterado y el defecto de `started_at` se vieron fallar antes de corregirlos (AUD-011).

## Limitaciones

- Sin token vencido ni firmado con otra clave: k6 no firma EdDSA sin dependencias; el token con la firma alterada prueba el mismo rechazo.
- `verify.py` no cuenta la DLQ.

## Tras la revisión

- La comprobación de alertas repetidas agrupa por `(alert_type, stop_id)` y se limita a la ventana de la corrida. `UNIQUE (alert_type, stop_id)` en `fleet.alerts` es la garantía real; esta consulta es defensa en profundidad.
- Corrida corta posterior (20 vehículos, 1 min, `INTERVAL_S=5`) y `make verify-load`: 414 filas = 414 aceptados, lag 0, 0 detenciones repetidas, 0 `5xx`, código 0.
