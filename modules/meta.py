"""Meta (Facebook / Instagram) reklama: AI targetolog.

Hamma narsa Meta Marketing API (Graph API) orqali. Kalit: meta_token (System User tokeni, Qo'llanma 5-bo'lim).
XAVFSIZLIK QOIDASI: tizim yaratgan kampaniya, ad set va reklama doim PAUSED holatda tug'iladi.
Pul faqat panelda "Yoqish" tugmasi bosilganda sarflana boshlaydi. Avto-qoidalar faqat TO'XTATA oladi, yoqa olmaydi.
"""
import datetime, json, mimetypes, time, urllib.error, urllib.parse, urllib.request, uuid

from core import ai, brand as brandctx, config, notify

ZERO_DECIMAL = {"CLP", "COP", "CRC", "HUF", "ISK", "IDR", "JPY", "KRW", "PYG", "TWD", "VND", "UZS"}
RESULT_TYPES = {
    "xabar": ["onsite_conversion.messaging_conversation_started_7d", "onsite_conversion.total_messaging_connection"],
    "havola": ["link_click", "landing_page_view"],
}


class MetaError(RuntimeError):
    pass


def _base(cfg):
    return f"https://graph.facebook.com/{cfg['meta'].get('api_versiya', 'v24.0')}"


def _acct(cfg):
    a = str(cfg["meta"].get("ad_account_id", "")).strip()
    if not a:
        raise MetaError("Reklama kabineti ID kiritilmagan (Sozlamalar → Meta).")
    return a if a.startswith("act_") else f"act_{a}"


def api(path, params=None, method="GET", brand=None, files=None):
    cfg = config.load(brand)
    tok = config.secrets(brand).get("meta_token")
    if not tok:
        raise MetaError("Meta tokeni kiritilmagan (Sozlamalar → Meta).")
    params = dict(params or {})
    params["access_token"] = tok
    enc = {k: (json.dumps(v) if isinstance(v, (dict, list)) else str(v)) for k, v in params.items()}
    url = f"{_base(cfg)}/{path.lstrip('/')}"
    if method == "GET":
        req = urllib.request.Request(url + "?" + urllib.parse.urlencode(enc))
    elif files:
        bnd = uuid.uuid4().hex
        body = b""
        for k, v in enc.items():
            body += f"--{bnd}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
        for k, (fname, data) in files.items():
            ctype = mimetypes.guess_type(fname)[0] or "application/octet-stream"
            body += (f"--{bnd}\r\nContent-Disposition: form-data; name=\"{k}\"; filename=\"{fname}\"\r\n"
                     f"Content-Type: {ctype}\r\n\r\n").encode() + data + b"\r\n"
        body += f"--{bnd}--\r\n".encode()
        req = urllib.request.Request(url, data=body, method="POST",
                                     headers={"Content-Type": f"multipart/form-data; boundary={bnd}"})
    else:
        req = urllib.request.Request(url, data=urllib.parse.urlencode(enc).encode(), method=method)
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raw = e.read().decode(errors="replace")
        try:
            err = json.loads(raw)["error"]
            msg = err.get("error_user_msg") or err.get("message")
            raise MetaError(f"Meta xatosi ({err.get('code')}/{err.get('error_subcode', '-')}): {msg}")
        except (json.JSONDecodeError, KeyError):
            raise MetaError(f"Meta xatosi {e.code}: {raw[:400]}")


def paged(path, params=None, brand=None, limit=500):
    out, d = [], api(path, params, brand=brand)
    while True:
        out += d.get("data", [])
        nxt = d.get("paging", {}).get("next")
        if not nxt or len(out) >= limit:
            return out
        with urllib.request.urlopen(nxt, timeout=120) as r:
            d = json.load(r)


# ---------------------------------------------------------------- ulanish
def discover(brand=None):
    """Token ko'radigan kabinetlar, sahifalar va Instagram hisoblari: panelda tanlash uchun."""
    me = api("me", {"fields": "id,name"}, brand=brand)
    accounts = paged("me/adaccounts", {"fields": "id,name,currency,account_status,timezone_name"}, brand=brand)
    pages = paged("me/accounts", {"fields": "id,name,instagram_business_account{id,username}"}, brand=brand)
    return {"men": me, "kabinetlar": accounts, "sahifalar": pages}


