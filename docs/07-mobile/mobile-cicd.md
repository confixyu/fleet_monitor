# CI/CD móvil (GitHub Actions + Fastlane)

> Automatización de la compilación y el despliegue de la app móvil. Seguridad del pipeline según [SECURITY.md](../04-security/SECURITY.md) (S1–S5, M5).

## 1. Visión general

```mermaid
flowchart LR
  PR["Push a main o pull request<br/>(apps/mobile/** o contracts/**)"] --> CI["mobile-ci.yml<br/>formato · análisis · pruebas · build dev"]
  TAG["Tag mobile-vX.Y.Z<br/>o ejecución manual"] --> APR{"Aprobación del<br/>entorno mobile-release"}
  APR --> AND["Job Android (ubuntu)<br/>Fastlane"]
  AND -->|"con PLAY_SERVICE_ACCOUNT_JSON"| PLAY["Google Play<br/>track internal"]
  AND -->|"sin credenciales de Play"| ART["Artefacto AAB firmado<br/>+ símbolos"]
```

## 2. `mobile-ci.yml` (push a `main`, pull request o manual)

| Paso | Comando | Falla si |
|---|---|---|
| Setup | Flutter con la versión fijada en `.flutter-version` y caché de pub | — |
| Formato | `dart format --set-exit-if-changed .` | Hay archivos sin formatear |
| Análisis | `flutter analyze` (reglas estrictas) | Hay errores o advertencias |
| Pruebas | `flutter test` (los tres pasos van juntos en `make mobile-test`) | Falla alguna prueba |
| Contrato | Validar el lote de ejemplo del serializador contra `contracts/telemetry-batch.v1.schema.json` | Deriva del contrato |
| Build | `flutter build apk --flavor dev --debug` | No compila |

Permisos del workflow: `contents: read`.

## 3. `mobile-release.yml` (tag `mobile-v*` o `workflow_dispatch`)

### Versionado
- `versionName` = el tag (`mobile-v1.2.3` → `1.2.3`).
- `versionCode` = `GITHUB_RUN_NUMBER` (monótono, sin conflictos).

### Job Android (`ubuntu-latest`)
1. Decodificar el keystore desde `ANDROID_KEYSTORE_BASE64` a un archivo temporal **fuera del repositorio**.
2. `bundle exec fastlane android beta` (con credenciales de Play) o `android artifact` (sin ellas):
   - `flutter build appbundle --flavor prod --release --obfuscate --split-debug-info=build/symbols --build-number=$GITHUB_RUN_NUMBER --build-name=<tag>`.
   - Firma con el keystore.
   - Si existe `PLAY_SERVICE_ACCOUNT_JSON`: subir a Play Console, track `internal`.
   - Si no: lane `android artifact`, que adjunta el AAB/APK al run como artefacto.
3. Subir los símbolos de depuración (`build/symbols`) como artefacto privado del run.
4. Borrar el keystore temporal (paso `always()`).

### iOS (evolución, no implementado)
Un job en `macos-latest` con `fastlane ios beta`: `setup_ci`, certificados con `match` (solo lectura) desde un repositorio privado cifrado, `flutter build ipa` ofuscado y `upload_to_testflight` con la API key de App Store Connect. Hoy no hay job ni *lane* de iOS.

## 4. Fastlane

```
apps/mobile/fastlane/
├── Appfile     # identificadores de la app (sin secretos)
├── Fastfile    # lanes: android beta, android artifact
└── README.md   # generado por Fastlane
apps/mobile/Gemfile + Gemfile.lock   # versión fijada de fastlane
```

| Lane | Hace |
|---|---|
| `android beta` | Build de release ofuscado → firma → Play `internal` |
| `android artifact` | Build de release ofuscado → firma → deja el archivo para el artefacto de CI |

## 5. Secretos (GitHub Actions → *Environments* → `mobile-release`)

| Secreto | Uso |
|---|---|
| `ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`, `ANDROID_KEY_PASSWORD` | Firma Android |
| `PLAY_SERVICE_ACCOUNT_JSON` | Publicación en Play (opcional) |
| `PROD_INGESTION_URL` | URL HTTPS de ingesta inyectada con `--dart-define` en el build `prod` |

- El *environment* `mobile-release` requiere aprobación manual: un tag no publica sin revisión.
- Los secretos viven en el *environment*, no en el repositorio: solo los ve un job que ya fue aprobado.
- iOS añadiría `MATCH_GIT_URL`, `MATCH_PASSWORD` y la API key de App Store Connect (evolución).
- Ningún secreto se imprime en logs; `gitleaks` vigila que no lleguen al repositorio.

## 6. Flavors

| Flavor | Ingesta | Cleartext | Uso |
|---|---|---|---|
| `dev` | `http://10.0.2.2:8001` (emulador) o IP local | Permitido **solo** hacia ese host | Desarrollo y demo |
| `prod` | `PROD_INGESTION_URL` (HTTPS) | Prohibido | Release |

## 7. Publicación en las tiendas

Sin cuenta de Google Play, el release produce el **AAB firmado** como artefacto de GitHub Actions (lane `android artifact`); con `PLAY_SERVICE_ACCOUNT_JSON` cargado, la lane `android beta` lo sube a la pista interna sin cambiar nada más.

**Verificado en GitHub (2026-12-06):** `mobile-ci` pasó en `main` (`make mobile-test` y APK `dev`); `mobile-release` con `workflow_dispatch` (`0.1.0`), aprobado en el entorno, terminó con éxito y dejó `app-prod-release-aab` (53,6 MB) y `debug-symbols`. El keystore usado es de demostración, generado fuera del repositorio solo para esta verificación.
