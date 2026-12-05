# Guía de desarrollo del backend

> Reglas de diseño y estilo para `services/backend`: modularidad, **inyección de dependencias como núcleo**, SOLID, idioma del código y buenas prácticas. Complementa la estructura en capas de [README.md §5](README.md#5-componentes-c4-nivel-3-estructura-interna-de-cada-servicio) y el modelo de [domain-design.md](domain-design.md). La decisión de inyección de dependencias está en [ADR-018](../02-adr/ADR-018-inyeccion-de-dependencias.md).
>
> Cada regla indica **cómo se verifica**: herramienta (`import-linter`, `ruff`, `mypy --strict`, `pytest`) o revisión del subagente `architecture-guardian`.

## 1. Modularidad

### 1.1 Módulos y fronteras

El backend es un proyecto con cuatro módulos independientes (`ingestion`, `processor`, `fleet_api`, `agent`) y un paquete técnico compartido (`fleet.shared`).

| Regla | Cómo se verifica |
|---|---|
| Un módulo nunca importa a otro módulo; solo comparten `fleet.shared` | `import-linter` (contrato `independence`) |
| `fleet.shared` solo contiene utilidades técnicas (config, logging, resiliencia, reloj, seguridad). **Nada de negocio** | Revisión |
| Cada módulo tiene las capas `domain` ← `application` ← (`infrastructure` \| `interfaces`) ← `bootstrap` | `import-linter` (contrato `layers`) |
| Los contextos se comunican por contratos (Kafka o API), nunca por tablas ni imports | `import-linter` + revisión |

### 1.2 Cohesión dentro de una capa

- **Un archivo por concepto**: un caso de uso por archivo en `application/use_cases/`, un adaptador por archivo en `infrastructure/`. Nada de `utils.py` ni `helpers.py` genéricos.
- **API pública explícita**: los paquetes exponen lo que se puede usar desde fuera en su `__init__.py`. Lo que empieza con `_` es privado del paquete.
- **Puertos junto a quien los necesita**: los puertos (`typing.Protocol`) se definen en `application/ports.py` del módulo que los consume, no en `fleet.shared`.
- **Tamaño**: un archivo de más de ~300 líneas o una clase con más de ~7 métodos públicos es una señal para dividirlo (revisión).

## 2. Inyección de dependencias (núcleo del diseño)

La inyección de dependencias (DI) es la forma de aplicar la **D** de SOLID en todo el backend: el código de negocio declara **qué** necesita (puertos) y `bootstrap.py` decide **con qué** se cumple (adaptadores).

### 2.1 Reglas

| # | Regla | Cómo se verifica |
|---|---|---|
| DI1 | **Inyección por constructor.** Toda dependencia de una clase llega como argumento de `__init__` (o como campo de una `dataclass`). Nada de *setters* ni de atributos asignados después | Revisión |
| DI2 | **Dependencias tipadas con puertos**, nunca con clases concretas. En `domain` y `application` solo aparecen `Protocol` y tipos del dominio | `import-linter` (`application` no importa `infrastructure`) + `mypy --strict` |
| DI3 | **Un solo *composition root* por módulo: `bootstrap.py`.** Es el único lugar donde se instancian adaptadores, *pools*, clientes, *breakers* y casos de uso | `import-linter` (solo `bootstrap` importa `infrastructure` e `interfaces` a la vez) + revisión |
| DI4 | **Sin *service locator* ni estado global.** Prohibido el singleton a nivel de módulo (`db = Database()`), los contenedores globales y llamar a `get_settings()` desde el dominio o la aplicación | Revisión |
| DI5 | **Configuración inyectada como valores.** `os.environ` se lee **una vez** en `fleet.shared.config`; `bootstrap` pasa valores tipados (por ejemplo, `StopDetectionRules`) a quien los necesite | Revisión (`grep os.environ` fuera de `fleet.shared.config`) |
| DI6 | **El tiempo, el azar y los IDs también se inyectan**: `Clock`, `IdGenerator`. Nunca `datetime.now()`, `uuid4()` ni `random` en `domain`/`application` | `ruff` DTZ + revisión |
| DI7 | **Ciclo de vida en `bootstrap`.** Los recursos con apertura y cierre (*pool* de asyncpg, productor Kafka, cliente httpx) se crean y cierran en el `lifespan` de FastAPI o en el `async with` del proceso; nunca dentro de un caso de uso | Revisión + prueba de arranque y apagado |
| DI8 | **FastAPI `Depends` solo en `interfaces`**, y solo para *tomar* lo que `bootstrap` ya construyó (`request.app.state`) o para autenticación. `Depends` nunca construye adaptadores | Revisión |
| DI9 | **Sin librería contenedora de DI.** La composición es manual y explícita (ADR-018) | Revisión de dependencias |
| DI10 | **≤ 5 dependencias por constructor.** Si hacen falta más, la clase tiene más de una responsabilidad | `ruff` PLR0913 |

### 2.2 Ejemplo de referencia

**Puerto y caso de uso (`application`):**

```python
# fleet/processor/application/ports.py
from typing import Protocol

from fleet.processor.domain.tracking import VehicleTracking
from fleet.processor.domain.values import VehicleId


class VehicleTrackingRepository(Protocol):
    async def get_many(self, ids: list[VehicleId]) -> dict[VehicleId, VehicleTracking]: ...
    async def save_many(self, trackings: list[VehicleTracking]) -> None: ...
```

```python
# fleet/processor/application/use_cases/process_telemetry_batch.py
from dataclasses import dataclass

from fleet.processor.application.ports import (
    Clock,
    DomainEventPublisher,
    TelemetryHistory,
    VehicleTrackingRepository,
    ZoneLocator,
)


@dataclass(frozen=True, slots=True)
class ProcessTelemetryBatch:
    """Orchestrates a telemetry batch. Business decisions live in the aggregate."""

    trackings: VehicleTrackingRepository
    history: TelemetryHistory
    zones: ZoneLocator
    publisher: DomainEventPublisher
    clock: Clock

    async def execute(self, batch: TelemetryBatch) -> BatchSummary: ...
```

**Composition root (`bootstrap.py`):** el único lugar que conoce las clases concretas.

```python
# fleet/processor/bootstrap.py
async def build_processor(settings: ProcessorSettings) -> AsyncIterator[ProcessorApp]:
    async with create_pool(settings.database) as pool, create_producer(settings.kafka) as producer:
        process_batch = ProcessTelemetryBatch(
            trackings=PostgresVehicleTrackingRepository(pool),
            history=TimescaleTelemetryHistory(pool),
            zones=PostgisZoneLocator(pool),
            publisher=KafkaDomainEventPublisher(producer, DomainEventMapper()),
            clock=SystemClock(),
        )
        yield ProcessorApp(consumer=TelemetryConsumer(process_batch, settings.kafka))
```

**Interfaz HTTP (`interfaces`):** `Depends` solo recupera lo que ya existe.

```python
# fleet/fleet_api/interfaces/http/dependencies.py
def get_find_stopped_vehicles(request: Request) -> FindStoppedVehicles:
    return request.app.state.use_cases.find_stopped_vehicles


# fleet/fleet_api/interfaces/http/vehicles.py
@router.get("/v1/vehicles/stopped")
async def list_stopped_vehicles(
    principal: Annotated[Principal, Depends(require_operator)],
    use_case: Annotated[FindStoppedVehicles, Depends(get_find_stopped_vehicles)],
) -> list[StoppedVehicleResponse]:
    views = await use_case.execute(principal)
    return [StoppedVehicleResponse.from_view(view) for view in views]
```

**Prueba:** se construye el caso de uso con *fakes*, sin `bootstrap` ni infraestructura.

```python
async def test_late_point_does_not_change_state() -> None:
    trackings = InMemoryVehicleTrackingRepository([moving_vehicle(last_seen_at=T0)])
    use_case = ProcessTelemetryBatch(
        trackings=trackings,
        history=InMemoryTelemetryHistory(),
        zones=FixedZoneLocator(zone=None),
        publisher=RecordingEventPublisher(),
        clock=FixedClock(T0),
    )

    await use_case.execute(batch_with_point(recorded_at=T0 - ONE_MINUTE))

    assert (await trackings.get(VEHICLE_ID)).last_seen_at == T0
```

### 2.3 Antipatrones de DI (hallazgos de revisión)

| Antipatrón | Señal | Corrección |
|---|---|---|
| Instanciación oculta | `self.repo = PostgresRepo(...)` dentro de un caso de uso | Recibir el puerto por constructor |
| *Service locator* | `container.get(Repo)` o `app.state` leído desde `application` | Inyectar la dependencia concreta en `bootstrap` |
| Singleton de módulo | `producer = AIOKafkaProducer(...)` a nivel de archivo | Crear en `bootstrap` dentro del ciclo de vida |
| Configuración global | `os.getenv("STOP_RADIUS_M")` en el dominio | Value object de configuración inyectado |
| Tiempo implícito | `datetime.now(UTC)` en el agregado | Recibir `now` o un `Clock` |
| Dependencia concreta en la firma | `def __init__(self, repo: PostgresVehicleRepository)` | Tipar con el `Protocol` |
| `Depends` que construye | `Depends(lambda: Repo(create_pool()))` | `Depends` solo lee `app.state` |

## 3. SOLID aplicado al código

Las decisiones de diseño SOLID por contexto están en [domain-design.md §5](domain-design.md#5-solid-aplicado-con-ejemplos-del-diseño). Aquí, cómo se traducen al código del día a día:

| Principio | Regla en el código | Mal | Bien | Cómo se verifica |
|---|---|---|---|---|
| **S** | Una clase o función, una razón de cambio. Un caso de uso por intención | `FleetService.process_and_query_and_alert()` | `ProcessTelemetryBatch`, `FindStoppedVehicles` | `ruff` C901 (≤ 10), PLR0913 (≤ 5) + revisión |
| **O** | Extender agregando, no modificando. Variantes como estrategias inyectadas | `if alert_type == "x": … elif …` en el agregado | Una nueva `AlertPolicy` registrada en `bootstrap` | Una alerta nueva no modifica `VehicleTracking.apply()` |
| **L** | Todo adaptador o *fake* cumple el contrato del puerto sin sorpresas: mismas excepciones de dominio, sin `NotImplementedError` | El *fake* devuelve `None` donde el real lanza `VehicleNotFound` | Pruebas de contrato que corren contra el *fake* y contra el adaptador real | `pytest` (pruebas de contrato) |
| **I** | Puertos pequeños (≤ 3 métodos), definidos por el consumidor | `Repository` genérico con 12 métodos | `ZoneLocator.locate_many()` | Revisión |
| **D** | Depender de abstracciones inyectadas (sección 2) | `import asyncpg` en `application` | `Protocol` + adaptador en `infrastructure` | `import-linter` + `mypy --strict` |

## 4. Idioma del código: inglés

**Todo lo que forma parte del código o lo produce el código está en inglés.** La documentación de `docs/` sigue en español ([docs/README.md](../README.md#convenciones)).

| Elemento | Idioma | Ejemplo |
|---|---|---|
| Identificadores (módulos, clases, funciones, variables, constantes) | Inglés, con los términos del [glosario](../01-problem/glossary.md) | `ProcessTelemetryBatch`, `recorded_at` |
| Comentarios y docstrings | Inglés | `"""Ignores points older than last_seen_at (invariant I1)."""` |
| Mensajes de log | Inglés, en forma de evento estructurado | `logger.info("batch_processed", accepted=480, rejected=20)` |
| Mensajes de excepción y errores de la API | Inglés | `VehicleNotFound("vehicle not found")`, `{"error": "invalid_batch"}` |
| Nombres de pruebas | Inglés, describiendo el comportamiento | `test_late_point_does_not_change_state` |
| Tablas, columnas, tópicos, endpoints, variables de entorno | Inglés (ya establecido) | `fleet.vehicle_state`, `alerts.v1` |
| Mensajes de commit | Inglés, en imperativo | `Add stop detection hysteresis` |
| Documentación (`docs/`, ADRs, `CLAUDE.md`) | Español | — |

Excepción: los *prompts* del agente dirigidos al operador pueden estar en español si el producto lo exige; se guardan como recursos de texto, no como literales dispersos en el código.

## 5. Buenas prácticas

### 5.1 Tipos y modelos
- `mypy --strict` sin `Any` implícito ni `# type: ignore` sin justificación en la misma línea.
- `domain` y `application`: `@dataclass(frozen=True, slots=True)` para value objects y comandos; agregados con métodos que protegen las invariantes.
- Value objects en lugar de primitivos (`GeoPoint`, `EventTime`, `VehicleId`), según [domain-design.md](domain-design.md).
- Pydantic solo en `interfaces` (contratos HTTP y Kafka) y en la configuración; los *mappers* traducen hacia el dominio.

### 5.2 Funciones y clases
- Funciones cortas, con un solo nivel de abstracción. Retorno temprano en lugar de `if` anidados.
- Funciones puras en el dominio: sin I/O, sin reloj, sin azar.
- Composición antes que herencia. La herencia solo se usa en jerarquías de errores y en `Protocol`.
- Nada de argumentos booleanos que cambian el comportamiento (`process(batch, True)`): dos funciones o un `Enum`.

### 5.3 Errores
- Excepciones de dominio tipadas (`DomainError` → `LatePoint`, `VehicleNotFound`), definidas en `domain`.
- `interfaces` traduce los errores de dominio a HTTP o DLQ; `domain` y `application` no conocen códigos HTTP.
- Prohibido `except Exception: pass` o tragarse errores sin log (`ruff` S110, incluida en `S`).

### 5.4 Async y recursos
- Nada bloqueante en código async (`ruff` ASYNC). Toda llamada de red lleva timeout explícito.
- Los recursos se abren y cierran con `async with` en `bootstrap` (DI7).

### 5.5 Pruebas
- Test primero. Las pruebas unitarias construyen el objeto bajo prueba **a mano, con fakes inyectados** (sección 2.2): si una prueba necesita `bootstrap`, parchear módulos (`monkeypatch` de imports) o un mock de una clase concreta, el diseño de DI está mal.
- Un *fake* por puerto en `tests/fakes/`, reutilizable y cubierto por las pruebas de contrato del puerto.
- `bootstrap` se prueba con una prueba de humo de integración: arranca, responde `/health` y cierra recursos.

## 6. Lista de verificación para revisión

- [ ] Ningún módulo importa a otro; `fleet.shared` sin lógica de negocio.
- [ ] Ninguna clase concreta de `infrastructure` se instancia fuera de `bootstrap.py`.
- [ ] Constructores tipados con `Protocol`, ≤ 5 dependencias.
- [ ] Sin singletons de módulo, *service locator*, `os.environ`, `datetime.now()` ni `uuid4()` fuera de su lugar.
- [ ] `Depends` solo recupera objetos ya construidos o autentica.
- [ ] Puertos de ≤ 3 métodos; un caso de uso por intención; sin `if` de negocio en casos de uso.
- [ ] Identificadores, comentarios, docstrings, logs, errores y nombres de prueba en inglés y alineados con el glosario.
- [ ] Pruebas unitarias con fakes inyectados, sin parches de módulos.
- [ ] `make check` en verde.
