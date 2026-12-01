#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"

VERSION="${FRIDAY_VERSION:-0.1.0}"
PYTHON_BIN="${PYTHON_BIN:-python3}"

echo "==> Generating app icons..."
"$PYTHON_BIN" assets/generate_icons.py

echo "==> Building Friday.app with PyInstaller..."
"$PYTHON_BIN" -m PyInstaller --noconfirm --clean packaging/friday.spec

APP_PATH="dist/Friday.app"
DMG_PATH="dist/Friday-${VERSION}-macOS.dmg"
rm -f "$DMG_PATH"

if command -v create-dmg >/dev/null 2>&1; then
  echo "==> Creating DMG with create-dmg..."
  create-dmg \
    --volname "Friday" \
    --window-pos 200 120 \
    --window-size 540 360 \
    --icon-size 100 \
    --icon "Friday.app" 140 160 \
    --app-drop-link 400 160 \
    "$DMG_PATH" \
    "$APP_PATH"
else
  echo "==> create-dmg not found; creating compressed DMG via hdiutil..."
  hdiutil create -volname "Friday" -srcfolder "$APP_PATH" -ov -format UDZO "$DMG_PATH"
fi

echo "==> Built: $APP_PATH and $DMG_PATH"
cat <<'EOF'

Optional Apple Code Signing & Notarization (requires Developer ID Application certificate):
  codesign --deep --force --verify --verbose --options runtime \
    --sign "Developer ID Application: YOUR NAME (TEAMID)" dist/Friday.app
  xcrun notarytool submit dist/Friday-0.1.0-macOS.dmg \
    --apple-id "you@example.com" --team-id "TEAMID" --password "@keychain:AC_PASSWORD" --wait
  xcrun stapler staple dist/Friday-0.1.0-macOS.dmg
EOF
