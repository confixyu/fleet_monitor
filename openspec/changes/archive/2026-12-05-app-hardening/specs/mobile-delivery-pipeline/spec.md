# Spec Delta

## ADDED Requirements

### Requirement: Keystore obligatorio en CI
El build de release SHALL fallar con un mensaje claro si se ejecuta en CI (`CI=true`) sin keystore de release; fuera de CI MAY firmar con la clave de depuración para pruebas locales (control M5).

#### Scenario: Release en CI sin keystore
- **WHEN** se compila el release con `CI=true` y sin `ANDROID_KEYSTORE_PATH`
- **THEN** el build falla indicando que falta el keystore, y no se genera un AAB firmado con la clave de depuración
