"""Telegram bot: egasiga yangi videoni ✅/❌ tugmalari bilan yuboradi va tugma bosilganda tasdiqlaydi.

Oqim: zavod/avto-video video chiqaradi → rejalashtiruvchi sifatini tekshiradi → bot videoni egasiga yuboradi →
egasi «✅ Chiqarish» bosadi → tasdiq.ozgartir() → YouTube va Telegram kanal navbatiga tushadi (avto yoqilgan bo'lsa).

Xavfsizlik: tugma va buyruqlar FAQAT maxfiy telegram_chat_id dagi chatdan qabul qilinadi. Chat ID bo'sh bo'lsa,
botga /start yozgan odam «kutilayotgan» bo'lib turadi; uni panelda egasi o'zi «Ulash» bilan tasdiqlaydi.
Bot boshqa joyda (webhook yoki boshqa dastur) ishlatilsa getUpdates 409 beradi: har brend uchun alohida bot kerak.

Relay rejimi (Shanghai): o'z bot o'rniga Eduly serveridagi «Shanghai Assistant» bot ishlatiladi. Bot webhook bilan
serverda turadi, shuning uchun video POST /api/telegram/marketing/video ga yuboriladi, egasining (SUPER_ADMIN)
tugma bosishi serverda navbatga yoziladi va bu yerdan har 20 soniyada /qarorlar orqali olinadi.
Yoqiladi: maxfiy «relay_secret» (server env MARKETING_RELAY_SECRET bilan bir xil) + eduly.api_url.

Buyruqlar: /start · /navbat (tekshirilmagan videolarni qayta yuborish) · /hisobot (haftalik tahlil) · /yordam
"""
import datetime, html, json, mimetypes, tempfile, threading, time, traceback, urllib.error, urllib.request, uuid, zlib
from pathlib import Path

from core import config, notify, xarajat
from modules import sifat, tasdiq, telegram_kanal

TgError = telegram_kanal.TgError


def _api(method, brand=None, fields=None, files=None, timeout=60):
    return telegram_kanal._api(method, brand, fields, files, timeout)


def _chat(brand=None):
    return str(config.secrets(brand).get("telegram_chat_id") or "").strip()


# ---------------------------------------------------------------- relay (Eduly «Shanghai Assistant» bot)
def relay_yoqilgan(brand=None):
    return bool(config.secrets(brand).get("relay_secret") and (config.load(brand).get("eduly") or {}).get("api_url"))


