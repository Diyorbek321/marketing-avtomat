"""Brend sozlamalari, maxfiy kalitlar va holat (state).

Har bir brend o'z papkasida yashaydi: data/brands/<brend>/
  sozlamalar.json  — oddiy sozlamalar (panelda tahrirlanadi)
  maxfiy.json      — tokenlar va kalitlar (faqat egasi o'qiy oladi, git'ga tushmaydi)
  holat.json       — tizim holati: YouTube navbati, Meta kampaniyalari, ko'rilgan videolar
  hisobotlar/, kontent/, jurnal.log
SaaS bosqichida shu papka tuzilmasi ma'lumotlar bazasidagi "tenant" jadvaliga ko'chadi.
"""
import copy, json, os, threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BRANDS = ROOT / "data" / "brands"
DEFAULT_BRAND = os.environ.get("MA_BRAND", "shanghai-school")
_lock = threading.RLock()

DEFAULTS = {
    "brend_nomi": "Shanghai School",
    "username": "@shanghai_school",
    "telefon": "+998 93 606 62 26",
    "til": "uz",
    "brend": "Angrendagi o'quv markazi: dunyo tillari (ingliz, arab, koreys, xitoy, nemis, rus), dasturlash va bolalar dasturlari bir joyda. Ota-ona farzandining progressini mobil ilovada kuzatadi. Ohang iliq, ishonchli va zamonaviy, murojaat 'Siz'. Asosiy taklif: bepul sinov dars. Slogan: 'Kelajagingiz shu yerdan boshlanadi.'",
    "taqiqlar": "- Qur'on, tajvid, qiroat, hadis haqida gapirma (diniy ta'lim o'tilmaydi). Arab tili = biznes, sayohat, adabiy til.\n- 'Xalqaro sertifikat' dema: bu markazning ichki sertifikati. IELTS/TOPIK/HSK'ga faqat TAYYORLAYMIZ.\n- '3 filial', '2000+ o'quvchi' dema: faktlar ro'yxatidagi raqamni ishlat.\n- Turk tili va 3D Max reklama qilinmaydi (bunday kurs yo'q).\n- 'Kafolat beramiz', '6 oyda B2' kabi va'da berma.\n- 'Eng zo'r', 'dunyoda eng' kabi mubolag'a ishlatma.\n- 'Mijoz', 'klient' dema: 'o'quvchi', 'ota-ona' de.\n- Koreys tili faqat Kolso filialida: filialga xos kursni umumiy deb aytma.",
    "faktlar_fayli": str(ROOT.parent / "skriptlar" / "markaz-malumot.json"),
    "video_papka": str(Path.home() / "video-loyihalar" / "zavod"),
    "zavod": {
        "reels_cta": "Obuna bo'lish",
        "reklama_cta": "Bepul sinov darsga yoziling",
        "reklama_max_soniya": 30,
        "musiqa_ovozi": 0.08,
        "broll": True,
    },
    "ai": {"rejim": "claude_cli", "cli_model": "opus", "api_model": "claude-opus-5-5"},
    "youtube": {
        "avto": False,
        "vaqtlar": ["19:00"],
        "maxfiylik": "public",
        "kategoriya": "27",
        "qoshimcha_teglar": ["shanghaischool", "angren"],
    },
    "meta": {
        "api_versiya": "v24.0",
        "ad_account_id": "",
        "page_id": "",
        "instagram_id": "",
        "maqsad": "xabar",
        "havola": "",
        "kunlik_budjet": 5,
        "kunlar": 7,
        "yosh_min": 16,
        "yosh_max": 45,
        "jins": "hammasi",
        "lat": 41.0167,
        "lon": 70.1436,
        "radius_km": 25,
        "kunlik_hisobot": True,
        "hisobot_vaqti": "09:00",
        "avto_qoidalar": False,
        "natijasiz_max_sarf": 5,
    },
    "kontent": {"haftalik": True, "kun": 0, "vaqt": "08:00", "postlar_soni": 7},
    "telegram": {"yoqilgan": False, "kanal": "", "kanal_avto": False, "kanal_vaqtlari": ["09:00", "19:00"]},
    # AI Office (bulutdagi AI xodimlar) MCP orqali ulanadi. Pul limitlari hisob valyutasida.
    "ai_office": {"yoqilgan": False, "port": 8788, "tashqi_manzil": "",
                  "max_kampaniya_budjet": 10, "kunlik_jami_limit": 20},
    "eduly": {"api_url": "https://shanghai-edu.uz"},
    "zaxira": {"papka": ""},
    "ovoz": {"model": "eleven_v4", "brend": "hjpuCkwX2s5SEEduFxXz", "barqarorlik": 0.5, "oxshashlik": 0.75,
             "tillar": {"en": "", "ru": "", "zh": "", "ko": "", "ar": ""}},
    # Avto-video: sayt va faktlar faylidan suratga olmasdan video. kun: 0=Dushanba ... 4=Juma
    "avtovideo": {"ovoz": True, "haftalik": True, "kun": 4, "vaqt": "10:00", "har_hafta": 2, "yangi_natija_darhol": True,
                  "narx_korsat": True, "faktlar_max_kun": 30,
                  "turlar": ["dars", "natija", "natijalar", "ustoz", "qabul", "raqamlar"]},
}

SECRET_KEYS = ["anthropic_api_key", "youtube_client_json", "youtube_refresh_token", "meta_token",
               "telegram_bot_token", "telegram_chat_id", "eduly_token", "pexels_key", "pixabay_key", "elevenlabs_key"]


def brand_dir(brand=None) -> Path:
    d = BRANDS / (brand or DEFAULT_BRAND)
    d.mkdir(parents=True, exist_ok=True)
    for sub in ("hisobotlar", "kontent"):
        (d / sub).mkdir(exist_ok=True)
    return d


def list_brands():
    return sorted(p.name for p in BRANDS.iterdir() if p.is_dir()) if BRANDS.exists() else []


def _merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def _read(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return copy.deepcopy(default)


def _write(path, data, private=False):
    tmp = f"{path}.tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    if private:
        os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def load(brand=None) -> dict:
    with _lock:
        return _merge(DEFAULTS, _read(brand_dir(brand) / "sozlamalar.json", {}))


def save(data, brand=None):
    with _lock:
        _write(brand_dir(brand) / "sozlamalar.json", _merge(load(brand), data))


def secrets(brand=None) -> dict:
    with _lock:
        return _read(brand_dir(brand) / "maxfiy.json", {})


def save_secrets(data, brand=None):
    with _lock:
        cur = secrets(brand)
        for k, v in data.items():
            if v is None:
                cur.pop(k, None)
            else:
                cur[k] = v
        _write(brand_dir(brand) / "maxfiy.json", cur, private=True)


def state(brand=None) -> dict:
    with _lock:
        return _read(brand_dir(brand) / "holat.json", {})


def update_state(fn, brand=None):
    """fn(state) holatni joyida o'zgartiradi; hammasi bitta qulf ostida bajariladi."""
    with _lock:
        st = state(brand)
        res = fn(st)
        _write(brand_dir(brand) / "holat.json", st)
        return res


def video_dir(cfg) -> Path:
    p = Path(os.path.expanduser(cfg["video_papka"]))
    for sub in ("kirish", "kirish-uzun", "tayyor", "ish", "_ishlangan", "xato", "musiqa", "brend"):
        (p / sub).mkdir(parents=True, exist_ok=True)
    return p
