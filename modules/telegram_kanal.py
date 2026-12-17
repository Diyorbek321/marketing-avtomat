"""Telegram kanalga video post: tasdiqlangan video jadval bo'yicha (yoki darhol) kanalga chiqadi.

Bot tokeni xabarnomalar bilan bir xil (maxfiy: telegram_bot_token). Bot kanalga ADMIN qilib qo'shilgan, "Post joylash" huquqi bilan.
Sozlama: telegram.kanal ("@kanal_nomi" yoki "-100..."), telegram.kanal_avto, telegram.kanal_vaqtlari.
Bot API cheklovi: yuklanadigan video 50 MB gacha, izoh (caption) 1024 belgigacha.
"""
import datetime, html, json, mimetypes, subprocess, uuid, urllib.request, urllib.error
from pathlib import Path

from core import config, notify

MAX_MB = 49
CAPTION = 1024


class TgError(Exception):
    pass


def _tok(brand=None):
    t = config.secrets(brand).get("telegram_bot_token")
    if not t:
        raise TgError("Telegram bot tokeni kiritilmagan (Sozlamalar → Telegram).")
    return t


def _kanal(brand=None):
    k = (config.load(brand)["telegram"].get("kanal") or "").strip()
    if not k:
        raise TgError("Telegram kanal kiritilmagan (Sozlamalar → Telegram → Kanal).")
    if not k.startswith(("@", "-")):
        k = "@" + k.split("t.me/")[-1].strip("/")
    return k


def _api(method, brand=None, fields=None, files=None, timeout=60):
    url = f"https://api.telegram.org/bot{_tok(brand)}/{method}"
    if files:
        boundary = uuid.uuid4().hex
        body = bytearray()
        for k, v in (fields or {}).items():
            body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
        for k, p in files.items():
            ct = mimetypes.guess_type(str(p))[0] or "application/octet-stream"
            body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"; filename=\"{Path(p).name}\"\r\n"
                     f"Content-Type: {ct}\r\n\r\n").encode()
            body += Path(p).read_bytes() + b"\r\n"
        body += f"--{boundary}--\r\n".encode()
        req = urllib.request.Request(url, data=bytes(body), headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    else:
        req = urllib.request.Request(url, data=json.dumps(fields or {}).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = json.load(r)
    except urllib.error.HTTPError as e:
        try:
            d = json.load(e)
        except Exception:  # noqa: BLE001
            raise TgError(f"Telegram HTTP {e.code}")
    if not d.get("ok"):
        desc = d.get("description", "noma'lum xato")
        hint = {"chat not found": "kanal topilmadi: nomini tekshiring va botni kanalga qo'shing",
                "not enough rights": "botda post joylash huquqi yo'q: kanalda botni admin qiling",
                "bot is not a member": "bot kanalga qo'shilmagan",
                "Unauthorized": "bot tokeni noto'g'ri"}
        for k, v in hint.items():
            if k.lower() in desc.lower():
                desc += f" ({v})"
        raise TgError(f"Telegram: {desc}")
    return d["result"]


def tekshir(brand=None):
    """Bot va kanalni tekshiradi: bot kimligi, kanal nomi, bot admin va post huquqi bormi."""
    me = _api("getMe", brand)
    k = _kanal(brand)
    chat = _api("getChat", brand, {"chat_id": k})
    mem = _api("getChatMember", brand, {"chat_id": k, "user_id": me["id"]})
    admin = mem.get("status") in ("administrator", "creator")
    post = admin and (mem.get("status") == "creator" or mem.get("can_post_messages", False))
    return {"bot": "@" + me.get("username", ""), "kanal": chat.get("title"), "kanal_id": chat.get("id"),
            "username": chat.get("username"), "admin": admin, "post_huquqi": post,
            "obunachilar": _safe(lambda: _api("getChatMemberCount", brand, {"chat_id": k}))}


def _safe(fn):
    try:
        return fn()
    except Exception:  # noqa: BLE001
        return None


def caption(nat, cfg):
    p = nat.get("post") or {}
    title = (p.get("sarlavha") or nat.get("nom") or "").strip()
    tags = " ".join(p.get("heshteglar") or [])
    body = (p.get("matn") or "").strip()
    head = f"<b>{html.escape(title, quote=False)}</b>\n\n" if title else ""
    tail = f"\n\n{html.escape(tags, quote=False)}" if tags else ""
    room = CAPTION - len(head) - len(tail) - 2
    if len(body) > room:
        body = body[:max(0, room - 1)].rsplit(" ", 1)[0] + "…"
    return (head + html.escape(body, quote=False) + tail).strip()


def _video_file(folder, nat, tmpdir, max_mb=None):
    max_mb = max_mb or MAX_MB
    v = folder / (nat.get("video") or "reels.mp4")
    if v.stat().st_size <= max_mb * 1e6:
        return v
    # 50 MB dan katta: Telegram uchun siqamiz (bitrate ni uzunlikka qarab hisoblaymiz)
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(v)],
                               capture_output=True, text=True).stdout.strip() or 60)
    kbps = int((max_mb - 3) * 8000 / dur) - 128
    out = Path(tmpdir) / "telegram.mp4"
    subprocess.run(["nice", "-n", "10", "ffmpeg", "-y", "-loglevel", "error", "-i", str(v), "-c:v", "libx264", "-b:v", f"{kbps}k",
                    "-maxrate", f"{kbps}k", "-bufsize", f"{kbps * 2}k", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(out)],
                   check=True)
    return out


