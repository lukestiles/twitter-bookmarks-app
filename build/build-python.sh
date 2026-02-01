#!/usr/bin/env bash
# Build the Python backend into a standalone directory using PyInstaller.
# Must be run on each target OS (no cross-compilation).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

cd "$PROJECT_DIR"

echo "=== Building Python backend with PyInstaller ==="

# Clean previous build artifacts
rm -rf dist/app build/pyinstaller

# Run PyInstaller via uv (one-dir mode)
# Use absolute paths for --add-data since --specpath changes resolution base
uv run pyinstaller \
    --noconfirm \
    --name app \
    --distpath "$PROJECT_DIR/dist" \
    --workpath "$PROJECT_DIR/build/pyinstaller" \
    --specpath "$PROJECT_DIR/build" \
    --add-data "$PROJECT_DIR/templates:templates" \
    --add-data "$PROJECT_DIR/static:static" \
    --add-data "$PROJECT_DIR/src:src" \
    --collect-all playwright \
    --collect-all openai \
    --collect-all anthropic \
    --hidden-import=sqlalchemy.dialects.sqlite \
    --hidden-import=dotenv \
    --hidden-import=httpx \
    --hidden-import=pydantic \
    app.py

echo "=== PyInstaller build complete: dist/app/ ==="

echo ""
echo "Contents:"
ls -la dist/app/
