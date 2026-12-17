"""Instagram AI-tahlilchi: Reels nega tavsiyaga (Explore/Reels lentasi) chiqmayapti, nima yetishmayapti, nima qilish kerak.

Ma'lumot (Instagram Graph API, Facebook Login, meta_token, meta.instagram_id):
  * har Reels: views, reach, reels_skip_rate (dastlabki 3 s da o'tkazib yuborganlar %), ig_reels_avg_watch_time,
    saved, shares, likes, comments, total_interactions
  * akkaunt: reach follow_type bo'yicha (FOLLOWER / NON_FOLLOWER) — obunachi bo'lmaganlarga yetish = tavsiyaga chiqish
  * video fayl (media_url bor bo'lsa): uzunlik, kesimlar tezligi, ovoz, birinchi kadrlar (AI ko'radi)
  * bizning tayyor/ papkadagi natija.json (sifat bahosi, video turi) — izoh matni bo'yicha moslanadi

AI xulosasi: data/brands/<brend>/instagram/tahlil-YYYY-MM-DD.json — panel «Tahlil → Instagram» va haftalik Telegram.
Kerakli ruxsatlar: instagram_basic, instagram_manage_insights, pages_read_engagement (+ pages_show_list).
Metrikalar Meta'da tez-tez o'zgaradi: bittasi xato bersa, qolganlari alohida so'raladi va javobsizi tashlab ketiladi.
"""
import datetime, difflib, json, re, statistics, subprocess, time, urllib.request
from pathlib import Path

from core import ai, brand as brandctx, config, notify
from modules import meta, sifat

REELS_METRIKA = ["views", "reach", "reels_skip_rate", "ig_reels_avg_watch_time", "saved", "shares",
                 "likes", "comments", "total_interactions"]
MAYDONLAR = "id,caption,media_type,media_product_type,timestamp,permalink,like_count,comments_count,thumbnail_url,media_url"


class IgError(RuntimeError):
    pass


def _ig(brand=None):
    ig = str(config.load(brand)["meta"].get("instagram_id") or "").strip()
    if not ig:
        raise IgError("Instagram akkaunt ID kiritilmagan: Sozlamalar → Meta → «Sahifalarni topish» → Instagram'ni tanlang.")
    if not config.secrets(brand).get("meta_token"):
        raise IgError("Meta tokeni kiritilmagan (Sozlamalar → Meta, Qo'llanma 5-bo'lim).")
    return ig


def _papka(brand=None):
    d = config.brand_dir(brand) / "instagram"
    d.mkdir(exist_ok=True)
    return d


def _insights(mid, brand):
    """Bitta so'rovda; xato bo'lsa metrikalarni birma-bir (yaroqsizini tashlab)."""
    def parse(d):
        out = {}
        for m in d.get("data", []):
            v = (m.get("values") or [{}])[0].get("value") if m.get("values") else m.get("total_value", {}).get("value")
            if isinstance(v, (int, float)):
                out[m["name"]] = v
        return out
    try:
        return parse(meta.api(f"{mid}/insights", {"metric": ",".join(REELS_METRIKA)}, brand=brand))
    except meta.MetaError:
        out = {}
        for m in REELS_METRIKA:
            try:
                out.update(parse(meta.api(f"{mid}/insights", {"metric": m}, brand=brand)))
            except meta.MetaError:
                pass
        return out


