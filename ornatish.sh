#!/bin/bash
# Marketing Avtomat: fon xizmatlarini o'rnatish / o'chirish / holat.
#   ./ornatish.sh           o'rnatish (yoki yangilash)
#   ./ornatish.sh --ochir   o'chirish
#   ./ornatish.sh --holat   holatni ko'rish
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
PY="$DIR/.venv/bin/python"
LA="$HOME/Library/LaunchAgents"
UID_=$(id -u)
VID=$("$PY" -c "import sys; sys.path.insert(0,'$DIR'); from core import config; print(config.video_dir(config.load()))" 2>/dev/null || echo "$HOME/video-loyihalar/zavod")
NODE_PATH_DIRS="$HOME/.local/node/bin:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"

stop() { for l in uz.shanghai.marketing uz.shanghai.videozavod; do launchctl bootout gui/$UID_/$l 2>/dev/null || true; done; }

if [ "$1" = "--holat" ]; then
  for l in uz.shanghai.marketing uz.shanghai.videozavod; do
    if launchctl print gui/$UID_/$l >/dev/null 2>&1; then echo "✅ $l ishlayapti"; else echo "❌ $l o'chiq"; fi
  done
  curl -s -o /dev/null -w "Panel: HTTP %{http_code}\n" http://127.0.0.1:8787/ || echo "Panel javob bermayapti"
  exit 0
fi
if [ "$1" = "--ochir" ]; then stop; rm -f "$LA/uz.shanghai.marketing.plist" "$LA/uz.shanghai.videozavod.plist"; echo "O'chirildi."; exit 0; fi

[ -x "$PY" ] || { echo "Python muhiti yo'q: /opt/homebrew/bin/python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"; exit 1; }
mkdir -p "$LA" "$VID/kirish" "$DIR/data/brands/shanghai-school"
stop

cat > "$LA/uz.shanghai.marketing.plist" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>uz.shanghai.marketing</string>
  <key>ProgramArguments</key><array><string>$PY</string><string>$DIR/server.py</string></array>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ProcessType</key><string>Interactive</string>
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>$NODE_PATH_DIRS</string><key>HOME</key><string>$HOME</string></dict>
  <key>StandardOutPath</key><string>$DIR/data/server.log</string>
  <key>StandardErrorPath</key><string>$DIR/data/server.log</string>
</dict></plist>
P

cat > "$LA/uz.shanghai.videozavod.plist" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>uz.shanghai.videozavod</string>
  <key>Nice</key><integer>10</integer>
  <key>ProgramArguments</key><array><string>$PY</string><string>-m</string><string>modules.zavod</string></array>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>WatchPaths</key><array><string>$VID/kirish</string><string>$VID/kirish-uzun</string></array>
  <key>StartInterval</key><integer>60</integer>
  <key>RunAtLoad</key><true/>
  <key>ProcessType</key><string>Standard</string>
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>$NODE_PATH_DIRS</string><key>HOME</key><string>$HOME</string></dict>
  <key>StandardOutPath</key><string>$DIR/data/zavod.log</string>
  <key>StandardErrorPath</key><string>$DIR/data/zavod.log</string>
</dict></plist>
P

launchctl bootstrap gui/$UID_ "$LA/uz.shanghai.marketing.plist"
launchctl bootstrap gui/$UID_ "$LA/uz.shanghai.videozavod.plist"

# Ish stolida panel yorlig'i
cat > "$HOME/Desktop/Marketing Avtomat.webloc" <<W
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict><key>URL</key><string>http://127.0.0.1:8787/</string></dict></plist>
W
sleep 2
"$0" --holat
echo "Panel: http://127.0.0.1:8787"
