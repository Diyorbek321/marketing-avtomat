"""DaVinci Resolve'ga eksport: Video zavod qilgan montajni tahrirlanadigan timeline qilib beradi.

Natija ~/Movies/DaVinci-montaj/<papka>/ ichida (App Store'dagi Resolve faqat ~/Movies'ni o'qiy oladi):
  montaj.fcpxml   timeline: V1 = asl yozuv jim joylari kesilgan bo'laklar, V2 = grafika (hook, subtitr, outro)
  asl.mp4         ulangan asl yozuv (V1 manbasi)
  oxiri.mp4       oxirgi 3 s ushlab turilgan kadr (outro ostida)
  grafika.mov     shaffof fonli HyperFrames grafikasi (ProRes 4444) + ovoz effektlari/musiqa
  subtitr.srt     subtitrlar alohida
  O'QING.txt      Resolve'da ochish qadamlari

  python -m modules.davinci <tayyor-papka-nomi>
"""
import argparse, json, os, re, shutil, subprocess, sys
from fractions import Fraction
from pathlib import Path
from xml.sax.saxutils import escape as xesc

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import config, notify  # noqa: E402

HF = ["nice", "-n", "10", "npx", "--yes", "hyperframes@0.10.28"]  # past ustuvorlik: render paytida Mac qotmasin
OUT_ROOT = Path.home() / "Movies" / "DaVinci-montaj"
FPS = 30


class DaVinciError(RuntimeError):
    pass


def _probe(p):
    out = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
                                              "stream=codec_type,width,height,r_frame_rate:format=duration",
                                              "-of", "json", str(p)]))
    v = next((s for s in out["streams"] if s["codec_type"] == "video"), {})
    return {"w": v.get("width", 1080), "h": v.get("height", 1920), "fps": Fraction(v.get("r_frame_rate", "30/1")),
            "dur": float(out["format"]["duration"]), "audio": any(s["codec_type"] == "audio" for s in out["streams"])}


def t(sec):
    """Soniya → FCPXML ratsional vaqt (30 fps kadrga yaxlitlangan)."""
    return f"{round(sec * FPS)}/{FPS}s"


def _graphics_project(reels, dst):
    """Reels loyihasining nusxasi: gapiruvchi video olib tashlanadi, fon shaffof bo'ladi."""
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(reels, dst, ignore=shutil.ignore_patterns("source.mp4", "*.mp4"))
    idx = dst / "index.html"
    s = idx.read_text()
    s = re.sub(r'\s*<video id="spk"[^>]*></video>', "", s)
    s = s.replace("background: #000;", "background: transparent;")
    s = re.sub(r'\s*tl\.(fromTo|set)\("#spk-(push|punch)"[^\n]*', "", s)
    idx.write_text(s)
    return dst


