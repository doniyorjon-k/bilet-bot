"""
eticket.uzrailpass.uz uchun bilet kuzatuvchi Telegram bot.

Toshkent Shimoliy <-> Qarshi yo'nalishida siz tanlagan sanalarda
bo'sh joy paydo bo'lsa (yoki ko'paysa) Telegram'ga xabar yuboradi.

Muhit o'zgaruvchilari:
  TG_TOKEN        - @BotFather bergan token (majburiy)
  TG_CHAT_ID      - sizning Telegram ID (majburiy emas: bo'sh bo'lsa, bot
                    /start yozganingizda ID'ingizni aytadi)
  CHECK_INTERVAL  - tekshirish oraliqlari, soniyada, vergul bilan
                    (standart "10,15,20": har safar tasodifan bittasi tanlanadi)
  MAX_RUNTIME     - shuncha soniyadan keyin o'zi to'xtaydi (GitHub Actions
                    uchun; 0 = cheksiz)

Holat (kuzatilayotgan sanalar) Telegram chatdagi qadalgan (pinned)
xabarda saqlanadi, shuning uchun server qayta ishga tushsa ham yo'qolmaydi.
"""

import json
import os
import random
import sys
import time
from datetime import date, datetime

import requests

SITE = "https://eticket.uzrailpass.uz"
STATIONS = {
    "tq": ("2900001", "2900750", "Toshkent Shimoliy → Qarshi"),
    "qt": ("2900750", "2900001", "Qarshi → Toshkent Shimoliy"),
}
CLASS_NAMES = {
    "1С": "Biznes", "2Е": "Ekonom", "2В": "O'rindiqli",
    "1Б": "SV", "2К": "Kupe", "3П": "Plaskart",
}
STATE_MARK = "⚙️ BOT HOLATI — o'chirmang, qadab qo'ying"

TG_TOKEN = "".join(os.environ.get("TG_TOKEN", "").split())  # bo'sh joy/qatorlarni olib tashlash
TG_CHAT_ID = "".join(os.environ.get("TG_CHAT_ID", "").split())
CHECK_INTERVALS = [max(5, int(x)) for x in
                   os.environ.get("CHECK_INTERVAL", "10,15,20").split(",") if x.strip()]
MAX_RUNTIME = int(os.environ.get("MAX_RUNTIME", "0"))


def log(*a):
    print(datetime.now().strftime("%H:%M:%S"), *a, flush=True)


# ---------------------------------------------------------------- sayt API
class Blocked(RuntimeError):
    """Sayt 429 qaytardi: so'rovlarni bir muddat to'xtatish kerak."""


class Rail:
    def __init__(self):
        self.s = requests.Session()
        self.s.headers.update({
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                          "AppleWebKit/537.36 (KHTML, like Gecko) "
                          "Chrome/131.0 Safari/537.36",
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "uz",
            "X-Custom-Language": "uz",
            "Origin": SITE,
            "Referer": SITE + "/uz/home",
        })

    def _token(self):
        self.s.get(SITE + "/api/v1/csrf-token", timeout=20)
        return self.s.cookies.get("XSRF-TOKEN", "")

    def trains(self, route, day):
        """day: date. Qaytaradi: poyezdlar ro'yxati (sayt formatida)."""
        dep, arv, _ = STATIONS[route]
        body = {
            "directions": {"forward": {
                "date": day.isoformat(),
                "depStationCode": dep,
                "arvStationCode": arv,
            }},
            "routeType": "INTERCITY",
        }
        for attempt in range(2):
            tok = self.s.cookies.get("XSRF-TOKEN") or self._token()
            r = self.s.post(SITE + "/api/v3/handbook/trains/list", json=body,
                            headers={"X-XSRF-TOKEN": tok}, timeout=30)
            if r.status_code == 403 and attempt == 0:
                self.s.cookies.clear()
                continue
            if r.status_code == 429:
                raise Blocked("sayt vaqtincha blokladi (429)")
            r.raise_for_status()
            data = r.json().get("data") or {}
            fwd = (data.get("directions") or {}).get("forward") or {}
            return fwd.get("trains") or []
        return []


