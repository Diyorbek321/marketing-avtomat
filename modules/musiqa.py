"""Musiqa kutubxonasi: <video_papka>/musiqa/<kayfiyat>/*.m4a — hamma video turlari shu yerdan tanlaydi.

Qo'shilgan trek bir xil holatga keltiriladi: boshidagi jimlik kesiladi, fon musiqasi balandligi -20 LUFS,
44.1 kHz stereo AAC. Shunda video ichidagi musiqa_ovozi sozlamasi har trekda bir xil eshitiladi.
Faqat litsenziyasi ruxsat bergan (o'zingizniki, royalty-free yoki sotib olingan) musiqa qo'shing.
"""
import json, random, re, subprocess, zlib
from pathlib import Path

from core import config

KAYFIYATLAR = {"energik": "Energik, tez", "iliq": "Iliq, samimiy", "sokin": "Sokin, fon uchun", "tantanali": "Tantanali, natija/bayram"}
EXT = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}


def papka(brand=None):
    d = config.video_dir(config.load(brand)) / "musiqa"
    for k in KAYFIYATLAR:
        (d / k).mkdir(parents=True, exist_ok=True)
    return d


def _treklar(d):
    return sorted(f for f in d.rglob("*") if f.is_file() and f.suffix.lower() in EXT and not f.name.startswith("."))


def tanla(vdir, kayfiyat=None, kalit=None):
    """Kayfiyat papkasidan, bo'sh bo'lsa butun kutubxonadan. kalit berilsa — barqaror tanlov (bir xil video, bir xil trek)."""
    m = Path(vdir) / "musiqa"
    if not m.is_dir():
        return None
    pool = (_treklar(m / kayfiyat) if kayfiyat and (m / kayfiyat).is_dir() else []) or _treklar(m)
    if not pool:
        return None
    if kalit is not None:
        n = kalit if isinstance(kalit, int) else zlib.crc32(str(kalit).encode())
        return str(pool[n % len(pool)])
    return str(random.choice(pool))


def _dur(f):
    try:
        return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                              "-of", "csv=p=0", str(f)], timeout=30).decode().strip())
    except Exception:  # noqa: BLE001
        return 0.0


def qosh(fayl, kayfiyat="iliq", brand=None, nom=None):
    if kayfiyat not in KAYFIYATLAR:
        raise ValueError(f"Kayfiyat: {', '.join(KAYFIYATLAR)}")
    src = Path(fayl)
    slug = re.sub(r"[^a-z0-9]+", "-", (nom or src.stem).lower()).strip("-")[:40] or "trek"
    out = papka(brand) / kayfiyat / f"{slug}.m4a"
    k = 2
    while out.exists():
        out = out.with_name(f"{slug}-{k}.m4a"); k += 1
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vn",
                        "-af", "silenceremove=start_periods=1:start_threshold=-50dB,loudnorm=I=-20:TP=-2:LRA=11",
                        "-ar", "44100", "-ac", "2", "-c:a", "aac", "-b:a", "160k", str(out)],
                       capture_output=True, text=True, timeout=600)
    if r.returncode != 0 or not out.exists():
        out.unlink(missing_ok=True)
        raise RuntimeError("Musiqa o'girilmadi: " + r.stderr[-300:])
    return {"fayl": out.name, "kayfiyat": kayfiyat, "soniya": round(_dur(out), 1)}


def royxat(brand=None):
    d = papka(brand)
    out = {k: [] for k in KAYFIYATLAR}
    for f in _treklar(d):
        k = f.parent.name if f.parent.name in KAYFIYATLAR else "boshqa"
        out.setdefault(k, []).append({"fayl": f.name, "soniya": round(_dur(f), 1)})
    return {"kayfiyatlar": KAYFIYATLAR, "treklar": out, "jami": sum(len(v) for v in out.values())}


def ochir(kayfiyat, fayl, brand=None):
    f = papka(brand) / kayfiyat / Path(fayl).name
    if f.exists():
        f.unlink()
        return True
    return False


if __name__ == "__main__":
    import sys
    if len(sys.argv) >= 3:
        print(qosh(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None))
    print(json.dumps(royxat(sys.argv[3] if len(sys.argv) > 3 else None), ensure_ascii=False, indent=1))
