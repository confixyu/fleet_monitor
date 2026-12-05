# Verificación del change `walking-skeleton`

Fecha: 2026-12-05. Entorno: macOS con OrbStack (Docker 29.8.2), 8 GB para Docker. Los puertos del anfitrión 5432 y 8001 los ocupaban otros proyectos, así que se usaron `DB_PUBLISH_PORT=55432`, `INGESTION_PUBLISH_PORT=18001` y `KAFKA_PUBLISH_PORT=39092`.

## Verificaciones automáticas (tarea 10.1)

| Comando | Resultado |
|---|---|
| `make check` | ruff y formato sin problemas (108 archivos); `mypy --strict` sin errores (64 archivos); `import-linter`: 5 reglas cumplidas, 0 rotas; pytest: 190 pasadas; `spec-check` sin avisos |
| `make test-integration` | 30 pasadas, 0 fallidas, contra Kafka `apache/kafka:4.3.2` y TimescaleDB `timescale/timescaledb-ha:pg17.12-ts2.32.2` reales |
| `openspec validate walking-skeleton --strict` | Válido |

## Escenarios manuales (tarea 10.2)

| Spec · escenario | Resultado |
|---|---|
| `local-environment` · Máquina limpia, paso a paso | `make keys`, `make up` y `make ps`: `db`, `kafka`, `ingestion` y `processor` en `healthy`; `kafka-init` y `db-migrate` terminaron con código 0 |
| `local-environment` · Reinicio sin pérdida | Después de `make down`, `make up` volvió a dejar todo `healthy`. Las migraciones se reaplicaron sin error y el histórico conservó sus filas (14.803) |
| `local-environment` · Puertos publicados | Todos los puertos publicados están en `127.0.0.1` (`18001`, `39092`, `55432`). También lo confirma `tests/system/test_local_environment.sh` ("ALL CHECKS PASSED") |
| `fleet-simulation` · Ejecución básica y umbral | `make load` por defecto (200 vehículos, 5 min): 5.991 lotes y 11.982 puntos aceptados, 0 rechazados, umbrales cumplidos (p95 de unos 9 ms, menos de 300 ms) |
| `fleet-simulation` · Verificación tras la carga | Con lag del consumidor en 0, el conteo del histórico desde `started_at` dio 11.982 puntos (igual a `points_accepted`), 0 duplicados y 200 vehículos distintos |

## Defectos encontrados y corregidos durante la verificación

- **Conexiones cortadas con envíos cada 5 s.** El *keep-alive* por defecto de uvicorn (5 s) competía con la reutilización de la conexión por parte del cliente, y producía `EOF` y "connection reset". Corrección: `--timeout-keep-alive 75` en la ingesta (`infra/docker-compose.yml`). Con el mismo intervalo de 5 s pasó a 0 fallos.
- **`make load` se colgaba fuera de una terminal.** Corrección: `docker compose run -T` en el `Makefile`.
- **Prueba de integración de esquemas.** El arreglo de `sql_identifier` llegaba como texto. Corrección: `schema_name::text` en `tests/integration/test_migrations.py`.

## Tarea 9.1 (CI)

Cerrada con verificación local por decisión del usuario (2026-12-05): la prueba pide los archivos de CI, no su ejecución en GitHub. El workflow `backend-ci` ejecuta exactamente `make check` y `make test-integration`, que pasan en local. Las acciones están fijadas por SHA, verificados con `git ls-remote` y `gh api`. Queda pendiente observar su primera ejecución cuando el repositorio se publique.
