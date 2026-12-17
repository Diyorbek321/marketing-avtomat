"""Sifat tekshiruvchi: tayyor video e'longa chiqishidan oldin texnik nazoratdan o'tadi (ffprobe + bitta ffmpeg o'tishi).

Tekshiriladi: o'lcham va nisbat (9:16 Reels yoki 16:9), uzunlik, ovoz bormi, ovoz balandligi (LUFS, true peak),
qora kadrlar, qotib qolgan kadrlar, uzun jimlik, fayl hajmi (Telegram 50 MB chegarasi).

Natija natija.json -> "sifat": {"baho": "yaxshi|ogoh|xato", "xatolar": [...], "ogohlar": [...], "olchov": {...}}
"xato" — videoda aniq nuqson (ovozsiz, buzilgan, juda baland/past). "ogoh" — odam ko'rib qarorga kelsin.
"""
import datetime, json, re, subprocess
from pathlib import Path

from core import config

# ijtimoiy tarmoqlar uchun maqsad: -14 LUFS atrofi (Instagram/YouTube o'zi -14 ga tushiradi)
LUFS_YAXSHI = (-17.5, -11.0)
LUFS_CHEGARA = (-24.0, -8.0)
TP_MAX = -0.5


def _probe(f):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                          "stream=codec_type,width,height,avg_frame_rate:format=duration,size", "-of", "json", str(f)],
                         capture_output=True, text=True, timeout=60)
    if out.returncode != 0:
        raise RuntimeError("ffprobe o'qiy olmadi: " + out.stderr[-300:])
    return json.loads(out.stdout)


def _fps(s):
    try:
        a, b = s.split("/")
        return round(int(a) / int(b), 2) if int(b) else 0
    except (ValueError, AttributeError):
        return 0