def seats_map(trains):
    """{ 'poyezd|klass': {seats, tariff, info} }"""
    out = {}
    for t in trains:
        for car in t.get("cars") or []:
            for tf in car.get("tariffs") or []:
                n = tf.get("freeSeats") or 0
                if n <= 0:
                    continue
                key = f"{t['number']}|{tf.get('classServiceType')}"
                prev = out.get(key)
                out[key] = {
                    "seats": n + (prev["seats"] if prev else 0),
                    "tariff": tf.get("tariff"),
                    "brand": t.get("brand") or "",
                    "dep": (t.get("departureDate") or "")[-5:],
                    "arv": (t.get("arrivalDate") or "")[-5:],
                    "cls": CLASS_NAMES.get(tf.get("classServiceType"),
                                           car.get("type") or tf.get("classServiceType")),
                }
    return out


def money(x):
    return f"{int(x):,}".replace(",", " ") + " so'm" if x else "?"


def line(key, v):
    num = key.split("|")[0]
    return (f"• {v['dep']}→{v['arv']}  {v['brand']} {num}\n"
            f"   {v['cls']}: <b>{v['seats']} joy</b>, {money(v['tariff'])}")


# ---------------------------------------------------------------- Telegram
class TG:
    def __init__(self, token):
        self.base = f"https://api.telegram.org/bot{token}/"
        self.offset = 0

    def call(self, method, **params):
        for attempt in range(5):
            try:
                r = requests.post(self.base + method, json=params, timeout=40)
                break
            except requests.RequestException as e:
                if attempt == 4:
                    raise
                log(f"Telegram {method} ulanish xatosi, qayta urinaman:", type(e).__name__)
                time.sleep(3 * (attempt + 1))
        j = r.json()
        if not j.get("ok"):
            raise RuntimeError(f"Telegram {method}: {j.get('description')}")
        return j["result"]

    def send(self, chat, text):
        return self.call("sendMessage", chat_id=chat, text=text,
                         parse_mode="HTML", disable_web_page_preview=True)

    def updates(self, timeout):
        res = self.call("getUpdates", offset=self.offset, timeout=timeout,
                        allowed_updates=["message"])
        if res:
            self.offset = res[-1]["update_id"] + 1
        return res


# ---------------------------------------------------------------- holat
class Store:
    """Kuzatuvlar ro'yxati qadalgan xabarda JSON ko'rinishida saqlanadi."""

    def __init__(self, tg, chat):
        self.tg, self.chat = tg, chat
        self.msg_id = None
        self.watches = []  # [{"d": "2026-12-18", "r": "tq", "s": {key: seats}}]
        self.load()

    def load(self):
        try:
            pinned = self.tg.call("getChat", chat_id=self.chat).get("pinned_message")
        except Exception as e:
            log("getChat xato:", e)
            return
        if pinned and STATE_MARK in (pinned.get("text") or ""):
            txt = pinned["text"]
            try:
                self.watches = json.loads(txt[txt.index("{"):])["w"]
                self.msg_id = pinned["message_id"]
                log(f"holat yuklandi: {len(self.watches)} ta kuzatuv")
            except Exception as e:
                log("holatni o'qib bo'lmadi:", e)

    def save(self):
        text = STATE_MARK + "\n" + json.dumps({"w": self.watches},
                                              ensure_ascii=False,
                                              separators=(",", ":"))
        if self.msg_id:
            try:
                self.tg.call("editMessageText", chat_id=self.chat,
                             message_id=self.msg_id, text=text)
                return
            except RuntimeError as e:
                if "not modified" in str(e):
                    return
                log("holat xabarini tahrirlab bo'lmadi, yangisi yoziladi:", e)
        m = self.tg.call("sendMessage", chat_id=self.chat, text=text,
                         disable_notification=True)
        self.msg_id = m["message_id"]
        self.tg.call("pinChatMessage", chat_id=self.chat,
                     message_id=self.msg_id, disable_notification=True)

    def prune(self):
        today = date.today().isoformat()
        before = len(self.watches)
        self.watches = [w for w in self.watches if w["d"] >= today]
        return before != len(self.watches)


