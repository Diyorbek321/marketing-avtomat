"""Uzun YouTube video (16:9) + undan Shorts.

kirish-uzun/<nom>/ ichiga dars, suhbat, vebinar yozuvlarini tashlang (bir nechta klip ulanadi). Natija tayyor/<nom>/:
  video.mp4      1920x1080, 30 fps, uzun jimliklar qisqartirilgan, ovoz -14 LUFS
                 (tik suratga olingan bo'lsa, yonlari shu videoning xira nusxasi bilan to'ldiriladi)
  muqova.jpg     1280x720 YouTube muqovasi (kadr + katta sarlavha)
  subtitr.srt    YouTube Studio'ga qo'lda yuklash mumkin
  transkript.txt, post.txt, natija.json (format: "uzun")
Eng kuchli 2-4 lahza kirish/<nom>-short-N/ ga tushadi va Video zavod ulardan odatdagidek Reels/Shorts yasaydi.

Video zavod jarayoni (launchd) kirish/ dan keyin kirish-uzun/ ni ham tekshiradi.
"""
import datetime, json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import ai, config, notify, xarajat  # noqa: E402
from core import brand as brandctx  # noqa: E402
from modules.video import uzmatn  # noqa: E402

HF = ["nice", "-n", "10", "npx", "--yes", "hyperframes@0.10.28"]  # past ustuvorlik: render paytida Mac qotmasin
MODEL = os.path.expanduser("~/.cache/whisper/ggml-large-v3-q5_0.bin")
RED, INK = "#c8161f", "#141414"


def _run(cmd, log, timeout=None):
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"buyruq xatosi: {' '.join(map(str, cmd[:3]))}…\n{r.stdout[-2500:]}")
    return r.stdout


def _probe(p):
    d = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
                                            "stream=codec_type,width,height:stream_side_data=rotation:format=duration",
                                            "-of", "json", str(p)]))
    v = next((s for s in d["streams"] if s["codec_type"] == "video"), {})
    w, h = v.get("width", 1920), v.get("height", 1080)
    for sd in v.get("side_data_list", []) or []:
        if abs(int(sd.get("rotation", 0) or 0)) in (90, 270):
            w, h = h, w
    return w, h, float(d["format"]["duration"]), any(s["codec_type"] == "audio" for s in d["streams"])