def _relay(path, brand=None, fields=None, files=None, method="POST", timeout=60):
    base = config.load(brand)["eduly"]["api_url"].rstrip("/")
    url = f"{base}/api/telegram/marketing/{path}"
    hdr = {"X-Marketing-Secret": config.secrets(brand)["relay_secret"], "User-Agent": "marketing-avtomat"}
    data = None
    if files is not None:
        boundary = uuid.uuid4().hex
        body = bytearray()
        for k, v in (fields or {}).items():
            body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
        for k, p in files.items():
            ct = mimetypes.guess_type(str(p))[0] or "application/octet-stream"
            body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"; filename=\"{Path(p).name}\"\r\n"
                     f"Content-Type: {ct}\r\n\r\n").encode() + Path(p).read_bytes() + b"\r\n"
        body += f"--{boundary}--\r\n".encode()
        data, hdr["Content-Type"] = bytes(body), f"multipart/form-data; boundary={boundary}"
    elif method == "POST":
        data, hdr["Content-Type"] = json.dumps(fields or {}).encode(), "application/json"
    req = urllib.request.Request(url, data=data, headers=hdr, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = json.load(r)
        # Eduly server javoblarni {"success", "data", "error"} qobig'iga o'raydi
        if isinstance(d, dict) and "success" in d and "data" in d:
            if not d.get("success"):
                raise TgError(f"Relay: {d.get('error') or 'server xatosi'}")
            d = d["data"]
        return d
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise TgError("Relay: server javob bermadi (404) — kalit noto'g'ri yoki serverda MARKETING_RELAY_SECRET o'rnatilmagan")
        raise TgError(f"Relay HTTP {e.code}: {e.read()[:200].decode(errors='replace')}")
    except urllib.error.URLError as e:
        raise TgError(f"Relay: serverga ulanib bo'lmadi ({e.reason})")


def tayyormi(brand=None):
    if relay_yoqilgan(brand):
        return True
    sec = config.secrets(brand)
    return bool(sec.get("telegram_bot_token") and sec.get("telegram_chat_id"))


def egaga(text, brand=None, **kw):
    """Egasiga oddiy xabar (HTML)."""
    if relay_yoqilgan(brand):
        return _relay("xabar", brand, {"text": text[:4000]})
    if not tayyormi(brand):
        return None
    return _api("sendMessage", brand, {"chat_id": _chat(brand), "text": text[:4000], "parse_mode": "HTML",
                                       "disable_web_page_preview": True, **kw})


def _h(papka):
    return f"{zlib.crc32(papka.encode()):08x}"


def _tayyor(brand=None):
    return config.video_dir(config.load(brand)) / "tayyor"


def tannarx(papka, nat, brand=None):
    t = nat.get("tannarx")
    if not t:
        t = xarajat.video_tannarxi(nat.get("ish") or papka, brand)
    return t if t and t.get("chaqiruvlar") else None


def _caption(papka, nat, brand=None, holat_qator=""):
    p = nat.get("post") or {}
    e = lambda s: html.escape(str(s or ""), quote=False)  # noqa: E731
    t = tannarx(papka, nat, brand)
    meta = " · ".join(x for x in [
        f"{nat.get('reels_soniya')} s" if nat.get("reels_soniya") else "",
        f"tannarx ${t['jami_usd']:.2f}" if t else "",
        nat.get("manba") or ""] if x)
    body = (p.get("matn") or "").strip()
    parts = [holat_qator or "🎞 <b>Yangi video — tekshiring</b>",
             f"<b>{e(p.get('sarlavha') or papka)}</b>", e(meta), e(sifat.qisqa(nat.get("sifat")))]
    head = "\n".join(x for x in parts if x)
    room = 1000 - len(head)
    if body and room > 80:
        body = body if len(body) <= room else body[:room - 1].rsplit(" ", 1)[0] + "…"
        head += "\n\n" + e(body)
    return head[:1024]


def _tugmalar(h):
    return {"inline_keyboard": [[{"text": "✅ Chiqarish", "callback_data": f"ok:{h}"},
                                 {"text": "❌ Rad etish", "callback_data": f"rad:{h}"}]]}


def tasdiqqa_yubor(papka, brand=None, qayta=False):
    """Videoni egasiga tugmalar bilan yuboradi. Sifat tekshirilmagan bo'lsa, avval tekshiradi."""
    folder = _tayyor(brand) / Path(papka).name
    nf = folder / "natija.json"
    nat = json.load(open(nf))
    if tasdiq.holat(nat) != "yangi":
        return {"otkazildi": "allaqachon " + tasdiq.HOLATLAR[tasdiq.holat(nat)].lower()}
    if nat.get("tg_yuborildi") and not qayta:
        return {"otkazildi": "allaqachon yuborilgan"}
    if not nat.get("sifat"):
        nat["sifat"] = sifat.papka_tekshir(folder.name, brand)
        nat = json.load(open(nf))
    h = _h(folder.name)
    cap = _caption(folder.name, nat, brand)
    vf = sifat.video_fayl(folder)
    if relay_yoqilgan(brand):
        with tempfile.TemporaryDirectory() as tmp:
            files = {}
            if vf:
                # server nginx 25 MB gacha qabul qiladi: kattasini siqamiz
                files["video"] = telegram_kanal._video_file(folder, dict(nat, video=vf.name), tmp, max_mb=23)
                if (folder / "muqova.jpg").exists():
                    files["thumbnail"] = folder / "muqova.jpg"
            res = _relay("video", brand, {"h": h, "papka": folder.name, "caption": cap}, files, timeout=600)
        if not res.get("ok"):
            raise TgError("Relay: video hech kimga yetmadi — Shanghai Assistant botga direktor (SUPER_ADMIN) ulanganmi?")
        msg = {"message_id": 0}
    else:
      with tempfile.TemporaryDirectory() as tmp:
        if vf:
            nat2 = dict(nat, video=vf.name)
            fields = {"chat_id": _chat(brand), "caption": cap, "parse_mode": "HTML", "supports_streaming": "true",
                      "reply_markup": json.dumps(_tugmalar(h))}
            files = {"video": telegram_kanal._video_file(folder, nat2, tmp)}
            if (folder / "muqova.jpg").exists():
                files["thumbnail"] = folder / "muqova.jpg"
            msg = _api("sendVideo", brand, fields, files, timeout=600)
        else:
            msg = _api("sendMessage", brand, {"chat_id": _chat(brand), "text": cap, "parse_mode": "HTML",
                                              "reply_markup": _tugmalar(h)})
    config.update_state(lambda s: s.setdefault("tg_tasdiq", {}).__setitem__(
        h, {"papka": folder.name, "msg": msg["message_id"], "vaqt": datetime.datetime.now().isoformat(timespec="seconds")}), brand)
    nat = json.load(open(nf))
    nat["tg_yuborildi"] = datetime.datetime.now().isoformat(timespec="seconds")
    json.dump(nat, open(nf, "w"), ensure_ascii=False, indent=1)
    notify.log(f"Telegram: tasdiqqa yuborildi — {folder.name}", brand)
    return {"yuborildi": folder.name, "msg": msg["message_id"]}


def kutayotganlar(brand=None):
    out = []
    for nf in sorted(_tayyor(brand).glob("*/natija.json")):
        try:
            nat = json.load(open(nf))
        except (OSError, json.JSONDecodeError):
            continue
        if tasdiq.holat(nat) == "yangi":
            out.append(nf.parent.name)
    return out


# ---------------------------------------------------------------- yangilanishlar
def _qaror_qatori(amal, res):
    if amal != "ok":
        return "❌ <b>Rad etildi</b> — e'lon qilinmaydi"
    qator = "✅ <b>Tasdiqlandi</b>"
    if res.get("youtube"):
        qator += f"\n▶️ YouTube: {res['youtube'].replace('T', ' ')[:16]}"
    if res.get("telegram"):
        qator += f"\n✈️ Telegram kanal: {res['telegram'].replace('T', ' ')[:16]}"
    if res.get("youtube_xato"):
        qator += f"\n⚠️ YouTube: {html.escape(res['youtube_xato'][:150])}"
    if res.get("telegram_xato"):
        qator += f"\n⚠️ Kanal: {html.escape(res['telegram_xato'][:150])}"
    if not any(k in res for k in ("youtube", "telegram", "youtube_xato", "telegram_xato")):
        qator += "\n(avto-joylash o'chiq: panelda qo'lda navbatga qo'ying)"
    return qator


def relay_poll(brand=None):
    """Serverdagi yangi qarorlarni olib bajaradi va natijani xabar ostiga yozdiradi."""
    keyin = int(config.state(brand).get("relay_keyin") or 0)
    qs = _relay(f"qarorlar?keyin={keyin}", brand, method="GET", timeout=30).get("qarorlar") or []
    for q in qs:
        config.update_state(lambda s, i=q["id"]: s.__setitem__("relay_keyin", i), brand)
        if not (_tayyor(brand) / Path(q["papka"]).name / "natija.json").exists():
            continue   # boshqa brend yoki o'chirilgan video
        try:
            res = tasdiq.ozgartir(Path(q["papka"]).name, "tasdiqlangan" if q["amal"] == "ok" else "rad", brand,
                                  kim=f"telegram: {q.get('kim') or 'direktor'}")
            qator = _qaror_qatori(q["amal"], res)
        except (tasdiq.TasdiqError, OSError) as e:
            qator = f"⚠️ <b>Bajarilmadi:</b> {html.escape(str(e)[:200])}"
        notify.log(f"Telegram (Shanghai Assistant): {q['papka']} — {'tasdiqlandi' if q['amal'] == 'ok' else 'rad etildi'}", brand)
        try:
            _relay("natija", brand, {"h": q["h"], "qator": qator[:600]})
        except TgError as e:
            notify.log(f"Relay natija yozilmadi: {e}", brand)
    return len(qs)


def _javob(cq, brand):
    data = cq.get("data") or ""
    msg = cq.get("message") or {}
    if str((msg.get("chat") or {}).get("id")) != _chat(brand):
        return _api("answerCallbackQuery", brand, {"callback_query_id": cq["id"], "text": "Ruxsat yo'q"})
    amal, _, h = data.partition(":")
    it = (config.state(brand).get("tg_tasdiq") or {}).get(h)
    if amal not in ("ok", "rad") or not it:
        return _api("answerCallbackQuery", brand, {"callback_query_id": cq["id"], "text": "Bu video topilmadi (eski xabar)"})
    kim = (cq.get("from") or {}).get("first_name") or "telegram"
    try:
        res = tasdiq.ozgartir(it["papka"], "tasdiqlangan" if amal == "ok" else "rad", brand, kim=f"telegram: {kim}")
    except (tasdiq.TasdiqError, OSError) as e:
        return _api("answerCallbackQuery", brand, {"callback_query_id": cq["id"], "text": str(e)[:180], "show_alert": True})
    qator = _qaror_qatori(amal, res)
    javob = "Tasdiqlandi ✅" if amal == "ok" else "Rad etildi"
    _api("answerCallbackQuery", brand, {"callback_query_id": cq["id"], "text": javob})
    try:
        nat = json.load(open(_tayyor(brand) / it["papka"] / "natija.json"))
        cap = _caption(it["papka"], nat, brand, holat_qator=qator)
        method = "editMessageCaption" if (msg.get("video") or msg.get("document")) else "editMessageText"
        key = "caption" if method == "editMessageCaption" else "text"
        _api(method, brand, {"chat_id": _chat(brand), "message_id": msg["message_id"], key: cap, "parse_mode": "HTML",
                             "reply_markup": {"inline_keyboard": []}})
    except Exception as e:  # noqa: BLE001
        notify.log(f"Telegram: xabarni yangilab bo'lmadi: {e}", brand)


YORDAM = ("Men <b>Marketing Avtomat</b> botiman.\n"
          "• Yangi video tayyor bo'lsa, sizga yuboraman: ✅ bossangiz e'longa chiqadi, ❌ bossangiz chiqmaydi.\n"
          "• /navbat — tekshirilmagan videolarni qayta yuborish\n"
          "• /hisobot — oxirgi 7 kun tahlili")


def _xabar(m, brand):
    chat = str((m.get("chat") or {}).get("id"))
    text = (m.get("text") or "").strip()
    cmd = text.split()[0].split("@")[0].lower() if text.startswith("/") else ""
    if not _chat(brand):
        if cmd == "/start" and (m.get("chat") or {}).get("type") == "private":
            u = m.get("from") or {}
            config.update_state(lambda s: s.__setitem__("tg_kutilayotgan", {
                "id": chat, "ism": " ".join(x for x in [u.get("first_name"), u.get("last_name")] if x),
                "username": u.get("username"), "vaqt": datetime.datetime.now().isoformat(timespec="seconds")}), brand)
            _api("sendMessage", brand, {"chat_id": chat, "text": "Salom! Ulash uchun panelda Sozlamalar → Telegram → «Ulash» tugmasini bosing."})
        return
    if chat != _chat(brand):
        if cmd == "/start":
            _api("sendMessage", brand, {"chat_id": chat, "text": "Bu bot faqat brend egasi uchun ishlaydi."})
        return
    if cmd in ("/start", "/yordam", "/help"):
        egaga(YORDAM, brand)
    elif cmd == "/navbat":
        ps = kutayotganlar(brand)
        if not ps:
            return egaga("Tekshirilmagan video yo'q ✅", brand)
        egaga(f"{len(ps)} ta video tekshirilmagan, yuboryapman…", brand)
        for p in ps[:10]:
            try:
                tasdiqqa_yubor(p, brand, qayta=True)
            except Exception as e:  # noqa: BLE001
                egaga(f"⚠️ {html.escape(p)}: {html.escape(str(e)[:200])}", brand)
    elif cmd == "/hisobot":
        from modules import tahlil
        egaga(tahlil.matn(tahlil.hisobot(brand)), brand)


def poll_once(brand=None, timeout=25):
    st = config.state(brand)
    ups = _api("getUpdates", brand, {"offset": int(st.get("tg_offset") or 0), "timeout": timeout,
                                     "allowed_updates": ["message", "callback_query"]}, timeout=timeout + 15)
    for u in ups:
        config.update_state(lambda s: s.__setitem__("tg_offset", u["update_id"] + 1), brand)
        try:
            if u.get("callback_query"):
                _javob(u["callback_query"], brand)
            elif u.get("message"):
                _xabar(u["message"], brand)
        except Exception:  # noqa: BLE001
            notify.log("Telegram bot xatosi:\n" + traceback.format_exc()[-1500:], brand)
    return len(ups)


def ulash(brand=None):
    """Panel: /start yozgan odamni egasi sifatida saqlaydi."""
    k = config.state(brand).get("tg_kutilayotgan")
    if not k:
        raise TgError("Hali hech kim botga /start yozmagan. Telegramda botni ochib /start bosing va 5 soniya kuting.")
    config.save_secrets({"telegram_chat_id": k["id"]}, brand)
    config.update_state(lambda s: s.pop("tg_kutilayotgan", None), brand)
    egaga("✅ Ulandi! Endi yangi videolar shu yerga keladi.\n\n" + YORDAM, brand)
    notify.log(f"Telegram bot egaga ulandi: {k.get('ism')} (@{k.get('username')})", brand)
    return {"ok": True, "ism": k.get("ism")}


def bot_info(brand=None):
    if relay_yoqilgan(brand):
        return {"username": "Shanghai Assistant (Eduly server)", "nom": "relay", "chat": True, "relay": True, "kutilayotgan": None}
    me = _api("getMe", brand)
    return {"username": me.get("username"), "nom": me.get("first_name"), "chat": bool(_chat(brand)),
            "kutilayotgan": config.state(brand).get("tg_kutilayotgan")}


# ---------------------------------------------------------------- fon oqimi
def _loop(stop):
    xato_vaqt = {}
    while not stop.is_set():
        ishladi = False
        for b in config.list_brands() or [config.DEFAULT_BRAND]:
            relay = relay_yoqilgan(b)
            if not relay and not config.secrets(b).get("telegram_bot_token"):
                continue
            if time.time() < xato_vaqt.get(b, 0):
                continue
            ishladi = True
            try:
                if relay:
                    relay_poll(b)
                    xato_vaqt[b] = time.time() + 20
                else:
                    poll_once(b, timeout=20)
            except Exception as e:  # noqa: BLE001
                msg = str(e)
                pauza = 300 if ("409" in msg or "404" in msg or "Conflict" in msg or "Unauthorized" in msg) else 30
                if xato_vaqt.get(b + ":msg") != msg:
                    notify.log(f"Telegram bot: {msg[:300]}" + (" — bu token boshqa joyda ishlatilmoqda (webhook yoki boshqa dastur): "
                                                               "alohida bot oching" if pauza == 300 and "409" in msg else ""), b)
                    xato_vaqt[b + ":msg"] = msg
                xato_vaqt[b] = time.time() + pauza
        if not ishladi:
            stop.wait(15)


def start():
    ev = threading.Event()
    threading.Thread(target=_loop, args=(ev,), daemon=True, name="tg-bot").start()
    return ev
