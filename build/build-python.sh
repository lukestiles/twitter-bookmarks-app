#!/usr/bin/env bash
# Build the Python backend into a standalone directory using PyInstaller.
# Must be run on each target OS (no cross-compilation).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

cd "$PROJECT_DIR"

echo "=== Building Python backend with PyInstaller ==="

# Activate venv if present
if [ -d ".venv" ]; then
    source .venv/bin/activate
fi

# Ensure PyInstaller is installed
pip install pyinstaller

# Run PyInstaller (one-dir mode)
pyinstaller \
    --noconfirm \
    --name app \
    --distpath dist \
    --workpath build/pyinstaller \
    --specpath build \
    --add-data "templates:templates" \
    --add-data "static:static" \
    --add-data "src:src" \
    --collect-all playwright \
    --hidden-import=sqlalchemy.dialects.sqlite \
    --hidden-import=engineio.async_drivers.threading \
    app.py

echo "=== PyInstaller build complete: dist/app/ ==="
echo "Contents:"
ls -la dist/app/