# ---------------------------------------------------------------- 1. ulash (16:9)
def join_169(clips, work, log):
    norm = work / "norm"
    norm.mkdir(parents=True, exist_ok=True)
    af = "highpass=f=80,afftdn=nf=-25,aresample=48000"
    parts = []
    for k, c in enumerate(clips):
        w, h, dur, aud = _probe(c)
        if w < h:  # tik video: o'rtada asl kadr, yonlarida xira kengaytirilgan nusxa
            fc = ("[0:v]split=2[a][b];[a]scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,"
                  "boxblur=40:6,eq=brightness=-0.12[bg];[b]scale=-2:1080[fg];[bg][fg]overlay=(W-w)/2:0,fps=30,format=yuv420p,setsar=1[v]")
        else:
            fc = ("[0:v]scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color=black,"
                  "fps=30,format=yuv420p,setsar=1[v]")
        out = norm / f"{k:03d}.mp4"
        cmd = ["ffmpeg", "-y", "-i", str(c)]
        if aud:
            cmd += ["-filter_complex", fc, "-map", "[v]", "-map", "0:a", "-af", af, "-ac", "2"]
        else:
            cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-filter_complex", fc, "-map", "[v]", "-map", "1:a", "-shortest"]
        _run(cmd + ["-c:v", "libx264", "-crf", "18", "-preset", "veryfast", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", str(out)], log)
        parts.append(out)
        log(f"  klip {k + 1}/{len(clips)}: {Path(c).name} ({dur:.0f} s, {'tik' if w < h else 'yotiq'})")
    lst = work / "concat.txt"
    lst.write_text("".join(f"file '{p}'\n" for p in parts))
    joined = work / "joined.mp4"
    _run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", "-movflags", "+faststart", str(joined)], log)
    return joined


# ---------------------------------------------------------------- 2. transkripsiya va jimlikni qisqartirish
def transcribe(video, lang, work):
    wav = work / "audio.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-ar", "16000", "-ac", "1", str(wav)], check=True)
    base = work / "whisper"
    extra = ["--prompt", uzmatn.joriy()] if lang == "uz" else []
    subprocess.run(["whisper-cli", "-m", MODEL, "-f", str(wav), "-l", lang, "-ml", "1", "-sow", "-oj", "-of", str(base)] + extra,
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    words = []
    for s in json.load(open(f"{base}.json"))["transcription"]:
        t = uzmatn.fix(s["text"].strip(), lang)
        if not t or t.startswith("[") or t in ("♪", "�"):
            continue
        a, b = s["offsets"]["from"] / 1000, s["offsets"]["to"] / 1000
        b = max(b, a + 0.05)
        if words and all(ch in ".,!?;:…—-«»\"'" for ch in t):
            words[-1]["text"] += t
            words[-1]["end"] = max(words[-1]["end"], b)
            continue
        words.append({"text": t, "start": a, "end": b})
    wav.unlink(missing_ok=True)
    return uzmatn.drop_echo(words) if lang == "uz" else words


def keep_ranges(words, dur, max_gap=1.2, keep=0.45):
    """Uzun jimliklarni `keep` soniyagacha qisqartiradi (dars ohangi saqlanadi, faqat bo'sh joylar ketadi)."""
    if not words:
        return [(0.0, dur)]
    rng, a = [], max(0.0, words[0]["start"] - 0.4)
    prev = words[0]["end"]
    for w in words[1:]:
        if w["start"] - prev > max_gap:
            rng.append((a, prev + keep / 2))
            a = w["start"] - keep / 2
        prev = w["end"]
    rng.append((a, min(dur, prev + 0.8)))
    return [(round(x, 3), round(y, 3)) for x, y in rng if y - x > 0.2]


def cut_video(src, ranges, out, work, log, intro=None, outro=None):
    sel = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in ranges)
    fcf = work / "kesish.txt"
    graph = (f"[0:v]select='{sel}',setpts=N/FRAME_RATE/TB[mv];"
             f"[0:a]aselect='{sel}',asetpts=N/SR/TB,loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000,aformat=channel_layouts=stereo[ma]")
    inputs, seq, n = ["-i", str(src)], "", 0
    for k, clip in enumerate((intro, outro)):
        if clip:
            inputs += ["-i", str(clip)]
    idx = 1
    if intro:
        graph += f";[{idx}:v]setsar=1[iv];[{idx}:a]aformat=channel_layouts=stereo,aresample=48000[ia]"; seq += "[iv][ia]"; n += 1; idx += 1
    seq += "[mv][ma]"; n += 1
    if outro:
        graph += f";[{idx}:v]setsar=1[ov];[{idx}:a]aformat=channel_layouts=stereo,aresample=48000[oa]"; seq += "[ov][oa]"; n += 1
    graph += f";{seq}concat=n={n}:v=1:a=1[v][a]"
    fcf.write_text(graph)
    _run(["ffmpeg", "-y", *inputs, "-/filter_complex", str(fcf), "-map", "[v]", "-map", "[a]",
          "-c:v", "libx264", "-crf", "19", "-preset", "medium", "-g", "60", "-c:a", "aac", "-b:a", "192k",
          "-movflags", "+faststart", str(out)], log, timeout=7200)


def remap(words, ranges):
    off, acc = [], 0.0
    for a, b in ranges:
        off.append((a, b, acc))
        acc += b - a
    out = []
    for w in words:
        for a, b, base in off:
            if a - 1e-6 <= w["start"] <= b + 1e-6:
                out.append({**w, "start": round(base + w["start"] - a, 3), "end": round(base + min(w["end"], b) - a, 3)})
                break
    return out


