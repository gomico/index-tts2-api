#!/bin/sh
# Start the IndexTTS API from this project and preserve every user argument.
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"

if ! command -v uv >/dev/null 2>&1; then
    echo "uv was not found on PATH. Install uv, then run this script again." >&2
    exit 1
fi

exec uv run --extra api api_server.py "$@"
