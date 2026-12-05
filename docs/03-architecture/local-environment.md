# Entorno local (Docker Compose)

> Especificación de `infra/docker-compose.yml`. Objetivo: **`make up` levanta todo en una máquina limpia** (RF-52), con los controles de seguridad de contenedores de [SECURITY.md](../04-security/SECURITY.md) (I1–I4).

## 1. Servicios

| Servicio | Imagen | Puerto publicado | Depende de (healthy) | Secretos / config que recibe |
|---|---|---|---|---|
| `kafka` | `apache/kafka` (versión fijada), modo KRaft, 1 nodo | `127.0.0.1:29092` (solo depuración) | — | — |
| `kafka-init` | `apache/kafka` (misma) | — | `kafka` | Crea los tópicos con particiones y retención ([data-model.md](../05-data/data-model.md#4-tópicos-de-kafka)) y termina |
| `kafka-ui` | UI web de Kafka (versión fijada) | `127.0.0.1:8081` | `kafka` | — (perfil `debug`) |
| `db` | TimescaleDB con PostGIS (versión fijada) | `127.0.0.1:5432` | — | `POSTGRES_*` (superusuario solo para migrar) |
| `db-migrate` | Imagen del backend | — | `db` | Aplica las migraciones de Alembic con SQL explícito (`infra/db/migrations/`, ADR-004) y las semillas; crea los roles por servicio; termina |
| `ingestion` | Imagen del backend, `python -m fleet.ingestion` | `0.0.0.0:8001` ⚠️ | `kafka-init` | Clave **pública** de dispositivos, `KAFKA_*`, límites |
| `processor` | Imagen del backend, `python -m fleet.processor` | — | `kafka-init`, `db-migrate` | Rol `processor_rw`, `KAFKA_*`, umbrales de dominio |
| `fleet-api` | Imagen del backend, `python -m fleet.fleet_api` | — (vía nginx) | `db-migrate`, `kafka-init` | Rol `fleet_api`, par de claves de **sesión** (la privada solo aquí ⚠️), `ALLOWED_ORIGIN` |
| `agent` | Imagen del backend, `python -m fleet.agent` | — (vía nginx) | `fleet-api` | Rol `agent_rw`, `LLM_*`, **`ANTHROPIC_API_KEY` (solo aquí)**, clave pública de sesión |
| `dashboard` | nginx + build de la SPA | `127.0.0.1:8080` | `fleet-api`, `agent` | — |
| `k6` | `grafana/k6` (versión fijada) | — | `ingestion` | Tokens de dispositivo de prueba (perfil `load`) |
| `verify-load` | Imagen del backend | — | `db` | Rol de solo lectura (perfil `load`) |

⚠️ **`ingestion` en `0.0.0.0`:** solo para que un teléfono físico en la misma red Wi-Fi pueda alcanzarla. Si se usa el emulador de Android (`10.0.2.2`) o solo k6, se publica en `127.0.0.1:8001` (variable `INGESTION_BIND`).

⚠️ **Firma de sesiones de operador:** `fleet-api` es el único servicio que **emite** tokens (de operador), así que es el único que recibe una clave privada, distinta de la de dispositivos. Los tokens de dispositivo se emiten solo con el script de aprovisionamiento (`make device-token`), que se ejecuta fuera de los contenedores de servicio.

## 2. Imagen del backend

- Una sola imagen para los cuatro procesos (cambia el comando).
- Base Python *slim* con versión fijada; *multi-stage* (dependencias con `uv` en la etapa de build).
- **Usuario no root**, sin herramientas de compilación en la imagen final.
- Compose aplica `read_only: true` (con `tmpfs` en `/tmp`), `security_opt: [no-new-privileges:true]`, `cap_drop: [ALL]` y límites de memoria.

## 3. Redes

| Red | Miembros | Motivo |
|---|---|---|
| `backend` (interna) | kafka, db, processor, fleet-api, agent, ingestion, init y verify | Datos y eventos nunca expuestos fuera de Docker salvo los puertos de depuración en `127.0.0.1` |
| `edge` | dashboard, ingestion, fleet-api, agent | Entrada desde la máquina anfitriona |

## 4. Volúmenes

| Volumen | Uso |
|---|---|
| `kafka-data` | Log de Kafka (persistente entre reinicios) |
| `db-data` | Datos de PostgreSQL |

`make down` conserva los volúmenes; `make clean` (con confirmación) los elimina.

## 5. Secretos

- `secrets/` (ignorado por git, creado con `make keys`) se monta **de solo lectura** y **por archivo**: cada servicio ve solo la clave que necesita.
- Variables sensibles desde `.env` (ignorado por git); `.env.example` documenta todas sin valores reales.
- La clave del LLM solo llega al contenedor `agent`.

## 6. Perfiles

| Perfil | Servicios extra | Uso |
|---|---|---|
| (por defecto) | Sistema completo | `make up` |
| `load` | `k6`, `verify-load` | `make load`, `make verify-load` |
| `debug` | `kafka-ui` | Inspeccionar tópicos y la DLQ |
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
