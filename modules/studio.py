"""SHORTS STUDIO: aralash raw kliplar -> diktor ovozi, musiqa va montaj bilan tayyor Reels.

Kirish: kirish-studio/<nom>/ papkasi = bitta video. Ichida kliplar (gapirgan joylar ham, ovozsiz lavhalar ham)
va ixtiyoriy mavzu.txt (nima haqida, nimani aytish kerak). Panel → Video zavod → "Shorts Studio" turi shu papkaga yuklaydi.

Bosqichlar:
  1. tahlil: har klip 9:16 ga keltiriladi, whisper transkripsiya, kadrlar setkasi (AI ko'rishi uchun)
  2. AI rejissor: kadrlarni ko'rib, transkriptni o'qib ssenariy tuzadi: bloklar ketma-ketligi
       nutq   — klipdagi odamning o'z gapi (asl ovoz)
       diktor — Brend Ovoz o'qiydigan matn + uning ustiga qo'yiladigan kadrlar
       lavha  — ovozsiz qisqa montaj (faqat musiqa), masalan boshida
  3. ElevenLabs: diktor matnlari ovozga aylanadi, kadrlar ovoz uzunligiga moslab kesiladi
  4. yig'ish: bo'laklar ulanadi, musiqa ovoz ostida avtomatik pasayadi (ducking)
  5. HyperFrames render: hook, subtitr, logo, outro (zavod bilan bir xil uslub)

  python -m modules.studio --qayta <ish-papka>    tahlilni qayta ishlatib, AI + montajni qaytadan qiladi
"""
import datetime, json, os, random, re, shutil, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import ai, brand as brandctx, config, notify, xarajat  # noqa: E402
from modules import ovoz, zavod  # noqa: E402
from modules.video import prep, uzmatn  # noqa: E402

AUDIO_EXT = (".mp3", ".wav", ".m4a", ".aac", ".ogg")
ENC_V = ["-c:v", "libx264", "-crf", "18", "-preset", "veryfast", "-g", "30", "-r", "30", "-pix_fmt", "yuv420p"]
ENC_A = ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
MAX_KLIP = 24
VO_LEAD, VO_TAIL = 0.12, 0.28  # diktor ovozidan oldin va keyin nafas


def log(msg):
    zavod.log(msg)


def run(cmd, timeout=None):
    return zavod.run([str(c) for c in cmd], timeout=timeout)


def dur_of(p):
    return zavod.dur_of(p)


def scfg(cfg):
    d = {"uzunlik_min": 25, "uzunlik_max": 50, "musiqa_ovozi": 0.35, "atrof_ovozi": 0.12, "cta": cfg["cta"]["asosiy"]}
    d.update(cfg.get("studio") or {})
    return d