def ts(sec):
    sec = int(sec)
    return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}" if sec >= 3600 else f"{sec // 60}:{sec % 60:02d}"


def lines_of(words, pause=0.6, max_words=18):
    out, cur = [], []
    for k, w in enumerate(words):
        if cur and (w["start"] - words[k - 1]["end"] > pause or len(cur) >= max_words):
            out.append(cur); cur = []
        cur.append(w)
    if cur:
        out.append(cur)
    return out


def write_srt(words, path):
    def st(t):
        ms = int(round(t * 1000)); h, ms = divmod(ms, 3600000); m, ms = divmod(ms, 60000); s, ms = divmod(ms, 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
    with open(path, "w") as f:
        for k, ln in enumerate(lines_of(words, 0.45, 9)):
            f.write(f"{k + 1}\n{st(ln[0]['start'])} --> {st(ln[-1]['end'] + 0.15)}\n{' '.join(w['text'] for w in ln)}\n\n")


# ---------------------------------------------------------------- 3. AI: sarlavha, boblar, shorts
PROMPT = """Sen YouTube kanal muharriri va montajchisan. Quyida uzun videoning transkripti bor (whisper, so'zlarda xato bo'lishi mumkin:
haqiqiy gapni kontekstdan tikla). Har qator boshida [vaqt soniyada].

{brend}

Video uzunligi: {dur:.0f} soniya.

TRANSKRIPT:
{transcript}

JSON:
{{
  "sarlavha": "YouTube sarlavhasi, 70 belgigacha, videoning asosiy va'dasi, clickbait emas",
  "tavsif": "3-5 qatorli tavsif (bob ro'yxatisiz), oxirida chaqiriq ({cta}) va telefon {telefon}",
  "boblar": [{{"vaqt": 0, "nom": "Kirish"}}, {{"vaqt": 95, "nom": "..."}}],
  "teglar": ["10-15 ta teg, # belgisiz"],
  "muqova": {{"qator1": "2-3 SO'Z", "qator2": "2-4 SO'Z", "kadr_vaqti": 42}},
  "shorts": [{{"start": 120.5, "end": 165.0, "nom": "qisqa nom", "sabab": "nega aynan shu lahza"}}],
  "ishonch": "yuqori yoki past",
  "ishonch_sababi": "past bo'lsa: transkriptning qaysi qismi tushunarsiz"
}}

QOIDALAR:
- boblar: birinchisi vaqt 0. Har bob kamida 40 soniya. Video 3 daqiqadan qisqa bo'lsa, faqat bitta bob.
- shorts: 2-4 ta, har biri 20-55 soniya, mustaqil tushunarli (kontekstsiz ham ma'noli), gap boshidan boshlanib gap oxirida tugasin.
  Eng qiziq fikr, aniq maslahat yoki kutilmagan da'vo bo'lgan joylarni tanla. Ustma-ust tushmasin.
- muqova.kadr_vaqti: gapiruvchining yuzi yaxshi ko'rinadigan, ifodali lahza (taxminiy soniya).
- Faqat videoda aytilgan narsani yoz. Brend faktlari faqat tavsif oxiri va teglar uchun.
- Whisper o'zbek nutqidagi chet atamalarni buzadi: "pas tepek"/"pasta epirik" = "Past Perfect", "xed" = "had", "prezent" = "Present".
  Atamani kontekstdan tikla, lekin mavzuni (qaysi til, qaysi fan) FAQAT aniq dalil bo'lsa ayt. Taxmin qilma.
- Transkript ko'p joyda ma'nosiz bo'lsa yoki mavzu aniq bo'lmasa: "ishonch": "past", sarlavha va tavsifni umumiy va ehtiyotkor yoz
  (o'ylab topilgan til/mavzu nomisiz). Ataylab ma'nosiz gapirilgan parodiya bo'lishi ham mumkin."""


def plan(words, dur, brand=None):
    cfg = config.load(brand)
    tr = "\n".join(f"[{ln[0]['start']:.0f}] " + " ".join(w["text"] for w in ln) for ln in lines_of(words))
    p = ai.ask_json(PROMPT.format(brend=brandctx.context(brand), dur=dur, transcript=tr[:120000], telefon=cfg.get("telefon", ""),
                                    cta=cfg["cta"]["asosiy"]), brand)
    starts = [w["start"] for w in words]
    ends = [w["end"] for w in words]
    shorts = []
    for s in sorted(p.get("shorts", []), key=lambda x: float(x.get("start", 0))):
        try:
            a, b = float(s["start"]), float(s["end"])
        except (KeyError, TypeError, ValueError):
            continue
        a = max([x for x in starts if x <= a + 0.5] or [0.0])          # gap boshiga
        b = min([x for x in ends if x >= b - 0.5] or [dur])            # gap oxiriga
        if 15 <= b - a <= 65 and (not shorts or a >= shorts[-1]["end"]):
            shorts.append({**s, "start": round(max(0, a - 0.15), 2), "end": round(min(dur, b + 0.35), 2)})
    p["shorts"] = shorts[:4]
    ch = sorted({int(c.get("vaqt", 0)): c.get("nom", "") for c in p.get("boblar", []) if 0 <= int(c.get("vaqt", 0)) < dur}.items())
    if not ch or ch[0][0] != 0:
        ch = [(0, "Kirish")] + ch
    p["boblar"] = [{"vaqt": t, "nom": n} for k, (t, n) in enumerate(ch) if k == 0 or t - ch[k - 1][0] >= 10]
    return p


# ---------------------------------------------------------------- 4. muqova (1280x720)
def _wordmark(nom):
    """«SIYOH <b>POLIGRAFIYA</b>»: birinchi so'z oq, qolgani brend rangida."""
    import html as _h
    ws = (nom or "").upper().split()
    if len(ws) < 2:
        return f"<b>{_h.escape(ws[0] if ws else '')}</b>"
    return f"{_h.escape(ws[0])} <b>{_h.escape(' '.join(ws[1:]))}</b>"


def thumbnail(video, at, l1, l2, out, work, log, color=None, nom="Shanghai School"):
    RED = color or globals()["RED"]
    proj = work / "muqova"
    (proj / "assets").mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{at:.2f}", "-i", str(video), "-frames:v", "1", "-q:v", "2",
                    str(proj / "assets" / "kadr.jpg")], check=True)
    esc = lambda s: str(s or "").replace("&", "&amp;").replace("<", "&lt;")  # noqa: E731
    size = int(max(70, min(130, 1100 / (0.55 * max(len(l1 or ""), len(l2 or ""), 1)))))
    json.dump({"name": "muqova", "private": True, "type": "module"}, open(proj / "package.json", "w"))
    json.dump({"paths": {"blocks": "compositions", "assets": "assets"}}, open(proj / "hyperframes.json", "w"))
    (proj / "index.html").write_text(f'''<!doctype html>
<html lang="uz"><head><meta charset="UTF-8" />
<style>
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  html, body {{ width: 1280px; height: 720px; overflow: hidden; background: #000; }}
  #root {{ position: relative; width: 100%; height: 100%; }}
  #img {{ position: absolute; left: 0; top: 0; width: 1280px; height: 720px; object-fit: cover; }}
  #shade {{ position: absolute; inset: 0; background: linear-gradient(90deg, rgba(0,0,0,.82) 0%, rgba(0,0,0,.55) 48%, rgba(0,0,0,0) 75%); }}
  #txt {{ position: absolute; left: 64px; top: 170px; width: 760px; }}
  .l {{ font-family: "Inter"; font-weight: 900; font-size: {size}px; line-height: .98; letter-spacing: -0.035em; }}
  #l1 {{ color: #fff; }} #l2 {{ color: #fff; background: {RED}; display: inline-block; padding: 4px 18px 10px; margin-top: 10px; border-radius: 10px; }}
  #tag {{ position: absolute; left: 64px; top: 64px; font-family: "Inter"; font-weight: 900; font-size: 30px; letter-spacing: .22em; color: #fff; }}
  #tag b {{ color: {RED}; }}
</style></head>
<body><div id="root" data-composition-id="main" data-start="0" data-duration="1" data-width="1280" data-height="720" data-no-timeline>
  <img id="img" src="assets/kadr.jpg" alt="" />
  <div id="shade"></div>
  <div id="tag">{_wordmark(nom)}</div>
  <div id="txt"><div class="l" id="l1">{esc((l1 or "").upper())}</div><div class="l" id="l2">{esc((l2 or "").upper())}</div></div>
</div></body></html>
''')
    subprocess.run(HF + ["render", "-w", "3", "-o", str(proj / "m.mp4")], cwd=proj, capture_output=True, text=True, timeout=900)
    if (proj / "m.mp4").exists():
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "0.5", "-i", str(proj / "m.mp4"), "-frames:v", "1", "-q:v", "2", str(out)], check=True)
    else:
        shutil.copy(proj / "assets" / "kadr.jpg", out)
        log("  muqova render bo'lmadi: oddiy kadr ishlatildi")


