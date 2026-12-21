"""Eduly CRM (faqat o'qish): reklama haqiqatan lid va o'quvchi olib kelyaptimi, shuni o'lchash uchun.

Token: Eduly backend'idagi `scripts/ai_agent_token.py create --scope read` bilan yaratilgan `edk_...` token
(maxfiy.json → eduly_token). Shaxsiy ma'lumot (ism, telefon) hech qayerga uzatilmaydi: faqat jamlangan raqamlar.
"""
import collections, datetime, json, urllib.error, urllib.parse, urllib.request

from core import config


class EdulyError(RuntimeError):
    pass


def _get(path, params=None, brand=None):
    cfg = config.load(brand)
    tok = config.secrets(brand).get("eduly_token")
    if not tok:
        raise EdulyError("Eduly tokeni kiritilmagan (Sozlamalar → AI Office / Eduly).")
    url = cfg["eduly"]["api_url"].rstrip("/") + path + ("?" + urllib.parse.urlencode(params) if params else "")
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {tok}", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            d = json.load(r)
        # Eduly javoblarni {"success", "data", "error"} qobig'iga o'raydi
        if isinstance(d, dict) and "success" in d and "data" in d:
            if not d.get("success"):
                raise EdulyError(f"Eduly xatosi: {d.get('error') or 'server xatosi'}")
            d = d["data"]
        return d
    except urllib.error.HTTPError as e:
        raise EdulyError(f"Eduly xatosi {e.code}: {e.read().decode(errors='replace')[:300]}")
    except urllib.error.URLError as e:
        raise EdulyError(f"Eduly'ga ulanib bo'lmadi: {e.reason}")


def leads_summary(days=30, brand=None):
    """Oxirgi N kundagi lidlar: kun, manba, kanal, bosqich, kurs bo'yicha soni. Ism/telefon yo'q."""
    since = datetime.datetime.now() - datetime.timedelta(days=days)
    rows, page = [], 1
    while page <= 20:
        d = _get("/api/crm/leads", {"page": page, "limit": 200}, brand)
        items = d.get("items", []) if isinstance(d, dict) else d
        fresh = [x for x in items if x.get("created_at") and datetime.datetime.fromisoformat(str(x["created_at"])[:19]) >= since]
        rows += fresh
        if len(fresh) < len(items) or not isinstance(d, dict) or page >= d.get("pages", 1):
            break
        page += 1
    by = lambda key: dict(collections.Counter((x.get(key) or "—") for x in rows).most_common(12))  # noqa: E731
    per_day = collections.Counter(str(x["created_at"])[:10] for x in rows)
    converted = sum(1 for x in rows if x.get("converted_student_id") or x.get("stage") == "Ro'yxatdan o'tdi")
    return {"davr_kun": days, "jami": len(rows), "oquvchiga_aylangan": converted,
            "konversiya_foiz": round(100 * converted / len(rows), 1) if rows else 0,
            "manba": by("source"), "kanal": by("channel"), "bosqich": by("stage"), "kurs": by("course_interest"),
            "filial": by("center_name"), "kunlik": dict(sorted(per_day.items()))}


def check(brand=None):
    s = leads_summary(7, brand)
    return {"ok": True, "oxirgi_7_kun_lidlar": s["jami"]}
