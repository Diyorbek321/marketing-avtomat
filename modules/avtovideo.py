"""Avto-video: suratga olmasdan, haqiqiy ma'lumotdan tayyor Reels (9:16) yasaydi.

Manbalar (raqam qo'lda yozilmaydi):
  * sayt ochiq API (Eduly /api/public): natijalar, ustozlar. Bu ma'lumot saytda allaqachon e'lon qilingan.
  * faktlar fayli (markaz-malumot.json): kurslar, qabul ochiq guruhlar, jadval, narx, o'quvchilar soni.
    Fayl eskirgan bo'lsa (avtovideo.faktlar_max_kun), shu fayldan olinadigan videolar YASALMAYDI.

Shablonlar:  natija · natijalar · ustoz · qabul · raqamlar
Natija: tayyor/<papka>/ (reels.mp4, muqova.jpg, post.txt, natija.json) — Video zavod chiqargan videolar kabi,
shuning uchun YouTube navbati, Meta qoralama va AI Office ular bilan ham ishlaydi.

  python -m modules.avtovideo --royxat
  python -m modules.avtovideo --yasash natija:13
  python -m modules.avtovideo --avto           (rejalashtiruvchi chaqiradi)
"""
import argparse, datetime, html, json, os, re, shutil, subprocess, sys, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import ai, config, notify, xarajat  # noqa: E402
from core import brand as brandctx  # noqa: E402

HF = ["nice", "-n", "10", "npx", "--yes", "hyperframes@0.10.28"]  # past ustuvorlik: render paytida Mac qotmasin
SFX = Path(__file__).resolve().parent / "video" / "sfx"
RED, INK, PAPER, MUTED = "#c8161f", "#141414", "#f5f1ea", "#6b6460"


def ranglar(cfg):
    """Sahna CSS'lari modul darajasidagi ranglarni o'qiydi: render boshida brend vizualini qo'yamiz."""
    global RED, INK, PAPER, MUTED, TAG_CSS
    v = cfg.get("vizual") or {}
    RED, INK, PAPER, MUTED = v.get("asosiy", RED), v.get("matn", INK), v.get("fon", PAPER), v.get("xira", MUTED)
    TAG_CSS = TAG_CSS_T.format(RED=RED)
W, H = 1080, 1920
TURLAR = {"dars": "Animatsion mini-dars", "natija": "O'quvchi natijasi", "natijalar": "Natijalar jamlanmasi", "ustoz": "Ustoz bilan tanishuv",
          "qabul": "Guruhga qabul", "raqamlar": "Markaz raqamlarda", "maslahat": "Mavzu bo'yicha foydali video"}


class AvtoVideoError(RuntimeError):
    pass


def esc(s):
    return html.escape(str(s or ""), quote=True)


def fit(text, max_px, width=768, k=0.58, min_px=40):
    """Matn bitta qatorga sig'adigan shrift o'lchami (taxminiy, Inter/League Gothic uchun k)."""
    n = max(1, len(str(text)))
    return int(max(min_px, min(max_px, width / (k * n))))


# ---------------------------------------------------------------- ma'lumot
def _public(path, brand=None):
    url = config.load(brand)["eduly"]["api_url"].rstrip("/") + "/api/public/" + path
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "marketing-avtomat"})
    with urllib.request.urlopen(req, timeout=30) as r:
        d = json.load(r)
    return d.get("data", d) if isinstance(d, dict) else d


def facts(brand=None):
    cfg = config.load(brand)
    try:
        d = json.load(open(os.path.expanduser(cfg.get("faktlar_fayli", ""))))
    except (OSError, json.JSONDecodeError, TypeError):
        return {}, None
    day = d.get("avto", {}).get("yangilandi")
    age = (datetime.date.today() - datetime.date.fromisoformat(day)).days if day else None
    return d, age


def _fresh_facts(brand=None):
    d, age = facts(brand)
    lim = int(config.load(brand)["avtovideo"].get("faktlar_max_kun", 30))
    if not d:
        raise AvtoVideoError("Faktlar fayli topilmadi (Sozlamalar → Brend).")
    if age is None or age > lim:
        raise AvtoVideoError(f"Faktlar fayli {age} kun oldin yangilangan (chegara {lim} kun). Eski raqam bilan video "
                             "chiqarilmaydi: Avto-video → 'Faktlarni yangilash' tugmasini bosing.")
    return d


def _schedule(jadvallar):
    """'Juft kunlar (Sesh-Pay-Shan) 14:00-15:30' → {'Sesh · Pay · Shan': ['14:00', ...]}"""
    out = {}
    for s in jadvallar or []:
        m = re.match(r"^(Juft|Toq) kunlar \(([^)]+)\) (\d{1,2}:\d{2})-(\d{1,2}:\d{2})$", s.strip())
        if not m:
            continue
        days = " · ".join(m.group(2).split("-"))
        out.setdefault(days, set()).add(m.group(3).zfill(5))
    return {k: sorted(v)[:5] for k, v in out.items()}


def candidates(brand=None):
    """Yasash mumkin bo'lgan barcha videolar: [{kalit, tur, nom, izoh, ...}]. Xato bo'lsa — 'xato' maydoni."""
    cfg = config.load(brand)
    if cfg.get("soha") != "talim" or not cfg["eduly"].get("api_url"):
        # sayt (Eduly) va faktlar fayli faqat o'quv markazida: boshqa biznes «Mavzu bo'yicha video» rejimidan foydalanadi
        return {"royxat": [], "xatolar": [], "faktlar_yoshi_kun": None, "faktlar_chegara_kun": None, "talim": False}
    done = config.state(brand).get("avtovideo_qilingan", {})
    out, errors = [], []
    month = datetime.date.today().strftime("%Y-%m")
    try:
        res = [r for r in _public("results", brand) if r.get("is_active", True)]
        for r in sorted(res, key=lambda x: -x["id"]):
            out.append({"kalit": f"natija:{r['id']}", "tur": "natija", "nom": f"{r['student_name']} — {r.get('exam_type') or ''} {r.get('score') or ''}".strip(),
                        "izoh": "saytdagi natija", "data": r})
        if len(res) >= 2:
            ids = ",".join(str(r["id"]) for r in sorted(res, key=lambda x: x["id"]))
            out.append({"kalit": f"natijalar:{ids}", "tur": "natijalar", "nom": f"{len(res)} ta natija jamlanmasi",
                        "izoh": "saytdagi natijalar", "data": res})
    except Exception as e:  # noqa: BLE001
        errors.append(f"Saytdan natijalar olinmadi: {e}")
    try:
        for t in _public("teachers", brand):
            if t.get("is_active", True) and t.get("photo_url"):
                out.append({"kalit": f"ustoz:{t['id']}", "tur": "ustoz", "nom": f"{t['name']} — {t.get('subject') or ''}",
                            "izoh": "saytdagi ustoz", "data": t})
    except Exception as e:  # noqa: BLE001
        errors.append(f"Saytdan ustozlar olinmadi: {e}")
    d, age = facts(brand)
    lim = int(cfg["avtovideo"].get("faktlar_max_kun", 30))
    stale = age is None or age > lim
    for f in d.get("avto", {}).get("filiallar", []):
        for c in f.get("kurslar", []):
            if c.get("qabul_ochiq_guruh", 0) > 0 and _schedule(c.get("jadvallar")):
                out.append({"kalit": f"qabul:{f['id']}:{c['nom']}:{month}", "tur": "qabul", "nom": f"{c['nom']} — {f['nom']}",
                            "izoh": f"{c['qabul_ochiq_guruh']} ta guruhga qabul ochiq", "eskirgan": stale,
                            "data": {"filial": f["nom"], **c}})
    if d.get("avto", {}).get("filiallar"):
        out.append({"kalit": f"raqamlar:{month}", "tur": "raqamlar", "nom": f"Markaz raqamlarda ({month})",
                    "izoh": "faktlar faylidan", "eskirgan": stale, "data": d["avto"]})
    try:
        from modules import kontent
        today = datetime.date.today().isoformat()
        for plan in kontent.list_plans(brand)[:2]:
            for i, day in enumerate(plan.get("kunlar", [])):
                if day.get("tur") == "MINI-DARS" and day.get("sana", today) >= today:
                    out.append({"kalit": f"dars:{plan.get('hafta')}:{i}", "tur": "dars", "nom": day.get("mavzu", ""),
                                "izoh": f"{day.get('yonalish', '')} · kontent reja {day.get('sana', '')}", "data": day})
    except Exception as e:  # noqa: BLE001
        errors.append(f"Kontent reja o'qilmadi: {e}")
    for c in out:
        c["qilingan"] = done.get(c["kalit"])
        c["tur_nomi"] = TURLAR[c["tur"]]
    return {"royxat": out, "xatolar": errors, "faktlar_yoshi_kun": age, "faktlar_chegara_kun": lim}


# ---------------------------------------------------------------- sahnalar
def _scene(sid, dur, css, body, js):
    return sid, dur, f'''<template>
  <style>
    #root {{ position: absolute; inset: 0; }}
{FONT_FACES if "SS-KO" in css else ""}
{css}
  </style>
  <div id="root" data-composition-id="{sid}" data-width="{W}" data-height="{H}">
{body}
  </div>
  <script>
    const tl = gsap.timeline({{ paused: true }});
{js}
    window.__timelines["{sid}"] = tl;
  </script>
</template>
'''


TAG_CSS_T = '''display: inline-block; background: {RED}; color: #fff; font-family: "Inter"; font-weight: 900;
      font-size: 40px; padding: 10px 26px; border-radius: 12px; letter-spacing: .06em;'''
TAG_CSS = TAG_CSS_T.format(RED=RED)


