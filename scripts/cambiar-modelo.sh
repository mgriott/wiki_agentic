#!/bin/sh
# Cambia el LLM del chat entre el servidor local (ollama) y Claude (anthropic) editando el .env.
#   scripts/cambiar-modelo.sh estado | claude | ollama
# Variables opcionales: WIKI_ENV_FILE (ruta del .env; por defecto el de la raíz del repositorio) y
# WIKI_RESTART_CMD (comando que reinicia el servidor; si no está, el script pide reiniciarlo).
# NUNCA imprime la clave: solo dice si hay o no.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
ENV_FILE=${WIKI_ENV_FILE:-$ROOT/.env}

die() { printf '%s\n' "$*" >&2; exit 1; }

# Valor de una variable del .env, sin comillas (la última aparición gana). Vacío si no existe.
leer() {
    [ -f "$ENV_FILE" ] || return 0
    sed -n "s/^$1=//p" "$ENV_FILE" | tail -n 1 | sed -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'\$/\1/"
}

# Fija VAR=valor: reemplaza la línea si existe; si no, la agrega (con salto de línea previo si falta).
fijar() {
    if grep -q "^$1=" "$ENV_FILE"; then
        sed -i "s|^$1=.*|$1=$2|" "$ENV_FILE"
    else
        [ -z "$(tail -c 1 "$ENV_FILE")" ] || printf '\n' >> "$ENV_FILE"
        printf '%s=%s\n' "$1" "$2" >> "$ENV_FILE"
    fi
}

reiniciar() {
    if [ -n "${WIKI_RESTART_CMD:-}" ]; then
        sh -c "$WIKI_RESTART_CMD"
    else
        echo "Reinicia el servidor para aplicar el cambio (uvicorn no relee el .env)."
    fi
}

estado() {
    [ -f "$ENV_FILE" ] || die "No existe $ENV_FILE"
    proveedor=$(leer WIKI_LLM_PROVIDER)
    echo "En uso: ${proveedor:-none} (según $ENV_FILE)"
    echo "Local (ollama): modelo=$(leer WIKI_LLM_MODEL | sed 's/^$/-/') url=$(leer WIKI_LLM_BASE_URL | sed 's/^$/-/')"
    if [ -n "$(leer ANTHROPIC_API_KEY)" ]; then clave="clave guardada"; else clave="SIN clave"; fi
    modelo=$(leer WIKI_CLAUDE_MODEL)
    echo "Claude (anthropic): modelo=${modelo:-claude-sonnet-5-5} · $clave"
    if [ -n "${WIKI_LLM_PROVIDER:-}" ]; then
        echo "Aviso: la variable de entorno WIKI_LLM_PROVIDER=$WIKI_LLM_PROVIDER manda sobre el .env."
    fi
}

[ $# -eq 1 ] || die "Uso: $0 estado | claude | ollama"
case "$1" in
    estado) estado ;;
    claude)
        [ -f "$ENV_FILE" ] || die "No existe $ENV_FILE"
        [ -n "$(leer ANTHROPIC_API_KEY)" ] || die "Falta ANTHROPIC_API_KEY en $ENV_FILE (guárdala allí; no se imprime)."
        fijar WIKI_LLM_PROVIDER anthropic
        echo "Proveedor: anthropic (Claude)."
        reiniciar
        ;;
    ollama)
        [ -f "$ENV_FILE" ] || die "No existe $ENV_FILE"
        [ -n "$(leer WIKI_LLM_BASE_URL)" ] || die "Falta WIKI_LLM_BASE_URL en $ENV_FILE."
        [ -n "$(leer WIKI_LLM_MODEL)" ] || die "Falta WIKI_LLM_MODEL en $ENV_FILE."
        fijar WIKI_LLM_PROVIDER ollama
        echo "Proveedor: ollama (servidor local)."
        reiniciar
        ;;
    *) die "Uso: $0 estado | claude | ollama" ;;
esac
