"""Tasdiqlash oqimi: hech bir video odam ko'rmasdan e'longa yoki reklamaga chiqmaydi.

Holatlar (natija.json -> "holat"): yangi (tekshirish kerak) | tasdiqlangan | rad (chiqarilmaydi).
YouTube navbati va Meta reklama qoralamasi faqat "tasdiqlangan" videolar uchun ishlaydi (panel, jadval va AI Office uchun bir xil).
"""
import datetime, json
from pathlib import Path

from core import config, notify

HOLATLAR = {"yangi": "Tekshirish kerak", "tasdiqlangan": "Tasdiqlangan", "rad": "Rad etilgan"}


class TasdiqError(Exception):
    pass


def holat(nat):
    return nat.get("holat") if nat.get("holat") in HOLATLAR else "yangi"


def talab(papka, brand=None):
    """E'lon qilishdan oldin chaqiriladi: video tasdiqlanmagan bo'lsa xato."""
    f = config.video_dir(config.load(brand)) / "tayyor" / Path(papka).name / "natija.json"
    h = holat(json.load(open(f)))
    if h != "tasdiqlangan":
        raise TasdiqError("Video hali tasdiqlanmagan: avval panelda ko'rib, ✅ Tasdiqlash tugmasini bosing."
                          if h == "yangi" else "Video rad etilgan: e'lon qilinmaydi.")


def ozgartir(papka, yangi, brand=None, kim="panel"):
    if yangi not in HOLATLAR:
        raise TasdiqError("Noma'lum holat")
    cfg = config.load(brand)
    f = config.video_dir(cfg) / "tayyor" / Path(papka).name / "natija.json"
    nat = json.load(open(f))
    nat["holat"] = yangi
    nat["holat_vaqti"] = datetime.datetime.now().isoformat(timespec="seconds")
    json.dump(nat, open(f, "w"), ensure_ascii=False, indent=1)
    notify.log(f"Video {HOLATLAR[yangi].lower()}: {f.parent.name} ({kim})", brand)
    res = {"papka": f.parent.name, "holat": yangi}
    if yangi == "tasdiqlangan" and cfg["youtube"].get("avto") and config.secrets(brand).get("youtube_refresh_token"):
        from modules import youtube   # avto-yuklash yoqilgan bo'lsa, tasdiqlangan zahoti navbatga
        try:
            it = youtube.enqueue(f.parent.name, brand)
            if it:
                res["youtube"] = it["vaqt"]
        except Exception as e:  # noqa: BLE001
            res["youtube_xato"] = str(e)[:200]
    tg = cfg["telegram"]
    if yangi == "tasdiqlangan" and tg.get("kanal_avto") and tg.get("kanal") and config.secrets(brand).get("telegram_bot_token"):
        from modules import telegram_kanal   # kanalga avto-post yoqilgan bo'lsa, navbatga
        try:
            it = telegram_kanal.enqueue(f.parent.name, brand)
            if it:
                res["telegram"] = it["vaqt"]
        except Exception as e:  # noqa: BLE001
            res["telegram_xato"] = str(e)[:200]
    return res
