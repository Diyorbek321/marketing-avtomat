"""ElevenLabs ovozlari: diktor (brend ovozi) va tillar bo'yicha ovozlar.

Kalit: maxfiy.json -> elevenlabs_key. Sozlamalar: sozlamalar.json -> "ovoz".
Yasalgan har bir ovoz ish/ovoz-kesh/ ga saqlanadi: bir xil matn va ovoz qayta so'ralsa, kredit sarflanmaydi.
  python -m modules.ovoz --royxat
  python -m modules.ovoz --namuna "matn" [voice_id]
"""
import base64, hashlib, json, sys, time, urllib.error, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import config, xarajat  # noqa: E402

API = "https://api.elevenlabs.io"
_cache = {}


class OvozError(Exception):
    pass


def _key(brand=None):
    k = config.secrets(brand).get("elevenlabs_key")
    if not k:
        raise OvozError("ElevenLabs kaliti kiritilmagan (Sozlamalar → Ovoz)")
    return k


def _req(path, brand=None, body=None, timeout=120):
    r = urllib.request.Request(API + path, data=json.dumps(body).encode() if body is not None else None,
                               headers={"xi-api-key": _key(brand), "Content-Type": "application/json"},
                               method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(r, timeout=timeout) as f:
            return json.load(f)
    except urllib.error.HTTPError as e:
        msg = e.read().decode(errors="replace")
        try:
            d = json.loads(msg).get("detail")
            msg = d.get("message") if isinstance(d, dict) else (d or msg)
        except (json.JSONDecodeError, AttributeError):
            pass
        if e.code == 401:
            msg = "kalit noto'g'ri yoki ruxsati yetmaydi"
        if "quota" in str(msg).lower():
            msg = "oylik belgi limiti tugadi"
        raise OvozError(f"ElevenLabs {e.code}: {str(msg)[:300]}")


def obuna(brand=None):
    s = _req("/v1/user/subscription", brand)
    return {"tarif": s.get("tier"), "ishlatilgan": s.get("character_count", 0), "limit": s.get("character_limit", 0),
            "yangilanadi": time.strftime("%Y-%m-%d", time.localtime(s.get("next_character_count_reset_unix") or 0))}


def royxat(brand=None, fresh=False):
    """Ovozlar: avval sizniki (klon, yaratilgan, kutubxonadan qo'shilgan), keyin tayyorlari."""
    hit = _cache.get(brand)
    if hit and not fresh and time.time() - hit[0] < 600:
        return hit[1]
    out = []
    for v in _req("/v1/voices", brand).get("voices", []):
        lb = v.get("labels") or {}
        out.append({"id": v["voice_id"], "nom": v["name"], "tur": v.get("category"), "til": lb.get("language", ""),
                    "jins": lb.get("gender", ""), "tavsif": (v.get("description") or lb.get("description") or "")[:120],
                    "namuna": v.get("preview_url") or ""})
    order = {"cloned": 0, "generated": 1, "professional": 2, "premade": 3}
    out.sort(key=lambda x: (order.get(x["tur"], 4), x["til"] != "uz", x["nom"]))
    _cache[brand] = (time.time(), out)
    return out


def gapir(matn, voice_id=None, brand=None, model=None, til=None):
    """Matnni ovozga aylantiradi. (mp3 yo'li, vaqt belgilari) qaytaradi; keshdan olsa kredit sarflanmaydi."""
    cfg = config.load(brand)["ovoz"]
    voice_id = voice_id or cfg["brend"]
    model = model or cfg.get("model", "eleven_v4")
    matn = " ".join(str(matn).split())
    if not matn:
        raise OvozError("Matn bo'sh")
    settings = {"stability": float(cfg.get("barqarorlik", 0.5)), "similarity_boost": float(cfg.get("oxshashlik", 0.75))}
    key = hashlib.sha256(json.dumps([matn, voice_id, model, til, settings]).encode()).hexdigest()[:20]
    d = config.video_dir(config.load(brand)) / "ish" / "ovoz-kesh"
    d.mkdir(parents=True, exist_ok=True)
    mp3, meta = d / f"{key}.mp3", d / f"{key}.json"
    if mp3.exists() and meta.exists():
        return mp3, json.load(open(meta))
    body = {"text": matn, "model_id": model, "voice_settings": settings}
    if til:
        body["language_code"] = til
    r = _req(f"/v1/text-to-speech/{voice_id}/with-timestamps?output_format=mp3_44100_128", brand, body, timeout=300)
    mp3.write_bytes(base64.b64decode(r["audio_base64"]))
    al = r.get("alignment") or {}
    info = {"matn": matn, "ovoz": voice_id, "model": model, "belgi": len(matn),
            "harflar": al.get("characters", []), "boshi": al.get("character_start_times_seconds", []),
            "oxiri": al.get("character_end_times_seconds", [])}
    json.dump(info, open(meta, "w"), ensure_ascii=False)
    config.update_state(lambda s: s.__setitem__("ovoz_sarflangan", s.get("ovoz_sarflangan", 0) + len(matn)), brand)
    narx = float((config.load(brand).get("narxlar") or {}).get("elevenlabs_1k_belgi_usd", xarajat.ELEVENLABS_USD_1K_BELGI))
    xarajat.yoz(brand, "elevenlabs", len(matn) / 1000 * narx, model=model, birlik="belgi", miqdor=len(matn))
    return mp3, info


def sozlama(brand=None):
    return config.load(brand)["ovoz"]


if __name__ == "__main__":
    if "--royxat" in sys.argv:
        print(json.dumps(obuna(), ensure_ascii=False))
        for v in royxat():
            print(f"{v['tur']:12} {v['id']}  {v['nom'][:40]:40} {v['til']} {v['jins']}")
    elif "--namuna" in sys.argv:
        i = sys.argv.index("--namuna")
        p, info = gapir(sys.argv[i + 1], sys.argv[i + 2] if len(sys.argv) > i + 2 else None)
        print(p, info["belgi"], "belgi")
