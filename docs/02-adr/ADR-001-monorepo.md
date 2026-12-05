# ADR-001: Usar un monorepo

- **Estado:** Aceptado
- **Fecha:** 2026-12-05
- **Relacionado con:** ADR-012 (contratos compartidos)

## Contexto

El MVP tiene 5 servicios en Python, un dashboard en React + TypeScript, una app en Flutter, contratos compartidos (esquemas de eventos) y herramientas (simulador de flota, pruebas de carga).

Un cambio en el esquema de un evento afecta a la vez al productor, a los consumidores, al dashboard y al móvil. Además, el desarrollo se hace con agentes de IA, que solo "ven" lo que está en el repositorio abierto.

## Opciones consideradas

| Opción | A favor | En contra |
|---|---|---|
| **Monorepo** | Un solo contexto para la IA y los revisores. Cambios atómicos (un PR cambia esquema, productor y consumidores). Una sola CI y un solo `AGENTS.md` raíz | La CI debe filtrar por rutas. Riesgo de acoplamiento entre servicios si no se controla |
| Un repositorio por componente | Despliegue y permisos independientes | Contratos duplicados o publicados como paquetes. La IA pierde el contexto cruzado. Cambios coordinados en varios PRs. Demasiada sobrecarga para un MVP |

## Decisión

**Monorepo.**

## Reglas para que funcione (se verifican, no se confía)

1. **Un servicio nunca importa código de otro servicio.** Solo comparten `contracts/` y `fleet.shared` (utilidades técnicas). Se verifica con `import-linter`.
2. Cada componente se construye, prueba y despliega **por separado** (su propio `Dockerfile` y su propio job de CI).
3. **CI con filtros por ruta:** un cambio en `apps/mobile/**` no ejecuta las pruebas del backend, y viceversa. Un cambio en `contracts/**` ejecuta todo.
4. **Comandos unificados** en un `Makefile` raíz: `make up`, `make lint`, `make test`, `make test-integration`.
5. Herramientas por ecosistema:
   - Python: `uv`, un solo proyecto en `services/backend` con cuatro módulos (ADR-002).
   - Dashboard: `pnpm`.
   - Móvil: Flutter con su propio `pubspec.yaml` dentro de `apps/mobile`.

## Consecuencias

- ✅ La IA puede razonar sobre un cambio de punta a punta (evento → consumidor → UI).
- ✅ Los contratos tienen una única fuente de verdad.
- ⚠️ El acoplamiento entre servicios es fácil de introducir por accidente: lo evitan la regla 1 y `import-linter`.
- ⚠️ La CI es algo más compleja (filtros por ruta).
- ↩️ **Plan de salida:** cualquier servicio puede extraerse a su propio repositorio, porque solo depende de `packages/`, que puede publicarse como paquete.