# ---------------------------------------------------------------- brend intro/outro (16:9)
GOLD = "#d4b062"
SFX = ROOT / "modules" / "video" / "sfx"
INTRO_DUR, OUTRO_DUR = 2.4, 5.0


def _brand_project(proj, kind, dur, cfg):
    (proj / "assets").mkdir(parents=True, exist_ok=True)
    shutil.copy(proj.parent / "logo.png", proj / "assets" / "logo.png")
    sfx = "whoosh.mp3" if kind == "intro" else "pop.mp3"
    shutil.copy(SFX / sfx, proj / "assets" / sfx)
    esc = lambda x: str(x or "").replace("&", "&amp;").replace("<", "&lt;")  # noqa: E731
    json.dump({"name": kind, "private": True, "type": "module"}, open(proj / "package.json", "w"))
    json.dump({"paths": {"blocks": "compositions", "assets": "assets"}}, open(proj / "hyperframes.json", "w"))
    if kind == "intro":
        body = f"""      <div id="glow" class="clip" data-start="0" data-duration="{dur}"></div>
      <img id="logo" class="clip" src="assets/logo.png" alt="" data-start="0" data-duration="{dur}" />
      <div id="line" class="clip" data-start="0" data-duration="{dur}"></div>
      <audio id="sfx" class="clip" src="assets/{sfx}" data-start="0.05" data-duration="1.5" data-track-index="5" data-volume="0.5"></audio>"""
        css = f"""  #glow {{ position: absolute; left: 560px; top: 140px; width: 800px; height: 800px; border-radius: 50%;
    background: radial-gradient(circle, rgba(212,176,98,.28) 0%, rgba(212,176,98,0) 65%); }}
  #logo {{ position: absolute; left: 700px; top: 200px; width: 520px; height: 546px; object-fit: contain; }}
  #line {{ position: absolute; left: 660px; top: 800px; width: 600px; height: 4px; background: {GOLD}; transform-origin: 50% 50%; }}"""
        js = f"""  tl.fromTo("#glow", {{ opacity: 0, scale: .6 }}, {{ opacity: 1, scale: 1, duration: 1.2, ease: "power2.out" }}, 0);
  tl.fromTo("#logo", {{ opacity: 0, scale: .82, y: 30 }}, {{ opacity: 1, scale: 1, y: 0, duration: .9, ease: "power3.out" }}, .1);
  tl.fromTo("#line", {{ scaleX: 0 }}, {{ scaleX: 1, duration: .7, ease: "power3.inOut" }}, .6);
  tl.to("#logo", {{ scale: 1.03, duration: 1.0, ease: "sine.inOut" }}, 1.0);
  tl.to(["#logo", "#line", "#glow"], {{ opacity: 0, duration: .35, ease: "power1.in" }}, {dur - 0.4});"""
    else:
        body = f"""      <img id="logo" class="clip" src="assets/logo.png" alt="" data-start="0" data-duration="{dur}" />
      <div id="txt" class="clip" data-start="0" data-duration="{dur}">
        <div id="t1">BEPUL SINOV DARSIGA</div>
        <div id="t2">YOZILING</div>
        <div id="ph">{esc(cfg.get("telefon", ""))}</div>
        <div id="ig">{esc(cfg.get("username", ""))} · Obuna bo'ling</div>
      </div>
      <audio id="sfx" class="clip" src="assets/{sfx}" data-start="0.9" data-duration="0.6" data-track-index="5" data-volume="0.4"></audio>"""
        css = f"""  #logo {{ position: absolute; left: 180px; top: 250px; width: 540px; height: 567px; object-fit: contain; }}
  #txt {{ position: absolute; left: 840px; top: 300px; width: 940px; }}
  #t1 {{ font-family: "Inter"; font-weight: 900; font-size: 76px; color: #fff; letter-spacing: -0.03em; }}
  #t2 {{ font-family: "League Gothic"; font-size: 190px; line-height: .95; color: {GOLD}; }}
  #ph {{ display: inline-block; margin-top: 26px; font-family: "Inter"; font-weight: 900; font-size: 64px; color: #111;
    background: {GOLD}; border-radius: 999px; padding: 14px 40px; }}
  #ig {{ margin-top: 30px; font-family: "Inter"; font-weight: 700; font-size: 40px; color: #bbb; }}"""
        js = f"""  tl.fromTo("#logo", {{ opacity: 0, x: -40 }}, {{ opacity: 1, x: 0, duration: .7, ease: "power3.out" }}, 0);
  tl.fromTo("#t1", {{ opacity: 0, y: 30 }}, {{ opacity: 1, y: 0, duration: .45, ease: "power3.out" }}, .3);
  tl.fromTo("#t2", {{ opacity: 0, scale: 1.3 }}, {{ opacity: 1, scale: 1, duration: .5, ease: "power4.out" }}, .55);
  tl.fromTo("#ph", {{ opacity: 0, scale: .7 }}, {{ opacity: 1, scale: 1, duration: .4, ease: "back.out(2)" }}, .95);
  tl.to("#ph", {{ scale: 1.05, duration: .5, ease: "sine.inOut", yoyo: true, repeat: 3 }}, 1.5);
  tl.fromTo("#ig", {{ opacity: 0 }}, {{ opacity: 1, duration: .4 }}, 1.3);
  tl.to("#logo", {{ scale: 1.03, duration: 2.5, ease: "sine.inOut" }}, 1.0);"""
    (proj / "index.html").write_text(f"""<!doctype html>
<html lang="uz"><head><meta charset="UTF-8" />
<script src="https://cdn.jsdelivr.net/npm/gsap@3.15.0/dist/gsap.min.js"></script>
<style>
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  html, body {{ width: 1920px; height: 1080px; overflow: hidden; background: #0b0b0b; }}
  #root {{ position: relative; width: 100%; height: 100%; background: radial-gradient(ellipse at 50% 45%, #1c1c1c 0%, #0b0b0b 70%); }}
{css}
</style></head>
<body><div id="root" data-composition-id="main" data-start="0" data-duration="{dur}" data-width="1920" data-height="1080">
{body}
</div>
<script>
  window.__timelines = window.__timelines || {{}};
  const tl = gsap.timeline({{ paused: true }});
{js}
  window.__timelines["main"] = tl;
</script></body></html>
""")


