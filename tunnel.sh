#!/bin/bash
# AI Office uchun tunnel: FAQAT MCP porti (8788, token bilan himoyalangan) internetga chiqadi. Panel (8787) chiqmaydi.
#   ./tunnel.sh            yoqish (Mac yonganda o'zi ishga tushadi)
#   ./tunnel.sh --ochir    o'chirish
#   ./tunnel.sh --holat    hozirgi manzil
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
LA="$HOME/Library/LaunchAgents"; L=uz.shanghai.tunnel; UID_=$(id -u)
CF=$(command -v cloudflared || echo /opt/homebrew/bin/cloudflared)
PORT=$("$DIR/.venv/bin/python" -c "import sys; sys.path.insert(0,'$DIR'); from core import config; print(config.load()['ai_office'].get('port', 8788))" 2>/dev/null || echo 8788)
LOG="$HOME/Library/Logs/marketing-tunnel.log"
if [ "$1" = "--holat" ]; then
  launchctl print gui/$UID_/$L >/dev/null 2>&1 && echo "✅ tunnel ishlayapti" || echo "❌ tunnel o'chiq"
  grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' "$LOG" 2>/dev/null | tail -1; exit 0
fi
launchctl bootout gui/$UID_/$L 2>/dev/null || true
if [ "$1" = "--ochir" ]; then rm -f "$LA/$L.plist"; echo "Tunnel o'chirildi."; exit 0; fi
[ -x "$CF" ] || { echo "cloudflared yo'q: brew install cloudflared"; exit 1; }
: > "$LOG"
cat > "$LA/$L.plist" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$L</string>
  <key>ProgramArguments</key><array><string>$CF</string><string>tunnel</string><string>--no-autoupdate</string><string>--url</string><string>http://127.0.0.1:$PORT</string></array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$LOG</string>
  <key>StandardErrorPath</key><string>$LOG</string>
</dict></plist>
P
launchctl bootstrap gui/$UID_ "$LA/$L.plist"
for i in $(seq 1 30); do U=$(grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' "$LOG" | tail -1); [ -n "$U" ] && break; sleep 1; done
echo "Tunnel manzili: ${U:-hali tayyor emas, ./tunnel.sh --holat}"
echo "AI Office'ga kiritiladigan MCP manzil: ${U}/mcp"