def check(brand=None):
    cfg = config.load(brand)
    acc = api(_acct(cfg), {"fields": "name,currency,account_status,amount_spent,timezone_name,disable_reason"}, brand=brand)
    res = {"kabinet": acc}
    if cfg["meta"].get("page_id"):
        res["sahifa"] = api(cfg["meta"]["page_id"], {"fields": "name"}, brand=brand)
    if cfg["meta"].get("instagram_id"):
        res["instagram"] = api(cfg["meta"]["instagram_id"], {"fields": "username"}, brand=brand)
    st = {1: "faol", 2: "o'chirilgan", 3: "to'lanmagan qarz", 7: "tekshiruvda", 9: "grace period", 101: "yopilgan"}
    res["holat"] = st.get(acc.get("account_status"), str(acc.get("account_status")))
    config.update_state(lambda s: s.__setitem__("meta_valyuta", acc.get("currency", "USD")), brand)
    return res


def _minor(amount, currency):
    return int(round(float(amount) * (1 if currency in ZERO_DECIMAL else 100)))


def _major(minor, currency):
    return float(minor) / (1 if currency in ZERO_DECIMAL else 100)


# ---------------------------------------------------------------- statistika
def insights(date_preset="last_7d", brand=None):
    cfg = config.load(brand)
    rows = paged(f"{_acct(cfg)}/insights", {
        "level": "campaign", "date_preset": date_preset,
        "fields": "campaign_id,campaign_name,objective,spend,impressions,reach,frequency,clicks,ctr,cpc,cpm,actions,cost_per_action_type",
    }, brand=brand)
    camps = {c["id"]: c for c in paged(f"{_acct(cfg)}/campaigns",
                                       {"fields": "id,name,effective_status,objective,daily_budget,created_time"}, brand=brand)}
    out = []
    for r in rows:
        acts = {a["action_type"]: float(a["value"]) for a in r.get("actions", [])}
        res_type = "xabar" if r.get("objective") in ("OUTCOME_ENGAGEMENT", "MESSAGES") else "havola"
        results = sum(acts.get(t, 0) for t in RESULT_TYPES[res_type][:1]) or sum(acts.get(t, 0) for t in RESULT_TYPES[res_type])
        spend = float(r.get("spend", 0))
        c = camps.get(r["campaign_id"], {})
        out.append({"id": r["campaign_id"], "nom": r["campaign_name"], "holat": c.get("effective_status"),
                    "maqsad": r.get("objective"), "sarf": spend, "korishlar": int(r.get("impressions", 0)),
                    "qamrov": int(r.get("reach", 0)), "chastota": float(r.get("frequency", 0) or 0),
                    "bosishlar": int(r.get("clicks", 0)), "ctr": float(r.get("ctr", 0) or 0),
                    "cpm": float(r.get("cpm", 0) or 0), "natija": int(results),
                    "natija_narxi": round(spend / results, 2) if results else None, "natija_turi": res_type})
    seen = {o["id"] for o in out}
    for cid, c in camps.items():
        if cid not in seen:
            out.append({"id": cid, "nom": c["name"], "holat": c.get("effective_status"), "maqsad": c.get("objective"),
                        "sarf": 0.0, "korishlar": 0, "natija": 0, "natija_narxi": None})
    return sorted(out, key=lambda x: -x["sarf"])


