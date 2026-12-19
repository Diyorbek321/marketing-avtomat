"""O'quvchi loyihasi: o'quvchi videosi + loyihalari → tayyor Reels (tanishtiruv kartasi, saytlar, subtitr, CTA).

Ikki bosqich:
  1. tayyorla(papka)  — video rangga/ovozga ishlov, whisper, AI reja (subtitr, kesish, Brend Ovoz matnlari), sayt yozuvlari.
                        Natija: ish/oquvchi-<papka>/reja.json → panelda tekshiriladi.
  2. yasash(papka)    — Brend Ovoz, montaj (kesish, punch-in, split), HyperFrames loyihasi, render → tayyor/<nom>/.
Kirish: <video_papka>/kirish-oquvchi/<papka>/  (video, malumot.json, loyiha-N.mp4 / logo-N.png ixtiyoriy)
"""
import datetime, glob, html, json, os, re, shutil, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import ai, config, notify, xarajat  # noqa: E402
from core import brand as brandctx  # noqa: E402

HOME = os.path.expanduser("~")
os.environ["PATH"] = ":".join([f"{HOME}/.local/node/bin", f"{HOME}/.local/bin", "/opt/homebrew/bin", "/usr/local/bin",
                               "/usr/bin", "/bin", os.environ.get("PATH", "")])
HF = ["nice", "-n", "10", "npx", "--yes", "hyperframes@0.10.46"]
WHISPER = os.path.expanduser("~/.cache/whisper/ggml-large-v3-q5_0.bin")
SFX = Path(__file__).resolve().parent / "video" / "sfx"
REC_JS = Path(__file__).resolve().parent / "video" / "sayt_yoz.cjs"
PLAYWRIGHT = ROOT.parent / "node_modules" / "playwright"
VIDEO_EXT = (".mp4", ".mov", ".m4v", ".mkv", ".webm")
GOLD, BLACK = "#FDBE03", "#101010"

# kadr ostidagi kesish/yaqinlashish filtrlari (1080x1920)
MODES = {"full": "null",
         "zoom": "crop=iw/1.18:ih/1.18:(iw-iw/1.18)/2:(ih-ih/1.18)*0.38,scale=1080:1920",
         "split": "crop=1080:960:0:300,pad=1080:1920:0:960:black"}


class OquvchiError(Exception):
    pass


# ------------------------------------------------------------------ yordamchilar
def run(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode != 0:
        raise OquvchiError(f"{Path(str(cmd[0])).name} xatosi: {(r.stderr or r.stdout)[-800:]}")
    return r.stdout


def ff(*args):
    return run(["ffmpeg", "-y", "-loglevel", "error", *map(str, args)])


def probe(path):
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,color_transfer",
               "-of", "json", str(path)])
    d = json.loads(out)
    v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video"), {})
    return float(d["format"]["duration"]), v.get("color_transfer", "")


def esc(s):
    return html.escape(str(s or ""), quote=True)


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", str(s).lower().replace("'", "").replace("ʻ", ""))[:40].strip("-") or "oquvchi"


def kirish_dir(brand=None):
    d = config.video_dir(config.load(brand)) / "kirish-oquvchi"
    d.mkdir(exist_ok=True)
    return d


def ish_dir(papka, brand=None):
    return config.video_dir(config.load(brand)) / "ish" / f"oquvchi-{papka}"


def holat_yoz(papka, brand=None, **kw):
    d = ish_dir(papka, brand)
    d.mkdir(parents=True, exist_ok=True)
    f = d / "holat.json"
    h = json.load(open(f)) if f.exists() else {}
    h.update(kw, yangilandi=datetime.datetime.now().isoformat(timespec="seconds"))
    json.dump(h, open(f, "w"), ensure_ascii=False, indent=1)
    return h


