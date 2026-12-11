# Bilet kuzatuvchi bot (Toshkent Shimoliy ⇄ Qarshi)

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
- `/add 18.12 tq` — Toshkent Shimoliy → Qarshi, 18-dekabr
- `/add 20.12 qt` — Qarshi → Toshkent Shimoliy
- `/add 18.12 19.12 20.12 tq` — bir yo'la bir nechta sana
- `/list` — ro'yxat, `/del 2` — o'chirish, `/check` — hozirgi joylar

Ro'yxat chatdagi qadalgan "⚙️ BOT HOLATI" xabarida saqlanadi. Uni o'chirmang.
O'tib ketgan sanalar o'zi o'chadi.

## Bilish kerak
- Har ~6 soatda bot 1–2 daqiqaga to'xtab, qayta yonadi. Bu GitHub'ning cheklovi.
- GitHub ba'zan rejadagi ishga tushirishni kechiktiradi. Bot javob bermay qolsa,
  Actions → Run workflow'ni bosing.
- Repoda 60 kun hech qanday o'zgarish bo'lmasa, GitHub rejadagi ishga tushirishni
  o'chirib qo'yadi. Actions sahifasida "Enable" tugmasi chiqadi.
- O'z kompyuteringizda sinash:
  `pip install requests && TG_TOKEN=... TG_CHAT_ID=... python3 bot.py`
  Telegram'siz tezkor sinov: `python3 bot.py --test 18.12 tq`
- Tekshirish oralig'i `bot.yml` dagi `CHECK_INTERVAL` bilan sozlanadi. Standart `10,15,20`:
  har safar shulardan biri tasodifan tanlanadi. Sayt bloklasa (429), bot o'zi
  5 daqiqadan 1 soatgacha kutadi va sizga xabar beradi. Tez-tez bloklansa,
  `15,20,25` qilib qo'ying.
