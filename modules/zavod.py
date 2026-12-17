"""VIDEO ZAVOD: raw kliplar -> tayyor Reels + reklama + post matni.

  python -m modules.zavod                 kirish/ papkani tekshiradi (launchd har daqiqa chaqiradi)
  python -m modules.zavod --hozir         fayllar "tinchlanishini" kutmasdan ishlaydi
  python -m modules.zavod --qayta <ish>   tayyor transkriptdan boshlab qayta yig'adi (AI + render)

Bosqichlar:
  1. kliplarni 1080x1920 30fps'ga keltirish, ovozni tozalash, nomi bo'yicha ulash (ffmpeg)
  2. whisper transkripsiya + jim joylarni kesish (video/prep.py)
  3. AI: hook, subtitr iboralari, urg'ular, reklama qismi, post/reklama matni (JSON)
  4. HyperFrames render: reels.mp4 va reklama.mp4 (video/build.py)
  5. tayyor/<nom>/: natija.json, post.txt, subtitr.srt, muqova.jpg
"""
import datetime, glob, json, os, random, re, shutil, subprocess, sys, time, traceback
from pathlib import Path

from core import ai, brand as brandctx, config, notify, xarajat
from modules import broll
from modules.video import uzmatn

HERE = Path(__file__).resolve().parent / "video"
HF = ["nice", "-n", "10", "npx", "--yes", "hyperframes@0.10.28"]  # past ustuvorlik: render paytida Mac qotmasin
VIDEO_EXT = (".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".mts", ".3gp")
SETTLE = 90  # fayl shuncha soniya o'zgarmasa, yuklash tugagan hisoblanadi

HOME = os.path.expanduser("~")
os.environ["PATH"] = ":".join([f"{HOME}/.local/node/bin", f"{HOME}/.local/bin", "/opt/homebrew/bin", "/usr/local/bin",
                               "/usr/bin", "/bin", os.environ.get("PATH", "")])

LOG = None


def log(msg):
    line = f"[{datetime.datetime.now():%H:%M:%S}] {msg}"
    print(line, flush=True)
    if LOG:
        with open(LOG, "a") as f:
            f.write(line + "\n")


def run(cmd, cwd=None, timeout=None, capture=False):
    r = subprocess.run(cmd, cwd=cwd, timeout=timeout, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"buyruq xato bilan tugadi: {' '.join(map(str, cmd[:3]))}...\n{r.stdout[-3000:]}")
    return r.stdout if capture else None


def dur_of(p):
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                          "-of", "csv=p=0", str(p)]).decode().strip())


def has_audio(p):
    return bool(subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
                                         "stream=index", "-of", "csv=p=0", str(p)]).decode().strip())


def slug(s):
    return re.sub(r"[^A-Za-z0-9_\-]+", "-", s).strip("-").lower() or "video"


def clips_in(folder):
    return sorted(f for f in glob.glob(os.path.join(folder, "**/*"), recursive=True)
                  if f.lower().endswith(VIDEO_EXT) and not os.path.basename(f).startswith("."))


# ---------------------------------------------------------------- jobs
def find_jobs(kirish, now_mode):
    """Har bir kirish/ ichidagi papka = bitta video. Ildizdagi fayllar = bitta video (hammasi ulanadi)."""
    def ready(paths):
        if not paths:
            return False
        if any(p.endswith(".part") for p in paths):
            return False
        return now_mode or time.time() - max(os.path.getmtime(p) for p in paths) > SETTLE

    jobs = []
    for d in sorted(os.listdir(kirish)):
        p = os.path.join(kirish, d)
        if d.startswith(".") or not os.path.isdir(p):
            continue
        parts = glob.glob(os.path.join(p, "**/*.part"), recursive=True)
        clips = clips_in(p)
        if clips and ready(clips + parts + [p]):
            jobs.append((slug(d), clips, p))
    loose = sorted(os.path.join(kirish, f) for f in os.listdir(kirish)
                   if f.lower().endswith(VIDEO_EXT) and not f.startswith("."))
    if ready(loose):
        name = slug(Path(loose[0]).stem) if len(loose) == 1 else f"video-{datetime.datetime.now():%Y%m%d-%H%M}"
        jobs.append((name, loose, None))
    return jobs


