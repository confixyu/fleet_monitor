# Enunciado del reto

> ⚠️ Pega aquí el enunciado **completo y literal**. Este archivo se armó con los fragmentos compartidos en la planeación; si el original tiene más secciones, reemplázalo.

Desarrollar un MVP de monitoreo de flota, integrando un pipeline de telemetría de alta concurrencia, capacidades de IA y una aplicación móvil para la captura de datos en campo.

## Backend
- **Stream de datos:** implementar un flujo de ingesta asíncrona usando un bus de eventos.
- **Persistencia especializada:** diseñar y justificar la capa de almacenamiento pensando en miles de dispositivos (por ejemplo, bases de datos de series de tiempo como TimescaleDB).
- **Resiliencia:** implementar circuit breakers en la comunicación entre microservicios.

## Desarrollo agéntico
- **Agente operativo:** implementar un agente (LangChain, Semantic Kernel, etc.) integrado en el backend que consuma el estado actual de los vehículos y responda consultas en lenguaje natural (por ejemplo, "¿Qué vehículos llevan detenidos más de 20 minutos en zonas críticas?").

## Frontend
- **Dashboard reactivo:** SPA que consuma los datos procesados mediante WebSockets o SSE. Mostrar mapa, alertas en tiempo real y chat con la IA.

## Ecosistema móvil (app del conductor)
- **Offline-first:** app móvil (React Native u otro) que envíe coordenadas. Debe persistir localmente (SQLite, WatermelonDB) si se pierde la red y sincronizar en bloque al reconectar.
- **CI/CD móvil:** incluir archivos de automatización de despliegue (Fastlane, GitHub Actions).

## Infraestructura, caos y testing
- **Caos y carga:** script (k6, JMeter) para simular cientos de vehículos, inyectando 10 % de peticiones duplicadas y 5 % de errores.
- **Cloud & Docker:** proveer scripts de IaC (Terraform, AWS CDK) y ejecución local orquestada vía Docker Compose.

## Propósito de la evaluación
Evaluar la capacidad como arquitecto y senior developer para **orquestar la IA**, guiarla hacia los más altos estándares internacionales (**Clean Architecture, DDD, SOLID**) y entregar un ecosistema complejo, resiliente y de alta calidad en una fracción del tiempo tradicional.

## Entregables de documentación
- **README.md:** instrucciones de ejecución e IaC.
- **Auditoría de IA (fundamental), incluida en el README:** al menos dos decisiones arquitectónicas o de código donde el IDE agéntico sugirió un enfoque deficiente, inseguro o no escalable, y cómo se aplicó criterio para forzar a la IA a refactorizar hacia un estándar internacional.

## Criterios de evaluación
- **Arquitectura agéntica:** capacidad de auditar y refactorizar el código generado por la IA para cumplir con estándares de Clean Architecture y resiliencia.
- **Manejo de datos:** uso correcto de eventos (Kafka) y justificación de la base de datos para alta frecuencia.
- **Mobile & Edge:** estrategia offline-first sólida y automatización de despliegues (CI/CD).

**Plazo:** 12 horas.
