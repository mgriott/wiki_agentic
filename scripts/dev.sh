#!/bin/sh
# Arranque de desarrollo con el LLM elegido:  scripts/dev.sh claude | ollama [args de uvicorn]
# La clave de Claude se lee de ~/.config/wiki-agentica/claude.env (permisos 600, fuera del repositorio;
# debe contener ANTHROPIC_API_KEY=...) y solo se exporta al proceso del servidor, no a esta terminal.
set -eu

[ $# -ge 1 ] || { echo "Uso: $0 claude | ollama [args de uvicorn]" >&2; exit 1; }
modo=$1; shift
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"

case "$modo" in
    ollama)
        export WIKI_LLM_PROVIDER=ollama
        ;;
    claude)
        archivo=${WIKI_CLAUDE_KEY_FILE:-$HOME/.config/wiki-agentica/claude.env}
        [ -f "$archivo" ] || { echo "No existe $archivo. Créalo con ANTHROPIC_API_KEY=... y chmod 600." >&2; exit 1; }
        permisos=$(stat -c %a "$archivo")
        [ "$permisos" = 600 ] || { echo "$archivo debe tener permisos 600 (tiene $permisos)." >&2; exit 1; }
        set -a
        # shellcheck disable=SC1090
        . "$archivo"
        set +a
        [ -n "${ANTHROPIC_API_KEY:-}" ] || { echo "$archivo no define ANTHROPIC_API_KEY." >&2; exit 1; }
        export WIKI_LLM_PROVIDER=anthropic
        ;;
    *) echo "Uso: $0 claude | ollama [args de uvicorn]" >&2; exit 1 ;;
esac

exec uv run uvicorn wiki_agentica.main:app --reload "$@"
