"""YouTube: Google OAuth orqali ulanish, navbat va Shorts yuklash (YouTube Data API v3).

Kalitlar (maxfiy.json): youtube_client_json — Google Cloud'dan yuklab olingan OAuth client JSON matni,
youtube_refresh_token — "YouTube'ni ulash" tugmasi bosilgandan keyin o'zi yoziladi.
"""
import datetime, json, os, secrets as pysecrets, urllib.error, urllib.parse, urllib.request, uuid

from core import config, notify

SCOPES = "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly"
AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/youtube/v3"
_pending_state = {}


class YTError(RuntimeError):
    pass


def _client(brand=None):
    raw = config.secrets(brand).get("youtube_client_json")
    if not raw:
        raise YTError("Google OAuth client JSON kiritilmagan (Sozlamalar → YouTube).")
    d = json.loads(raw) if isinstance(raw, str) else raw
    c = d.get("installed") or d.get("web") or d
    if not c.get("client_id") or not c.get("client_secret"):
        raise YTError("Client JSON ichida client_id / client_secret topilmadi.")
    return c


def _http(url, data=None, headers=None, method=None, raw=False):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            body = r.read()
            return (r, body) if raw else (json.loads(body) if body else {})
    except urllib.error.HTTPError as e:
        msg = e.read().decode(errors="replace")
        try:
            j = json.loads(msg)
            msg = j.get("error_description") or j.get("error", {}).get("message") or msg
        except (json.JSONDecodeError, AttributeError):
            pass
        raise YTError(f"Google xatosi {e.code}: {msg[:400]}")


def auth_url(redirect_uri, brand=None):
    c = _client(brand)
    st = pysecrets.token_urlsafe(16)
    _pending_state[st] = (brand, redirect_uri)
    return AUTH + "?" + urllib.parse.urlencode({
        "client_id": c["client_id"], "redirect_uri": redirect_uri, "response_type": "code", "scope": SCOPES,
        "access_type": "offline", "prompt": "consent", "state": st})


def finish_auth(code, st):
    if st not in _pending_state:
        raise YTError("Ulanish sessiyasi eskirgan. Paneldan 'YouTube'ni ulash' tugmasini qayta bosing.")
    brand, redirect_uri = _pending_state.pop(st)
    c = _client(brand)
    tok = _http(TOKEN, urllib.parse.urlencode({
        "code": code, "client_id": c["client_id"], "client_secret": c["client_secret"],
        "redirect_uri": redirect_uri, "grant_type": "authorization_code"}).encode())
    if not tok.get("refresh_token"):
        raise YTError("Google refresh_token bermadi. myaccount.google.com/permissions'dan ilovani o'chirib, qayta ulang.")
    config.save_secrets({"youtube_refresh_token": tok["refresh_token"]}, brand)
    return channel(brand)


def access_token(brand=None):
    rt = config.secrets(brand).get("youtube_refresh_token")
    if not rt:
        raise YTError("YouTube ulanmagan.")
    c = _client(brand)
    tok = _http(TOKEN, urllib.parse.urlencode({
        "refresh_token": rt, "client_id": c["client_id"], "client_secret": c["client_secret"],
        "grant_type": "refresh_token"}).encode())
    return tok["access_token"]


def channel(brand=None):
    d = _http(f"{API}/channels?part=snippet,statistics&mine=true",
              headers={"Authorization": f"Bearer {access_token(brand)}"})
    if not d.get("items"):
        raise YTError("Bu Google hisobida YouTube kanal yo'q.")
    it = d["items"][0]
    return {"id": it["id"], "nom": it["snippet"]["title"], "obunachilar": it.get("statistics", {}).get("subscriberCount")}