def sc_hook(sid, dur, tag, big, sub, big_color=INK, big_font="Inter", big_max=150, frame0=True):
    """Ilmoq: yorliq + katta so'z + izoh. Katta so'z 0-kadrdayoq ko'rinadi (muqova)."""
    k = 0.42 if big_font == "League Gothic" else 0.62
    big = str(big)
    if "\n" not in big and len(big) > 13 and " " in big:
        ws = big.split(" ")
        cut = min(range(1, len(ws)), key=lambda i: abs(len(" ".join(ws[:i])) - len(" ".join(ws[i:]))))
        big = " ".join(ws[:cut]) + "\n" + " ".join(ws[cut:])
    lines = [ln for ln in big.split("\n") if ln.strip()]
    size = min(fit(ln, big_max, 840, k) for ln in lines)
    big_html = "".join(f'<div class="{sid}-bl">{esc(ln)}</div>' for ln in lines)
    block = 70 + 40 + size * 0.92 * len(lines) + 34 + 60
    top = int(max(310, 300 + (900 - block) / 2))
    css = f'''    #{sid}-box {{ position: absolute; left: 120px; width: 768px; top: {top}px; text-align: center; }}
    #{sid}-tag {{ {TAG_CSS} }}
    .{sid}-bl {{ font-family: "{big_font}"; font-weight: 900; font-size: {size}px; line-height: .92; color: {big_color};
      letter-spacing: {"0" if big_font == "League Gothic" else "-0.04em"}; }}
    #{sid}-big {{ margin-top: 40px; }}
    #{sid}-sub {{ margin-top: 34px; font-family: "Inter"; font-weight: 700; font-size: {fit(sub, 54, 768, 0.55)}px; color: {MUTED}; }}
    #{sid}-bar {{ position: absolute; left: 404px; width: 200px; top: {int(top + block + 50)}px; height: 12px; border-radius: 6px; background: {RED}; }}'''
    body = f'''    <div id="{sid}-box" class="clip" data-start="0" data-duration="{dur}">
      <div id="{sid}-tag">{esc(tag)}</div>
      <div id="{sid}-big">{big_html}</div>
      <div id="{sid}-sub">{esc(sub)}</div>
    </div>
    <div id="{sid}-bar" class="clip" data-start="0" data-duration="{dur}" data-layout-ignore></div>'''
    js = f'''    tl.fromTo("#{sid}-big", {{ scale: {1.12 if frame0 else 0.7}, opacity: {1 if frame0 else 0} }}, {{ scale: 1, opacity: 1, duration: 0.6, ease: "power3.out" }}, 0);
    tl.fromTo("#{sid}-tag", {{ y: {-12 if frame0 else -30}, opacity: {1 if frame0 else 0} }}, {{ y: 0, opacity: 1, duration: 0.35, ease: "back.out(2)" }}, 0);
    tl.fromTo("#{sid}-sub", {{ y: {12 if frame0 else 30}, opacity: {1 if frame0 else 0} }}, {{ y: 0, opacity: 1, duration: 0.4, ease: "power2.out" }}, 0);
    tl.fromTo("#{sid}-bar", {{ scaleX: 0 }}, {{ scaleX: 1, duration: 0.5, ease: "power2.inOut" }}, 0.5);
    tl.to("#{sid}-box", {{ y: -40, opacity: 0, duration: 0.25, ease: "power2.in" }}, {dur - 0.3:.2f});'''
    return _scene(sid, dur, css, body, js)


def sc_photo(sid, dur, img, img_wh, title, chip, note=""):
    """Rasm kartasi (rasm nisbatiga moslanadi, kesilmaydi) + ism + yorliq."""
    iw, ih = img_wh
    maxw, maxh = 760, 700 if note else 760
    s = min(maxw / iw, maxh / ih)
    fw, fh = int(iw * s), int(ih * s)
    left = (W - fw) // 2
    top = 300
    y_title = top + fh + 40
    css = f'''    #{sid}-card {{ position: absolute; left: {left}px; top: {top}px; width: {fw}px; height: {fh}px; border-radius: 34px;
      overflow: hidden; background: #fff; box-shadow: 0 30px 70px rgba(20,20,20,.22); }}
    #{sid}-img {{ position: absolute; left: 0; top: 0; width: {fw}px; height: {fh}px; object-fit: cover; }}
    #{sid}-txt {{ position: absolute; left: 120px; width: 768px; top: {y_title}px; text-align: center; }}
    #{sid}-title {{ font-family: "Inter"; font-weight: 900; font-size: {fit(title, 72, 768, 0.6)}px; line-height: 1; color: {INK}; letter-spacing: -0.03em; }}
    #{sid}-chip {{ margin-top: 18px; {TAG_CSS} font-size: {fit(chip, 40, 760, 0.62, 28)}px; }}
    #{sid}-note {{ margin-top: 16px; font-family: "Inter"; font-weight: 700; font-size: 34px; line-height: 1.2; color: {MUTED}; }}'''
    body = f'''    <div id="{sid}-card" class="clip" data-start="0" data-duration="{dur}">
      <img id="{sid}-img" src="{esc(img)}" alt="" />
    </div>
    <div id="{sid}-txt" class="clip" data-start="0" data-duration="{dur}">
      <div id="{sid}-title">{esc(title)}</div>
      <div id="{sid}-chip">{esc(chip)}</div>
      {f'<div id="{sid}-note">{esc(note)}</div>' if note else ""}
    </div>'''
    js = f'''    tl.fromTo("#{sid}-img", {{ y: 120, opacity: 0, scale: 1.0 }}, {{ y: 0, opacity: 1, duration: 0.5, ease: "power3.out" }}, 0);
    tl.fromTo("#{sid}-img", {{ scale: 1.0 }}, {{ scale: 1.06, duration: {dur - 0.5:.2f}, ease: "none" }}, 0.5);
    tl.fromTo("#{sid}-title", {{ y: 40, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.4, ease: "power3.out" }}, 0.35);
    tl.fromTo("#{sid}-chip", {{ scale: 0.6, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.35, ease: "back.out(2.2)" }}, 0.6);
    {f'tl.fromTo("#{sid}-note", {{ opacity: 0 }}, {{ opacity: 1, duration: 0.4 }}, 0.9);' if note else ""}
    tl.to(["#{sid}-img", "#{sid}-txt"], {{ opacity: 0, duration: 0.25, ease: "power2.in" }}, {dur - 0.3:.2f});'''
    return _scene(sid, dur, css, body, js)


