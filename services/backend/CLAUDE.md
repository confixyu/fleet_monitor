# Backend (Python): reglas específicas

## Herramientas
- `uv` para dependencias y ejecución (`uv run ...`). Nunca `pip install` suelto.
- `ruff` (formato + lint), `mypy --strict`, `pytest`, `import-linter`.
- Marcadores de pytest: `unit` (sin I/O, rápidas) e `integration` (testcontainers con Kafka y TimescaleDB reales).

## Estructura de cada módulo
```
src/fleet/<modulo>/
  domain/          # dataclasses inmutables, reglas puras
  application/     # casos de uso + puertos (typing.Protocol)
  infrastructure/  # adaptadores (asyncpg, cliente Kafka, httpx, circuit breakers)
  interfaces/      # FastAPI routers / consumidores Kafka; schemas Pydantic SOLO aquí
  bootstrap.py     # composition root
src/fleet/shared/  # solo utilidades técnicas: config, logging, breaker, reloj
```

## Guía obligatoria
Lee `docs/03-architecture/backend-guidelines.md` antes de escribir código del backend. Resumen de lo no negociable:

### Inyección de dependencias (núcleo del diseño, ADR-018)
- Inyección **por constructor**, tipada con puertos (`Protocol`), nunca con clases concretas.
- `bootstrap.py` es el **único** lugar que instancia adaptadores, clientes, pools, breakers y casos de uso, y gestiona su ciclo de vida (`lifespan` / `async with`).
- Prohibido: singletons de módulo, *service locator*, contenedores globales, `os.environ` fuera de `fleet.shared.config`, y `datetime.now()`/`uuid4()`/`random` en `domain`/`application` (se inyectan `Clock` e `IdGenerator`).
- `Depends` de FastAPI solo en `interfaces`, para autenticar o para recuperar lo que `bootstrap` ya construyó (`request.app.state`). Nunca construye adaptadores.
- Sin librería contenedora de DI. ≤ 5 dependencias por constructor (PLR0913).

### Modularidad y SOLID
- Un caso de uso por archivo y por intención; un adaptador por archivo; nada de `utils.py` genéricos.
- Puertos pequeños (≤ 3 métodos), definidos en `application/ports.py` del módulo que los usa.
- Variantes como estrategias inyectadas (nueva política = nueva clase registrada en `bootstrap`), no como `if/elif` sobre tipos.
- Composición antes que herencia; funciones puras en el dominio; errores de dominio tipados que `interfaces` traduce a HTTP o DLQ.

### Idioma del código: inglés
- Identificadores, comentarios, docstrings, mensajes de log, mensajes de excepción y de error de la API, nombres de pruebas y mensajes de commit: **en inglés**, con los términos del glosario.
- La documentación (`docs/`, ADRs, `CLAUDE.md`) sigue en español.

## Reglas
- Pydantic solo en `interfaces` (contratos HTTP y eventos) y en la configuración. `domain`/`application` usan dataclasses.
- Inyecta un `Clock` (puerto) en vez de llamar `datetime.now()` en el dominio: las pruebas de detenciones y datos tardíos dependen de controlar el tiempo.
- En pruebas, usa **fakes** de los puertos (implementaciones en memoria, en `tests/fakes/`), no mocks que verifican llamadas internas. Las pruebas unitarias construyen el objeto a mano con los fakes inyectados: si necesitan `bootstrap` o `monkeypatch` de imports, el diseño de DI está mal.
- Toda prueba de un consumidor incluye: mensaje duplicado, mensaje fuera de orden y mensaje inválido (→ DLQ).
- Autenticación y autorización como dependencias de FastAPI en `interfaces`; los casos de uso reciben un `Principal` ya verificado (nunca leen cabeceras ni cookies).
- Activa en `pyproject.toml` las reglas de ruff `S` (seguridad), `C90` (complejidad ≤ 10), `PLR0913` (≤ 5 argumentos), `B`, `UP`, `SIM`, `DTZ` (fechas sin zona horaria) y `ASYNC` (bloqueos en código async).
- Límite de tamaño del cuerpo en un middleware propio que cuenta bytes **mientras lee** (y tras descomprimir gzip); no confiar en `Content-Length`.
- Manejador global de excepciones: respuesta genérica con `request_id`; el detalle solo va al log.
- Logs estructurados (JSON) con `vehicle_id` y `event_id` cuando aplique. Nunca registrar claves ni el payload completo del LLM.