def post(papka, brand=None):
    """Videoni hozir kanalga joylaydi. Faqat tasdiqlangan video."""
    import tempfile
    from modules import tasdiq
    try:
        tasdiq.talab(papka, brand)
    except tasdiq.TasdiqError as e:
        raise TgError(str(e))
    cfg = config.load(brand)
    folder = config.video_dir(cfg) / "tayyor" / Path(papka).name
    nat = json.load(open(folder / "natija.json"))
    k = _kanal(brand)
    with tempfile.TemporaryDirectory() as tmp:
        vfile = _video_file(folder, nat, tmp)
        info = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:format=duration",
                               "-of", "json", str(vfile)], capture_output=True, text=True).stdout
        meta = json.loads(info or "{}")
        s = (meta.get("streams") or [{}])[0]
        files = {"video": vfile}
        if (folder / "muqova.jpg").exists():   # Telegram muqovasi: JPEG, 320px gacha, 200 KB gacha
            th = Path(tmp) / "thumb.jpg"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(folder / "muqova.jpg"), "-vf", "scale=320:320:force_original_aspect_ratio=decrease",
                            "-q:v", "5", str(th)], check=False)
            if th.exists():
                files["thumbnail"] = th
        res = _api("sendVideo", brand, {
            "chat_id": k, "caption": caption(nat, cfg), "parse_mode": "HTML", "supports_streaming": "true",
            "width": s.get("width", ""), "height": s.get("height", ""),
            "duration": int(float((meta.get("format") or {}).get("duration") or 0)),
        }, files, timeout=600)
    chat = res.get("chat") or {}
    link = f"https://t.me/{chat['username']}/{res['message_id']}" if chat.get("username") else None
    nat["telegram"] = {"message_id": res["message_id"], "kanal": chat.get("title") or k, "havola": link,
                       "vaqt": datetime.datetime.now().isoformat(timespec="minutes")}
    json.dump(nat, open(folder / "natija.json", "w"), ensure_ascii=False, indent=1)
    return {"papka": folder.name, "havola": link, "message_id": res["message_id"]}


# ---------------------------------------------------------------- navbat
def _next_slot(cfg, taken):
    times = sorted(cfg["telegram"].get("kanal_vaqtlari") or ["19:00"])
    now = datetime.datetime.now()
    for day in range(0, 60):
        d = (now + datetime.timedelta(days=day)).date()
        for t in times:
            hh, mm = map(int, t.split(":"))
            slot = datetime.datetime.combine(d, datetime.time(hh, mm))
            if slot > now and slot.isoformat(timespec="minutes") not in taken:
                return slot.isoformat(timespec="minutes")
    return (now + datetime.timedelta(minutes=5)).isoformat(timespec="minutes")


def enqueue(papka, brand=None, at=None):
    from modules import tasdiq
    try:
        tasdiq.talab(papka, brand)
    except tasdiq.TasdiqError as e:
        raise TgError(str(e))
    _kanal(brand)
    cfg = config.load(brand)
    nat = json.load(open(config.video_dir(cfg) / "tayyor" / Path(papka).name / "natija.json"))
    title = ((nat.get("post") or {}).get("sarlavha") or nat.get("nom") or papka).strip()

    def add(st):
        q = st.setdefault("telegram_navbat", [])
        if any(x["papka"] == papka and x["holat"] in ("kutmoqda", "joylandi") for x in q):
            return None
        item = {"id": uuid.uuid4().hex[:8], "papka": papka, "sarlavha": title, "holat": "kutmoqda",
                "vaqt": at or _next_slot(cfg, {x["vaqt"] for x in q if x["holat"] == "kutmoqda"})}
        q.append(item)
        return item
    return config.update_state(add, brand)


def process_due(brand=None, force_id=None):
    if not config.secrets(brand).get("telegram_bot_token") or not config.load(brand)["telegram"].get("kanal"):
        return
    now = datetime.datetime.now().isoformat(timespec="minutes")
    due = [x for x in config.state(brand).get("telegram_navbat", [])
           if x["holat"] == "kutmoqda" and (x["id"] == force_id or (not force_id and x["vaqt"] <= now))]
    for item in due:
        def mark(st, **kw):
            for x in st.get("telegram_navbat", []):
                if x["id"] == item["id"]:
                    x.update(kw)
        try:
            config.update_state(lambda st: mark(st, holat="joylanmoqda"), brand)
            r = post(item["papka"], brand)
            config.update_state(lambda st: mark(st, holat="joylandi", havola=r["havola"],
                                                joylandi=datetime.datetime.now().isoformat(timespec="minutes")), brand)
            notify.log(f"Telegram kanal ✅ {item['sarlavha']}: {r['havola'] or ''}", brand)
            notify.mac("Telegram kanal ✅", item["sarlavha"])
        except Exception as e:  # noqa: BLE001
            config.update_state(lambda st: mark(st, holat="xato", xato=str(e)[:500]), brand)
            notify.send("Telegram kanal ❌", f"{item['sarlavha']}: {e}", brand)