def sc_schedule(sid, dur, rows, extra):
    """Jadval: har qatorda kunlar va soat chiplari; pastda narx/joy kabi qo'shimcha qatorlar."""
    blocks = []
    for k, (days, times) in enumerate(rows.items()):
        chips = "".join(f'<span class="{sid}-t">{esc(t)}</span>' for t in times)
        blocks.append(f'<div class="{sid}-row" id="{sid}-r{k}"><div class="{sid}-d">{esc(days)}</div><div class="{sid}-ts">{chips}</div></div>')
    nchip = sum(max(1, (len(t) + 3) // 4) for t in rows.values())
    top = int(max(310, 300 + (900 - (110 + len(rows) * 190 + (nchip > 8) * 90 + len(extra) * 90)) / 2))
    ex = "".join(f'<div class="{sid}-x {"hot" if hot else ""}" id="{sid}-x{k}">{esc(t)}</div>' for k, (t, hot) in enumerate(extra))
    css = f'''    #{sid}-box {{ position: absolute; left: 120px; width: 768px; top: {top}px; }}
    #{sid}-h {{ font-family: "Inter"; font-weight: 900; font-size: 78px; color: {INK}; letter-spacing: -0.03em; margin-bottom: 26px; }}
    .{sid}-row {{ background: #fff; border-radius: 26px; padding: 24px 28px; margin-bottom: 20px; box-shadow: 0 14px 34px rgba(20,20,20,.08); }}
    .{sid}-d {{ font-family: "Inter"; font-weight: 700; font-size: 44px; color: {MUTED}; margin-bottom: 14px; }}
    .{sid}-ts {{ display: flex; flex-wrap: wrap; gap: 12px; }}
    .{sid}-t {{ font-family: "Inter"; font-weight: 900; font-size: 56px; color: {INK}; background: {PAPER}; border: 3px solid {INK};
      border-radius: 14px; padding: 6px 16px; }}
    .{sid}-x {{ font-family: "Inter"; font-weight: 900; font-size: 60px; color: {INK}; margin-top: 18px; letter-spacing: -0.02em; }}
    .{sid}-x.hot {{ color: {RED}; }}'''
    body = f'''    <div id="{sid}-box" class="clip" data-start="0" data-duration="{dur}">
      <div id="{sid}-h">Dars jadvali</div>
      {"".join(blocks)}
      {ex}
    </div>'''
    js = [f'    tl.fromTo("#{sid}-h", {{ x: -60, opacity: 0 }}, {{ x: 0, opacity: 1, duration: 0.4, ease: "power3.out" }}, 0);']
    for k in range(len(rows)):
        js.append(f'    tl.fromTo("#{sid}-r{k}", {{ y: 60, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.45, ease: "power3.out" }}, {0.25 + 0.3 * k:.2f});')
    for k in range(len(extra)):
        js.append(f'    tl.fromTo("#{sid}-x{k}", {{ scale: 0.8, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.35, ease: "back.out(2)" }}, {0.9 + 0.3 * len(rows) + 0.35 * k:.2f});')
    js.append(f'    tl.to("#{sid}-box", {{ opacity: 0, duration: 0.25 }}, {dur - 0.3:.2f});')
    return _scene(sid, dur, css, body, "\n".join(js))


def sc_stats(sid, dur, stats):
    """Raqamlar: katta qizil son (0 dan sanaydi) + izoh."""
    rows = "".join(f'<div class="{sid}-row" id="{sid}-r{k}"><div class="{sid}-n" id="{sid}-n{k}">{n}</div><div class="{sid}-l">{esc(lbl)}</div></div>'
                   for k, (n, lbl) in enumerate(stats))
    top = int(max(310, 300 + (900 - len(stats) * 230) / 2))
    css = f'''    #{sid}-box {{ position: absolute; left: 120px; width: 768px; top: {top}px; }}
    .{sid}-row {{ display: flex; align-items: baseline; gap: 26px; margin-bottom: 34px; }}
    .{sid}-n {{ font-family: "League Gothic"; font-size: 230px; line-height: .85; color: {RED}; min-width: 330px; text-align: right; }}
    .{sid}-l {{ font-family: "Inter"; font-weight: 900; font-size: 52px; line-height: 1.02; color: {INK}; letter-spacing: -0.03em; }}'''
    body = f'''    <div id="{sid}-box" class="clip" data-start="0" data-duration="{dur}">
      {rows}
    </div>'''
    js = []
    for k, (n, _) in enumerate(stats):
        t0 = 0.2 + 0.7 * k
        js.append(f'    tl.fromTo("#{sid}-r{k}", {{ x: -80, opacity: 0 }}, {{ x: 0, opacity: 1, duration: 0.4, ease: "power3.out" }}, {t0:.2f});')
        js.append(f'    {{ const o = {{ v: 0 }}, el = document.querySelector("#{sid}-n{k}"); '
                  f'tl.fromTo(o, {{ v: 0 }}, {{ v: {int(n)}, duration: 1.1, ease: "power2.out", onUpdate: () => {{ el.textContent = Math.round(o.v); }} }}, {t0:.2f}); }}')
    js.append(f'    tl.to("#{sid}-box", {{ opacity: 0, duration: 0.25 }}, {dur - 0.3:.2f});')
    return _scene(sid, dur, css, body, "\n".join(js))


def cta_qatorlar(cfg, free_trial=True):
    """CTA kartasidagi 2 qator: ta'limda «BEPUL SINOV DARSIGA / YOZILING», boshqa sohada brend CTA'sidan."""
    if cfg.get("soha") == "talim":
        return ("BEPUL SINOV DARSIGA" if free_trial else "SINOV DARSIGA"), "YOZILING"
    ws = (cfg["cta"].get("qisqa") or cfg["cta"].get("asosiy") or "Biz bilan bog'laning").upper().split()
    return (" ".join(ws[:-1]), ws[-1]) if len(ws) > 1 else ("", ws[0])


def cta_ovoz(cfg, free_trial=True):
    if cfg.get("soha") == "talim":
        return "Bepul sinov darsiga yoziling!" if free_trial else "Sinov darsiga yoziling!"
    return cfg["cta"].get("ovozli") or cfg["cta"].get("asosiy") or "Biz bilan bog'laning!"


def sc_cta(sid, dur, lead, cfg, free_trial=True):
    l1, l2 = cta_qatorlar(cfg, free_trial)
    css = f'''    #{sid}-box {{ position: absolute; left: 120px; width: 768px; top: 430px; text-align: center; }}
    #{sid}-lead {{ font-family: "Inter"; font-weight: 700; font-size: {fit(lead, 50, 768, 0.55)}px; color: {MUTED}; margin-bottom: 30px; }}
    #{sid}-l1 {{ font-family: "Inter"; font-weight: 900; font-size: {fit(l1 or "-", 92, 768, 0.66)}px; line-height: 1; color: {INK}; letter-spacing: -0.04em; }}
    #{sid}-l2 {{ font-family: "League Gothic"; font-size: {fit(l2, 230, 768, 0.42)}px; line-height: .9; color: {RED}; }}
    #{sid}-ph {{ display: inline-block; margin-top: 40px; font-family: "Inter"; font-weight: 900; font-size: 64px; color: #fff;
      background: {INK}; border-radius: 999px; padding: 18px 44px; letter-spacing: -0.02em; }}
    #{sid}-ig {{ margin-top: 30px; font-family: "Inter"; font-weight: 700; font-size: 46px; color: {INK}; }}'''
    body = f'''    <div id="{sid}-box" class="clip" data-start="0" data-duration="{dur}">
      <div id="{sid}-lead">{esc(lead)}</div>
      <div id="{sid}-l1">{l1}</div>
      <div id="{sid}-l2">{esc(l2)}</div>
      <div id="{sid}-ph">{esc(cfg.get("telefon", "") or cfg.get("username", ""))}</div>
      {f'<div id="{sid}-ig">Direct: {esc(cfg["username"])}</div>' if cfg.get("username") and cfg.get("telefon") else ""}
    </div>'''
    js = f'''    tl.fromTo("#{sid}-lead", {{ opacity: 0, y: 20 }}, {{ opacity: 1, y: 0, duration: 0.35 }}, 0);
    tl.fromTo("#{sid}-l1", {{ opacity: 0, y: 40 }}, {{ opacity: 1, y: 0, duration: 0.4, ease: "power3.out" }}, 0.2);
    tl.fromTo("#{sid}-l2", {{ scale: 1.6, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.45, ease: "power4.out" }}, 0.45);
    tl.fromTo("#{sid}-ph", {{ scale: 0.7, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.4, ease: "back.out(2)" }}, 0.9);
    tl.to("#{sid}-ph", {{ scale: 1.05, duration: 0.5, ease: "sine.inOut", yoyo: true, repeat: 3 }}, 1.4);
    {f'tl.fromTo("#{sid}-ig", {{ opacity: 0 }}, {{ opacity: 1, duration: 0.4 }}, 1.2);' if cfg.get("username") and cfg.get("telefon") else ""}'''
    return _scene(sid, dur, css, body, js)

FONT_STACK = '"Inter", "SS-KO", "SS-ZH", "SS-AR", sans-serif'
# Lotin bo'lmagan yozuvlar (koreys, xitoy, arab) shu Mac'dagi tizim shriftlaridan olinadi
FONT_FACES = """    @font-face { font-family: "SS-KO"; src: local("Apple SD Gothic Neo"), local("AppleSDGothicNeo-Regular"); }
    @font-face { font-family: "SS-ZH"; src: local("PingFang SC"), local("PingFangSC-Regular"); }
    @font-face { font-family: "SS-AR"; src: local("Geeza Pro"), local("GeezaPro"); }"""


def sc_rule(sid, dur, label, title, text):
    css = f"""    #{sid}-box {{ position: absolute; left: 120px; width: 768px; top: 420px; text-align: center; }}
    #{sid}-lb {{ {TAG_CSS} }}
    #{sid}-t {{ margin-top: 34px; font-family: "League Gothic", {FONT_STACK}; font-size: {fit(title, 230, 768, 0.42)}px; line-height: .9; color: {RED}; }}
    #{sid}-x {{ margin-top: 30px; font-family: {FONT_STACK}; font-weight: 700; font-size: {54 if len(text) < 70 else 46}px; line-height: 1.2; color: {INK}; }}"""
    body = f"""    <div id="{sid}-box" class="clip" data-start="0" data-duration="{dur}">
      <div id="{sid}-lb">{esc(label)}</div>
      <div id="{sid}-t" dir="auto">{esc(title)}</div>
      <div id="{sid}-x">{esc(text)}</div>
    </div>"""
    js = f"""    tl.fromTo("#{sid}-lb", {{ y: -20, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.3 }}, 0);
    tl.fromTo("#{sid}-t", {{ scale: 1.4, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.45, ease: "power4.out" }}, 0.15);
    tl.fromTo("#{sid}-x", {{ y: 40, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.4, ease: "power3.out" }}, 0.6);
    tl.to("#{sid}-t", {{ scale: 1.06, duration: {max(0.5, dur - 1.0):.2f}, ease: "sine.inOut" }}, 0.6);
    tl.to("#{sid}-box", {{ opacity: 0, duration: 0.25 }}, {dur - 0.3:.2f});"""
    return _scene(sid, dur, css, body, js)


def read_time(*texts, base=3.0):
    """Ekrandagi matnni o'qib ulgurish uchun soniya (taxminan 3.5 so'z/soniya + 1.2 s)."""
    words = sum(len(str(t).split()) for t in texts if t)
    return round(max(base, 1.2 + words / 3.5), 1)


def _mark(text, word):
    t = esc(text)
    w = esc(word or "")
    if w and w.lower() in t.lower():
        i = t.lower().index(w.lower())
        return t[:i] + f'<span class="mk">{t[i:i + len(w)]}</span>' + t[i + len(w):]
    return t


def sc_example(sid, dur, src, tr, mark):
    css = f"""    #{sid}-box {{ position: absolute; left: 120px; width: 768px; top: 470px; }}
    #{sid}-lb {{ font-family: "Inter"; font-weight: 900; font-size: 36px; letter-spacing: .14em; color: {MUTED}; margin-bottom: 20px; }}
    #{sid}-card {{ background: #fff; border-radius: 30px; padding: 44px 40px; box-shadow: 0 24px 60px rgba(20,20,20,.12); border-left: 14px solid {RED}; }}
    #{sid}-s {{ font-family: {FONT_STACK}; font-weight: 900; font-size: {64 if len(src) < 40 else 52}px; line-height: 1.15; color: {INK}; letter-spacing: -0.02em; }}
    #{sid}-s .mk {{ background: {RED}; color: #fff; padding: 0 12px; border-radius: 10px; }}
    #{sid}-tr {{ margin-top: 26px; font-family: {FONT_STACK}; font-weight: 700; font-size: 44px; line-height: 1.25; color: {MUTED}; }}"""
    body = f"""    <div id="{sid}-box" class="clip" data-start="0" data-duration="{dur}">
      <div id="{sid}-lb">MISOL</div>
      <div id="{sid}-card"><div id="{sid}-s" dir="auto">{_mark(src, mark)}</div><div id="{sid}-tr">{esc(tr)}</div></div>
    </div>"""
    js = f"""    tl.fromTo("#{sid}-card", {{ x: 200, opacity: 0 }}, {{ x: 0, opacity: 1, duration: 0.45, ease: "power3.out" }}, 0);
    tl.fromTo("#{sid}-lb", {{ opacity: 0 }}, {{ opacity: 1, duration: 0.3 }}, 0.1);
    tl.fromTo("#{sid}-s .mk", {{ scale: 0.6 }}, {{ scale: 1, duration: 0.35, ease: "back.out(3)" }}, 0.7);
    tl.fromTo("#{sid}-tr", {{ y: 20, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.4 }}, 1.1);
    tl.to("#{sid}-card", {{ scale: 1.03, duration: {max(0.5, dur - 1.6):.2f}, ease: "sine.inOut" }}, 1.2);
    tl.to("#{sid}-box", {{ opacity: 0, x: -120, duration: 0.25, ease: "power2.in" }}, {dur - 0.3:.2f});"""
    return _scene(sid, dur, css, body, js)


def sc_compare(sid, dur, a_lbl, a, b_lbl, b):
    css = f"""    #{sid}-box {{ position: absolute; left: 120px; width: 768px; top: 380px; }}
    .{sid}-c {{ border-radius: 30px; padding: 34px 36px; text-align: center; }}
    #{sid}-a {{ background: #fff; box-shadow: 0 20px 50px rgba(20,20,20,.1); }}
    #{sid}-b {{ background: {INK}; }}
    .{sid}-l {{ font-family: "Inter"; font-weight: 900; font-size: 36px; letter-spacing: .1em; color: {MUTED}; }}
    .{sid}-w {{ margin-top: 10px; font-family: "League Gothic", {FONT_STACK}; font-size: 150px; line-height: .95; }}
    #{sid}-a .{sid}-w {{ color: {RED}; }} #{sid}-b .{sid}-w {{ color: #fff; }} #{sid}-b .{sid}-l {{ color: #bdb6b0; }}
    #{sid}-vs {{ width: 120px; height: 120px; margin: -26px auto; position: relative; z-index: 2; border-radius: 60px; background: {RED}; color: #fff;
      font-family: "League Gothic"; font-size: 64px; display: flex; align-items: center; justify-content: center; }}"""
    body = f"""    <div id="{sid}-box" class="clip" data-start="0" data-duration="{dur}" data-layout-allow-overlap>
      <div id="{sid}-a" class="{sid}-c"><div class="{sid}-l">{esc(a_lbl)}</div><div class="{sid}-w" dir="auto" style="font-size:{fit(a, 150, 760, 0.42)}px">{esc(a)}</div></div>
      <div id="{sid}-vs">VS</div>
      <div id="{sid}-b" class="{sid}-c"><div class="{sid}-l">{esc(b_lbl)}</div><div class="{sid}-w" dir="auto" style="font-size:{fit(b, 150, 760, 0.42)}px">{esc(b)}</div></div>
    </div>"""
    js = f"""    tl.fromTo("#{sid}-a", {{ y: -120, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.45, ease: "power3.out" }}, 0);
    tl.fromTo("#{sid}-b", {{ y: 120, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.45, ease: "power3.out" }}, 0.25);
    tl.fromTo("#{sid}-vs", {{ scale: 0, rotation: -90 }}, {{ scale: 1, rotation: 0, duration: 0.4, ease: "back.out(2.5)" }}, 0.6);
    tl.to("#{sid}-box", {{ opacity: 0, duration: 0.25 }}, {dur - 0.3:.2f});"""
    return _scene(sid, dur, css, body, js)


def sc_quiz(sid, dur, question, options, answer, reveal=2.8):
    opts = "".join(f'<div class="{sid}-o" id="{sid}-o{k}"><span class="{sid}-k">{"AB"[k]}</span><span dir="auto">{esc(o)}</span></div>'
                   for k, o in enumerate(options[:2]))
    css = f"""    #{sid}-box {{ position: absolute; left: 120px; width: 768px; top: 380px; }}
    #{sid}-lb {{ {TAG_CSS} }}
    #{sid}-q {{ margin: 28px 0 34px; font-family: {FONT_STACK}; font-weight: 900; font-size: {60 if len(question) < 45 else 50}px; line-height: 1.15; color: {INK}; letter-spacing: -0.02em; }}
    .{sid}-o {{ display: flex; align-items: center; gap: 24px; background: #fff; border: 4px solid {INK}; border-radius: 24px; padding: 22px 28px;
      margin-bottom: 20px; font-family: {FONT_STACK}; font-weight: 900; font-size: 52px; color: {INK}; }}
    .{sid}-k {{ width: 70px; height: 70px; border-radius: 35px; background: {INK}; color: #fff; display: flex; align-items: center; justify-content: center; font-size: 40px; }}
    #{sid}-ok {{ margin-top: 10px; font-family: "Inter"; font-weight: 900; font-size: 48px; color: #0b7a43; }}"""
    body = f"""    <div id="{sid}-box" class="clip" data-start="0" data-duration="{dur}">
      <div id="{sid}-lb">TEST: SIZ-CHI?</div>
      <div id="{sid}-q" dir="auto">{esc(question)}</div>
      {opts}
      <div id="{sid}-ok">✓ To'g'ri javob: {"AB"[answer]}</div>
    </div>"""
    wrong = 1 - answer
    js = f"""    tl.fromTo("#{sid}-lb", {{ opacity: 0 }}, {{ opacity: 1, duration: 0.3 }}, 0);
    tl.fromTo("#{sid}-q", {{ y: 30, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.4 }}, 0.1);
    tl.fromTo("#{sid}-o0", {{ x: -160, opacity: 0 }}, {{ x: 0, opacity: 1, duration: 0.4, ease: "power3.out" }}, 0.5);
    tl.fromTo("#{sid}-o1", {{ x: 160, opacity: 0 }}, {{ x: 0, opacity: 1, duration: 0.4, ease: "power3.out" }}, 0.7);
    tl.fromTo("#{sid}-ok", {{ opacity: 0, y: 20 }}, {{ opacity: 0, y: 20, duration: 0.01 }}, 0);
    tl.to("#{sid}-o{answer}", {{ backgroundColor: "#0b7a43", borderColor: "#0b7a43", color: "#ffffff", scale: 1.04, duration: 0.3 }}, {reveal});
    tl.to("#{sid}-o{wrong}", {{ opacity: 0.35, duration: 0.3 }}, {reveal});
    tl.to("#{sid}-ok", {{ opacity: 1, y: 0, duration: 0.35 }}, {reveal + 0.2:.2f});
    tl.to("#{sid}-box", {{ opacity: 0, duration: 0.25 }}, {dur - 0.3:.2f});"""
    return _scene(sid, dur, css, body, js)



# ---------------------------------------------------------------- diktor (ElevenLabs)
_BIR = ["", "bir", "ikki", "uch", "to'rt", "besh", "olti", "yetti", "sakkiz", "to'qqiz"]
_ON = ["", "o'n", "yigirma", "o'ttiz", "qirq", "ellik", "oltmish", "yetmish", "sakson", "to'qson"]


def uz_son(n):
    """1234 -> "bir ming ikki yuz o'ttiz to'rt"; "6.5" -> "olti yarim" (diktor raqamni inglizcha o'qimasin)."""
    s = str(n).strip().replace(",", ".")
    if re.fullmatch(r"\d+\.5", s):
        return f"{uz_son(int(s.split('.')[0]))} yarim"
    if not s.isdigit():
        return s
    n = int(s)
    if n == 0:
        return "nol"
    out = []
    for size, name in ((1_000_000, "million"), (1000, "ming")):
        if n >= size:
            out.append(f"{uz_son(n // size) if n // size > 1 or size > 1000 else 'bir'} {name}")
            n %= size
    if n >= 100:
        out.append(f"{_BIR[n // 100]} yuz")
        n %= 100
    out += [w for w in (_ON[n // 10], _BIR[n % 10]) if w]
    return " ".join(out)


TIL_KODI = {"ingliz": "en", "rus": "ru", "xitoy": "zh", "koreys": "ko", "arab": "ar", "nemis": "de", "turk": "tr", "fransuz": "fr"}


def _say_clean(t):
    t = re.sub(r"_{2,}", " ... ", str(t or ""))
    t = re.sub(r"[\U0001F300-\U0001FAFF☀-➿→←↑↓•·|]", " ", t)
    return " ".join(t.split())


class Diktor:
    """Har bir sahna uchun ovoz yasaydi va sahna uzunligini ovozga moslaydi. O'chiq bo'lsa, hech narsa qilmaydi."""

    def __init__(self, proj, brand=None, til=None, voice=None):
        cfg = config.load(brand)
        self.on = bool(cfg["avtovideo"].get("ovoz", True)) and bool(config.secrets(brand).get("elevenlabs_key"))
        if voice == "yoq":       # panelda "Ovozsiz" tanlangan
            self.on, voice = False, None
        elif voice:              # panelda tanlangan ovoz: sozlamadagi o'chirgichdan ustun
            self.on = bool(config.secrets(brand).get("elevenlabs_key"))
        self.voice = voice
        self.proj, self.brand, self.til = proj, brand, til
        self.tillar = (cfg.get("ovoz") or {}).get("tillar") or {}
        self.clips = {}      # sid -> [(fayl, sahna ichidagi boshlanish, uzunlik)]
        self.belgi = 0

    def _part(self, text, lang):
        from modules import ovoz
        voice = (self.tillar.get(lang) if lang and lang != "uz" else None) or self.voice
        try:
            f, info = ovoz.gapir(text, voice, self.brand, til=lang if lang and lang != "uz" else None)
        except ovoz.OvozError as e:
            if "language" not in str(e).lower():
                raise
            f, info = ovoz.gapir(text, voice, self.brand)
        self.belgi += info["belgi"]
        return f

    def add(self, sid, parts, at=0.25):
        """parts: [(matn, til)] yoki matn. Sahna boshidan `at` soniyada boshlanadigan ovoz; tugash vaqtini qaytaradi."""
        if not self.on:
            return 0.0
        parts = [(p, None) if isinstance(p, str) else p for p in (parts if isinstance(parts, list) else [parts])]
        parts = [(_say_clean(t), lg) for t, lg in parts if _say_clean(t)]
        if not parts:
            return 0.0
        files = [self._part(t, lg) for t, lg in parts]
        vdir = self.proj / "assets" / "voice"
        vdir.mkdir(parents=True, exist_ok=True)
        n = len(self.clips.get(sid, []))
        out = vdir / f"{sid}-{n}.mp3"
        if len(files) == 1:
            shutil.copy(files[0], out)
        else:
            fc = "".join(f"[{k}:a]aresample=44100,aformat=channel_layouts=mono,apad=pad_dur=0.25[a{k}];" for k in range(len(files)))
            fc += "".join(f"[a{k}]" for k in range(len(files))) + f"concat=n={len(files)}:v=0:a=1[o]"
            cmd = ["ffmpeg", "-y", "-loglevel", "error"]
            for f in files:
                cmd += ["-i", str(f)]
            subprocess.run(cmd + ["-filter_complex", fc, "-map", "[o]", "-b:a", "160k", str(out)], check=True)
        dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                             str(out)]).decode().strip())
        self.clips.setdefault(sid, []).append((f"assets/voice/{out.name}", at, dur))
        return at + dur

    def dur(self, sid, base, parts, at=0.25, tail=0.5):
        end = self.add(sid, parts, at)
        return round(max(base, end + tail), 2) if end else base


DARS_SCHEMA = """{
  "tag": "INGLIZ TILI (yo'nalish nomi, katta harf)",
  "hook": "ekrandagi asosiy savol, 32 belgigacha, masalan: I WILL yoki I'M GOING TO?",
  "hook_izoh": "45 belgigacha izoh",
  "hook_ovoz": "diktor ochilishda aytadigan jumla, tabiiy o'zbekcha, 90 belgigacha (masalan: Will yoki going to? Ko'pchilik shu yerda adashadi.)",
  "kartalar": [
    {"tur": "qoida", "sarlavha": "8-16 belgi", "matn": "90 belgigacha, o'zbekcha tushuntirish", "ovoz": "diktor aytadigan tushuntirish, ekrandagidan biroz to'liqroq, 160 belgigacha"},
    {"tur": "misol", "asl": "o'rganilayotgan tildagi gap, 55 belgigacha", "tarjima": "o'zbekcha tarjima", "urgu": "gapdagi ajratiladigan so'z (aynan gapdagidek)"},
    {"tur": "taqqos", "chap_sarlavha": "REJA", "chap": "going to", "ong_sarlavha": "HOZIRGI QAROR", "ong": "will", "ovoz": "diktor taqqoslashni tushuntiradi, 140 belgigacha"},
    {"tur": "test", "savol": "60 belgigacha", "variantlar": ["A varianti", "B varianti"], "javob": 0}
  ],
  "xulosa_sarlavha": "ESDA TUTING",
  "xulosa": "bir-ikki jumlali qisqa qoida, 90 belgigacha",
  "xulosa_ovoz": "diktor yakunda aytadigan xulosa, 130 belgigacha",
  "cta_lead": "45 belgigacha CTA oldidan jumla"
}"""


def dars_json(day, brand=None):
    """Kontent rejadagi MINI-DARS ssenariysini ekranda o'qiladigan animatsion darsga aylantiradi."""
    prompt = f"""Quyidagi MINI-DARS ssenariysini animatsion Reels uchun kartochkalarga aylantir.
Ekranda matn bo'ladi (ustoz yo'q), ustidan diktor o'zbekcha tushuntiradi. Har karta ovozsiz ham tushunarli bo'lsin.
"ovoz" maydonlari diktor uchun: jonli, sodda o'zbek tilida, ekrandagi matnni so'zma-so'z takrorlamasin, to'ldirsin.
Raqamlarni so'z bilan yoz (5 emas, "besh").

SSENARIY:
{json.dumps({k: day.get(k) for k in ("yonalish", "mavzu", "ilmoq", "ekran_yozuvi", "ssenariy", "cta")}, ensure_ascii=False)}

{brandctx.context(brand)}

QOIDALAR:
- 4-6 ta karta, tartib: qoida → misol → (taqqos) → misol → test. Test aynan 2 variantli, "javob" 0 yoki 1.
- O'rganilayotgan tildagi har bir gap grammatik jihatdan 100% to'g'ri va tabiiy bo'lsin. Shubha bo'lsa, oddiyroq misol ol.
- Tushuntirish o'zbek lotinida, qisqa. Belgilar chegarasidan oshma, aks holda ekranga sig'maydi.
- "urgu" so'zi "asl" gap ichida aynan shu yozilishda bo'lsin.

JSON tuzilmasi:
{DARS_SCHEMA}"""
    d = ai.ask_json(prompt, brand)
    cards = [c for c in d.get("kartalar", []) if c.get("tur") in ("qoida", "misol", "taqqos", "test")][:6]
    for c in cards:
        if c["tur"] == "test":
            c["variantlar"] = (c.get("variantlar") or ["", ""])[:2]
            c["javob"] = 1 if str(c.get("javob")) in ("1", "B", "b") else 0
    if len(cards) < 3 or not d.get("hook"):
        raise AvtoVideoError("AI dars kartochkalarini to'liq yozmadi, qayta urinib ko'ring.")
    d["kartalar"] = cards
    return d


MASLAHAT_SCHEMA = """{
  "tag": "YO'NALISH YOKI MAVZU YORLIG'I (katta harf, 18 belgigacha)",
  "hook": "ekrandagi asosiy savol yoki da'vo, 32 belgigacha",
  "hook_izoh": "45 belgigacha izoh",
  "hook_ovoz": "diktor ochilishda aytadigan jumla, tabiiy o'zbekcha, 90 belgigacha",
  "kartalar": [
    {"tur": "fakt", "yorliq": "1-MASLAHAT (18 belgigacha)", "sarlavha": "8-16 belgi", "matn": "90 belgigacha tushuntirish", "ovoz": "diktor matni, 160 belgigacha"},
    {"tur": "taqqos", "chap_sarlavha": "XATO", "chap": "16 belgigacha", "ong_sarlavha": "TO'G'RI", "ong": "16 belgigacha", "ovoz": "140 belgigacha"},
    {"tur": "test", "savol": "60 belgigacha", "variantlar": ["A", "B"], "javob": 0}
  ],
  "xulosa_sarlavha": "ESDA TUTING",
  "xulosa": "bir-ikki jumlali xulosa, 90 belgigacha",
  "xulosa_ovoz": "diktor yakunda aytadigan xulosa, 130 belgigacha",
  "cta_lead": "45 belgigacha, CTA oldidan jumla"
}"""


def maslahat_json(mavzu, yonalish="", brand=None):
    """Istalgan biznes uchun: mavzudan foydali, ekranda o'qiladigan animatsion video kartochkalari (bitta AI chaqiruv)."""
    prompt = f"""Sen {brandctx.biznes(brand)} uchun qisqa foydali video (Reels/Shorts, 30-50 s) ssenariysini yozasan.
Mavzu: {mavzu}{f" (yo'nalish: {yonalish})" if yonalish else ""}.
Video kameraga olinmaydi: ekranda animatsion kartochkalar, ustidan diktor o'zbekcha gapiradi. Maqsad: tomoshabin foydali narsa
o'rgansin, saqlab qo'ysin va oxirida brendga murojaat qilsin. Reklama ohangi faqat oxirgi CTA'da.

{brandctx.context(brand)}

QOIDALAR:
- 3-5 ta karta: kamida 2 ta "fakt" (maslahat/qadam), ixtiyoriy 1 ta "taqqos" (keng tarqalgan xato va to'g'risi), ixtiyoriy 1 ta "test" (aynan 2 variant, "javob" 0 yoki 1).
- Brendning narxi, raqami, natijasi yoki faktini O'YLAB TOPMA: faqat brend ma'lumotida bor narsani ishlat. Umumiy maslahatda raqam shart emas.
- "ovoz" maydonlari jonli, sodda o'zbek tilida; ekrandagi matnni so'zma-so'z takrorlamasin. Raqamlarni so'z bilan yoz.
- Belgilar chegarasidan oshma, aks holda ekranga sig'maydi. Taqiqlangan gaplarni ishlatma.

JSON tuzilmasi:
{MASLAHAT_SCHEMA}"""
    d = ai.ask_json(prompt, brand)
    cards = [c for c in d.get("kartalar", []) if c.get("tur") in ("fakt", "taqqos", "test")][:5]
    for c in cards:
        if c["tur"] == "test":
            c["variantlar"] = (c.get("variantlar") or ["", ""])[:2]
            c["javob"] = 1 if str(c.get("javob")) in ("1", "B", "b") else 0
    if len([c for c in cards if c["tur"] == "fakt"]) < 2 or not d.get("hook"):
        raise AvtoVideoError("AI video kartochkalarini to'liq yozmadi, qayta urinib ko'ring.")
    d["kartalar"] = cards
    return d


# ---------------------------------------------------------------- loyiha
def _img_size(p):
    out = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                                   "-of", "csv=p=0:s=x", str(p)]).decode().strip().split("x")
    return int(out[0]), int(out[1])


