# Resiliencia

> Cómo se comporta el sistema cuando algo falla. Cada mecanismo tiene una prueba o un experimento de caos que lo demuestra ([testing-strategy.md](../06-testing/testing-strategy.md)).

## 1. Principios

1. **Toda llamada de red tiene timeout.** Sin excepción.
2. **Fallar rápido** cuando una dependencia está caída (circuit breaker), en lugar de acumular peticiones colgadas.
3. **Degradar, no caer:** cada servicio sabe qué ofrecer cuando una dependencia falla.
4. **Reintentar solo lo idempotente**, con límite, backoff exponencial y jitter, y nunca con el circuito abierto.
5. **En un sistema de eventos, el buffer es el log:** si el destino falla, no se confirma el offset y Kafka guarda los mensajes.
6. **Corrección antes que disponibilidad** en el camino de datos: preferimos un reproceso (idempotente) a una pérdida.

## 2. Circuit breakers (ADR-013)

| Llamada | Por qué puede fallar | Timeout | Reintentos (fuera del breaker) | Con el circuito abierto |
|---|---|---|---|---|
| `agent → fleet-api` | Caída, sobrecarga, despliegue | 3 s por llamada, dentro de un presupuesto de 5 s por herramienta | Hasta 2, con jitter (GET idempotente), solo si queda presupuesto | La herramienta devuelve "datos no disponibles"; el agente lo dice y **no inventa** |
| `agent → LLM` | Límites de tasa, latencia, caída del proveedor | 20 s | 1 ante `429`/`5xx`, respetando `Retry-After` | *Fallback* configurado (ADR-008) o evento `assistant_unavailable` en < 1 s |

Configuración por defecto: abre con 5 fallos consecutivos, 30 s abierto, 1 llamada de prueba en semiabierto. Cuentan como fallo: timeout, error de conexión, `5xx`, `429`. Los `4xx` del cliente no abren el circuito.

```mermaid
stateDiagram-v2
  [*] --> Cerrado
  Cerrado --> Abierto: 5 fallos consecutivos
  Abierto --> SemiAbierto: pasan 30 s
  SemiAbierto --> Cerrado: la llamada de prueba funciona
  SemiAbierto --> Abierto: la llamada de prueba falla
```

## 3. Otros mecanismos

| Mecanismo | Dónde | Detalle |
|---|---|---|
| Backpressure por Kafka | `processor → db` | Si la base de datos falla, el procesador **pausa el consumo y no confirma offsets**; reintenta con backoff. Kafka retiene los mensajes (7 días) |
| `503` + `Retry-After` | `ingestion → Kafka` | Si el productor no logra `acks=all` a tiempo, se responde `503`; la cola del móvil y k6 reintentan |
| DLQ | `processor` | Mensajes que no se pueden deserializar o validar van a `telemetry.raw.dlq.v1` con el motivo en los headers; la partición nunca se bloquea |
| Idempotencia | Todo el camino de datos | `event_id` UUIDv7 desde el dispositivo; `ON CONFLICT DO NOTHING`; estado monótono; alertas únicas por detención |
| Bulkheads | Clientes HTTP y pools | Pool de conexiones de base de datos por servicio; cliente HTTP con límite de conexiones por dependencia |
| Timeouts de base de datos | Roles de PostgreSQL | `statement_timeout` por rol (ADR-017) |
| Apagado ordenado | Todos | Con `SIGTERM`: dejar de aceptar peticiones o de consumir, terminar el lote en curso, persistir, confirmar offsets y cerrar |
| Healthchecks | Todos | `/health` (liveness); Compose arranca en orden con `condition: service_healthy` |
| Reconexión SSE | Dashboard | `EventSource` reconecta solo; el servidor reenvía `snapshot` (ADR-006) |
| Despliegue | Nube (Terraform) | *Deployment circuit breaker* de ECS con rollback automático |

## 4. Matriz de modos de falla

| Falla | Efecto visible | Qué sigue funcionando | Recuperación | Experimento |
|---|---|---|---|---|
| Sin red en el móvil | Contador de pendientes sube | Captura local | Sync en bloque al reconectar | Modo avión (manual) |
| `ingestion` caída | Dispositivos reciben errores de conexión | Colas locales acumulan; dashboard con último estado | Reintentos del móvil y k6 | `docker compose stop ingestion` |
| Kafka caído | Ingesta responde `503` | Dashboard (último estado), consultas REST, agente | Reintentos; Kafka reentrega al volver | `docker compose pause kafka` |
| `processor` caído | El mapa deja de actualizarse; el lag crece | Ingesta (Kafka acumula), consultas, agente | Al volver, consume el backlog | `docker compose stop processor` |
| Base de datos caída | Procesador pausado; consultas fallan | Ingesta (Kafka acumula) | Reanuda sin pérdidas | `docker compose pause db` |
| `fleet-api` caída | Mapa sin actualizaciones; breaker del agente abierto | Ingesta y procesamiento | SSE reconecta con snapshot | `docker compose stop fleet-api` |
| LLM caído o lento | Chat muestra "asistente no disponible" | Todo lo demás | Breaker semiabierto tras 30 s | LLM falso con latencia / clave inválida |
| Mensaje venenoso | Va a la DLQ | Todo | Revisión manual de la DLQ | Escenario de errores de k6 |
| Reinicio del procesador a mitad de lote | Reproceso del lote | Todo | Idempotencia | `docker compose restart processor` durante la carga |

## 5. Lo que no cubre el MVP (documentado)

- Alta disponibilidad de Kafka y de la base de datos en local (un nodo cada uno).
- Breaker compartido entre instancias (cada instancia lleva su propio estado; es lo habitual).
- Reintento automático de la DLQ (se revisa manualmente).
