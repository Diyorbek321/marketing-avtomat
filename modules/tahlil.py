"""Tahlil: qaysi video qancha ko'rildi, qanchaga tushdi va zanjir (yaratish → tasdiq → e'lon) qanday ishlayapti.

Manbalar:
  * YouTube Data API (youtube.readonly): kanal videolari, ko'rishlar, layklar, izohlar, obunachilar.
  * xarajat.jsonl: har bir videoning tannarxi va davr xarajati.
  * tayyor/*/natija.json: tasdiq holati va sifat bahosi.
  * holat.json -> tahlil_kunlik: kunlik kesim (jami ko'rish, obunachi), haftalik o'sishni shundan hisoblaymiz.
Telegram kanal ko'rishlari Bot API orqali berilmaydi, shuning uchun hisobotda yo'q.

Haftalik hisobot: rejalashtiruvchi har dushanba (tahlil.hisobot_kuni / hisobot_vaqti) egasiga Telegramda yuboradi.
"""
import datetime, json

from core import config, xarajat
from modules import tasdiq, youtube

KUNLIK_MAX = 120


def _yt_get(path, brand):
    tok = youtube.access_token(brand)
    return youtube._http(f"{youtube.API}/{path}", headers={"Authorization": f"Bearer {tok}"})


def _papka_xarita(brand):
    """YouTube video_id → tayyor papka (navbatdan va natija.json dagi youtube_id dan)."""
    m = {x["video_id"]: x["papka"] for x in config.state(brand).get("youtube_navbat", []) if x.get("video_id")}
    for nf in (config.video_dir(config.load(brand)) / "tayyor").glob("*/natija.json"):
        try:
            vid = json.load(open(nf)).get("youtube_id")
        except (OSError, json.JSONDecodeError):
            continue
        if vid:
            m.setdefault(vid, nf.parent.name)
    return m


def youtube_videolar(brand=None, n=50):
    ch = _yt_get("channels?part=contentDetails,statistics,snippet&mine=true", brand)["items"][0]
    up = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    ids = [it["contentDetails"]["videoId"] for it in
           _yt_get(f"playlistItems?part=contentDetails&playlistId={up}&maxResults={min(n, 50)}", brand).get("items", [])]
    vids = []
    if ids:
        d = _yt_get(f"videos?part=snippet,statistics,status,contentDetails&id={','.join(ids)}", brand)
        xarita = _papka_xarita(brand)
        for v in d.get("items", []):
            s = v.get("statistics", {})
            vids.append({"id": v["id"], "sarlavha": v["snippet"]["title"], "sana": v["snippet"]["publishedAt"][:10],
                         "korish": int(s.get("viewCount", 0)), "layk": int(s.get("likeCount", 0)),
                         "izoh": int(s.get("commentCount", 0)), "maxfiylik": v.get("status", {}).get("privacyStatus"),
                         "papka": xarita.get(v["id"])})
    st = ch.get("statistics", {})
    kanal = {"nom": ch["snippet"]["title"], "obunachi": int(st.get("subscriberCount", 0)),
             "jami_korish": int(st.get("viewCount", 0)), "video_soni": int(st.get("videoCount", 0))}
    return kanal, sorted(vids, key=lambda v: v["sana"], reverse=True)


def _tannarx(papka, brand):
    if not papka:
        return None
    try:
        nat = json.load(open(config.video_dir(config.load(brand)) / "tayyor" / papka / "natija.json"))
    except (OSError, json.JSONDecodeError):
        nat = {}
    t = nat.get("tannarx") or xarajat.video_tannarxi(nat.get("ish") or papka, brand)
    return t["jami_usd"] if t and t.get("chaqiruvlar") else None


def kesim(brand=None):
    """Kunlik kesimni yozadi (kuniga bir marta). Haftalik o'sish shundan olinadi."""
    try:
        kanal, _ = youtube_videolar(brand, 1)
    except Exception:  # noqa: BLE001
        return None
    bugun = datetime.date.today().isoformat()

    def f(s):
        k = s.setdefault("tahlil_kunlik", {})
        k[bugun] = {"korish": kanal["jami_korish"], "obunachi": kanal["obunachi"], "video": kanal["video_soni"]}
        for old in sorted(k)[:-KUNLIK_MAX]:
            k.pop(old)
    config.update_state(f, brand)
    return kanal


