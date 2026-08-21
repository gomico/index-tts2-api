#!/bin/sh
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$SCRIPT_DIR"

if [ ! -f pyproject.toml ]; then
    echo "pyproject.toml was not found. Run this script from a configured IndexTTS project with the API files copied into it." >&2
    exit 1
fi

if [ -f uv.toml ]; then
    echo "uv.toml was found in the project root. Remove local index configuration before running this installer." >&2
    exit 1
fi

UV=$(command -v uv || true)
if [ -z "$UV" ]; then
    echo "uv was not found. Installing it from astral.sh..."
    if command -v curl >/dev/null 2>&1; then
        curl -LsSf https://astral.sh/uv/install.sh | sh
    elif command -v wget >/dev/null 2>&1; then
        wget -qO- https://astral.sh/uv/install.sh | sh
    else
        echo "curl or wget is required to install uv automatically." >&2
        exit 1
    fi
    UV="$HOME/.local/bin/uv"
fi

if [ ! -x "$UV" ]; then
    echo "uv installation completed, but uv could not be found. Add it to PATH and run this script again." >&2
    exit 1
fi

"$UV" add --optional api 'fastapi>=0.116,<1' 'uvicorn>=0.35,<1'
"$UV" lock
"$UV" sync --extra api

echo "API dependencies installed. Start with ./run_api.sh."
