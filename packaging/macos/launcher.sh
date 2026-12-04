#!/usr/bin/env bash
set -euo pipefail

MACOS_DIR="$(cd "$(dirname "$0")" && pwd)"
CONTENTS_DIR="$(cd "$MACOS_DIR/.." && pwd)"
RESOURCES_DIR="$CONTENTS_DIR/Resources"
ENV_DIR="$RESOURCES_DIR/env"
APP_DIR="$RESOURCES_DIR/app"

LOG_DIR="$HOME/Library/Logs/CADANEST"
mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/cadanest.log"

# Point backend/config.py (setup_freecad_paths) to the bundled conda-forge libs
export FREECAD_BIN_PATH="$ENV_DIR/lib"
export PYTHONPATH="$APP_DIR:$APP_DIR/backend:${PYTHONPATH:-}"
export DYLD_FALLBACK_LIBRARY_PATH="$ENV_DIR/lib:${DYLD_FALLBACK_LIBRARY_PATH:-}"
export QT_MAC_WANTS_LAYER=1
export PYTHONNOUSERSITE=1

cd "$APP_DIR"
exec "$ENV_DIR/bin/python" "$APP_DIR/app_pyside.py" "$@" >> "$LOG_FILE" 2>&1