# ---------------------------------------------------------------- buyruqlar
HELP = (
    "🚆 <b>Bilet kuzatuvchi</b>\n\n"
    "<b>/add 18.12 tq</b> — Toshkent Shimoliy → Qarshi, 18-dekabr\n"
    "<b>/add 20.12 qt</b> — Qarshi → Toshkent Shimoliy\n"
    "  (bir nechta sana: <code>/add 18.12 19.12 tq</code>)\n"
    "<b>/list</b> — kuzatilayotganlar\n"
    "<b>/del 2</b> — 2-raqamlini o'chirish (<code>/del all</code> — hammasi)\n"
    "<b>/check</b> — hozir bor joylarni ko'rsatish\n\n"
    "Yangi joy paydo bo'lsa yoki ko'paysa, darhol xabar yuboraman. "
    "Sotib olish: " + SITE + "/uz/home"
)


def parse_date(s):
    today = date.today()
    parts = s.replace("/", ".").replace("-", ".").split(".")
    if len(parts) == 3 and len(parts[0]) == 4:  # 2026.12.18
        parts = [parts[2], parts[1], parts[0]]
    d, m = int(parts[0]), int(parts[1])
    y = int(parts[2]) if len(parts) > 2 else today.year
    if y < 100:
        y += 2000
    res = date(y, m, d)
    if len(parts) == 2 and res < today:
        res = date(y + 1, m, d)
    return res


def watch_title(w):
    d = date.fromisoformat(w["d"]).strftime("%d.%m.%Y")
    return f"{STATIONS[w['r']][2]}, {d}"


def handle(text, store, rail, tg, chat):
    parts = text.strip().split()
    cmd = parts[0].lower().split("@")[0] if parts else ""
    args = parts[1:]

    if cmd in ("/start", "/help"):
        return HELP

    if cmd == "/add":
        route = next((a.lower() for a in args if a.lower() in STATIONS), None)
        dates = [a for a in args if a.lower() not in STATIONS]
        if not route or not dates:
            return "Masalan: <code>/add 18.12 tq</code> yoki <code>/add 20.12 qt</code>"
        added = []
        for ds in dates:
            try:
                d = parse_date(ds)
            except Exception:
                return f"Sanani tushunmadim: {ds}. Format: 18.12 yoki 18.12.2026"
            if d < date.today():
                return f"{ds} — o'tib ketgan sana."
            if any(w["d"] == d.isoformat() and w["r"] == route for w in store.watches):
                continue
            w = {"d": d.isoformat(), "r": route, "s": {}}
            # boshlang'ich holat: hozir bor joylar ham ko'rsatiladi
            try:
                cur = seats_map(rail.trains(route, d))
                w["s"] = {k: v["seats"] for k, v in cur.items()}
                info = "\n".join(line(k, v) for k, v in cur.items()) or "  hozircha bo'sh joy yo'q"
            except Exception as e:
                info = f"  (tekshirib bo'lmadi: {e})"
            store.watches.append(w)
            added.append(f"✅ <b>{watch_title(w)}</b>\n{info}")
        store.watches.sort(key=lambda w: (w["d"], w["r"]))
        store.save()
        return "\n\n".join(added) if added else "Bu sana allaqachon kuzatilmoqda."

    if cmd == "/list":
        if not store.watches:
            return "Hech narsa kuzatilmayapti. /add bilan qo'shing."
        return "\n".join(f"{i}. {watch_title(w)} — {sum(w['s'].values())} joy"
                         for i, w in enumerate(store.watches, 1))

    if cmd == "/del":
        if args and args[0].lower() == "all":
            store.watches = []
        else:
            try:
                idx = int(args[0]) - 1
                assert 0 <= idx < len(store.watches)
            except Exception:
                return "Masalan: <code>/del 2</code> (raqam /list dan)"
            w = store.watches.pop(idx)
            store.save()
            return f"🗑 O'chirildi: {watch_title(w)}"
        store.save()
        return "🗑 Hammasi o'chirildi."

    if cmd == "/check":
        if not store.watches:
            return "Hech narsa kuzatilmayapti."
        out = []
        for w in store.watches:
            try:
                cur = seats_map(rail.trains(w["r"], date.fromisoformat(w["d"])))
                body = "\n".join(line(k, v) for k, v in cur.items()) or "  bo'sh joy yo'q"
            except Exception as e:
                body = f"  xato: {e}"
            out.append(f"<b>{watch_title(w)}</b>\n{body}")
        return "\n\n".join(out)

    return HELP


