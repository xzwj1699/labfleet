#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
DAEMON_LABEL="com.labfleet.daemon"
MENUBAR_LABEL="com.labfleet.menubar"
DAEMON_PLIST="$HOME/Library/LaunchAgents/${DAEMON_LABEL}.plist"
MENUBAR_PLIST="$HOME/Library/LaunchAgents/${MENUBAR_LABEL}.plist"
LOG_DIR="$HOME/.labfleet/logs"
FLEET_BIN="${LABFLEET_BIN:-$ROOT_DIR/.venv/bin/fleet}"
APP_BIN="${LABFLEET_APP_DIR:-$HOME/Applications/LabFleetBar.app}/Contents/MacOS/LabFleetBar"
PORT="${LABFLEET_PORT:-8787}"

cmd="${1:-status}"

install_daemon() {
  mkdir -p "$HOME/Library/LaunchAgents" "$LOG_DIR"
  cat > "$DAEMON_PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>${DAEMON_LABEL}</string>
    <key>ProgramArguments</key>
    <array>
        <string>${FLEET_BIN}</string>
        <string>serve</string>
        <string>--host</string>
        <string>127.0.0.1</string>
        <string>--port</string>
        <string>${PORT}</string>
    </array>
    <key>EnvironmentVariables</key>
    <dict>
        <key>PATH</key>
        <string>${HOME}/.local/bin:${HOME}/.local/bin/node/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string>
    </dict>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>StandardOutPath</key>
    <string>${LOG_DIR}/daemon.stdout.log</string>
    <key>StandardErrorPath</key>
    <string>${LOG_DIR}/daemon.stderr.log</string>
</dict>
</plist>
EOF
  launchctl unload "$DAEMON_PLIST" 2>/dev/null || true
  launchctl load -w "$DAEMON_PLIST"
  echo "Installed & started ${DAEMON_LABEL} -> http://127.0.0.1:${PORT}"
}

install_menubar() {
  if [ ! -x "$APP_BIN" ]; then
    bash "$ROOT_DIR/scripts/build_menubar_app.sh"
  fi
  mkdir -p "$HOME/Library/LaunchAgents" "$LOG_DIR"
  cat > "$MENUBAR_PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>${MENUBAR_LABEL}</string>
    <key>ProgramArguments</key>
    <array>
        <string>${APP_BIN}</string>
    </array>
    <key>EnvironmentVariables</key>
    <dict>
        <key>LABFLEET_PORT</key>
        <string>${PORT}</string>
    </dict>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <false/>
</dict>
</plist>
EOF
  launchctl unload "$MENUBAR_PLIST" 2>/dev/null || true
  launchctl load -w "$MENUBAR_PLIST"
  echo "Installed & started ${MENUBAR_LABEL} (macOS top menu bar icon)"
}

case "$cmd" in
  install)
    install_daemon
    ;;
  install-all)
    install_daemon
    install_menubar
    ;;
  uninstall)
    launchctl unload "$MENUBAR_PLIST" 2>/dev/null || true
    launchctl unload "$DAEMON_PLIST" 2>/dev/null || true
    rm -f "$MENUBAR_PLIST" "$DAEMON_PLIST"
    echo "Uninstalled ${DAEMON_LABEL} and ${MENUBAR_LABEL}"
    ;;
  status)
    for lbl in "$DAEMON_LABEL" "$MENUBAR_LABEL"; do
      if launchctl list | grep -q "$lbl"; then
        echo "${lbl}: RUNNING"
      else
        echo "${lbl}: STOPPED"
      fi
    done
    ;;
  *)
    echo "Usage: $0 {install|install-all|uninstall|status}"
    exit 1
    ;;
esac
