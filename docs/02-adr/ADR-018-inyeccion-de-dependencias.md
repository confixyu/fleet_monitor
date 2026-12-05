# ADR-018: Inyección de dependencias manual con composition root

- **Estado:** Aceptado
- **Fecha:** 2026-12-05
- **Relacionado con:** ADR-002 (Python + FastAPI), ADR-007 (LangGraph aislado), ADR-008 (LLM por configuración), ADR-013 (circuit breaker)

## Contexto

El backend aplica Clean Architecture con puertos (`typing.Protocol`) en `application` y adaptadores en `infrastructure`. Para que esa separación funcione en la práctica, hace falta una regla única para conectar las piezas: si cada clase crea sus propias dependencias, el dominio acaba acoplado a asyncpg, Kafka o el SDK del LLM, y las pruebas necesitan parches y mocks.

El código lo genera en gran parte la IA, que tiende a instanciar clientes dentro de las funciones, a usar singletons de módulo y a leer `os.environ` en cualquier parte. La regla tiene que ser simple de auditar.

## Opciones consideradas

| Opción | A favor | En contra |
|---|---|---|
| **DI manual por constructor + composition root (`bootstrap.py`)** | Explícita, sin magia, tipada por `mypy`, sin dependencias nuevas, fácil de auditar | Algo de código de conexión repetido en cada `bootstrap.py` |
| Librería contenedora (`dependency-injector`, `punq`, `lagom`) | Menos código de conexión, scopes declarativos | Dependencia nueva; resolución implícita que la IA usa mal (*service locator*); peor trazabilidad en revisión |
| `Depends` de FastAPI como contenedor | Ya disponible | Solo existe en HTTP (no en el consumidor Kafka ni en el *sweeper*); acopla la aplicación a FastAPI |

## Decisión

**Inyección de dependencias manual por constructor, con un solo composition root por módulo (`bootstrap.py`).**

- Las clases de `domain` y `application` reciben sus dependencias por constructor, tipadas con puertos.
- `bootstrap.py` es el único lugar que instancia adaptadores, gestiona su ciclo de vida (`lifespan` / `async with`) y construye los casos de uso.
- `Depends` de FastAPI se usa solo en `interfaces`, para recuperar lo que `bootstrap` ya construyó y para autenticación.
- Sin librería contenedora. Cambiar esta decisión requiere un ADR nuevo.

Reglas detalladas (DI1–DI10) y ejemplos: [backend-guidelines.md §2](../03-architecture/backend-guidelines.md#2-inyección-de-dependencias-núcleo-del-diseño).

## Consecuencias

- ✅ Las pruebas unitarias construyen los casos de uso con *fakes*, sin parches ni infraestructura.
- ✅ Cambiar un adaptador (por ejemplo, el proveedor LLM o el broker) solo toca `infrastructure` y `bootstrap.py`.
- ✅ `import-linter` y la revisión pueden verificar la regla: cualquier instancia de `infrastructure` fuera de `bootstrap.py` es un hallazgo.
- ⚠️ `bootstrap.py` crece con el número de casos de uso; si supera ~200 líneas, se divide en funciones `build_*` por área, dentro del mismo módulo.
- 📝 Regla en `CLAUDE.md` y `services/backend/CLAUDE.md`.
