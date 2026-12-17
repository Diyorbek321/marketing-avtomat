# Marketing Avtomat — to'liq qo'llanma

Bu tizim Shanghai School marketingini bitta joydan boshqaradi. Video montaj, YouTube, Instagram/Facebook reklama va kontent rejaning hammasi brauzerdagi panelda, chatga yozmasdan ishlaydi.

**Panel manzili:** http://127.0.0.1:8787 (ish stolidagi **"Marketing Avtomat"** yorlig'i ham shu manzilni ochadi).

---

## 1. Tizim nima qiladi

| Modul | Siz nima qilasiz | Tizim nima qiladi |
|---|---|---|
| **Video zavod** | Raw videoni panelga tashlaysiz | Kliplarni ulaydi, jim joylarni kesadi, ovozni tozalaydi, hook, subtitr va outro qo'shadi. Natija: `reels.mp4` (to'liq), `reklama.mp4` (15–30 s), post matni, muqova |
| **YouTube** | Bir marta ulaysiz | Tayyor Reels'ni sarlavha, tavsif va teglar bilan jadval bo'yicha Shorts qilib yuklaydi |
| **Reklama (Meta)** | Budjetni tanlab, "Yoqish"ni bosasiz | Videodan to'liq kampaniya yaratadi (auditoriya, kreativ, matn). Har kuni statistikani tahlil qilib, tavsiya yozadi. Xohlasangiz, natijasiz kampaniyani o'zi to'xtatadi |
| **Kontent reja** | Haftalik rejani o'qib, suratga olasiz | Har hafta suratga olishga tayyor ssenariylar yozadi: sekundlab matn, kadr va CTA |
| **Telegram** | Bir marta ulaysiz | Har bir hodisa haqida guruhga xabar yuboradi |

**Oddiy ish kuni:**
1. Dushanba ertalab Telegram'ga haftalik kontent reja keladi.
2. Ssenariy bo'yicha video suratga olasiz.
3. Videoni panelga tashlaysiz va 5–15 daqiqada tayyor montaj chiqadi.
4. Video YouTube'ga o'zi chiqadi. Reklama qilmoqchi bo'lsangiz, "🎯 Reklama qilish" tugmasini bosasiz.
5. Har kuni soat 09:00 da reklama hisoboti keladi.

> Pul sarflaydigan hech bir amal o'zi bajarilmaydi. Tizim yaratgan reklama doim **to'xtatilgan** holatda turadi. Pul faqat siz panelda "Yoqish"ni bosib, tasdiqlaganingizdan keyin sarflanadi.

---

## 2. Ishga tushirish va to'xtatish

Tizim Mac yoqilganda o'zi ishga tushadi. Ikki fon xizmati bor:

| Xizmat | Vazifasi |
|---|---|
| `uz.shanghai.marketing` | Panel va rejalashtiruvchi: YouTube, hisobot, kontent reja |
| `uz.shanghai.videozavod` | Video zavod. `kirish/` papkasini har daqiqa tekshiradi |

**Terminal buyruqlari** (`eduly_deploy/marketing-avtomat` papkasida):

```
./ornatish.sh            # o'rnatish / qayta o'rnatish (ikkala xizmatni yoqadi)
./ornatish.sh --ochir    # ikkala xizmatni o'chirish
./ornatish.sh --holat    # ishlayaptimi yo'qmi
```

**Muhim:** Mac yoqiq turishi kerak. Uyqu rejimida ham ish to'xtaydi. *Tizim sozlamalari → Energiya* bo'limida "displey o'chganda uxlamasin" ni yoqing, yoki kechasi qopqog'ini yopmang.

---

## 3. AI sozlash

Tizim AI'dan hook, subtitr, post matni, reklama tahlili va ssenariy yozish uchun foydalanadi. Ikki rejim bor (*Sozlamalar → AI*):

### 3.1. Claude obunasi (hozirgi rejim, tavsiya etiladi)
Shu Mac'dagi `claude` dasturi ishlatiladi, ya'ni sizning Claude obunangiz. Qo'shimcha to'lov yo'q. Hech narsa sozlash shart emas.

Agar AI ishlamay qolsa, Terminal'da `claude` deb yozing. U kirishni so'rasa, qayta kiring.

### 3.2. Anthropic API kaliti (SaaS va server uchun)
1. https://console.anthropic.com saytiga kiring yoki ro'yxatdan o'ting.
2. **Billing** bo'limida karta qo'shing va balansni to'ldiring (masalan, $20).
3. **API Keys → Create Key** ni bosing, nom bering (masalan, `marketing-avtomat`) va kalitni nusxa oling. U `sk-ant-` bilan boshlanadi va faqat bir marta ko'rsatiladi.
4. Panel: *Sozlamalar → AI*. Rejimni "Anthropic API kaliti" ga o'zgartiring, kalitni qo'ying, **Saqlash** va **AI'ni tekshirish** tugmalarini bosing.

Kalit kiritmasdan ham ishlatish mumkin: Terminal'da `ant auth login` buyrug'ini bering. Tizim shu kirishdan foydalanadi.

Model: `claude-opus-5-5`. Taxminiy narx: bitta video uchun $0.05–0.15, haftalik reja va hisobot uchun $0.10–0.30.

---

## 4. YouTube ulash

Kerak bo'ladi: kanal egasi bo'lgan Google hisobi va taxminan 15 daqiqa vaqt.

### 4.1. Google Cloud loyiha
1. https://console.cloud.google.com ga o'sha Google hisobi bilan kiring.
2. Tepadagi loyiha tanlagichida **New Project** ni bosing, nom: `Shanghai Marketing`, keyin **Create**.
3. Chap menyuda **APIs & Services → Library** ni oching. `YouTube Data API v3` ni qidirib toping va **Enable** ni bosing.

### 4.2. OAuth ruxsat oynasi (consent screen)
1. **APIs & Services → OAuth consent screen** (yangi interfeysda **Google Auth Platform**) ga o'ting.
2. **Get started** ni bosing. App name: `Shanghai Marketing`. Support email: o'zingizning pochtangiz.
3. Audience: **External**. Contact email: o'zingizning pochtangiz. **Create** ni bosing.
4. **Data Access → Add or remove scopes** ni oching. Quyidagi ikkitasini qo'shib, saqlang:
   - `https://www.googleapis.com/auth/youtube.upload`
   - `https://www.googleapis.com/auth/youtube.readonly`
