#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
VERSION="${1:-1.0.0}"
ARCH="${2:-$(uname -m)}"

BUILD_DIR="$ROOT_DIR/dist-macos"
APP_BUNDLE="$BUILD_DIR/CADANEST.app"
CONTENTS_DIR="$APP_BUNDLE/Contents"
MACOS_DIR="$CONTENTS_DIR/MacOS"
RESOURCES_DIR="$CONTENTS_DIR/Resources"
ENV_DIR="$RESOURCES_DIR/env"
APP_DIR="$RESOURCES_DIR/app"

DMG_STAGING="$BUILD_DIR/dmg-staging"
OUT_DIR="$ROOT_DIR/dist-installer"
DMG_PATH="$OUT_DIR/Cadanest-${VERSION}-macOS-${ARCH}.dmg"

echo "=== Building CADANEST ${VERSION} for macOS (${ARCH}) ==="

if [ ! -d "$ENV_DIR" ]; then
    echo "Error: Bundled conda environment not found at $ENV_DIR"
    echo "Create it first with: micromamba create -y -p \"$ENV_DIR\" -f \"$ROOT_DIR/packaging/macos/environment.yml\""
    exit 1
fi

mkdir -p "$MACOS_DIR" "$RESOURCES_DIR" "$APP_DIR" "$OUT_DIR"

# 1. Install Info.plist and launcher script
cp "$ROOT_DIR/packaging/macos/Info.plist" "$CONTENTS_DIR/Info.plist"
cp "$ROOT_DIR/packaging/macos/launcher.sh" "$MACOS_DIR/CADANEST"
chmod +x "$MACOS_DIR/CADANEST"

# 2. Copy application source (excluding transient caches and scratch files)
rsync -a --delete \
    --exclude '__pycache__' \
    --exclude '*.pyc' \
    --exclude '*.pyo' \
    --exclude '.pytest_cache' \
    --exclude 'scratch*' \
    "$ROOT_DIR/backend/" "$APP_DIR/backend/"

rsync -a --delete \
    --exclude '__pycache__' \
    --exclude '*.pyc' \
    "$ROOT_DIR/ui_pyside/" "$APP_DIR/ui_pyside/"

rsync -a --delete "$ROOT_DIR/resources/" "$APP_DIR/resources/"
cp "$ROOT_DIR/app_pyside.py" "$APP_DIR/app_pyside.py"

# 3. Generate macOS .icns icon from logo_dark.png
ICON_SRC="$ROOT_DIR/resources/brand/logo_dark.png"
ICONSET_DIR="$BUILD_DIR/cadanest.iconset"
if [ -f "$ICON_SRC" ]; then
    rm -rf "$ICONSET_DIR"
    mkdir -p "$ICONSET_DIR"

    # Pad to square 1024x1024 PNG using bundled Python + Pillow
    SQUARE_PNG="$BUILD_DIR/icon_1024.png"
    "$ENV_DIR/bin/python" -c "
from PIL import Image
img = Image.open('$ICON_SRC').convert('RGBA')
canvas = Image.new('RGBA', (1024, 1024), (0, 0, 0, 0))
img.thumbnail((960, 960), Image.Resampling.LANCZOS)
canvas.paste(img, ((1024 - img.width) // 2, (1024 - img.height) // 2), img)
canvas.save('$SQUARE_PNG')
"
    sips -z 16 16     "$SQUARE_PNG" --out "$ICONSET_DIR/icon_16x16.png" >/dev/null
    sips -z 32 32     "$SQUARE_PNG" --out "$ICONSET_DIR/icon_16x16@2x.png" >/dev/null
    sips -z 32 32     "$SQUARE_PNG" --out "$ICONSET_DIR/icon_32x32.png" >/dev/null
    sips -z 64 64     "$SQUARE_PNG" --out "$ICONSET_DIR/icon_32x32@2x.png" >/dev/null
    sips -z 128 128   "$SQUARE_PNG" --out "$ICONSET_DIR/icon_128x128.png" >/dev/null
    sips -z 256 256   "$SQUARE_PNG" --out "$ICONSET_DIR/icon_128x128@2x.png" >/dev/null
    sips -z 256 256   "$SQUARE_PNG" --out "$ICONSET_DIR/icon_256x256.png" >/dev/null
    sips -z 512 512   "$SQUARE_PNG" --out "$ICONSET_DIR/icon_256x256@2x.png" >/dev/null
    sips -z 512 512   "$SQUARE_PNG" --out "$ICONSET_DIR/icon_512x512.png" >/dev/null
    cp "$SQUARE_PNG" "$ICONSET_DIR/icon_512x512@2x.png"

    iconutil -c icns "$ICONSET_DIR" -o "$RESOURCES_DIR/cadanest.icns"
    echo "Generated $RESOURCES_DIR/cadanest.icns"
fi

# 4. Smoke test imports using bundled Python
echo "=== Running headless import smoke test ==="
FREECAD_BIN_PATH="$ENV_DIR/lib" \
PYTHONPATH="$APP_DIR:$APP_DIR/backend" \
"$ENV_DIR/bin/python" -c "
import OCC.Core.BRep
import PySide6
import shapely
import ezdxf
import numpy
import olefile
from backend.config import setup_freecad_paths
setup_freecad_paths()
print('MACOS_SMOKE_TEST_OK')
"

# 5. Ad-hoc sign the .app bundle (required for Apple Silicon arm64)
echo "=== Ad-hoc signing CADANEST.app ==="
codesign --force --deep --sign - "$APP_BUNDLE"

# 6. Package into a drag-and-drop .dmg
echo "=== Creating DMG at $DMG_PATH ==="
rm -rf "$DMG_STAGING" "$DMG_PATH"
mkdir -p "$DMG_STAGING"
cp -R "$APP_BUNDLE" "$DMG_STAGING/CADANEST.app"
ln -s /Applications "$DMG_STAGING/Applications"

hdiutil create \
    -volname "CADANEST ${VERSION}" \
    -srcfolder "$DMG_STAGING" \
    -ov \
    -format UDZO \
    "$DMG_PATH"

echo "=== Successfully built: $DMG_PATH ==="
ls -lh "$DMG_PATH"