def _download(url_path, dst, brand=None):
    base = config.load(brand)["eduly"]["api_url"].rstrip("/")
    url = url_path if url_path.startswith("http") else base + url_path
    req = urllib.request.Request(url, headers={"User-Agent": "marketing-avtomat"})
    with urllib.request.urlopen(req, timeout=60) as r, open(dst, "wb") as f:
        shutil.copyfileobj(r, f)
    # PNG/WebP/HEIC bo'lishidan qat'i nazar, render uchun barqaror JPG
    jpg = dst.with_suffix(".jpg")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(dst), "-vf", "scale='min(1400,iw)':-2", "-q:v", "3", str(jpg)], check=True)
    if jpg != dst:
        dst.unlink()
    return jpg


def build_plan(c, proj, brand=None, dk=None):
    """Nomzod → sahnalar ro'yxati, hook matni, post uchun xom faktlar. dk: Diktor (ovoz) yoki None."""
    cfg = config.load(brand)
    d = c["data"]
    dk = dk or Diktor(proj, brand)
    V = lambda sid, base, parts, **kw: dk.dur(sid, base, parts, **kw)  # noqa: E731
    cta_say = cta_ovoz(cfg, bool(facts(brand)[0].get("qolda", {}).get("sinov_dars", {}).get("bepulmi", True)))
    assets = proj / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    trial = bool(facts(brand)[0].get("qolda", {}).get("sinov_dars", {}).get("bepulmi", True))
    scenes, info = [], {}
    if c["tur"] == "natija":
        exam, score = (d.get("exam_type") or "").strip(), (d.get("score") or "").strip()
        img = _download(d["photo_url"], assets / "foto", brand) if d.get("photo_url") else None
        scenes.append(sc_hook("hook", V("hook", 3.0, f"Yangi natija! {exam} {uz_son(score)} ball!" if score else "Yangi natija!"),
                              "NATIJA", score or exam, f"{exam} · o'quvchimiz natijasi" if score else "o'quvchimiz natijasi",
                              big_color=RED, big_font="League Gothic", big_max=520))
        if img:
            scenes.append(sc_photo("foto", V("foto", 6.0, f"O'quvchimiz {d['student_name']} {exam} imtihonidan {uz_son(score)} ball oldi. Tabriklaymiz!"),
                                   f"assets/{img.name}", _img_size(img), d["student_name"], f"{exam} {score}".strip()))
        scenes.append(sc_cta("cta", V("cta", 4.0, f"Siz ham shunday natijaga erishing. {cta_say}"), "Siz ham shunday natijaga erishing", cfg, trial))
        info = {"hook": f"{exam} {score} — {d['student_name']}", "faktlar": d}
    elif c["tur"] == "natijalar":
        scenes.append(sc_hook("hook", V("hook", 2.6, f"{cfg['brend_nomi']} o'quvchilarining natijalari!"), "NATIJALAR", "O'QUVCHILARIMIZ\nNATIJALARI", cfg["brend_nomi"], big_max=110, frame0=True))
        for k, r in enumerate(d[:6]):
            if not r.get("photo_url"):
                continue
            img = _download(r["photo_url"], assets / f"foto{k}", brand)
            scenes.append(sc_photo(f"f{k}", V(f"f{k}", 2.6, f"{r['student_name']}: {r.get('exam_type') or ''} {uz_son(r.get('score') or '')}", at=0.15, tail=0.25),
                                   f"assets/{img.name}", _img_size(img), r["student_name"],
                                   f"{r.get('exam_type') or ''} {r.get('score') or ''}".strip()))
        scenes.append(sc_cta("cta", V("cta", 4.0, f"Navbatdagi natija sizniki bo'lsin. {cta_say}"), "Navbatdagi natija sizniki bo'lsin", cfg, trial))
        info = {"hook": "O'quvchilarimiz natijalari", "faktlar": d}
    elif c["tur"] == "ustoz":
        img = _download(d["photo_url"], assets / "foto", brand)
        subj = (d.get("subject") or "").strip()
        bio = (d.get("bio") or "").strip()
        scenes.append(sc_hook("hook", V("hook", 3.0, f"{subj} ustozimiz bilan tanishing!" if subj else "Ustozimiz bilan tanishing!"), "USTOZIMIZ", subj.upper() or "USTOZ", "ustozi bilan tanishing", big_color=RED,
                              big_font="League Gothic", big_max=300))
        scenes.append(sc_photo("foto", V("foto", 5.5, f"Bu {d['name']}. " + (re.split(r"(?<=[.!?])\s", bio)[0][:160] if bio else "")),
                               f"assets/{img.name}", _img_size(img), d["name"], f"{subj} ustozi" if subj else "Ustoz",
                               note=bio[:110]))
        scenes.append(sc_cta("cta", V("cta", 4.0, f"{subj + ' darslariga' if subj else 'Darslarga'} marhamat. {cta_say}"), f"{subj} darslariga marhamat" if subj else "Darslarga marhamat", cfg, trial))
        info = {"hook": f"{subj} ustozi {d['name']}", "faktlar": d}
    elif c["tur"] == "qabul":
        _fresh_facts(brand)
        rows = _schedule(d.get("jadvallar"))
        extra = []
        prices = {int(p) for p in [d.get("bazaviy_narx")] + [x.get("narx") for x in d.get("darajalar", [])] if p}
        if cfg["avtovideo"].get("narx_korsat", True) and prices:
            extra.append((f"Oyiga {brandctx.som(min(prices))} so'm{'dan' if len(prices) > 1 else ''}", False))
        if 0 < d.get("bosh_joy", 0) <= 10:
            extra.append((f"Faqat {d['bosh_joy']} ta joy qoldi", True))
        say = "Dars jadvali ekranda."
        if cfg["avtovideo"].get("narx_korsat", True) and prices:
            say += f" Oyiga {uz_son(min(prices))} so'm{'dan' if len(prices) > 1 else ''}."
        if 0 < d.get("bosh_joy", 0) <= 10:
            say += f" Faqat {uz_son(d['bosh_joy'])} ta joy qoldi!"
        scenes.append(sc_hook("hook", V("hook", 3.0, f"{d['nom']} kursiga qabul ochiq!"), "QABUL OCHIQ", d["nom"].upper(), d["filial"], big_color=INK,
                              big_font="League Gothic", big_max=300))
        scenes.append(sc_schedule("jadval", V("jadval", 6.0, say), rows, extra))
        scenes.append(sc_cta("cta", V("cta", 4.0, f"Yangi guruhga {cta_say[0].lower() + cta_say[1:]}"), f"{d['nom']} — yangi guruh", cfg, trial))
        info = {"hook": f"{d['nom']}: qabul ochiq ({d['filial']})", "faktlar": d}
    elif c["tur"] == "raqamlar":
        f = _fresh_facts(brand)["avto"]
        fil = f["filiallar"]
        stats = [(sum(x.get("faol_oquvchi", 0) for x in fil), "faol o'quvchi"),
                 (len({k["nom"].lower() for x in fil for k in x.get("kurslar", [])}), "ta kurs"),
                 (sum(k.get("guruh_soni", 0) for x in fil for k in x.get("kurslar", [])), "ta guruh")]
        scenes.append(sc_hook("hook", V("hook", 3.0, f"{cfg['brend_nomi']} raqamlarda!"), cfg["brend_nomi"].upper(), "RAQAMLARDA", f"{datetime.date.today():%Y} yil holatiga",
                              big_color=RED, big_font="League Gothic", big_max=330))
        scenes.append(sc_stats("raqam", V("raqam", 6.5, f"{uz_son(stats[0][0])} nafar faol o'quvchi, {uz_son(stats[1][0])} ta kurs va {uz_son(stats[2][0])} ta guruh."), stats))
        scenes.append(sc_cta("cta", V("cta", 4.0, f"Siz ham bizga qo'shiling. {cta_say}"), "Siz ham bizga qo'shiling", cfg, trial))
        info = {"hook": f"{cfg['brend_nomi']} raqamlarda", "faktlar": dict(stats=[{"son": n, "nom": l} for n, l in stats])}
    elif c["tur"] == "dars":
        jf = proj / "dars.json"
        d2 = json.load(open(jf)) if jf.exists() else dars_json(d, brand)
        json.dump(d2, open(jf, "w"), ensure_ascii=False, indent=1)
        yo = (d.get("yonalish") or "").lower()
        lang = next((v for k, v in TIL_KODI.items() if k in yo), None)
        scenes.append(sc_hook("hook", V("hook", 3.0, d2.get("hook_ovoz") or d2.get("hook_izoh") or ""), d2.get("tag") or (d.get("yonalish") or "MINI-DARS").upper(), d2["hook"],
                              d2.get("hook_izoh", ""), big_color=INK, big_max=120))
        for k, k2 in enumerate(d2["kartalar"]):
            sid = f"k{k}"
            if k2["tur"] == "qoida":
                scenes.append(sc_rule(sid, V(sid, read_time(k2.get("sarlavha"), k2.get("matn")), k2.get("ovoz") or f"{k2.get('sarlavha', '')}. {k2.get('matn', '')}"),
                                      "QOIDA", k2.get("sarlavha", ""), k2.get("matn", "")))
            elif k2["tur"] == "misol":
                scenes.append(sc_example(sid, V(sid, read_time(k2.get("asl"), k2.get("tarjima"), base=3.4), [(k2.get("asl", ""), lang), (f"Ya'ni: {k2.get('tarjima', '')}", "uz")]),
                                         k2.get("asl", ""), k2.get("tarjima", ""), k2.get("urgu", "")))
            elif k2["tur"] == "taqqos":
                scenes.append(sc_compare(sid, V(sid, 3.8, k2.get("ovoz") or f"{k2.get('chap_sarlavha', '').capitalize()}: {k2.get('chap', '')}. {k2.get('ong_sarlavha', '').capitalize()}: {k2.get('ong', '')}."),
                                         k2.get("chap_sarlavha", ""), k2.get("chap", ""), k2.get("ong_sarlavha", ""), k2.get("ong", "")))
            elif k2["tur"] == "test":
                a_, b_ = k2["variantlar"]
                q_end = dk.add(sid, f"Savol! {k2.get('savol', '')} Birinchi variant: {a_}. Ikkinchi variant: {b_}.")
                qt = max(read_time(k2.get("savol"), *k2["variantlar"], base=2.6), q_end + 1.2)
                a_end = dk.add(sid, f"To'g'ri javob: {k2['variantlar'][k2['javob']]}.", at=qt + 0.35)
                scenes.append(sc_quiz(sid, round(max(qt + 2.4, a_end + 0.5), 2), k2.get("savol", ""), k2["variantlar"], k2["javob"], reveal=qt))
        scenes.append(sc_rule("xulosa", V("xulosa", read_time(d2.get("xulosa")), d2.get("xulosa_ovoz") or d2.get("xulosa", "")),
                              "📌 SAQLAB QO'YING", d2.get("xulosa_sarlavha") or "ESDA TUTING", d2.get("xulosa", "")))
        scenes.append(sc_cta("cta", V("cta", 4.0, f"{d2.get('cta_lead') or ''} {cta_say}"), d2.get("cta_lead") or "Ko'proq bilish uchun", cfg, trial))
        info = {"hook": d2["hook"], "faktlar": {"mavzu": d.get("mavzu"), "yonalish": d.get("yonalish"), "dars": d2,
                                               "rejadagi_post": d.get("post_matni")}}
    elif c["tur"] == "maslahat":
        jf = proj / "maslahat.json"
        d2 = json.load(open(jf)) if jf.exists() else maslahat_json(d.get("mavzu") or c["nom"], d.get("yonalish", ""), brand)
        json.dump(d2, open(jf, "w"), ensure_ascii=False, indent=1)
        scenes.append(sc_hook("hook", V("hook", 3.0, d2.get("hook_ovoz") or d2.get("hook_izoh") or ""), d2.get("tag") or cfg["brend_nomi"].upper(),
                              d2["hook"], d2.get("hook_izoh", ""), big_color=INK, big_max=120))
        for k, k2 in enumerate(d2["kartalar"]):
            sid = f"k{k}"
            if k2["tur"] == "fakt":
                scenes.append(sc_rule(sid, V(sid, read_time(k2.get("sarlavha"), k2.get("matn")), k2.get("ovoz") or f"{k2.get('sarlavha', '')}. {k2.get('matn', '')}"),
                                      k2.get("yorliq") or f"{k + 1}-QADAM", k2.get("sarlavha", ""), k2.get("matn", "")))
            elif k2["tur"] == "taqqos":
                scenes.append(sc_compare(sid, V(sid, 3.8, k2.get("ovoz") or f"{k2.get('chap', '')} emas, {k2.get('ong', '')}."),
                                         k2.get("chap_sarlavha", "XATO"), k2.get("chap", ""), k2.get("ong_sarlavha", "TO'G'RI"), k2.get("ong", "")))
            elif k2["tur"] == "test":
                a_, b_ = k2["variantlar"]
                q_end = dk.add(sid, f"Savol! {k2.get('savol', '')} Birinchi variant: {a_}. Ikkinchi variant: {b_}.")
                qt = max(read_time(k2.get("savol"), *k2["variantlar"], base=2.6), q_end + 1.2)
                a_end = dk.add(sid, f"To'g'ri javob: {k2['variantlar'][k2['javob']]}.", at=qt + 0.35)
                scenes.append(sc_quiz(sid, round(max(qt + 2.4, a_end + 0.5), 2), k2.get("savol", ""), k2["variantlar"], k2["javob"], reveal=qt))
        scenes.append(sc_rule("xulosa", V("xulosa", read_time(d2.get("xulosa")), d2.get("xulosa_ovoz") or d2.get("xulosa", "")),
                              "📌 SAQLAB QO'YING", d2.get("xulosa_sarlavha") or "ESDA TUTING", d2.get("xulosa", "")))
        scenes.append(sc_cta("cta", V("cta", 4.0, f"{d2.get('cta_lead') or ''} {cta_say}"), d2.get("cta_lead") or cfg["brend_nomi"], cfg, trial))
        info = {"hook": d2["hook"], "faktlar": {"mavzu": d.get("mavzu") or c["nom"], "video": d2}}
    else:
        raise AvtoVideoError(f"Noma'lum tur: {c['tur']}")
    return scenes, info