# ---------------------------------------------------------------- 1: tahlil
def contact_sheet(clip, out, dur):
    """1080 px kenglikdagi kadrlar setkasi: 6 ustun, chapdan o'ngga, yuqoridan pastga. Kadr k = k*step soniya."""
    step = max(1.0, round(dur / 30, 1))
    n = int(dur // step) + 1
    rows = (n + 5) // 6
    run(["ffmpeg", "-y", "-v", "error", "-i", clip, "-vf",
         f"fps=1/{step},scale=180:-2,tile=6x{rows}:padding=4:color=white", "-frames:v", "1", "-q:v", "4", out])
    return step, n


def analyse(clips, work, lang):
    """Har klip: norm/NN.mp4, so'zlar, kadrlar setkasi. tahlil.json ga saqlanadi (qayta ishlashda qayta hisoblanmaydi)."""
    path = os.path.join(work, "tahlil.json")
    if os.path.exists(path):
        return json.load(open(path))
    norm, sheets = os.path.join(work, "norm"), os.path.join(work, "kadrlar")
    os.makedirs(norm, exist_ok=True); os.makedirs(sheets, exist_ok=True)
    out = []
    for k, c in enumerate(clips):
        n = zavod.normalize_clip(c, os.path.join(norm, f"{k:02d}.mp4"))
        d = dur_of(n)
        wav = os.path.join(work, f"_k{k}.wav")
        run(["ffmpeg", "-y", "-v", "error", "-i", n, "-ar", "16000", "-ac", "1", wav])
        try:
            words = prep.transcribe(wav, lang, os.path.join(work, f"_k{k}"))
        except Exception:  # noqa: BLE001 — nutqsiz klipda whisper hech narsa qaytarmasligi mumkin
            words = []
        os.remove(wav)
        words = [{"text": w["text"], "start": round(w["start"], 3), "end": round(min(w["end"], d), 3)} for w in words
                 if w["start"] < d]
        sheet = os.path.join(sheets, f"klip{k:02d}.jpg")
        step, nfr = contact_sheet(n, sheet, d)
        out.append({"k": k, "fayl": os.path.basename(c), "norm": n, "dur": round(d, 2), "words": words,
                    "setka": sheet, "step": step, "kadrlar": nfr})
        log(f"  klip {k}: {os.path.basename(c)} — {d:.1f} s, {len(words)} so'z")
    json.dump(out, open(path, "w"), ensure_ascii=False, indent=1)
    return out


def transcript(words):
    if not words:
        return "    (nutq yo'q yoki eshitilmaydi)"
    lines, cur = [], []
    for i, w in enumerate(words):
        if cur and w["start"] - words[i - 1]["end"] > 0.4:
            lines.append(cur); cur = []
        cur.append(i)
    lines.append(cur)
    return "\n".join(f"    [{words[ln[0]]['start']:5.1f}] " + " ".join(f"{words[i]['text']}#{i}" for i in ln) for ln in lines)


# ---------------------------------------------------------------- 2: AI rejissor
PROMPT = """Sen Instagram Reels / YouTube Shorts uchun tajribali montajchi-rejissor va kopiraytersan.
Senga bitta biznesga ({biznes}) tegishli bir nechta RAW klip berildi. Ulardan diktor ovozi, musiqa va dinamik montajli
bitta tayyor vertikal video (9:16) ssenariysini tuz.

{brend}

FOYDALANUVCHI IZOHI (video nima haqida, nimani aytish kerak):
{mavzu}

KLIPLAR. Har bir klip uchun kadrlar setkasi rasmi bor: 6 ustun, chapdan o'ngga, yuqoridan pastga o'qiladi,
1-kadr 0-soniya, keyingilari har "qadam" soniyada. Nutq whisper'dan olingan: so'zlar xato yozilgan bo'lishi mumkin,
har so'z yonida #indeks bor.
{kliplar}

Sxema:
{{
  "hook": {{"tag": "1-2 SO'Z", "line1": "QORA QATOR", "line2": "QIZIL QATOR?"}},
  "kayfiyat": "energik | iliq | tantanali | sokin",
  "bloklar": [
    {{"tur": "lavha", "kadrlar": [{{"klip": 2, "boshi": 0.0, "oxiri": 1.2}}, {{"klip": 0, "boshi": 4.0, "oxiri": 5.0}}]}},
    {{"tur": "diktor", "matn": "Diktor o'qiydigan 1-2 qisqa gap.", "kadrlar": [{{"klip": 1, "boshi": 3.0, "oxiri": 6.0}}]}},
    {{"tur": "nutq", "klip": 3, "w": [4, 19], "text": "shu so'zlarning to'g'ri yozilgani"}}
  ],
  "post": {{
    "sarlavha": "YouTube Shorts uchun qisqa sarlavha (60 belgigacha)",
    "matn": "Instagram uchun post matni, 3-6 qator, oxirida CTA va telefon {telefon}",
    "heshteglar": ["#...", "..."],
    "reklama_matni": "Target reklama uchun 2-3 qator",
    "reklama_sarlavha": "40 belgigacha",
    "auditoriya": "Kimga ko'rsatish kerak",
    "yosh_min": 16, "yosh_max": 45
  }}
}}

QOIDALAR:
- Butun video {umin}-{umax} soniya. Diktor o'zbekcha taxminan 2,3 so'z/soniya tezlikda o'qiydi, shunga qarab hisobla.
- Ketma-ketlik hikoya bo'lsin: diqqatni tortadigan boshlanish -> asosiy mazmun -> xulosa va chaqiriq.
- Birinchi blok ko'rinishi eng kuchli kadrlar bo'lsin (hook kartochkasi birinchi 2,6 soniyada shu kadrlar ustida turadi).
  Boshlanishda 2-3 s "lavha" yoki darhol "diktor" bo'lishi mumkin.
- nutq: odam kameraga yoki intervyuda gapirgan eng kuchli, MAZMUNLI va TO'LIQ gaplar. Har biri 3-12 soniya.
  Gap o'rtasidan kesma, "ee", qayta boshlashlar va xato gaplarni olma. "w" = [boshi, oxiri] so'z indekslari (ikkalasi ham kiradi).
  "text" = haqiqiy aytilgan gap to'g'ri imlo bilan (whisper xatolarini kontekstdan tuzat, o'zingdan gap qo'shma).
  Whisper shovqindan soxta so'zlar chiqarishi mumkin: kadrlarda hech kim gapirmayotgan bo'lsa, u "nutq"ni ishlatma.
- diktor: nutq bloklarini bir-biriga ulaydi, kontekst beradi, oxirida chaqiriq qiladi. Har blokda 1-2 qisqa gap (4-16 so'z).
  Sodda, jonli, og'zaki o'zbek tilida (lotin), "siz"lab. Raqamlarni SO'Z bilan yoz ("ikki yuz ming", "olti yarim").
  Diktor kadrlarda ko'rinmagan yoki brend ma'lumotida yo'q narsani da'vo qilmasin. Nutqdagi gapni qaytarmasin.
  "kadrlar" = shu matn o'qilayotganda ko'rinadigan lavhalar, jami uzunligi matn o'qilishidan biroz uzunroq bo'lsin.
  Kadrlar uchun odam kameraga gapirayotgan joyni EMAS, harakat, muhit, yuzlar, jarayon ko'rinadigan joylarni tanla.
- lavha: faqat musiqa ostida tez montaj, jami 1,5-4 s, har kadr 0,5-1,5 s. Butun videoda ko'pi bilan 2 ta.
- Kadr (diktor/lavha ichida): 1-3,5 s, "boshi"/"oxiri" klip ichidagi soniya. Xira, qorong'i, qattiq qaltirgan,
  kamera yerga qaragan yoki qo'l bilan yopilgan joylarni olma. Bir joyni ikki marta ishlatma. Kliplar ketma-ket
  bir xil bo'lmasin: iloji boricha har xil kliplarni almashtirib qo'y.
- Oxirgi blok "diktor" bo'lsin: qisqa xulosa va chaqiriq ("{cta}"). Telefon raqamini diktor aytmasin.
- hook: KATTA HARFLARDA, videoning asosiy va'dasi yoki savoli, SHU kliplar mazmunidan.
- kayfiyat: musiqa tanlash uchun.
- Brend ma'lumotidagi faktlardan tashqari raqam, natija yoki va'da o'ylab topma.
"""


def ask_plan(clips, mavzu, cfg, brand, sc):
    kl = "\n\n".join(f"KLIP {c['k']} ({c['fayl']}): {c['dur']:.1f} s, setka rasmi: {os.path.basename(c['setka'])}, "
                     f"{c['kadrlar']} kadr, qadam {c['step']} s\n  Nutq:\n{transcript(c['words'])}" for c in clips)
    prompt = PROMPT.format(brend=brandctx.context(brand), mavzu=mavzu or "(izoh yo'q: kliplarga qarab o'zing tanla)",
                           kliplar=kl, telefon=cfg.get("telefon", ""), umin=sc["uzunlik_min"], umax=sc["uzunlik_max"],
                           cta=sc["cta"], biznes=brandctx.biznes(brand))
    return ai.ask_json(prompt, brand, images=[c["setka"] for c in clips], timeout=1500)


def clean_shots(shots, clips):
    out = []
    for s in shots or []:
        try:
            k, a, b = int(s["klip"]), float(s["boshi"]), float(s["oxiri"])
        except (KeyError, TypeError, ValueError):
            continue
        if not 0 <= k < len(clips):
            continue
        d = clips[k]["dur"]
        a, b = max(0.0, a), min(d, b)
        if b - a >= 0.4:
            out.append({"klip": k, "boshi": round(a, 2), "oxiri": round(b, 2)})
    return out


def validate(plan, clips):
    blocks = []
    for b in plan.get("bloklar") or []:
        t = b.get("tur")
        if t == "nutq":
            try:
                k, (a, z) = int(b["klip"]), map(int, b["w"])
            except (KeyError, TypeError, ValueError):
                continue
            if 0 <= k < len(clips) and 0 <= a <= z < len(clips[k]["words"]):
                blocks.append({"tur": "nutq", "klip": k, "w": [a, z], "text": uzmatn.fix(str(b.get("text") or ""))})
        elif t in ("diktor", "lavha"):
            shots = clean_shots(b.get("kadrlar"), clips)
            matn = " ".join(uzmatn.fix(str(b.get("matn") or "")).split())
            if shots and (t == "lavha" or matn):
                blocks.append({"tur": t, "kadrlar": shots, **({"matn": matn} if t == "diktor" else {})})
        else:
            continue
    if not blocks:
        raise RuntimeError("AI ssenariysida yaroqli blok yo'q")
    return blocks


# ---------------------------------------------------------------- 3: bo'laklar
def fit(shots, L, clips):
    """Kadrlarni aniq L soniyaga moslaydi. Qaytaradi: [(klip, boshi, uzunlik, muzlatish)]."""
    sh = [[s["klip"], s["boshi"], s["oxiri"] - s["boshi"]] for s in shots]
    T = sum(x[2] for x in sh)
    if T > L:
        while len(sh) > 1 and min(x[2] for x in sh) * L / T < 0.7:  # juda qisqa kadr qolmasin
            sh.remove(min(sh, key=lambda x: x[2])); T = sum(x[2] for x in sh)
        for x in sh:
            x[2] *= L / T
    elif T < L:
        need = L - T
        for x in sh:  # avval oldinga cho'zamiz, keyin orqaga
            if need <= 0:
                break
            room = clips[x[0]]["dur"] - (x[1] + x[2])
            add = min(room, need); x[2] += add; need -= add
        for x in sh:
            if need <= 0:
                break
            add = min(x[1], need); x[1] -= add; x[2] += add; need -= add
    out = [(k, round(a, 3), round(n, 3), 0.0) for k, a, n in sh]
    rest = L - sum(n for _, _, n, _ in out)
    if rest > 0.02:  # material yetmadi: oxirgi kadr ushlab turiladi
        k, a, n, _ = out[-1]; out[-1] = (k, a, n, round(rest, 3))
        log(f"    ogohlantirish: kadr yetmadi, oxirgi kadr {rest:.1f} s ushlab turildi")
    return out


def shots_piece(parts, clips, out, amb_vol, vo=None, L=None):
    """Kadrlarni ulaydi; atrof ovozi past, ustiga diktor (bo'lsa)."""
    cmd, fc, lab = ["ffmpeg", "-y", "-v", "error"], [], []
    for i, (k, a, n, fr) in enumerate(parts):
        cmd += ["-ss", f"{a:.3f}", "-t", f"{n:.3f}", "-i", clips[k]["norm"]]
        tv = f",tpad=stop_mode=clone:stop_duration={fr:.3f}" if fr else ""
        ta = f",apad=pad_dur={fr:.3f}" if fr else ""
        fc.append(f"[{i}:v]settb=AVTB,setpts=PTS-STARTPTS,fps=30{tv}[v{i}];"
                  f"[{i}:a]asetpts=PTS-STARTPTS,aresample=48000{ta},atrim=0:{n + fr:.3f}[a{i}];")
        lab.append(f"[v{i}][a{i}]")
    fc.append("".join(lab) + f"concat=n={len(parts)}:v=1:a=1[v][a0];[a0]volume={amb_vol}[amb];")
    if vo:
        cmd += ["-i", vo]
        j = len(parts)
        fc.append(f"[{j}:a]aresample=48000,aformat=channel_layouts=stereo,loudnorm=I=-16:TP=-1.5,"
                  f"adelay={int(VO_LEAD * 1000)}:all=1,apad[vo];[amb][vo]amix=inputs=2:duration=first:normalize=0[a]")
    else:
        fc.append("[amb]anull[a]")
    cmd += ["-filter_complex", "".join(fc), "-map", "[v]", "-map", "[a]"] + ENC_V + ENC_A
    if L:
        cmd += ["-t", f"{L:.3f}"]
    run(cmd + [out])


def speech_piece(clip, s0, s1, out):
    run(["ffmpeg", "-y", "-v", "error", "-ss", f"{s0:.3f}", "-t", f"{s1 - s0:.3f}", "-i", clip,
         "-af", f"loudnorm=I=-16:TP=-1.5,afade=t=in:d=0.03,afade=t=out:st={max(0, s1 - s0 - 0.05):.3f}:d=0.05"]
        + ENC_V + ENC_A + [out])


def vo_words(info, base):
    """ElevenLabs harf vaqtlaridan so'z vaqtlari."""
    ch, st, en = info.get("harflar") or [], info.get("boshi") or [], info.get("oxiri") or []
    out, cur, a, b = [], "", None, None
    for c, s, e in zip(ch, st, en):
        if c.isspace():
            if cur:
                out.append({"text": cur, "start": round(base + a, 3), "end": round(base + b, 3)})
            cur, a = "", None
            continue
        if a is None:
            a = s
        cur += c; b = e
    if cur:
        out.append({"text": cur, "start": round(base + a, 3), "end": round(base + b, 3)})
    return out


def spread(toks, a, b):
    tot = sum(len(t) + 1 for t in toks); acc = 0; out = []
    for t in toks:
        s = a + (b - a) * acc / tot; acc += len(t) + 1
        out.append({"text": t, "start": round(s, 3), "end": round(a + (b - a) * acc / tot - 0.02, 3)})
    return out


def build_pieces(blocks, clips, work, sc, brand):
    pdir = os.path.join(work, "bolaklar"); os.makedirs(pdir, exist_ok=True)
    pieces, words, marks, t, chars = [], [], [], 0.0, 0
    for i, b in enumerate(blocks):
        out = os.path.join(pdir, f"{i:02d}-{b['tur']}.mp4")
        if b["tur"] == "nutq":
            c = clips[b["klip"]]; wl = c["words"][b["w"][0]:b["w"][1] + 1]
            s0, s1 = max(0.0, wl[0]["start"] - 0.1), min(c["dur"], wl[-1]["end"] + 0.18)
            speech_piece(c["norm"], s0, s1, out)
            toks = (b["text"] or " ".join(w["text"] for w in wl)).split()
            if len(toks) == len(wl):
                ws = [{"text": tk, "start": round(t + w["start"] - s0, 3), "end": round(t + w["end"] - s0, 3)}
                      for tk, w in zip(toks, wl)]
            else:
                ws = spread(toks, t + wl[0]["start"] - s0, t + wl[-1]["end"] - s0)
            log(f"  {i + 1}. nutq (klip {b['klip']}): {s1 - s0:.1f} s — {' '.join(toks)[:70]}")
        elif b["tur"] == "diktor":
            mp3, info = ovoz.gapir(b["matn"], brand=brand)
            chars += info.get("belgi", 0)
            L = dur_of(mp3) + VO_LEAD + VO_TAIL
            shots_piece(fit(b["kadrlar"], L, clips), clips, out, sc["atrof_ovozi"], vo=str(mp3), L=L)
            ws = vo_words(info, t + VO_LEAD)
            log(f"  {i + 1}. diktor: {L:.1f} s, {len(b['kadrlar'])} kadr — {b['matn'][:70]}")
        else:
            L = min(4.0, sum(s["oxiri"] - s["boshi"] for s in b["kadrlar"]))
            shots_piece(fit(b["kadrlar"], L, clips), clips, out, max(0.25, sc["atrof_ovozi"] * 2), L=L)
            ws = []
            log(f"  {i + 1}. lavha: {L:.1f} s, {len(b['kadrlar'])} kadr")
        d = dur_of(out)
        pieces.append(out); words += ws; marks.append((t, b["tur"])); t += d
    return pieces, words, marks, chars


# ---------------------------------------------------------------- 4: yig'ish
def pick_music(vdir, mood):
    m = vdir / "musiqa"
    files = lambda d: sorted(f for f in d.glob("*") if f.suffix.lower() in AUDIO_EXT)  # noqa: E731
    pool = (files(m / mood) if mood and (m / mood).is_dir() else []) or files(m) or \
        sorted(f for f in m.rglob("*") if f.suffix.lower() in AUDIO_EXT)
    return str(random.choice(pool)) if pool else None


def assemble(pieces, work, src, music, vol):
    lst = os.path.join(work, "bolaklar.txt")
    with open(lst, "w") as f:
        f.writelines(f"file '{p}'\n" for p in pieces)
    joined = os.path.join(work, "ulangan.mp4")
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", joined])
    D = dur_of(joined) + 3.0  # outro uchun oxirgi kadr 3 s ushlanadi
    fc = "[0:v]tpad=stop_mode=clone:stop_duration=3.0[v];[0:a]apad=pad_dur=3.0,atrim=0:{D:.3f}".format(D=D)
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", joined]
    if music:
        cmd += ["-stream_loop", "-1", "-i", music]
        fc += (f",asplit=2[sp][sc];[1:a]aresample=48000,aformat=channel_layouts=stereo,atrim=0:{D:.3f},volume={vol},"
               f"afade=t=in:d=0.5,afade=t=out:st={D - 2:.3f}:d=2[m];"
               "[m][sc]sidechaincompress=threshold=0.015:ratio=10:attack=15:release=400[md];"
               "[sp][md]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[a]")
    else:
        fc += ",loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[a]"
    run(cmd + ["-filter_complex", fc, "-map", "[v]", "-map", "[a]"] + ENC_V + ENC_A
        + ["-t", f"{D:.3f}", "-movflags", "+faststart", src])
    return D


# ---------------------------------------------------------------- bitta ish
@xarajat.video_ishi
def process(name, clips_in, cfg, vdir, brand=None, redo=None, mavzu=""):
    stamp = f"{datetime.datetime.now():%Y%m%d-%H%M%S}"
    work = redo or str(vdir / "ish" / f"studio-{name}-{stamp}")
    os.makedirs(work, exist_ok=True)
    zavod.LOG = os.path.join(work, "log.txt")
    t0, sc, lang = time.time(), scfg(cfg), cfg.get("til", "uz")
    os.environ["MA_WHISPER_PROMPT"] = uzmatn.prompt_for(cfg)
    if redo and os.path.exists(os.path.join(work, "mavzu.txt")):
        mavzu = open(os.path.join(work, "mavzu.txt")).read()
    else:
        open(os.path.join(work, "mavzu.txt"), "w").write(mavzu or "")

    if not redo:
        if len(clips_in) > MAX_KLIP:
            log(f"Kliplar ko'p ({len(clips_in)}): faqat birinchi {MAX_KLIP} tasi olinadi")
            clips_in = clips_in[:MAX_KLIP]
        log(f"=== STUDIO {name}: {len(clips_in)} ta klip ===")
        notify.mac("Shorts Studio", f"{name}: ish boshlandi ({len(clips_in)} ta klip)")
    clips = analyse(clips_in, work, lang)
    log(f"1/5 tahlil tayyor: {len(clips)} klip, {sum(c['dur'] for c in clips):.0f} s material")

    plan = ask_plan(clips, mavzu, cfg, brand, sc)
    json.dump(plan, open(os.path.join(work, "ai_ssenariy.json"), "w"), ensure_ascii=False, indent=1)
    blocks = validate(plan, clips)
    log(f"2/5 AI ssenariy: {len(blocks)} blok (" + ", ".join(b["tur"] for b in blocks) + ")")

    pieces, words, marks, chars = build_pieces(blocks, clips, work, sc, brand)
    log(f"3/5 bo'laklar tayyor (diktor: {chars} belgi ElevenLabs)")

    reels = os.path.join(work, "reels")
    if os.path.exists(reels):
        shutil.rmtree(reels)
    zavod.make_project(reels, name)
    mood = str(plan.get("kayfiyat") or "").strip().lower()
    music = pick_music(vdir, mood)
    D = assemble(pieces, work, os.path.join(reels, "assets/source.mp4"), music, sc["musiqa_ovozi"])
    words = [dict(w, i=i) for i, w in enumerate(words)]
    json.dump(words, open(os.path.join(reels, "assets/words.json"), "w"), ensure_ascii=False)
    log(f"4/5 yig'ildi: {D:.1f} s" + (f", musiqa: {os.path.basename(music)} ({mood or '-'})" if music else
                                       ", MUSIQA YO'Q (musiqa/ papkasiga mp3 qo'shing)"))

    phrases = zavod.auto_phrases(words) if words else []
    hook = plan.get("hook") if isinstance(plan.get("hook"), dict) else None
    if hook:
        for f in ("tag", "line1", "line2"):
            if isinstance(hook.get(f), str):
                hook[f] = uzmatn.fix(hook[f])
        hook["dur"] = 2.6
    flashes, last = [], -9.0
    for (at, tur), (_, prev) in zip(marks[1:], marks[:-1]):
        if tur != prev and at - last >= 6 and at > 3:
            flashes.append(round(at, 2)); last = at
    punches = [{"at": round(at, 2), "until": round(at + 1.4, 2), "scale": 1.12} for at, tur in marks if tur == "nutq" and at > 3]
    rplan = {"phrases": phrases, "sections": [], "flashes": flashes, "punches": punches, "broll": []}
    if hook:
        rplan["hook"] = hook
    zavod.add_brand(reels, rplan, cfg, vdir, (cfg.get("zavod") or {}).get("reels_cta", "Obuna bo'lish"), None)
    json.dump(rplan, open(os.path.join(reels, "plan.json"), "w"), ensure_ascii=False, indent=1)

    out_dir = vdir / "tayyor" / name
    if out_dir.exists():
        out_dir = vdir / "tayyor" / f"{name}-{stamp}"
    out_dir.mkdir(parents=True)
    rd = zavod.render(reels, str(out_dir / "reels.mp4"))
    log(f"5/5 reels.mp4 tayyor ({rd:.1f} s)")

    if phrases:
        zavod.write_srt(phrases, words, out_dir / "subtitr.srt")
    with open(out_dir / "ssenariy.txt", "w") as f:
        for i, b in enumerate(blocks):
            if b["tur"] == "nutq":
                f.write(f"{i + 1}. NUTQ (klip {b['klip']}): {b['text']}\n")
            elif b["tur"] == "diktor":
                f.write(f"{i + 1}. DIKTOR: {b['matn']}\n   kadrlar: " +
                        ", ".join(f"klip {s['klip']} {s['boshi']}-{s['oxiri']}s" for s in b["kadrlar"]) + "\n")
            else:
                f.write(f"{i + 1}. LAVHA: " + ", ".join(f"klip {s['klip']} {s['boshi']}-{s['oxiri']}s" for s in b["kadrlar"]) + "\n")
    subprocess.run(["ffmpeg", "-y", "-ss", "1.3", "-i", str(out_dir / "reels.mp4"), "-frames:v", "1", "-q:v", "2",
                    str(out_dir / "muqova.jpg")], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    post = plan.get("post") or {}
    tags = " ".join(post.get("heshteglar") or [])
    with open(out_dir / "post.txt", "w") as f:
        f.write(f"SARLAVHA (YouTube Shorts):\n{post.get('sarlavha', '')}\n\n"
                f"POST MATNI (Instagram / Telegram):\n{post.get('matn', '')}\n\n{tags}\n\n"
                f"---------------- TARGET REKLAMA ----------------\n"
                f"Sarlavha: {post.get('reklama_sarlavha', '')}\n\nMatn:\n{post.get('reklama_matni', '')}\n\n"
                f"Auditoriya: {post.get('auditoriya', '')}\n")
    mins = (time.time() - t0) / 60
    natija = {"nom": out_dir.name, "yaratildi": datetime.datetime.now().isoformat(timespec="seconds"),
              "daqiqa": round(mins, 1), "reels_soniya": round(rd, 1), "reklama": False, "post": post, "hook": hook,
              "ish_papka": work, "manba": "studio", "musiqa": os.path.basename(music) if music else None,
              "diktor_belgi": chars}
    json.dump(natija, open(out_dir / "natija.json", "w"), ensure_ascii=False, indent=1)
    shutil.copy(zavod.LOG, out_dir / "log.txt")
    log(f"TAYYOR: {out_dir} ({mins:.1f} daqiqa)")
    notify.send("Shorts Studio ✅", f"{out_dir.name} tayyor ({mins:.0f} daq). {post.get('sarlavha', '')}", brand)
    return out_dir


def main():
    brand = sys.argv[sys.argv.index("--brand") + 1] if "--brand" in sys.argv else None
    cfg = config.load(brand)
    vdir = config.video_dir(cfg)
    if "--qayta" in sys.argv:
        work = os.path.abspath(sys.argv[sys.argv.index("--qayta") + 1])
        name = re.sub(r"^studio-|-\d{8}-\d{6}$", "", os.path.basename(work))
        process(name, [], cfg, vdir, brand, redo=work)


if __name__ == "__main__":
    main()