def report(brand=None, date_preset="last_7d"):
    """Statistikani yig'ib, AI'ga tahlil qildiradi va hisobotni saqlaydi."""
    cfg = config.load(brand)
    data = insights(date_preset, brand)
    cur = config.state(brand).get("meta_valyuta", "USD")
    leads = ""
    if config.secrets(brand).get("eduly_token"):
        try:
            from modules import eduly
            days = {"today": 1, "yesterday": 2, "last_7d": 7, "last_30d": 30}.get(date_preset, 30)
            leads = ("\nEDULY CRM: shu davrdagi haqiqiy lidlar (manba/kanal/bosqich bo'yicha). Reklama natijasini shu bilan solishtir, "
                     "bitta lid va bitta o'quvchi narxini hisobla:\n" + json.dumps(eduly.leads_summary(days, brand), ensure_ascii=False))
        except Exception as e:  # noqa: BLE001
            leads = f"\n(Eduly lid statistikasi olinmadi: {e})"
    prompt = f"""Sen tajribali targetologsan. Quyida reklama kabinetining {date_preset} statistikasi bor (valyuta {cur}).
{brandctx.context(brand)}
{leads}

KAMPANIYALAR (JSON):
{json.dumps(data, ensure_ascii=False, indent=1)}

O'zbek tilida, aniq va qisqa hisobot yoz (Markdown):
## Xulosa
2-3 jumla: umumiy sarf, natijalar, o'rtacha natija narxi, eng yaxshi va eng yomon kampaniya.
## Nima ishlayapti
## Nima ishlamayapti (pul bekorga ketayotgan joylar)
## Tavsiyalar
Har bir tavsiya bitta aniq harakat bo'lsin: qaysi kampaniyani to'xtatish, budjetni qancha oshirish yoki kamaytirish, qaysi auditoriya yoki kreativni sinash. Raqam bilan yoz.
## Keyingi hafta uchun 3 ta kreativ g'oya
Faqat tasdiqlangan faktlar asosida.
Ma'lumot kam bo'lsa (sarf 0 yoki kampaniya yo'q), shuni ochiq ayt va ishga tushirish rejasini ber."""
    text = ai.ask(prompt, brand)
    day = datetime.date.today().isoformat()
    path = config.brand_dir(brand) / "hisobotlar" / f"meta-{day}.md"
    path.write_text(f"# Reklama hisoboti — {day} ({date_preset})\n\n{text}\n")
    json.dump(data, open(path.with_suffix(".json"), "w"), ensure_ascii=False, indent=1)
    config.update_state(lambda s: s.__setitem__("meta_oxirgi_hisobot", day), brand)
    total = sum(x["sarf"] for x in data); res = sum(x.get("natija", 0) for x in data)
    notify.send("Reklama hisoboti 📊", f"{day}: sarf {total:.2f} {cur}, natija {res}. Panel → Reklama bo'limida to'liq hisobot.", brand)
    return {"fayl": path.name, "matn": text, "data": data}


# ---------------------------------------------------------------- kampaniya yaratish (PAUSED)
def _wait_video(vid, brand, timeout=900):
    t0 = time.time()
    while time.time() - t0 < timeout:
        st = api(vid, {"fields": "status"}, brand=brand).get("status", {})
        s = st.get("video_status")
        if s == "ready":
            return
        if s == "error":
            raise MetaError(f"Meta videoni qayta ishlay olmadi: {st}")
        time.sleep(10)
    raise MetaError("Meta videoni 15 daqiqada qayta ishlab bo'lmadi.")


