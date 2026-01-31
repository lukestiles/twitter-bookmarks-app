#!/usr/bin/env bash
# Full production build: PyInstaller backend + Electron packaging.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
ELECTRON_DIR="$PROJECT_DIR/electron"

# --- Step 1: Build Python backend ---
echo "=== Step 1: Building Python backend ==="
bash "$SCRIPT_DIR/build-python.sh"

# --- Step 2: Copy PyInstaller output into Electron resources ---
echo "=== Step 2: Copying Python backend to Electron resources ==="
RESOURCES_DIR="$ELECTRON_DIR/resources/python-backend"
rm -rf "$RESOURCES_DIR"
mkdir -p "$RESOURCES_DIR"
cp -R "$PROJECT_DIR/dist/app/"* "$RESOURCES_DIR/"

echo "Python backend size: $(du -sh "$RESOURCES_DIR" | cut -f1)"

# --- Step 3: Install Electron dependencies ---
echo "=== Step 3: Installing Electron dependencies ==="
cd "$ELECTRON_DIR"
npm install

# --- Step 4: Build Electron app ---
echo "=== Step 4: Building Electron app ==="
npm run build

echo "=== Build complete! ==="
echo "Output:"
ls -la "$ELECTRON_DIR/dist/"
