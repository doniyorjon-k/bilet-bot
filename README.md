# Bilet kuzatuvchi bot

Bot eticket.uzrailpass.uz saytini har 10–20 soniyada tekshiradi. Siz tanlagan sanada
yangi joy paydo bo'lsa yoki joylar ko'paysa, Telegram'ga xabar yuboradi.

## Hozir qayerda ishlaydi
Bot **Google Cloud**'dagi bepul e2-micro serverda (loyiha `bilet-bot-125190`, us-central1-a)
systemd xizmati sifatida doimiy ishlaydi: server qayta yonsa ham o'zi ishga tushadi.
Holat serverda `/var/lib/bilet-bot/state.json`, token `/etc/bilet-bot.env` (faqat root o'qiydi).

Kodni yangilash: **avtomatik**. Server har 10 daqiqada GitHub'ni tekshiradi (`bilet-autoupdate.timer`):
yangi kod bo'lsa — sintaksisini tekshiradi, o'rnatadi, bot ishga tushmasa eski versiyaga qaytaradi
va adminga Telegram'da yozadi. Darhol yangilash kerak bo'lsa:
```
gcloud compute ssh bilet-bot --project bilet-bot-125190 --zone us-central1-a --command "sudo bilet-autoupdate"
```
Zaxira: har kuni 03:00 (Toshkent) holat `gs://bilet-bot-125190-backup/SANA/` ga nusxalanadi
(`bilet-backup.timer`), 30 kundan eskisi o'zi o'chadi. Tiklash:
```
gcloud storage cp gs://bilet-bot-125190-backup/SANA/state.json /tmp/ && sudo systemctl stop bilet-bot \
  && sudo install -o bilet -g bilet -m 600 /tmp/state.json /var/lib/bilet-bot/state.json && sudo systemctl start bilet-bot
```
Xavfsizlik: Debian xavfsizlik yangilanishlarini o'zi o'rnatadi (unattended-upgrades);
qayta yuklash kerak bo'lsa, 04:00 (Toshkent) da o'zi qayta yuklanadi.

Loglar:
```
gcloud compute ssh bilet-bot --project bilet-bot-125190 --zone us-central1-a --command "sudo journalctl -u bilet-bot -n 50 -o cat"
```
Google Cloud xarajatlari: billing hisobida **$1 lik byudjet** bor. Xarajat chiqsa (1%, 50%, 100%
yoki oy oxiriga $1 dan oshishi kutilsa), Google Pub/Sub (`billing-alerts` → `billing-alerts-bot`)
orqali bot buni **faqat adminga** Telegram'da yozadi (`BILLING_SUB` o'zgaruvchisi), email ham keladi.