def write_project(proj, name, scenes, music_file=None, music_vol=0.1, logo_file=None, voices=None, brend_nomi="Shanghai School"):
    (proj / "compositions").mkdir(parents=True, exist_ok=True)
    (proj / "assets" / "sfx").mkdir(parents=True, exist_ok=True)
    json.dump({"id": name, "name": name, "createdAt": datetime.datetime.now(datetime.timezone.utc).isoformat()},
              open(proj / "meta.json", "w"))
    json.dump({"name": name, "private": True, "type": "module"}, open(proj / "package.json", "w"))
    json.dump({"paths": {"blocks": "compositions", "components": "compositions/components", "assets": "assets"},
               "media": {"autoProxy": True}}, open(proj / "hyperframes.json", "w"), indent=2)
    hosts, sfx, t = [], [], 0.0
    voice_html = []
    for k, (sid, dur, src) in enumerate(scenes):
        for j, (vf, at, vd) in enumerate((voices or {}).get(sid, [])):
            voice_html.append(f'      <audio id="vo-{sid}-{j}" class="clip" src="{vf}" data-start="{t + at:.2f}" '
                              f'data-duration="{min(vd, dur - at):.2f}" data-track-index="9" data-volume="1"></audio>')
        (proj / "compositions" / f"{sid}.html").write_text(src)
        hosts.append(f'      <div id="{sid}" data-composition-id="{sid}" data-composition-src="compositions/{sid}.html" '
                     f'data-start="{t:.2f}" data-duration="{dur:.2f}" data-track-index="1" data-track-kind="graphics" '
                     f'data-width="{W}" data-height="{H}"></div>')
        if k == 0:
            sfx.append(("pop", 0.05, 0.45))
        else:
            sfx.append(("whoosh-short" if k % 2 else "whoosh", max(0, t - 0.15), 0.35))
        if sid == "cta":
            sfx.append(("pop", t + 0.9, 0.4))
        t += dur
    D = round(t, 2)
    sfx_html = []
    for k, (n, at, vol) in enumerate(sfx):
        shutil.copy(SFX / f"{n}.mp3", proj / "assets" / "sfx" / f"{n}.mp3")
        sd = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                            str(SFX / f"{n}.mp3")]).decode().strip())
        sfx_html.append(f'      <audio id="sfx{k}" class="clip" src="assets/sfx/{n}.mp3" data-start="{at:.2f}" '
                        f'data-duration="{min(sd, D - at):.2f}" data-track-index="8" data-volume="{vol}"></audio>')
    ws = brend_nomi.upper().split() or [""]
    wm_txt = esc(ws[0]) + (f" <b>{esc(' '.join(ws[1:]))}</b>" if len(ws) > 1 else "")
    wm_html = f'<div id="wm" class="clip" data-start="0" data-duration="{D:.2f}" data-track-index="2" data-layout-ignore>{wm_txt}</div>'
    if logo_file and Path(logo_file).exists():  # brend/logo-qora.png: och fonda o'qiladigan logo
        shutil.copy(logo_file, proj / "assets" / "logo.png")
        wm_html = (f'<img id="wm" class="clip" src="assets/logo.png" alt="" data-start="0" data-duration="{D:.2f}" '
                   f'data-track-index="2" data-layout-ignore />')
    music_html = ""
    if music_file:
        ext = Path(music_file).suffix
        shutil.copy(music_file, proj / "assets" / f"music{ext}")
        music_html = (f'      <audio id="music" class="clip" src="assets/music{ext}" data-start="0" data-duration="{D:.2f}" '
                      f'data-track-index="7" data-volume="{music_vol}" data-fade-out="1.2"></audio>')
    (proj / "index.html").write_text(f'''<!doctype html>
<html lang="uz" data-resolution="portrait">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={W}, height={H}" />
    <script src="https://cdn.jsdelivr.net/npm/gsap@3.15.0/dist/gsap.min.js"></script>
    <style>
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{ width: {W}px; height: {H}px; overflow: hidden; background: {PAPER}; }}
      #root {{ position: relative; width: 100%; height: 100%; }}
      #bg {{ position: absolute; inset: 0; background: {PAPER}; }}
      #band {{ position: absolute; left: 640px; top: -300px; width: 900px; height: 2600px; background: {RED}; opacity: .06; }}
      #band2 {{ position: absolute; left: -500px; top: 1400px; width: 1200px; height: 220px; background: {RED}; opacity: .08; }}
      #wm {{ position: absolute; left: 0; width: {W}px; top: 190px; text-align: center; font-family: "Inter"; font-weight: 900;
        font-size: 34px; letter-spacing: .32em; color: {INK}; }}
      #wm b {{ color: {RED}; }}
      img#wm {{ left: 460px; width: 160px; height: 168px; top: 112px; object-fit: contain; }}
    </style>
  </head>
  <body>
    <div id="root" data-composition-id="main" data-start="0" data-duration="{D:.2f}" data-width="{W}" data-height="{H}">
      <div id="bg" data-layout-ignore><div id="band"></div><div id="band2"></div></div>
      {wm_html}
{chr(10).join(hosts)}
{music_html}
{chr(10).join(voice_html)}
{chr(10).join(sfx_html)}
    </div>
    <script>
      const tl = gsap.timeline({{ paused: true }});
      tl.fromTo("#band", {{ rotation: 18, x: 0 }}, {{ rotation: 14, x: -60, duration: {D:.2f}, ease: "none" }}, 0);
      tl.fromTo("#band2", {{ rotation: -8, x: 0 }}, {{ rotation: -6, x: 120, duration: {D:.2f}, ease: "none" }}, 0);
      window.__timelines["main"] = tl;
    </script>
  </body>
</html>
''')
    return D


