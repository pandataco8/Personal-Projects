#!/usr/bin/env bash
# Run the bank import at login and every 12 hours while the Mac is on (a user LaunchAgent).
#   ./bank-import/install-mac.sh             # install or update
#   ./bank-import/install-mac.sh --uninstall # remove
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LABEL="com.money-tracker.bank-import"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

if [[ "${1:-}" == "--uninstall" ]]; then
  launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
  rm -f "$PLIST"
  echo "Removed. Your config, credentials and downloaded charges were left untouched."
  exit 0
fi

NODE="$(command -v node || true)"
[[ -n "$NODE" ]] || { echo "Node.js not found. Install it first (Node 18+)." >&2; exit 1; }
[[ -f "$DIR/.env" ]] || echo "Note: no SimpleFIN access yet. Run: node bank-import/claim.js"
[[ -f "$DIR/config.local.json" ]] || echo "Note: no store list yet. Copy config.example.json to config.local.json."

mkdir -p "$DIR/logs" "$HOME/Library/LaunchAgents"
chmod 700 "$DIR/logs"
cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array><string>$NODE</string><string>$DIR/fetch.js</string></array>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>RunAtLoad</key><true/>
  <key>StartInterval</key><integer>43200</integer>
  <key>StandardOutPath</key><string>$DIR/logs/bank-import.log</string>
  <key>StandardErrorPath</key><string>$DIR/logs/bank-import.log</string>
  <key>Umask</key><integer>63</integer>
</dict>
</plist>
PLIST

launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Installed. It runs at login and every 12 hours. Log: bank-import/logs/bank-import.log"