Yurak urishi: bot sog' bo'lsa har ~4 daqiqada healthchecks.io'ga signal yuboradi (`HC_URL`).
15 daqiqa signal kelmasa (server o'chgan, bot osilgan), healthchecks.io adminga Telegram/email yozadi.

GitHub Actions'dagi `bilet-bot` workflow o'chirilgan (zaxira sifatida qoldi). Uni server bilan
bir vaqtda **yoqmang** — xabarlar ikki marta keladi.

Quyidagi 1–2 bo'limlar GitHub Actions'da ishlatish yo'riqnomasi (eski usul).

## 1. Telegram bot ochish
1. Telegram'da **@BotFather** → `/newbot` → nom bering → **token**ni nusxalang.
2. Shu yangi botingizga `/start` yozing (keyin ID kerak bo'ladi).
3. O'z ID'ingizni bilish: **@userinfobot**'ga istalgan xabar yozing, u `Id: 123456789` deb javob beradi.

## 2. Bepul serverga joylash (GitHub Actions)
1. https://github.com da ro'yxatdan o'ting.
2. **New repository** → nomi `bilet-bot` → **Public** → Create.
   (Public bo'lishi shart: shunda GitHub Actions cheksiz bepul. Token kodda emas,
   yashirin "Secrets"da saqlanadi, uni hech kim ko'rmaydi.)
3. **Add file → Upload files** → shu papkadagi `bot.py`, `requirements.txt`, `README.md`
   ni tashlang. `.github/workflows/bot.yml` ni alohida qo'shing:
   **Add file → Create new file**, nomiga `.github/workflows/bot.yml` deb yozing va
   faylning ichini nusxalab qo'ying → Commit.
4. **Settings → Secrets and variables → Actions → New repository secret**:
   - `TG_TOKEN` = BotFather bergan token
   - `TG_CHAT_ID` = sizning ID raqamingiz
5. **Actions** bo'limi → `bilet-bot` → **Run workflow**.
   Bir daqiqadan keyin bot ishga tushadi va bir necha soniyada buyruqlaringizga javob beradi.

## 3. Foydalanish (Telegram'da)
Bot hamma uchun ochiq: kim `/start` yozsa, tilni tanlaydi (o'zbekcha / ruscha) va o'z
kuzatuvlarini ochadi. Hammasi tugmalar orqali.

**Asosiy menyu** (eng kerakli narsalar tepada):
- 🟩 **➕ Yangi kuzatuv** — asosiy vazifa
- **🔍 Hozir qidirish** — kuzatuvsiz, shu zahoti qaysi poyezdlarda joy bor
- 🟦 **🔎 kuzatuvlaringiz**
- **🔄 Hammasini tekshirish**, **⚙️ Boshqa** (taklif yozish, yordam, til, sevimlilarni tozalash;
  adminda Statistika va E'lon)

Ranglar: 🟩 yashil — oldinga/asosiy harakat (boshlash, davom etish, band qilish),
🟦 ko'k — tanlangan narsa, 🟥 qizil — o'chiradigan harakat (to'xtatish, tozalash).

**Kuzatuv:**
1. Qayerdan → qayerga (⭐ sevimlilar eng tepada)
2. Kalendar: kunlarni bosing yoki **↔️ Oraliq** (ko'pi bilan 7 kun) → **Davom etish**
3. Poyezdlarni belgilang (hech biri belgilanmasa, hammasi kuzatiladi)
4. **🔁 Qaytish ham kerak** (ixtiyoriy): xabar faqat ikkala yo'nalishda joy bo'lsa keladi
5. **⚙️ Filtrlar** (ixtiyoriy): vagon turi, jo'nash vaqti, pastki joy, maks. narx, kamida joy,
   "joy kam qoldi" xabari
6. **▶️ Kuzatuvni boshlash**

Kartada: 🛒 band qilish (joy bo'lsa), 🔄 yangilash, ✏️ o'zgartirish, 🔁 teskari yo'nalish,
⏹ to'xtatish (tasdiq so'raydi).

**🔍 Hozir qidirish:** yo'nalish → sana (Bugun/Ertaga/Indinga yoki kalendar) → poyezdlar,
vagon turlari, joylar soni va narxlar. ◀️ ▶️ bilan qo'shni kunlar, 🔁 teskari yo'nalish,
🛒 band qilish, **👁 Shu sanani kuzatish** — natijadan to'g'ridan-to'g'ri kuzatuvga.

**✈️ Samolyot (Silk Avia):** shahar tanlashda yuqoridagi **🚆 Poyezd / ✈️ Samolyot**
tugmasidan ✈️ ni tanlang (poyezd — asosiy, oldindan tanlangan). Silk Avia aeroportlari:
Toshkent, Samarqand, Buxoro, Termiz, Qarshi, Navoiy, Andijon, Farg'ona, Namangan, Qo'qon,
Shahrisabz, Sariosiyo, Zomin. Kuzatuv, filtrlar (jo'nash vaqti, maks. narx), qaytish, tezkor
qidiruv va sevimlilar poyezddagidek ishlaydi. Xabarlar:
- 🎉 **yangi chipta / tarif ochildi** (masalan arzonroq "Oddiy" tarif)
- 📉 **narx tushdi** (eski narx chizib ko'rsatiladi)
- ⏳ **joy kam qoldi** (sayt "Oxirgi N o'rindiq" deganda)

Har bir tarif — alohida variant (Oddiy, Oson, Omad, ... Plus). Sayt joy sonini faqat oz qolganda
aytadi, qolgan holda "joy bor" deb yoziladi. Bir xil reys qidiruvi 2 daqiqada ko'pi bilan bir
marta yuboriladi. Silk Avia reysga to'g'ridan-to'g'ri havola bermaydi — 🛒 tugmasi uning qidiruv
sahifasini ochadi. Silk Avia ishlamay qolsa ham poyezd kuzatuvi davom etadi.

**🚌 Avtobus (avtoticket.uz):** shahar tanlashda **🚌 Avtobus** ni bosing. Yo'nalish
saytdagidek ikki bosqichda tanlanadi: avval viloyat, keyin uning tuman yoki shahri (11 viloyat,
78 bekat; masalan Samarqand viloyati → Kattaqo'rg'on, Surxondaryo → Termiz). Toshkent shahrida
bitta bekat — darhol tanlanadi. Har bir reys (jo'nash vaqti
va yo'nalish, masalan "09:00 Toshkent – Samarqand") alohida kuzatiladi; filtrlar — jo'nash vaqti,
maks. narx, kamida N joy. Xabarlar:
- 🎉 **Avtobusda joy ochildi** — avval to'la bo'lgan reysda joy paydo bo'ldi
- ⏳ **joy kam qoldi**

Qanday ishlaydi: serverda ekransiz brauzer (Playwright + Chromium) saytning qidiruv sahifasini
oddiy mehmon kabi ochadi va sahifa o'zi yuklagan reyslar ro'yxatidan bo'sh joylar sonini o'qiydi
(`o'rindiqlar − sotilgan`). Bitta sahifa 3 kunlik reyslarni olib keladi. Har bir yo'nalish+sana
alohida uzluksiz tsiklda tekshiriladi: sahifa yuklanishi bilan (~6–8 s) keyingisi, ya'ni bitta
yo'nalish taxminan har 8–10 soniyada (`BUS_TTL`, standart 5 s). Poyezd tsikli avtobusni kutmaydi.
Sahifalar navbat bilan, bittadan ochiladi, oralarida pauza bor. Sayt 403/429 qaytarsa, 5 daqiqa so'rov yuborilmaydi.
Boshqa tashuvchilar (All Comfort, SamBus, NavoBus...) reyslari sayt javobida goh bor, goh yo'q
bo'ladi — shuning uchun birinchi marta ko'ringan reys haqida xabar yuborilmaydi, faqat avval
to'la deb ko'rilgan reysda joy chiqsa xabar keladi. 🛒 tugmasi avtoticket.uz da shu sana
reyslarini ochadi. Avtobus ishlamay qolsa ham poyezd va samolyot kuzatuvi davom etadi.
Brauzer avtobus so'rovi bo'lmasa 10 daqiqada yopiladi (xotira bo'shaydi).

Serverga o'rnatish (bir marta):
`/opt/bilet-bot/venv/bin/pip install playwright` va
`PLAYWRIGHT_BROWSERS_PATH=/opt/bilet-bot/pw python -m playwright install --with-deps chromium-headless-shell`.

**⭐ Sevimli yo'nalishlar** shahar tanlash oynasining tepasida turadi: tanlangan transport
(🚆 / ✈️ / 🚌) bo'yicha 2 tagacha yo'nalish (asosiy menyuda ko'rinmaydi). Ular o'zi yig'iladi: kuzatuv boshlangan yoki qidirilgan yo'nalishlar,
eng ko'p ishlatilgani birinchi.

Xabarlar (chatdan o'chmaydi):
- 🎉 **Yangi bilet ochildi** — yangi joy chiqdi yoki ko'paydi
- ⏳ **Joy kam qoldi** — joylar 3 tadan kamga tushdi
- ⏰ **Kuzatuv tugadi** — sanalar o'tib ketdi; **📅 Yangi sana tanlash** (yo'nalish va filtrlar
  saqlanadi) yoki **🔍 Hozir qidirish**
- 💬 admin javobi, 📣 e'lonlar

Har bir foydalanuvchi 5 tagacha kuzatuv ocha oladi (admin 12 ta). Bir xil yo'nalish va sanani
bir necha kishi kuzatsa, saytga bitta so'rov yuboriladi. Buyruqlar: `/start`, `/check`, `/help`.

**Admin** (`TG_CHAT_ID`): **⚙️ Boshqa** ichida 📊 Statistika (`/stats`) va 📣 E'lon yuborish;
foydalanuvchi takliflari ↩️ Javob yozish tugmasi bilan keladi. Sayt bloklashi, xarajat va
avto-yangilanish ogohlantirishlari faqat adminga.

Bot chatni toza tutadi: eski menyu va buyruqlar o'chadi, bilet xabarlari esa doim qoladi.


## 💎 Premium (Telegram Stars)

| | Bepul | 💎 Premium |
|---|---|---|
| Kuzatuvlar | 1 | 10 |
| Kuzatuvdagi sanalar | 2 | 10 |
| Tekshiruv navbati | oddiy | birinchi (joy chiqsa, avval Premium'ga xabar) |

- **Narx:** 1 kun — 10 ⭐, 7 kun — 50 ⭐, 30 kun — 150 ⭐ (`PREM_1`, `PREM_7`, `PREM_30` bilan o'zgartiriladi).
  To'lov Telegram Stars (`XTR`) bilan, bot karta ma'lumotini ko'rmaydi. Yulduzlar botning Stars balansiga tushadi.
- **Do'st taklif qilish:** har kimning havolasi `t.me/<bot>?start=r<id>`. Yangi foydalanuvchi shu havola bilan
  kirib til tanlasa — taklif qilganga 1 do'st. Almashtirish: 1 do'st → 1 kun, 3 → 7 kun, 5 → 30 kun.
- **Muddat tugasa:** kuzatuvlar o'chmaydi — birinchi kuzatuvning birinchi 2 sanasi tekshiriladi, qolganlari
  ⏸ to'xtab turadi. Tugashidan 1 kun oldin eslatma keladi.
- **Admin:** `/premium <id> <kun>` — Premium berish (`0` — olib qo'yish), `/refund <id>` — oxirgi to'lovni
  qaytarish. Har to'lov haqida adminga xabar; /stats'da Premium soni, to'lovlar, tushum va takliflar.
- Premium chiqqan kuni mavjud foydalanuvchilarga 30 kun sovg'a qilinadi (bir marta).

## 4. Band qilish tugmasi
Bot xabaridagi **🛒 … — band qilish** tugmasi saytda chipta chiqqan poyezdning vagon va joy
tanlash sahifasini to'g'ridan-to'g'ri ochadi (telefonda ham, kompyuterda ham). Joy, yo'lovchi,
band qilish va to'lovni o'zingiz tanlaysiz. Saytga kirilmagan bo'lsa, avval kirishni so'raydi.

## Bilish kerak
- Har ~6 soatda bot 1–2 daqiqaga to'xtab, qayta yonadi. Bu GitHub'ning cheklovi.
- GitHub ba'zan rejadagi ishga tushirishni kechiktiradi. Bot javob bermay qolsa,
  Actions → Run workflow'ni bosing.
- Repoda 60 kun hech qanday o'zgarish bo'lmasa, GitHub rejadagi ishga tushirishni
  o'chirib qo'yadi. Actions sahifasida "Enable" tugmasi chiqadi.
- O'z kompyuteringizda sinash:
  `pip install requests && TG_TOKEN=... TG_CHAT_ID=... python3 bot.py`
  Telegram'siz tezkor sinov: `python3 bot.py --test 25.12.2026 Toshkent Qarshi`
- Tekshirish oralig'i `bot.yml` dagi `CHECK_INTERVAL` bilan sozlanadi. Standart `10,15,20`:
  har safar shulardan biri tasodifan tanlanadi. Sayt bloklasa (429), bot o'zi
  5 daqiqadan 1 soatgacha kutadi va sizga xabar beradi. Tez-tez bloklansa,
  `15,20,25` qilib qo'ying.
