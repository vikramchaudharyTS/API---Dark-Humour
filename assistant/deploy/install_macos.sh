#!/bin/bash
# Turns the test setup into the locked one on macOS. Run it as yourself: it asks for
# your password when it needs to. Safe to run again after updating the code.
#
#   code      /Library/Jarvis              owned by root, nobody else can change it
#   gate      runs as you                  settings and keys in ~/Library/Application Support/JarvisGate
#   brain     runs as the user _jarvis     no login, no password, no access to your files
set -euo pipefail

[[ "$(uname)" == Darwin ]] || { echo "This installer is for macOS."; exit 1; }
[[ $EUID -ne 0 ]] || { echo "Run this as yourself, not with sudo."; exit 1; }

SOURCE="$(cd "$(dirname "$0")/.." && pwd)"
CODE=/Library/Jarvis
BRAIN_HOME=/var/jarvis
BRAIN_USER=_jarvis
GATE_DIR="$HOME/Library/Application Support/JarvisGate"
RUN_DIR=/Users/Shared/JarvisGate
PYTHON="${PYTHON:-$(command -v python3.13 || command -v python3.12 || command -v python3.11 || true)}"
[[ -n "$PYTHON" ]] || { echo "Python 3.11 or newer is needed: brew install python@3.13"; exit 1; }
[[ -f "$GATE_DIR/gate.toml" ]] || { echo "First run: python3 -m jarvis_gate init"; exit 1; }

echo "== 1/5 Restricted user $BRAIN_USER"
if ! dscl . -read "/Users/$BRAIN_USER" >/dev/null 2>&1; then
  ID=450
  while dscl . -list /Users UniqueID | awk '{print $2}' | grep -qx "$ID" || dscl . -list /Groups PrimaryGroupID | awk '{print $2}' | grep -qx "$ID"; do ID=$((ID + 1)); done
  sudo dscl . -create "/Groups/$BRAIN_USER"
  sudo dscl . -create "/Groups/$BRAIN_USER" PrimaryGroupID "$ID"
  sudo dscl . -create "/Users/$BRAIN_USER"
  sudo dscl . -create "/Users/$BRAIN_USER" UniqueID "$ID"
  sudo dscl . -create "/Users/$BRAIN_USER" PrimaryGroupID "$ID"
  sudo dscl . -create "/Users/$BRAIN_USER" UserShell /usr/bin/false
  sudo dscl . -create "/Users/$BRAIN_USER" NFSHomeDirectory "$BRAIN_HOME"
  sudo dscl . -create "/Users/$BRAIN_USER" RealName "Jarvis brain"
  sudo dscl . -create "/Users/$BRAIN_USER" IsHidden 1
fi
BRAIN_UID="$(id -u "$BRAIN_USER")"

echo "== 2/5 Code owned by root in $CODE"
sudo mkdir -p "$CODE"
sudo rsync -a --delete --exclude .venv --exclude venv --exclude __pycache__ --exclude tests "$SOURCE/" "$CODE/app/"
[[ -d "$CODE/venv" ]] || sudo "$PYTHON" -m venv --copies "$CODE/venv"
sudo "$CODE/venv/bin/pip" install --quiet --require-virtualenv -r "$CODE/app/requirements-gate.txt" -r "$CODE/app/requirements-brain.txt"
sudo chown -R root:wheel "$CODE"
sudo chmod -R u+rwX,go+rX,go-w "$CODE"

echo "== 3/5 Folders"
chmod 700 "$GATE_DIR"
mkdir -p "$RUN_DIR"; chmod 755 "$RUN_DIR"
sudo mkdir -p "$BRAIN_HOME"
[[ -f "$BRAIN_HOME/brain.toml" ]] || sudo cp "$SOURCE/config/brain.example.toml" "$BRAIN_HOME/brain.toml"
sudo grep -q '^gate = ' "$BRAIN_HOME/brain.toml" || sudo sed -i '' "s|^\[brain\]|[brain]\\
gate = \"$RUN_DIR/gate.sock\"|" "$BRAIN_HOME/brain.toml"
if ! sudo test -f "$BRAIN_HOME/brain.env"; then
  read -r -s -p "Claude API key (from platform.claude.com, Enter to skip): " KEY; echo
  printf 'ANTHROPIC_API_KEY=%s\n' "$KEY" | sudo tee "$BRAIN_HOME/brain.env" >/dev/null
fi
sudo chown -R "$BRAIN_USER:$BRAIN_USER" "$BRAIN_HOME"
sudo chmod 700 "$BRAIN_HOME"; sudo chmod 600 "$BRAIN_HOME/brain.env"

echo "== 4/5 Switching the gate to locked mode"
"$PYTHON" - "$GATE_DIR/gate.toml" "$BRAIN_UID" "$RUN_DIR/gate.sock" <<'PY'
import re, sys
path, uid, sock = sys.argv[1:]
lines = [l for l in open(path).read().splitlines() if not re.match(r"\s*#?\s*(mode|agent_uid|socket)\s*=", l)]
at = lines.index("[gate]") + 1
lines[at:at] = ['mode = "locked"', f"agent_uid = {uid}", f'socket = "{sock}"']
open(path, "w").write("\n".join(lines) + "\n")
PY
(cd "$CODE/app" && "$CODE/venv/bin/python" -m jarvis_gate check-lock)

echo "== 5/5 Starting both at login / boot"
AGENT="$HOME/Library/LaunchAgents/com.jarvis.gate.plist"
DAEMON=/Library/LaunchDaemons/com.jarvis.brain.plist
mkdir -p "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
cat > "$AGENT" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.jarvis.gate</string>
  <key>ProgramArguments</key><array><string>$CODE/venv/bin/python</string><string>-m</string><string>jarvis_gate</string><string>run</string></array>
  <key>WorkingDirectory</key><string>$CODE/app</string>
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string><key>PYTHONUNBUFFERED</key><string>1</string></dict>
  <key>RunAtLoad</key><true/><key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$HOME/Library/Logs/jarvis-gate.log</string>
  <key>StandardErrorPath</key><string>$HOME/Library/Logs/jarvis-gate.log</string>
</dict></plist>
PLIST
sudo tee "$DAEMON" >/dev/null <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.jarvis.brain</string>
  <key>UserName</key><string>$BRAIN_USER</string>
  <key>ProgramArguments</key><array><string>$CODE/venv/bin/python</string><string>-m</string><string>jarvis_brain</string></array>
  <key>WorkingDirectory</key><string>$CODE/app</string>
  <key>EnvironmentVariables</key><dict><key>JARVIS_BRAIN_DIR</key><string>$BRAIN_HOME</string><key>HOME</key><string>$BRAIN_HOME</string><key>PYTHONUNBUFFERED</key><string>1</string><key>PYTHONDONTWRITEBYTECODE</key><string>1</string></dict>
  <key>RunAtLoad</key><true/><key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$BRAIN_HOME/brain.log</string>
  <key>StandardErrorPath</key><string>$BRAIN_HOME/brain.log</string>
</dict></plist>
PLIST
sudo chown root:wheel "$DAEMON"; sudo chmod 644 "$DAEMON"
launchctl bootout "gui/$(id -u)/com.jarvis.gate" 2>/dev/null || true
sudo launchctl bootout system/com.jarvis.brain 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$AGENT"
sudo launchctl bootstrap system "$DAEMON"

echo
echo "Locked and running. Dashboard: http://127.0.0.1:8765"
echo "For screen control, allow $CODE/venv/bin/python under System Settings > Privacy & Security >"
echo "Accessibility and Screen Recording, then restart the gate."
