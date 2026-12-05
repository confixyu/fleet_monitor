# ADR-016: k6 como simulador de flota y herramienta de carga y caos

- **Estado:** Aceptado
- **Fecha:** 2026-12-05
- **Relacionado con:** ADR-003 (Kafka, idempotencia), ADR-004 (clave primaria)

## Contexto

Los requisitos piden un script (k6 o JMeter) que simule cientos de vehículos, con 10 % de peticiones duplicadas y 5 % de errores. Además, la demo necesita un simulador de flota. Mantener dos herramientas (simulador en Python + script de carga) duplica el trabajo.

## Opciones consideradas

| Opción | A favor | En contra |
|---|---|---|
| **k6** | Scripts en JavaScript, versionables. Umbrales que hacen fallar la prueba. Escenarios con miles de usuarios virtuales en una laptop. Corre en contenedor | No modela tan fácil rutas complejas (suficiente para el MVP) |
| JMeter | Maduro | Configuración en XML, poco amigable para revisar en Git y con IA |
| Simulador Python + k6 | Rutas más realistas | Dos herramientas que mantener |

## Decisión

**Un solo script k6 parametrizado** (`tools/load/fleet.js`) que hace de simulador en la demo y de prueba de carga y caos.

- Cada usuario virtual es un vehículo con `vehicle_id` estable que se mueve por la ciudad y envía lotes.
- **10 % duplicados:** reenvío del mismo lote (mismos `event_id` y `Idempotency-Key`).
- **5 % errores:** cargas inválidas variadas (JSON roto, coordenadas fuera de rango, campos faltantes, fecha futura, lote demasiado grande, vehículo desconocido) **y de seguridad** (token vencido o con otra firma → `401`; `vehicle_id` en el cuerpo → `422`, ADR-017).
- **Umbrales:** válidas con < 1 % de fallos y p95 < 300 ms; inválidas siempre `4xx`; nunca `5xx`.
- **Verificación posterior contra la base de datos** (`make verify-load`): filas == puntos únicos válidos enviados; cero alertas duplicadas; mensajes en la DLQ == errores detectados por el procesador.

**La idempotencia vive en el procesador, no en la ingesta:** la ingesta no consulta la base de datos (camino crítico rápido). Los duplicados llegan a Kafka y se neutralizan con `ON CONFLICT DO NOTHING`, con un estado que solo avanza hacia adelante y con alertas deduplicadas por detención.

## Consecuencias

- ✅ Una sola herramienta para la demo, la carga y el caos.
- ✅ La prueba no solo mide latencia: **demuestra la corrección** (sin duplicados ni pérdidas) con la verificación en la base de datos.
- ⚠️ Las rutas simuladas son simples (caminata aleatoria y paradas): suficiente para el MVP.
- 📝 **Regla para la IA:** "Toda prueba de carga termina con una verificación de corrección contra la base de datos; los umbrales de k6 son obligatorios."
