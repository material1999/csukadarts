#!/bin/sh
# macOS: double-click to start the tournament app.
cd "$(dirname "$0")" || exit 1

if command -v uv >/dev/null 2>&1; then
    uv run --no-project --with-requirements requirements.txt python run.py
else
    [ -x .venv/bin/python ] || python3 -m venv .venv || exit 1
    .venv/bin/python -m pip install -q -r requirements.txt || echo "Could not update the packages; starting with what is installed."
    .venv/bin/python run.py
fi