5. **Audience** bo'limida **Publish app** ni bosib, holatini **In production** qiling.

> Nega "In production": ilova "Testing" holatida qolsa, Google ruxsatni **har 7 kunda bekor qiladi** va yuklash to'xtab qoladi. "In production" holatida ruxsat doimiy bo'ladi. Ulash paytida "Google hasn't verified this app" degan ogohlantirish chiqadi. Bu normal holat: **Advanced → Go to Shanghai Marketing (unsafe)** ni bosing. Bu ilova faqat sizniki.

### 4.3. Client ID olish
1. **APIs & Services → Credentials → Create credentials → OAuth client ID** ni oching.
2. Application type: **Desktop app**. Nom: `Marketing Avtomat`. **Create** ni bosing.
3. Chiqqan oynada **Download JSON** ni bosing.
4. Yuklangan faylni (`client_secret_....json`) TextEdit bilan oching va butun matnini nusxa oling.

### 4.4. Panelda ulash
1. *Sozlamalar → YouTube*: JSON matnini "Google OAuth client JSON" maydoniga qo'ying va **Saqlash** ni bosing.
2. **YouTube'ni ulash** tugmasini bosing. Google oynasida kanal egasi hisobini tanlang va ruxsat bering.
3. Panel qaytadi va "Kanal ulangan" yozuvi chiqadi.
4. Avtomatik yuklash kerak bo'lsa, "Yangi video tayyor bo'lishi bilan avtomatik navbatga qo'yish" ni belgilang. Chiqish vaqtlarini yozing (masalan, `12:00, 19:00`) va saqlang.

### 4.5. Kvota
Google kuniga 10 000 birlik beradi. Bitta video yuklash taxminan 1 600 birlik oladi, ya'ni **kuniga 6 tagacha video** yuklash mumkin. Bu yetarli.

### 4.6. Videolar "private" chiqsa (API audit)
Google qoidasiga ko'ra, 2020-yildan keyin ochilgan va hali **tekshiruvdan (audit) o'tmagan** loyihalar yuklagan videolar avtomatik **private** bo'ladi. Panelda buni "YouTube: private" yozuvi ko'rsatadi.
- **Vaqtincha yechim:** YouTube Studio'da videoni ochib, Visibility → Public qiling. Bu 10 soniya oladi.
- **Doimiy yechim:** auditga ariza bering: https://support.google.com/youtube/contact/yt_api_form. "YouTube API Services - Audit and Quota Extension Form" ni tanlang. Javob odatda 1–4 hafta ichida keladi. Arizada "o'z kanalimizga o'z videolarimizni avtomatik yuklash uchun ichki vosita" deb yozing.

---

## 5. Meta reklama (Instagram + Facebook) ulash

Kerak bo'ladi: Meta Business portfoliosi (Business Manager), unda reklama kabineti, Facebook sahifa va sahifaga ulangan Instagram professional hisobi. Taxminan 20–30 daqiqa vaqt oladi.

### 5.1. Business portfolio va aktivlar
1. https://business.facebook.com ga kiring. Portfolio bo'lmasa, **Create a business portfolio** ni bosing.
2. *Settings → Accounts → Pages*: Shanghai School Facebook sahifasi shu yerda bo'lsin (**Add → Add a Page**).
3. *Settings → Accounts → Instagram accounts*: @shanghai_school ni qo'shing (**Add**). Instagram **professional (Business)** hisob bo'lishi va Facebook sahifaga ulangan bo'lishi kerak.
4. *Settings → Accounts → Ad accounts*: reklama kabineti shu yerda bo'lsin. Kabinetga **to'lov usuli** (karta) qo'shilgan bo'lishi shart. Busiz reklama yoqilmaydi.

### 5.2. Meta ilova (token uchun kerak)
1. https://developers.facebook.com/apps ga kiring va **Create App** ni bosing.
2. Nom: `Shanghai Marketing Avtomat`. Use case: **Other**, keyin turi **Business**.
3. Business portfolio sifatida Shanghai School portfoliosini tanlang va **Create app** ni bosing.
4. Ilova panelida **Add product → Marketing API → Set up** ni bosing.

