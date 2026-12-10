"""AI Office uchun MCP server (Streamable HTTP, http://127.0.0.1:8788/mcp).

Kirish: `Authorization: Bearer mak_...` token. Tokenlar panelda (AI Office bo'limi) yaratiladi; bazada faqat
sha256 xeshi saqlanadi. Har token o'z ruxsatlariga (scope) ega:

  oqish             holat, videolar, statistika, hisobotlar, kontent rejalar, Eduly lid statistikasi
  kontent           ssenariy va haftalik reja yozdirish, videoni YouTube navbatiga qo'yish
  reklama_qoralama  TO'XTATILGAN kampaniya yaratish, kampaniyani to'xtatish, hisobot tuzdirish
  reklama_pul       kampaniyani yoqish va budjetni o'zgartirish (Sozlamalardagi limitlar ichida)

Har bir chaqiruv data/brands/<brend>/ai_office_audit.log ga yoziladi (rad etilganlari ham).
"""
import datetime, functools, hashlib, json, secrets as pysecrets, threading

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings

from core import config, notify, tasks
from modules import avtovideo, eduly, kontent, meta, youtube

SCOPES = {
    "oqish": "Ko'rish va hisobot",
    "kontent": "Kontent yaratish va YouTube navbati",
    "reklama_qoralama": "Reklama qoralamasi va to'xtatish",
    "reklama_pul": "Reklamani yoqish va budjet (limit ichida)",
}
TOOL_SCOPE = {}  # tool nomi -> kerakli scope

mcp = MCPServer(
    name="shanghai-marketing",
    title="Shanghai School — Marketing Avtomat",
    instructions=(
        "Shanghai School marketing tizimi: video zavod, YouTube Shorts, Meta (Instagram/Facebook) reklama, "
        "kontent reja va Eduly CRM lid statistikasi. Uzoq ishlar (reja, qoralama, hisobot) vazifa id qaytaradi: "
        "natijani `vazifa_holati` bilan so'rang. Reklama yaratilganda doim TO'XTATILGAN bo'ladi; yoqish faqat "
        "`reklama_yoq` bilan va budjet limitlari ichida mumkin. Raqam va narxlarni faqat tizim bergan ma'lumotdan oling."
    ),
    version="1.0",
)


def tool(scope):
    """Vositani ro'yxatga oladi. Kutilgan xatolar (limit, kalit yo'q, Meta/Eduly javobi) AI Office'ga matni bilan qaytadi."""
    def deco(fn):
        TOOL_SCOPE[fn.__name__] = scope

        @functools.wraps(fn)
        def wrapped(*a, **kw):
            try:
                return fn(*a, **kw)
            except ToolError:
                raise
            except Exception as e:  # noqa: BLE001
                raise ToolError(str(e)) from e
        return mcp.tool(description=(fn.__doc__ or "").strip())(wrapped)
    return deco


# ---------------------------------------------------------------- tokenlar
def _hash(t):
    return hashlib.sha256(t.encode()).hexdigest()


def create_token(nom, scopes, brand=None):
    scopes = [s for s in scopes if s in SCOPES]
    if not scopes:
        raise ValueError("Kamida bitta ruxsat tanlang")
    raw = "mak_" + pysecrets.token_urlsafe(32)
    rec = {"id": pysecrets.token_hex(4), "nom": nom or "AI Office", "hash": _hash(raw), "scopes": scopes,
           "yaratildi": datetime.datetime.now().isoformat(timespec="minutes"), "oxirgi": None}
    with config._lock:
        config.save_secrets({"mcp_tokens": config.secrets(brand).get("mcp_tokens", []) + [rec]}, brand)
    notify.log(f"AI Office tokeni yaratildi: {rec['nom']} ({', '.join(scopes)})", brand)
    return raw, {k: v for k, v in rec.items() if k != "hash"}


def list_tokens(brand=None):
    return [{k: v for k, v in t.items() if k != "hash"} for t in config.secrets(brand).get("mcp_tokens", [])]


def revoke_token(tid, brand=None):
    with config._lock:
        toks = [t for t in config.secrets(brand).get("mcp_tokens", []) if t["id"] != tid]
        config.save_secrets({"mcp_tokens": toks}, brand)
    notify.log(f"AI Office tokeni bekor qilindi: {tid}", brand)


