"""Xarajat daftari: har bir pullik chaqiruv (AI, ovoz, B-roll) qaysi brend va qaysi videoga ketganini yozadi.

data/brands/<brend>/xarajat.jsonl — bitta qator = bitta chaqiruv:
  {"vaqt", "ish", "xizmat": "anthropic|elevenlabs|higgsfield|...", "model", "birlik", "miqdor", "usd"}

SaaS tarif narxini belgilash uchun shu daftar asos: video_tannarxi(ish) bitta videoning to'liq tannarxini beradi.
Joriy video `ish(nom)` konteksti bilan belgilanadi; ichidagi hamma chaqiruvlar unga yoziladi.
"""
import contextlib, contextvars, datetime, json

from . import config

_ish = contextvars.ContextVar("xarajat_ish", default=None)

# USD / 1M token. Manba: platform.claude.com/docs/en/about-claude/pricing (2026-12-17 tekshirilgan).
# Uzunroq nom oldin turishi shart: "claude-opus-5" prefiksi "claude-opus-5-5"ni ham ushlab qolmasin.
ANTHROPIC = {
    # model: (kirish, kesh_yozish_5m, kesh_oqish, chiqish)
    "claude-fable-5-2": (8.0, 10.0, 0.20, 40.0),
    "claude-opus-5-5": (4.0, 5.0, 0.20, 20.0),
    "claude-sonnet-5-5": (2.0, 2.5, 0.10, 10.0),
    "claude-haiku-5-5": (0.10, 0.125, 0.01, 0.50),  # prompt > 100k token bo'lsa 5x: HAIKU_UZUN
    "claude-opus-5": (5.0, 6.25, 0.50, 25.0),
    "claude-sonnet-5": (2.0, 2.5, 0.20, 10.0),
}
HAIKU_UZUN = (0.50, 0.625, 0.05, 2.50)
ELEVENLABS_USD_1K_BELGI = 0.15  # taxmin (Starter $5 ≈ 30-40k belgi); aniq qiymat: sozlamalar.narxlar.elevenlabs_1k_belgi_usd


@contextlib.contextmanager
def ish(nom):
    tok = _ish.set(nom)
    try:
        yield
    finally:
        _ish.reset(tok)


def video_ishi(fn):
    """Dekorator: fn(name, ...) ichidagi barcha pullik chaqiruvlar `name` videosiga yoziladi."""
    import functools

    @functools.wraps(fn)
    def w(name, *a, **kw):
        if _ish.get():            # ichma-ich chaqiruv (make_topic → make): hammasi tashqi ishga yoziladi
            return fn(name, *a, **kw)
        with ish(name):
            return fn(name, *a, **kw)
    return w


def joriy_ish():
    return _ish.get()


def yoz(brand, xizmat, usd, model="", birlik="", miqdor=0, **qoshimcha):
    row = {"vaqt": datetime.datetime.now().isoformat(timespec="seconds"), "ish": _ish.get(), "xizmat": xizmat,
           "model": model, "birlik": birlik, "miqdor": miqdor, "usd": round(float(usd), 6), **qoshimcha}
    with config._lock:
        with open(config.brand_dir(brand) / "xarajat.jsonl", "a") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def anthropic_narx(model, usage):
    p = next((v for k, v in ANTHROPIC.items() if model.startswith(k)), None)
    if not p:
        return None
    g = lambda k: getattr(usage, k, 0) or 0  # noqa: E731
    if model.startswith("claude-haiku-5-5") and (g("input_tokens") + g("cache_creation_input_tokens")
                                                 + g("cache_read_input_tokens")) > 100_000:
        p = HAIKU_UZUN
    kir, kyoz, koq, chiq = p
    return (g("input_tokens") * kir + g("cache_creation_input_tokens") * kyoz
            + g("cache_read_input_tokens") * koq + g("output_tokens") * chiq) / 1e6


def anthropic_yoz(brand, model, usage):
    usd = anthropic_narx(model, usage)
    tok = (getattr(usage, "input_tokens", 0) or 0) + (getattr(usage, "output_tokens", 0) or 0)
    return yoz(brand, "anthropic", usd or 0, model=model, birlik="token", miqdor=tok,
               kirish=getattr(usage, "input_tokens", 0), chiqish=getattr(usage, "output_tokens", 0),
               **({} if usd is not None else {"narx_nomalum": True}))


def oqi(brand=None):
    p = config.brand_dir(brand) / "xarajat.jsonl"
    if not p.exists():
        return []
    out = []
    for line in p.read_text().splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return out


def video_tannarxi(nom, brand=None):
    rows = [r for r in oqi(brand) if r.get("ish") == nom]
    by = {}
    for r in rows:
        by[r["xizmat"]] = round(by.get(r["xizmat"], 0) + r["usd"], 4)
    return {"ish": nom, "jami_usd": round(sum(by.values()), 4), "xizmatlar": by, "chaqiruvlar": len(rows)}


def oylik(brand=None, oy=None):
    oy = oy or f"{datetime.date.today():%Y-%m}"
    rows = [r for r in oqi(brand) if r["vaqt"].startswith(oy)]
    ishlar = {r["ish"] for r in rows if r.get("ish")}
    jami = round(sum(r["usd"] for r in rows), 4)
    return {"oy": oy, "jami_usd": jami, "videolar": len(ishlar),
            "video_ortacha_usd": round(jami / len(ishlar), 4) if ishlar else None}