def akkaunt(brand=None, kun=28):
    ig = _ig(brand)
    out = {}
    try:
        out["profil"] = meta.api(ig, {"fields": "username,followers_count,media_count,biography"}, brand=brand)
    except meta.MetaError as e:
        out["profil_xato"] = str(e)[:200]
    until = int(time.time())
    since = until - min(kun, 30) * 86400
    try:
        d = meta.api(f"{ig}/insights", {"metric": "reach", "period": "day", "metric_type": "total_value",
                                        "breakdown": "follow_type", "since": since, "until": until}, brand=brand)
        res = d["data"][0]["total_value"]
        jami = res.get("value") or 0
        q = {r["dimension_values"][0]: r["value"] for b in res.get("breakdowns", []) for r in b.get("results", [])}
        out["qamrov"] = {"jami": jami, "obunachi": q.get("FOLLOWER", 0), "begona": q.get("NON_FOLLOWER", 0),
                         "begona_ulush": round(q.get("NON_FOLLOWER", 0) / jami, 3) if jami else None}
    except (meta.MetaError, KeyError, IndexError) as e:
        out["qamrov_xato"] = str(e)[:200]
    try:
        d = meta.api(f"{ig}/insights", {"metric": "views", "period": "day", "metric_type": "total_value",
                                        "breakdown": "media_product_type", "since": since, "until": until}, brand=brand)
        res = d["data"][0]["total_value"]
        out["korish_turi"] = {r["dimension_values"][0]: r["value"] for b in res.get("breakdowns", []) for r in b.get("results", [])}
    except (meta.MetaError, KeyError, IndexError):
        pass
    return out


def _video_xususiyat(url, mid, brand):
    """Video yuklab: uzunlik, kesim tezligi, ovoz, birinchi kadrlar. media_url bo'lmasa — None."""
    if not url:
        return None
    d = _papka(brand) / "kesh" / mid
    d.mkdir(parents=True, exist_ok=True)
    v = d / "reel.mp4"
    if not v.exists():
        try:
            with urllib.request.urlopen(url, timeout=120) as r, open(v, "wb") as f:
                f.write(r.read())
        except Exception:  # noqa: BLE001
            return None
    try:
        dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(v)],
                                            timeout=60).decode().strip())
    except Exception:  # noqa: BLE001
        return None
    err = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(v), "-vf", "scale=180:-2,select='gt(scene,0.3)',showinfo",
                          "-an", "-f", "null", "-"], capture_output=True, text=True, timeout=300).stderr
    cuts = [float(x) for x in re.findall(r"pts_time:([\d.]+)", err)]
    kadrlar = []
    for t in (0.0, 1.0, 2.5):
        if t < dur:
            f = d / f"kadr-{t:.1f}.jpg"
            if not f.exists():
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(t), "-i", str(v), "-frames:v", "1",
                                "-vf", "scale=360:-2", "-q:v", "4", str(f)], timeout=60)
            if f.exists():
                kadrlar.append(str(f))
    q = sifat.tekshir(v)
    return {"soniya": round(dur, 1), "kesimlar": len(cuts),
            "kesim_oraligi_s": round(dur / (len(cuts) + 1), 1),
            "birinchi_kesim_s": round(cuts[0], 1) if cuts else None,
            "lufs": q["olchov"].get("lufs"), "olcham": q["olchov"].get("olcham"), "kadrlar": kadrlar}


def _bizniki(caption, brand):
    """Izoh matni bo'yicha tayyor/ papkadagi videomizni topadi (tur, sifat, manba)."""
    cap = re.sub(r"\s+", " ", (caption or "").lower())[:160]
    if not cap:
        return None
    best, score = None, 0.0
    for nf in (config.video_dir(config.load(brand)) / "tayyor").glob("*/natija.json"):
        try:
            n = json.load(open(nf))
        except (OSError, json.JSONDecodeError):
            continue
        p = n.get("post") or {}
        sar = re.sub(r"\s+", " ", (p.get("sarlavha") or "").lower()).strip()
        mat = re.sub(r"\s+", " ", (p.get("matn") or "").lower()).strip()
        if (sar and sar[:40] in cap) or (mat and mat[:60] in cap):
            s = 1.0
        else:
            s = max(difflib.SequenceMatcher(None, cap, f"{sar} {mat}"[:160]).ratio(),
                    difflib.SequenceMatcher(None, cap[:len(sar) + 10], sar).ratio() if sar else 0)
        if s > score:
            best, score = (nf.parent.name, n), s
    if not best or score < 0.55:
        return None
    n = best[1]
    return {"papka": best[0], "manba": n.get("manba"), "tur": n.get("tur"), "sifat": (n.get("sifat") or {}).get("baho")}


