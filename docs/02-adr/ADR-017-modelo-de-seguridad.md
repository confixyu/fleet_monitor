# ADR-017: Modelo de seguridad (transporte, autenticación, autorización y límites)

- **Estado:** Aceptado
- **Fecha:** 2026-12-05
- **Relacionado con:** ADR-004 (roles por esquema), ADR-008 (LLM), ADR-015 (nube), `docs/04-security/SECURITY.md` (modelo de amenazas y controles)

## Contexto

El sistema maneja **ubicaciones de conductores (datos personales)**, recibe datos de miles de dispositivos que podrían ser suplantados, expone un agente de IA que consume un servicio de pago y debe funcionar con dispositivos que pasan horas sin red. La seguridad no es un componente aparte: se integra en cada componente y se verifica con pruebas y escáneres.

## Decisiones

### 1. Transporte

| Tramo | Local (MVP) | Nube (Terraform) |
|---|---|---|
| Clientes → backend | HTTP solo en loopback / red de desarrollo | HTTPS, TLS 1.2+ (política TLS 1.3 en el ALB), HSTS |
| App móvil → ingesta | HTTP permitido **solo en el flavor `dev`** y solo hacia el host de desarrollo | Solo HTTPS (cleartext bloqueado por la plataforma) |
| Servicios → Kafka | `PLAINTEXT` dentro de la red de Docker, sin exponer a la máquina anfitriona | `SASL_SSL` + IAM (MSK) |
| Servicios → PostgreSQL | Red de Docker | TLS con `sslmode=verify-full` |
| Dashboard ← SSE | Mismo origen que la API | HTTPS |

### 2. Autenticación de dispositivos: JWT por dispositivo firmado con Ed25519

- Cada dispositivo recibe un token al aprovisionarse: `sub=device_id`, `vid=vehicle_id`, `aud=fleet-ingestion`, `iss=fleet-monitor`, `exp` = 30 días (sobrevive a la ventana offline).
- **La clave privada de dispositivos solo existe en el script de aprovisionamiento** (`make keys`, `make device-token`). Los servicios tienen solo la clave pública: pueden verificar, no emitir.
- Las sesiones de operador usan **otro par de claves**: solo `fleet-api` tiene la privada (emite sesiones); `agent` tiene la pública. Comprometer el par de sesiones no permite emitir tokens de dispositivo, ni al revés.
- Verificación sin estado (sin consultar la base de datos en el camino crítico, coherente con ADR-016).
- **Allowlist de algoritmos (`EdDSA`)**, validación obligatoria de `exp`, `aud` e `iss`. Se rechaza `alg=none` y cualquier otro algoritmo (evita la confusión de algoritmos).
- **El `vehicle_id` sale del token, nunca del cuerpo.** El contrato del lote ni siquiera tiene ese campo, y cualquier campo extra se rechaza con `422` (`additionalProperties: false`). Así un dispositivo no puede escribir por otro vehículo (OWASP API1, BOLA).
- En el móvil, el token se guarda en almacenamiento seguro (Keychain / Keystore).
- Revocación: lista de `device_id` revocados por configuración (Should).

### 3. Autenticación de operadores: sesión en cookie

- `POST /v1/auth/login` en `fleet-api` con operadores semilla; contraseñas con **Argon2id**.
- Emite un JWT (Ed25519, `aud=fleet-dashboard`, 8 h) en una cookie **`HttpOnly`, `Secure`, `SameSite=Strict`**.
- **Por qué cookie y no `Authorization`:** `EventSource` (SSE) no permite cabeceras personalizadas, y poner el token en la URL lo deja en logs e historial. La cookie viaja sola, y JavaScript no puede leerla (mitiga el robo de sesión por XSS).
- CSRF: `SameSite=Strict` + verificación de `Origin` en peticiones que cambian estado (login, chat).
- `fleet-api` y `agent` verifican la misma cookie (las cookies no distinguen puertos en `localhost`; en la nube, mismo dominio detrás del ALB).

### 4. Autorización

| Rol | Puede |
|---|---|
| `device` | Escribir telemetría **solo de su vehículo** |
| `operator` | Leer la flota, recibir eventos SSE, usar el chat |

Se aplica en la capa `interfaces` (dependencias de FastAPI); los casos de uso reciben el `Principal` ya verificado. Todo endpoint exige autenticación salvo `/health` y `/v1/auth/login`.

### 5. Límites de consumo (OWASP API4 y LLM10)

| Límite | Valor | Por qué |
|---|---|---|
| Cuerpo de petición | 1 MB, también tras descomprimir gzip | Agotamiento de memoria, bombas gzip |
| Lote | Máximo 500 puntos | Coherente con el móvil |
| Tasa de ingesta | Por dispositivo (cubeta de tokens) | Dispositivo comprometido o defectuoso |
| Tasa de login | Por IP, 5/min | Fuerza bruta |
| Tasa del chat | Por operador, 10 preguntas/min | Costo del LLM (*denial of wallet*) |
| Agente | Máx. 6 pasos, 30 s, tokens de salida por configuración | Consumo sin límite |
| Base de datos | `statement_timeout` por rol | Consultas costosas que tumban la base |

En el MVP los contadores viven en memoria (una instancia por servicio). En la nube se complementan con reglas de tasa del WAF.

## Consecuencias

- ✅ Un dispositivo robado solo puede escribir por su propio vehículo, y su token se revoca sin tocar los demás.
- ✅ Sin clave privada en los servicios: comprometer un servicio no permite emitir tokens.
- ✅ SSE autenticado sin exponer tokens en URLs.
- ⚠️ Tokens de dispositivo de 30 días: el riesgo se compensa con la revocación y el alcance mínimo del token.
- ⚠️ Límites en memoria: no se comparten entre instancias (aceptable en local; en la nube, WAF).
- 📦 Dependencias nuevas a aprobar: una librería JWT con soporte EdDSA y una librería Argon2 para el backend; almacenamiento seguro en Flutter.
