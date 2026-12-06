# Requisitos

> Cada requisito tiene un ID estable que se usa en historias, pruebas y commits (por ejemplo, `feat(processor): RF-07 detección de detenciones`).
> **Fuente única del alcance:** prioridad MoSCoW de cada requisito, lo que queda fuera (sección 5) y el orden de entrega (sección 6). Cada change de OpenSpec cita los requisitos que implementa.
> Verificación: dónde se demuestra que se cumple.

## 1. Requisitos funcionales

### Ingesta y procesamiento
| ID | Requisito | Prior. | Verificación |
|---|---|---|---|
| RF-01 | Recibir lotes de hasta 500 puntos por HTTPS, autenticados con el token del dispositivo | Must | Pruebas de API, k6 |
| RF-02 | Validar cada punto y responder con aceptados y rechazados por `event_id` (aceptación parcial) | Must | Pruebas de API |
| RF-03 | Publicar los puntos válidos en `telemetry.raw.v1` con clave `vehicle_id` | Must | Prueba de integración |
| RF-04 | Persistir el histórico sin duplicados aunque un lote llegue varias veces | Must | `verify-load` |
| RF-05 | Mantener el estado actual de cada vehículo (`moving`, `stopped`, `offline`), sin retroceder ante datos tardíos | Must | Pruebas unitarias del dominio |
| RF-06 | Determinar si un vehículo está dentro de una zona y de qué tipo | Must | Pruebas unitarias |
| RF-07 | Detectar detenciones (velocidad < 3 km/h y desplazamiento < 30 m durante más de 60 s) | Must | Pruebas unitarias |
| RF-08 | Generar una alerta `PROLONGED_STOP_IN_CRITICAL_ZONE` cuando una detención en zona crítica supera `STOP_ALERT_MINUTES`, **una sola vez por detención** | Must | Pruebas unitarias + integración |
| RF-09 | No generar alertas en vivo a partir de datos tardíos | Should | Prueba unitaria |
| RF-10 | Marcar como `offline` un vehículo sin puntos durante más de 5 minutos | Should | Prueba unitaria |
| RF-11 | Enviar a la DLQ los mensajes que no se pueden procesar, sin bloquear la partición | Should | Prueba de integración |

### Dashboard y API
| ID | Requisito | Prior. | Verificación |
|---|---|---|---|
| RF-20 | Iniciar sesión como operador | Must | Pruebas de API |
| RF-21 | Mostrar en un mapa la posición y el estado de cada vehículo, actualizado en vivo por SSE | Must | Escenario manual en la spec del change |
| RF-22 | Mostrar alertas en tiempo real | Must | Escenario manual en la spec del change |
| RF-23 | Consultar vehículos (por placa), detenidos y alertas abiertas por REST | Must | Pruebas de API |
| RF-24 | Indicar el estado de la conexión en vivo (conectado, reconectando, caído) | Should | Prueba de componente |

