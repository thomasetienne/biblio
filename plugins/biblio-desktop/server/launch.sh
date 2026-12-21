#!/bin/sh
set -eu

server_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
set -- "$server_dir"/biblio_cli-*-py3-none-any.whl
if [ "$#" -ne 1 ] || [ ! -f "$1" ]; then
    printf '%s\n' 'Install Biblio Desktop from a release archive containing exactly one Biblio wheel.' >&2
    exit 1
fi
wheel=$1

uv_bin=$(command -v uv || true)
if [ -z "$uv_bin" ]; then
    for candidate in "$HOME/.local/bin/uv" /opt/homebrew/bin/uv /usr/local/bin/uv; do
        if [ -x "$candidate" ]; then
            uv_bin=$candidate
            break
        fi
    done
fi
if [ -z "$uv_bin" ]; then
    printf '%s\n' 'Install uv from https://docs.astral.sh/uv/getting-started/installation/ to run Biblio.' >&2
    exit 1
fi

set --
if [ -n "${BIBLIO_MCP_URL:-}" ]; then
    token_file=${BIBLIO_TOKEN_FILE:-${XDG_CONFIG_HOME:-"$HOME/.config"}/biblio/mcp-token}
    if [ ! -r "$token_file" ]; then
        printf '%s\n' 'Set BIBLIO_TOKEN_FILE to a readable private token file for your server.' >&2
        exit 1
    fi
    set -- --connect "$BIBLIO_MCP_URL" --token-file "$token_file"
fi

exec "$uv_bin" tool run --from "$wheel[mcp]" biblio-mcp "$@"
