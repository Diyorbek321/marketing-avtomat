"""Bepul B-roll: Pexels va Pixabay'dan gapga mos qisqa lavhalar.

Ikkala saytdagi videolar bepul, tijoriy (reklama) maqsadda ham ishlatish mumkin.
Kalitlar: maxfiy.json -> pexels_key, pixabay_key (Qo'llanma 18-bo'lim).
AI har bir Reels uchun 3-5 ta joy va inglizcha qidiruv so'zini tanlaydi (zavod PROMPT'idagi "broll"),
bu modul lavhani topadi, yuklab oladi va 1080x1920 ga moslaydi.
"""
import json, os, subprocess, urllib.parse, urllib.request
from pathlib import Path

from core import config

UA = {"User-Agent": "marketing-avtomat/1.0"}


class BrollError(Exception):
    pass


def keys(brand=None):
    sec = config.secrets(brand)
    return {k: sec.get(f"{k}_key") for k in ("pexels", "pixabay") if sec.get(f"{k}_key")}


def _get(url, headers=None):
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def _pexels(q, key):
    d = _get("https://api.pexels.com/videos/search?" + urllib.parse.urlencode(
        {"query": q, "orientation": "portrait", "size": "medium", "per_page": 15}), {"Authorization": key})
    out = []
    for v in d.get("videos", []):
        files = [f for f in v.get("video_files", []) if f.get("file_type") == "video/mp4" and f.get("width")]
        # 1080 kenglikka eng yaqin (keraksiz 4K yuklamaslik uchun)
        files.sort(key=lambda f: abs(min(f["width"], f["height"]) - 1080))
        if files:
            f = files[0]
            out.append({"id": f"pexels-{v['id']}", "url": f["link"], "w": f["width"], "h": f["height"],
                        "dur": float(v.get("duration") or 0)})
    return out


def _pixabay(q, key):
    d = _get("https://pixabay.com/api/videos/?" + urllib.parse.urlencode(
        {"key": key, "q": q[:100], "per_page": 20, "safesearch": "true"}))
    out = []
    for v in d.get("hits", []):
        vs = v.get("videos", {})
        f = next((vs[k] for k in ("medium", "large", "small") if vs.get(k, {}).get("url")), None)
        if f:
            out.append({"id": f"pixabay-{v['id']}", "url": f["url"], "w": f.get("width") or 1920, "h": f.get("height") or 1080,
                        "dur": float(v.get("duration") or 0), "tags": v.get("tags", "")})
    words = {w for w in q.lower().split() if len(w) > 2}
    def score(x):  # teglari so'rovga ko'proq mos va tik bo'lganlar oldinda
        tags = {t.strip() for t in x["tags"].lower().replace(",", " ").split()}
        return (len(words & tags), x["h"] > x["w"])
    return sorted(out, key=score, reverse=True)


# til nomlari stok saytlarda mamlakat manzarasini chiqaradi ("english" -> ingliz qishlog'i): qidiruvdan olib tashlanadi
NOISE = {"english", "chinese", "korean", "russian", "arabic", "uzbek", "language", "grammar", "lesson", "vocabulary"}


def search(q, brand=None):
    q = " ".join(w for w in q.split() if w.lower() not in NOISE) or q
    ks = keys(brand)
    if not ks:
        raise BrollError("Pexels yoki Pixabay kaliti kiritilmagan (Sozlamalar → Video zavod)")
    res, errs = [], []
    for name, fn in (("pexels", _pexels), ("pixabay", _pixabay)):
        if name in ks:
            try:
                res += fn(q, ks[name])
            except Exception as e:  # noqa: BLE001
                errs.append(f"{name}: {str(e)[:120]}")
    if not res and errs:
        raise BrollError("; ".join(errs))
    return res


