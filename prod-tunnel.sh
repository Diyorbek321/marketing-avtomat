#!/usr/bin/env bash
# Serverdagi AI Office (Malika) ↔ Mac'dagi Marketing Avtomat (MCP, 127.0.0.1:8788).
#
#   ! bash /Users/apple/Desktop/shanhai/eduly_deploy/marketing-avtomat/prod-tunnel.sh
#
# Eski Cloudflare quick tunnel (internetga ochiq, manzili o'zgarib turadi, hozir uzilgan) o'rniga
# Mac'dan serverga YOPIQ SSH teskari tunnel: serverdagi 127.0.0.1:8788 → Mac'dagi 127.0.0.1:8788.
#   * Serverda alohida «mcptunnel» foydalanuvchisi: shell yo'q, faqat shu bitta portni ocha oladi.
#   * Mac'da alohida kalit (~/.ssh/shanghai_mcp_tunnel) — root kaliti ishlatilmaydi.
#   * launchd agent uz.shanghai.prodtunnel — uzilsa o'zi qayta ulanadi. Mac yoniq bo'lsa ishlaydi.
set -euo pipefail
H=164.90.223.92
KEY=$HOME/.ssh/shanghai_mcp_tunnel
PLIST=$HOME/Library/LaunchAgents/uz.shanghai.prodtunnel.plist
OLD=$HOME/Library/LaunchAgents/uz.shanghai.tunnel.plist
[ -f "$KEY.pub" ] || ssh-keygen -q -t ed25519 -N "" -C "mac-mcp-tunnel" -f "$KEY"
PUB=$(cat "$KEY.pub")

echo "== 1/3 server: mcptunnel foydalanuvchisi"
ssh root@$H "bash -s" <<REMOTE
set -euo pipefail
id mcptunnel >/dev/null 2>&1 || useradd --system --create-home --shell /usr/sbin/nologin mcptunnel
install -d -m 700 -o mcptunnel -g mcptunnel /home/mcptunnel/.ssh
echo 'restrict,port-forwarding,permitlisten="127.0.0.1:8788",command="/usr/sbin/nologin" $PUB' > /home/mcptunnel/.ssh/authorized_keys
chown mcptunnel:mcptunnel /home/mcptunnel/.ssh/authorized_keys
chmod 600 /home/mcptunnel/.ssh/authorized_keys
echo "mcptunnel tayyor"
REMOTE

echo "== 2/3 Mac: tunnel agenti"
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>uz.shanghai.prodtunnel</string>
  <key>ProgramArguments</key><array>
    <string>/usr/bin/ssh</string><string>-N</string>
    <string>-i</string><string>$KEY</string>
    <string>-o</string><string>IdentitiesOnly=yes</string>
    <string>-o</string><string>BatchMode=yes</string>
    <string>-o</string><string>ExitOnForwardFailure=yes</string>
    <string>-o</string><string>ServerAliveInterval=30</string>
    <string>-o</string><string>ServerAliveCountMax=3</string>
    <string>-o</string><string>StrictHostKeyChecking=yes</string>
    <string>-R</string><string>127.0.0.1:8788:127.0.0.1:8788</string>
    <string>mcptunnel@$H</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>30</integer>
  <key>StandardOutPath</key><string>$HOME/Library/Logs/marketing-prodtunnel.log</string>
  <key>StandardErrorPath</key><string>$HOME/Library/Logs/marketing-prodtunnel.log</string>
</dict></plist>
EOF
# Eski Cloudflare tunnel: internetga ochiq edi va hozir ishlamayapti — o'chiriladi (fayl joyida qoladi).
if [ -f "$OLD" ]; then
  launchctl bootout "gui/$(id -u)/uz.shanghai.tunnel" 2>/dev/null || true
  mv "$OLD" "$OLD.ochirilgan"
  echo "Eski Cloudflare tunnel o'chirildi"
fi
launchctl bootout "gui/$(id -u)/uz.shanghai.prodtunnel" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"

echo "== 3/3 tekshiruv (serverdan Mac'ga)"
ok=""
for i in $(seq 1 15); do
  c=$(ssh root@$H "curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1:8788/mcp" || true)
  [ "$c" = 401 ] && { ok=1; break; }
  sleep 2
done
[ -n "$ok" ] || { echo "XATO: tunnel ishlamadi"; tail -5 "$HOME/Library/Logs/marketing-prodtunnel.log"; exit 1; }
n=$(ssh root@$H 'cd /opt/ai-office-live/app && T=$(grep "^MARKETING_MCP_TOKEN=" .env | cut -d= -f2-) && curl -s -m 10 -H "Authorization: Bearer $T" -H "content-type: application/json" -H "accept: application/json, text/event-stream" -d "{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"tools/list\"}" http://127.0.0.1:8788/mcp | grep -o "\"name\"" | wc -l')
echo "Serverdagi AI Office token bilan ko'rgan vositalar: $n"
[ "$n" -gt 0 ] || { echo "XATO: token qabul qilinmadi"; exit 1; }
echo "TAYYOR: Malika serverdan Marketing Avtomat'ga ulanadi (Mac yoniq bo'lganda)."
