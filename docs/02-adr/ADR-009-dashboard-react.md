# ADR-009: Dashboard en React + TypeScript

- **Estado:** Aceptado
- **Fecha:** 2026-12-05
- **Relacionado con:** ADR-006 (SSE), ADR-017 (seguridad)

## Contexto

Se necesita una SPA con mapa en vivo, lista de alertas y chat con streaming, construida rápido y con tipado estricto.

## Decisión

| Pieza | Elección | Motivo |
|---|---|---|
| Framework | React + TypeScript (`strict`), Vite | Elección del equipo; ecosistema y velocidad de desarrollo |
| Mapa | MapLibre GL JS | Open source, renderizado WebGL (miles de marcadores como capa GeoJSON, no como elementos del DOM) |
| Teselas del mapa | OpenStreetMap con atribución para la demo local | Sin clave ni costo. En producción, un proveedor de teselas con acuerdo de uso (la política de OSM no permite uso intensivo) |
| Datos REST | TanStack Query | Caché, reintentos y estados de carga |
| Estado en vivo | Zustand | Store simple para las actualizaciones SSE |
| Tipos de la API | Generados desde OpenAPI | Evita la deriva entre frontend y backend |
| Pruebas | Vitest + Testing Library; ESLint (`react/no-danger` en error) | Calidad y seguridad (ADR-017) |
| Servido en local | nginx: archivos estáticos + proxy inverso de `/v1/*` hacia `fleet-api` y `agent` | **Mismo origen**, igual que el ALB en la nube: sin CORS, cookies `SameSite=Strict` y cabeceras de seguridad (CSP) en un solo lugar |

## Consecuencias

- ✅ El mismo origen elimina toda una clase de errores de CORS y de cookies.
- ✅ El mapa escala a miles de vehículos con capas GeoJSON.
- ⚠️ Las teselas de OSM solo son aptas para la demo.