def reels(brand=None, n=25, video=True):
    ig = _ig(brand)
    try:
        items = meta.paged(f"{ig}/media", {"fields": MAYDONLAR, "limit": 50}, brand=brand, limit=n * 2)
    except meta.MetaError:
        items = meta.paged(f"{ig}/media", {"fields": MAYDONLAR.replace(",media_url", "").replace(",thumbnail_url", ""),
                                           "limit": 50}, brand=brand, limit=n * 2)
    rs = [m for m in items if m.get("media_product_type") == "REELS" or m.get("media_type") == "VIDEO"][:n]
    out = []
    for m in rs:
        ins = _insights(m["id"], brand)
        r = {"id": m["id"], "sana": (m.get("timestamp") or "")[:10], "havola": m.get("permalink"),
             "izoh": (m.get("caption") or "")[:300], "metrika": ins,
             "thumbnail": m.get("thumbnail_url")}
        if video:
            r["video"] = _video_xususiyat(m.get("media_url"), m["id"], brand)
        r["bizniki"] = _bizniki(m.get("caption"), brand)
        out.append(r)
    return out


def _hisobla(rs, followers):
    """Hosila ko'rsatkichlar: ushlab qolish, saqlash/ulashish darajasi, obunachiga nisbatan qamrov."""
    for r in rs:
        m, v = r["metrika"], r.get("video") or {}
        reach = m.get("reach") or 0
        views = m.get("views") or 0
        aw = m.get("ig_reels_avg_watch_time")
        if aw is not None:
            aw_s = aw / 1000 if aw > 300 else aw      # Meta birlikni yozmaydi: odatda ms
            r["ortacha_korish_s"] = round(aw_s, 1)
            if v.get("soniya"):
                r["korib_tugatish_ulushi"] = round(min(aw_s / v["soniya"], 1.5), 2)
        if reach:
            r["saqlash_ulashish_1000"] = round(((m.get("saved") or 0) + (m.get("shares") or 0)) / reach * 1000, 1)
            r["faollik_ulushi"] = round((m.get("total_interactions") or 0) / reach, 3)
        if followers:
            r["qamrov_obunachiga"] = round(reach / followers, 2)
        r["korish"] = views or reach
    return rs


def _xulosa_raqam(rs):
    def med(k):
        xs = [r[k] for r in rs if isinstance(r.get(k), (int, float))]
        return round(statistics.median(xs), 2) if xs else None
    skip = [r["metrika"].get("reels_skip_rate") for r in rs if isinstance(r["metrika"].get("reels_skip_rate"), (int, float))]
    return {"reels_soni": len(rs), "median_korish": med("korish"), "median_ortacha_korish_s": med("ortacha_korish_s"),
            "median_korib_tugatish": med("korib_tugatish_ulushi"), "median_saqlash_ulashish_1000": med("saqlash_ulashish_1000"),
            "median_skip_rate": round(statistics.median(skip), 1) if skip else None}


