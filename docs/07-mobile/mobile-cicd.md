# CI/CD móvil (GitHub Actions + Fastlane)

> Automatización de la compilación y el despliegue de la app móvil. Seguridad del pipeline según [SECURITY.md](../04-security/SECURITY.md) (S1–S5, M5).

## 1. Visión general

```mermaid
flowchart LR
  PR["Pull request<br/>(apps/mobile/** o contracts/**)"] --> CI["mobile-ci.yml<br/>formato · análisis · pruebas · build dev"]
  TAG["Tag mobile-vX.Y.Z<br/>o ejecución manual"] --> REL["mobile-release.yml"]
  REL --> AND["Job Android (ubuntu)<br/>fastlane android beta"]
  REL --> IOS["Job iOS (macos)<br/>fastlane ios beta"]
  AND --> PLAY["Google Play<br/>track internal"]
  AND --> ART["Artefacto APK/AAB<br/>(si no hay credenciales de tienda)"]
  IOS --> TF["TestFlight"]
```

## 2. `mobile-ci.yml` (en cada PR)

| Paso | Comando | Falla si |
|---|---|---|
| Setup | Flutter con versión fijada (desde `.flutter-version` o similar) y caché de pub | — |
| Formato | `dart format --set-exit-if-changed .` | Hay archivos sin formatear |
| Análisis | `flutter analyze` (reglas estrictas) | Hay errores o advertencias |
| Pruebas | `flutter test --coverage` | Falla alguna prueba |
| Contrato | Validar el lote de ejemplo del serializador contra `contracts/telemetry-batch.v1.schema.json` | Deriva del contrato |
| Build | `flutter build apk --flavor dev --debug` | No compila |

Permisos del workflow: `contents: read`.

## 3. `mobile-release.yml` (tag `mobile-v*` o `workflow_dispatch`)

### Versionado
- `versionName` = el tag (`mobile-v1.2.3` → `1.2.3`).
- `versionCode` / `CFBundleVersion` = `GITHUB_RUN_NUMBER` (monótono, sin conflictos).

### Job Android (`ubuntu-latest`)
1. Decodificar el keystore desde `ANDROID_KEYSTORE_BASE64` a un archivo temporal **fuera del repositorio**.
2. `bundle exec fastlane android beta`:
   - `flutter build appbundle --flavor prod --release --obfuscate --split-debug-info=build/symbols --build-number=$GITHUB_RUN_NUMBER --build-name=<tag>`.
   - Firma con el keystore.
   - Si existe `PLAY_SERVICE_ACCOUNT_JSON`: subir a Play Console, track `internal`.
   - Si no: lane `android artifact`, que adjunta el AAB/APK al run como artefacto.
3. Subir los símbolos de depuración (`build/symbols`) como artefacto privado del run.
4. Borrar el keystore temporal (paso `always()`).

### Job iOS (`macos-latest`)
1. `bundle exec fastlane ios beta`:
   - `setup_ci` (keychain temporal).
   - `match(type: "appstore", readonly: true)`: certificados desde un repositorio privado cifrado (`MATCH_PASSWORD`).
   - `flutter build ipa --flavor prod --release --obfuscate --split-debug-info=build/symbols`.
   - `upload_to_testflight` con la API key de App Store Connect.
2. Si faltan los secretos de Apple, el job se omite con un aviso (no falla el release de Android).

## 4. Fastlane

```
apps/mobile/fastlane/
├── Appfile     # identificadores de la app (sin secretos)
├── Fastfile    # lanes: android beta, android artifact, ios beta
└── Pluginfile  # (vacío salvo necesidad)
apps/mobile/Gemfile + Gemfile.lock   # versión fijada de fastlane
```

| Lane | Hace |
|---|---|
| `android beta` | Build de release ofuscado → firma → Play `internal` |
| `android artifact` | Build de release ofuscado → firma → deja el archivo para el artefacto de CI |
| `ios beta` | `setup_ci` → `match` → build → TestFlight |

## 5. Secretos (GitHub Actions → *Environments* → `mobile-release`)

| Secreto | Uso |
|---|---|
| `ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`, `ANDROID_KEY_PASSWORD` | Firma Android |
| `PLAY_SERVICE_ACCOUNT_JSON` | Publicación en Play (opcional) |
| `MATCH_GIT_URL`, `MATCH_PASSWORD` | Certificados iOS con `match` |
| `APP_STORE_CONNECT_API_KEY_ID`, `APP_STORE_CONNECT_ISSUER_ID`, `APP_STORE_CONNECT_API_KEY_P8` | TestFlight |
| `PROD_INGESTION_URL` | URL HTTPS de ingesta inyectada con `--dart-define` en el build `prod` |

- El *environment* `mobile-release` requiere aprobación manual: un tag no publica sin revisión.
- Ningún secreto se imprime en logs; `gitleaks` vigila que no lleguen al repositorio.

## 6. Flavors

| Flavor | Ingesta | Cleartext | Uso |
|---|---|---|---|
| `dev` | `http://10.0.2.2:8001` (emulador) o IP local | Permitido **solo** hacia ese host | Desarrollo y demo |
| `prod` | `PROD_INGESTION_URL` (HTTPS) | Prohibido | Release |

## 7. Publicación en las tiendas

Los archivos de automatización se entregan completos. Sin cuentas de Google Play ni Apple Developer, el release produce el **artefacto firmado** en GitHub Actions (lane `android artifact`) y el job de iOS se omite con aviso. Con las cuentas, basta con cargar los secretos.