def upload(path, title, description, tags, privacy="public", category="27", brand=None):
    tok = access_token(brand)
    size = os.path.getsize(path)
    meta = {"snippet": {"title": title[:100], "description": description[:4900], "tags": tags[:30],
                        "categoryId": str(category), "defaultLanguage": "uz"},
            "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False}}
    r, _ = _http(f"https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
                 data=json.dumps(meta).encode(), method="POST", raw=True,
                 headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json; charset=UTF-8",
                          "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)})
    loc = r.headers["Location"]
    with open(path, "rb") as f:  # oqim bilan: katta fayl xotiraga to'liq o'qilmaydi
        d = _http(loc, data=f, method="PUT",
                  headers={"Authorization": f"Bearer {tok}", "Content-Type": "video/mp4", "Content-Length": str(size)})
    return d


def set_thumbnail(video_id, jpg, brand=None):
    """Muqova (faqat telefon raqami bilan tasdiqlangan kanallarda ishlaydi)."""
    tok = access_token(brand)
    data = open(jpg, "rb").read()
    return _http(f"https://www.googleapis.com/upload/youtube/v3/thumbnails/set?videoId={video_id}", data=data, method="POST",
                 headers={"Authorization": f"Bearer {tok}", "Content-Type": "image/jpeg", "Content-Length": str(len(data))})


# ---------------------------------------------------------------- navbat
def _next_slot(cfg, taken):
    times = sorted(cfg["youtube"].get("vaqtlar") or ["19:00"])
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
        raise YTError(str(e))
    cfg = config.load(brand)
    vdir = config.video_dir(cfg)
    nat = json.load(open(vdir / "tayyor" / papka / "natija.json"))
    post = nat.get("post") or {}
    title = (post.get("sarlavha") or nat["nom"]).strip()
    uzun = nat.get("format") == "uzun"
    if not uzun and "#shorts" not in title.lower() and len(title) < 90:
        title += " #shorts"
    desc = f"{post.get('matn', '')}\n\n{' '.join(post.get('heshteglar') or [])}".strip()
    tags = [t.lstrip("#") for t in (post.get("heshteglar") or [])] + cfg["youtube"].get("qoshimcha_teglar", [])

    def add(st):
        q = st.setdefault("youtube_navbat", [])
        if any(x["papka"] == papka and x["holat"] in ("kutmoqda", "yuklandi") for x in q):
            return None
        item = {"id": uuid.uuid4().hex[:8], "papka": papka, "sarlavha": title, "tavsif": desc, "teglar": tags,
                "fayl": nat.get("video") or "reels.mp4", "uzun": uzun,
                "vaqt": at or _next_slot(cfg, {x["vaqt"] for x in q if x["holat"] == "kutmoqda"}),
                "holat": "kutmoqda"}
        q.append(item)
        return item
    return config.update_state(add, brand)


def process_due(brand=None, force_id=None):
    cfg = config.load(brand)
    if not config.secrets(brand).get("youtube_refresh_token"):
        return
    vdir = config.video_dir(cfg)
    now = datetime.datetime.now().isoformat(timespec="minutes")
    due = [x for x in config.state(brand).get("youtube_navbat", [])
           if x["holat"] == "kutmoqda" and (x["id"] == force_id or (not force_id and x["vaqt"] <= now))]
    for item in due:
        def mark(st, **kw):
            for x in st.get("youtube_navbat", []):
                if x["id"] == item["id"]:
                    x.update(kw)
        try:
            config.update_state(lambda st: mark(st, holat="yuklanmoqda"), brand)
            d = upload(str(vdir / "tayyor" / item["papka"] / item.get("fayl", "reels.mp4")), item["sarlavha"], item["tavsif"],
                       item["teglar"], cfg["youtube"].get("maxfiylik", "public"), cfg["youtube"].get("kategoriya", "27"), brand)
            vid = d.get("id")
            real = (d.get("status") or {}).get("privacyStatus")
            config.update_state(lambda st: mark(st, holat="yuklandi", video_id=vid, maxfiylik=real,
                                                yuklandi=datetime.datetime.now().isoformat(timespec="minutes")), brand)
            try:   # tahlil uchun: video qaysi YouTube id bilan chiqqani natija.json da ham tursin
                nf = vdir / "tayyor" / item["papka"] / "natija.json"
                nat = json.load(open(nf)); nat["youtube_id"] = vid
                json.dump(nat, open(nf, "w"), ensure_ascii=False, indent=1)
            except (OSError, ValueError):
                pass
            extra = ""
            if real and real != cfg["youtube"].get("maxfiylik", "public"):
                extra = f" Diqqat: YouTube videoni '{real}' qilib qo'ydi (API audit hali o'tmagan, Qo'llanma 4.6)."
            if item.get("uzun"):
                thumb = vdir / "tayyor" / item["papka"] / "muqova.jpg"
                if thumb.exists():
                    try:
                        set_thumbnail(vid, thumb, brand)
                    except Exception as e:  # noqa: BLE001
                        extra += f" Muqova qo'yilmadi ({str(e)[:120]}): kanal tasdiqlanmagan bo'lishi mumkin."
            url = f"https://youtu.be/{vid}" if item.get("uzun") else f"https://youtube.com/shorts/{vid}"
            notify.send("YouTube ✅", f"{item['sarlavha']} yuklandi: {url}.{extra}", brand)
        except Exception as e:  # noqa: BLE001
            config.update_state(lambda st: mark(st, holat="xato", xato=str(e)[:500]), brand)
            notify.send("YouTube ❌", f"{item['sarlavha']}: {e}", brand)