### 5.3. System User va token
System User "robot foydalanuvchi" hisoblanadi. Uning tokeni muddati tugamaydi va xodim ishdan ketsa ham ishlashda davom etadi.
1. business.facebook.com → *Settings → Users → System users → Add*. Nom: `marketing-avtomat`, rol: **Admin**.
2. Yaratilgan System User'ni tanlang va **Assign assets** ni bosing:
   - **Ad accounts** → kabinetingiz → **Manage ad account** (to'liq nazorat)
   - **Pages** → sahifangiz → hamma ruxsatlar (**Full control**)
   - **Instagram accounts** → @shanghai_school → to'liq nazorat
3. *Settings → Accounts → Apps*: 5.2-qadamda yaratilgan ilova ko'rinib turgan bo'lsin. System User'ga ham shu ilovani **Assign** qiling.
4. System User sahifasida **Generate token** ni bosing:
   - App: `Shanghai Marketing Avtomat`
   - Token expiration: **Never**
   - Permissions: `ads_management`, `ads_read`, `business_management`, `pages_show_list`, `pages_read_engagement`, `pages_manage_ads`, `pages_manage_metadata`, `instagram_basic`, `instagram_manage_messages`, `instagram_manage_insights`, `instagram_manage_comments` (oxirgi ikkitasi — AI Office'dagi Nigora Instagram statistikasini o'qishi uchun)
5. **Generate** ni bosing va tokenni nusxa oling. U `EAA` bilan boshlanadi va faqat bir marta ko'rsatiladi.

### 5.4. Panelda ulash
1. *Sozlamalar → Meta reklama*: tokenni qo'ying va **Saqlash** ni bosing.
2. **🔎 Kabinet va sahifalarni topish** tugmasini bosing. Ro'yxatdan reklama kabinetini va sahifani (Instagram bilan birga) tanlang, keyin **Saqlash** ni bosing.
   - Ro'yxat bo'sh chiqsa, 5.3-qadamning 2-bandida aktiv biriktirilmagan.
3. *Reklama* bo'limida **🔌 Ulanishni tekshirish** ni bosing. Kabinet nomi, valyutasi va holati chiqadi. Holat "faol" bo'lishi kerak.

### 5.5. Birinchi reklama
1. *Video zavod* bo'limida tayyor video ustidagi **🎯 Reklama qilish** ni bosing.
2. Kunlik budjet va necha kun ishlashini yozing, keyin **Qoralama yaratish** ni bosing. Video Meta'ga yuklanadi va kampaniya, auditoriya, kreativ hamda reklama **to'xtatilgan** holatda yaratiladi (1–3 daqiqa).
3. *Reklama → Tizim yaratgan kampaniyalar* bo'limida **Ads Manager** tugmasi bilan reklama ko'rinishini tekshiring.
4. Hammasi to'g'ri bo'lsa, **▶ Yoqish** ni bosing va jami summani tasdiqlang. Meta reklamani odatda 15 daqiqa–24 soat ichida tekshiruvdan o'tkazadi.

**Maqsad turlari** (*Sozlamalar → Meta*):
- **Instagram Direct'ga xabar** (standart): odam reklamani bosadi va Direct'ga yozadi. O'quv markazi uchun eng yaxshi lid manbai. Ishlashi uchun Instagram sahifaga ulangan bo'lishi va Instagram'da **Settings → Messages → Connected tools → Allow access to messages** yoqilgan bo'lishi kerak.
- **Havolaga o'tish**: Telegram bot yoki saytga yo'naltiradi. "Havola" maydonini to'ldiring.

### 5.6. AI targetolog
- **Kunlik hisobot** (*Sozlamalar → Meta → Har kuni hisobot*): har kuni belgilangan soatda oxirgi 7 kunlik statistika olinadi. AI xulosa, nima ishlayotgani, nima pulni bekorga sarflayotgani, raqamli tavsiyalar va 3 ta yangi kreativ g'oya yozadi. Hisobot *Reklama → AI hisobotlari* bo'limiga va Telegram'ga keladi.
- **Avto-qoida** (standart holatda o'chiq): 7 kunda belgilangan summadan ko'p sarflab, birorta ham natija (xabar yoki bosish) bermagan kampaniyani o'zi to'xtatadi. Bu qoida faqat to'xtatadi: hech qachon yoqmaydi va budjetni oshirmaydi.
- Budjetni oshirish yoki yangi auditoriyani sinash qarori sizda qoladi. AI tavsiya beradi, qaror esa siz bilan.

---

## 6. Telegram xabarnomalar

1. Telegram'da **@BotFather** ga `/newbot` deb yozing. Nom va username bering (masalan, `shanghai_marketing_bot`). BotFather bergan tokenni nusxa oling (`123456789:AA...`).
2. Xabarlar keladigan guruh oching yoki mavjud guruhni tanlang. Botni guruhga qo'shing va guruhda istalgan xabar yozing.
3. Brauzerda quyidagi manzilni oching (`<TOKEN>` o'rniga tokeningizni qo'ying):
   `https://api.telegram.org/bot<TOKEN>/getUpdates`
   Javobdagi `"chat":{"id":-100...` qatoridagi raqam chat ID hisoblanadi. Shaxsiy chat uchun botga `/start` deb yozing, u holda ID musbat raqam bo'ladi.
4. Panel: *Sozlamalar → Telegram*. Token va chat ID ni qo'ying, "Hodisalar haqida xabar yuborish" ni belgilang, **Saqlash** va **Sinov xabari yuborish** tugmalarini bosing.

---

## 7. Tasdiqlangan faktlar (narx, kurs, bo'sh joy)

AI raqamni o'zi o'ylab topmaydi. Kurslar, narxlar, filiallar va bo'sh joylar `eduly_deploy/skriptlar/markaz-malumot.json` faylidan olinadi.
- `avto` qismi bazadan yangilanadi. Terminal'da `eduly_deploy` papkasida quyidagini bering:
  `python3 backend/scripts/dump_script_facts.py`
  Oyiga kamida bir marta yangilab turing.
- `qolda` qismini (manzil, sinov dars tartibi va hokazo) faylni ochib, qo'lda to'ldirasiz.
- *Sozlamalar → Brend → Qat'iy taqiqlar* bo'limi: AI hech qachon yozmaydigan gaplar ro'yxati (Qur'on darslari, "xalqaro sertifikat", "kafolat", "eng zo'r" va hokazo). Yangi qoida kerak bo'lsa, shu yerga yangi qator qo'shing.

---

## 8. Video zavod: yaxshi natija uchun

- **Suratga olish:** telefon vertikal, yuz kadrning yuqori yarmida bo'lsin, yorug'lik yuzga tushsin. Mikrofon (petlichka) bo'lsa, subtitr ancha aniq chiqadi.
- **Bir nechta klip:** bitta video nomi bilan birga yuklang. Ular fayl nomi bo'yicha tartibda ulanadi (01, 02, 03...).
- **Musiqa:** `musiqa/` papkasiga mp3 qo'ying. Har bir videoga tasodifiy bittasi past ovozda qo'yiladi. Mualliflik huquqi bor musiqa (mashhur qo'shiqlar) Instagram va YouTube'da videoni bloklashi mumkin.
- **Logo va outro rasmi:** `brend/logo.png` (shaffof fonli) va `brend/avatar.jpg` (kvadrat).
- **Tekshirish:** o'zbekcha nutqni tanish taxminan 90% aniq. Joylashdan oldin videoni bir marta ko'rib chiqing, ayniqsa ismlar va atamalarni.
- **Tezlik:** 30 soniyalik video taxminan 3–5 daqiqa, 2 daqiqalik video esa 10–15 daqiqa oladi.

---

## 9. Muammolar va yechimlar

| Belgi | Sabab | Yechim |
|---|---|---|
| Panel ochilmaydi | Xizmat to'xtagan | Terminal: `./ornatish.sh` |
| Video `kirish/` da turib qoldi | Zavod xizmati to'xtagan | Panel → Video zavod → **⚡ Hozir ishga tushir** yoki `./ornatish.sh` |
| Video "Xatolar"ga tushdi | Fayl buzilgan yoki ovozsiz | Xato logini o'qing. Asl kliplar `_ishlangan/` papkasida saqlanadi, qayta yuklash mumkin |
| Subtitr juda xato | Shovqin yoki mikrofon uzoqda | Petlichka ishlating. Sozlamalarda nutq tili to'g'ri tanlanganini tekshiring |
| "AI javob bermadi" | Claude kirishi tugagan | Terminal'da `claude` buyrug'i bilan qayta kiring yoki API rejimiga o'ting |
| YouTube: "invalid_grant" | Ruxsat bekor bo'lgan (Testing rejimi) | 4.2-qadamning 5-bandi: **In production**, keyin **Qayta ulash** |
| YouTube: "quotaExceeded" | Kunlik kvota tugagan | Ertasi kuni o'zi davom etadi |
| Meta: "(190) token" xatosi | Token o'chirilgan | 5.3-qadamdagi tokenni qayta yarating |
| Meta: "(100) ... permission" | Aktiv biriktirilmagan | 5.3-qadamning 2-bandi |
| Meta: Direct reklama yaratilmadi | Instagram xabarlariga ruxsat yo'q | 5.5-qadam, "Instagram Direct'ga xabar" bandi |
| Reklama yoqildi, lekin ko'rinmaydi | Meta tekshiruvi yoki to'lov | Ads Manager'da holatni ko'ring: "In review" yoki "Payment issue" |

Har bir hodisa *Jurnal* bo'limida yoziladi. Batafsil log: `data/brands/shanghai-school/jurnal.log`.

---

## 10. Xavfsizlik

- Panel faqat shu kompyuterdan ochiladi (`127.0.0.1`). Tarmoqdagi boshqa qurilmalar va internet unga kira olmaydi.
- Token va kalitlar `data/brands/shanghai-school/maxfiy.json` faylida saqlanadi. Uni faqat Mac foydalanuvchisi o'qiy oladi va fayl git'ga tushmaydi.
- Tokenni chatga, Telegram'ga yoki boshqa joyga yubormang. Token tarqalib ketsa: Meta'da System User → **Revoke tokens**, Google'da https://myaccount.google.com/permissions → ilovani olib tashlang. Keyin yangisini yarating.

---

## 11. Papkalar

```
eduly_deploy/marketing-avtomat/
  server.py            panel + API
  scheduler.py         fon vazifalari (YouTube, hisobot, kontent)
  core/                sozlamalar, AI, xabarnomalar, brend konteksti
  modules/zavod.py     video zavod
  modules/youtube.py   YouTube
  modules/meta.py      Meta reklama (AI targetolog)
  modules/kontent.py   kontent reja
  modules/video/       montaj skriptlari va ovoz effektlari
  web/index.html       panel
  data/brands/<brend>/ sozlamalar, maxfiy kalitlar, holat, hisobotlar, rejalar

~/video-loyihalar/zavod/       (ish stolida "Video Zavod")
  kirish/      yangi raw videolar
  tayyor/      tayyor natijalar
  ish/         oraliq fayllar (o'chirish mumkin)
  _ishlangan/  ishlangan asl kliplar
  xato/        xato bo'lgan ishlar
  musiqa/, brend/
```

---

## 12. SaaS'ga o'tish rejasi

Tizim boshidan bir nechta brend uchun qurilgan: har bir brendning sozlamalari, kalitlari va holati `data/brands/<brend>/` papkasida alohida turadi. Boshqa o'quv markazlariga sotish uchun quyidagi bosqichlar kerak:

1. **Server:** Mac o'rniga GPU'li bulut server. Whisper va HyperFrames render shu yerda ishlaydi, video navbati uchun Redis yoki RQ.
2. **Ma'lumotlar bazasi:** `data/brands/*` papkalari o'rniga PostgreSQL. Jadvallar: `tenants`, `settings`, `secrets` (shifrlangan), `videos`, `queue`, `campaigns`, `reports`.
3. **Kirish:** foydalanuvchi va parol, har brendga rollar (egasi, SMM, operator). Panel `127.0.0.1` o'rniga HTTPS domenda ishlaydi.
4. **Ulanishlar:** Google va Meta ilovalari bitta (bizniki) bo'ladi. Mijoz faqat "Ulash" tugmasini bosadi, token qo'lda kiritilmaydi. Buning uchun Google'da OAuth verification va Meta'da App Review (Advanced Access) dan o'tish kerak.
5. **AI:** faqat API rejimi. Har mijozning sarfi alohida hisoblanadi.
6. **Faktlar:** `markaz-malumot.json` o'rniga mijozning CRM'idan (Eduly) avtomatik sinxronlash.
7. **To'lov:** obuna tariflari (oyiga N video, M kampaniya) va Payme/Click orqali to'lov.

Hozirgi kod modullarga bo'lingan (`core`, `modules`), shuning uchun bu o'tish kodni qaytadan yozishni emas, saqlash qatlamini almashtirishni talab qiladi.

---

## 13. AI Office ulash (MCP)

AI Office internetda ishlaydi, bu tizim esa shu Mac'da. AI Office tizimni **MCP server** orqali boshqaradi. U statistikani o'qiydi, ssenariy yozdiradi, reklama qoralamasini tayyorlaydi va ruxsat berilsa, limit ichida reklamani yoqadi.

| Qism | Qiymat |
|---|---|
| MCP server (ichki) | `http://127.0.0.1:8788/mcp`. Panel bilan birga o'zi ishga tushadi |
| Transport | Streamable HTTP |
| Avtorizatsiya | `Authorization: Bearer mak_...` (panel → AI Office → Tokenlar) |
| Audit | Har bir so'rov (rad etilgani ham) panel → AI Office → Audit jurnaliga yoziladi |

### 13.1. Ruxsatlar (scope)

| Ruxsat | Vositalar | Pul |
|---|---|---|
| **Ko'rish va hisobot** (`oqish`) | `holat`, `videolar`, `video_tafsilot`, `youtube_navbati`, `reklama_statistika`, `hisobotlar_royxati`, `hisobot_oqish`, `kontent_rejalar`, `eduly_lidlar`, `vazifa_holati` | Yo'q |
| **Kontent** (`kontent`) | `kontent_reja_yarat`, `ssenariy_yoz`, `youtube_navbatga_qoy` | Yo'q |
| **Reklama qoralamasi** (`reklama_qoralama`) | `reklama_qoralama_yarat` (doim TO'XTATILGAN), `reklama_toxtat`, `reklama_hisobot_yarat` | Yo'q |
| **Reklamani yoqish/budjet** (`reklama_pul`) | `reklama_yoq`, `reklama_budjet` | **Ha**, limit ichida |

`reklama_pul` uchun himoya qatlamlari:
- AI faqat shu tizim yaratgan kampaniyani yoqa oladi. Kabinetdagi boshqa kampaniyalarga tega olmaydi.
- **Bitta kampaniya limiti:** kunlik budjet "max_kampaniya_budjet"dan oshmaydi (standart 10).
- **Jami limit:** hozir yoqilgan barcha kampaniyalarning kunlik budjetlari yig'indisi "kunlik_jami_limit"dan oshmaydi (standart 20).
- Har bir yoqish yoki budjet o'zgarishi haqida Mac va Telegram'ga darhol xabar keladi. Yoqishda sabab ko'rsatish majburiy.
- Limitdan katta har qanday amalni faqat siz panel orqali qila olasiz.
- **Favqulodda to'xtatish:** panel → AI Office → "ulanishga ruxsat berish" katagini olib, saqlang. Barcha tokenlar darhol to'xtaydi.

Tavsiya: har bir AI xodimga alohida token bering. Masalan, "Marketolog" uchun `oqish` va `kontent`, "Targetolog" uchun `oqish` va `reklama_qoralama`. `reklama_pul`ni avval bir-ikki hafta kuzatib, keyin qo'shing.

### 13.2. Tunnel: AI Office'ni shu Mac'ga ulash

Bulutdagi AI Office `127.0.0.1`ga ulana olmaydi. Unga doimiy **https** manzil kerak. Panelning o'zi (8787) internetga ochilmaydi: tunnel faqat MCP portini (8788) ochadi va u token bilan himoyalangan.

**A variant: Tailscale Funnel (eng oson, domen kerak emas, bepul)**
1. https://tailscale.com/download dan Mac ilovasini o'rnating va hisob oching (Google bilan kirsa bo'ladi).
2. https://login.tailscale.com/admin/dns sahifasida **HTTPS Certificates**ni yoqing.
3. https://login.tailscale.com/admin/acls sahifasida Funnel'ga ruxsat bering. Birinchi buyruqda Tailscale havola beradi, uni ochib "Enable" bosish yetarli.
4. Terminalda:
   ```
   /Applications/Tailscale.app/Contents/MacOS/Tailscale funnel --bg 8788
   ```
5. Buyruq `https://<mac-nomi>.<tailnet>.ts.net` ko'rinishidagi manzilni chiqaradi. Uni panel → AI Office → **Tashqi manzil**ga yozing.
6. AI Office'ga beriladigan manzil: `https://<mac-nomi>.<tailnet>.ts.net/mcp`

**B variant: Cloudflare Tunnel (o'z domeningiz bilan, masalan `marketing.shanghai-edu.uz`)**
Domen DNS'i Cloudflare'da bo'lishi kerak.
```
brew install cloudflared
cloudflared tunnel login
cloudflared tunnel create marketing
cloudflared tunnel route dns marketing marketing.shanghai-edu.uz
```
`~/.cloudflared/config.yml` faylini yarating:
```
tunnel: marketing
credentials-file: /Users/<siz>/.cloudflared/<tunnel-id>.json
ingress:
  - hostname: marketing.shanghai-edu.uz
    service: http://127.0.0.1:8788
  - service: http_status:404
```
Keyin `sudo cloudflared service install` buyrug'i tunnelni Mac yoqilganda o'zi ishga tushiradi.

Tekshirish (token bilan): `curl -s -X POST https://<manzil>/mcp -H "Authorization: Bearer mak_..." -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream" -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'`. Javobda 18 ta vosita chiqishi kerak. Tokensiz so'rov `401` qaytaradi.

### 13.3. AI Office tomonida

1. Panel → AI Office → **Token yaratish** (nom va ruxsatlarni tanlang). Token faqat bir marta ko'rsatiladi, shu zahoti nusxalang.
2. AI Office'da yangi MCP ulanish (custom connector) qo'shing:
   - URL: `https://<tashqi-manzil>/mcp`
   - Header: `Authorization: Bearer mak_...`
3. AI xodimga ko'rsatma bering. Masalan: *"Har dushanba `reklama_statistika` va `eduly_lidlar`ni ko'rib, xulosa yoz. Natijasiz kampaniyani `reklama_toxtat` bilan to'xtat."*

Uzoq ishlar (reja, ssenariy, qoralama, hisobot) darhol `vazifa` id qaytaradi. Natijani 1–3 daqiqadan keyin `vazifa_holati` bilan so'rash kerak. MCP server bu tartibni AI Office'ga o'zi tushuntiradi.

### 13.4. Eduly CRM tokeni (faqat o'qish)

Bu token reklama haqiqatan lid va o'quvchi olib kelyaptimi, shuni o'lchash uchun kerak. AI faqat jamlangan raqamlarni oladi: manba, kanal, bosqich, kurs va kunlar bo'yicha lidlar soni. Ism va telefonlar uzatilmaydi.

1. Eduly backend'ida AI token funksiyasi (`app/core/api_tokens.py`) prod'ga chiqqan bo'lishi kerak. Chiqmagan bo'lsa, "Eduly'ni tekshirish" `401`/`404` xatosini beradi.
2. Prod serverda token yarating (token faqat bir marta chiqadi):
   ```
   cd <backend papkasi>
   PYTHONPATH=. venv/bin/python scripts/ai_agent_token.py create \
       --email ai-agent@shanghai-edu.uz --center 4 --extra-centers 3 --scope read
   ```
3. `edk_...` tokenni panel → AI Office → **Eduly API tokeni**ga qo'ying, saqlang va "Eduly'ni tekshirish"ni bosing.

Token ulangach, kunlik reklama hisobotiga Eduly lidlari ham qo'shiladi va AI bitta lid hamda bitta o'quvchi narxini hisoblaydi.

---

## 14. Avto-video (suratga olmasdan video)

Panel → **🎞 Avto-video**. Tizim haqiqiy ma'lumotdan 12–15 soniyalik tayyor Reels (9:16) yasaydi. Raqamlar qo'lda yozilmaydi.

| Video turi | Ma'lumot qayerdan | Qachon yasaladi |
|---|---|---|
| **O'quvchi natijasi** | Sayt → Natijalar (Eduly → Veb-sayt → Natijalar) | Saytga yangi natija qo'shilishi bilan (soatiga tekshiradi) |
| **Natijalar jamlanmasi** | Saytdagi barcha natijalar | Haftalik navbatda |
| **Ustoz bilan tanishuv** | Sayt → Ustozlar (rasm, fan, qisqa ma'lumot) | Haftalik navbatda |
| **Guruhga qabul** | Faktlar fayli: qabul ochiq guruhlar, jadval, oylik narx, kam joy qolganda "Faqat N ta joy qoldi" | Haftalik, faktlar yangi bo'lsa |
| **Markaz raqamlarda** | Faktlar fayli: faol o'quvchilar, kurslar, guruhlar | Haftalik, oyiga bitta |

Har bir video `tayyor/` papkasiga Video zavod videolari bilan birga tushadi: `reels.mp4`, `muqova.jpg`, `post.txt` (AI yozadi, taqiqlarga rioya qiladi). Shuning uchun YouTube avto-navbati, Meta reklama qoralamasi va AI Office ular bilan ham ishlaydi.

**Muhim qoidalar:**
- **Eski raqam reklamaga chiqmaydi.** Faktlar fayli 30 kundan eski bo'lsa (sozlanadi), "Guruhga qabul" va "Markaz raqamlarda" videolari yasalmaydi. "🔄 Faktlarni yangilash" tugmasi `backend/scripts/dump_script_facts.py` ni ishga tushiradi. U prod bazadan faqat o'qiydi va shu Mac'dagi SSH kalitingiz bilan ishlaydi.
- **Natija va ustoz videolari saytdagi ma'lumotni aynan ko'rsatadi.** Videoga chiqadigan narsani saytda (Eduly → Veb-sayt) to'g'rilang: ism, ball, rasm, ustoz haqida matn. Natija rasmi sifatida IELTS hisobotining o'zi (tug'ilgan sana, nomzod raqami bilan) emas, o'quvchi surati yoki brendlangan karta qo'yish tavsiya etiladi.
- **"Yangi natija darhol"** faqat rejim yoqilgandan keyin saytga qo'shilgan natijalarga ishlaydi. Eski natijalar haftalik navbatda chiqadi.
- **Fon musiqasi:** `musiqa/` papkasiga mp3 qo'ying (masalan, YouTube Audio Library'dan). Hozircha videolarda faqat ovoz effektlari bor.
- **Qo'lda tahrirlash:** har bir videoning HyperFrames loyihasi `ish/avto-...` papkasida saqlanadi (`ish_papka`, natija.json ichida). Uni HyperFrames desktop ilovasida ochib, matn yoki rangni o'zgartirib, qayta render qilish mumkin.

## 15. DaVinci Resolve'da qo'lda tahrirlash

Video zavod tayyorlagan videoni DaVinci'da o'zingiz o'zgartirmoqchi bo'lsangiz:

1. Panel → Video zavod → videoning kartasida **🎬 DaVinci** tugmasini bosing (taxminan 30 soniya).
2. `~/Movies/DaVinci-montaj/<video nomi>/` papkasi ochiladi.
3. DaVinci Resolve → yangi loyiha → **File → Import → Timeline…** → `montaj.fcpxml`.
4. "Automatically set project settings" va "Automatically import source clips"ni belgilang.

Timeline'da:
- **V1**: asl yozuv bo'laklari. Kesilgan joylarni cho'zish yoki qisqartirish mumkin.
- **V2**: shaffof grafika (hook, subtitr, outro).

Papkada `subtitr.srt` ham bor.
Avto-videolar suratga olinmagani uchun ularda bu tugma yo'q.

## 16. Uzun YouTube video (16:9) va undan Shorts

1. Panel → Video zavod → video turini **"Uzun YouTube video (16:9) + undan Shorts"** qilib tanlang. Keyin dars, vebinar yoki suhbat yozuvini tashlang. Yoki Finder'da `kirish-uzun/<nom>/` papkasiga qo'ying.
2. Tizim o'zi:
   - kliplarni 1920×1080 ga ulaydi (tik video bo'lsa, yonlari xira fon bilan to'ldiriladi);
   - uzun jimliklarni qisqartiradi;
   - ovozni bir xil balandlikka keltiradi.
3. Keyin u tayyorlaydi:
   - transkript, `subtitr.srt`;
   - sarlavha va tavsif (3 tadan ko'p bob bo'lsa, boblar bilan);
   - teglar va 1280×720 muqova.
4. Eng kuchli 2-4 lahza avtomatik `kirish/` ga tushadi. Zavod ulardan odatdagi Reels/Shorts yasaydi.
5. YouTube'ga yuklanganda "#shorts" qo'shilmaydi va muqova ham qo'yiladi. Muqova faqat telefon bilan tasdiqlangan kanalda ishlaydi.

Muhim:
- AI mavzuni aniq tushunmasa, video "tekshirish kerak" deb belgilanadi va YouTube'ga avtomatik chiqmaydi. Sarlavhani tekshirib, o'zingiz navbatga qo'ying.
- Uzun videoni reklama qilib bo'lmaydi. Undan chiqqan Shorts'ni reklama qiling.

## 17. Brend paketi (logo)

Fayllar `~/video-loyihalar/zavod/brend/` papkasida:

| Fayl | Qayerda ishlatiladi |
|---|---|
| `logo-asl.jpg` | asl logo (o'zgartirilmagan) |
| `logo.png` | fonsiz logo: Reels'da pastki suv belgisi va uzun video intro/outro |
| `logo-qora.png` | yozuvi qora logo: avto-videolarda (och fonda) tepada |
| `avatar.jpg` | Reels oxiridagi dumaloq rasm |
| `intro-169.mp4`, `outro-169.mp4` | uzun YouTube videoning boshi (2,4 s) va oxiri (5 s, telefon bilan) |

Logo yoki telefon o'zgarsa, intro va outro keyingi uzun videoda o'zi qayta yasaladi.
Yangi logo qo'ysangiz, `logo.png` va `logo-qora.png`ni qayta yasatish kerak (Claude'dan so'rang).
Logo qora fonda chizilgan, shuning uchun fonsiz nusxa yorqinlik bo'yicha ajratilgan.
Agar dizayneringizda shaffof PNG yoki SVG bo'lsa, uni qo'ysangiz yanada toza chiqadi.

## 18. B-roll (bepul lavhalar: Pixabay va Pexels)

Video zavod har bir Reels'ga gapga mos 2–5 ta qisqa (2–3 s) lavha qo'yadi. Ular har 6–8 soniyada bir chiqadi.
AI har bir lavha uchun joyni va inglizcha qidiruv so'zini tanlaydi. Tizim lavhani Pixabay yoki Pexels'dan yuklab, 9:16 ga moslaydi.
Ikkala saytdagi videolar bepul, reklamada ishlatish ham mumkin. Bir marta ishlatilgan lavha keyingi videolarda takrorlanmaydi.

Kalitlar (bepul, karta so'ralmaydi):
- **Pixabay**: pixabay.com da ro'yxatdan o'ting → pixabay.com/api/docs sahifasini oching → "key (required)" qatoridagi kalit.
- **Pexels** (ixtiyoriy, tik videolari va qidiruv aniqligi yaxshiroq): pexels.com/api → "Get Started" → ro'yxatdan o'ting → "Your API Key".

Kalitlarni Panel → Sozlamalar → Video zavod → "B-roll" bo'limiga kiriting.
B-roll'ni o'sha yerda bitta belgi bilan o'chirib qo'yish mumkin.
Pinterest yoki Instagram'dan olingan videolarni ishlatmang: ular mualliflik huquqi bilan himoyalangan, reklama bloklanishi mumkin.

## 19. Ovoz (ElevenLabs)

Videolarga diktor ovozi va chet tilidagi misollarning to'g'ri talaffuzi ElevenLabs orqali qo'shiladi.

**Kalit:** elevenlabs.io → kiring → chap pastda profil → **API Keys** → **Create API Key**.
Kerakli ruxsatlar: Text to Speech, Voices (o'qish), User (o'qish).
Kalitni Panel → Sozlamalar → **Ovoz** bo'limiga kiriting.

**Ovoz bo'limida:**
- **Oylik limit:** tarifingiz qancha belgi beradi va qanchasi qolgan.
- **Brend ovozi:** hamma videoda gapiradigan diktor. Hozir "Brend Ovoz" (sizning klonlangan ovozingiz) tanlangan.
- **Model:**
  - `eleven_v4`: eng sifatli.
  - `eleven_v4_turbo`: ikki baravar arzon.

  Ikkalasi ham o'zbekchani qo'llaydi.
- **Til ovozlari:** ingliz, rus, xitoy, koreys va arab misollarini o'qiydigan ovozlar. Bo'sh qolsa, misolni brend ovozi o'qiydi.
- **Sinab ko'rish:** matn yozib, ▶ bosing.

Yasalgan ovoz saqlanib qoladi: bir xil matn qayta so'ralsa, limitdan belgi olinmaydi.

Yangi ovoz qo'shish: elevenlabs.io → Voice Library → ovozni toping → "Add to my voices".
Keyin Ovoz bo'limida "↻ Ro'yxatni yangilash" tugmasini bosing.
Ustoz ovozini klonlash faqat ustozning roziligi bilan qilinadi.

**Avto-videolarda diktor.** Avto-video sozlamasida "Diktor ovozi" belgisi yoqilgan bo'lsa (u o'z-o'zidan yoqilgan), hamma avto-videolar brend ovozi bilan chiqadi:
- **Animatsion dars:** diktor qoidani tushuntiradi. Chet tilidagi misolni til ovozi o'qiydi (agar tanlangan bo'lsa), keyin "Ya'ni: …" deb tarjimasini aytadi. Testda avval savol va variantlar o'qiladi, to'g'ri javob ochilganda javob aytiladi.
- **Natija, ustoz, qabul, raqamlar:** qisqa diktor matni. Raqamlar o'zbekcha o'qiladi ("olti yarim").

Sahna uzunligi ovozga moslashadi, musiqa diktor ostida pasayadi, ovoz -14 LUFS ga keltiriladi.
Limitdan sarf: dars taxminan 800 belgi, natija videosi taxminan 150 belgi.


**Har bir video uchun ovoz tanlash.** Avto-video sahifasining tepasida **🎙 Diktor ovozi** ro'yxati bor:
- ⭐ Brend ovozi: Sozlamalar → Ovoz bo'limida tanlangan ovoz;
- istalgan o'zbekcha yoki boshqa tildagi ovoz (▶ Eshitish bilan sinab ko'ring);
- 🔇 Ovozsiz.

Tanlov shu sahifadagi hamma "Yasash" tugmalariga va mavzu bo'yicha darsga ta'sir qiladi. Panel oxirgi tanlovni eslab qoladi.

## 20. Videoni tahrirlash (subtitr va matn)

Video zavod → video kartasidagi **✏️ Tahrirlash** tugmasini bosing.
- **Subtitr:** har bir ibora alohida qatorda turadi. Vaqtni bossangiz, video o'sha joydan o'ynaydi. Kulrang yozuv Whisper eshitgan asl so'zlarni ko'rsatadi. Xato so'zni tuzatsangiz, qator oltin rangga kiradi.
- **Hook:** teg va ikki qator.
- **Post matni:** sarlavha, matn va heshteglar.

**Saqlash** bosilganda:
- subtitr yoki hook o'zgargan bo'lsa, video (reklama roligi bilan birga) 1–2 daqiqada **AI'siz** qayta render qilinadi;
- faqat matn o'zgargan bo'lsa, darhol saqlanadi.

Avto-videolarda subtitr yo'q, ularda faqat post matni tuzatiladi.

## 21. Tasdiqlash: hech narsa tekshirilmasdan chiqmaydi

Har bir yangi video **"Tekshirish kerak"** holatida tushadi. Video kartasidagi tugmalar:
- **✅ Tasdiqlash:** videoni YouTube'ga va reklamaga chiqarish mumkin bo'ladi. YouTube avto-yuklash yoqilgan bo'lsa, tasdiqlangan zahoti navbatga tushadi.
- **✕ Rad etish:** video hech qayerga chiqmaydi.
- **↩ Qaytarish:** tasdiqni bekor qiladi.

Tasdiqlangan videoni tahrirlasangiz, u qayta "Tekshirish kerak" holatiga o'tadi.
Bu qoida panel, jadval va AI Office uchun bir xil: AI ham tasdiqlanmagan videoni e'lon qila olmaydi.
Bosh sahifada tekshirish kutayotgan videolar ro'yxati turadi.

## 22. Zaxira va ogohlantirishlar

**Zaxira** har kuni soat 03:00 dan keyin o'zi olinadi va iCloud Drive → `Marketing-Avtomat-zaxira` papkasiga tushadi. Oxirgi 14 tasi saqlanadi.
- Ichida: sozlamalar, holat, kontent rejalar, jurnal, logo, intro va outro, kodning to'liq nusxasi (`kod.bundle`).
- Maxfiy kalitlar zaxiraga **kirmaydi**.
- Sozlamalar → Zaxira bo'limida "Hozir zaxira olish" tugmasi bor.

**Tiklash** (yangi Mac'da):
1. `git clone kod.bundle marketing-avtomat`
2. Arxivdagi `data/` papkasini `marketing-avtomat/data/` ga, `brend/` papkasini `~/video-loyihalar/zavod/brend/` ga ko'chiring.
3. `ornatish.sh` ni ishga tushiring, so'ng kalitlarni Sozlamalar'da qayta kiriting.

**Ogohlantirishlar** bosh sahifaning tepasida chiqadi:
- video zavod to'xtagan;
- diskda joy kam qolgan;
- zaxira 2 kundan beri olinmagan;
- ElevenLabs limiti tugayapti;
- oxirgi 24 soatda montaj xatosi bo'lgan.

## 23. Tunnel (AI Office uchun internet manzili)

Tunnel Cloudflare'ning bepul tunneli orqali ishlaydi. Internetga **faqat** MCP porti (8788) chiqadi, u token bilan himoyalangan. Panelning o'zi (8787) tashqariga chiqmaydi.
- `./tunnel.sh` tunnelni yoqadi. Mac yonganda u o'zi ishga tushadi.
- `./tunnel.sh --holat` hozirgi manzilni ko'rsatadi.
- `./tunnel.sh --ochir` tunnelni o'chiradi.

Bepul tunnel manzili Mac qayta yonganda **o'zgaradi**. Tizim yangi manzilni o'zi topadi, AI Office sahifasiga yozadi va sizga xabar beradi. O'shanda AI Office sozlamasidagi manzilni yangisiga almashtirasiz. Doimiy manzil kerak bo'lsa, Cloudflare akkaunti va domen bilan "nomli tunnel" qilinadi.

## 24. Telegram kanalga video post

Tasdiqlangan video kanalga sarlavha (qalin), post matni va heshteglar bilan, muqovasi bilan birga chiqadi.

**Ulash:**
1. Telegram'da **@BotFather** → `/newbot` → bot nomini bering → token oling.
2. Kanalingiz → Sozlamalar → Administratorlar → **botni qo'shing**, "Post joylash" huquqini yoqing.
3. Panel → Sozlamalar → Telegram:
   - bot tokenini kiriting;
   - **Kanal** maydoniga `@kanal_nomi` ni yozing;
   - "Kanalni tekshirish" tugmasini bosing.

**Ishlatish:**
- Video kartasidagi **✈️ Telegram** tugmasi videoni keyingi bo'sh vaqtga (09:00 / 19:00) navbatga qo'yadi.
- **Telegram kanal** sahifasida navbatni ko'rasiz. U yerdagi "Hozir joylash" tugmasi videoni darhol chiqaradi.
- **Avto-post** yoqilgan bo'lsa, video siz tasdiqlagan zahoti navbatga tushadi.

**Cheklovlar:**
- Faqat tasdiqlangan video chiqadi.
- 50 MB dan katta video avtomatik siqiladi.
- Izoh (caption) 1024 belgigacha: uzun matn oxiridan qisqartiriladi.

## 23. Shorts Studio (aralash kliplar + diktor + musiqa)

Telefonda olingan raw kliplarni tashlaysiz, tizim o'zi tanlaydi, kesadi, diktor ovozini va musiqani qo'shadi.

**Qanday ishlatiladi:** Panel → Video zavod → turi **"🎬 Shorts Studio"** → izoh maydoniga video nima haqida ekanini yozing
(masalan: "Koreys tili guruhining birinchi darsi, diktor bepul sinov darsga chaqirsin") → kliplarni tashlang.
Papka orqali: `kirish-studio/<nom>/` ichiga kliplar va ixtiyoriy `mavzu.txt`.

**Nima bo'ladi (5–10 daqiqa):**
1. Har klip 9:16 ga keltiriladi, nutq matnga aylantiriladi, har soniyadan bitta kadr olinadi.
2. AI kadrlarni KO'RIB va gaplarni o'qib ssenariy tuzadi. Ssenariy uch xil blokdan iborat:
   - **nutq**: odamning o'z gapi, asl ovozda (ustoz, o'quvchi intervyusi);
   - **diktor**: Brend Ovoz o'qiydigan matn, ustiga mos lavhalar qo'yiladi;
   - **lavha**: musiqa ostidagi qisqa tez montaj (masalan, boshida).
3. Diktor matni ElevenLabs'da ovozga aylanadi (bitta video uchun taxminan 300 belgi). Kadrlar ovoz uzunligiga moslab kesiladi.
4. Musiqa diktor yoki odam gapirganda avtomatik pasayadi, gap tugaganda yana ko'tariladi.
5. Hook, so'zma-so'z subtitr, logo va outro qo'shiladi: oddiy zavod bilan bir xil uslubda.

**Musiqa:** `musiqa/` papkasiga royalty-free mp3 tashlang. AI videoning kayfiyatini tanlaydi va shu nomdagi papkadan trek oladi:
`musiqa/energik`, `musiqa/iliq`, `musiqa/tantanali`, `musiqa/sokin`. Bunday papka bo'lmasa, `musiqa/` dagi istalgan trek olinadi.
Musiqa umuman bo'lmasa, video musiqasiz chiqadi va bu logda yoziladi.

**Natija:** `tayyor/<nom>/`: reels.mp4, ssenariy.txt (qaysi blok, qaysi kadr), post.txt, subtitr.srt, muqova.jpg.
Oddiy videolar kabi ✅ tasdiqlanmaguncha hech qayerga chiqmaydi.

**Qayta montaj:** tahlil (eng uzoq qism) saqlanadi. Ssenariy yoqmasa:
`.venv/bin/python -m modules.studio --qayta ~/video-loyihalar/zavod/ish/studio-<nom>-<vaqt>`
(AI yangi ssenariy yozadi; ish papkadagi `mavzu.txt`ni o'zgartirib, boshqa yo'nalish berish mumkin).

**Yaxshi natija uchun:** har klip 3–30 soniya bo'lsin; lavhalarda kamera barqaror tursin; gapirgan joyni mikrofonga yaqin oling;
bitta videoga 4–15 ta klip yetarli (24 tadan ko'pi olinmaydi). Sozlamalar (`sozlamalar.json` → `studio`): `uzunlik_min`/`uzunlik_max`
(soniya, standart 25–50), `musiqa_ovozi` (0.35), `atrof_ovozi` (diktor ostidagi klip ovozi, 0.12), `cta`.