# ---------------------------------------------------------------- 1: join
def normalize_clip(c, out):
    """Klipni 1080x1920 30fps, stereo 48k ga keltiradi (ovozsiz klipga jim ovoz yo'lagi qo'shiladi)."""
    vf = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,format=yuv420p,setsar=1"
    af = "highpass=f=80,afftdn=nf=-25,aresample=48000"
    if has_audio(c):
        cmd = ["ffmpeg", "-y", "-i", c, "-vf", vf, "-af", af, "-ac", "2"]
    else:
        cmd = ["ffmpeg", "-y", "-i", c, "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
               "-map", "0:v", "-map", "1:a", "-shortest", "-vf", vf]
    run(cmd + ["-c:v", "libx264", "-crf", "17", "-preset", "veryfast", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", out])
    return out


def join_clips(clips, work):
    norm = os.path.join(work, "norm"); os.makedirs(norm, exist_ok=True)
    parts = []
    for k, c in enumerate(clips):
        parts.append(normalize_clip(c, os.path.join(norm, f"{k:03d}.mp4")))
        log(f"  klip {k + 1}/{len(clips)}: {os.path.basename(c)} ({dur_of(c):.1f} s)")
    lst = os.path.join(work, "concat.txt")
    with open(lst, "w") as f:
        f.writelines(f"file '{p}'\n" for p in parts)
    joined = os.path.join(work, "joined.mp4")
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", "-movflags", "+faststart", joined])
    return joined


# ---------------------------------------------------------------- 3: AI plan
PROMPT = """Sen Instagram Reels va target reklama bo'yicha tajribali montajchi va SMM mutaxassisisan.
Quyida gapirilgan videoning transkripti bor. Transkript whisper'dan olingan, shuning uchun so'zlar xato yozilgan bo'lishi mumkin. Haqiqiy gapni kontekstdan tikla.
Har bir so'z yonida #raqam bor: bu so'zning indeksi.

{brend}

Video uzunligi: {dur:.1f} soniya. So'zlar soni: {nwords} (indekslar 0..{last}).

TRANSKRIPT ([soniya] so'z#indeks ...):
{transcript}

Sxema:
{{
  "reels": {{
    "hook": {{"tag": "1-2 SO'Z", "line1": "QORA QATOR", "line2": "QIZIL QATOR?", "dur": 2.6}},
    "phrases": [{{"w": [5, 8], "text": "to'g'rilangan so'zlar", "note": {{"text": "kalit so'z", "style": "tag", "word": 1}}}}],
    "sections": [{{"at": 12.0, "end": 20.0, "label": "#1"}}],
    "flashes": [12.0],
    "punches": [{{"at": 7.1, "until": 9.0, "scale": 1.14}}],
    "broll": [{{"w": 0, "query": "student stressed exam", "alt": "exam", "dur": 2.6}}, {{"w": 23, "query": "student writing exam", "alt": "writing", "dur": 2.5, "title": "BU SIZ UCHUN EMAS"}}]
  }},
  "reklama": {{
    "ranges": [[10, 35], [60, 80]],
    "hook": {{"tag": "1-2 SO'Z", "line1": "QORA QATOR", "line2": "QIZIL QATOR", "dur": 2.4}}
  }},
  "post": {{
    "sarlavha": "YouTube Shorts uchun qisqa sarlavha (60 belgigacha)",
    "matn": "Instagram uchun post matni, 3-6 qator, brend ohangida, oxirida CTA va telefon {telefon}",
    "heshteglar": ["#...", "..."],
    "reklama_matni": "Target reklama uchun asosiy matn, 2-3 qator",
    "reklama_sarlavha": "Reklama sarlavhasi (40 belgigacha)",
    "auditoriya": "Kimga ko'rsatish kerak: yosh, qiziqishlar, joylashuv",
    "yosh_min": 16, "yosh_max": 45
  }}
}}

QOIDALAR:
- hook: videoning asosiy savoli yoki eng qiziq va'dasi, KATTA HARFLARDA. Hook birinchi 2.6 soniya davomida ko'rinadi.
- phrases: BUTUN videoni qamrasin, ketma-ket, ustma-ust tushmasin. Har bir ibora 2-5 so'zdan iborat bo'lsin, vergul va gap oxirida bo'linsin. "w" = [boshi, oxiri] so'z indekslari, ikkalasi ham kiradi. "text" ekranda ko'rinadigan to'g'ri yozilgan matn (apostrof oddiy ').
- note: taxminan har 2-3-iboraga bitta qo'y, ketma-ket ikki iboraga qo'yma. style "tag" = bitta kalit so'z, "serif" = qisqa izoh (5 so'zgacha). "word" = text ichidagi so'z tartibi (0 dan).
- sections: faqat gapiruvchi punktlarni sanasa (#1, #2...). Aks holda bo'sh ro'yxat. Vaqtlar soniyada.
- flashes: bo'lim almashganda yoki keskin burilishda (ko'pi bilan har 8 soniyada bitta). punches: urg'u joylarida, 1-2 s, scale 1.12-1.18.
- broll: reference uslubida B-roll video vaqtining TAXMINAN 40-50% ini egallaydi: har 3-4 soniyada bitta, har biri 1.8-3 s.
  Video 12 soniyadan uzun bo'lsa HAR DOIM kamida (video soniyasi / 4) ta joy ber, bo'sh ro'yxat qaytarma.
  BIRINCHI B-roll "w": 0 bo'lsin: hook savolini ko'rsatadigan kadr (hook kartochkasi shu kadr ustida turadi).
  Har biri o'sha paytda AYTILAYOTGAN gapni so'zma-so'z tasvirlasin: "uxlang" -> "man sleeping bed", "pul" -> "counting money hands",
  "imtihon" -> "student writing exam hall", "xorijda o'qish" -> "university campus students walking".
  Aniq narsa bo'lmasa, mavzu muhitini ko'rsat: "students classroom", "notebook writing close up", "teacher whiteboard", "seoul city street".
  "w" = o'sha so'z indeksi (lavha shu so'zdan boshlanadi). "query" = stok video saytida qidirish uchun 2-4 ta INGLIZCHA so'z,
  aniq va ko'rinadigan narsa, mavhum emas ("success", "motivation" EMAS). "alt" = topilmasa ishlatiladigan sodda zaxira so'rov (1-2 so'z).
  Video oxirgi 4 soniyasida qo'yma. Ikki B-roll orasida gapiruvchi kamida 1 soniya ko'rinsin.
  Gapiruvchi biror narsani ko'rsatib tushuntirayotgan yoki yuz ifodasi muhim joyni yopma.
  Videoning eng kuchli jumlasida (bitta, ko'pi bilan ikkita) B-roll ustiga katta yozuv qo'y: "title" = 2-3 so'z KATTA HARFDA ("BULAR SIZ UCHUN EMAS"),
  "subtitle" ixtiyoriy qisqa izoh. Qolgan B-roll'larda title yo'q.
  Qidiruvga til nomini (english, chinese, korean) va "grammar", "lesson" so'zlarini qo'shma: stok saytlar ularni mamlakat manzarasi deb tushunadi.
- reklama.ranges: target reklama uchun eng kuchli qism(lar). Jami {admin}-{admax} soniya. Diqqatni darhol tortadigan joydan boshlansin. Video {admax} soniyadan qisqa bo'lsa, butun videoni ol.
- Matnni o'ylab topma, faqat aytilgan gapni to'g'ri yoz.
- ENG MUHIMI: hook, reklama hook'i, sarlavha va post matni SHU VIDEONING MAZMUNIDAN olinsin. Brend ma'lumoti faqat CTA, heshteg va oxirgi jumla uchun ishlatiladi.
- Whisper o'zbek tilini yomon taniydi, ayniqsa inglizcha atamalarni ("pas tepek" = "Past Perfect", "xed" = "had"). Har bir "text"ni haqiqiy aytilgan gapga qarab qayta yoz. Agar biror qism ataylab ma'nosiz gapirilgan bo'lsa (parodiya), uni o'sha holicha qoldir.
"""


def auto_phrases(words):
    out, cur = [], []
    for k, w in enumerate(words):
        if cur and (len(cur) >= 4 or w["start"] - words[k - 1]["end"] > 0.3):
            out.append({"w": [cur[0], cur[-1]]}); cur = []
        cur.append(k)
        if w["text"].endswith((".", "?", "!", ",")) and len(cur) >= 2:
            out.append({"w": [cur[0], cur[-1]]}); cur = []
    if cur:
        out.append({"w": [cur[0], cur[-1]]})
    return out


def clean_phrases(phrases, n, lang="uz"):
    ok, last = [], -1
    for p in phrases or []:
        try:
            a, b = int(p["w"][0]), int(p["w"][1])
        except Exception:  # noqa: BLE001
            continue
        a, b = max(a, last + 1), min(b, n - 1)
        if a > b:
            continue
        q = {"w": [a, b]}
        if p.get("text"):
            q["text"] = uzmatn.fix(str(p["text"]).strip(), lang)
        nt = p.get("note")
        if isinstance(nt, dict) and nt.get("text"):
            q["note"] = {"text": uzmatn.fix(str(nt["text"]), lang), "style": "tag" if nt.get("style") == "tag" else "serif",
                         "word": int(nt.get("word", 0) or 0)}
        ok.append(q); last = b
    return ok


def snap_ranges(ranges, phrases, words, admax):
    """Reklama oralig'ini ibora chegaralariga moslash va uzunligini cheklash."""
    bounds = [(p["w"][0], p["w"][1]) for p in phrases]
    picked = []
    for r in ranges or []:
        try:
            a, b = int(r[0]), int(r[1])
        except Exception:  # noqa: BLE001
            continue
        sel = [x for x in bounds if x[1] >= a and x[0] <= b]
        if sel:
            picked.append([sel[0][0], sel[-1][1]])
    if not picked:
        picked = [[bounds[0][0], bounds[0][1]]]
        for x in bounds[1:]:
            if words[x[1]]["end"] - words[picked[0][0]]["start"] > admax:
                break
            picked[0][1] = x[1]
    picked.sort()
    merged = []
    for a, b in picked:
        if merged and a <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])

    def total(rs):
        return sum(words[b]["end"] - words[a]["start"] + 0.2 for a, b in rs)
    while total(merged) + 3.0 > admax + 0.5:
        a, b = merged[-1]
        inside = [x for x in bounds if a <= x[0] and x[1] <= b]
        if len(inside) <= 1:
            if len(merged) == 1:
                break
            merged.pop(); continue
        merged[-1][1] = inside[-2][1]
    return merged