def _post(c, info, brand=None):
    cfg = config.load(brand)
    fallback_tags = ["#" + t.lstrip("#") for t in cfg["youtube"].get("qoshimcha_teglar", [])] or ["#" + re.sub(r"\W", "", cfg["brend_nomi"].lower())]
    try:
        p = ai.ask_json(f"""Instagram Reels va YouTube Shorts uchun post matni yoz. Video turi: {TURLAR[c['tur']]}.
Videodagi ma'lumot (faqat shu va brend faktlaridan foydalan, o'ylab topma):
{json.dumps(info['faktlar'], ensure_ascii=False, default=str)[:3000]}

{brandctx.context(brand)}

JSON: {{"sarlavha": "60 belgigacha, qiziqarli", "matn": "4-6 qator, o'zbekcha, oxirida chaqiriq ({cfg['cta']['asosiy']}) va aloqa {cfg['telefon'] or cfg['username']}",
"heshteglar": ["#...", 6-9 ta], "reklama_matni": "2-3 qator reklama matni", "reklama_sarlavha": "40 belgigacha"}}
O'quvchi ismi bo'lsa, faqat videodagidek yoz. Natijani "kafolat" deb va'da qilma.""", brand)
        p["heshteglar"] = [h if h.startswith("#") else "#" + h for h in p.get("heshteglar", [])] or fallback_tags
        return p
    except Exception as e:  # noqa: BLE001
        notify.log(f"Avto-video: AI post yozolmadi ({e}), oddiy matn ishlatildi", brand)
        line = info["hook"]
        cta, tel = cfg["cta"]["asosiy"], cfg["telefon"] or cfg["username"]
        return {"sarlavha": line[:60], "matn": f"{line}\n\n{cfg['brend_nomi']}: {cta} — {tel}",
                "heshteglar": fallback_tags, "reklama_matni": f"{line}. {cta}: {tel}",
                "reklama_sarlavha": cfg["cta"].get("qisqa") or cta}


