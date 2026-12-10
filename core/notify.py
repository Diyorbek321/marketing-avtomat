"""Xabarnomalar: Mac bildirishnomasi + (ixtiyoriy) Telegram bot + jurnal."""
import datetime, json, subprocess, urllib.parse, urllib.request

from . import config


def log(msg, brand=None):
    line = f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    with open(config.brand_dir(brand) / "jurnal.log", "a") as f:
        f.write(line + "\n")


def mac(title, text):
    t, ti = text.replace('"', "'"), title.replace('"', "'")
    subprocess.run(["osascript", "-e", f'display notification "{t}" with title "{ti}" sound name "Glass"'],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def telegram(text, brand=None, force=False):
    cfg, sec = config.load(brand), config.secrets(brand)
    tok, chat = sec.get("telegram_bot_token"), sec.get("telegram_chat_id")
    if not (tok and chat) or not (force or cfg["telegram"].get("yoqilgan")):
        return False
    data = urllib.parse.urlencode({"chat_id": chat, "text": text[:4000], "disable_web_page_preview": "true"}).encode()
    with urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/sendMessage", data=data, timeout=20) as r:
        return json.load(r).get("ok", False)


def send(title, text, brand=None):
    """Hamma kanalga: jurnal, Mac va Telegram. Telegram xatosi asosiy ishni to'xtatmaydi."""
    log(f"{title}: {text}", brand)
    mac(title, text)
    try:
        telegram(f"{title}\n{text}", brand)
    except Exception as e:  # noqa: BLE001
        log(f"Telegram yuborilmadi: {e}", brand)