# ---------------------------------------------------------------- render
def make_project(path, name):
    os.makedirs(os.path.join(path, "assets"), exist_ok=True)
    json.dump({"id": name, "name": name, "createdAt": datetime.datetime.now(datetime.timezone.utc).isoformat()},
              open(os.path.join(path, "meta.json"), "w"))
    json.dump({"name": name, "private": True, "type": "module"}, open(os.path.join(path, "package.json"), "w"))
    json.dump({"paths": {"blocks": "compositions", "components": "compositions/components", "assets": "assets"},
               "media": {"autoProxy": True}}, open(os.path.join(path, "hyperframes.json"), "w"), indent=2)


def add_brand(proj, plan, cfg, vdir, cta, music_file):
    brand = os.path.join(proj, "assets/brand"); os.makedirs(brand, exist_ok=True)
    outro = {"username": cfg.get("username", ""), "cta": cta, "dur": 3.0}
    for fn in ("avatar.jpg", "avatar.png"):
        src = vdir / "brend" / fn
        if src.exists():
            shutil.copy(src, os.path.join(brand, fn)); outro["avatar"] = f"assets/brand/{fn}"; break
    plan["outro"] = outro
    plan["vizual"] = cfg.get("vizual") or {}
    if (vdir / "brend" / "logo.png").exists():
        shutil.copy(vdir / "brend" / "logo.png", os.path.join(brand, "logo.png")); plan["logo"] = "assets/brand/logo.png"
    if music_file:
        ext = os.path.splitext(music_file)[1]
        shutil.copy(music_file, os.path.join(proj, "assets/music" + ext))
        plan["music"] = {"src": "assets/music" + ext, "volume": float(cfg["zavod"].get("musiqa_ovozi", 0.08))}


