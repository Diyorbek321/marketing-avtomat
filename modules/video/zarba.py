"""Musiqa zarbasi (beat): sahna almashishi, effekt va punch-in'larni musiqa ritmiga tushirish.

    from modules.video import zarba
    z = zarba.tahlil("musiqa.m4a")              # {"tempo", "zarbalar": [s...], "kuchli": [s...]}
    off = zarba.eng_yaxshi_boshlanish(z, [5.0, 11.9, 20.9])   # musiqani qayerdan boshlasak, kesimlar zarbaga tushadi
    t2 = zarba.yaqin(z, 11.9, chegara=0.25)      # 11.9 ga eng yaqin zarba (0.25 s ichida bo'lsa), aks holda 11.9

CLI:  python -m modules.video.zarba <musiqa> [kesim1 kesim2 ...]
"""
import bisect
import json
import sys
from functools import lru_cache


@lru_cache(maxsize=16)
def tahlil(path, sr=22050):
    import librosa
    import numpy as np
    import subprocess
    # m4a/mp3 ni ffmpeg o'qiydi (soundfile m4a ni bilmaydi)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    y = np.frombuffer(raw, dtype=np.float32).copy()
    tempo, beats = librosa.beat.beat_track(y=y, sr=sr, units="time")
    onset = librosa.onset.onset_strength(y=y, sr=sr)
    times = librosa.times_like(onset, sr=sr)
    # kuchli zarbalar: shu zarba atrofidagi «zarb kuchi» o'rtachadan baland bo'lganlari (odatda bas/baraban)
    kuch = [float(onset[max(0, min(len(onset) - 1, int(np.searchsorted(times, b))))]) for b in beats]
    chegara = float(np.percentile(kuch, 60)) if kuch else 0
    return {"tempo": float(np.atleast_1d(tempo)[0]), "zarbalar": [round(float(b), 3) for b in beats],
            "kuchli": [round(float(b), 3) for b, k in zip(beats, kuch) if k >= chegara],
            "davom": round(len(y) / sr, 2)}


def yaqin(z, t, chegara=0.25, kuchli=False):
    """t ga eng yaqin zarba; chegaradan uzoq bo'lsa t o'zi qaytadi."""
    arr = z["kuchli" if kuchli else "zarbalar"]
    if not arr:
        return t
    i = bisect.bisect_left(arr, t)
    best = min((arr[j] for j in (i - 1, i) if 0 <= j < len(arr)), key=lambda b: abs(b - t))
    return best if abs(best - t) <= chegara else t


def eng_yaxshi_boshlanish(z, kesimlar, uzunlik=None, qadam=0.01):
    """Musiqani qaysi soniyadan boshlasak, kesimlar kuchli zarbalarga eng yaqin tushadi. -> boshlanish (s)."""
    arr = z["kuchli"] or z["zarbalar"]
    if not arr or not kesimlar:
        return 0.0
    oxir = max(0.0, z["davom"] - (uzunlik or max(kesimlar) + 1))
    best, best_err = 0.0, 1e9
    o = 0.0
    while o <= oxir:
        err = 0.0
        for k in kesimlar:
            t = k + o
            i = bisect.bisect_left(arr, t)
            d = min((abs(arr[j] - t) for j in (i - 1, i) if 0 <= j < len(arr)), default=1)
            err += min(d, 0.3) ** 2
        if err < best_err:
            best, best_err = o, err
        o = round(o + qadam, 3)
    return best


if __name__ == "__main__":
    z = tahlil(sys.argv[1])
    out = {"tempo": round(z["tempo"], 1), "zarba_soni": len(z["zarbalar"]), "kuchli_soni": len(z["kuchli"]), "davom": z["davom"]}
    if len(sys.argv) > 2:
        ks = [float(x) for x in sys.argv[2:]]
        o = eng_yaxshi_boshlanish(z, ks)
        out["boshlanish"] = o
        out["kesimlar"] = [{"kesim": k, "eng_yaqin_zarba": round(yaqin(z, k + o, 1.0, True) - o, 3)} for k in ks]
    print(json.dumps(out, ensure_ascii=False))