def create_draft(papka, budjet=None, kunlar=None, brand=None, progress=None):
    """tayyor/<papka>/reklama.mp4 dan to'liq kampaniya yaratadi. Hammasi PAUSED."""
    say = progress or (lambda m: None)
    cfg = config.load(brand); m = cfg["meta"]
    vdir = config.video_dir(cfg)
    folder = vdir / "tayyor" / papka
    vfile = folder / ("reklama.mp4" if (folder / "reklama.mp4").exists() else "reels.mp4")
    nat = json.load(open(folder / "natija.json"))
    if nat.get("format") == "uzun":
        raise MetaError("Uzun video reklamaga mos emas: undan chiqqan Shorts'ni reklama qiling.")
    from modules import tasdiq
    try:
        tasdiq.talab(papka, brand)
    except tasdiq.TasdiqError as e:
        raise MetaError(str(e))
    post = nat.get("post") or {}
    if not m.get("page_id"):
        raise MetaError("Facebook sahifa ID kiritilmagan (Sozlamalar → Meta).")
    acct = _acct(cfg)
    cur = check(brand)["kabinet"].get("currency", "USD")
    budjet = float(budjet or m.get("kunlik_budjet", 5))
    kunlar = int(kunlar or m.get("kunlar", 7))
    maqsad = m.get("maqsad", "xabar")
    name = f"{cfg['brend_nomi']} | {papka} | {datetime.date.today():%d.%m}"

    say("Video Meta'ga yuklanmoqda…")
    vid = api(f"{acct}/advideos", {"name": papka}, method="POST", brand=brand,
              files={"source": (vfile.name, vfile.read_bytes())})["id"]
    say("Meta videoni qayta ishlamoqda…")
    _wait_video(vid, brand)
    thumbs = api(f"{vid}/thumbnails", {"fields": "uri,is_preferred"}, brand=brand).get("data", [])
    thumb = next((t["uri"] for t in thumbs if t.get("is_preferred")), thumbs[0]["uri"] if thumbs else None)

    say("Kampaniya yaratilmoqda (PAUSED)…")
    objective = "OUTCOME_ENGAGEMENT" if maqsad == "xabar" else "OUTCOME_TRAFFIC"
    camp = api(f"{acct}/campaigns", {"name": name, "objective": objective, "status": "PAUSED",
                                      "special_ad_categories": [], "is_adset_budget_sharing_enabled": False},
               method="POST", brand=brand)["id"]

    gender = {"erkak": [1], "ayol": [2]}.get(m.get("jins"), None)
    targeting = {
        "geo_locations": {"custom_locations": [{"latitude": m["lat"], "longitude": m["lon"],
                                                "radius": int(m.get("radius_km", 25)), "distance_unit": "kilometer"}]},
        "age_min": int(m.get("yosh_min", 16)), "age_max": int(m.get("yosh_max", 45)),
        "publisher_platforms": ["instagram", "facebook"],
        "targeting_automation": {"advantage_audience": 0},
    }
    if gender:
        targeting["genders"] = gender
    start = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=10)
    adset_p = {"name": f"{name} | {m.get('radius_km')}km {m.get('yosh_min')}-{m.get('yosh_max')}",
               "campaign_id": camp, "daily_budget": _minor(budjet, cur), "billing_event": "IMPRESSIONS",
               "bid_strategy": "LOWEST_COST_WITHOUT_CAP", "targeting": targeting, "status": "PAUSED",
               "start_time": start.isoformat(), "end_time": (start + datetime.timedelta(days=kunlar)).isoformat()}
    if maqsad == "xabar":
        adset_p.update({"optimization_goal": "CONVERSATIONS", "destination_type": "INSTAGRAM_DIRECT",
                        "promoted_object": {"page_id": m["page_id"]}})
        cta = {"type": "INSTAGRAM_MESSAGE", "value": {"app_destination": "INSTAGRAM_DIRECT"}}
    else:
        if not m.get("havola"):
            raise MetaError("'Havolaga o'tish' maqsadi uchun havola kiritilmagan (Sozlamalar → Meta).")
        adset_p.update({"optimization_goal": "LINK_CLICKS", "destination_type": "WEBSITE"})
        cta = {"type": "LEARN_MORE", "value": {"link": m["havola"]}}
    say("Auditoriya (ad set) yaratilmoqda…")
    adset = api(f"{acct}/adsets", adset_p, method="POST", brand=brand)["id"]

    say("Kreativ yaratilmoqda…")
    vd = {"video_id": vid, "message": post.get("reklama_matni") or post.get("matn", ""),
          "title": post.get("reklama_sarlavha", "")[:40], "call_to_action": cta}
    if thumb:
        vd["image_url"] = thumb
    story = {"page_id": m["page_id"], "video_data": vd}
    if m.get("instagram_id"):
        story["instagram_user_id"] = m["instagram_id"]
    creative = api(f"{acct}/adcreatives", {"name": f"{name} | kreativ", "object_story_spec": story},
                   method="POST", brand=brand)["id"]
    ad = api(f"{acct}/ads", {"name": f"{name} | reklama", "adset_id": adset, "creative": {"creative_id": creative},
                              "status": "PAUSED"}, method="POST", brand=brand)["id"]

    rec = {"id": camp, "adset": adset, "ad": ad, "creative": creative, "video": vid, "papka": papka, "nom": name,
           "budjet": budjet, "valyuta": cur, "kunlar": kunlar, "maqsad": maqsad, "holat": "PAUSED",
           "yaratildi": datetime.datetime.now().isoformat(timespec="minutes")}
    config.update_state(lambda s: s.setdefault("meta_kampaniyalar", []).append(rec), brand)
    notify.send("Reklama qoralamasi tayyor 📝",
                f"{name}: {budjet} {cur}/kun, {kunlar} kun. Hozir TO'XTATILGAN. Panel → Reklama → 'Yoqish'.", brand)
    return rec