def _lock(vdir):
    lk = vdir / "ish" / ".avtovideo.lock"
    lk.parent.mkdir(exist_ok=True)
    if lk.exists() and (datetime.datetime.now().timestamp() - lk.stat().st_mtime) < 3600:
        raise AvtoVideoError("Boshqa avto-video hozir yasalmoqda. Bir necha daqiqadan keyin qayta urinib ko'ring.")
    lk.write_text(str(os.getpid()))
    return lk


@xarajat.video_ishi
def make_topic(mavzu, yonalish="", brand=None, progress=None, ovoz_id=None):
    """Istalgan mavzu: avval AI ssenariy yozadi, keyin u animatsion darsga aylanadi."""
    from modules import kontent
    slug = re.sub(r"[^a-z0-9]+", "-", mavzu.lower())[:30].strip("-")
    if config.load(brand).get("soha") != "talim":   # istalgan biznes: bitta AI chaqiruv bilan kartochkali video
        c = {"kalit": f"maslahat:{slug}-{datetime.datetime.now():%m%d%H%M}", "tur": "maslahat", "nom": mavzu,
             "izoh": "qo'lda mavzu", "data": {"mavzu": mavzu, "yonalish": yonalish}}
        return make(c["kalit"], brand, progress, cand=c, ovoz_id=ovoz_id)
    (progress or (lambda m: None))("AI ssenariy yozmoqda…")
    day = kontent.one_script(f"{yonalish}: {mavzu}" if yonalish else mavzu, "MINI-DARS", 45, brand)
    day.setdefault("mavzu", mavzu)
    day.setdefault("yonalish", yonalish)
    c = {"kalit": f"dars:mavzu:{slug}-{datetime.datetime.now():%m%d%H%M}", "tur": "dars", "nom": mavzu, "izoh": "qo'lda mavzu", "data": day}
    return make(c["kalit"], brand, progress, cand=c, ovoz_id=ovoz_id)