def fetch(q, dur, out, vdir, used, brand=None):
    """q bo'yicha lavha topib, out ga 1080x1920, dur soniyalik ovozsiz mp4 yozadi. Topilgan id ni qaytaradi."""
    cands = [c for c in search(q, brand) if c["dur"] >= dur + 0.6 and c["id"] not in used]
    if not cands:
        return None
    c = cands[0]
    cache = vdir / "ish" / "broll-kesh"
    cache.mkdir(parents=True, exist_ok=True)
    raw = cache / f"{c['id']}.mp4"
    if not raw.exists():
        tmp = raw.with_suffix(".part")
        req = urllib.request.Request(c["url"], headers=UA)
        with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "wb") as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
        os.replace(tmp, raw)
    start = min(1.0, max(0.0, c["dur"] - dur - 0.3))  # boshidagi qora kadrni chetlab o'tish
    lum = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", f"{start + dur / 2:.2f}", "-i", str(raw), "-frames:v", "1",
                          "-vf", "scale=64:-1,format=gray", "-f", "rawvideo", "-"], capture_output=True).stdout
    if lum and sum(lum) / len(lum) < 45:  # juda qorong'i kadr: keyingi nomzod
        used.add(c["id"])
        return fetch(q, dur, out, vdir, used, brand)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{start:.2f}", "-i", str(raw), "-t", f"{dur:.2f}", "-an",
                    "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,format=yuv420p,setsar=1",
                    "-c:v", "libx264", "-crf", "20", "-preset", "veryfast", str(out)], check=True)
    return c["id"]


def place(sugg, words, D, hook_end, proj, vdir, brand=None, log=print, outro=3.2):
    """AI tavsiyalari ({"w": [a, b], "query": "...", "dur": 2.5}) -> build.py uchun broll ro'yxati."""
    if not keys(brand) or not sugg:
        return []
    st = config.state(brand)
    used = set(st.get("broll_ishlatilgan", [])[-300:])
    adir = Path(proj) / "assets" / "broll"
    adir.mkdir(parents=True, exist_ok=True)
    out, last_end = [], -10.0
    limit = max(1, int((D - outro) / 3.2))   # reference: har ~3-4 s da bitta
    for s in sugg:
        try:
            a = int(s["w"][0] if isinstance(s["w"], (list, tuple)) else s["w"])
            q = str(s.get("query") or "").strip()
            dur = min(3.2, max(1.5, float(s.get("dur") or 2.5)))
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        if not q or not (0 <= a < len(words)):
            continue
        t0 = float(words[a]["start"])
        if t0 < hook_end:              # hook B-roll: kartochka ostida, videoning boshidan
            t0, dur = 0.0, max(dur, min(3.2, hook_end + 0.3))
        if t0 < last_end + 1.0 or t0 + dur > D - outro - 0.3 or len(out) >= limit:
            continue
        fn = adir / f"b{len(out)}.mp4"
        vid, used_q = None, q
        for qq in [q] + ([str(s["alt"]).strip()] if s.get("alt") else []):
            try:
                vid = fetch(qq, dur, fn, vdir, used, brand)
            except Exception as e:  # noqa: BLE001
                log(f"  b-roll '{qq}': {str(e)[:150]}")
            if vid:
                used_q = qq
                break
        if not vid:
            log(f"  b-roll '{q}': mos lavha topilmadi")
            continue
        used.add(vid)
        item = {"start": round(t0, 3), "end": round(t0 + dur, 3), "src": f"assets/broll/{fn.name}", "manba": vid, "query": used_q}
        for k in ("title", "subtitle"):
            if s.get(k):
                item[k] = str(s[k]).strip()[:40]
        out.append(item)
        last_end = t0 + dur
    if out:
        ids = [b["manba"] for b in out]
        config.update_state(lambda s: s.__setitem__("broll_ishlatilgan", (s.get("broll_ishlatilgan", []) + ids)[-300:]), brand)
        log(f"  b-roll: {len(out)} ta lavha ({', '.join(b['query'] for b in out)})")
    return out