def brand_clips(vdir, cfg, log=print):
    """brend/logo.png bo'lsa: intro va outro (1920x1080, 30 fps, ovozli). Logo yoki telefon o'zgarsa qayta yasaladi."""
    bd = vdir / "brend"
    logo = bd / "logo.png"
    if not logo.exists():
        return None, None
    key = f"{logo.stat().st_mtime_ns}|{cfg.get('telefon')}|{cfg.get('username')}|v1"
    meta = bd / ".paket.json"
    intro, outro = bd / "intro-169.mp4", bd / "outro-169.mp4"
    try:
        if json.load(open(meta)).get("kalit") == key and intro.exists() and outro.exists():
            return intro, outro
    except (OSError, json.JSONDecodeError):
        pass
    log("  brend intro/outro yasalmoqda (bir marta)…")
    for kind, dur, out in (("intro", INTRO_DUR, intro), ("outro", OUTRO_DUR, outro)):
        proj = bd / f".{kind}-loyiha"
        shutil.rmtree(proj, ignore_errors=True)
        proj.mkdir()
        _brand_project(proj, kind, dur, cfg)
        r = subprocess.run(HF + ["render", "-w", "3", "-o", str(proj / "r.mp4")], cwd=proj, capture_output=True, text=True, timeout=900)
        if not (proj / "r.mp4").exists():
            raise RuntimeError(f"brend {kind} render bo'lmadi: {(r.stdout + r.stderr)[-800:]}")
        # asosiy video bilan bir xil format (ovozsiz bo'lsa jim ovoz qo'shiladi)
        aud = _probe(proj / "r.mp4")[3]
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(proj / "r.mp4")]
        cmd += (["-map", "0:v", "-map", "0:a"] if aud else
                ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-map", "0:v", "-map", "1:a", "-shortest"])
        subprocess.run(cmd + ["-vf", "fps=30,format=yuv420p,setsar=1", "-c:v", "libx264", "-crf", "18", "-c:a", "aac",
                              "-ar", "48000", "-ac", "2", "-t", f"{dur}", str(out)], check=True)
    json.dump({"kalit": key}, open(meta, "w"))
    return intro, outro


# ---------------------------------------------------------------- jarayon
@xarajat.video_ishi
def process(name, clips, cfg, vdir, brand=None, log=print):
    stamp = f"{datetime.datetime.now():%Y%m%d-%H%M%S}"
    work = vdir / "ish" / f"uzun-{name}-{stamp}"
    work.mkdir(parents=True, exist_ok=True)
    t0 = datetime.datetime.now()
    log(f"=== UZUN {name}: {len(clips)} ta klip ===")
    os.environ["MA_WHISPER_PROMPT"] = uzmatn.prompt_for(cfg)
    joined = join_169(clips, work, log)
    _, _, raw_dur, _ = _probe(joined)
    log(f"1/5 ulandi: {raw_dur / 60:.1f} daqiqa")
    words = transcribe(joined, cfg.get("til", "uz"), work)
    if not words:
        raise RuntimeError("Videoda nutq topilmadi")
    rng = keep_ranges(words, raw_dur)
    out = vdir / "tayyor" / name
    if out.exists():
        out = vdir / "tayyor" / f"{name}-{stamp}"
        name = out.name
    out.mkdir(parents=True)
    video = out / "video.mp4"
    try:
        intro, outro = brand_clips(vdir, cfg, log)
    except Exception as e:  # noqa: BLE001
        log(f"  brend intro/outro yasalmadi ({str(e)[:200]}): ularsiz davom etamiz")
        intro = outro = None
    cut_video(joined, rng, video, work, log, intro, outro)
    _, _, dur, _ = _probe(video)
    shift = INTRO_DUR if intro else 0.0
    words = [{**w, "start": round(w["start"] + shift, 3), "end": round(w["end"] + shift, 3)} for w in remap(words, rng)]
    json.dump(words, open(work / "words.json", "w"), ensure_ascii=False)
    log(f"2/5 transkripsiya va jimlikni qisqartirish: {raw_dur:.0f} s -> {dur:.0f} s, {len(words)} ta so'z")
    write_srt(words, out / "subtitr.srt")
    (out / "transkript.txt").write_text("\n".join(f"[{ts(ln[0]['start'])}] " + " ".join(w["text"] for w in ln) for ln in lines_of(words)))
    try:
        p = plan(words, dur, brand)
        json.dump(p, open(work / "ai_reja.json", "w"), ensure_ascii=False, indent=1)
        log(f"3/5 AI: {len(p['boblar'])} ta bob, {len(p['shorts'])} ta Shorts lahzasi")
    except Exception as e:  # noqa: BLE001
        log(f"3/5 AI javob bermadi ({e}): oddiy sarlavha, Shorts'siz")
        p = {"sarlavha": name, "tavsif": "", "boblar": [{"vaqt": 0, "nom": "Kirish"}], "teglar": [], "muqova": {}, "shorts": []}
    m = p.get("muqova") or {}
    thumbnail(video, min(float(m.get("kadr_vaqti", dur * 0.3)), dur - 1), m.get("qator1", ""), m.get("qator2", p["sarlavha"][:30]),
              out / "muqova.jpg", work, log, (cfg.get("vizual") or {}).get("asosiy"), cfg.get("brend_nomi") or name)
    log("4/5 muqova tayyor")
    chapters = "\n".join(f"{ts(c['vaqt'])} {c['nom']}" for c in p["boblar"]) if len(p["boblar"]) >= 3 else ""
    desc = (p.get("tavsif", "") + ("\n\n" + chapters if chapters else "")).strip()
    tags = ["#" + t.lstrip("#").replace(" ", "") for t in p.get("teglar", [])][:15]
    post = {"sarlavha": p["sarlavha"][:95], "matn": desc, "heshteglar": tags}
    (out / "post.txt").write_text(f"{post['sarlavha']}\n\n{desc}\n\n{' '.join(tags)}\n")
    shorts_out = []
    for k, s in enumerate(p["shorts"]):
        sd = vdir / "kirish" / f"{name}-short-{k + 1}"
        sd.mkdir(parents=True, exist_ok=True)
        tmp = sd / "klip.mp4.part"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{s['start']:.2f}", "-i", str(video), "-t", f"{s['end'] - s['start']:.2f}",
                        "-c:v", "libx264", "-crf", "17", "-preset", "veryfast", "-c:a", "aac", "-b:a", "192k", "-f", "mp4", str(tmp)], check=True)
        tmp.rename(sd / "klip.mp4")
        shorts_out.append({"papka": sd.name, "start": s["start"], "end": s["end"], "nom": s.get("nom", "")})
    log(f"5/5 {len(shorts_out)} ta Shorts lahzasi Video zavod navbatiga qo'yildi")
    nat = {"nom": name, "format": "uzun", "video": "video.mp4", "yaratildi": datetime.datetime.now().isoformat(timespec="seconds"),
           "daqiqa": round((datetime.datetime.now() - t0).total_seconds() / 60, 1), "reels_soniya": round(dur, 1),
           "reklama": False, "post": post, "hook": p["sarlavha"], "boblar": p["boblar"], "shorts": shorts_out,
           "tekshirish_kerak": p.get("ishonch") != "yuqori", "ishonch_sababi": p.get("ishonch_sababi", ""),
           "ish_papka": str(work)}
    json.dump(nat, open(out / "natija.json", "w"), ensure_ascii=False, indent=1)
    shutil.rmtree(work / "norm", ignore_errors=True)
    warn = (" ⚠️ AI mavzuni aniq tushunmadi: sarlavha va tavsifni tekshiring, YouTube'ga avtomatik chiqmaydi."
            if nat["tekshirish_kerak"] else "")
    notify.send("Uzun video tayyor 🎬", f"{p['sarlavha']} ({dur / 60:.1f} daq). {len(shorts_out)} ta Shorts zavodda yasalmoqda.{warn}", brand)
    return nat
