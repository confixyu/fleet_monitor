# Dashboard (React + TypeScript): reglas específicas

## Herramientas
- `pnpm`, Vite, TypeScript con `strict: true`, ESLint + Prettier, Vitest + Testing Library.

## Estructura
```
src/
  api/        # cliente HTTP y tipos generados desde OpenAPI (no escribir tipos a mano si se pueden generar)
  realtime/   # hook SSE: reconexión automática, Last-Event-ID, estado de conexión visible
  features/
    map/      # MapLibre GL: vehículos por estado
    alerts/   # lista de alertas en tiempo real
    chat/     # chat con el agente (respuesta en streaming, muestra herramientas usadas)
  store/      # Zustand: estado vivo de vehículos y alertas
```

## Reglas
- **Seguridad:** sin tokens en `localStorage`/`sessionStorage` (la sesión es una cookie `HttpOnly`). Prohibido `dangerouslySetInnerHTML` (regla de ESLint `react/no-danger` en error). Las respuestas del agente se renderizan como texto o markdown **sin HTML crudo**. `fetch` con `credentials: "include"` solo hacia el origen de la API. Nada de secretos en variables `VITE_*` (terminan en el bundle público).
- Prohibido `any`. Prohibido `// @ts-ignore` sin comentario que lo justifique.
- Componentes sin lógica de negocio: la transformación de eventos vive en `realtime/` y `store/`.
- TanStack Query para REST; el estado en vivo (SSE) va al store, no a Query.
- Toda conexión SSE debe mostrar en la UI si está conectada, reconectando o caída.
- Si el agente no está disponible (breaker abierto), el chat muestra el mensaje degradado y el resto del dashboard sigue funcionando.