AI_TOPSHIRIQ = """Sen Instagram Reels bo'yicha kuchli tahlilchi va kontent strategisan. Quyida {brend} akkauntining haqiqiy statistikasi.
Vazifa: nega videolar tavsiyaga (Reels lentasi / Explore, ya'ni obunachi bo'lmaganlarga) chiqmayapti yoki kam chiqyapti,
nima yetishmayapti — ANIQ, raqamga tayangan holda tushuntir va nima qilishni ayt. O'zbek tilida (lotin), sodda, xo'jayinga gapirgandek.

{kontekst}

AKKAUNT (oxirgi {kun} kun): {akkaunt}
UMUMIY (median): {umumiy}
REELS (yangidan eskiga; metrika: views, reach, reels_skip_rate = birinchi 3 s da o'tkazib yuborganlar %, ortacha_korish_s,
korib_tugatish_ulushi = o'rtacha ko'rish / uzunlik, saqlash_ulashish_1000 = 1000 qamrovga saqlash+ulashish; video: uzunlik,
kesimlar soni, birinchi kesim soniyasi, ovoz LUFS; bizniki: tizim yasagan videomizmi va turi):
{reels}

{rasmlar}

Tahlil tamoyillari (Instagram'ning ochiq tavsiya qoidalari va amaliyot):
- Tavsiyaga chiqish asosan: birinchi 3 soniyada ushlab qolish (skip rate), ko'rib tugatish, qayta ko'rish, ulashish (DM'ga yuborish) va saqlash.
- Obunachi bo'lmaganlarga qamrov (NON_FOLLOWER ulushi) — tavsiyaga chiqishning bevosita o'lchovi. 30% dan pasti — deyarli chiqmayapti.
- Tavsiyaga yaroqsizlik sabablari: suv belgisi (boshqa ilova logosi), past sifat, boshqa joydan ko'chirilgan kontent, juda uzun, ovozsiz,
  matn bilan to'la ekran, faqat reklama ohangi, akkaunt cheklovi (Account Status — API'da ko'rinmaydi, egasiga tekshirishni ayt).
- Har xulosani aniq raqam yoki aniq video bilan asosla. Raqam bo'lmasa, taxmin ekanini ayt. O'ylab topma.
- Eng yaxshi va eng yomon videolarni solishtir: farq nimada (ilmoq, uzunlik, tur, mavzu, kesim tezligi).

Faqat JSON qaytar:
{{
 "bir_jumla": "asosiy xulosa bitta jumlada",
 "tavsiyaga_chiqish": {{"baho": "yaxshi|o'rtacha|yomon|noma'lum", "izoh": "raqam bilan"}},
 "asosiy_sabablar": [{{"sabab": "...", "dalil": "raqam/video", "ogirlik": "yuqori|o'rta|past"}}],
 "eng_yaxshi": [{{"id": "...", "nega_ishladi": "..."}}],
 "eng_yomon": [{{"id": "...", "nega_ishlamadi": "..."}}],
 "yetishmayotgan": ["..."],
 "tavsiyalar": [{{"nima": "aniq harakat", "nega": "...", "qanday": "qadamlar yoki misol", "kutilgan_natija": "qaysi ko'rsatkich o'zgaradi"}}],
 "kontent_goyalar": [{{"mavzu": "...", "ilmoq": "birinchi 2 soniyadagi gap/yozuv", "format": "masalan: animatsion dars / ustoz gapiradi / natija",
                      "nega": "statistikaga ko'ra nega ishlaydi"}}],
 "keyingi_hafta": ["3-5 ta aniq vazifa"],
 "tekshirish_kerak": ["egasi qo'lda tekshirishi kerak bo'lgan narsalar (masalan Account Status)"]
}}
Kamida 4 ta tavsiya va 6 ta kontent g'oya ber. Kontent g'oyalar brend taqiqlariga zid bo'lmasin."""


