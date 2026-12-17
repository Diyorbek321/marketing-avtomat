"""Fon rejalashtiruvchisi: server ichida alohida oqimda har daqiqa ishlaydi.

  - zavoddan yangi video chiqsa: (YouTube avto yoqilgan bo'lsa) navbatga qo'yadi
  - YouTube navbatidagi vaqti kelgan videolarni yuklaydi
  - har kuni belgilangan soatda: Meta hisobot + AI tahlil (+ avto-qoidalar)
  - har soatda: avto-qoidalar (yoqilgan bo'lsa)
  - har hafta belgilangan kunda: kontent reja
"""
import datetime, os, re, json, subprocess, sys, threading, time, traceback
from pathlib import Path

from core import config, notify

ROOT = Path(__file__).resolve().parent
from modules import instagram, kontent, meta, sifat, tahlil, telegram_kanal, tg_bot, youtube, zaxira

RETRY_MIN = 60


def _due_daily(st, key, hhmm, now):
    """Bugun shu vazifa bajarilmagan va soati kelgan bo'lsa True. Xatodan keyin 60 daqiqa kutadi."""
    hh, mm = map(int, hhmm.split(":"))
    if now < now.replace(hour=hh, minute=mm, second=0, microsecond=0):
        return False
    if st.get(key) == now.date().isoformat():
        return False
    last_try = st.get(key + "_urinish")
    return not (last_try and (now - datetime.datetime.fromisoformat(last_try)).total_seconds() < RETRY_MIN * 60)


def _attempt(key, fn, brand):
    now = datetime.datetime.now()
    config.update_state(lambda s: s.__setitem__(key + "_urinish", now.isoformat(timespec="seconds")), brand)
    try:
        fn()
        config.update_state(lambda s: s.__setitem__(key, now.date().isoformat()), brand)
    except Exception as e:  # noqa: BLE001
        notify.send("Rejalashtiruvchi ❌", f"{key}: {e}", brand)


