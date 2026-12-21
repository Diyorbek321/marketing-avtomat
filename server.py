"""Marketing Avtomat — boshqaruv paneli serveri.

  .venv/bin/python server.py            http://127.0.0.1:8787
Faqat shu kompyuterdan ochiladi (127.0.0.1). Tashqi tarmoqqa ochilmaydi, chunki ichida tokenlar bor.
"""
import datetime, json, mimetypes, os, re, shutil, subprocess, sys, threading, traceback, urllib.parse, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from core import ai, config, notify, sohalar, xarajat  # noqa: E402
from modules import avtovideo, davinci, eduly, ovoz, tahrir, tasdiq, telegram_kanal, zaxira, kontent, meta, youtube  # noqa: E402
from modules import instagram, musiqa, oquvchi, sifat, tahlil, tg_bot  # noqa: E402
import scheduler  # noqa: E402

PORT = int(os.environ.get("MA_PORT", "8787"))
HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
from core.tasks import TASKS, run_task  # noqa: E402


def refresh_facts(brand=None):
    """Eduly loyihasidagi dump_script_facts.py ni ishga tushiradi (prod bazadan faqat o'qiydi, SSH kalitingiz bilan)."""
    ff = Path(os.path.expanduser(config.load(brand).get("faktlar_fayli", "")))
    script = ff.parent.parent / "backend" / "scripts" / "dump_script_facts.py"
    if not script.exists():
        raise RuntimeError(f"Yangilash skripti topilmadi: {script}")
    r = subprocess.run(["/usr/bin/python3", str(script)], cwd=str(script.parents[2]), capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        raise RuntimeError("Faktlarni yangilab bo'lmadi:\n" + (r.stdout + r.stderr)[-1200:])
    notify.log("Faktlar fayli yangilandi", brand)
    return {"ok": True, "yangilandi": json.load(open(ff)).get("avto", {}).get("yangilandi")}


def mask(v):
    return bool(v)


# ---------------------------------------------------------------- holat (dashboard)
def tail(path, n=12):
    try:
        return open(path).read().splitlines()[-n:]
    except OSError:
        return []


def overview(brand=None):
    cfg = config.load(brand)
    sec = config.secrets(brand)
    st = config.state(brand)
    vdir = config.video_dir(cfg)
    kirish = []
    (vdir / "kirish-studio").mkdir(exist_ok=True)
    for p in sorted(list((vdir / "kirish").iterdir()) + list((vdir / "kirish-uzun").iterdir())
                    + list((vdir / "kirish-studio").iterdir())):
        if p.name.startswith("."):
            continue
        files = [f for f in (p.rglob("*") if p.is_dir() else [p]) if f.is_file() and not f.name.startswith(".")]
        kirish.append({"nom": p.name, "fayllar": len(files), "hajm_mb": round(sum(f.stat().st_size for f in files) / 1e6, 1)})
    ish = []
    lock = vdir / "ish" / ".lock"
    if lock.exists():
        dirs = sorted((d for d in (vdir / "ish").iterdir() if d.is_dir() and d.name != "ovoz-kesh"), key=lambda d: d.stat().st_mtime)
        if dirs:
            ish.append({"nom": dirs[-1].name, "log": tail(dirs[-1] / "log.txt")})
    tayyor = []
    for p in sorted((vdir / "tayyor").glob("*/natija.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            n = json.load(open(p))
        except (OSError, json.JSONDecodeError):
            continue
        d = p.parent
        n.update(papka=d.name, fayllar=sorted(f.name for f in d.iterdir() if f.is_file()), holat=tasdiq.holat(n))
        tayyor.append(n)
    xato = [{"nom": d.name, "log": tail(d / "log.txt", 20)} for d in sorted((vdir / "xato").iterdir(), reverse=True) if d.is_dir()][:10]
    nav = st.get("youtube_navbat", [])
    return {
        "brend": cfg["brend_nomi"], "brendlar": config.list_brands(),
        "ulanishlar": {
            "ai": cfg["ai"]["rejim"], "ai_tayyor": cfg["ai"]["rejim"] == "claude_cli" or mask(sec.get("anthropic_api_key")),
            "youtube": mask(sec.get("youtube_refresh_token")), "youtube_client": mask(sec.get("youtube_client_json")),
            "meta": mask(sec.get("meta_token")) and bool(cfg["meta"].get("ad_account_id")),
            "telegram": bool(sec.get("relay_secret") and cfg["eduly"].get("api_url"))   # relay: Eduly «Shanghai Assistant» bot
                        or bool(mask(sec.get("telegram_bot_token")) and cfg["telegram"].get("yoqilgan")),
            "telegram_kanal": mask(sec.get("telegram_bot_token")) and bool(cfg["telegram"].get("kanal")),
            "eduly": mask(sec.get("eduly_token")),
            "ai_office": bool(cfg["ai_office"].get("yoqilgan")) and bool(sec.get("mcp_tokens")),
        },
        "video_papka": str(vdir), "kirish": kirish, "ishlanmoqda": ish, "tayyor": tayyor, "xatolar": xato,
        "youtube_navbat": sorted(nav, key=lambda x: x["vaqt"], reverse=True)[:50],
        "telegram_navbat": sorted(st.get("telegram_navbat", []), key=lambda x: x["vaqt"], reverse=True)[:50],
        "meta_kampaniyalar": list(reversed(st.get("meta_kampaniyalar", [])))[:30],
        "meta_valyuta": st.get("meta_valyuta"),
        "hisobotlar": sorted((p.name for p in (config.brand_dir(brand) / "hisobotlar").glob("*.md")), reverse=True)[:30],
        "jurnal": tail(config.brand_dir(brand) / "jurnal.log", 40),
        "zavod_agent": (agent := subprocess.run(["launchctl", "list", "uz.shanghai.videozavod"], capture_output=True).returncode == 0),
        "ogohlantirishlar": zaxira.salomatlik(brand, agent),
    }


# ---------------------------------------------------------------- HTTP
class H(BaseHTTPRequestHandler):
    server_version = "MarketingAvtomat/1.0"

    def log_message(self, *a):
        pass

    # --- helpers
    def _json(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    def _guard(self):
        # DNS-rebinding himoyasi: faqat localhost nomi bilan kelgan so'rovlar qabul qilinadi
        if self.headers.get("Host") not in HOSTS:
            self.send_error(403, "Faqat localhost")
            return False
        if self.command != "GET":
            origin = self.headers.get("Origin")
            if origin and urllib.parse.urlparse(origin).netloc not in HOSTS:
                self.send_error(403, "Begona sayt")
                return False
        return True

    def _brand(self, q):
        b = (q.get("brand") or [None])[0]
        return b if b in config.list_brands() else None

    def _file(self, path: Path):
        if not path.is_file():
            return self.send_error(404)
        size = path.stat().st_size
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if path.suffix in (".srt", ".md", ".txt", ".log"):
            ctype = "text/plain; charset=utf-8"
        elif path.suffix == ".html":
            ctype = "text/html; charset=utf-8"
        rng = self.headers.get("Range")
        start, end = 0, size - 1
        if rng and (m := re.match(r"bytes=(\d*)-(\d*)", rng)):
            if m.group(1):
                start = int(m.group(1)); end = int(m.group(2)) if m.group(2) else size - 1
            else:
                start = size - int(m.group(2))
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = f.read(min(1 << 20, left))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    return
                left -= len(chunk)

    # --- GET
    def do_GET(self):
        if not self._guard():
            return
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        brand = self._brand(q)
        p = u.path
        try:
            if p in ("/", "/index.html"):
                return self._file(ROOT / "web" / "index.html")
            if p.startswith("/static/"):
                f = (ROOT / "web" / p[len("/static/"):]).resolve()
                return self._file(f) if str(f).startswith(str(ROOT / "web")) else self.send_error(404)
            if re.fullmatch(r"/ovoz/[0-9a-f]{20}\.mp3", p):  # yasalgan ovozlarni panelda eshitish
                return self._file(config.video_dir(config.load(brand)) / "ish" / "ovoz-kesh" / p.rsplit("/", 1)[1])
            if p == "/api/tahrir":
                try:
                    return self._json(tahrir.load((q.get("papka") or [""])[0], brand))
                except tahrir.TahrirError as e:
                    return self._json({"xato": str(e)}, 404)
            if p == "/api/zaxira":
                d = zaxira.papka(brand)
                files = sorted(d.glob("marketing-zaxira-*.tar.gz"), reverse=True) if d.exists() else []
                st = config.state(brand)
                return self._json({"papka": str(d), "icloud": str(d).startswith(str(zaxira.ICLOUD)), "oxirgi": st.get("zaxira_oxirgi"),
                                   "fayllar": [{"nom": f.name, "mb": round(f.stat().st_size / 1e6, 1)} for f in files]})
            if p == "/api/ovoz":
                try:
                    return self._json({"sozlama": ovoz.sozlama(brand), "ovozlar": ovoz.royxat(brand, "yangila" in q),
                                       "obuna": ovoz.obuna(brand)})
                except ovoz.OvozError as e:
                    return self._json({"xato": str(e)}, 400)
            if p in ("/brend/logo.png", "/brend/avatar.jpg"):  # panel bezagi uchun faqat shu ikki fayl
                f = config.video_dir(config.load(brand)) / "brend" / p.rsplit("/", 1)[1]
                return self._file(f) if f.exists() else self.send_error(404)
            if p.startswith("/fayl/"):
                vdir = config.video_dir(config.load(brand)).resolve()
                f = (vdir / urllib.parse.unquote(p[len("/fayl/"):])).resolve()
                if not str(f).startswith(str(vdir / "tayyor")) and not str(f).startswith(str(vdir / "xato")):
                    return self.send_error(403)
                return self._file(f)
            if p == "/api/holat":
                return self._json(overview(brand))
            if p == "/api/brendlar":
                out = []
                for slug in config.list_brands():
                    c = config.load(slug)
                    out.append({"id": slug, "nom": c.get("brend_nomi") or slug, "soha": c.get("soha"),
                                "standart": slug == config.DEFAULT_BRAND})
                return self._json({"brendlar": out, "sohalar": {k: v["nom"] for k, v in sohalar.SOHALAR.items()}})
            if p == "/api/bot":
                if not config.secrets(brand).get("telegram_bot_token") and not tg_bot.relay_yoqilgan(brand):
                    return self._json({"token": False})
                try:
                    return self._json({"token": True, **tg_bot.bot_info(brand)})
                except tg_bot.TgError as e:
                    return self._json({"token": True, "xato": str(e)})
            if p == "/api/tahlil":
                return self._json(tahlil.hisobot(brand, int((q.get("kun") or ["7"])[0])))
            if p == "/api/musiqa":
                return self._json(musiqa.royxat(brand))
            if p == "/api/instagram/tahlil":
                c = config.load(brand)
                return self._json({"tayyor": bool(config.secrets(brand).get("meta_token") and c["meta"].get("instagram_id")),
                                   "oxirgi": instagram.oxirgi(brand)})
            if p == "/api/xarajat":
                ishlar = []
                for r in reversed(xarajat.oqi(brand)):
                    if r.get("ish") and r["ish"] not in ishlar:
                        ishlar.append(r["ish"])
                return self._json({"oylik": xarajat.oylik(brand),
                                   "videolar": [xarajat.video_tannarxi(n, brand) for n in ishlar[:30]]})
            if p == "/api/sozlamalar":
                sec = config.secrets(brand)
                return self._json({"sozlamalar": config.load(brand), "maxfiy": {k: mask(sec.get(k)) for k in config.SECRET_KEYS},
                                   "sohalar": {k: v["nom"] for k, v in sohalar.SOHALAR.items()}})
            if p.startswith("/api/vazifa/"):
                return self._json(TASKS.get(p.rsplit("/", 1)[1], {"holat": "topilmadi"}))
            if p == "/api/meta/kampaniyalar":
                return self._json({"data": meta.insights((q.get("davr") or ["last_7d"])[0], brand),
                                   "valyuta": config.state(brand).get("meta_valyuta")})
            if p.startswith("/api/hisobot/"):
                name = Path(urllib.parse.unquote(p.rsplit("/", 1)[1])).name
                return self._file(config.brand_dir(brand) / "hisobotlar" / name)
            if p == "/api/kontent":
                return self._json(kontent.list_plans(brand))
            if p == "/api/aioffice":
                import mcp_server
                cfg = config.load(brand)["ai_office"]
                audit = config.brand_dir(brand) / "ai_office_audit.log"
                return self._json({"tokenlar": mcp_server.list_tokens(brand), "ruxsatlar": mcp_server.SCOPES,
                                   "vositalar": mcp_server.TOOL_SCOPE, "port": cfg.get("port", 8788),
                                   "audit": tail(audit, 60)})
            if p == "/api/avtovideo":
                return self._json(avtovideo.candidates(brand))
            if p == "/api/oquvchi":
                return self._json({"royxat": oquvchi.royxat(brand)})
            if p == "/api/qollanma":
                return self._file(ROOT / "QOLLANMA.md")
            if p == "/oauth/youtube":
                if q.get("error"):
                    raise youtube.YTError(q["error"][0])
                ch = youtube.finish_auth(q["code"][0], q["state"][0])
                notify.log(f"YouTube ulandi: {ch['nom']}")
                self.send_response(302); self.send_header("Location", "/#youtube"); self.end_headers()
                return
            return self.send_error(404)
        except Exception as e:  # noqa: BLE001
            notify.log("GET xato:\n" + traceback.format_exc())
            return self._json({"xato": str(e)}, 400)

    # --- PUT (video yuklash: brauzerdan to'g'ridan-to'g'ri kirish/ papkasiga)
    def do_PUT(self):
        if not self._guard():
            return
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        if u.path not in ("/api/yuklash", "/api/musiqa"):
            return self.send_error(404)
        brand = self._brand(q)
        if u.path == "/api/musiqa":   # musiqa kutubxonasiga trek: vaqtincha faylga, keyin me'yorlab kutubxonaga
            import tempfile
            ext = Path((q.get("fayl") or ["trek.mp3"])[0]).suffix.lower()
            if ext not in musiqa.EXT:
                return self._json({"xato": "Faqat audio fayl: " + ", ".join(sorted(musiqa.EXT))}, 400)
            left = int(self.headers.get("Content-Length") or 0)
            if left > 80e6:
                return self._json({"xato": "Fayl 80 MB dan katta"}, 400)
            with tempfile.NamedTemporaryFile(suffix=ext) as tf:
                while left > 0:
                    chunk = self.rfile.read(min(1 << 20, left))
                    if not chunk:
                        break
                    tf.write(chunk); left -= len(chunk)
                tf.flush()
                try:
                    return self._json(musiqa.qosh(tf.name, (q.get("kayfiyat") or ["iliq"])[0], brand,
                                                  nom=Path((q.get("fayl") or ["trek"])[0]).stem))
                except (ValueError, RuntimeError) as e:
                    return self._json({"xato": str(e)}, 400)
        vdir = config.video_dir(config.load(brand))
        folder = re.sub(r"[^A-Za-z0-9_\-]+", "-", (q.get("papka") or ["video"])[0]).strip("-") or "video"
        fname = Path((q.get("fayl") or ["klip.mp4"])[0]).name
        sub = {"uzun": "kirish-uzun", "studio": "kirish-studio", "oquvchi": "kirish-oquvchi"}.get((q.get("tur") or [""])[0], "kirish")
        dest = vdir / sub / folder
        dest.mkdir(parents=True, exist_ok=True)
        part = dest / (fname + ".part")
        left = int(self.headers.get("Content-Length") or 0)
        with open(part, "wb") as f:
            while left > 0:
                chunk = self.rfile.read(min(1 << 20, left))
                if not chunk:
                    break
                f.write(chunk); left -= len(chunk)
        if left:
            part.unlink(missing_ok=True)
            return self._json({"xato": "Yuklash uzilib qoldi"}, 400)
        os.replace(part, dest / fname)
        return self._json({"ok": True, "papka": folder, "fayl": fname})

    # --- POST
    def do_POST(self):
        if not self._guard():
            return
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        brand = self._brand(q)
        p = u.path
        try:
            b = self._body()
            if p == "/api/sozlamalar":
                if b.get("sozlamalar"):
                    config.save(b["sozlamalar"], brand)
                sec = {k: v for k, v in (b.get("maxfiy") or {}).items() if k in config.SECRET_KEYS and v not in ("", None)}
                if b.get("ochir"):
                    sec.update({k: None for k in b["ochir"] if k in config.SECRET_KEYS})
                if sec:
                    config.save_secrets(sec, brand)
                return self._json({"ok": True})
            if p == "/api/brend/yangi":
                extra = {k: b.get(k) for k in ("telefon", "username", "brend", "til") if b.get(k)}
                if isinstance(b.get("vizual"), dict):
                    extra["vizual"] = {k: v for k, v in b["vizual"].items()
                                       if k in sohalar.VIZUAL_STANDART and re.match(r"^#[0-9a-fA-F]{6}$", str(v))}
                c = config.create_brand(str(b.get("id", "")).strip().lower(), str(b.get("nom", "")).strip(),
                                        b.get("soha", "boshqa"), **extra)
                return self._json({"ok": True, "brend": c["brend_nomi"]})
            if p == "/api/ai/test":
                return self._json({"javob": ai.ask("Bir jumla bilan o'zbekcha salom ayt.", brand)[:300]})
            if p.startswith("/api/telegram/kanal") or p in ("/api/telegram/navbat", "/api/telegram/hozir", "/api/telegram/olib_tashla"):
                try:
                    if p == "/api/telegram/kanal":
                        return self._json(telegram_kanal.tekshir(brand))
                    if p == "/api/telegram/navbat":
                        it = telegram_kanal.enqueue(b["papka"], brand, at=b.get("vaqt") or None)
                        return self._json(it or {"xato": "Bu video allaqachon navbatda yoki kanalga joylangan"})
                    if p == "/api/telegram/hozir":
                        return self._json(run_task(telegram_kanal.process_due, brand, force_id=b["id"]))
                    if p == "/api/telegram/olib_tashla":
                        config.update_state(lambda s: s.__setitem__("telegram_navbat", [x for x in s.get("telegram_navbat", []) if x["id"] != b["id"]]), brand)
                        return self._json({"ok": True})
                except telegram_kanal.TgError as e:
                    return self._json({"xato": str(e)}, 400)
            if p == "/api/telegram/test":
                ok = notify.telegram("✅ Marketing Avtomat: Telegram ulandi.", brand, force=True)
                return self._json({"ok": ok})
            if p == "/api/studio/mavzu":  # Shorts Studio: video nima haqida (kliplardan OLDIN yoziladi)
                vdir = config.video_dir(config.load(brand))
                folder = re.sub(r"[^A-Za-z0-9_\-]+", "-", str(b.get("papka") or "")).strip("-")
                if not folder:
                    return self._json({"xato": "Papka nomi yo'q"}, 400)
                d = vdir / "kirish-studio" / folder
                d.mkdir(parents=True, exist_ok=True)
                (d / "mavzu.txt").write_text(str(b.get("matn") or "")[:4000])
                return self._json({"ok": True})
            if p == "/api/zavod/hozir":
                subprocess.Popen([sys.executable, "-m", "modules.zavod", "--hozir"] + (["--brand", brand] if brand else []),
                                 cwd=str(ROOT), stdout=open(config.brand_dir(brand) / "zavod.log", "a"), stderr=subprocess.STDOUT,
                                 start_new_session=True)
                return self._json({"ok": True})
            if p == "/api/zavod/ochir":
                vdir = config.video_dir(config.load(brand))
                name = Path(b["papka"]).name
                src = vdir / b.get("joy", "tayyor") / name
                if src.exists():
                    arch = vdir / "_arxiv"; arch.mkdir(exist_ok=True)
                    shutil.move(str(src), str(arch / f"{name}-{datetime.datetime.now():%Y%m%d%H%M%S}"))
                return self._json({"ok": True})
            if p == "/api/finder":
                vdir = config.video_dir(config.load(brand))
                target = vdir / Path(b.get("papka", "")).name if b.get("papka") else vdir
                sub = b.get("joy")
                if sub in ("kirish", "tayyor", "xato", "musiqa", "brend"):
                    target = vdir / sub / (Path(b["papka"]).name if b.get("papka") else "")
                subprocess.run(["open", str(target)])
                return self._json({"ok": True})
            if p == "/api/youtube/ulash":
                return self._json({"url": youtube.auth_url(f"http://127.0.0.1:{PORT}/oauth/youtube", brand)})
            if p == "/api/youtube/kanal":
                return self._json(youtube.channel(brand))
            if p == "/api/youtube/navbat":
                it = youtube.enqueue(b["papka"], brand, at=b.get("vaqt") or None)
                return self._json(it or {"xato": "Bu video allaqachon navbatda yoki yuklangan"})
            if p == "/api/youtube/hozir":
                return self._json(run_task(youtube.process_due, brand, force_id=b["id"]))
            if p == "/api/youtube/olib_tashla":
                config.update_state(lambda s: s.__setitem__("youtube_navbat", [x for x in s.get("youtube_navbat", []) if x["id"] != b["id"]]), brand)
                return self._json({"ok": True})
            if p == "/api/meta/top":
                return self._json(meta.discover(brand))
            if p == "/api/meta/tekshir":
                return self._json(meta.check(brand))
            if p == "/api/meta/qoralama":
                return self._json(run_task(meta.create_draft, b["papka"], b.get("budjet"), b.get("kunlar"), brand=brand))
            if p == "/api/meta/holat":
                return self._json(meta.set_status(b["id"], b["holat"], brand))
            if p == "/api/meta/hisobot":
                return self._json(run_task(meta.report, brand, b.get("davr", "last_7d")))
            if p == "/api/aioffice/token":
                import mcp_server
                raw, rec = mcp_server.create_token(b.get("nom", "AI Office"), b.get("scopes", []), brand)
                return self._json({"token": raw, **rec})
            if p == "/api/aioffice/bekor":
                import mcp_server
                mcp_server.revoke_token(b["id"], brand)
                return self._json({"ok": True})
            if p.startswith("/api/oquvchi/"):
                papka = re.sub(r"[^A-Za-z0-9_\-]+", "-", str(b.get("papka") or "")).strip("-")
                if not papka:
                    return self._json({"xato": "Papka nomi yo'q"}, 400)
                try:
                    if p == "/api/oquvchi/boshlash":
                        oquvchi.boshlash(papka, b.get("malumot") or {}, brand)
                        return self._json(run_task(oquvchi.tayyorla, papka, brand=brand))
                    if p == "/api/oquvchi/qayta":
                        return self._json(run_task(oquvchi.tayyorla, papka, brand=brand))
                    if p == "/api/oquvchi/saqla":
                        oquvchi.reja_saqla(papka, b.get("reja") or {}, brand)
                        return self._json({"ok": True})
                    if p == "/api/oquvchi/yasash":
                        if b.get("reja"):
                            oquvchi.reja_saqla(papka, b["reja"], brand)
                        return self._json(run_task(oquvchi.yasash, papka, brand=brand))
                except (oquvchi.OquvchiError, OSError, KeyError) as e:
                    return self._json({"xato": str(e)}, 400)
            if p == "/api/avtovideo/yasash":
                return self._json(run_task(avtovideo.make, b["kalit"], brand=brand, ovoz_id=b.get("ovoz") or None))
            if p == "/api/bot/ulash":
                try:
                    r = tg_bot.ulash(brand)
                except tg_bot.TgError as e:
                    return self._json({"xato": str(e)}, 400)
                c = config.load(brand); c["telegram"]["yoqilgan"] = True; config.save(c, brand)  # xabarnomalar ham shu chatga
                return self._json(r)
            if p == "/api/bot/navbat":   # tekshirilmagan videolarni egaga yuborish
                def yubor_hammasi():
                    return [dict(papka=x, **tg_bot.tasdiqqa_yubor(x, brand, qayta=bool(b.get("qayta")))) for x in tg_bot.kutayotganlar(brand)[:15]]
                return self._json(run_task(yubor_hammasi))
            if p == "/api/sifat":
                return self._json(run_task(sifat.papka_tekshir, b["papka"], brand))
            if p == "/api/instagram/tahlil":
                return self._json(run_task(instagram.tahlil, brand=brand, n=int(b.get("n") or 25)))
            if p == "/api/instagram/yubor":
                t = instagram.oxirgi(brand)
                if not t:
                    return self._json({"xato": "Hali tahlil qilinmagan"}, 400)
                return self._json({"ok": bool(tg_bot.egaga(instagram.matn(t), brand))})
            if p == "/api/tahlil/yubor":
                return self._json({"ok": bool(tg_bot.egaga(tahlil.matn(tahlil.hisobot(brand)), brand))})
            if p == "/api/musiqa/ochir":
                return self._json({"ok": musiqa.ochir(b["kayfiyat"], b["fayl"], brand)})
            if p == "/api/tasdiq":
                try:
                    return self._json(tasdiq.ozgartir(b["papka"], b["holat"], brand))
                except (tasdiq.TasdiqError, OSError) as e:
                    return self._json({"xato": str(e)}, 400)
            if p == "/api/tahrir":
                args = dict(iboralar=b.get("iboralar"), hook=b.get("hook"), post=b.get("post"), brand=brand)
                if not b.get("iboralar") and not b.get("hook"):   # faqat matn: darhol
                    try:
                        return self._json(tahrir.save(b["papka"], **args))
                    except tahrir.TahrirError as e:
                        return self._json({"xato": str(e)}, 400)
                return self._json(run_task(tahrir.save, b["papka"], **args))
            if p == "/api/ovoz/namuna":
                matn = (b.get("matn") or "").strip()[:600]
                try:
                    f, info = ovoz.gapir(matn, b.get("ovoz") or None, brand, b.get("model") or None)
                except ovoz.OvozError as e:
                    return self._json({"xato": str(e)}, 400)
                return self._json({"url": f"/ovoz/{f.name}", "belgi": info["belgi"]})
            if p == "/api/davinci":
                return self._json(run_task(davinci.export, Path(b["papka"]).name, brand=brand))
            if p == "/api/zaxira":
                return self._json(run_task(zaxira.qil, brand))
            if p == "/api/finder/yol":
                target = Path(b["yol"]).resolve()
                if not (str(target).startswith(str(davinci.OUT_ROOT)) or str(target).startswith(str(zaxira.papka(brand).resolve()))):
                    return self._json({"xato": "Ruxsat yo'q"}, 403)
                subprocess.run(["open", str(target)])
                return self._json({"ok": True})
            if p == "/api/avtovideo/mavzu":
                return self._json(run_task(avtovideo.make_topic, b["mavzu"], b.get("yonalish", ""), brand=brand,
                                           ovoz_id=b.get("ovoz") or None))
            if p == "/api/faktlar/yangila":
                return self._json(run_task(refresh_facts, brand))
            if p == "/api/eduly/tekshir":
                return self._json(eduly.check(brand))
            if p == "/api/kontent/reja":
                return self._json(run_task(kontent.week_plan, brand))
            if p == "/api/kontent/ssenariy":
                return self._json(run_task(kontent.one_script, b["mavzu"], b.get("tur", "MINI-DARS"), int(b.get("uzunlik", 45)), brand))
            return self.send_error(404)
        except Exception as e:  # noqa: BLE001
            notify.log("POST xato:\n" + traceback.format_exc(), brand)
            return self._json({"xato": str(e)}, 400)


def main():
    config.brand_dir()  # standart brend papkasi bo'lsin
    stop = scheduler.start()
    tg_bot.start()   # Telegram tugmalari (✅/❌) uchun uzun so'rov oqimi
    try:
        import mcp_server
        mcp_server.start_in_thread()
    except Exception as e:  # noqa: BLE001  — MCP ishlamasa ham panel ishlayversin
        notify.log(f"AI Office MCP ishga tushmadi: {e}")
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    notify.log(f"Panel ishga tushdi: http://127.0.0.1:{PORT}")
    try:
        srv.serve_forever()
    finally:
        stop.set()


if __name__ == "__main__":
    main()
