#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
APP_DIR="${LABFLEET_APP_DIR:-$HOME/Applications/LabFleetBar.app}"
BIN_DIR="$APP_DIR/Contents/MacOS"

mkdir -p "$BIN_DIR"

echo "Compiling native macOS Menu Bar app -> $APP_DIR ..."
swiftc -O \
  -framework Cocoa \
  "$ROOT_DIR/macos/LabFleetBar.swift" \
  -o "$BIN_DIR/LabFleetBar"

cat > "$APP_DIR/Contents/Info.plist" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleExecutable</key>
    <string>LabFleetBar</string>
    <key>CFBundleIdentifier</key>
    <string>com.labfleet.menubar</string>
    <key>CFBundleName</key>
    <string>LabFleet</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>CFBundleShortVersionString</key>
    <string>0.1.0</string>
    <key>LSMinimumSystemVersion</key>
    <string>13.0</string>
    <key>LSUIElement</key>
    <true/>
</dict>
</plist>
EOF

echo "Built $APP_DIR successfully!"