def tick(brand=None):
    cfg = config.load(brand)
    sec = config.secrets(brand)
    st = config.state(brand)
    now = datetime.datetime.now()
    vdir = config.video_dir(cfg)

    # 1) yangi tayyor videolar
    seen = set(st.get("korilgan_videolar", []))
    new = [p.parent.name for p in sorted((vdir / "tayyor").glob("*/natija.json")) if p.parent.name not in seen]
    # Yangi videolar avtomatik e'lon qilinmaydi: avval panelda tasdiqlanadi (modules/tasdiq.py).
    # YouTube avto-yuklash yoqilgan bo'lsa, video tasdiqlangan zahoti navbatga tushadi.
    if new:
        config.update_state(lambda s: s.setdefault("korilgan_videolar", []).extend(new), brand)
        for papka in new:   # sifat nazorati, keyin egasiga Telegramda ✅/❌ bilan
            try:
                res = sifat.papka_tekshir(papka, brand)
                if res["baho"] == "xato":
                    notify.log(f"Sifat nuqsoni: {papka}: {'; '.join(res['xatolar'])}", brand)
            except Exception as e:  # noqa: BLE001
                notify.log(f"Sifat tekshiruvi ishlamadi ({papka}): {e}", brand)
            if cfg["telegram"].get("tasdiq", True) and tg_bot.tayyormi(brand):
                try:
                    tg_bot.tasdiqqa_yubor(papka, brand)
                except Exception as e:  # noqa: BLE001
                    notify.log(f"Telegram tasdiqqa yuborilmadi ({papka}): {e}", brand)

    # 2) YouTube navbati
    youtube.process_due(brand)
    telegram_kanal.process_due(brand)

    # 2b) tahlil: kunlik kesim (o'sishni hisoblash uchun) va haftalik hisobot egaga
    if sec.get("youtube_refresh_token") and st.get("tahlil_kesim") != now.date().isoformat():
        if tahlil.kesim(brand):
            config.update_state(lambda s: s.__setitem__("tahlil_kesim", now.date().isoformat()), brand)
    th = cfg.get("tahlil") or {}
    week = f"{now.isocalendar()[0]}-W{now.isocalendar()[1]:02d}"
    if th.get("haftalik", True) and tg_bot.tayyormi(brand) and now.weekday() == int(th.get("kun", 0)) \
            and now.strftime("%H:%M") >= th.get("vaqt", "09:00") and st.get("tahlil_hafta") != week:
        config.update_state(lambda s: s.__setitem__("tahlil_hafta", week), brand)
        try:
            tg_bot.egaga(tahlil.matn(tahlil.hisobot(brand)), brand)
        except Exception as e:  # noqa: BLE001
            notify.log(f"Haftalik hisobot yuborilmadi: {e}", brand)
        if sec.get("meta_token") and cfg["meta"].get("instagram_id"):
            def ig_hafta(b=brand):   # AI tahlil bir necha daqiqa oladi: rejalashtiruvchini to'xtatmasin
                try:
                    tg_bot.egaga(instagram.matn(instagram.tahlil(b)), b)
                except Exception as e:  # noqa: BLE001
                    notify.log(f"Instagram haftalik tahlil ishlamadi: {e}", b)
            threading.Thread(target=ig_hafta, daemon=True, name="ig-tahlil").start()

    # 3) Meta kunlik hisobot
    if sec.get("meta_token") and cfg["meta"].get("ad_account_id") and cfg["meta"].get("kunlik_hisobot"):
        if _due_daily(st, "meta_oxirgi_hisobot", cfg["meta"].get("hisobot_vaqti", "09:00"), now):
            _attempt("meta_oxirgi_hisobot", lambda: meta.report(brand), brand)

    # 4) avto-qoidalar (soatiga bir marta)
    if sec.get("meta_token") and cfg["meta"].get("avto_qoidalar"):
        last = st.get("meta_qoida_vaqt")
        if not last or (now - datetime.datetime.fromisoformat(last)).total_seconds() > 3600:
            config.update_state(lambda s: s.__setitem__("meta_qoida_vaqt", now.isoformat(timespec="seconds")), brand)
            try:
                meta.auto_rules(brand)
            except Exception as e:  # noqa: BLE001
                notify.log(f"Avto-qoidalar xatosi: {e}", brand)

    # 5) haftalik kontent reja
    k = cfg["kontent"]
    if k.get("haftalik") and now.weekday() == int(k.get("kun", 0)):
        week = f"{now.isocalendar()[0]}-W{now.isocalendar()[1]:02d}"
        if st.get("kontent_hafta") != week and _due_daily(st, "kontent_kun", k.get("vaqt", "08:00"), now):
            def run():
                kontent.week_plan(brand)
                config.update_state(lambda s: s.__setitem__("kontent_hafta", week), brand)
            _attempt("kontent_kun", run, brand)


    # 6) avto-video: soatiga bir marta alohida jarayonda (render daqiqalab davom etadi, rejalashtiruvchini to'xtatmasin)
    last = st.get("avtovideo_tekshiruv")
    if not last or (now - datetime.datetime.fromisoformat(last)).total_seconds() > 3600:
        config.update_state(lambda s: s.__setitem__("avtovideo_tekshiruv", now.isoformat(timespec="seconds")), brand)
        if not (vdir / "ish" / ".avtovideo.lock").exists():
            subprocess.Popen([sys.executable, "-m", "modules.avtovideo", "--avto"] + (["--brand", brand] if brand else []),
                             cwd=str(ROOT), stdout=open(config.brand_dir(brand) / "avtovideo.log", "a"),
                             stderr=subprocess.STDOUT, start_new_session=True, preexec_fn=lambda: os.nice(10))


    # 7) kunlik zaxira (iCloud) va ElevenLabs limiti (soatiga bir marta)
    if zaxira.kerakmi(brand) and now.hour >= 3:
        try:
            zaxira.qil(brand)
        except Exception as e:  # noqa: BLE001
            config.update_state(lambda s: s.__setitem__("zaxira_oxirgi", now.isoformat(timespec="seconds")), brand)
            notify.send("Zaxira ❌", f"Kunlik zaxira olinmadi: {str(e)[:200]}", brand)
    if sec.get("elevenlabs_key"):
        ob = st.get("ovoz_obuna") or {}
        if not ob.get("vaqt") or (now - datetime.datetime.fromisoformat(ob["vaqt"])).total_seconds() > 3600:
            try:
                from modules import ovoz
                o = ovoz.obuna(brand); o["vaqt"] = now.isoformat(timespec="seconds")
                config.update_state(lambda s: s.__setitem__("ovoz_obuna", o), brand)
            except Exception:  # noqa: BLE001
                pass


    # 8) tunnel manzili o'zgargan bo'lsa (bepul tunnel Mac qayta yonganda yangi manzil oladi): panelga yozib, xabar beramiz
    tlog = Path.home() / "Library" / "Logs" / "marketing-tunnel.log"
    if tlog.exists():
        urls = re.findall(r"https://[a-z0-9-]+\.trycloudflare\.com", tlog.read_text(errors="ignore")[-20000:])
        if urls and urls[-1] != (cfg["ai_office"].get("tashqi_manzil") or "").rstrip("/"):
            c = config.load(brand); c["ai_office"]["tashqi_manzil"] = urls[-1]; config.save(c, brand)
            notify.send("AI Office: tunnel manzili o'zgardi",
                        f"Yangi MCP manzil: {urls[-1]}/mcp\nAI Office sozlamasida eski manzilni shu bilan almashtiring.", brand)


def loop(stop: threading.Event, interval=60):
    while not stop.is_set():
        for b in config.list_brands() or [config.DEFAULT_BRAND]:
            try:
                tick(b)
            except Exception:  # noqa: BLE001
                notify.log("Rejalashtiruvchi xatosi:\n" + traceback.format_exc(), b)
        stop.wait(interval)


def start():
    ev = threading.Event()
    threading.Thread(target=loop, args=(ev,), daemon=True, name="scheduler").start()
    return ev
