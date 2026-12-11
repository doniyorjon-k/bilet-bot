# Bilet kuzatuvchi bot (tugmali)

Bot eticket.uzrailpass.uz saytini har 10–20 soniyada tekshiradi. Siz tanlagan sanada
yangi joy paydo bo'lsa yoki joylar ko'paysa, Telegram'ga xabar yuboradi.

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
Botga `/start` yozing. Hammasi tugmalar orqali:
1. **➕ Yangi kuzatuvni boshlash** → qayerdan → qayerga
2. Kalendardan bir yoki bir nechta sanani belgilang → **Davom etish**
3. Poyezdlarni belgilang (hech biri belgilanmasa, hammasi kuzatiladi)
4. **⚙️ Filtrlar** (ixtiyoriy): vagon turi, faqat pastki joy, maks. narx, kamida joy soni
5. **▶️ Kuzatuvni boshlash**

Har bir sana uchun holat kartasi chiqadi: to'xtatish, yangilash, saytga o'tish,
qaytish yo'nalishini qo'shish. Yangi joy chiqsa 🎉 xabar keladi.
`/check` — barcha kuzatuvlarni hozir tekshirish.

Ro'yxat chatdagi qadalgan "⚙️ BOT HOLATI" xabarida saqlanadi. Uni o'chirmang.
O'tib ketgan sanalar o'zi o'chadi.


## 4. Tezkor band qilish (brauzer qo'shimchasi)
Bot xabaridagi **🛒 … — band qilish** tugmasini bosganingizda sayt ochiladi va
qo'shimcha o'zi: poyezdni topadi → kerakli vagonni ochadi → bo'sh joyni (xohlasangiz
pastki joyni) belgilaydi → saqlangan yo'lovchini tanlaydi. Oxirida sariq ramkali
**"Joylarni band qilish"** tugmasini va to'lovni **o'zingiz** bosasiz.

O'rnatish (kompyuterdagi Chrome, bir marta):
1. Chrome Web Store'dan **Tampermonkey** kengaytmasini o'rnating.
2. Chrome'da `chrome://extensions` → Tampermonkey → **Details** → **Allow User Scripts**
   tugmasini yoqing (eski Chrome'larda buning o'rniga o'ng yuqoridagi **Developer mode**).
3. Shu havolani oching va **Install** ni bosing:
   https://raw.githubusercontent.com/doniyorjon-k/bilet-bot/main/biletchi.user.js
4. eticket.uzrailpass.uz ga kiring (login). O'ng tomonda **⚙️ Biletchi** tugmasi chiqadi:
   bosib, "saqlangan yo'lovchilar" ro'yxatidagi ismlarni vergul bilan yozing
   (masalan: `Doniyorjon Kuchkarov`). Nechta ism yozsangiz, shuncha joy tanlanadi.
   Ism yozilmasa, 1 ta joy tanlanadi va yo'lovchini o'zingiz tanlaysiz.
5. Telegram xabaridagi tugmani shu Chrome'da ochilishi uchun Telegram Desktop'dan bosing
   (Chrome standart brauzer bo'lishi kerak).

Eslatma: yo'lovchi saytda avval kamida bir marta bilet olingan bo'lsa, "saqlangan
yo'lovchilar" ro'yxatida bo'ladi. Saytda kirilgan bo'lishingiz kerak; kirilmagan bo'lsa,
qo'shimcha kirish sahifasini ochadi va kirganingizdan keyin davom etadi.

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
