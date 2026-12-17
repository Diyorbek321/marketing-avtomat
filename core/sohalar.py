"""Soha presetlari: yangi brend yaratilganda sozlamalarning boshlang'ich qiymati shu yerdan olinadi.

Har bir preset AI'ga sohaning ohangi, odatiy CTA va B-roll uchun izlash so'zlarini beradi.
Mijoz keyin panelda hammasini o'zgartira oladi; preset faqat yaxshi boshlang'ich nuqta.
"""

SOHALAR = {
    "talim": {
        "biznes": "o'quv markazi",
        "nom": "Ta'lim / o'quv markazi",
        "brend": "O'quv markazi. Ohang iliq va ishonchli, murojaat 'Siz'. Asosiy taklif: bepul sinov dars.",
        "auditoriya": "o'quvchilar va ota-onalar",
        "cta": {"asosiy": "Bepul sinov darsga yoziling", "qisqa": "Bepul sinov darsi", "ovozli": "Bepul sinov darsiga yoziling!"},
        "kim_gapiradi": "ustoz / o'quvchi / administrator",
        "broll": ["classroom students", "teacher explaining", "studying books", "students laptop"],
        "taqiqlar": "- Natija kafolatini va'da qilma ('6 oyda B2' kabi).\n- Mubolag'a ishlatma ('eng zo'r', 'dunyoda eng').",
    },
    "restoran": {
        "biznes": "restoran",
        "nom": "Restoran / kafe / fast-food",
        "brend": "Ovqatlanish joyi. Ohang samimiy va ishtaha ochuvchi, murojaat 'Siz'. Asosiy taklif: buyurtma yoki stol band qilish.",
        "auditoriya": "mehmonlar va oilalar",
        "cta": {"asosiy": "Hoziroq buyurtma bering", "qisqa": "Buyurtma berish", "ovozli": "Hoziroq buyurtma bering!"},
        "kim_gapiradi": "oshpaz / ofitsiant / mehmon",
        "broll": ["cooking food closeup", "restaurant interior", "chef plating", "people eating together"],
        "taqiqlar": "- Sog'liq haqida da'vo qilma ('davolaydi', 'ozdiradi').\n- Narxni faqat tasdiqlangan menyudan ol.",
    },
    "gozallik": {
        "biznes": "go'zallik saloni",
        "nom": "Go'zallik saloni / barbershop",
        "brend": "Go'zallik xizmati. Ohang zamonaviy va g'amxo'r, murojaat 'Siz'. Asosiy taklif: navbatga yozilish.",
        "auditoriya": "mijozlar",
        "cta": {"asosiy": "Navbatga yoziling", "qisqa": "Navbat olish", "ovozli": "Hoziroq navbatga yoziling!"},
        "kim_gapiradi": "usta / mijoz / administrator",
        "broll": ["hair salon", "barber haircut", "makeup artist", "manicure closeup"],
        "taqiqlar": "- Tibbiy natija va'da qilma.\n- Boshqa salonlarni yomonlama.",
    },
    "klinika": {
        "biznes": "klinika",
        "nom": "Klinika / stomatologiya",
        "brend": "Tibbiy xizmat. Ohang xotirjam, ishonchli va mas'uliyatli, murojaat 'Siz'. Asosiy taklif: konsultatsiyaga yozilish.",
        "auditoriya": "bemorlar va ularning oilasi",
        "cta": {"asosiy": "Konsultatsiyaga yoziling", "qisqa": "Konsultatsiya", "ovozli": "Konsultatsiyaga yoziling!"},
        "kim_gapiradi": "shifokor / bemor / administrator",
        "broll": ["doctor consultation", "dental clinic", "medical equipment", "smiling patient"],
        "taqiqlar": "- Davolanish kafolatini berma ('100% tuzalasiz').\n- Tashxis qo'yma va dori tavsiya qilma.\n- Dahshatli yoki qonli tasvir tasvirlama.",
    },
    "dokon": {
        "biznes": "do'kon",
        "nom": "Do'kon / onlayn savdo",
        "brend": "Savdo. Ohang quvnoq va aniq, murojaat 'Siz'. Asosiy taklif: mahsulotni buyurtma qilish.",
        "auditoriya": "xaridorlar",
        "cta": {"asosiy": "Hoziroq buyurtma bering", "qisqa": "Buyurtma", "ovozli": "Hoziroq buyurtma bering!"},
        "kim_gapiradi": "sotuvchi / xaridor",
        "broll": ["shopping bags", "product closeup", "unboxing package", "store shelves"],
        "taqiqlar": "- Chegirma va narxni faqat tasdiqlangan ro'yxatdan ol.\n- 'Eng arzon' dema, agar isbot bo'lmasa.",
    },
    "xizmat": {
        "biznes": "xizmat ko'rsatuvchi kompaniya",
        "nom": "Xizmat ko'rsatish (ta'mir, avto, qurilish va h.k.)",
        "brend": "Xizmat ko'rsatuvchi biznes. Ohang professional va ishonchli, murojaat 'Siz'. Asosiy taklif: bepul hisob-kitob yoki qo'ng'iroq.",
        "auditoriya": "mijozlar",
        "cta": {"asosiy": "Bizga qo'ng'iroq qiling", "qisqa": "Qo'ng'iroq", "ovozli": "Hoziroq qo'ng'iroq qiling!"},
        "kim_gapiradi": "usta / mijoz",
        "broll": ["worker tools", "car service", "home renovation", "handshake customer"],
        "taqiqlar": "- Muddat va narxni kafolatlama, agar tasdiqlanmagan bo'lsa.",
    },
    "ekspert": {
        "biznes": "ekspert bloger",
        "nom": "Bloger / ekspert / shaxsiy brend",
        "brend": "Shaxsiy brend. Ohang jonli va foydali, murojaat 'Siz'. Asosiy taklif: obuna bo'lish.",
        "auditoriya": "obunachilar",
        "cta": {"asosiy": "Obuna bo'ling", "qisqa": "Obuna", "ovozli": "Kanalga obuna bo'ling!"},
        "kim_gapiradi": "ekspertning o'zi",
        "broll": ["city lifestyle", "working on laptop", "success motivation", "coffee notebook"],
        "taqiqlar": "- Moliyaviy yoki tibbiy kafolat berma.",
    },
    "boshqa": {
        "biznes": "biznes",
        "nom": "Boshqa",
        "brend": "Ohang samimiy va ishonchli, murojaat 'Siz'.",
        "auditoriya": "mijozlar",
        "cta": {"asosiy": "Bog'laning", "qisqa": "Bog'lanish", "ovozli": "Biz bilan bog'laning!"},
        "kim_gapiradi": "egasi / xodim / mijoz",
        "broll": ["business team", "happy customer", "city street"],
        "taqiqlar": "- Kafolat va mubolag'a ishlatma.",
    },
}

# Brend vizuali tanlanmasa ishlatiladigan neytral palitra.
VIZUAL_STANDART = {"asosiy": "#e4572e", "asosiy_toq": "#a83a1c", "ikkinchi": "#2f7bf6",
                   "matn": "#141414", "fon": "#f5f1ea", "xira": "#6b6460"}


def preset(soha):
    return SOHALAR.get(soha) or SOHALAR["boshqa"]
