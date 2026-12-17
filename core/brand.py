"""Har bir AI so'roviga qo'shiladigan brend konteksti: kimmiz, nima taqiqlangan, tasdiqlangan raqamlar.

Raqamlar (filial, kurs, narx, bo'sh joy) qo'lda yozilmaydi, ular `faktlar_fayli`dan olinadi.
Ta'lim markazlari uchun (Shanghai School) bu Eduly'dan olingan markaz-malumot.json. Boshqa sohalarda
faktlar fayli ixtiyoriy: bo'lmasa, AI raqam va narx yozmaydi.
"""
import json, os

from . import config, sohalar


def som(n):
    return f"{int(n):,}".replace(",", " ")


def facts_summary(path):
    try:
        d = json.load(open(os.path.expanduser(path)))
    except (OSError, json.JSONDecodeError, TypeError):
        return ""
    q, a = d.get("qolda", {}), d.get("avto", {})
    lines = [f"Tasdiqlangan faktlar ({a.get('yangilandi', '?')} holatiga):"]
    fil = a.get("filiallar", [])
    if fil:
        jami = sum(f.get("faol_oquvchi", 0) for f in fil)
        lines.append(f"- {len(fil)} ta filial, jami {jami} nafar faol o'quvchi.")
        for f in fil:
            kurs = "; ".join(f"{k['nom']} ({som(k.get('bazaviy_narx', 0))} so'mdan, bo'sh joy {k.get('bosh_joy', 0)})"
                             for k in f.get("kurslar", []))
            lines.append(f"- {f['nom']}: {f.get('faol_oquvchi', 0)} o'quvchi. Kurslar: {kurs}")
    sd = q.get("sinov_dars") or {}
    if sd:
        lines.append(f"- Sinov dars: {'bepul' if sd.get('bepulmi') else 'pullik'}, {sd.get('davomiyligi', '')}.")
    for k in ("ish_vaqti", "sayt", "instagram", "telefon"):
        if q.get(k):
            lines.append(f"- {k}: {q[k]}")
    if a.get("lead", {}).get("qiziqish"):
        top = ", ".join(f"{n} ({c})" for n, c in a["lead"]["qiziqish"][:6])
        lines.append(f"- Lidlar eng ko'p so'ragan yo'nalishlar: {top}")
    return "\n".join(lines)


def biznes(brand=None):
    """Promptlarda "Sen <biznes>ning SMM strategisan" kabi ishlatiladi: 'o'quv markazi', 'restoran / kafe' ..."""
    return sohalar.preset(config.load(brand).get("soha")).get("biznes", "biznes")


def preset(brand=None):
    return sohalar.preset(config.load(brand).get("soha"))


def context(brand=None):
    cfg = config.load(brand)
    aloqa = ", ".join(x for x in (cfg.get("username"), f"tel. {cfg['telefon']}" if cfg.get("telefon") else "") if x)
    p = sohalar.preset(cfg.get("soha"))
    parts = [f"BREND: {cfg['brend_nomi']}" + (f" ({aloqa})" if aloqa else ""),
             f"Soha: {p['nom']}. Auditoriya: {p['auditoriya']}.", cfg.get("brend", ""),
             f"Asosiy chaqiriq (CTA): {cfg['cta']['asosiy']}"]
    if cfg.get("taqiqlar"):
        parts.append("QAT'IY TAQIQLAR (buzilsa, matn yaroqsiz hisoblanadi):\n" + cfg["taqiqlar"])
    fs = facts_summary(cfg.get("faktlar_fayli", ""))
    if fs:
        parts.append(fs + "\nRaqam va narxni FAQAT shu ro'yxatdan ol. Bu yerda yo'q raqamni yozma.")
    return "\n\n".join(p for p in parts if p)