def export(papka, brand=None, progress=None):
    say = progress or (lambda m: None)
    cfg = config.load(brand)
    vdir = config.video_dir(cfg)
    tdir = vdir / "tayyor" / papka
    nat = json.load(open(tdir / "natija.json"))
    if nat.get("manba") == "avtovideo":
        raise DaVinciError("Bu video suratga olinmagan (avto-video). DaVinci eksporti faqat Video zavod montajlari uchun.")
    work = Path(nat.get("ish_papka") or "")
    if not work.is_absolute():
        work = vdir / work
    reels = work / "reels"
    joined, segs_f = work / "joined.mp4", reels / "assets" / "segments.json"
    for need in (joined, segs_f, reels / "index.html", reels / "assets" / "source.mp4"):
        if not need.exists():
            raise DaVinciError(f"Ish fayli topilmadi: {need}. Montaj papkasi o'chirilgan bo'lishi mumkin.")
    out = OUT_ROOT / papka
    out.mkdir(parents=True, exist_ok=True)

    say("Asl yozuv nusxalanmoqda…")
    raw = out / "asl.mp4"
    if not raw.exists():
        try:
            os.link(joined, raw)          # bir diskda: joy egallamaydi
        except OSError:
            shutil.copy(joined, raw)
    src = reels / "assets" / "source.mp4"
    sd = _probe(src)["dur"]
    segs = json.load(open(segs_f))
    cut = sum(b - a for a, b in segs)
    tail = max(0.0, sd - cut)
    freeze = out / "oxiri.mp4"
    if tail > 0.2:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{cut:.3f}", "-i", str(src), "-t", f"{tail:.3f}",
                        "-c:v", "libx264", "-crf", "17", "-pix_fmt", "yuv420p", "-c:a", "aac", str(freeze)], check=True)

    say("Shaffof grafika render qilinmoqda (1-3 daqiqa)…")
    gproj = _graphics_project(reels, work / "reels_davinci")
    gfile = out / "grafika.mov"
    r = subprocess.run(HF + ["render", "-w", "3", "--format", "mov", "-o", str(gfile)], cwd=gproj, capture_output=True, text=True, timeout=3600)
    if r.returncode != 0 or not gfile.exists():
        raise DaVinciError("Grafika render xatosi:\n" + (r.stdout + r.stderr)[-1200:])
    for f in ("subtitr.srt",):
        if (tdir / f).exists():
            shutil.copy(tdir / f, out / f)

    say("Timeline yozilmoqda…")
    rp, gp = _probe(raw), _probe(gfile)
    D = cut + tail
    fmt_raw = f'<format id="r2" frameDuration="{Fraction(1) / rp["fps"]}s" width="{rp["w"]}" height="{rp["h"]}"/>'
    assets = [f'<asset id="a1" name="asl" start="0s" duration="{t(rp["dur"])}" hasVideo="1" hasAudio="1" format="r2" '
              f'audioSources="1" audioChannels="2"><media-rep kind="original-media" src="{raw.as_uri()}"/></asset>',
              f'<asset id="a3" name="grafika" start="0s" duration="{t(gp["dur"])}" hasVideo="1" hasAudio="{1 if gp["audio"] else 0}" '
              f'format="r1"><media-rep kind="original-media" src="{gfile.as_uri()}"/></asset>']
    if tail > 0.2:
        assets.append(f'<asset id="a2" name="oxiri" start="0s" duration="{t(tail)}" hasVideo="1" hasAudio="1" format="r1">'
                      f'<media-rep kind="original-media" src="{freeze.as_uri()}"/></asset>')
    spine, off = [], 0.0
    for k, (a, b) in enumerate(segs):
        inner = ""
        if k == 0:  # grafika birinchi klipga bog'lanadi va butun video bo'ylab davom etadi
            inner = f'<asset-clip ref="a3" lane="1" offset="{t(a)}" name="grafika" start="0s" duration="{t(min(D, gp["dur"]))}"/>'
        spine.append(f'<asset-clip ref="a1" offset="{t(off)}" name="asl {k + 1}" start="{t(a)}" duration="{t(b - a)}">{inner}</asset-clip>')
        off += round((b - a) * FPS) / FPS
    if tail > 0.2:
        spine.append(f'<asset-clip ref="a2" offset="{t(off)}" name="oxiri" start="0s" duration="{t(tail)}"/>')
    doc = f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE fcpxml>
<fcpxml version="1.10">
  <resources>
    <format id="r1" name="FFVideoFormat1080x1920p30" frameDuration="1/30s" width="1080" height="1920"/>
    {fmt_raw}
    {chr(10).join("    " + a for a in assets)}
  </resources>
  <library>
    <event name="{xesc(papka)}">
      <project name="{xesc(papka)}">
        <sequence format="r1" duration="{t(D)}" tcStart="0s" tcFormat="NDF" audioLayout="stereo" audioRate="48k">
          <spine>
{chr(10).join("            " + c for c in spine)}
          </spine>
        </sequence>
      </project>
    </event>
  </library>
</fcpxml>
'''
    fx = out / "montaj.fcpxml"
    fx.write_text(doc)
    import xml.dom.minidom
    xml.dom.minidom.parse(str(fx))  # yaroqli XML ekanini tekshirish
    (out / "O'QING.txt").write_text(f"""DaVinci Resolve'da ochish
=========================

1. DaVinci Resolve → yangi bo'sh loyiha (New Project).
2. File → Import → Timeline… → shu papkadagi "montaj.fcpxml" ni tanlang.
3. Oynada ikkalasini belgilang: "Automatically set project settings" va "Automatically import source clips".
   Timeline 1080x1920, 30 fps bo'lib ochiladi.

Timeline tuzilishi:
  V1  asl yozuv: jim joylari kesilgan {len(segs)} ta bo'lak. Kesish nuqtasini surib, istalgan bo'lakni qaytarsa bo'ladi.
  V2  grafika: hook, subtitr, raqamlar va outro (shaffof fon). Kerak bo'lmasa o'chiring yoki ko'rinmas qiling.
  A1  ovoz (asl), A2 ovoz effektlari va musiqa.

Eslatma: Video zavoddagi yaqinlashtirishlar (punch-in) V1 da yo'q, kerak bo'lsa Inspector → Zoom bilan qo'ying.
Ovoz balandligi: zavod -14 LUFS'ga keltirgan, bu yerda asl ovoz. Fairlight'da Normalize qiling.
Eksport: Deliver → Custom → 1080x1920, H.264 → Add to Render Queue → Render All.
""")
    notify.log(f"DaVinci eksport tayyor: {out}", brand)
    return {"papka": str(out), "fcpxml": str(fx), "bolaklar": len(segs), "soniya": round(D, 1)}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("papka")
    ap.add_argument("--brand")
    a = ap.parse_args()
    print(json.dumps(export(a.papka, a.brand, progress=lambda m: print("…", m, flush=True)), ensure_ascii=False))
