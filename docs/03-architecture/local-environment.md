# Entorno local (Docker Compose)

> Especificación de `infra/docker-compose.yml`. Objetivo: **`make up` levanta todo en una máquina limpia** (RF-52), con los controles de seguridad de contenedores de [SECURITY.md](../04-security/SECURITY.md) (I1–I4).

## 1. Servicios

| Servicio | Imagen | Puerto publicado | Depende de (healthy) | Secretos / config que recibe |
|---|---|---|---|---|
| `kafka` | `apache/kafka` (versión fijada), modo KRaft, 1 nodo | — por defecto; `127.0.0.1:29092` solo con `make up-debug` ⚠️ | — | — |
| `kafka-init` | `apache/kafka` (misma) | — | `kafka` | Crea los tópicos con particiones y retención ([data-model.md](../05-data/data-model.md#4-tópicos-de-kafka)) y termina |
| `db` | TimescaleDB con PostGIS (versión fijada) | `127.0.0.1:5432` | — | `POSTGRES_*` (superusuario solo para migrar) |
| `db-migrate` | Imagen del backend | — | `db` | Aplica las migraciones de Alembic con SQL explícito (`infra/db/migrations/`, ADR-004) y las semillas; crea los roles por servicio; termina |
| `ingestion` | Imagen del backend, `python -m fleet.ingestion` | `0.0.0.0:8001` ⚠️ | `kafka-init` | Clave **pública** de dispositivos, `KAFKA_*`, límites |
| `processor` | Imagen del backend, `python -m fleet.processor` | — | `kafka-init`, `db-migrate` | Rol `processor_rw`, `KAFKA_*`, umbrales de dominio |
| `fleet-api` | Imagen del backend, `python -m fleet.fleet_api` | — (vía nginx) | `db-migrate`, `kafka-init` | Rol `fleet_api`, par de claves de **sesión** (la privada solo aquí ⚠️), `ALLOWED_ORIGIN` |
| `agent` | Imagen del backend, `python -m fleet.agent` | — (vía nginx) | `fleet-api` | `LLM_*`, **`OPENAI_API_KEY` (solo aquí)**, clave pública de sesión; sin base de datos |
| `dashboard` | nginx + build de la SPA | `127.0.0.1:8080` | `fleet-api`, `agent` | — |
| `k6` | `grafana/k6` (versión fijada) | — | `ingestion` | Tokens de dispositivo de prueba (perfil `load`) |
| `verify-load` | Imagen del backend | — | `db` | Rol de solo lectura (perfil `load`) |

⚠️ **`ingestion` en `0.0.0.0`:** solo para que un teléfono físico en la misma red Wi-Fi pueda alcanzarla. Si se usa el emulador de Android (`10.0.2.2`) o solo k6, se publica en `127.0.0.1:8001` (variable `INGESTION_BIND`).

⚠️ **Listener de depuración de Kafka (`make up-debug`):** por defecto Kafka solo tiene el *listener* interno (redes `backend` e `ingest`) y no publica ningún puerto. `make up-debug` carga además `infra/docker-compose.debug.yml`, que abre `127.0.0.1:${KAFKA_PUBLISH_PORT}` (29092) para herramientas del anfitrión. Ese *listener* **no tiene autenticación**: cualquier proceso local puede publicar en `telemetry.raw.v1` con cualquier `vehicle_id`, saltándose el token de dispositivo (controles B1 y B2 de la ingesta). Úsalo solo para inspeccionar con datos de prueba y vuelve a `make up` al terminar (recrea `kafka` sin el *listener*). Es un archivo adicional y no un servicio con `profiles: [debug]` porque un perfil solo activa o desactiva servicios enteros, y el *listener* es configuración del propio `kafka`. `tests/system/test_local_environment.sh` comprueba que está cerrado por defecto.

⚠️ **Firma de sesiones de operador:** `fleet-api` es el único servicio que **emite** tokens (de operador), así que es el único que recibe una clave privada, distinta de la de dispositivos. Los tokens de dispositivo se emiten solo con el script de aprovisionamiento (`make device-token`), que se ejecuta fuera de los contenedores de servicio.

### Versiones fijadas (verificadas con `docker pull`, 2026-12-05)

| Imagen | Etiqueta | Nota |
|---|---|---|
| `apache/kafka` | `4.3.2` | KRaft; la misma etiqueta usan Compose y `tests/integration/conftest.py` |
| `timescale/timescaledb-ha` | `pg17.12-ts2.32.2` | PostgreSQL 17.12, TimescaleDB 2.32.2; incluye PostGIS (`postgis.control` presente) |
| `python` | `3.13.18-slim-trixie` | Base de la imagen del backend |
| `grafana/k6` | `1.8.3` | Simulador de carga |

Puertos del anfitrión configurables con `INGESTION_PUBLISH_PORT`, `DB_PUBLISH_PORT` y `KAFKA_PUBLISH_PORT` (por defecto 8001, 5432 y 29092; este último solo se publica con `make up-debug`), por si otro proyecto ya los ocupa. Redes: `backend` (interna), `ingest` (interna: ingesta y Kafka), `edge` (ingesta, dashboard, agente y k6), `app` (interna: `fleet-api`, agente y dashboard) y `debug` (solo para que `db` publique en `127.0.0.1`, y `kafka` con `make up-debug`).

### Memoria y apagado ordenado

- `db`: `mem_limit: 2g` con `shared_buffers=512MB` (25 %, el tope habitual), para que un *checkpoint* y los procesos de TimescaleDB no lleven al contenedor a un OOM. Se bajó `shared_buffers` en lugar de subir el límite porque la suma de límites ya ocupa la mayor parte de los 8 GB de Docker.
- `stop_grace_period`: 60 s en `db` (el *checkpoint* de cierre debe terminar; un SIGKILL fuerza recuperación), 30 s en `kafka` e `ingestion`, 50 s en `processor` (peor caso de 43 s bajo un plazo único de 45 s desde la señal; cálculo en `config.py` y en la decisión 11 de `fleet-tracking-domain`). En `ingestion`: 15 s de espera de uvicorn (`--timeout-graceful-shutdown`: lectura del cuerpo 10 s + publicación 5 s) + hasta 10 s de `producer.stop()` = 25 s, dentro de los 30 s.
- `ingestion` usa `--limit-concurrency 1000`: cuenta conexiones, no solo peticiones, y cada dispositivo mantiene una conexión *keep-alive* (500 vehículos semilla × 1, duplicado por el solape al reconectar).

## 2. Imagen del backend

- Una sola imagen para los cuatro procesos (cambia el comando).
- Base Python *slim* con versión fijada; *multi-stage* (dependencias con `uv` en la etapa de build, que se copia de su imagen oficial `ghcr.io/astral-sh/uv:0.13.7` en lugar de instalarse con pip).
- **Usuario no root**, sin herramientas de compilación en la imagen final.
- Compose aplica `read_only: true` (con `tmpfs` en `/tmp`), `security_opt: [no-new-privileges:true]`, `cap_drop: [ALL]` y límites de memoria.

## 3. Redes

| Red | Miembros | Motivo |
|---|---|---|
| `backend` (interna) | kafka, db, processor, fleet-api, init y verify | Datos y eventos nunca expuestos fuera de Docker salvo los puertos de depuración en `127.0.0.1` |
| `app` (interna) | fleet-api, agent, dashboard | El dashboard y el agente alcanzan `fleet-api`; `fleet-api` no tiene salida a la máquina anfitriona ni a internet, y `ingestion` no la alcanza |
| `ingest` (interna) | ingestion, kafka | La ingesta solo alcanza Kafka: no comparte red con `fleet-api`, el agente ni la base de datos |
| `edge` | dashboard, ingestion, agent, k6 | Entrada desde la máquina anfitriona; el agente sale por aquí hacia el proveedor del LLM |

## 4. Volúmenes

| Volumen | Uso |
|---|---|
| `kafka-data` | Log de Kafka (persistente entre reinicios) |
| `db-data` | Datos de PostgreSQL |

`make down` conserva los volúmenes; `make clean` (con confirmación) los elimina.

## 5. Secretos

- `secrets/` (ignorado por git, creado con `make keys`) se monta **de solo lectura** y **por archivo**: cada servicio ve solo la clave que necesita.
- Los archivos de contraseñas de `secrets/` son `644` y no más restrictivos: cada uno lo leen contenedores con UID distinto al del anfitrión (`db_admin_password` lo leen `db`, UID 1000, y `db-migrate`, UID 10001) y Compose los monta como *bind mounts* sin cambiar propietario ni modo (`uid`, `gid` y `mode` solo existen en Swarm). La barrera es el directorio `secrets/` (`700`), ignorado por git.
- Variables sensibles desde `.env` (ignorado por git); `.env.example` documenta todas sin valores reales.
- La clave del LLM solo llega al contenedor `agent`.

## 6. Perfiles

| Perfil | Servicios extra | Uso |
|---|---|---|
| (por defecto) | Sistema completo | `make up` |
| `load` | `k6`, `verify-load` | `make load`, `make verify-load` |
| `debug` (`make up-debug`, `docker-compose.debug.yml`) | Listener de Kafka sin autenticación en `127.0.0.1:29092` | Inspeccionar tópicos y la DLQ con herramientas del host; `make up` lo cierra |
| `observability` | Prometheus, Grafana | Could (ADR-014) |

## 7. Conectar la app móvil

| Escenario | URL de ingesta en el flavor `dev` |
|---|---|
| Emulador de Android | `http://10.0.2.2:8001` |
| Simulador de iOS | `http://localhost:8001` |
| Teléfono físico en la misma Wi-Fi | `http://<IP-de-la-máquina>:8001` (con `INGESTION_BIND=0.0.0.0`) |

El flavor `dev` solo permite HTTP en claro hacia ese host; el flavor `prod` exige HTTPS (ADR-017).

## 8. Recursos

Estimado para la demo con cientos de vehículos: 4 CPU y 6–8 GB de RAM asignados a Docker.
