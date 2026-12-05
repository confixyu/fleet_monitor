# Runbook de demostración

> Guion para ejecutar y demostrar el MVP de punta a punta en unos 10 minutos, más la sección de verificación de carga y caos.

## 1. Preparación (una vez)

```bash
cp .env.example .env
#   - ANTHROPIC_API_KEY=...
#   - SEED_OPERATOR_PASSWORD=<contraseña larga>
#   - STOP_ALERT_MINUTES=2       (modo demo: alertas a los 2 minutos)
make keys                        # claves Ed25519 en secrets/ (dispositivos y sesiones)
make up                          # espera a que todos los servicios estén "healthy"
make ps
```

Para la app móvil (opcional): `make device-token DEVICE=<id-semilla> VEHICLE=<id-semilla>` y configurar el token en el flavor `dev`. URL de ingesta según [local-environment.md §7](../03-architecture/local-environment.md#7-conectar-la-app-móvil).

## 2. Guion de demo (10 min)

| # | Acción | Qué se muestra | Requisitos |
|---|---|---|---|
| 1 | Abrir `http://localhost:8080` e iniciar sesión | Login con cookie segura; mapa con la flota semilla | RF-20, RF-21 |
| 2 | `make load` (en otra terminal) | Cientos de vehículos moviéndose por Bogotá en vivo | RF-50, RNF-02 |
| 3 | Esperar la alerta (modo demo: 2 min) | Alerta de detención prolongada en zona crítica, en tiempo real | RF-08, RF-22 |
| 4 | Preguntar en el chat: "¿Qué vehículos llevan detenidos más de 20 minutos en zonas críticas?" | Respuesta con las placas correctas; se ve la herramienta usada | RF-31, RF-32 |
| 5 | App móvil: activar modo avión 1–2 min | El contador de pendientes sube | RF-41, RF-43 |
| 6 | Desactivar modo avión | Sync en bloque; contador a 0; el vehículo se actualiza en el mapa sin alertas falsas | RF-42, H2 |
| 7 | `docker compose -f infra/docker-compose.yml stop fleet-api` y preguntar al agente | "Datos no disponibles" (breaker), sin inventar | RF-33 |
| 8 | Volver a levantar `fleet-api` | El SSE reconecta solo con un snapshot nuevo; el breaker se cierra | ADR-006, ADR-013 |
| 9 | Al terminar k6: `make verify-load` | **Cero pérdidas y cero duplicados**, con 10 % duplicados y 5 % errores inyectados | RF-51, RNF-04 |
| 10 | Mostrar `docs/ai-audit/LOG.md` y un `/review` | Cómo se auditó y corrigió el código generado por IA | Criterio agéntico |

## 3. Carga y caos (evidencia)

```bash
make load                        # resumen de k6 con umbrales (falla si no se cumplen)
make verify-load                 # verificación de corrección en la base de datos
./tools/chaos/run.sh             # Should: carga + fallas inyectadas + verificación
```

Guardar en `docs/09-operations/results/`: el resumen de k6, la salida de `verify-load` y, si se ejecutó, la del script de caos, con fecha y configuración (VUs, duración).

## 4. Problemas frecuentes

| Síntoma | Causa probable | Solución |
|---|---|---|
| Un servicio no pasa a `healthy` | Falta `.env` o `secrets/` | `cp .env.example .env`, `make keys`, `make up` |
| El login devuelve `401` siempre | `SEED_OPERATOR_PASSWORD` vacío al migrar | Completar `.env` y recrear `db-migrate` |
| El mapa no se actualiza | Procesador detenido o con lag | `make logs` (servicio `processor`); perfil `debug` para ver tópicos |
| El chat responde "asistente no disponible" | Clave del LLM inválida o breaker abierto | Revisar `ANTHROPIC_API_KEY`; esperar 30 s |
| El móvil no conecta | URL o cleartext del flavor `dev` | Ver [local-environment.md §7](../03-architecture/local-environment.md#7-conectar-la-app-móvil) |
| La cookie no se guarda en Safari | `Secure` en `http://localhost` | Usar Chrome o Firefox, o `COOKIE_SECURE=false` solo en local |

## 5. Apagado

```bash
make down          # conserva datos
make clean         # elimina volúmenes (pide confirmación)
```