# ---------------------------------------------------------------- tekshirish
def check_all(store, rail, tg, chat):
    changed = store.prune()
    for w in store.watches:
        try:
            cur = seats_map(rail.trains(w["r"], date.fromisoformat(w["d"])))
        except Blocked:
            raise
        except Exception as e:
            log("tekshirish xato:", watch_title(w), e)
            continue
        old = w["s"]
        new_lines = [line(k, v) for k, v in cur.items()
                     if v["seats"] > old.get(k, 0)]
        newstate = {k: v["seats"] for k, v in cur.items()}
        if newstate != old:
            w["s"] = newstate
            changed = True
        if new_lines:
            log("YANGI JOY:", watch_title(w))
            tg.send(chat, f"🔔 <b>Yangi joy!</b> {watch_title(w)}\n\n"
                          + "\n".join(new_lines)
                          + f"\n\n👉 Tez oling: {SITE}/uz/home")
        time.sleep(random.uniform(0.5, 1.5))  # saytga yumshoqroq
    if changed:
        store.save()


# ---------------------------------------------------------------- asosiy
def main():
    if not TG_TOKEN:
        sys.exit("TG_TOKEN berilmagan")
    tg, rail = TG(TG_TOKEN), Rail()
    me = tg.call("getMe")
    log("bot:", "@" + me["username"])

    if not TG_CHAT_ID:
        log("TG_CHAT_ID yo'q: botga /start yozing, u ID'ingizni aytadi.")
        while True:
            for u in tg.updates(30):
                m = u.get("message") or {}
                if m.get("chat"):
                    tg.send(m["chat"]["id"],
                            f"Sizning ID: <code>{m['chat']['id']}</code>\n"
                            "Uni TG_CHAT_ID sifatida qo'ying va botni qayta ishga tushiring.")

    chat = int(TG_CHAT_ID)
    store = Store(tg, chat)
    # ishga tushganda sayt ochilishini tekshirish
    try:
        t0 = time.time()
        n = len(rail.trains("tq", date.today()))
        status = f"sayt javob beryapti ({time.time() - t0:.1f} s)"
    except Exception as e:
        status = f"⚠️ saytga ulanib bo'lmadi: {e}"
    log("start:", status)
    if not os.environ.get("QUIET_START"):
        tg.send(chat, f"🤖 Bot ishga tushdi: {status}.\n"
                      f"Kuzatilmoqda: {len(store.watches)} ta. /help")
    started = time.time()
    next_check = 0.0
    backoff = 0  # 429 dan keyingi kutish (soniya), har safar ikki barobar
    while True:
        if MAX_RUNTIME and time.time() - started > MAX_RUNTIME:
            log("MAX_RUNTIME tugadi, chiqyapman")
            return
        if time.time() >= next_check:
            delay = random.choice(CHECK_INTERVALS) + random.uniform(-1, 1)
            try:
                check_all(store, rail, tg, chat)
                if backoff:
                    log("blok olindi, odatiy rejimga qaytdim")
                    tg.send(chat, "✅ Sayt yana javob beryapti, kuzatish davom etmoqda.")
                backoff = 0
            except Blocked:
                backoff = min(max(backoff * 2, 300), 3600)
                log(f"429: {backoff} soniya kutaman")
                tg.send(chat, f"⚠️ Sayt so'rovlarni vaqtincha blokladi. "
                              f"{backoff // 60} daqiqa kutib, qayta urinaman.")
                delay = backoff
            except Exception as e:
                log("check_all xato:", e)
            next_check = time.time() + max(5, delay)
        wait = max(1, min(25, int(next_check - time.time())))
        try:
            for u in tg.updates(wait):
                m = u.get("message") or {}
                if not m.get("text"):
                    continue
                if m["chat"]["id"] != chat:
                    tg.send(m["chat"]["id"], "Bu shaxsiy bot.")
                    continue
                try:
                    reply = handle(m["text"], store, rail, tg, chat)
                except Exception as e:
                    reply = f"Xato: {e}"
                tg.send(chat, reply)
        except Exception as e:
            log("telegram xato:", e)
            time.sleep(5)


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--test":
        # Telegram'siz sinov: python bot.py --test 18.12 tq
        d, r = parse_date(sys.argv[2]), sys.argv[3]
        cur = seats_map(Rail().trains(r, d))
        print(STATIONS[r][2], d)
        for k, v in cur.items():
            print(line(k, v).replace("<b>", "").replace("</b>", ""))
        sys.exit(0)
    main()
