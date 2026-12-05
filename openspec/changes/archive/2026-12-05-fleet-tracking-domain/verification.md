# Verificación del change `fleet-tracking-domain`

Fecha: 2026-12-05. Entorno: macOS con OrbStack (Docker), puertos alternativos `DB_PUBLISH_PORT=55432`, `INGESTION_PUBLISH_PORT=18001` y `KAFKA_PUBLISH_PORT=39092`.

## Verificaciones automáticas (tarea 8.1)

| Comando | Resultado |
|---|---|
| `make check` | ruff y formato sin problemas (152 archivos); `mypy --strict` sin errores (83 archivos); `import-linter` con 5 contratos cumplidos; pytest con 394 pasadas; `spec-check` sin avisos |
| `make test-integration` | 87 pasadas, 0 fallidas (300 s), contra Kafka y TimescaleDB reales; incluye las pruebas de punta a punta del procesador |
| `openspec validate fleet-tracking-domain --strict` | Válido (con los avisos INFO esperados de los deltas `MODIFIED`, que dependen de archivar `walking-skeleton`) |

## Escenarios manuales (tareas 6.2 y 8.2)

Sistema levantado con `STOP_ALERT_MINUTES=2` (confirmado en el entorno del contenedor `processor`). Carga: `VUS=100 DURATION=4m INTERVAL_S=5 STOPPED_SHARE=0.1`, con 9.590 puntos aceptados, 0 rechazados, p95 de 10,2 ms y umbrales cumplidos. Fin de la carga: 19:09:54 UTC.

| Spec · escenario | Resultado |
|---|---|
| `fleet-simulation` · Vehículos detenidos en zona crítica | 10 de 100 vehículos `stopped` en una zona crítica (10 %, igual a `STOPPED_SHARE`); 10 detenciones abiertas y 10 alertas, una por detención, 0 duplicadas; 0 vehículos detenidos en zona crítica sin alerta |
| `vehicle-tracking` · Zona actual | 88 vehículos `moving` fuera de zona y 2 `moving` cruzando una zona crítica (sin alerta, porque no están detenidos) |
| `fleet-events` · Publicación y entrega | Outbox: 9.600 publicados (9.590 cambios de estado y 10 alertas), 0 pendientes. Kafka: 9.590 mensajes en `vehicle.state-changed.v1` y 10 en `alerts.v1`, iguales al outbox. Una muestra de cada tópico valida contra `vehicle-state-changed.v1` y `alert.v1`. El mensaje de la alerta lo genera el servidor ("Vehicle SIM-0303 has been stopped for 2 minutes in critical zone …") |
| `telemetry-history` (delta) · DLQ | `telemetry.raw.dlq.v1` con 0 mensajes, lo esperado porque no hubo mensajes inválidos. El envío a la DLQ y la DLQ caída están cubiertos por las pruebas de integración |
| `vehicle-tracking` · Paso a sin señal | Los 100 vehículos pasaron a `offline` a las 19:15:17 (≈ 5 min 23 s tras la última recepción, 5 min de umbral + ciclo del *sweeper*). Se publicaron 100 eventos más (9.690 en total). Las alertas siguieron en 10 y el outbox sin pendientes |

## Nota sobre la verificación

En una primera consulta de los tópicos aparecieron 0 mensajes. Era un error de la consulta: zsh no separa en palabras una variable usada como comando, así que el comando de Kafka nunca se ejecutó y la redirección de errores lo ocultó. Al repetirla con los comandos completos, los conteos coinciden con el outbox.