def render(proj, out):
    run([sys.executable, "-I", str(HERE / "build.py"), proj])
    try:
        chk = run(HF + ["check", "--json"], cwd=proj, timeout=600, capture=True)
        n_err = len(re.findall(r'"severity":\s*"error"', chk))
        if n_err:
            log(f"  check: {n_err} ta xato topildi (render baribir davom etadi)")
    except Exception as e:  # noqa: BLE001
        log(f"  check o'tkazib yuborildi: {str(e)[:300]}")
    run(HF + ["render", "-w", "3", "-o", out], cwd=proj, timeout=3600)
    d = dur_of(out)
    if d < 1:
        raise RuntimeError(f"render bo'sh chiqdi: {out}")
    return d


def srt_time(t):
    ms = int(round(t * 1000)); h, ms = divmod(ms, 3600000); m, ms = divmod(ms, 60000); s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def write_srt(phrases, words, path):
    with open(path, "w") as f:
        for k, p in enumerate(phrases):
            a, b = p["w"]
            f.write(f"{k + 1}\n{srt_time(words[a]['start'])} --> {srt_time(words[b]['end'] + 0.2)}\n"
                    f"{p.get('text') or ' '.join(w['text'] for w in words[a:b + 1])}\n\n")


# ---------------------------------------------------------------- one job
@xarajat.video_ishi
def process(name, clips, cfg, vdir, brand=None, redo=None):
    global LOG
    stamp = f"{datetime.datetime.now():%Y%m%d-%H%M%S}"
    work = redo or str(vdir / "ish" / f"{name}-{stamp}")
    os.makedirs(work, exist_ok=True)
    LOG = os.path.join(work, "log.txt")
    t0 = time.time()
    reels = os.path.join(work, "reels")
    z = cfg["zavod"]
    os.environ["MA_WHISPER_PROMPT"] = uzmatn.prompt_for(cfg)   # prep.py (alohida jarayon) shuni oladi

    if not redo:
        log(f"=== {name}: {len(clips)} ta klip ===")
        notify.mac("Video Zavod", f"{name}: ish boshlandi ({len(clips)} ta klip)")
        joined = join_clips(clips, work)
        log(f"1/5 ulandi: {dur_of(joined):.1f} s")
        make_project(reels, name)
        info = json.loads(run([sys.executable, "-I", str(HERE / "prep.py"), joined, reels, "--lang", cfg.get("til", "uz")],
                              capture=True, timeout=3600).strip().splitlines()[-1])
        # outro (3 s) oxirgi gap ustiga tushmasin: oxirgi kadrni 3 s ushlab turamiz
        src0 = os.path.join(reels, "assets/source.mp4"); tmpv = os.path.join(work, "source_pad.mp4")
        # oxiri qora kadr bilan tugasa (fade-out), outro qora fonda qolmasin: qora qismini kesib, oxirgi yorug' kadrni ushlaymiz
        d0 = dur_of(src0)
        bd = subprocess.run(["ffmpeg", "-hide_banner", "-ss", f"{max(0, d0 - 2):.2f}", "-i", src0, "-vf", "blackdetect=d=0.05:pix_th=0.12",
                             "-an", "-f", "null", "-"], capture_output=True, text=True).stderr
        bs = [float(x) for x in re.findall(r"black_start:([0-9.]+)", bd)]
        keep = (max(0, d0 - 2) + bs[-1]) if bs and max(0, d0 - 2) + bs[-1] > d0 - 1.5 else None
        trim = ["-t", f"{keep:.3f}"] if keep else []
        run(["ffmpeg", "-y"] + trim + ["-i", src0, "-vf", "tpad=stop_mode=clone:stop_duration=3.0", "-af", "apad=pad_dur=3.0",
             "-c:v", "libx264", "-crf", "17", "-preset", "veryfast", "-g", "30", "-c:a", "aac", "-b:a", "192k",
             "-movflags", "+faststart", tmpv])
        shutil.move(tmpv, src0)
        log(f"2/5 transkripsiya va kesish: {info['raw_duration']} s -> {info['cut_duration']} s "
            f"({info['removed']} s jim joy kesildi, {info['words']} ta so'z)")

    words = json.load(open(os.path.join(reels, "assets/words.json")))
    transcript = open(os.path.join(reels, "assets/transcript.txt")).read()
    D = dur_of(os.path.join(reels, "assets/source.mp4"))
    admax = int(z.get("reklama_max_soniya", 30))

    try:
        plan_ai = ai.ask_json(PROMPT.format(brend=brandctx.context(brand), dur=D, nwords=len(words), last=len(words) - 1,
                                            transcript=transcript, telefon=cfg.get("telefon", ""),
                                            admin=min(15, admax), admax=admax), brand)
        json.dump(plan_ai, open(os.path.join(work, "ai_reja.json"), "w"), ensure_ascii=False, indent=1)
        log("3/5 AI reja tayyor")
    except Exception as e:  # noqa: BLE001
        log(f"3/5 AI javob bermadi ({e}): oddiy avtomatik subtitr ishlatiladi")
        plan_ai = {}
    rp = plan_ai.get("reels") or {}
    lang = cfg.get("til", "uz")
    phrases = clean_phrases(rp.get("phrases"), len(words), lang) or auto_phrases(words)
    for hk in (rp.get("hook"), (plan_ai.get("reklama") or {}).get("hook")):
        if isinstance(hk, dict):
            for f in ("tag", "line1", "line2"):
                if isinstance(hk.get(f), str):
                    hk[f] = uzmatn.fix(hk[f], lang)
    hook = rp.get("hook") if isinstance(rp.get("hook"), dict) and D > 8 else None
    plan = {"phrases": phrases, "sections": rp.get("sections") or [], "flashes": rp.get("flashes") or [],
            "punches": rp.get("punches") or [], "broll": []}
    if hook:
        hook["dur"] = float(hook.get("dur", 2.6)); plan["hook"] = hook
    if z.get("broll", True) and broll.keys(brand):
        try:
            plan["broll"] = broll.place(rp.get("broll") or [], words, D, hook["dur"] if hook else 0.0, reels, vdir, brand, log)
        except Exception as e:  # noqa: BLE001
            log(f"  b-roll o'tkazib yuborildi: {str(e)[:200]}")
    from modules import musiqa
    music = musiqa.tanla(vdir, z.get("musiqa_kayfiyat") or "energik")
    add_brand(reels, plan, cfg, vdir, z.get("reels_cta", "Obuna bo'lish"), music)
    json.dump(plan, open(os.path.join(reels, "plan.json"), "w"), ensure_ascii=False, indent=1)

    out_dir = vdir / "tayyor" / name
    if out_dir.exists():
        out_dir = vdir / "tayyor" / f"{name}-{stamp}"
    out_dir.mkdir(parents=True)

    rd = render(reels, str(out_dir / "reels.mp4"))
    log(f"4/5 reels.mp4 tayyor ({rd:.1f} s)")

    ad_ok = False
    try:
        rk = plan_ai.get("reklama") or {}
        ranges = snap_ranges(rk.get("ranges"), phrases, words, admax)
        ad = os.path.join(work, "reklama"); make_project(ad, name + "-reklama")
        segs, new_words, idx_map, acc = [], [], {}, 0.0
        for a, b in ranges:
            s0, s1 = max(0.0, words[a]["start"] - 0.08), min(D, words[b]["end"] + 0.12)
            segs.append((s0, s1))
            for i in range(a, b + 1):
                idx_map[i] = len(new_words)
                new_words.append({"i": len(new_words), "text": words[i]["text"],
                                  "start": round(acc + words[i]["start"] - s0, 3), "end": round(acc + words[i]["end"] - s0, 3)})
            acc += s1 - s0
        fc = "".join(f"[0:v]trim=start={s0:.3f}:end={s1:.3f},setpts=PTS-STARTPTS[v{k}];"
                     f"[0:a]atrim=start={s0:.3f}:end={s1:.3f},asetpts=PTS-STARTPTS,afade=t=in:d=0.02,"
                     f"afade=t=out:st={max(0, s1 - s0 - 0.03):.3f}:d=0.03[a{k}];" for k, (s0, s1) in enumerate(segs))
        fc += "".join(f"[v{k}][a{k}]" for k in range(len(segs))) + f"concat=n={len(segs)}:v=1:a=1[vc][ac];" \
              "[vc]tpad=stop_mode=clone:stop_duration=3.0[vo];[ac]apad=pad_dur=3.0[ao]"
        run(["ffmpeg", "-y", "-i", os.path.join(reels, "assets/source.mp4"), "-filter_complex", fc, "-map", "[vo]",
             "-map", "[ao]", "-c:v", "libx264", "-crf", "17", "-preset", "veryfast", "-g", "30", "-c:a", "aac",
             "-b:a", "192k", "-movflags", "+faststart", os.path.join(ad, "assets/source.mp4")])
        json.dump(new_words, open(os.path.join(ad, "assets/words.json"), "w"), ensure_ascii=False)
        ad_phr = []
        for p in phrases:
            a, b = p["w"]
            if a in idx_map and b in idx_map:
                q = dict(p); q["w"] = [idx_map[a], idx_map[b]]; ad_phr.append(q)
        first = round(segs[0][1] - segs[0][0], 3)
        ad_plan = {"phrases": ad_phr, "broll": [], "flashes": [], "sections": [],
                   "punches": [{"at": first, "until": first + 1.5, "scale": 1.12}] if len(segs) > 1 else []}
        ah = rk.get("hook") if isinstance(rk.get("hook"), dict) else hook
        if ah:
            ah["dur"] = float(ah.get("dur", 2.4)); ad_plan["hook"] = ah
        add_brand(ad, ad_plan, cfg, vdir, z.get("reklama_cta") or cfg["cta"]["asosiy"], music)
        ad_plan["outro"]["username"] = cfg.get("telefon") or cfg.get("username", "")
        json.dump(ad_plan, open(os.path.join(ad, "plan.json"), "w"), ensure_ascii=False, indent=1)
        add = render(ad, str(out_dir / "reklama.mp4"))
        ad_ok = True
        log(f"5/5 reklama.mp4 tayyor ({add:.1f} s)")
    except Exception as e:  # noqa: BLE001
        log(f"5/5 reklama chiqmadi: {str(e)[:500]}")

    write_srt(phrases, words, out_dir / "subtitr.srt")
    shutil.copy(os.path.join(reels, "assets/transcript.txt"), out_dir / "transkript.txt")
    subprocess.run(["ffmpeg", "-y", "-ss", "1.3", "-i", str(out_dir / "reels.mp4"), "-frames:v", "1", "-q:v", "2",
                    str(out_dir / "muqova.jpg")], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    post = plan_ai.get("post") or {}
    tags = " ".join(post.get("heshteglar") or [])
    with open(out_dir / "post.txt", "w") as f:
        f.write(f"SARLAVHA (YouTube Shorts):\n{post.get('sarlavha', '')}\n\n"
                f"POST MATNI (Instagram / Telegram):\n{post.get('matn', '')}\n\n{tags}\n\n"
                f"---------------- TARGET REKLAMA ----------------\n"
                f"Sarlavha: {post.get('reklama_sarlavha', '')}\n\nMatn:\n{post.get('reklama_matni', '')}\n\n"
                f"Auditoriya: {post.get('auditoriya', '')}\n")
    mins = (time.time() - t0) / 60
    natija = {"nom": out_dir.name, "yaratildi": datetime.datetime.now().isoformat(timespec="seconds"),
              "daqiqa": round(mins, 1), "reels_soniya": round(rd, 1), "reklama": ad_ok, "post": post,
              "hook": hook, "ish_papka": work}
    json.dump(natija, open(out_dir / "natija.json", "w"), ensure_ascii=False, indent=1)
    shutil.copy(LOG, out_dir / "log.txt")
    log(f"TAYYOR: {out_dir} ({mins:.1f} daqiqa)")
    notify.send("Video Zavod ✅", f"{out_dir.name} tayyor ({mins:.0f} daq). {post.get('sarlavha', '')}", brand)
    return out_dir


def move_sources(clips, src_dir, dest_root, name):
    dest = os.path.join(dest_root, f"{name}-{datetime.datetime.now():%Y%m%d-%H%M%S}")
    if src_dir:
        shutil.move(src_dir, dest)
    else:
        os.makedirs(dest, exist_ok=True)
        for c in clips:
            shutil.move(c, os.path.join(dest, os.path.basename(c)))
    return dest


def main():
    brand = None
    if "--brand" in sys.argv:
        brand = sys.argv[sys.argv.index("--brand") + 1]
    cfg = config.load(brand)
    vdir = config.video_dir(cfg)
    if "--qayta" in sys.argv:
        work = os.path.abspath(sys.argv[sys.argv.index("--qayta") + 1])
        process(re.sub(r"-\d{8}-\d{6}$", "", os.path.basename(work)), [], cfg, vdir, brand, redo=work)
        return
    lock = vdir / "ish" / ".lock"
    if lock.exists():
        try:
            os.kill(int(lock.read_text().strip()), 0)
            return  # boshqa zavod jarayoni ishlayapti
        except (OSError, ValueError):
            pass
    lock.write_text(str(os.getpid()))
    try:
        while True:
            jobs = [(j, "reels") for j in find_jobs(str(vdir / "kirish"), "--hozir" in sys.argv)]
            if not jobs:  # Shorts Studio: aralash kliplar + diktor + musiqa
                (vdir / "kirish-studio").mkdir(exist_ok=True)
                jobs = [(j, "studio") for j in find_jobs(str(vdir / "kirish-studio"), "--hozir" in sys.argv)]
            if not jobs:  # oddiy Reels navbati bo'sh bo'lsa, uzun videolar
                jobs = [(j, "uzun") for j in find_jobs(str(vdir / "kirish-uzun"), "--hozir" in sys.argv)]
            if not jobs:
                break
            (name, clips, src_dir), kind = jobs[0]
            kept = None
            try:
                kept = move_sources(clips, src_dir, str(vdir / "_ishlangan"), name)
                if kind == "uzun":
                    global LOG
                    LOG = str(vdir / "ish" / f"uzun-{name}.log")
                    from modules import uzun
                    uzun.process(name, clips_in(kept), cfg, vdir, brand, log=log)
                elif kind == "studio":
                    from modules import studio
                    mz = os.path.join(kept, "mavzu.txt")
                    studio.process(name, clips_in(kept), cfg, vdir, brand,
                                   mavzu=open(mz).read().strip() if os.path.exists(mz) else "")
                else:
                    process(name, clips_in(kept), cfg, vdir, brand)
            except Exception:  # noqa: BLE001
                err = traceback.format_exc()
                log("XATO:\n" + err)
                xd = vdir / "xato" / f"{name}-{datetime.datetime.now():%Y%m%d-%H%M%S}"
                xd.mkdir(parents=True, exist_ok=True)
                (xd / "log.txt").write_text((open(LOG).read() if LOG and os.path.exists(LOG) else "") + "\n" + err)
                (xd / "kliplar_qayerda.txt").write_text("Asl kliplar shu yerda saqlangan:\n" + (kept or "kirish/"))
                notify.send("Video Zavod ❌", f"{name}: xato. Panel → Video zavod → Xatolar bo'limini ko'ring", brand)
    finally:
        lock.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