def tahlil(brand=None, n=25, kun=28, progress=None):
    say = progress or (lambda m: None)
    cfg = config.load(brand)
    say("Instagram akkaunt statistikasi olinmoqda…")
    ak = akkaunt(brand, kun)
    followers = (ak.get("profil") or {}).get("followers_count")
    say("Reels va ularning statistikasi olinmoqda…")
    rs = _hisobla(reels(brand, n), followers)
    if not rs:
        raise IgError("Akkauntda Reels topilmadi.")
    umumiy = _xulosa_raqam(rs)
    srt = sorted([r for r in rs if r.get("korish")], key=lambda r: r["korish"], reverse=True)
    tanlov = (srt[:2] + srt[-2:]) if len(srt) >= 4 else srt
    rasmlar, izoh = [], []
    for r in tanlov:
        for k in ((r.get("video") or {}).get("kadrlar") or [])[:2]:
            rasmlar.append(k)
            izoh.append(f"- {Path(k).name} → reel {r['id']} ({'ENG YAXSHI' if r in srt[:2] else 'ENG YOMON'}, {r['korish']} ko'rish)")
    ixcham = [{k: v for k, v in r.items() if k not in ("thumbnail", "havola")} | {"video": {k: v for k, v in (r.get("video") or {}).items() if k != "kadrlar"}}
              for r in rs]
    say("AI tahlil qilmoqda…")
    prompt = AI_TOPSHIRIQ.format(
        brend=cfg["brend_nomi"], kontekst=brandctx.context(brand), kun=kun,
        akkaunt=json.dumps(ak, ensure_ascii=False), umumiy=json.dumps(umumiy, ensure_ascii=False),
        reels=json.dumps(ixcham, ensure_ascii=False)[:60000],
        rasmlar=("Ilova qilingan rasmlar — eng yaxshi va eng yomon videolarning 0 s va 1 s dagi kadrlari (ilmoqni baholang):\n" + "\n".join(izoh))
        if rasmlar else "Video kadrlari yo'q (Instagram media_url bermadi: litsenziyali musiqa bo'lishi mumkin).")
    ai_res = ai.ask_json(prompt, brand, images=rasmlar or None)
    out = {"vaqt": datetime.datetime.now().isoformat(timespec="seconds"), "kun": kun, "akkaunt": ak, "umumiy": umumiy,
           "reels": rs, "ai": ai_res}
    f = _papka(brand) / f"tahlil-{datetime.date.today():%Y-%m-%d}.json"
    json.dump(out, open(f, "w"), ensure_ascii=False, indent=1)
    notify.log(f"Instagram tahlil tayyor: {len(rs)} ta Reels, {f.name}", brand)
    return out


def oxirgi(brand=None):
    fs = sorted(_papka(brand).glob("tahlil-*.json"))
    return json.load(open(fs[-1])) if fs else None


def matn(t):
    """Telegram uchun HTML."""
    import html as _h
    e = lambda s: _h.escape(str(s or ""), quote=False)  # noqa: E731
    a, u, q = t["ai"], t["umumiy"], (t["akkaunt"].get("qamrov") or {})
    L = [f"📸 <b>Instagram tahlil</b> ({t['vaqt'][:10]}, {u['reels_soni']} ta Reels)", "", f"<b>{e(a.get('bir_jumla'))}</b>", ""]
    if q.get("begona_ulush") is not None:
        L.append(f"Obunachi bo'lmaganlarga yetish: {q['begona_ulush'] * 100:.0f}% (tavsiyaga chiqish ko'rsatkichi)")
    if u.get("median_skip_rate") is not None:
        L.append(f"Birinchi 3 s da o'tkazib yuborish (median): {u['median_skip_rate']}%")
    if u.get("median_korib_tugatish") is not None:
        L.append(f"Ko'rib tugatish (median): {u['median_korib_tugatish'] * 100:.0f}%")
    L += ["", "<b>Asosiy sabablar:</b>"] + [f"• {e(s.get('sabab'))} — {e(s.get('dalil'))}" for s in (a.get("asosiy_sabablar") or [])[:4]]
    L += ["", "<b>Nima qilish kerak:</b>"] + [f"{i}. {e(x.get('nima'))}" for i, x in enumerate((a.get("tavsiyalar") or [])[:5], 1)]
    L += ["", "<b>Kontent g'oyalar:</b>"] + [f"💡 {e(g.get('mavzu'))} — «{e(g.get('ilmoq'))}»" for g in (a.get("kontent_goyalar") or [])[:4]]
    if a.get("tekshirish_kerak"):
        L += ["", "🔎 Qo'lda tekshiring: " + e("; ".join(a["tekshirish_kerak"][:3]))]
    return "\n".join(L)[:4000]
