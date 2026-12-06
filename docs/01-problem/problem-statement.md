# Planteamiento del problema

## 1. Contexto

Una empresa opera una flota de miles de vehículos. Hoy no sabe con certeza **dónde está cada vehículo ni en qué estado se encuentra**, se entera tarde de situaciones de riesgo (por ejemplo, un vehículo detenido demasiado tiempo en una zona peligrosa) y, para responder preguntas operativas, alguien tiene que cruzar datos a mano.

Los conductores trabajan en zonas con cobertura celular intermitente, así que cualquier solución que dependa de tener red en todo momento **pierde datos justo donde más importan**.

## 2. Objetivo del MVP

Demostrar, de punta a punta y con carga realista, un sistema que:

1. **Capture** la posición de cada vehículo desde el teléfono del conductor, sin perder datos aunque no haya red.
2. **Ingiera** miles de puntos por segundo de forma asíncrona y resiliente.
3. **Procese** esos puntos para mantener el estado actual de cada vehículo (en movimiento, detenido, sin señal) y detectar situaciones de riesgo.
4. **Muestre** la flota en vivo con alertas en tiempo real.
5. **Responda** preguntas operativas en lenguaje natural mediante un agente de IA.

## 3. Actores

| Actor | Necesidad principal | Interacción |
|---|---|---|
| **Conductor** | Reportar su posición sin esfuerzo ni consumo excesivo de batería, con o sin red | App móvil |
| **Operador / despachador** | Ver la flota en vivo, recibir alertas inmediatas, hacer preguntas rápidas | Dashboard web y chat con el agente |
| **Administrador** | Configurar vehículos, dispositivos, zonas y operadores | Fuera del MVP: datos semilla |
| **Equipo técnico / QA** | Verificar escala, corrección y resiliencia | k6, scripts de verificación, documentación |

## 4. Alcance

### Dentro del MVP
- Ingesta de telemetría por lotes con autenticación por dispositivo.
- Bus de eventos (Kafka) y procesamiento de estado, detenciones, zonas y alertas.
- Persistencia de series de tiempo (TimescaleDB) y geoespacial (PostGIS).
- Dashboard con mapa, alertas y chat; actualizaciones por SSE.
- Agente de IA con herramientas de solo lectura sobre el estado de la flota.
- App móvil con cola local y sincronización en bloque.
- Carga y caos con k6 (cientos de vehículos, 10 % duplicados, 5 % errores) y verificación de corrección.
- Ejecución local completa con Docker Compose; IaC de AWS validada en CI, sin desplegar.
- CI/CD móvil (GitHub Actions + Fastlane).

### Fuera del MVP (documentado como evolución)
- Ubicación en segundo plano en el móvil (solo primer plano).
- Despliegue real en la nube.
- Editor de geocercas, gestión de usuarios, multi-empresa.
- MQTT como protocolo de ingesta.
- Rutas, mantenimiento, facturación.

## 5. Supuestos

| # | Supuesto | Impacto si es falso |
|---|---|---|
| S1 | El teléfono del conductor es el dispositivo GPS (no hay hardware telemático) | Cambia el protocolo de ingesta (MQTT) y la autenticación (certificados de dispositivo) |
| S2 | Escala de diseño: 5.000 vehículos, 1 punto cada 5 s (1.000 puntos/s, picos de 10x) | Se recalculan particiones, intervalo de *chunk* y número de instancias del procesador |
| S3 | La demo se ejecuta con cientos de vehículos simulados en una sola máquina | La escala de diseño se justifica con cálculos y pruebas, no con un despliegue de 5.000 dispositivos reales |
| S4 | Ventana offline máxima de 24 h por dispositivo | Cambia el límite de la cola local y el inicio de la compresión |
| S5 | Las zonas críticas son pocas (decenas) y cambian poco | Permite tenerlas en memoria en el procesador |
| S6 | El reloj del teléfono puede estar desfasado | El servidor guarda la hora de recepción y rechaza fechas futuras |

## 6. Restricciones

- **Tecnologías decididas:** Python + FastAPI, React + TypeScript, Flutter, Kafka, PostgreSQL + TimescaleDB + PostGIS, LangGraph, OpenAI como LLM principal sin acoplarse al proveedor (ADR-019) (ADRs).
- **Ejecución:** solo local (Docker Compose).
- **Desarrollo asistido por IA** con Claude Code, auditado y documentado.

## 7. Riesgos principales

| Riesgo | Prob. | Impacto | Mitigación |
|---|---|---|---|
| El agente inventa datos | Media | Alto | Herramientas tipadas de solo lectura, evals, "si no hay datos, dilo" |
| Pérdida o duplicación de datos | Media | Alto | Cola local, idempotencia de punta a punta, verificación posterior a la carga |
| Alertas falsas por datos tardíos | Media | Medio | Hora del evento frente a hora de recepción |
| Suplantación de dispositivos | Media | Alto | JWT por dispositivo; `vehicle_id` tomado del token |
| Costo descontrolado del LLM | Baja | Medio | Límites de tasa, pasos y tokens; circuit breaker |
| Código de IA que viola la arquitectura | Alta | Medio | `import-linter`, subagentes revisores, registro de auditoría |

## 8. Criterios de éxito del MVP

1. Con `make up` el sistema completo arranca en una máquina limpia.
2. `make load` sostiene la carga de cientos de vehículos con duplicados y errores, cumpliendo sus umbrales.
3. `make verify-load` demuestra **cero pérdidas y cero duplicados** en la base de datos.
4. El agente responde correctamente "¿Qué vehículos llevan detenidos más de 20 minutos en zonas críticas?".
5. La app móvil, en modo avión, acumula puntos y los sincroniza en bloque al reconectar.
6. Al apagar `fleet-api` o el LLM, el chat degrada con un mensaje claro y el mapa y las alertas siguen funcionando.
7. Todas las verificaciones de CI pasan: backend, dashboard, móvil, infraestructura y seguridad.
