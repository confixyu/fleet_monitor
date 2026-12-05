#!/usr/bin/env bash
# PostToolUse (Edit|MultiEdit|Write): formatea y analiza el archivo recién editado.
# Si el lint falla, sale con código 2 y Claude recibe los errores para corregirlos.
# Si una herramienta aún no está instalada (repo en construcción), se omite en silencio.
set -uo pipefail

file_path=$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("tool_input", {}).get("file_path", ""))')
[ -z "$file_path" ] || [ ! -f "$file_path" ] && exit 0

root="${CLAUDE_PROJECT_DIR:-$(pwd)}"
errors=""

case "$file_path" in
  "$root"/services/backend/*.py)
    if command -v uv >/dev/null 2>&1 && [ -f "$root/services/backend/pyproject.toml" ]; then
      cd "$root/services/backend"
      uv run ruff format --quiet "$file_path" >/dev/null 2>&1
      errors=$(uv run ruff check --fix --quiet "$file_path" 2>&1) || true
    fi ;;
  "$root"/apps/dashboard/*.ts|"$root"/apps/dashboard/*.tsx)
    if command -v pnpm >/dev/null 2>&1 && [ -d "$root/apps/dashboard/node_modules" ]; then
      cd "$root/apps/dashboard"
      pnpm exec prettier --write --log-level warn "$file_path" >/dev/null 2>&1
      errors=$(pnpm exec eslint "$file_path" 2>&1) || true
    fi ;;
  "$root"/apps/mobile/*.dart)
    if command -v dart >/dev/null 2>&1; then
      dart format "$file_path" >/dev/null 2>&1
      errors=$(cd "$root/apps/mobile" && dart analyze "$file_path" 2>&1 | grep -E "error|warning") || true
    fi ;;
  "$root"/infra/terraform/*.tf)
    if command -v terraform >/dev/null 2>&1; then
      terraform fmt "$file_path" >/dev/null 2>&1 || errors="terraform fmt no pudo formatear (¿error de sintaxis?)"
    fi ;;
esac

if [ -n "$errors" ]; then
  echo "Errores de lint en $file_path (corrígelos antes de continuar):" >&2
  echo "$errors" >&2
  exit 2
fi
exit 0
