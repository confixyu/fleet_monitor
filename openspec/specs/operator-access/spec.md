# operator-access Specification

## Purpose

Permitir que solo los operadores autenticados accedan a los datos de la flota, con una sesión que el navegador guarda de forma segura y que el código de la página no puede leer.

## Requirements

### Requirement: Inicio de sesión
`POST /v1/auth/login` con `email` y `password` SHALL verificar la contraseña con Argon2id y, si es correcta, responder `204` con una cookie `session` `HttpOnly`, `Secure`, `SameSite=Strict` y `Path=/`, que contiene un JWT `EdDSA` con `aud=fleet-dashboard`, `iss` y `exp` (8 h). Si falla MUST responder `401` con un mensaje genérico que no revela si el correo existe (RF-20, control B8).

#### Scenario: Credenciales correctas
- **WHEN** el operador semilla envía su correo y su contraseña
- **THEN** la respuesta es `204` y trae la cookie de sesión con los atributos `HttpOnly`, `Secure` y `SameSite=Strict`

#### Scenario: Abuso con correo inexistente o contraseña errónea
- **WHEN** se envía un correo que no existe o una contraseña equivocada
- **THEN** ambas respuestas son `401` con el mismo cuerpo

#### Scenario: Abuso por fuerza bruta
- **WHEN** desde la misma IP se hacen 6 intentos de login en un minuto
- **THEN** el sexto responde `429`

### Requirement: Contraseñas con Argon2id
Las contraseñas de los operadores SHALL guardarse solo como hash Argon2id. MUST NOT guardarse ni registrarse en claro (control B8).

#### Scenario: Hash no reversible
- **WHEN** se carga el operador semilla
- **THEN** `auth.operators` guarda un hash que empieza por `$argon2id$` y la contraseña no aparece en la base de datos ni en los logs

### Requirement: Sesión obligatoria
Todo endpoint de `fleet-api`, salvo `/health` y `POST /v1/auth/login`, SHALL exigir una cookie de sesión válida; si falta, está vencida, tiene otra audiencia o está mal firmada MUST responder `401`. El token de un dispositivo (`aud=fleet-ingestion`) MUST NOT servir como sesión (control B1).

#### Scenario: Abuso con token de dispositivo
- **WHEN** se usa como cookie de sesión un token de dispositivo válido
- **THEN** la respuesta es `401`

#### Scenario: Sesión cerrada
- **WHEN** el operador llama a `POST /v1/auth/logout`
- **THEN** la respuesta es `204` y la cookie queda borrada

### Requirement: Origen permitido
Las peticiones que cambian estado (login y logout) SHALL rechazarse con `403` si el `Origin` no es exactamente el del dashboard. La API MUST NOT enviar cabeceras CORS para otros orígenes (control B7).

#### Scenario: Abuso desde otro origen
- **WHEN** se envía un login con `Origin: https://evil.example`
- **THEN** la respuesta es `403` y no hay cabeceras `Access-Control-Allow-*`