@xarajat.video_ishi
def make(kalit, brand=None, progress=None, cand=None, ovoz_id=None):
    say = progress or (lambda m: None)
    cfg = config.load(brand)
    ranglar(cfg)
    vdir = config.video_dir(cfg)
    c = cand or next((x for x in candidates(brand)["royxat"] if x["kalit"] == kalit), None)
    if not c:
        raise AvtoVideoError(f"'{kalit}' topilmadi (ro'yxat yangilangan bo'lishi mumkin).")
    lk = _lock(vdir)
    try:
        stamp = datetime.datetime.now().strftime("%m%d-%H%M")
        base = re.sub(r"[^a-z0-9]+", "-", f"{c['tur']}-{c['nom']}".lower().replace("'", ""))[:48].strip("-")
        name = f"avto-{base}-{stamp}"
        proj = vdir / "ish" / name
        say("Ma'lumot va rasmlar yuklanmoqda…")
        dk = Diktor(proj, brand, voice=ovoz_id)
        if dk.on:
            say("Ma'lumot, rasmlar va diktor ovozi tayyorlanmoqda…")
        scenes, info = build_plan(c, proj, brand, dk)
        from modules import musiqa   # natija/raqamlar — tantanali, qolgani — iliq; navbatma-navbat
        music = musiqa.tanla(vdir, "tantanali" if c["tur"] in ("natija", "natijalar", "raqamlar") else "iliq",
                             kalit=len(config.state(brand).get("avtovideo_qilingan", {})))
        mv = float(cfg["zavod"].get("musiqa_ovozi", 0.08)) * (0.7 if dk.clips else 1.5)  # diktor bo'lsa musiqa pastroq
        D = write_project(proj, name, scenes, music, mv, vdir / "brend" / "logo-qora.png", dk.clips, cfg["brend_nomi"] or name)
        say("Tekshirilmoqda…")
        chk = subprocess.run(HF + ["check", "--json"], cwd=proj, capture_output=True, text=True, timeout=600)
        errs = len(re.findall(r'"severity":\s*"error"', chk.stdout))
        if errs:
            (proj / "check.json").write_text(chk.stdout)
            notify.log(f"Avto-video {name}: check {errs} ta xato (check.json). Render davom etadi.", brand)
        say(f"Render ({D:.0f} s video, 2-4 daqiqa)…")
        out_dir = vdir / "tayyor" / name
        out_dir.mkdir(parents=True, exist_ok=True)
        r = subprocess.run(HF + ["render", "-w", "3", "-o", str(out_dir / "reels.mp4")], cwd=proj, capture_output=True, text=True, timeout=3600)
        if r.returncode != 0 or not (out_dir / "reels.mp4").exists():
            shutil.rmtree(out_dir, ignore_errors=True)
            raise AvtoVideoError("Render xatosi:\n" + (r.stdout + r.stderr)[-1500:])
        if True:  # ovozni ijtimoiy tarmoq darajasiga keltirish (-14 LUFS), video qayta kodlanmaydi
            tmp = out_dir / "reels.norm.mp4"
            if subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(out_dir / "reels.mp4"), "-c:v", "copy",
                               "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", "48000", "-c:a", "aac", "-b:a", "192k",
                               "-movflags", "+faststart", str(tmp)]).returncode == 0:
                os.replace(tmp, out_dir / "reels.mp4")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "1.2", "-i", str(out_dir / "reels.mp4"), "-frames:v", "1",
                        "-q:v", "3", str(out_dir / "muqova.jpg")], check=False)
        say("Post matni yozilmoqda…")
        post = _post(c, info, brand)
        (out_dir / "post.txt").write_text(f"{post.get('sarlavha', '')}\n\n{post.get('matn', '')}\n\n{' '.join(post.get('heshteglar', []))}\n")
        nat = {"nom": name, "yaratildi": datetime.datetime.now().isoformat(timespec="seconds"), "daqiqa": None,
               "reels_soniya": round(D, 1), "reklama": False, "post": post, "hook": info["hook"],
               "manba": "avtovideo", "tur": c["tur"], "kalit": kalit, "ish_papka": str(proj),
               "ovoz_belgi": dk.belgi, "ish": xarajat.joriy_ish(),
               "tannarx": xarajat.video_tannarxi(xarajat.joriy_ish(), brand) if xarajat.joriy_ish() else None}
        json.dump(nat, open(out_dir / "natija.json", "w"), ensure_ascii=False, indent=1)
        config.update_state(lambda s: s.setdefault("avtovideo_qilingan", {}).__setitem__(kalit, name), brand)
        notify.send("Avto-video tayyor 🎞", f"{TURLAR[c['tur']]}: {c['nom']} ({D:.0f} s). Panel → Video zavod.", brand)
        return {"papka": name, "soniya": round(D, 1), "sarlavha": post.get("sarlavha")}
    finally:
        lk.unlink(missing_ok=True)


# ---------------------------------------------------------------- avtomatik tanlash
PRIORITY = {"natija": 0, "dars": 1, "qabul": 2, "ustoz": 3, "raqamlar": 4, "natijalar": 5, "maslahat": 6}


def pick(brand=None, n=2, only=None):
    cs = [c for c in candidates(brand)["royxat"] if not c["qilingan"] and not c.get("eskirgan")
          and c["tur"] in (only or config.load(brand)["avtovideo"].get("turlar", list(TURLAR)))]
    # har turdan navbatma-navbat, ustuvorlik bo'yicha
    cs.sort(key=lambda c: PRIORITY[c["tur"]])
    out, seen = [], set()
    for c in cs:
        if c["tur"] not in seen:
            out.append(c); seen.add(c["tur"])
    for c in cs:
        if c not in out:
            out.append(c)
    return out[:n]


def auto(brand=None):
    """Rejalashtiruvchi: yangi natija darhol; haftalik kuni N ta video. Faqat ta'lim sohasida, faktlar fayli bo'lsa."""
    full = config.load(brand)
    if full.get("soha") != "talim" or not full.get("faktlar_fayli"):
        return
    cfg = full["avtovideo"]
    st = config.state(brand)
    now = datetime.datetime.now()
    todo = []
    if cfg.get("yangi_natija_darhol", True):
        # "yangi" = rejim yoqilgandan KEYIN saytga qo'shilgan natija (eski natijalar haftalik navbatda chiqadi)
        ids = [int(c["kalit"].split(":")[1]) for c in candidates(brand)["royxat"] if c["tur"] == "natija"]
        base = st.get("avtovideo_natija_chegara")
        if base is None:
            config.update_state(lambda s: s.__setitem__("avtovideo_natija_chegara", max(ids or [0])), brand)
        else:
            todo += [c for c in pick(brand, 20, only=["natija"]) if int(c["kalit"].split(":")[1]) > base][:1]
    week = f"{now.isocalendar()[0]}-W{now.isocalendar()[1]:02d}"
    if cfg.get("haftalik") and now.weekday() == int(cfg.get("kun", 4)) and now.strftime("%H:%M") >= cfg.get("vaqt", "10:00") \
            and st.get("avtovideo_hafta") != week:
        config.update_state(lambda s: s.__setitem__("avtovideo_hafta", week), brand)
        todo += [c for c in pick(brand, int(cfg.get("har_hafta", 2))) if c["kalit"] not in {x["kalit"] for x in todo}]
        d, age = facts(brand)
        if age is not None and age > int(cfg.get("faktlar_max_kun", 30)):
            notify.send("Faktlar eskirgan ⚠️", f"Faktlar fayli {age} kun oldin yangilangan: qabul va raqamlar videolari "
                        "chiqmayapti. Panel → Avto-video → 'Faktlarni yangilash'.", brand)
    for c in todo:
        try:
            make(c["kalit"], brand)
        except Exception as e:  # noqa: BLE001
            notify.send("Avto-video xatosi", f"{c['nom']}: {str(e)[:300]}", brand)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--brand")
    ap.add_argument("--royxat", action="store_true")
    ap.add_argument("--yasash")
    ap.add_argument("--avto", action="store_true")
    a = ap.parse_args()
    if a.royxat:
        r = candidates(a.brand)
        for c in r["royxat"]:
            print(f"{'✓' if c['qilingan'] else ' '} {'(eski)' if c.get('eskirgan') else '      '} {c['kalit']:<40} {c['nom']}")
        print("faktlar yoshi:", r["faktlar_yoshi_kun"], "kun;", *r["xatolar"])
    elif a.yasash:
        print(json.dumps(make(a.yasash, a.brand, progress=lambda m: print("…", m, flush=True)), ensure_ascii=False))
    elif a.avto:
        auto(a.brand)


if __name__ == "__main__":
    main()