def hisobot(brand=None, kun=7):
    cfg = config.load(brand)
    bugun = datetime.date.today()
    boshi = bugun - datetime.timedelta(days=kun)
    out = {"davr": f"{boshi:%d.%m} – {bugun:%d.%m.%Y}", "kun": kun, "brend": cfg["brend_nomi"]}

    # YouTube
    if config.secrets(brand).get("youtube_refresh_token"):
        try:
            kanal, vids = youtube_videolar(brand)
            for v in vids:
                v["tannarx"] = _tannarx(v["papka"], brand)
            yangi = [v for v in vids if v["sana"] >= boshi.isoformat()]
            kes = config.state(brand).get("tahlil_kunlik", {})
            eski = next((kes[d] for d in sorted(kes) if d >= boshi.isoformat()), None)
            out["youtube"] = {
                "kanal": kanal, "videolar": vids,
                "davr_videolar": len(yangi),
                "davr_korish": kanal["jami_korish"] - eski["korish"] if eski else None,
                "davr_obunachi": kanal["obunachi"] - eski["obunachi"] if eski else None,
                "eng_yaxshi": sorted(yangi or vids, key=lambda v: v["korish"], reverse=True)[:3],
                "private": [v for v in vids if v["maxfiylik"] != "public"],
            }
        except Exception as e:  # noqa: BLE001
            out["youtube_xato"] = str(e)[:300]

    # xarajat
    rows = [r for r in xarajat.oqi(brand) if r["vaqt"][:10] >= boshi.isoformat()]
    ishlar = {r["ish"] for r in rows if r.get("ish")}
    jami = round(sum(r["usd"] for r in rows), 2)
    by = {}
    for r in rows:
        by[r["xizmat"]] = round(by.get(r["xizmat"], 0) + r["usd"], 3)
    out["xarajat"] = {"jami_usd": jami, "xizmatlar": by, "videolar": len(ishlar),
                      "video_ortacha_usd": round(jami / len(ishlar), 3) if ishlar else None}
    yt = out.get("youtube") or {}
    if yt.get("davr_korish") and jami:
        out["xarajat"]["ming_korish_usd"] = round(jami / yt["davr_korish"] * 1000, 3)

    # zanjir: yaratildi → tasdiq
    z = {"yaratildi": 0, "yangi": 0, "tasdiqlangan": 0, "rad": 0, "sifat_xato": 0, "sifat_ogoh": 0}
    for nf in (config.video_dir(cfg) / "tayyor").glob("*/natija.json"):
        try:
            nat = json.load(open(nf))
        except (OSError, json.JSONDecodeError):
            continue
        h = tasdiq.holat(nat)
        z[h] += 1
        if (nat.get("yaratildi") or "")[:10] >= boshi.isoformat():
            z["yaratildi"] += 1
        b = (nat.get("sifat") or {}).get("baho")
        if b in ("xato", "ogoh"):
            z["sifat_" + b] += 1
    out["zanjir"] = z
    q = config.state(brand).get("youtube_navbat", [])
    out["navbat"] = {"kutmoqda": sum(x["holat"] == "kutmoqda" for x in q),
                     "xato": sum(x["holat"] == "xato" for x in q)}
    return out


def matn(h):
    """Telegram uchun HTML matn."""
    import html as _h
    e = lambda s: _h.escape(str(s), quote=False)  # noqa: E731
    L = [f"📊 <b>Haftalik hisobot — {e(h['brend'])}</b>", f"{e(h['davr'])}", ""]
    yt = h.get("youtube")
    if yt:
        k = yt["kanal"]
        son = lambda n: f"{n:,}".replace(",", " ")  # noqa: E731
        o = lambda n: "—" if n is None else "+" + son(n)  # noqa: E731
        L += [f"▶️ <b>YouTube</b>: {son(k['obunachi'])} obunachi ({o(yt['davr_obunachi'])}), "
              f"ko'rishlar {o(yt['davr_korish'])} (jami {son(k['jami_korish'])})",
              f"Hafta ichida {yt['davr_videolar']} ta video chiqdi."]
        if yt["eng_yaxshi"]:
            L.append("Eng ko'p ko'rilgan:")
            for v in yt["eng_yaxshi"]:
                L.append(f"  • {e(v['sarlavha'][:60])} — {v['korish']} ko'rish, {v['layk']} layk")
        if yt["private"]:
            L.append(f"⚠️ {len(yt['private'])} ta video public emas: Studio'da tekshiring.")
        if yt["davr_korish"] is None:
            L.append("(o'sish hisobi keyingi haftadan: kunlik kesim endi yig'ilmoqda)")
    elif h.get("youtube_xato"):
        L.append(f"▶️ YouTube ma'lumoti olinmadi: {e(h['youtube_xato'][:150])}")
    x = h["xarajat"]
    L += ["", f"💵 <b>Xarajat</b>: ${x['jami_usd']:.2f} ({x['videolar']} ta video"
          + (f", o'rtacha ${x['video_ortacha_usd']:.2f}" if x.get("video_ortacha_usd") else "") + ")"]
    if x.get("ming_korish_usd") is not None:
        L.append(f"1000 ko'rish narxi: ${x['ming_korish_usd']:.2f}")
    z = h["zanjir"]
    L += ["", f"🎞 <b>Videolar</b>: hafta ichida {z['yaratildi']} ta yaratildi · tekshirilmagan {z['yangi']} · "
          f"tasdiqlangan {z['tasdiqlangan']} · rad {z['rad']}"]
    if z["sifat_xato"]:
        L.append(f"❌ {z['sifat_xato']} ta videoda sifat nuqsoni bor")
    n = h.get("navbat") or {}
    if n.get("kutmoqda") or n.get("xato"):
        L.append(f"YouTube navbati: {n.get('kutmoqda', 0)} kutmoqda" + (f", {n['xato']} xato" if n.get("xato") else ""))
    if z["yangi"]:
        L += ["", "👉 Tekshirilmaganlarni ko'rish: /navbat"]
    return "\n".join(L)