def set_status(campaign_id, status, brand=None, sabab="qo'lda"):
    """status: ACTIVE yoki PAUSED. Yoqishda kampaniya, ad set va reklama birga yoqiladi."""
    if status not in ("ACTIVE", "PAUSED"):
        raise MetaError("Noto'g'ri holat")
    rec = next((r for r in config.state(brand).get("meta_kampaniyalar", []) if r["id"] == campaign_id), None)
    ids = [campaign_id] + ([rec["adset"], rec["ad"]] if rec else [])
    if status == "PAUSED":
        ids = [campaign_id]  # to'xtatish uchun kampaniyaning o'zi yetarli
    for i in ids:
        api(i, {"status": status}, method="POST", brand=brand)

    def upd(s):
        for r in s.get("meta_kampaniyalar", []):
            if r["id"] == campaign_id:
                r["holat"] = status
                r.setdefault("tarix", []).append({"vaqt": datetime.datetime.now().isoformat(timespec="minutes"),
                                                  "holat": status, "sabab": sabab})
    config.update_state(upd, brand)
    return {"ok": True}


def set_budget(campaign_id, daily, brand=None, sabab="qo'lda"):
    """Tizim yaratgan kampaniyaning ad set kunlik budjetini o'zgartiradi."""
    rec = next((r for r in config.state(brand).get("meta_kampaniyalar", []) if r["id"] == campaign_id), None)
    if not rec:
        raise MetaError("Faqat shu tizim yaratgan kampaniya budjetini o'zgartirish mumkin.")
    cur = rec.get("valyuta") or config.state(brand).get("meta_valyuta", "USD")
    api(rec["adset"], {"daily_budget": _minor(daily, cur)}, method="POST", brand=brand)

    def upd(s):
        for r in s.get("meta_kampaniyalar", []):
            if r["id"] == campaign_id:
                r.setdefault("tarix", []).append({"vaqt": datetime.datetime.now().isoformat(timespec="minutes"),
                                                  "holat": f"budjet {rec['budjet']} → {daily}", "sabab": sabab})
                r["budjet"] = float(daily)
    config.update_state(upd, brand)
    return {"ok": True, "budjet": float(daily), "valyuta": cur}


def auto_rules(brand=None):
    """Faqat yoqilgan bo'lsa: natija bermay pul sarflayotgan kampaniyani TO'XTATADI (hech qachon yoqmaydi)."""
    cfg = config.load(brand); m = cfg["meta"]
    if not m.get("avto_qoidalar"):
        return []
    limit = float(m.get("natijasiz_max_sarf", 5))
    stopped = []
    for c in insights("last_7d", brand):
        if c.get("holat") == "ACTIVE" and c["sarf"] >= limit and c.get("natija", 0) == 0:
            set_status(c["id"], "PAUSED", brand, sabab=f"avto-qoida: {c['sarf']:.2f} sarflandi, natija 0")
            stopped.append(c["nom"])
            notify.send("Avto-targetolog ⛔", f"'{c['nom']}' to'xtatildi: 7 kunda {c['sarf']:.2f} sarflandi, natija yo'q.", brand)
    return stopped