def _find_token(raw, brand=None):
    h = _hash(raw)
    return next((t for t in config.secrets(brand).get("mcp_tokens", []) if pysecrets.compare_digest(t["hash"], h)), None)


def audit(line, brand=None):
    with open(config.brand_dir(brand) / "ai_office_audit.log", "a") as f:
        f.write(f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {line}\n")


# ---------------------------------------------------------------- ASGI himoya qatlami
class AuthMiddleware:
    """Bearer token + scope tekshiruvi + audit. tools/call so'rovida qaysi tool chaqirilayotganini o'qiydi."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
        if not config.load()["ai_office"].get("yoqilgan"):
            return await self._deny(send, 503, "AI Office ulanishi panelda o'chirilgan")
        auth = headers.get("authorization", "")
        tok = _find_token(auth[7:].strip()) if auth.lower().startswith("bearer ") else None
        ip = headers.get("x-forwarded-for", (scope.get("client") or ["?"])[0])
        if not tok:
            audit(f"RAD (token yo'q/noto'g'ri) {scope.get('method')} {scope.get('path')} ip={ip}")
            return await self._deny(send, 401, "Token yaroqsiz")

        body = b""
        more = True
        while more:
            msg = await receive()
            body += msg.get("body", b"")
            more = msg.get("more_body", False)
        calls = []
        try:
            payload = json.loads(body) if body else None
            for m in (payload if isinstance(payload, list) else [payload] if payload else []):
                if m.get("method") == "tools/call":
                    calls.append(((m.get("params") or {}).get("name"), (m.get("params") or {}).get("arguments") or {}))
        except (json.JSONDecodeError, AttributeError):
            pass
        for name, args in calls:
            need = TOOL_SCOPE.get(name)
            if need and need not in tok["scopes"]:
                audit(f"RAD (ruxsat yo'q: {need}) token={tok['nom']} tool={name} ip={ip}")
                return await self._jsonrpc_error(send, payload, f"Bu token '{need}' ruxsatiga ega emas")
            audit(f"OK token={tok['nom']} tool={name} args={json.dumps(args, ensure_ascii=False)[:300]} ip={ip}")

        def touch(s):
            for t in s.get("mcp_tokens", []):
                if t["id"] == tok["id"]:
                    t["oxirgi"] = datetime.datetime.now().isoformat(timespec="minutes")
        if calls:
            with config._lock:
                sec = config.secrets()
                touch(sec)
                config.save_secrets({"mcp_tokens": sec.get("mcp_tokens", [])})

        sent = False

        async def replay():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()
        return await self.app(scope, replay, send)

    @staticmethod
    async def _deny(send, code, msg):
        b = json.dumps({"error": msg}, ensure_ascii=False).encode()
        await send({"type": "http.response.start", "status": code,
                    "headers": [(b"content-type", b"application/json"), (b"www-authenticate", b"Bearer")]})
        await send({"type": "http.response.body", "body": b})

    @staticmethod
    async def _jsonrpc_error(send, payload, msg):
        rid = payload.get("id") if isinstance(payload, dict) else None
        b = json.dumps({"jsonrpc": "2.0", "id": rid, "error": {"code": -32001, "message": msg}}, ensure_ascii=False).encode()
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"application/json")]})
        await send({"type": "http.response.body", "body": b})


# ---------------------------------------------------------------- OQISH
def _overview():
    import server  # aylanma importdan qochish uchun shu yerda
    return server.overview()


@tool("oqish")
def holat() -> dict:
    """Marketing tizimining umumiy holati: ulanishlar, navbatdagi va tayyor videolar soni, YouTube navbati, faol kampaniyalar."""
    o = _overview()
    return {"brend": o["brend"], "ulanishlar": o["ulanishlar"], "navbatda": [k["nom"] for k in o["kirish"]],
            "ishlanmoqda": [j["nom"] for j in o["ishlanmoqda"]], "tayyor_videolar": len(o["tayyor"]),
            "youtube_kutmoqda": sum(1 for x in o["youtube_navbat"] if x["holat"] == "kutmoqda"),
            "kampaniyalar": [{"id": c["id"], "nom": c["nom"], "holat": c["holat"], "budjet": c["budjet"], "valyuta": c["valyuta"]}
                             for c in o["meta_kampaniyalar"]], "oxirgi_hodisalar": o["jurnal"][-10:]}


@tool("oqish")
def videolar(limit: int = 20) -> list:
    """Tayyor videolar ro'yxati (eng yangisi birinchi): papka nomi, sarlavha, uzunlik, reklama roligi bormi va holati.
    holat: "yangi" (odam hali tekshirmagan), "tasdiqlangan" yoki "rad". YouTube navbati va reklama faqat "tasdiqlangan" videoga ishlaydi;
    tasdiqlashni faqat odam panelda qiladi, AI Office qila olmaydi."""
    return [{"papka": v["papka"], "sarlavha": (v.get("post") or {}).get("sarlavha"), "yaratildi": v.get("yaratildi"),
             "soniya": v.get("reels_soniya"), "reklama_roligi": v.get("reklama"), "holat": v.get("holat")}
            for v in _overview()["tayyor"][:limit]]


@tool("oqish")
def video_tafsilot(papka: str) -> dict:
    """Bitta tayyor videoning to'liq ma'lumoti: post matni, heshteglar, reklama matni, auditoriya tavsiyasi, transkript."""
    v = next((x for x in _overview()["tayyor"] if x["papka"] == papka), None)
    if not v:
        raise ValueError(f"'{papka}' topilmadi. `videolar` bilan ro'yxatni oling.")
    vdir = config.video_dir(config.load())
    tr = vdir / "tayyor" / papka / "transkript.txt"
    return {**{k: v.get(k) for k in ("papka", "yaratildi", "reels_soniya", "reklama", "post", "hook")},
            "transkript": tr.read_text()[:4000] if tr.exists() else ""}


@tool("oqish")
def youtube_navbati() -> list:
    """YouTube navbati va tarixi: sarlavha, chiqish vaqti, holat (kutmoqda/yuklandi/xato), video havolasi."""
    return [{"id": x["id"], "papka": x["papka"], "sarlavha": x["sarlavha"], "vaqt": x["vaqt"], "holat": x["holat"],
             "havola": f"https://youtube.com/shorts/{x['video_id']}" if x.get("video_id") else None, "xato": x.get("xato")}
            for x in config.state().get("youtube_navbat", [])]


@tool("oqish")
def telegram_navbati() -> list:
    """Telegram kanal navbati va tarixi: sarlavha, chiqish vaqti, holat (kutmoqda/joylandi/xato), post havolasi."""
    return [{k: x.get(k) for k in ("papka", "sarlavha", "vaqt", "holat", "havola", "xato")}
            for x in sorted(config.state().get("telegram_navbat", []), key=lambda x: x["vaqt"], reverse=True)[:30]]


@tool("oqish")
def reklama_statistika(davr: str = "last_7d") -> dict:
    """Meta reklama kampaniyalari statistikasi. davr: today, yesterday, last_7d, last_30d, this_month. Sarf, ko'rishlar, CTR, natija, natija narxi."""
    return {"valyuta": config.state().get("meta_valyuta"), "kampaniyalar": meta.insights(davr)}


@tool("oqish")
def hisobotlar_royxati() -> list:
    """AI targetolog tuzgan reklama hisobotlari ro'yxati (fayl nomlari, eng yangisi birinchi)."""
    return sorted((p.name for p in (config.brand_dir() / "hisobotlar").glob("*.md")), reverse=True)


@tool("oqish")
def hisobot_oqish(nom: str) -> str:
    """Bitta reklama hisobotining to'liq matni (Markdown). nom: hisobotlar_royxati'dagi fayl nomi."""
    from pathlib import Path
    p = config.brand_dir() / "hisobotlar" / Path(nom).name
    if not p.exists():
        raise ValueError("Hisobot topilmadi")
    return p.read_text()


@tool("oqish")
def kontent_rejalar(limit: int = 3) -> list:
    """Oxirgi haftalik kontent rejalar: har kun uchun tur, mavzu, ilmoq, ssenariy, CTA, post matni."""
    return kontent.list_plans()[:limit]


@tool("oqish")
def eduly_lidlar(kunlar: int = 30) -> dict:
    """Eduly CRM'dan oxirgi N kundagi lidlar statistikasi: jami, o'quvchiga aylangani, manba, kanal, bosqich, kurs, filial va kunlar bo'yicha. Ism/telefon berilmaydi."""
    return eduly.leads_summary(kunlar)


@tool("oqish")
def vazifa_holati(vazifa_id: str) -> dict:
    """Uzoq vazifaning holati (ishlamoqda / tayyor / xato) va natijasi."""
    return tasks.get(vazifa_id)


# ---------------------------------------------------------------- KONTENT
@tool("kontent")
def kontent_reja_yarat() -> dict:
    """Keyingi hafta uchun kontent reja yozdiradi (2-4 daqiqa). Vazifa id qaytaradi: natijani vazifa_holati bilan oling."""
    return tasks.run_task(kontent.week_plan, None, kim="ai_office")


@tool("kontent")
def ssenariy_yoz(mavzu: str, tur: str = "MINI-DARS", uzunlik_soniya: int = 45) -> dict:
    """Bitta suratga olishga tayyor video ssenariy yozdiradi. tur: MINI-DARS, NATIJA, TREND, HISSIY, SAHNA ORTIDA, TAKLIF. Vazifa id qaytaradi."""
    return tasks.run_task(kontent.one_script, mavzu, tur, int(uzunlik_soniya), None, kim="ai_office")


@tool("kontent")
def youtube_navbatga_qoy(papka: str, vaqt: str = "") -> dict:
    """Tayyor videoni YouTube Shorts navbatiga qo'yadi. vaqt: 'YYYY-MM-DDTHH:MM' (bo'sh bo'lsa keyingi bo'sh vaqt)."""
    it = youtube.enqueue(papka, None, at=vaqt or None)
    return it or {"xato": "Bu video allaqachon navbatda yoki yuklangan"}


@tool("oqish")
def avtovideo_royxat() -> dict:
    """Suratga olmasdan yasash mumkin bo'lgan videolar (o'quvchi natijasi, ustoz, guruhga qabul, markaz raqamlari): kalit, tur, nomi, yasalganmi, faktlar eskirganmi."""
    r = avtovideo.candidates()
    return {**r, "royxat": [{k: c.get(k) for k in ("kalit", "tur_nomi", "nom", "izoh", "qilingan", "eskirgan")} for c in r["royxat"]]}


@tool("kontent")
def avtovideo_yasash(kalit: str) -> dict:
    """avtovideo_royxat'dagi kalit bo'yicha tayyor Reels yasaydi (30 s - 3 daqiqa). Vazifa id qaytaradi; natijada tayyor papka nomi bo'ladi."""
    return tasks.run_task(avtovideo.make, kalit, brand=None, kim="ai_office")


@tool("kontent")
def dars_video_yasash(mavzu: str, yonalish: str = "") -> dict:
    """Istalgan mavzu bo'yicha ovozsiz animatsion mini-dars Reels yasaydi (qoida, misol, taqqos, test). Masalan: mavzu="Present Perfect", yonalish="Ingliz tili". 2-4 daqiqa; vazifa id qaytaradi."""
    return tasks.run_task(avtovideo.make_topic, mavzu, yonalish, brand=None, kim="ai_office")


# ---------------------------------------------------------------- REKLAMA QORALAMA
@tool("reklama_qoralama")
def reklama_qoralama_yarat(papka: str, kunlik_budjet: float, kunlar: int = 7) -> dict:
    """Tayyor videodan Meta (Instagram+Facebook) kampaniyasini TO'XTATILGAN holatda yaratadi. Pul sarflanmaydi. Vazifa id qaytaradi; natijada kampaniya id bo'ladi."""
    lim = config.load()["ai_office"]
    if float(kunlik_budjet) > float(lim["max_kampaniya_budjet"]):
        raise ValueError(f"Kunlik budjet limiti {lim['max_kampaniya_budjet']}. Kattaroq budjet faqat panel orqali.")
    return tasks.run_task(meta.create_draft, papka, float(kunlik_budjet), int(kunlar), brand=None, kim="ai_office")


@tool("reklama_qoralama")
def reklama_toxtat(kampaniya_id: str, sabab: str = "") -> dict:
    """Kampaniyani to'xtatadi (pul sarflanishi to'xtaydi)."""
    r = meta.set_status(kampaniya_id, "PAUSED", None, sabab=f"AI Office: {sabab}")
    notify.send("AI Office ⏸", f"Kampaniya {kampaniya_id} to'xtatildi. Sabab: {sabab or '—'}")
    return r


@tool("reklama_qoralama")
def reklama_hisobot_yarat(davr: str = "last_7d") -> dict:
    """AI targetolog hisobotini hozir tuzdiradi (statistika + Eduly lidlari + tavsiyalar). Vazifa id qaytaradi."""
    return tasks.run_task(meta.report, None, davr, kim="ai_office")


# ---------------------------------------------------------------- REKLAMA PUL
def _active_daily_total(exclude=None):
    """Hozir YOQILGAN tizim kampaniyalarining kunlik budjetlari yig'indisi (sarf tezligi)."""
    return sum(float(c.get("budjet", 0)) for c in config.state().get("meta_kampaniyalar", [])
               if c.get("holat") == "ACTIVE" and c["id"] != exclude)


@tool("reklama_pul")
def reklama_yoq(kampaniya_id: str, sabab: str) -> dict:
    """TO'XTATILGAN kampaniyani yoqadi: PUL SARFLANA BOSHLAYDI. Faqat tizim yaratgan kampaniyalar, kunlik limit ichida. sabab majburiy (nega yoqilyapti)."""
    lim = config.load()["ai_office"]
    rec = next((c for c in config.state().get("meta_kampaniyalar", []) if c["id"] == kampaniya_id), None)
    if not rec:
        raise ValueError("Faqat shu tizim yaratgan kampaniyani yoqish mumkin.")
    if float(rec["budjet"]) > float(lim["max_kampaniya_budjet"]):
        raise ValueError(f"Kampaniya budjeti ({rec['budjet']}) limitdan ({lim['max_kampaniya_budjet']}) katta: panel orqali yoqing.")
    used = _active_daily_total(exclude=kampaniya_id)
    if used + float(rec["budjet"]) > float(lim["kunlik_jami_limit"]):
        raise ValueError(f"Jami kunlik limit {lim['kunlik_jami_limit']} {rec['valyuta']}: hozir yoqilganlar {used}/kun. "
                         "Boshqasini to'xtating yoki panel orqali yoqing.")
    r = meta.set_status(kampaniya_id, "ACTIVE", None, sabab=f"AI Office: {sabab}")
    notify.send("AI Office ▶ PUL SARFLANMOQDA",
                f"{rec['nom']} yoqildi: {rec['budjet']} {rec['valyuta']}/kun, {rec['kunlar']} kun. Sabab: {sabab}. To'xtatish: panel → Reklama.")
    return r


@tool("reklama_pul")
def reklama_budjet(kampaniya_id: str, yangi_kunlik_budjet: float, sabab: str) -> dict:
    """Tizim yaratgan kampaniyaning kunlik budjetini o'zgartiradi (limit ichida). sabab majburiy."""
    lim = config.load()["ai_office"]
    if float(yangi_kunlik_budjet) > float(lim["max_kampaniya_budjet"]):
        raise ValueError(f"Limit: {lim['max_kampaniya_budjet']}/kun. Kattaroq budjet faqat panel orqali.")
    rec = next((c for c in config.state().get("meta_kampaniyalar", []) if c["id"] == kampaniya_id), None)
    if rec and rec.get("holat") == "ACTIVE" and \
            _active_daily_total(exclude=kampaniya_id) + float(yangi_kunlik_budjet) > float(lim["kunlik_jami_limit"]):
        raise ValueError(f"Jami kunlik limit {lim['kunlik_jami_limit']} oshib ketadi. Panel orqali o'zgartiring.")
    r = meta.set_budget(kampaniya_id, float(yangi_kunlik_budjet), None, sabab=f"AI Office: {sabab}")
    notify.send("AI Office 💰", f"Kampaniya {kampaniya_id} budjeti {yangi_kunlik_budjet}/kun qilindi. Sabab: {sabab}")
    return r


# ---------------------------------------------------------------- ishga tushirish
def build_app():
    app = mcp.streamable_http_app(
        streamable_http_path="/mcp", json_response=True, stateless_http=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))
    return AuthMiddleware(app)


def start_in_thread(port=None):
    import uvicorn
    port = int(port or config.load()["ai_office"].get("port", 8788))
    srv = uvicorn.Server(uvicorn.Config(build_app(), host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=srv.run, daemon=True, name="mcp").start()
    notify.log(f"AI Office MCP: http://127.0.0.1:{port}/mcp")
    return srv