def royxat(brand=None):
    out = []
    for f in sorted((config.video_dir(config.load(brand)) / "ish").glob("oquvchi-*/holat.json"),
                    key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            h = json.load(open(f))
        except (OSError, json.JSONDecodeError):
            continue
        h["papka"] = f.parent.name[len("oquvchi-"):]
        rj = f.parent / "reja.json"
        if h.get("bosqich") == "tekshirish" and rj.exists():
            h["reja"] = json.load(open(rj))
        out.append(h)
    return out[:30]


def _chromium():
    hits = sorted(glob.glob(f"{HOME}/Library/Caches/ms-playwright/chromium-*/chrome-mac*/Google Chrome for Testing.app/"
                            "Contents/MacOS/Google Chrome for Testing"))
    return hits[-1] if hits else ""


def _node():
    for n in (f"{HOME}/.local/node/bin/node", str(ROOT.parent.parent / ".toolchain/node/bin/node"), shutil.which("node") or ""):
        if n and os.path.exists(n):
            return n
    raise OquvchiError("node topilmadi")


# ------------------------------------------------------------------ 1. tayyorlash
def _grade(src, clean_wav, out):
    """iPhone HDR (HLG/PQ) bo'lsa oddiy rangga; yengil iliqlik, kontrast va tiniqlik; tozalangan ovoz."""
    _, trc = probe(src)
    hdr = trc in ("arib-std-b67", "smpte2084")
    cs = "colorspace=all=bt709:iall=bt2020:itrc=bt2020-10:format=yuv420p," if hdr else "format=yuv420p,"
    ff("-i", src, "-i", clean_wav, "-map", "0:v:0", "-map", "1:a:0", "-vf",
       "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30," + cs +
       "eq=contrast=1.1:saturation=1.15:gamma=0.98,colortemperature=temperature=5400:mix=0.45,unsharp=5:5:0.35",
       "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
       "-c:v", "libx264", "-crf", "17", "-preset", "medium", "-g", "30", "-c:a", "aac", "-b:a", "192k", out)
    return hdr


def _whisper(wav16, base):
    run(["whisper-cli", "-m", WHISPER, "-f", str(wav16), "-l", "uz", "-ml", "1", "-sow", "-oj", "-of", str(base)], timeout=1800)
    d = json.load(open(f"{base}.json"))
    words = []
    for s in d.get("transcription", []):
        t = s["text"].strip()
        if t:
            words.append({"i": len(words), "w": t, "s": s["offsets"]["from"] / 1000, "e": s["offsets"]["to"] / 1000})
    return words


def _sayt_yoz(url, out_dir, soniya):
    out_dir.mkdir(parents=True, exist_ok=True)
    for k in range(3):   # internet bir lahza uzilsa (Mac uyqusi, Wi-Fi) qayta urinadi
        try:
            run([_node(), str(REC_JS), url, str(out_dir), f"{soniya:.2f}", str(PLAYWRIGHT), _chromium()], timeout=600)
            break
        except OquvchiError:
            if k == 2:
                raise
            shutil.rmtree(out_dir / "kadrlar", ignore_errors=True)
            import time; time.sleep(20)
    ff("-f", "concat", "-safe", "0", "-i", out_dir / "list.txt", "-vf",
       "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,format=yuv420p",
       "-c:v", "libx264", "-crf", "18", "-g", "30", "-an", out_dir / "sayt.mp4")
    shutil.rmtree(out_dir / "kadrlar", ignore_errors=True)
    return out_dir / "sayt.mp4"


def _reja_ai(m, words, brand=None):
    cfg = config.load(brand)
    loy = m.get("loyihalar") or []
    wl = "\n".join(f"{w['i']}: {w['w']} [{w['s']:.2f}-{w['e']:.2f}]" for w in words)
    loy_txt = "\n".join(f"  {k}. {x.get('nom')} — {x.get('izoh') or ''} ({x.get('url') or 'sayt yoq'})" for k, x in enumerate(loy)) or "  (yo'q)"
    return ai.ask_json(f"""Sen Instagram Reels montajchisi va kopiraytersan. O'quv markaz o'quvchisi haqida video yasaymiz.

O'QUVCHI: ism {m.get('ism')}, {m.get('yosh')} yosh, {m.get('oy')} oydan beri "{m.get('kurs')}" kursida o'qiydi.
LOYIHALARI (indeks. nom — izoh):
{loy_txt}

O'quvchi kameraga gapirgan. Whisper transkripti (indeks: so'z [boshi-oxiri soniya]); so'zlar xato yozilgan bo'lishi mumkin, haqiqiy gapni kontekstdan tikla:
{wl}

{brandctx.context(brand)}

Video tartibi: hook (1,5 s) → kadr to'xtaydi, Brend Ovoz tanishtiradi (karta) → o'quvchi gapi A qismi (tajribasi, nima qilgani) →
har bir loyiha sahnasi (sayt yozuvi + Brend Ovoz) → o'quvchi gapi B qismi (maqsadi, kelajak) → tilak va {cfg['brend_nomi']} chaqirig'i.

JSON qaytar:
{{
 "segmentlar": [{{"bosh": so'z_indeksi, "oxir": so'z_indeksi, "qism": "A" yoki "B", "rejim": "full"|"zoom"|"split"}}],
 "subtitr": [{{"matn": "2-4 so'z, to'g'ri o'zbek imlosida, kalit so'z <b>...</b> ichida", "bosh": indeks, "oxir": indeks}}],
 "broll": [{{"loyiha": loyiha_indeksi, "soz": o'sha loyiha tilga olingan so'z indeksi}}],
 "broll_sarlavha": "split ekran tepasidagi sarlavha, 3 so'zgacha, KATTA HARF, masalan TIZIMLASHTIRGAN BIZNESLARI",
 "hook": "3 qator, \\n bilan ajratilgan, har qator 1-3 so'z; 1-qatorda yosh yoki raqam; videoning eng kuchli fakti",
 "intro_vo": "Brend Ovoz uchun 1-2 gap, 25 so'zgacha: 'Tanishing, bu — ...' ismi, yoshi, necha oydan beri qaysi kursda o'qishi. Raqamlarni so'z bilan yoz",
 "loyihalar": [{{"vo": "1-2 gap, 22 so'zgacha; birinchisi 'Qilingan ishlar.' bilan boshlansin", "sarlavha_osti": "3-4 so'z", "chiplar": ["2-3 ta qisqa xususiyat"], "chip_sozlar": ["har chip uchun vo ichidagi aynan bitta so'z"]}}],
 "outro_tilak": "o'quvchiga muvaffaqiyat tilagi, 1 gap",
 "outro_chaqiriq": "savol + {cfg['brend_nomi']} kursiga chaqiriq, 2 gap, oxiri '...hoziroq yoziling!' kabi",
 "post": {{"sarlavha": "60 belgigacha", "matn": "4-6 qator, oxirida chaqiriq va {cfg['telefon'] or cfg['username']}", "heshteglar": ["6-9 ta"], "reklama_matni": "2-3 qator", "reklama_sarlavha": "40 belgigacha"}}
}}
Qoidalar:
- Segmentlar: o'quvchi o'zini ism/yosh bilan tanishtirgan joyni TASHLAB KET (karta buni aytadi). Takror, "ee", noto'g'ri boshlangan gaplarni tashla.
  Har segment 2-5 s, pauzalarda kesilsin. A va B jami 15-25 s. A — nima qilgani; B — maqsadi. Ikkalasi ham bo'lsin.
- rejim: loyihalar/kompaniyalar tilga olingan A segmentlari "split" (loyiha bo'lmasa split ishlatma); B'da bitta segment "zoom"; qolgani "full".
- subtitr faqat segmentlar ichidagi so'zlarni qoplasin, ketma-ket, bo'shliqsiz.
- broll faqat split segmentlar ichidagi so'zlar bo'lsin. loyihalar ro'yxati LOYIHALARI soniga teng bo'lsin.
- O'ylab topma: faqat transkript va berilgan ma'lumot.""", brand, timeout=900)


def _tekshir_reja(r, words, m):
    n = len(words)
    seg = []
    for s in r.get("segmentlar") or []:
        a, b = int(s["bosh"]), int(s["oxir"])
        if 0 <= a <= b < n:
            seg.append({"bosh": a, "oxir": b, "qism": "B" if s.get("qism") == "B" else "A",
                        "rejim": s.get("rejim") if s.get("rejim") in MODES else "full"})
    if not m.get("loyihalar"):
        for s in seg:
            s["rejim"] = "full" if s["rejim"] == "split" else s["rejim"]
    if not any(s["qism"] == "A" for s in seg) or not any(s["qism"] == "B" for s in seg):
        raise OquvchiError("AI gapni A (tajriba) va B (maqsad) qismlarga ajrata olmadi. Qayta urinib ko'ring.")
    r["segmentlar"] = sorted(seg, key=lambda s: s["bosh"])
    r["subtitr"] = [x for x in r.get("subtitr") or [] if 0 <= int(x["bosh"]) <= int(x["oxir"]) < n]
    lo = m.get("loyihalar") or []
    r["broll"] = [x for x in r.get("broll") or [] if 0 <= int(x["loyiha"]) < len(lo) and 0 <= int(x["soz"]) < n]
    pl = (r.get("loyihalar") or [])[:len(lo)]
    while len(pl) < len(lo):
        pl.append({"vo": f"{lo[len(pl)]['nom']}: {lo[len(pl)].get('izoh') or ''}", "sarlavha_osti": lo[len(pl)].get("izoh") or "", "chiplar": [], "chip_sozlar": []})
    r["loyihalar"] = pl
    return r


def tayyorla(papka, brand=None, progress=None):
    say = progress or (lambda x: None)
    src_dir = kirish_dir(brand) / papka
    m = json.load(open(src_dir / "malumot.json"))
    vids = sorted(f for f in src_dir.iterdir() if f.suffix.lower() in VIDEO_EXT and not f.name.startswith("loyiha-"))
    if not vids:
        raise OquvchiError("O'quvchi videosi topilmadi")
    work = ish_dir(papka, brand)
    a = work / "assets"
    a.mkdir(parents=True, exist_ok=True)
    holat_yoz(papka, brand, bosqich="tayyorlanmoqda", ism=m.get("ism"), xato=None)
    try:
        say("Ovoz tozalanmoqda…")
        ff("-i", vids[0], "-vn", "-af", "highpass=f=80,afftdn=nf=-25,acompressor=threshold=-20dB:ratio=3:attack=5:release=80,"
           "loudnorm=I=-15:TP=-1.5:LRA=9", "-ar", "48000", "-c:a", "pcm_s16le", work / "clean.wav")
        say("Rang to'g'rilanmoqda (HDR → oddiy)…")
        hdr = _grade(vids[0], work / "clean.wav", a / "graded.mp4")
        say("Gap matnga o'girilmoqda…")
        ff("-i", work / "clean.wav", "-ar", "16000", "-ac", "1", work / "clean16.wav")
        words = _whisper(work / "clean16.wav", work / "whisper")
        if len(words) < 8:
            raise OquvchiError("Videoda gap juda kam yoki eshitilmadi")
        json.dump(words, open(work / "sozlar.json", "w"), ensure_ascii=False)
        say("AI ssenariy va subtitr yozmoqda (1-3 daqiqa)…")
        r = _tekshir_reja(_reja_ai(m, words, brand), words, m)
        r["malumot"] = m
        r["hdr"] = hdr
        json.dump(r, open(work / "reja.json", "w"), ensure_ascii=False, indent=1)
        holat_yoz(papka, brand, bosqich="tekshirish")
        notify.send("O'quvchi videosi: tekshirish kerak ✍️", f"{m.get('ism')}: subtitr va Brend Ovoz matnini panelda tasdiqlang.", brand)
        return {"papka": papka, "bosqich": "tekshirish"}
    except Exception as e:
        holat_yoz(papka, brand, bosqich="xato", xato=str(e)[:600])
        raise


def reja_saqla(papka, reja, brand=None):
    work = ish_dir(papka, brand)
    old = json.load(open(work / "reja.json"))
    for k in ("hook", "intro_vo", "outro_tilak", "outro_chaqiriq", "broll_sarlavha"):
        if isinstance(reja.get(k), str) and reja[k].strip():
            old[k] = reja[k].strip()
    for i, x in enumerate(reja.get("loyihalar") or []):
        if i < len(old["loyihalar"]):
            for k in ("vo", "sarlavha_osti"):
                if isinstance(x.get(k), str) and x[k].strip():
                    old["loyihalar"][i][k] = x[k].strip()
            if isinstance(x.get("chiplar"), list):
                old["loyihalar"][i]["chiplar"] = [str(c).strip() for c in x["chiplar"] if str(c).strip()][:3]
    subs = reja.get("subtitr_matnlar")
    if isinstance(subs, list) and len(subs) == len(old["subtitr"]):
        for s, t in zip(old["subtitr"], subs):
            s["matn"] = str(t).strip() or s["matn"]
    json.dump(old, open(work / "reja.json", "w"), ensure_ascii=False, indent=1)
    return old


# ------------------------------------------------------------------ 2. yasash
def _vo(text, work, name, brand):
    from modules import ovoz
    mp3, info = ovoz.gapir(text, None, brand)
    dst = work / "assets" / f"{name}.mp3"
    shutil.copy(mp3, dst)
    words, cur = [], None
    for c, s, e in zip(info.get("harflar", []), info.get("boshi", []), info.get("oxiri", [])):
        if c.isspace():
            if cur:
                words.append(cur); cur = None
            continue
        if cur is None:
            cur = {"w": "", "s": s, "e": e}
        cur["w"] += c; cur["e"] = e
    if cur:
        words.append(cur)
    dur = probe(dst)[0]
    return {"fayl": f"assets/{name}.mp3", "dur": dur, "sozlar": words}


def _at(vo, word, default):
    """VO ichida so'z (boshi bo'yicha) qachon aytiladi."""
    w = re.sub(r"\W", "", str(word or "").lower())[:5]
    if w:
        for x in vo["sozlar"]:
            if re.sub(r"\W", "", x["w"].lower()).startswith(w):
                return x["s"]
    return default


def _segmentlar(r, words, work):
    """talk-a.mp4 / talk-b.mp4 va so'z vaqtini chiqish vaqtiga o'girish xaritasi."""
    seg_dir = work / "seg"
    seg_dir.mkdir(exist_ok=True)
    out = {}
    for q in ("A", "B"):
        parts, t, maps = [], 0.0, []
        for k, s in enumerate(x for x in r["segmentlar"] if x["qism"] == q):
            a = max(0.0, words[s["bosh"]]["s"] - 0.08)
            b = words[s["oxir"]]["e"] + 0.12
            d = round(b - a, 3)
            f = seg_dir / f"{q}{k}.mp4"
            ff("-ss", f"{a:.3f}", "-i", work / "assets" / "graded.mp4", "-t", f"{d:.3f}", "-vf", MODES[s["rejim"]] + ",setsar=1,format=yuv420p",
               "-af", f"afade=t=in:d=0.02,afade=t=out:st={d - 0.03:.3f}:d=0.03", "-c:v", "libx264", "-crf", "17", "-g", "30", "-r", "30",
               "-c:a", "aac", "-b:a", "192k", "-ar", "48000", f)
            parts.append(f)
            maps.append({"a": a, "b": b, "t": t, "rejim": s["rejim"]})
            t += d
        inputs = sum((["-i", p] for p in parts), [])
        fc = "".join(f"[{i}:v][{i}:a]" for i in range(len(parts))) + f"concat=n={len(parts)}:v=1:a=1[v][a]"
        ff(*inputs, "-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-crf", "17", "-g", "30",
           "-c:a", "aac", "-b:a", "192k", work / "assets" / f"talk-{q.lower()}.mp4")
        out[q] = {"dur": probe(work / "assets" / f"talk-{q.lower()}.mp4")[0], "map": maps}
    return out


def _tmap(seg, t):
    for m in seg["map"]:
        if m["a"] - 0.05 <= t <= m["b"] + 0.05:
            return m["t"] + max(0.0, t - m["a"]), m["rejim"]
    return None, None


# ---------------------------------------------------------------- sahnalar (HTML)
def sc_hook(lines, bg, dur):
    ls = [esc(x) for x in lines if x.strip()][:3] or ["Bizning o'quvchimiz"]
    spans = "".join(f'<span class="{"g" if i == 0 else ""}">{t}</span>' for i, t in enumerate(ls))
    media = (f'<video id="hk-vid" class="clip" src="{bg}" data-start="0" data-duration="{dur}" data-media-start="1.0" data-track-index="0" muted playsinline></video>'
             if bg.endswith(".mp4") else f'<img id="hk-vid" src="{bg}" alt="" />')
    return f'''<template>
  <style>
    #root {{ position: absolute; inset: 0; overflow: hidden; background: {BLACK}; font-family: "Montserrat", sans-serif; }}
    #hk-vid {{ position: absolute; left: 0; top: 0; width: 1080px; height: 1920px; object-fit: cover; object-position: 30% 50%; }}
    #hk-shade {{ position: absolute; inset: 0; background: linear-gradient(180deg, {BLACK} 0%, {BLACK} 33%, rgba(16,16,16,0) 48%, rgba(16,16,16,0) 80%, rgba(10,10,10,.6) 100%); }}
    #hk-text {{ position: absolute; left: 80px; top: 300px; width: 920px; color: #fff; font-weight: 800; font-size: 100px; line-height: 1.02; letter-spacing: -0.02em; }}
    #hk-text span {{ display: block; }}
    #hk-text .g {{ color: {GOLD}; }}
  </style>
  <div id="root" data-composition-id="hook" data-width="1080" data-height="1920">
    {media}
    <div id="hk-shade"></div>
    <div id="hk-text" data-layout-allow-overlap>{spans}</div>
  </div>
  <script>
    const tl = gsap.timeline({{ paused: true }});
    tl.fromTo("#hk-text", {{ scale: 1 }}, {{ scale: 1.05, duration: {dur}, ease: "none" }}, 0);
    tl.fromTo("#hk-vid", {{ scale: 1.12 }}, {{ scale: 1.0, duration: {dur}, ease: "none" }}, 0);
    tl.fromTo("#hk-text", {{ opacity: 1, y: 0 }}, {{ opacity: 0, y: -40, duration: 0.2, ease: "power2.in", immediateRender: false }}, {dur - 0.2:.2f});
    window.__timelines["hook"] = tl;
  </script>
</template>'''


def sc_intro(m, brend, vo, dur):
    o = 0.5  # VO sahna ichida shu soniyada boshlanadi
    t_name = o + _at(vo, m.get("ism"), vo["dur"] * 0.15)
    t1 = o + _at(vo, "yosh", vo["dur"] * 0.35)
    t2 = o + _at(vo, "oy", vo["dur"] * 0.55)
    t3 = o + _at(vo, str(m.get("kurs") or "")[:5], vo["dur"] * 0.75)
    t3 = max(t3, t2 + 0.4)
    close = o + vo["dur"] + 0.25
    rows = [("Yoshi", f"{m.get('yosh')} yosh"), ("O'qiyapti", f"{m.get('oy')} oydan beri"), ("Yo'nalish", f"{m.get('kurs')} · {brend}")]
    rh = "".join(f'<div class="in-row"><div class="in-lab" id="in-l{i}">{esc(a)}</div><div class="in-val" id="in-v{i}">{esc(b)}</div></div>' for i, (a, b) in enumerate(rows, 1))
    return f'''<template>
  <style>
    #root {{ position: absolute; inset: 0; overflow: hidden; background: #0b0d12; font-family: "Inter", sans-serif; }}
    #in-bg {{ position: absolute; left: 0; top: 0; width: 1080px; height: 1920px; object-fit: cover; }}
    #in-shade {{ position: absolute; inset: 0; background: radial-gradient(120% 80% at 30% 30%, rgba(11,13,18,0) 0%, rgba(11,13,18,.55) 70%, rgba(11,13,18,.85) 100%); }}
    #in-flash {{ position: absolute; inset: 0; background: #fff; }}
    #in-photo {{ position: absolute; left: 0; top: 0; width: 1080px; height: 1920px; transform-origin: 50% 50%; }}
    #in-photo-frame {{ position: absolute; inset: 0; border: 0px solid #fff; overflow: hidden; box-shadow: 0 40px 120px rgba(0,0,0,.6); }}
    #in-photo-img {{ position: absolute; left: 0; top: 0; width: 1080px; height: 1920px; object-fit: cover; }}
    #in-card {{ position: absolute; left: 398px; top: 610px; width: 632px; padding: 40px 44px 44px; border-radius: 28px;
      background: rgba(15,16,22,.86); border: 1px solid rgba(255,255,255,.12); color: #fff; }}
    #in-tag {{ display: inline-block; background: {GOLD}; color: {BLACK}; font-weight: 800; font-size: 28px; letter-spacing: .14em; padding: 10px 18px; border-radius: 8px; }}
    #in-name {{ font-family: "Montserrat", sans-serif; font-weight: 800; font-size: 88px; line-height: 1; margin-top: 22px; letter-spacing: -0.02em; }}
    .in-row {{ margin-top: 22px; padding-top: 18px; border-top: 1px solid rgba(255,255,255,.14); }}
    .in-lab {{ font-size: 28px; font-weight: 700; letter-spacing: .14em; color: {GOLD}; text-transform: uppercase; }}
    .in-val {{ font-size: 38px; font-weight: 700; line-height: 1.22; margin-top: 8px; }}
  </style>
  <div id="root" data-composition-id="intro" data-width="1080" data-height="1920">
    <img id="in-bg" src="assets/freeze-blur.jpg" alt="" />
    <div id="in-shade"></div>
    <div id="in-photo"><div id="in-photo-frame"><img id="in-photo-img" src="assets/freeze.jpg" alt="" /></div></div>
    <div id="in-card" data-layout-allow-overlap>
      <div id="in-tag">TANISHING</div>
      <div id="in-name">{esc(m.get('ism'))}</div>
      {rh}
    </div>
    <div id="in-flash"></div>
  </div>
  <script>
    const tl = gsap.timeline({{ paused: true }});
    tl.fromTo("#in-flash", {{ opacity: 0.85 }}, {{ opacity: 0, duration: 0.35, ease: "power2.out" }}, 0);
    tl.fromTo("#in-bg", {{ opacity: 0, scale: 1.08 }}, {{ opacity: 1, scale: 1.0, duration: 0.8, ease: "power2.out" }}, 0.15);
    tl.fromTo("#in-shade", {{ opacity: 0 }}, {{ opacity: 1, duration: 0.8 }}, 0.15);
    tl.fromTo("#in-photo", {{ scale: 1, x: 0, y: 0, rotation: 0 }}, {{ scale: 0.46, x: -230, y: -420, rotation: -3, duration: 0.85, ease: "power3.inOut" }}, 0.2);
    tl.fromTo("#in-photo-frame", {{ borderWidth: 0, borderRadius: 0 }}, {{ borderWidth: 14, borderRadius: 36, duration: 0.85, ease: "power3.inOut" }}, 0.2);
    tl.fromTo("#in-photo-img", {{ scale: 1 }}, {{ scale: 1.06, duration: {dur:.2f}, ease: "none" }}, 0.2);
    tl.fromTo("#in-card", {{ clipPath: "inset(0% 100% 0% 0% round 28px)", x: 30 }}, {{ clipPath: "inset(0% 0% 0% 0% round 28px)", x: 0, duration: 0.7, ease: "power3.out" }}, 0.85);
    tl.fromTo("#in-tag", {{ opacity: 0, y: 14 }}, {{ opacity: 1, y: 0, duration: 0.4, ease: "power2.out" }}, 1.25);
    tl.fromTo(["#in-l1", "#in-l2", "#in-l3"], {{ opacity: 0, y: 10 }}, {{ opacity: 0.55, y: 0, duration: 0.35, stagger: 0.1, ease: "power2.out" }}, 1.35);
    tl.fromTo("#in-name", {{ opacity: 0, y: 26, filter: "blur(8px)" }}, {{ opacity: 1, y: 0, filter: "blur(0px)", duration: 0.45, ease: "power3.out" }}, {max(1.5, t_name):.2f});
    tl.fromTo("#in-v1", {{ opacity: 0, x: -24 }}, {{ opacity: 1, x: 0, duration: 0.4, ease: "power2.out" }}, {t1:.2f});
    tl.fromTo("#in-l1", {{ opacity: 0.55 }}, {{ opacity: 1, duration: 0.3, immediateRender: false }}, {t1:.2f});
    tl.fromTo("#in-v2", {{ opacity: 0, x: -24 }}, {{ opacity: 1, x: 0, duration: 0.4, ease: "power2.out" }}, {t2:.2f});
    tl.fromTo("#in-l2", {{ opacity: 0.55 }}, {{ opacity: 1, duration: 0.3, immediateRender: false }}, {t2:.2f});
    tl.fromTo("#in-v3", {{ opacity: 0, x: -24 }}, {{ opacity: 1, x: 0, duration: 0.4, ease: "power2.out" }}, {t3:.2f});
    tl.fromTo("#in-l3", {{ opacity: 0.55 }}, {{ opacity: 1, duration: 0.3, immediateRender: false }}, {t3:.2f});
    tl.fromTo("#in-card", {{ opacity: 1, y: 0 }}, {{ opacity: 0, y: 40, duration: 0.35, ease: "power2.in", immediateRender: false }}, {close:.2f});
    tl.fromTo("#in-photo", {{ scale: 0.46, x: -230, y: -420, rotation: -3 }}, {{ scale: 1, x: 0, y: 0, rotation: 0, duration: 0.7, ease: "power3.inOut", immediateRender: false }}, {close + 0.05:.2f});
    tl.fromTo("#in-photo-frame", {{ borderWidth: 14, borderRadius: 36 }}, {{ borderWidth: 0, borderRadius: 0, duration: 0.7, ease: "power3.inOut", immediateRender: false }}, {close + 0.05:.2f});
    window.__timelines["intro"] = tl;
  </script>
</template>''', [t1, t2, t3]


def sc_broll(sarlavha, cards, more, dur):
    """cards: [(html_ichi, oq_fonmi, vaqt)]. Split ekranning yuqori yarmi."""
    n = max(1, len(cards))
    w = 450 if n <= 2 else 300
    gap = 40 if n <= 2 else 30
    x0 = (1080 - (n * w + (n - 1) * gap)) // 2
    ch, js = [], []
    for i, (inner, white, t) in enumerate(cards):
        bg = "background:#fff;color:#111;" if white else f"background:#0b0b0b;border:2px solid rgba(253,190,3,.5);"
        ch.append(f'<div class="br-card" id="br-c{i}" style="left:{x0 + i * (w + gap)}px;width:{w}px;{bg}">{inner}</div>')
        js.append(f'    tl.fromTo("#br-c{i}", {{ opacity: 0, y: 60, scale: .9 }}, {{ opacity: 1, y: 0, scale: 1, duration: .5, ease: "back.out(1.6)" }}, {t:.2f});')
    if more:
        js.append(f'    tl.fromTo("#br-more-s", {{ opacity: 0, y: 20 }}, {{ opacity: 1, y: 0, duration: .4, ease: "back.out(2)" }}, {more[1]:.2f});')
    return f'''<template>
  <style>
    #root {{ position: absolute; inset: 0; overflow: hidden; font-family: "Inter", sans-serif; color: #fff; }}
    #br-panel {{ position: absolute; left: 0; top: 0; width: 1080px; height: 960px; background: radial-gradient(80% 90% at 50% 40%, #1d1f26 0%, {BLACK} 75%); }}
    #br-line {{ position: absolute; left: 0; top: 954px; width: 1080px; height: 6px; background: {GOLD}; transform-origin: 0 50%; }}
    #br-h {{ position: absolute; left: 70px; top: 270px; width: 940px; font-size: 30px; font-weight: 800; letter-spacing: .16em; color: {GOLD}; }}
    .br-card {{ position: absolute; top: 340px; height: 400px; border-radius: 32px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 22px; padding: 20px; box-shadow: 0 30px 80px rgba(0,0,0,.55); text-align: center; }}
    .br-card img {{ max-width: 88%; max-height: 230px; border-radius: 24px; object-fit: contain; }}
    .br-nom {{ font-family: "Montserrat", sans-serif; font-size: 44px; font-weight: 800; line-height: 1.05; }}
    .br-cap {{ font-size: 28px; font-weight: 700; opacity: .85; }}
    #br-more {{ position: absolute; left: 0; top: 780px; width: 1080px; text-align: center; }}
    #br-more span {{ display: inline-block; font-size: 34px; font-weight: 800; color: {BLACK}; background: {GOLD}; padding: 12px 26px; border-radius: 14px; }}
  </style>
  <div id="root" data-composition-id="broll" data-width="1080" data-height="1920">
    <div id="br-panel"></div>
    <div id="br-h">{esc(sarlavha)}</div>
    {''.join(ch)}
    {f'<div id="br-more"><span id="br-more-s">{esc(more[0])}</span></div>' if more else ''}
    <div id="br-line"></div>
  </div>
  <script>
    const tl = gsap.timeline({{ paused: true }});
    tl.fromTo("#br-panel", {{ clipPath: "inset(0% 0% 100% 0%)" }}, {{ clipPath: "inset(0% 0% 0% 0%)", duration: .45, ease: "power3.out" }}, 0);
    tl.fromTo("#br-line", {{ scaleX: 0 }}, {{ scaleX: 1, duration: .5, ease: "power3.out" }}, 0.1);
    tl.fromTo("#br-h", {{ opacity: 0, y: 16 }}, {{ opacity: 1, y: 0, duration: .35, ease: "power2.out" }}, 0.3);
{chr(10).join(js)}
    window.__timelines["broll"] = tl;
  </script>
</template>'''


def sc_loyiha(cid, k, n, l, pl, desk, vid, last, phone_at, vdur, chips, dur):
    chip_html = "".join(f'<div class="w-chip" id="{cid}-c{i}">{esc(c)}</div>' for i, (c, _) in enumerate(chips))
    chip_js = "".join(f'    tl.fromTo("#{cid}-c{i}", {{ opacity: 0, y: 16, scale: .9 }}, {{ opacity: 1, y: 0, scale: 1, duration: .35, ease: "back.out(2)" }}, {t:.2f});\n' for i, (_, t) in enumerate(chips))
    url = re.sub(r"^https?://(www\.)?", "", l.get("url") or "").rstrip("/")
    desk_html = (f'<div id="{cid}-desk"><div class="w-bar"><span class="w-dot"></span><span class="w-dot"></span><span class="w-dot"></span>'
                 f'<span class="w-addr">{esc(url)}</span></div><img src="{desk}" alt="" /></div>') if desk else ""
    desk_js = (f'''    tl.fromTo("#{cid}-desk", {{ opacity: 0, y: 120, scale: .94 }}, {{ opacity: 1, y: 0, scale: 1, duration: .6, ease: "power3.out" }}, 0.25);
    tl.fromTo("#{cid}-desk img", {{ y: 0 }}, {{ y: -40, duration: {phone_at}, ease: "none" }}, 0.25);
    tl.fromTo("#{cid}-desk", {{ opacity: 1, y: 0, scale: 1 }}, {{ opacity: .35, y: -60, scale: .9, duration: .6, ease: "power3.inOut", immediateRender: false }}, {phone_at - 0.4:.2f});
''') if desk else ""
    return f'''<template>
  <style>
    #root {{ position: absolute; inset: 0; overflow: hidden; font-family: "Inter", sans-serif; color: #fff; background: radial-gradient(90% 60% at 50% 35%, #1b2030 0%, #0b0d12 70%); }}
    #{cid}-glow {{ position: absolute; left: 140px; top: 900px; width: 800px; height: 800px; border-radius: 50%; background: radial-gradient(circle, rgba(253,190,3,.22), rgba(253,190,3,0) 70%); }}
    #{cid}-head {{ position: absolute; left: 120px; top: 300px; width: 840px; }}
    .w-tag {{ display: inline-block; background: #E63946; color: #fff; font-weight: 800; font-size: 28px; letter-spacing: .14em; padding: 10px 18px; border-radius: 8px; }}
    .w-num {{ display: inline-block; margin-left: 14px; font-family: "Montserrat", sans-serif; font-weight: 800; font-size: 30px; color: {GOLD}; letter-spacing: .08em; vertical-align: middle; }}
    .w-title {{ font-family: "Montserrat", sans-serif; font-weight: 800; font-size: 84px; line-height: 1; margin-top: 22px; letter-spacing: -0.02em; }}
    .w-sub {{ font-size: 34px; font-weight: 600; margin-top: 16px; color: rgba(255,255,255,.78); }}
    #{cid}-chips {{ position: absolute; left: 120px; top: 680px; width: 840px; display: flex; gap: 14px; flex-wrap: wrap; z-index: 5; }}
    .w-chip {{ background: {GOLD}; color: #111; font-weight: 800; font-size: 30px; padding: 12px 22px; border-radius: 14px; box-shadow: 0 10px 30px rgba(0,0,0,.4); }}
    #{cid}-desk {{ position: absolute; left: 60px; top: 650px; width: 960px; border-radius: 22px; overflow: hidden; background: #1a1d26; box-shadow: 0 40px 100px rgba(0,0,0,.6); border: 1px solid rgba(255,255,255,.12); }}
    .w-bar {{ height: 56px; display: flex; align-items: center; gap: 10px; padding: 0 18px; background: #232733; }}
    .w-dot {{ width: 14px; height: 14px; border-radius: 50%; background: #555b6b; }}
    .w-addr {{ margin-left: 14px; font-size: 28px; color: rgba(255,255,255,.7); background: #151821; padding: 6px 16px; border-radius: 8px; }}
    #{cid}-desk img {{ display: block; width: 960px; height: 600px; object-fit: cover; object-position: top; }}
    #{cid}-phone {{ position: absolute; left: 255px; top: 740px; width: 570px; height: 1013px; border-radius: 64px; background: #05060a; padding: 16px; box-shadow: 0 50px 120px rgba(0,0,0,.7), 0 0 0 2px rgba(255,255,255,.18); z-index: 4; }}
    #{cid}-screen {{ position: relative; width: 538px; height: 981px; border-radius: 50px; overflow: hidden; background: #fff; }}
    #{cid}-last, #{cid}-vid {{ position: absolute; left: 0; top: 0; width: 538px; height: 981px; object-fit: cover; }}
  </style>
  <div id="root" data-composition-id="{cid}" data-width="1080" data-height="1920">
    <div id="{cid}-glow"></div>
    <div id="{cid}-head">
      <div><span class="w-tag">QILINGAN ISHLAR</span>{f'<span class="w-num">#{k + 1}</span>' if n > 1 else ''}</div>
      <div class="w-title" id="{cid}-title">{esc(l.get('nom'))}</div>
      <div class="w-sub" id="{cid}-sub">{esc(pl.get('sarlavha_osti') or l.get('izoh'))}</div>
    </div>
    {desk_html}
    <div id="{cid}-phone" data-layout-allow-overflow>
      <div id="{cid}-screen">
        <img id="{cid}-last" src="{last}" alt="" />
        <video id="{cid}-vid" class="clip" src="{vid}" data-start="{phone_at}" data-duration="{vdur:.2f}" data-media-start="0" data-track-index="1" muted playsinline></video>
      </div>
    </div>
    <div id="{cid}-chips">{chip_html}</div>
  </div>
  <script>
    const tl = gsap.timeline({{ paused: true }});
    tl.fromTo("#{cid}-head", {{ opacity: 0, y: 24 }}, {{ opacity: 1, y: 0, duration: .45, ease: "power3.out" }}, 0.05);
{desk_js}    tl.fromTo("#{cid}-phone", {{ y: 1200, rotation: 6 }}, {{ y: 0, rotation: 0, duration: .7, ease: "power3.out" }}, {phone_at - 0.4:.2f});
    tl.fromTo("#{cid}-glow", {{ opacity: .4, scale: .9 }}, {{ opacity: 1, scale: 1.1, duration: {dur:.2f}, ease: "sine.inOut" }}, 0);
{chip_js}    window.__timelines["{cid}"] = tl;
  </script>
</template>'''


def sc_outro(m, cfg, vo, n_tilak, dur):
    o = 0.2
    ws = vo["sozlar"]
    b_at = o + (ws[n_tilak]["s"] if n_tilak < len(ws) else vo["dur"] * 0.45)
    wish = o + _at(vo, "muvaffaq", (b_at - o) * 0.5)
    logo_t = o + _at(vo, cfg["brend_nomi"].split()[0] if cfg["brend_nomi"] else "", vo["dur"] * 0.7)
    logo_t = max(logo_t, b_at + 0.8)
    cta_t = max(o + (ws[-2]["s"] if len(ws) > 2 else vo["dur"] - 1), logo_t + 1.0)
    tel = cfg.get("telefon") or cfg.get("username") or ""
    sayt = (cfg.get("meta") or {}).get("havola") or ""
    sayt = re.sub(r"^https?://(www\.)?", "", sayt).split("/")[0]
    info = " · ".join(x for x in (sayt, cfg.get("username") or "") if x)
    return f'''<template>
  <style>
    #root {{ position: absolute; inset: 0; overflow: hidden; background: {BLACK}; font-family: "Inter", sans-serif; color: #fff; }}
    #ou-bg {{ position: absolute; left: 0; top: 0; width: 1080px; height: 1920px; object-fit: cover; }}
    #ou-photo {{ position: absolute; left: 0; top: 0; width: 1080px; height: 1920px; transform-origin: 50% 50%; }}
    #ou-frame {{ position: absolute; inset: 0; overflow: hidden; border: 0 solid {GOLD}; box-shadow: 0 40px 120px rgba(0,0,0,.6); }}
    #ou-frame img {{ position: absolute; left: 0; top: 0; width: 1080px; height: 1920px; object-fit: cover; }}
    #ou-a {{ position: absolute; left: 90px; top: 930px; width: 900px; text-align: center; }}
    #ou-lab {{ font-size: 30px; font-weight: 800; letter-spacing: .16em; color: {GOLD}; }}
    #ou-numtxt {{ font-size: 46px; font-weight: 700; margin-top: 10px; }}
    #ou-wish {{ font-family: "Montserrat", sans-serif; font-weight: 800; font-size: 92px; line-height: 1.04; margin-top: 36px; color: {GOLD}; }}
    #ou-b {{ position: absolute; inset: 0; background: {BLACK}; }}
    #ou-sweep {{ position: absolute; left: 0; top: 0; width: 1080px; height: 24px; background: {GOLD}; }}
    #ou-q {{ position: absolute; left: 90px; top: 300px; width: 900px; text-align: center; font-size: 54px; font-weight: 700; line-height: 1.2; color: rgba(255,255,255,.92); }}
    #ou-logo {{ position: absolute; left: 340px; top: 470px; width: 400px; height: 400px; border-radius: 48px; object-fit: contain; box-shadow: 0 30px 90px rgba(253,190,3,.25); }}
    #ou-pill {{ position: absolute; left: 0; top: 920px; width: 1080px; text-align: center; }}
    #ou-pill span {{ display: inline-block; background: {GOLD}; color: {BLACK}; font-weight: 900; font-size: 34px; letter-spacing: .12em; padding: 12px 26px; border-radius: 10px; text-transform: uppercase; }}
    #ou-cta {{ position: absolute; left: 60px; top: 1000px; width: 960px; text-align: center; font-family: "Montserrat", sans-serif; font-weight: 800; font-size: 98px; line-height: 1.05; }}
    #ou-tel {{ position: absolute; left: 190px; top: 1130px; width: 700px; height: 104px; border-radius: 999px; background: {GOLD}; color: {BLACK}; font-weight: 900; font-size: 52px; display: flex; align-items: center; justify-content: center; }}
    #ou-info {{ position: absolute; left: 0; top: 1262px; width: 1080px; text-align: center; font-size: 34px; font-weight: 600; color: rgba(255,255,255,.8); }}
  </style>
  <div id="root" data-composition-id="outro" data-width="1080" data-height="1920">
    <img id="ou-bg" src="assets/end-blur.jpg" alt="" />
    <div id="ou-photo"><div id="ou-frame"><img src="assets/end.jpg" alt="" /></div></div>
    <div id="ou-a" data-layout-allow-overlap>
      <div id="ou-lab">{esc((cfg['brend_nomi'] + " o'quvchisi").upper())}</div>
      <div id="ou-numtxt">{esc(m.get('kurs'))} kursi · {esc(m.get('oy'))} oy</div>
      <div id="ou-wish">Muvaffaqiyatlar,<br />{esc(m.get('ism'))}!</div>
    </div>
    <div id="ou-b" data-layout-allow-occlusion data-layout-allow-overlap>
      <div id="ou-sweep"></div>
      <div id="ou-q">O'z loyihangizni<br />yaratmoqchimisiz?</div>
      <img id="ou-logo" src="assets/logo.png" alt="" />
      <div id="ou-pill"><span id="ou-pill-s">{esc(m.get('kurs'))} kursi</span></div>
      <div id="ou-cta">Hoziroq yoziling!</div>
      <div id="ou-tel">{esc(tel)}</div>
      <div id="ou-info">{esc(info)}</div>
    </div>
  </div>
  <script>
    const tl = gsap.timeline({{ paused: true }});
    tl.fromTo("#ou-bg", {{ opacity: 0 }}, {{ opacity: 1, duration: .6 }}, 0);
    tl.fromTo("#ou-photo", {{ scale: 1, y: 0, rotation: 0 }}, {{ scale: .4, y: -470, rotation: 2, duration: .8, ease: "power3.inOut" }}, 0.05);
    tl.fromTo("#ou-frame", {{ borderWidth: 0, borderRadius: 0 }}, {{ borderWidth: 16, borderRadius: 40, duration: .8, ease: "power3.inOut" }}, 0.05);
    tl.fromTo("#ou-lab", {{ opacity: 0, y: 16 }}, {{ opacity: 1, y: 0, duration: .4, ease: "power2.out" }}, 0.7);
    tl.fromTo("#ou-numtxt", {{ opacity: 0, y: 16 }}, {{ opacity: 1, y: 0, duration: .4, ease: "power2.out" }}, 1.0);
    tl.fromTo("#ou-wish", {{ opacity: 0, y: 30, scale: .9, filter: "blur(8px)" }}, {{ opacity: 1, y: 0, scale: 1, filter: "blur(0px)", duration: .55, ease: "back.out(1.6)" }}, {max(1.3, wish):.2f});
    tl.fromTo("#ou-b", {{ clipPath: "inset(100% 0% 0% 0%)" }}, {{ clipPath: "inset(0% 0% 0% 0%)", duration: .6, ease: "power3.inOut" }}, {b_at - 0.15:.2f});
    tl.fromTo("#ou-sweep", {{ y: 1920 }}, {{ y: -30, duration: .6, ease: "power3.inOut" }}, {b_at - 0.15:.2f});
    tl.fromTo("#ou-q", {{ opacity: 0, y: 24 }}, {{ opacity: 1, y: 0, duration: .45, ease: "power2.out" }}, {b_at + 0.2:.2f});
    tl.fromTo("#ou-logo", {{ opacity: 0, scale: .6, rotation: -8 }}, {{ opacity: 1, scale: 1, rotation: 0, duration: .6, ease: "back.out(1.8)" }}, {logo_t:.2f});
    tl.fromTo("#ou-pill-s", {{ opacity: 0, y: 14 }}, {{ opacity: 1, y: 0, duration: .4, ease: "power2.out" }}, {logo_t + 0.7:.2f});
    tl.fromTo("#ou-cta", {{ opacity: 0, y: 30, scale: .92 }}, {{ opacity: 1, y: 0, scale: 1, duration: .5, ease: "back.out(1.6)" }}, {cta_t:.2f});
    tl.fromTo("#ou-tel", {{ opacity: 0, y: 30 }}, {{ opacity: 1, y: 0, duration: .45, ease: "power3.out" }}, {cta_t + 0.5:.2f});
    tl.fromTo("#ou-info", {{ opacity: 0 }}, {{ opacity: 1, duration: .4 }}, {cta_t + 0.9:.2f});
    tl.fromTo("#ou-tel", {{ scale: 1 }}, {{ scale: 1.06, duration: .5, yoyo: true, repeat: 3, ease: "sine.inOut", immediateRender: false }}, {cta_t + 1.3:.2f});
    window.__timelines["outro"] = tl;
  </script>
</template>''', [b_at, logo_t, cta_t]


def sc_caps(groups, total):
    h, js = [], []
    for i, (t, s, e, mode) in enumerate(groups):
        safe = re.sub(r"<(?!/?b>)[^>]*>", "", str(t))     # faqat <b> qoladi
        h.append(f'<div class="cp cp-{mode}" id="cp{i}"><span>{safe}</span></div>')
        js.append(f'    tl.fromTo("#cp{i}", {{ opacity: 0, scale: .82, y: 18 }}, {{ opacity: 1, scale: 1, y: 0, duration: .16, ease: "back.out(2.2)" }}, {s:.2f});')
        js.append(f'    tl.fromTo("#cp{i}", {{ opacity: 1 }}, {{ opacity: 0, duration: .06, immediateRender: false }}, {max(s + 0.2, e - 0.06):.2f});')
    return f'''<template>
  <style>
    #root {{ position: absolute; inset: 0; pointer-events: none; }}
    .cp {{ position: absolute; left: 90px; width: 900px; text-align: center; opacity: 0; font-family: "Montserrat", sans-serif; font-weight: 800; font-size: 66px; line-height: 1.08; color: #fff; letter-spacing: -0.01em;
      text-shadow: 0 4px 0 rgba(0,0,0,.55), 0 0 22px rgba(0,0,0,.65); -webkit-text-stroke: 2px rgba(0,0,0,.55); paint-order: stroke fill; }}
    .cp b {{ color: {GOLD}; font-weight: 800; }}
    .cp-full {{ top: 1150px; }}
    .cp-zoom {{ top: 1170px; }}
    .cp-split {{ top: 905px; }}
    .cp-split span {{ background: {BLACK}; padding: 6px 22px 10px; border-radius: 14px; -webkit-text-stroke: 0; text-shadow: none; }}
  </style>
  <div id="root" data-composition-id="caps" data-width="1080" data-height="1920" data-layout-allow-overlap data-layout-allow-caption-zone>
    {chr(10).join(h)}
  </div>
  <script>
    const tl = gsap.timeline({{ paused: true }});
{chr(10).join(js)}
    window.__timelines["caps"] = tl;
  </script>
</template>'''


def _index(body, total):
    return f'''<!doctype html>
<html lang="uz" data-resolution="portrait">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=1080, height=1920" />
    <script src="https://cdn.jsdelivr.net/npm/gsap@3.15.0/dist/gsap.min.js"></script>
    <style>
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{ margin: 0; width: 1080px; height: 1920px; overflow: hidden; background: #0b0d12; }}
      #root {{ position: relative; width: 100%; height: 100%; }}
      .full {{ position: absolute; left: 0; top: 0; width: 1080px; height: 1920px; object-fit: cover; }}
    </style>
  </head>
  <body>
    <div id="root" data-composition-id="main" data-start="0" data-duration="{total:.2f}" data-width="1080" data-height="1920">
{body}    </div>
    <script>
      window.__timelines["main"] = gsap.timeline({{ paused: true }});
    </script>
  </body>
</html>
'''


def _host(i, src, st, d, z, track=0, kind="graphics"):
    return (f'      <div id="{i}" data-composition-id="{i}" data-composition-src="compositions/{src}" data-start="{st:.2f}" data-duration="{d:.2f}" '
            f'data-track-index="{track}" data-track-kind="{kind}" data-width="1080" data-height="1920" style="z-index:{z}"></div>\n')


def _audio(i, src, st, d, tr, v):
    return f'      <audio id="{i}" class="clip" src="{src}" data-start="{st:.2f}" data-duration="{d:.2f}" data-track-index="{tr}" data-volume="{v}"></audio>\n'


@xarajat.video_ishi
def yasash(papka, brand=None, progress=None):
    say = progress or (lambda x: None)
    cfg = config.load(brand)
    vdir = config.video_dir(cfg)
    work = ish_dir(papka, brand)
    src_dir = kirish_dir(brand) / papka
    r = json.load(open(work / "reja.json"))
    m = r["malumot"]
    words = json.load(open(work / "sozlar.json"))
    a = work / "assets"
    holat_yoz(papka, brand, bosqich="yasalmoqda", xato=None)
    try:
        for sub in ("compositions",):
            (work / sub).mkdir(exist_ok=True)
        (a / "sfx").mkdir(exist_ok=True)
        for f in SFX.iterdir():
            shutil.copy(f, a / "sfx" / f.name)
        logo = next((p for p in (vdir / "brend" / "logo.png", vdir / "brend" / "logo-qora.png") if p.exists()), None)
        if logo:
            shutil.copy(logo, a / "logo.png")

        say("Montaj: pauzalar kesilmoqda…")
        seg = _segmentlar(r, words, work)
        first_a = next(s for s in r["segmentlar"] if s["qism"] == "A")
        last_b = [s for s in r["segmentlar"] if s["qism"] == "B"][-1]
        t_freeze = max(0.3, words[first_a["bosh"]]["s"])
        ff("-ss", f"{t_freeze:.2f}", "-i", a / "graded.mp4", "-frames:v", "1", "-q:v", "2", a / "freeze.jpg")
        ff("-ss", f"{max(0, words[last_b['oxir']]['e'] - 0.3):.2f}", "-i", a / "graded.mp4", "-frames:v", "1", "-q:v", "2", a / "end.jpg")
        for x in ("freeze", "end"):
            ff("-i", a / f"{x}.jpg", "-vf", "gblur=sigma=40,eq=brightness=-0.18:saturation=0.6,noise=alls=6:allf=t", "-q:v", "3", a / f"{x}-blur.jpg")

        say("Brend Ovoz yozilmoqda…")
        vo_in = _vo(r["intro_vo"], work, "vo-intro", brand)
        vo_lo = [_vo(pl["vo"], work, f"vo-loyiha{k}", brand) for k, pl in enumerate(r["loyihalar"])]
        tilak = r["outro_tilak"].strip()
        vo_out = _vo(f"{tilak} {r['outro_chaqiriq'].strip()}", work, "vo-outro", brand)
        n_tilak = len(tilak.split())

        # ----- vaqt jadvali
        HOOK, OPEN = 1.5, 0.5
        t = HOOK + OPEN
        intro_st, intro_d = t, 0.5 + vo_in["dur"] + 1.05
        t += intro_d
        a_st = t; t += seg["A"]["dur"]
        lo_scenes = []
        for k, (l, pl, vo) in enumerate(zip(m.get("loyihalar") or [], r["loyihalar"], vo_lo)):
            d = max(6.0, vo["dur"] + 0.9)
            lo_scenes.append((t, d)); t += d
        b_st = t; t += seg["B"]["dur"]
        out_st, out_d = t, vo_out["dur"] + 3.4
        total = out_st + out_d

        # ----- loyiha yozuvlari (sahna uzunligiga moslab)
        say("Loyihalar yozib olinmoqda…")
        lo = m.get("loyihalar") or []
        rec = []
        for k, l in enumerate(lo):
            st, d = lo_scenes[k]
            phone_at = 2.2 if l.get("url") else 0.6
            need = d - phone_at
            own = next((f for f in src_dir.glob(f"loyiha-{k}.*") if f.suffix.lower() in VIDEO_EXT), None)
            out = a / f"loyiha{k}.mp4"
            desk = None
            if own:
                ff("-stream_loop", "-1", "-i", own, "-t", f"{need:.2f}", "-vf",
                   "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,format=yuv420p",
                   "-c:v", "libx264", "-crf", "18", "-g", "30", "-an", out)
                phone_at = 0.6 if not l.get("url") else phone_at
            elif l.get("url"):
                rd = work / f"rec{k}"
                shutil.move(str(_sayt_yoz(l["url"], rd, need)), out)
            else:
                ff("-loop", "1", "-i", a / "freeze-blur.jpg", "-t", f"{need:.2f}", "-r", "30", "-c:v", "libx264", "-pix_fmt", "yuv420p", out)
            if l.get("url") and (work / f"rec{k}" / "desk.png").exists():
                shutil.copy(work / f"rec{k}" / "desk.png", a / f"desk{k}.png"); desk = f"assets/desk{k}.png"
            ff("-sseof", "-0.1", "-i", out, "-frames:v", "1", "-q:v", "2", a / f"loyiha{k}-last.jpg")
            rec.append((phone_at, need, desk))

        say("Sahnalar yig'ilmoqda…")
        comp = work / "compositions"
        hook_bg = rec[0][2] if lo and rec[0][2] else ("assets/loyiha0.mp4" if lo else "assets/freeze-blur.jpg")
        (comp / "hook.html").write_text(sc_hook(r["hook"].split("\n"), hook_bg, HOOK))
        intro_html, row_t = sc_intro(m, cfg["brend_nomi"], vo_in, intro_d)
        (comp / "intro.html").write_text(intro_html)
        body = _host("hook", "hook.html", 0, HOOK, 1)
        body += f'      <video id="clip-open" class="clip full" src="assets/graded.mp4" data-start="{HOOK:.2f}" data-duration="{OPEN}" data-media-start="{max(0, t_freeze - OPEN):.2f}" data-track-index="0" muted playsinline style="z-index:2"></video>\n'
        body += _host("intro", "intro.html", intro_st, intro_d, 3)
        body += f'      <video id="talk-a" class="clip full" src="assets/talk-a.mp4" data-start="{a_st:.2f}" data-duration="{seg["A"]["dur"] - 0.02:.2f}" data-media-start="0" data-track-index="0" data-has-audio="true" data-volume="1" playsinline style="z-index:4"></video>\n'

        # split ekran (B-roll)
        splits = [x for x in seg["A"]["map"] if x["rejim"] == "split"]
        if splits and lo:
            s0 = a_st + splits[0]["t"]
            s1 = a_st + splits[-1]["t"] + (splits[-1]["b"] - splits[-1]["a"])
            cards, seen = [], set()
            for bx in r.get("broll") or []:
                k = int(bx["loyiha"])
                if k in seen:
                    continue
                ot, _ = _tmap(seg["A"], words[int(bx["soz"])]["s"])
                if ot is None:
                    continue
                seen.add(k)
                l = lo[k]
                lg = next((f for f in src_dir.glob(f"logo-{k}.*") if f.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")), None)
                if lg:
                    shutil.copy(lg, a / f"logo{k}{lg.suffix.lower()}")
                    inner = f'<img src="assets/logo{k}{lg.suffix.lower()}" alt="" /><div class="br-cap">{esc(l.get("izoh"))}</div>'
                else:
                    inner = f'<div class="br-nom">{esc(l.get("nom"))}</div><div class="br-cap">{esc(l.get("izoh"))}</div>'
                cards.append((inner, bool(lg), max(0.6, a_st + ot - s0)))
            for k in range(len(lo)):          # tilga olinmaganlari ham ketma-ket chiqsin
                if k not in seen and len(cards) < 3:
                    l = lo[k]
                    cards.append((f'<div class="br-nom">{esc(l.get("nom"))}</div><div class="br-cap">{esc(l.get("izoh"))}</div>', False,
                                  (cards[-1][2] + 1.0) if cards else 1.0))
            (comp / "broll.html").write_text(sc_broll(r.get("broll_sarlavha") or "QILINGAN ISHLARI", cards[:3], None, s1 - s0))
            body += (f'      <div id="broll" data-composition-id="broll" data-composition-src="compositions/broll.html" data-start="{s0:.2f}" '
                     f'data-duration="{s1 - s0:.2f}" data-track-index="1" data-track-kind="graphics" data-width="1080" data-height="1920" style="z-index:5"></div>\n')

        for k, (l, pl, vo) in enumerate(zip(lo, r["loyihalar"], vo_lo)):
            st, d = lo_scenes[k]
            phone_at, need, desk = rec[k]
            chips = []
            cs = (pl.get("chip_sozlar") or [])
            for i, c in enumerate((pl.get("chiplar") or [])[:3]):
                tt = 0.2 + _at(vo, cs[i] if i < len(cs) else "", vo["dur"] * (0.45 + 0.18 * i))
                chips.append((c, max(phone_at + 0.4, tt)))
            (comp / f"loyiha{k}.html").write_text(sc_loyiha(f"lo{k}", k, len(lo), l, pl, desk, f"assets/loyiha{k}.mp4", f"assets/loyiha{k}-last.jpg",
                                                              phone_at, need, chips, d))
            body += _host(f"lo{k}", f"loyiha{k}.html", st, d, 6 + k)
        body += f'      <video id="talk-b" class="clip full" src="assets/talk-b.mp4" data-start="{b_st:.2f}" data-duration="{seg["B"]["dur"] - 0.02:.2f}" data-media-start="0" data-track-index="0" data-has-audio="true" data-volume="1" playsinline style="z-index:20"></video>\n'
        outro_html, out_t = sc_outro(m, cfg, vo_out, n_tilak, out_d)
        (comp / "outro.html").write_text(outro_html)
        body += _host("outro", "outro.html", out_st, out_d, 21)

        # subtitr
        groups = []
        for q, st0 in (("A", a_st), ("B", b_st)):
            for s in r["subtitr"]:
                t0, mode = _tmap(seg[q], words[int(s["bosh"])]["s"])
                t1, _ = _tmap(seg[q], words[int(s["oxir"])]["e"])
                if t0 is not None:
                    t1 = t1 if t1 is not None else t0 + 0.8
                    groups.append((s["matn"], st0 + t0, st0 + min(t1, seg[q]["dur"] - 0.05), mode))
        (comp / "caps.html").write_text(sc_caps(groups, total))
        body += _host("caps", "caps.html", 0, total, 30, track=3, kind="captions")

        # ovozlar, musiqa, effektlar
        body += _audio("vo-intro", vo_in["fayl"], intro_st + 0.5, vo_in["dur"], 2, 1)
        for k, (st, d) in enumerate(lo_scenes):
            body += _audio(f"vo-lo{k}", vo_lo[k]["fayl"], st + 0.2, vo_lo[k]["dur"], 2, 1)
        body += _audio("vo-out", vo_out["fayl"], out_st + 0.2, vo_out["dur"], 2, 1)
        from modules import musiqa
        mus = musiqa.tanla(vdir, "energik", kalit=papka) or musiqa.tanla(vdir, None, kalit=papka)
        if mus:
            end_cta = out_st + 0.2 + vo_out["dur"]
            ff("-stream_loop", "-1", "-i", mus, "-t", f"{total:.2f}", "-af",
               f"loudnorm=I=-16:TP=-2,volume='0.13+0.42*max(0\\,1-max(0\\,t-{HOOK - 0.2:.2f})/0.5)+0.30*min(1\\,max(0\\,(t-{end_cta:.2f})/0.6))':eval=frame,"
               f"afade=t=out:st={total - 1.4:.2f}:d=1.4", "-ar", "48000", "-c:a", "aac", "-b:a", "192k", a / "music-bed.m4a")
            body += _audio("music", "assets/music-bed.m4a", 0, total, 6, 1)
        fx = [("whoosh-short", HOOK - 0.05, .5), ("pop", HOOK + OPEN - 0.02, .4), ("whoosh", HOOK + OPEN + 0.2, .5)]
        fx += [("pop", intro_st + x, .45) for x in row_t]
        fx += [("whoosh-short", a_st - 0.05, .45)]
        if splits and lo:
            fx.append(("whoosh-short", s0 - 0.03, .5))
        fx += [("whoosh-short", st - 0.05, .5) for st, _ in lo_scenes]
        fx += [("whoosh-short", b_st - 0.05, .5), ("whoosh-short", out_st - 0.03, .5), ("whoosh", out_st + out_t[0] - 0.15, .5),
               ("impact-bass-1", out_st + out_t[1], .4), ("pop", out_st + out_t[2], .5)]
        lanes = []
        for i, (nm, st, v) in enumerate(sorted(fx, key=lambda x: x[1])):
            f = a / "sfx" / f"{nm}.mp3"
            if not f.exists():
                continue
            dd = min(1.2, probe(f)[0])
            for li, e in enumerate(lanes):
                if st >= e:
                    lanes[li] = st + dd; tr = 4 + li; break
            else:
                lanes.append(st + dd); tr = 4 + len(lanes) - 1
            body += _audio(f"sx{i}", f"assets/sfx/{nm}.mp3", max(0, st), dd, tr if tr < 6 else tr + 1, v)

        (work / "index.html").write_text(_index(body, total))
        json.dump({"$schema": "https://hyperframes.heygen.com/schema/hyperframes.json", "paths": {"blocks": "compositions", "components": "compositions/components", "assets": "assets"}},
                  open(work / "hyperframes.json", "w"), indent=2)
        json.dump({"id": f"oquvchi-{papka}", "name": f"oquvchi-{papka}"}, open(work / "meta.json", "w"))

        say("Tekshirilmoqda…")
        chk = subprocess.run(HF + ["check", "--json"], cwd=work, capture_output=True, text=True, timeout=900)
        errs = len(re.findall(r'"severity":\s*"error"', chk.stdout))
        if errs:
            (work / "check.json").write_text(chk.stdout)
            notify.log(f"O'quvchi videosi {papka}: check {errs} ta xato (check.json). Render davom etadi.", brand)

        name = f"oquvchi-{slug(m.get('ism'))}-{datetime.datetime.now():%m%d-%H%M}"
        out_dir = vdir / "tayyor" / name
        out_dir.mkdir(parents=True, exist_ok=True)
        say(f"Render ({total:.0f} s video, 8-15 daqiqa)…")
        rr = subprocess.run(HF + ["render", "--sdr", "-o", str(out_dir / "reels.mp4")], cwd=work, capture_output=True, text=True, timeout=5400)
        if rr.returncode != 0 or not (out_dir / "reels.mp4").exists():
            shutil.rmtree(out_dir, ignore_errors=True)
            raise OquvchiError("Render xatosi:\n" + (rr.stdout + rr.stderr)[-1500:])
        tmp = out_dir / "reels.norm.mp4"
        if subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(out_dir / "reels.mp4"), "-c:v", "libx264", "-crf", "21", "-preset", "slow",
                           "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", "48000", "-c:a", "aac", "-b:a", "192k",
                           "-movflags", "+faststart", str(tmp)]).returncode == 0:
            os.replace(tmp, out_dir / "reels.mp4")
        ff("-ss", "0.8", "-i", out_dir / "reels.mp4", "-frames:v", "1", "-q:v", "3", out_dir / "muqova.jpg")
        post = r.get("post") or {}
        post["heshteglar"] = [h if str(h).startswith("#") else "#" + str(h) for h in post.get("heshteglar", [])]
        (out_dir / "post.txt").write_text(f"{post.get('sarlavha', '')}\n\n{post.get('matn', '')}\n\n{' '.join(post.get('heshteglar', []))}\n")
        nat = {"nom": name, "yaratildi": datetime.datetime.now().isoformat(timespec="seconds"), "daqiqa": None,
               "reels_soniya": round(total, 1), "reklama": False, "post": post, "hook": r["hook"].replace("\n", " "),
               "manba": "oquvchi", "tur": "oquvchi", "ish_papka": str(work),
               "ovoz_belgi": sum(len(x) for x in [r["intro_vo"], tilak, r["outro_chaqiriq"]] + [p["vo"] for p in r["loyihalar"]]),
               "ish": xarajat.joriy_ish(),
               "tannarx": xarajat.video_tannarxi(xarajat.joriy_ish(), brand) if xarajat.joriy_ish() else None}
        json.dump(nat, open(out_dir / "natija.json", "w"), ensure_ascii=False, indent=1)
        holat_yoz(papka, brand, bosqich="tayyor", natija=name, soniya=round(total, 1))
        notify.send("O'quvchi videosi tayyor 🎓", f"{m.get('ism')}: {total:.0f} s. Panel → Video zavod.", brand)
        return {"papka": name, "soniya": round(total, 1)}
    except Exception as e:
        holat_yoz(papka, brand, bosqich="xato", xato=str(e)[:600])
        raise


def boshlash(papka, malumot, brand=None):
    d = kirish_dir(brand) / papka
    d.mkdir(parents=True, exist_ok=True)
    lo = []
    for x in (malumot.get("loyihalar") or [])[:3]:
        nom = str(x.get("nom") or "").strip()
        url = str(x.get("url") or "").strip()
        if url and not re.match(r"^https?://", url):
            url = "https://" + url
        if nom:
            lo.append({"nom": nom[:40], "url": url[:200], "izoh": str(x.get("izoh") or "").strip()[:60]})
    m = {k: str(malumot.get(k) or "").strip()[:60] for k in ("ism", "yosh", "oy", "kurs")}
    if not m["ism"]:
        raise OquvchiError("O'quvchi ismi kiritilmagan")
    m["loyihalar"] = lo
    json.dump(m, open(d / "malumot.json", "w"), ensure_ascii=False, indent=1)
    holat_yoz(papka, brand, bosqich="navbatda", ism=m["ism"], xato=None)
    return m


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("bosqich", choices=["tayyorla", "yasash"])
    ap.add_argument("papka")
    ap.add_argument("--brand")
    x = ap.parse_args()
    fn = tayyorla if x.bosqich == "tayyorla" else yasash
    print(json.dumps(fn(x.papka, brand=x.brand, progress=print), ensure_ascii=False))