### Agente
| ID | Requisito | Prior. | Verificación |
|---|---|---|---|
| RF-30 | Responder en lenguaje natural preguntas sobre el estado actual de la flota | Must | Evals manuales ([testing-strategy.md §4](../06-testing/testing-strategy.md#4-evals-del-agente)) |
| RF-31 | Responder "¿Qué vehículos llevan detenidos más de 20 minutos en zonas críticas?" con los vehículos correctos | Must | Eval dorada #1 |
| RF-32 | Mostrar en el chat qué herramienta usó el agente | Should | Escenario manual en la spec del change |
| RF-33 | Degradar con un mensaje claro si el LLM o la API de flota no están disponibles | Must | Prueba de caos |

### Móvil
| ID | Requisito | Prior. | Verificación |
|---|---|---|---|
| RF-40 | Capturar la posición en primer plano con un intervalo configurable | Must | Prueba manual |
| RF-41 | Guardar cada punto primero en SQLite, haya red o no | Must | Prueba del repositorio |
| RF-42 | Sincronizar en lotes al haber red, con reintentos y backoff | Must | Pruebas del `SyncEngine` |
| RF-43 | Mostrar puntos pendientes y el último sync exitoso | Must | Prueba de widget |
| RF-44 | No perder ni duplicar puntos ante cierres de la app o reinicios durante un envío | Must | Pruebas del `SyncEngine` |

### Carga, caos e infraestructura
| ID | Requisito | Prior. | Verificación |
|---|---|---|---|
| RF-50 | Simular cientos de vehículos con k6, con 10 % de peticiones duplicadas y 5 % de errores | Must | `make load` |
| RF-51 | Verificar tras la carga que no hubo pérdidas ni duplicados | Must | Consulta SQL documentada en `tools/load/README.md` |
| RF-52 | Levantar todo el sistema con un comando | Must | `make up` |
| RF-53 | Proveer IaC de AWS validada en CI | Must | `infra-ci` |
| RF-54 | Inyectar fallas de infraestructura (apagar servicios) durante la carga | Could | Fuera del alcance actual (ver §5) |
| RF-55 | Automatizar la compilación y el despliegue de la app móvil con GitHub Actions + Fastlane | Must | `mobile-ci`, `mobile-release` y `Fastfile` |

### Entorno de desarrollo y entrega
| ID | Requisito | Prior. | Verificación |
|---|---|---|---|
| RF-60 | Mantener el entorno de desarrollo con IA: `CLAUDE.md` por componente, subagentes revisores, *hooks*, `import-linter` y OpenSpec | Must | `make check`, `/review`, `openspec validate --all --strict` |
| RF-61 | Registrar en el audit log los defectos reales del código generado por IA, cada uno con su regla derivada | Must | `docs/ai-audit/LOG.md` |
| RF-62 | Documentar en el README cómo levantar, probar y verificar el sistema | Must | Ejecución desde una máquina limpia |

## 2. Historias de usuario clave

### H1: Detención prolongada en zona crítica (RF-07, RF-08, RF-31)
```gherkin
Escenario: Vehículo detenido más de 20 minutos en zona crítica
  Dado que el vehículo "ABC123" está dentro de la zona crítica "Puerto Norte"
  Y su velocidad es menor a 3 km/h desde hace 21 minutos (hora del evento)
  Cuando el procesador evalúa el estado de "ABC123"
  Entonces se emite una única alerta "PROLONGED_STOP_IN_CRITICAL_ZONE"
  Y el dashboard la muestra en menos de 3 segundos
  Y el agente incluye "ABC123" al responder "¿Qué vehículos llevan detenidos más de 20 minutos en zonas críticas?"
```

### H2: Datos tardíos de un dispositivo que estuvo offline (RF-05, RF-09)
```gherkin
Escenario: Sincronización tras 40 minutos sin red
  Dado que "XYZ789" estuvo sin red 40 minutos, detenido en una zona crítica
  Cuando sincroniza su cola al reconectar
  Entonces todos los puntos quedan en el histórico
  Pero no se emite una alerta en vivo por esa detención pasada
  Y el estado actual refleja la posición más reciente, no la más antigua
```

### H3: Reintento de un lote ya recibido (RF-04)
```gherkin
Escenario: El móvil reenvía un lote tras un timeout
  Dado que el servidor ya persistió el lote "B-1" de "ABC123"
  Cuando el móvil reenvía "B-1" con los mismos event_id
  Entonces el servidor responde 202
  Y la base de datos no contiene puntos duplicados
  Y no se genera una segunda alerta
```

### H4: Suplantación de vehículo (RF-01, ADR-017)
```gherkin
Escenario: Un dispositivo intenta reportar por otro vehículo
  Dado un token válido del dispositivo asociado a "ABC123"
  Cuando envía un lote que incluye el campo "vehicle_id" de "XYZ789"
  Entonces el servidor responde 422 (campo no permitido)
  Y ningún punto se registra a nombre de "XYZ789"
```

### H5: Degradación del agente (RF-33)
```gherkin
Escenario: El proveedor del LLM no responde
  Dado que el circuito hacia el LLM está abierto
  Cuando el operador hace una pregunta en el chat
  Entonces recibe "El asistente no está disponible en este momento" en menos de 1 segundo
  Y el mapa y las alertas siguen actualizándose
```

### H6: Cola offline en el móvil (RF-41, RF-42, RF-44)
```gherkin
Escenario: Modo avión durante 10 minutos
  Dado que la app captura un punto cada 5 segundos
  Cuando el teléfono pasa 10 minutos en modo avión
  Entonces la app muestra unos 120 puntos pendientes
  Y al reconectar los envía en lotes y el contador vuelve a 0
  Y el servidor tiene los 120 puntos sin duplicados
```

## 3. Requisitos no funcionales

| ID | Atributo | Requisito | Prior. | Verificación |
|---|---|---|---|---|
| RNF-01 | Escala | Diseño para 5.000 vehículos (1.000 puntos/s sostenidos, picos de 10x) | Must | Cálculo de capacidad (sección 4) + k6 |
| RNF-02 | Latencia | p95 de punta a punta (punto recibido → visible en el dashboard) < 3 s con red | Should | Sin medición en el MVP: la métrica p95 es Could (§5) |
| RNF-03 | Latencia de ingesta | p95 < 300 ms por lote | Must | Umbral de k6 |
| RNF-04 | Durabilidad | Cero pérdidas y cero duplicados bajo carga con 10 % duplicados y 5 % errores | Must | `verify-load` |
| RNF-05 | Tolerancia offline | Hasta 24 h sin red por dispositivo sin perder puntos | Must | Diseño de la cola + prueba del `SyncEngine` |
| RNF-06 | Disponibilidad parcial | Si cae el agente, el LLM o la API de flota, el resto sigue funcionando | Must | Pruebas de caos |
| RNF-07 | Retención | 90 días de puntos crudos, comprimidos a los 7 días | Should | Políticas de TimescaleDB |
| RNF-08 | Seguridad | Controles Must de `SECURITY.md` implementados con su prueba de abuso | Must | Pruebas + `security-ci` |
| RNF-09 | Mantenibilidad | Clean Architecture verificada automáticamente; dominio sin dependencias de frameworks | Must | `import-linter` en CI |
| RNF-10 | Portabilidad del LLM | Cambiar de proveedor solo por configuración | Must | Contrato de `import-linter` + `ModelFactory` con `openai` y `anthropic` |
| RNF-11 | Operabilidad | Todo el sistema se levanta con un comando y cada servicio expone `/health` | Must | `make up` |

## 4. Capacidad (cálculo de referencia)

```
Vehículos activos                     5.000
Frecuencia por vehículo               1 punto / 5 s
Ingesta sostenida                     1.000 puntos/s
Pico de reconexión masiva (~10x)      10.000 puntos/s durante minutos
Lotes de 500 puntos                   ~2 peticiones/s sostenidas; ~20/s en pico
Filas por día                         86,4 millones
Tamaño por fila (con índices)         ~120 bytes → ~10 GB/día sin comprimir
Compresión columnar (~10x)            ~1 GB/día → ~90 GB para 90 días
Chunk de TimescaleDB                  6 h (~2,5 GB) → cabe en ~25 % de 16 GB de RAM (ADR-004)
Particiones de Kafka                  12 → hasta 12 instancias del procesador
```

La demo local usa cientos de vehículos (escenario k6). La escala de diseño se sostiene con este cálculo y con el escalado horizontal descrito en [cloud.md](../03-architecture/cloud.md).

## 5. Fuera de alcance

| Prioridad | Qué | Nota |
|---|---|---|
| Could | Prometheus y Grafana; exportar trazas OpenTelemetry; métrica de latencia de punta a punta (RNF-02); evals automatizadas (`make evals`) y contra varios proveedores; consultas REST de detalle de vehículo, recorrido, zonas y resumen de la flota, con las herramientas `fleet_summary` y `get_vehicle_track` del agente; agregado continuo de 5 min retenido 1 año; *fallback* del LLM a un segundo proveedor (ADR-008); caos de contenedores (RF-54); `verify-load` como servicio de Compose; ejecutar la CI en GitHub | Recortado el 2026-12-05 al alcance del MVP. Solo si se pide explícitamente |
| Won't | Ubicación en segundo plano en el móvil; MQTT; despliegue real en la nube; Schema Registry; editor de geocercas; multi-empresa | Documentado como evolución ([design-doc.md §17](../design-doc.md#17-evolución)) |

Si hay que recortar controles de seguridad Should o Could, el orden es: M6 (SQLCipher) → B11 (token de servicio) → F3 (CSP) → B10 (revocación) → B9 (límites de tasa por dispositivo y por operador; el límite de preguntas del agente es parte de A3, que es Must y no se recorta). Los controles Must nunca se recortan.

## 6. Orden de entrega

Cada fila es un change de OpenSpec (`/openspec-propose <nombre>`). Alcance recortado el 2026-12-05 al alcance del MVP: cada change entrega solo lo necesario, con una ronda de `/review` en la que se corrigen los hallazgos bloqueantes y mayores, y los menores quedan como deuda.

| # | Change | Qué entrega | Requisitos | Controles de seguridad | Estado |
|---|---|---|---|---|---|
| 1 | `walking-skeleton` | Compose, migración inicial, aprovisionamiento, k6 básico, ingesta → Kafka → *processor* → hypertable y `backend-ci` | RF-01–RF-04, RF-52; RNF-03, RNF-07, RNF-09, RNF-11 | B1–B6, D1–D5, I1, I3, I4 | ✅ Archivado |
| 2 | `fleet-tracking-domain` | Estado, zonas, detenciones, alertas, datos tardíos, DLQ, *sweeper* y outbox | RF-05–RF-11 | D2, D5 | ✅ Archivado |
| 3 | `operator-dashboard` | Login simple de operador (operador semilla y cookie), API de lectura mínima (vehículos y alertas), SSE autenticado y dashboard con mapa y alertas en vivo | RF-20, RF-21, RF-22, RF-23 (vehículos y alertas), RF-24; RNF-02 | B7, B8, F1, F2, F4 | ✅ Archivado |
| 4 | `operational-agent` | Consultas REST que necesita el agente, agente LangGraph con herramientas de solo lectura (las Must), dos circuit breakers (agente → API y agente → LLM) y chat en el dashboard | RF-23 (detenidos), RF-30–RF-33; RNF-06, RNF-10 | A1–A5 | ✅ Archivado |
| 5 | `load-and-chaos` | k6 con cientos de vehículos, 10 % de duplicados y 5 % de errores, y la verificación SQL de pérdidas y duplicados | RF-50, RF-51; RNF-03, RNF-04 | Tokens inválidos y BOLA en el escenario de errores (B1, B2) | ✅ Archivado |
| 6 | `mobile-app` | App Flutter offline-first (cola SQLite, sincronización en bloque, contador de pendientes) y archivos de CI/CD (GitHub Actions + Fastlane) | RF-40–RF-44, RF-55; RNF-05 | M1–M5; S2, S3 y S5 en los workflows móviles | ✅ Archivado |
| 7 | `readme-and-audit` | README con ejecución e IaC, y auditoría de IA actualizada | RF-60–RF-62; RNF-08 | Revisión final de los controles Must | ✅ Hecho (solo documentación, commit e8fd6e2) |

B1, B5, B6 y RNF-11 (`/health`) aplican a cada servicio nuevo: los changes 3 y 4 los repiten para `fleet-api` y `agent`.
