"""AI marketing: haftalik kontent reja va suratga olishga tayyor ssenariylar.

Ssenariy qoidalari eduly_deploy/.claude/skills/video-ssenariy dagi standartdan olingan:
tur ulushlari, 0-3 s ilmoq, 25-30 s qayta ilmoq, burilish, bitta CTA, har 2-3 s kadr almashishi.
"""
import datetime, json

from core import ai, brand as brandctx, config, notify

RULES = """SSENARIY STANDARTI:
- Har video BITTA maqsadga ishlaydi. Turlar va ulushi: NATIJA (ishonch, 20%), MINI-DARS (saqlash, 25%), TREND (ulashish, 20%),
  HISSIY (mijoz hikoyasi, 15%), SAHNA ORTIDA (obuna, 10%), TAKLIF (sotuv, 10%, har 5-6 videoda 1 ta).
- Tuzilma (60 s uchun): 0-3 s ILMOQ (savol, da'vo yoki kutilmagan kadr) -> 3-10 s VA'DA -> 10-25 s 1-BLOK ->
  25-30 s QAYTA ILMOQ ("Lekin eng qizig'i bu emas") -> 30-45 s 2-BLOK (kuchliroq) -> 45-55 s BURILISH -> 55-60 s CTA (bitta harakat).
- Har 2-3 soniyada kadr, rakurs yoki ekran yozuvi o'zgarsin. Gapiruvchi 5 soniyadan ortiq bir rakursda turmasin.
- Bola kadrga tushsa, '⚠ RUXSAT: ota-ona yozma roziligi' deb belgila.
- Matn so'zma-so'z bo'lsin: operator qog'ozdan o'qib suratga ola oladigan darajada aniq."""

SCHEMA = """{
  "hafta": "2026-W50",
  "maqsad": "bu haftaning asosiy marketing maqsadi (1 jumla)",
  "kunlar": [
    {"sana": "2026-12-14", "kun": "Dushanba", "tur": "MINI-DARS", "format": "Reels 45 s", "yonalish": "mahsulot yoki xizmat yo'nalishi",
     "mavzu": "...", "ilmoq": "birinchi 3 soniyada aytiladigan jumla", "ekran_yozuvi": "hook kartochka matni",
     "ssenariy": [{"vaqt": "0-3", "kadr": "nima ko'rinadi", "matn": "so'zma-so'z gap"}],
     "cta": "bitta harakat", "kim_gapiradi": "__KIM__",
     "suratga_olish": "joy, rekvizit, nechta rakurs", "post_matni": "Instagram post matni", "heshteglar": ["#..."],
     "olchov": "bu video qaysi ko'rsatkich bilan baholanadi"}
  ]
}"""


def schema(brand=None):
    return SCHEMA.replace("__KIM__", brandctx.preset(brand).get("kim_gapiradi", "egasi / xodim / mijoz"))


def week_plan(brand=None, start=None, count=None):
    cfg = config.load(brand)
    count = int(count or cfg["kontent"].get("postlar_soni", 7))
    start = start or (datetime.date.today() + datetime.timedelta(days=(7 - datetime.date.today().weekday()) % 7 or 7))
    days = [(start + datetime.timedelta(days=i)) for i in range(7)]
    prev = sorted((config.brand_dir(brand) / "kontent").glob("reja-*.json"))[-4:]
    old_topics = []
    for p in prev:
        try:
            old_topics += [d.get("mavzu", "") for d in json.load(open(p)).get("kunlar", [])]
        except (OSError, json.JSONDecodeError):
            pass
    tayyor = sorted((config.video_dir(cfg) / "tayyor").glob("*/natija.json"))[-10:]
    recent = [json.load(open(p)).get("post", {}).get("sarlavha", "") for p in tayyor]
    prompt = f"""Sen {brandctx.biznes(brand)} uchun ishlaydigan SMM strategi va ssenariy muallifisan.
{brandctx.context(brand)}

{RULES}

Vazifa: {days[0]:%Y-%m-%d} dan boshlanadigan hafta uchun {count} ta video uchun kontent reja tuz (sanalar: {', '.join(d.isoformat() for d in days)}).
- Yo'nalishlarni mijozlar eng ko'p so'ragan va brend eng ko'p sotmoqchi bo'lgan mahsulot/xizmatlarga moslab tanla (faktlar bo'lsa, ulardan foydalan).
- Takrorlanmasin. Oldingi haftalardagi mavzular: {json.dumps(old_topics[-28:], ensure_ascii=False)}
- Yaqinda chiqqan videolar: {json.dumps(recent, ensure_ascii=False)}
- Mavsumni hisobga ol (bugun {datetime.date.today():%d.%m.%Y}): bayramlar, ta'til, sohaga xos mavsum.
- Har bir ssenariy 30-60 soniyalik, suratga olishga tayyor bo'lsin.

JSON sxemasi:
{schema(brand)}"""
    plan = ai.ask_json(prompt, brand)
    iso = days[0].isocalendar()
    name = f"reja-{iso[0]}-W{iso[1]:02d}"
    plan["yaratildi"] = datetime.datetime.now().isoformat(timespec="minutes")
    path = config.brand_dir(brand) / "kontent" / f"{name}.json"
    json.dump(plan, open(path, "w"), ensure_ascii=False, indent=1)
    md = [f"# Kontent reja — {name}", "", f"**Maqsad:** {plan.get('maqsad', '')}", ""]
    for d in plan.get("kunlar", []):
        md += [f"## {d.get('sana')} {d.get('kun', '')} — {d.get('tur')} · {d.get('format', '')}",
               f"**Mavzu:** {d.get('mavzu')}  ", f"**Ilmoq:** {d.get('ilmoq')}  ",
               f"**Kim gapiradi:** {d.get('kim_gapiradi', '')}  ", f"**Suratga olish:** {d.get('suratga_olish', '')}", "",
               "| Vaqt | Kadr | Matn |", "|---|---|---|"]
        md += [f"| {s.get('vaqt')} | {s.get('kadr')} | {s.get('matn')} |" for s in d.get("ssenariy", [])]
        md += ["", f"**CTA:** {d.get('cta')}", "", f"**Post:** {d.get('post_matni', '')}",
               " ".join(d.get("heshteglar", [])), ""]
    path.with_suffix(".md").write_text("\n".join(md))
    config.update_state(lambda s: s.__setitem__("kontent_oxirgi", name), brand)
    notify.send("Kontent reja 🗓", f"{name}: {len(plan.get('kunlar', []))} ta video ssenariysi tayyor. Panel → Kontent reja.", brand)
    return {"nom": name, "reja": plan}


def one_script(mavzu, tur="MINI-DARS", uzunlik=45, brand=None):
    prompt = f"""Sen {brandctx.biznes(brand)} uchun ishlaydigan ssenariy muallifisan.
{brandctx.context(brand)}

{RULES}

Bitta video ssenariy yoz. Mavzu: {mavzu}. Tur: {tur}. Uzunligi: {uzunlik} soniya.
JSON sxemasi (bitta kun obyekti): {schema(brand).split('"kunlar": [')[1].rsplit(']', 1)[0].strip()}"""
    return ai.ask_json(prompt, brand)


def list_plans(brand=None):
    out = []
    for p in sorted((config.brand_dir(brand) / "kontent").glob("reja-*.json"), reverse=True):
        try:
            out.append({"nom": p.stem, **json.load(open(p))})
        except (OSError, json.JSONDecodeError):
            pass
    return out
