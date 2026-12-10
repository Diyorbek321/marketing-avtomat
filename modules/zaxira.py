"""Kunlik zaxira va tizim salomatligi.

Zaxira (har kuni bir marta, oxirgi 14 tasi saqlanadi): sozlamalar, holat, kontent rejalar, hisobotlar, jurnal,
brend fayllari (logo, intro/outro) va kodning git nusxasi (bundle). Maxfiy kalitlar (maxfiy.json) KIRMAYDI.
Standart joy: iCloud Drive/Marketing-Avtomat-zaxira (Mac buzilsa ham saqlanib qoladi).
  python -m modules.zaxira          # hozir zaxira
"""
import datetime, io, json, os, shutil, subprocess, sys, tarfile, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import config, notify  # noqa: E402

ICLOUD = Path.home() / "Library" / "Mobile Documents" / "com~apple~CloudDocs"
KEEP = 14


def papka(brand=None):
    p = (config.load(brand).get("zaxira") or {}).get("papka") or ""
    if p:
        return Path(os.path.expanduser(p))
    return (ICLOUD / "Marketing-Avtomat-zaxira") if ICLOUD.exists() else (Path.home() / "Marketing-Avtomat-zaxira")


def qil(brand=None):
    dest = papka(brand)
    dest.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M")
    out = dest / f"marketing-zaxira-{stamp}.tar.gz"
    vdir = config.video_dir(config.load(brand))
    with tempfile.TemporaryDirectory() as tmp:
        bundle = Path(tmp) / "kod.bundle"
        if (ROOT / ".git").exists():
            subprocess.run(["git", "-C", str(ROOT), "bundle", "create", str(bundle), "--all"],
                           capture_output=True, check=False)
        with tarfile.open(out.with_suffix(".part"), "w:gz") as tar:
            for f in sorted((ROOT / "data").rglob("*")):
                if f.is_file() and f.name != "maxfiy.json" and not f.name.endswith(".tmp"):
                    tar.add(f, arcname=f"data/{f.relative_to(ROOT / 'data')}")
            if (vdir / "brend").exists():
                for f in (vdir / "brend").iterdir():
                    if f.is_file():
                        tar.add(f, arcname=f"brend/{f.name}")
            if bundle.exists():
                tar.add(bundle, arcname="kod.bundle")
            info = json.dumps({"yaratildi": stamp, "kalitlar": "kiritilmagan: Qo'llanma bo'yicha qayta oling",
                               "tiklash": "Qo'llanma 22-bo'lim"}, ensure_ascii=False).encode()
            ti = tarfile.TarInfo("ZAXIRA.json"); ti.size = len(info); ti.mtime = time.time()
            tar.addfile(ti, io.BytesIO(info))
    os.replace(out.with_suffix(".part"), out)
    old = sorted(dest.glob("marketing-zaxira-*.tar.gz"))[:-KEEP]
    for f in old:
        f.unlink(missing_ok=True)
    size = out.stat().st_size
    config.update_state(lambda s: s.update(zaxira_oxirgi=datetime.datetime.now().isoformat(timespec="seconds"),
                                           zaxira_fayl=str(out), zaxira_hajm=size), brand)
    notify.log(f"Zaxira: {out.name} ({size / 1e6:.1f} MB) -> {dest}", brand)
    return {"fayl": str(out), "hajm_mb": round(size / 1e6, 1), "papka": str(dest)}


def kerakmi(brand=None):
    last = config.state(brand).get("zaxira_oxirgi")
    return not last or last[:10] != datetime.date.today().isoformat()


def salomatlik(brand=None, zavod_ishlayapti=True):
    """Bosh sahifadagi ogohlantirishlar: [{"daraja": "xato"|"ogoh", "matn": ..., "havola": "#..."}]."""
    cfg, st = config.load(brand), config.state(brand)
    out = []
    if not zavod_ishlayapti:
        out.append({"daraja": "xato", "matn": "Video zavod fonda ishlamayapti: yangi videolar montaj qilinmaydi. ornatish.sh ni qayta ishga tushiring.", "havola": "#qollanma"})
    free = shutil.disk_usage(Path.home()).free / 1e9
    if free < 15:
        out.append({"daraja": "xato" if free < 5 else "ogoh", "matn": f"Diskda {free:.0f} GB joy qoldi: render to'xtab qolishi mumkin. Eski videolarni arxivlang.", "havola": "#zavod"})
    last = st.get("zaxira_oxirgi")
    if not last or (datetime.datetime.now() - datetime.datetime.fromisoformat(last)).days >= 2:
        out.append({"daraja": "ogoh", "matn": "Zaxira 2 kundan beri olinmagan.", "havola": "#sozlamalar/zaxira"})
    ob = st.get("ovoz_obuna") or {}
    if ob.get("limit") and ob["limit"] - ob.get("ishlatilgan", 0) < ob["limit"] * 0.1:
        out.append({"daraja": "ogoh", "matn": f"ElevenLabs limiti tugayapti: {ob['limit'] - ob.get('ishlatilgan', 0)} belgi qoldi ({ob.get('yangilanadi', '')} da yangilanadi).", "havola": "#sozlamalar/ovoz"})
    vdir = config.video_dir(cfg)
    day_ago = time.time() - 86400
    errs = [d for d in (vdir / "xato").iterdir() if d.is_dir() and d.stat().st_mtime > day_ago] if (vdir / "xato").exists() else []
    if errs:
        out.append({"daraja": "xato", "matn": f"Oxirgi 24 soatda {len(errs)} ta video montajida xato bo'ldi.", "havola": "#zavod"})
    return out


if __name__ == "__main__":
    print(json.dumps(qil(), ensure_ascii=False))
