#!/usr/bin/env bash
# One-click launcher for Video Scanner on Linux / macOS.
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

if [[ -x "$SCRIPT_DIR/.venv/bin/python" ]]; then
    PYTHON="$SCRIPT_DIR/.venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
    PYTHON="$(command -v python3)"
elif command -v python >/dev/null 2>&1; then
    PYTHON="$(command -v python)"
else
    echo "Python 3 was not found. Install Python 3.12+ first." >&2
    exit 1
fi

exec "$PYTHON" "$SCRIPT_DIR/gui_launcher.py" "$@"