def tekshir(video):
    video = Path(video)
    xatolar, ogohlar, m = [], [], {}
    try:
        p = _probe(video)
    except Exception as e:  # noqa: BLE001
        return {"baho": "xato", "xatolar": [str(e)[:200]], "ogohlar": [], "olchov": {}}
    vs = next((s for s in p.get("streams", []) if s.get("codec_type") == "video"), None)
    au = any(s.get("codec_type") == "audio" for s in p.get("streams", []))
    dur = float(p.get("format", {}).get("duration") or 0)
    m.update(soniya=round(dur, 1), mb=round(int(p.get("format", {}).get("size") or 0) / 1e6, 1), ovoz=au)
    if not vs:
        return {"baho": "xato", "xatolar": ["Videoda tasvir oqimi yo'q"], "ogohlar": [], "olchov": m}
    w, h = int(vs.get("width") or 0), int(vs.get("height") or 0)
    m.update(olcham=f"{w}x{h}", fps=_fps(vs.get("avg_frame_rate")))
    vertikal = h > w
    nisbat = w / h if h else 0
    if vertikal and abs(nisbat - 9 / 16) > 0.02:
        ogohlar.append(f"Nisbat 9:16 emas ({w}x{h}): Reels/Shorts'da chetlari kesiladi")
    if not vertikal and abs(nisbat - 16 / 9) > 0.02:
        ogohlar.append(f"Nisbat 16:9 emas ({w}x{h})")
    if min(w, h) < 720:
        ogohlar.append(f"Sifat past: {w}x{h} (kamida 720p tavsiya)")
    if m["fps"] and m["fps"] < 23:
        ogohlar.append(f"Kadr tezligi past: {m['fps']} fps")
    if dur < 5:
        xatolar.append(f"Video juda qisqa: {dur:.1f} s")
    elif vertikal and dur > 180:
        ogohlar.append(f"Shorts uchun uzun: {dur:.0f} s (3 daqiqadan oshmasin)")
    elif vertikal and dur > 90:
        ogohlar.append(f"Reels uchun uzun: {dur:.0f} s (90 s dan qisqa yaxshiroq ko'riladi)")
    if m["mb"] > 49:
        ogohlar.append(f"Fayl {m['mb']} MB: Telegramga siqib yuboriladi")
    if not au:
        xatolar.append("Videoda ovoz yo'q")

    # bitta o'tish: qora kadr, qotgan kadr, ovoz balandligi, jimlik
    cmd = ["ffmpeg", "-hide_banner", "-nostats", "-i", str(video),
           "-vf", "scale=270:-2,blackdetect=d=0.4:pix_th=0.10,freezedetect=n=0.001:d=3"]
    cmd += ["-af", "ebur128=peak=true,silencedetect=n=-45dB:d=2.5"] if au else ["-an"]
    cmd += ["-f", "null", "-"]
    try:
        err = subprocess.run(cmd, capture_output=True, text=True, timeout=600).stderr
    except subprocess.TimeoutExpired:
        err = ""
        ogohlar.append("Chuqur tekshiruv vaqtida tugamadi")

    qora = [(float(a), float(b)) for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", err)]
    qora = [(a, b) for a, b in qora if not (b >= dur - 1.2 and b - a < 2.0)]   # oxiridagi qisqa fade normal
    if qora:
        jami = sum(b - a for a, b in qora)
        m["qora_s"] = round(jami, 1)
        (xatolar if jami > max(2.0, dur * 0.15) else ogohlar).append(
            f"Qora kadr: {jami:.1f} s ({', '.join(f'{a:.1f}-{b:.1f}' for a, b in qora[:3])} s)")
    qot = [float(x) for x in re.findall(r"freeze_duration:\s*([\d.]+)", err)]
    if qot and max(qot) >= 4:
        m["qotgan_s"] = round(sum(qot), 1)
        ogohlar.append(f"Tasvir {max(qot):.1f} s qimirlamay turibdi: zerikarli bo'lishi mumkin")
    if au:
        lufs = re.findall(r"I:\s*(-?[\d.]+) LUFS", err)
        tp = re.findall(r"Peak:\s*(-?[\d.]+|-inf) dBFS", err)
        if lufs:
            L = float(lufs[-1]); m["lufs"] = L
            if L < LUFS_CHEGARA[0] or L > LUFS_CHEGARA[1]:
                xatolar.append(f"Ovoz balandligi noto'g'ri: {L} LUFS (me'yor -14)")
            elif not LUFS_YAXSHI[0] <= L <= LUFS_YAXSHI[1]:
                ogohlar.append(f"Ovoz {'past' if L < -14 else 'baland'}: {L} LUFS (me'yor -14)")
        if tp and tp[-1] != "-inf":
            T = float(tp[-1]); m["true_peak"] = T
            if T > TP_MAX:
                ogohlar.append(f"Ovoz cho'qqisi {T} dBFS: telefonda xirillashi mumkin")
        jim = [float(x) for x in re.findall(r"silence_duration:\s*([\d.]+)", err)]
        if jim:
            m["jimlik_s"] = round(sum(jim), 1)
            if sum(jim) > dur * 0.5:
                xatolar.append(f"Videoning yarmidan ko'pi jim ({sum(jim):.0f} s)")
            elif max(jim) >= 4:
                ogohlar.append(f"{max(jim):.0f} s jimlik bor")
    baho = "xato" if xatolar else "ogoh" if ogohlar else "yaxshi"
    return {"baho": baho, "xatolar": xatolar, "ogohlar": ogohlar, "olchov": m,
            "vaqt": datetime.datetime.now().isoformat(timespec="seconds")}


def video_fayl(folder):
    folder = Path(folder)
    for n in ("reels.mp4", "video.mp4", "uzun.mp4"):
        if (folder / n).exists():
            return folder / n
    vids = sorted(folder.glob("*.mp4"))
    return vids[0] if vids else None


def papka_tekshir(papka, brand=None, saqla=True):
    """tayyor/<papka>/ videosini tekshiradi va natija.json ga yozadi."""
    folder = config.video_dir(config.load(brand)) / "tayyor" / Path(papka).name
    f = video_fayl(folder)
    res = tekshir(f) if f else {"baho": "xato", "xatolar": ["Papkada video fayl yo'q"], "ogohlar": [], "olchov": {}}
    nf = folder / "natija.json"
    if saqla and nf.exists():
        nat = json.load(open(nf))
        nat["sifat"] = res
        json.dump(nat, open(nf, "w"), ensure_ascii=False, indent=1)
    return res


def qisqa(res):
    """Telegram/panel uchun bir qatorli xulosa."""
    if not res:
        return "Sifat: tekshirilmagan"
    m = res.get("olchov", {})
    head = {"yaxshi": "✅ Sifat: yaxshi", "ogoh": "⚠️ Sifat: e'tibor bering", "xato": "❌ Sifat: nuqson bor"}[res["baho"]]
    tafsil = " · ".join(x for x in [m.get("olcham"), f"{m['soniya']} s" if m.get("soniya") else "",
                                    f"{m['lufs']} LUFS" if "lufs" in m else ""] if x)
    lines = [f"{head} ({tafsil})" if tafsil else head] + [f"• {x}" for x in res.get("xatolar", []) + res.get("ogohlar", [])][:5]
    return "\n".join(lines)


if __name__ == "__main__":
    import sys
    print(json.dumps(tekshir(sys.argv[1]), ensure_ascii=False, indent=1))
