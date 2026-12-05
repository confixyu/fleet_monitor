# mobile-delivery-pipeline Specification

## Purpose

Automatizar la verificación de la app en cada cambio y la compilación del release firmado, sin secretos en el repositorio.

## Requirements

### Requirement: CI en cada pull request
El workflow `mobile-ci` SHALL ejecutarse en cada PR que toque `apps/mobile/**` o `contracts/**` y fallar si hay archivos sin formatear, avisos de `flutter analyze`, pruebas fallidas o si no compila el APK `dev`. MUST tener `permissions: contents: read` y acciones fijadas por SHA (RF-55, control S5).

#### Scenario: Revisión del workflow
- **WHEN** se inspecciona `.github/workflows/mobile-ci.yml`
- **THEN** ejecuta formato, análisis, pruebas y build `dev`, con permisos de solo lectura y acciones fijadas por SHA

#### Scenario: Mismas verificaciones en local
- **WHEN** se ejecuta `make mobile-test`
- **THEN** corre el formato, el análisis y las pruebas que corre el workflow

### Requirement: Release Android con Fastlane
El workflow `mobile-release` SHALL ejecutarse con un tag `mobile-v*` o a mano, dentro del environment `mobile-release` con aprobación manual, y compilar con Fastlane un AAB `prod` firmado y ofuscado (`--obfuscate --split-debug-info`), con `versionName` tomado del tag y `versionCode` del número de ejecución. (RF-55, control M5).

#### Scenario: Fastfile válido
- **WHEN** se ejecuta `bundle exec fastlane lanes` en `apps/mobile`
- **THEN** lista las lanes `android beta` y `android artifact` sin errores

### Requirement: Destino del release y manejo del keystore
Si existen credenciales de Google Play, el release SHALL subir el AAB al track `internal`; si no, MUST dejarlo como artefacto del run. El keystore MUST decodificarse fuera del repositorio y borrarse al terminar, también si el job falla.

#### Scenario: Release sin credenciales de tienda
- **WHEN** se publica el tag `mobile-v1.0.0` sin `PLAY_SERVICE_ACCOUNT_JSON`
- **THEN** la lane `android artifact` deja el AAB firmado como artefacto y los símbolos de depuración como artefacto privado
