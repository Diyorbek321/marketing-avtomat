"""O'zbek lotin yozuvini tozalash (Whisper ko'pincha turkcha yoki kirill harflar bilan yozadi).

  fix("öquvchiga tuşuntiraman")  -> "o'quvchiga tushuntiraman"
  fix("Мен ўқувчиман")           -> "Men o'quvchiman"
Faqat til "uz" bo'lganda ishlatiladi: rus yoki ingliz videolarga tegilmaydi.
"""
import os, re

# Whisper'ga oldindan beriladigan namuna: o'zbek imlosi (o', g', sh, ch) va o'quv markazi atamalariga yo'naltiradi
PROMPT = ("Assalomu alaykum. Bugun o'quvchilarga ingliz tili grammatikasini tushuntiraman: Present Perfect, Past Simple, "
          "IELTS, CEFR. Shanghai School o'quv markazida xitoy, koreys, arab va rus tillari, matematika kurslari bor. "
          "Bepul sinov darsiga yoziling, to'g'ri, qo'shimcha, g'alaba, shunday, chunki.")


def prompt_for(cfg):
    """Brendga mos Whisper ko'rsatmasi: o'zbek imlosi namunasi + brend nomi (nomni to'g'ri yozishi uchun)."""
    nom = (cfg.get("brend_nomi") or "").strip()
    if nom == "Shanghai School":
        return PROMPT
    return (f"Assalomu alaykum. Bugun {nom or 'biz'} haqida gaplashamiz. "
            "O'zbekcha, to'g'ri, qo'shimcha, g'alaba, shunday, chunki, sifatli, buyurtma, narxi, mijozlarimiz.")


def joriy():
    """Ishlayotgan video uchun ko'rsatma (zavod/studio/uzun MA_WHISPER_PROMPT ni o'rnatadi; prep.py alohida jarayonda)."""
    return os.environ.get("MA_WHISPER_PROMPT") or PROMPT

LATIN = {
    "ö": "o'", "Ö": "O'", "ü": "u", "Ü": "U", "ş": "sh", "Ş": "Sh", "ç": "ch", "Ç": "Ch",
    "ğ": "g'", "Ğ": "G'", "ı": "i", "İ": "I", "â": "a", "î": "i", "û": "u",
    # apostrof turlari -> oddiy '
    "‘": "'", "’": "'", "ʻ": "'", "ʼ": "'", "`": "'", "´": "'",
}

CYR = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "ж": "j", "з": "z", "и": "i", "й": "y", "к": "k",
    "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f",
    "х": "x", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sh", "ъ": "'", "ь": "", "ы": "i", "э": "e",
    "ю": "yu", "я": "ya", "ё": "yo", "ў": "o'", "қ": "q", "ғ": "g'", "ҳ": "h", "е": "e",
}


def _cyr(text):
    out = []
    for k, ch in enumerate(text):
        low = ch.lower()
        if low not in CYR:
            out.append(ch)
            continue
        # "е" so'z boshida va unlidan keyin "ye" o'qiladi
        if low == "е" and (k == 0 or not text[k - 1].isalpha() or text[k - 1].lower() in "аоуэиюяёўe"):
            lat = "ye"
        else:
            lat = CYR[low]
        out.append(lat.capitalize() if ch.isupper() and lat else lat)
    return "".join(out)


def fix(text, lang="uz"):
    if lang != "uz" or not text:
        return text
    if re.search(r"[Ѐ-ӿ]", text):
        text = _cyr(text)
    for a, b in LATIN.items():
        text = text.replace(a, b)
    # "o''" yoki "o ' " kabi ortiqcha yoki ajralib qolgan apostroflar
    text = re.sub(r"([oOgG])'+", r"\1'", text)
    text = re.sub(r"\b([oOgG]) '(\w)", r"\1'\2", text)
    return text


def _norm(w):
    return re.sub(r"[^\w']", "", w.lower())


def drop_echo(words, n=5):
    """Whisper jim joyda namuna matnni (PROMPT) "eshitib" yozib qo'yishi mumkin: ketma-ket n+ so'z mos kelsa olib tashlanadi."""
    p = [_norm(x) for x in fix(PROMPT).split()]
    grams = {tuple(p[i:i + n]) for i in range(len(p) - n + 1)}
    seq = [_norm(w["text"]) for w in words]
    bad = set()
    for i in range(len(seq) - n + 1):
        if tuple(seq[i:i + n]) in grams:
            bad.update(range(i, i + n))
    return [w for k, w in enumerate(words) if k not in bad]
