#!/usr/bin/env bash
# PreToolUse (Edit|MultiEdit|Write): bloquea cambios a archivos sensibles.
# Salir con código 2 bloquea la acción y el mensaje de stderr se le muestra a Claude.
set -euo pipefail

file_path=$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("tool_input", {}).get("file_path", ""))')
[ -z "$file_path" ] && exit 0
name=$(basename "$file_path")

# 1. Archivos de entorno (se permite solo .env.example)
if [[ "$name" == ".env.example" ]]; then
  exit 0
fi
if [[ "$name" == ".env" || "$name" == .env.* ]]; then
  echo "Bloqueado: no se editan archivos .env. Documenta la variable en .env.example." >&2
  exit 2
fi

# 1b. Claves y secretos locales
if [[ "$file_path" == */secrets/* || "$name" == *.pem ]]; then
  echo "Bloqueado: las claves viven en secrets/ y se generan con 'make keys'. No se crean ni editan a mano." >&2
  exit 2
fi

# 2. Migraciones existentes: se crea una nueva, nunca se modifica una ya escrita.
#    Alembic (ADR-004): las revisiones viven en infra/db/migrations/versions/ (.py y, si las hay,
#    los .sql que cargan). env.py, script.py.mako y alembic.ini siguen siendo editables.
if [[ -f "$file_path" ]] && [[ "$file_path" == */infra/db/migrations/versions/*.py \
   || "$file_path" == */infra/db/migrations/versions/*.sql \
   || "$file_path" == */infra/db/migrations/*.sql ]]; then
  echo "Bloqueado: la migración '$name' ya existe. Crea una revisión nueva con 'alembic revision' en lugar de modificarla." >&2
  exit 2
fi

# 3. Lockfiles: los actualizan las herramientas (uv, pnpm, flutter), no se editan a mano
case "$name" in
  uv.lock|pnpm-lock.yaml|pubspec.lock|.terraform.lock.hcl)
    echo "Bloqueado: '$name' lo gestiona su herramienta. Pide aprobación para añadir o actualizar la dependencia." >&2
    exit 2 ;;
esac

exit 0
