"""
eticket.uzrailpass.uz uchun bilet kuzatuvchi Telegram bot (tugmali versiya).

Hamma narsa tugmalar orqali: shahar -> shahar -> sana(lar) -> poyezdlar ->
filtrlar -> kuzatuvni boshlash. Yangi joy paydo bo'lsa yoki ko'paysa,
darhol xabar yuboradi.

Muhit o'zgaruvchilari:
  TG_TOKEN        - @BotFather bergan token (majburiy)
  TG_CHAT_ID      - sizning Telegram ID (bo'sh bo'lsa, bot /start da aytadi)
  CHECK_INTERVAL  - tekshirish oraliqlari, soniyada, vergul bilan
                    (standart "10,15,20": har safar tasodifan bittasi)
  MAX_RUNTIME     - shuncha soniyadan keyin o'zi to'xtaydi (0 = cheksiz)

Holat Telegram chatdagi qadalgan (pinned) xabarda saqlanadi.
"""

import calendar
import json
import os
import random
import sys
import threading
import time
from datetime import date, datetime, timedelta

import requests

SITE = "https://eticket.uzrailpass.uz"
BUY_URL = SITE + "/uz/home"

# Mashhur shaharlar: (ko'rinadigan nom, sayt kodi)
CITIES = [
    ("Toshkent", "2900000"), ("Samarqand", "2900700"),
    ("Buxoro", "2900800"), ("Xiva", "2900172"),
    ("Urganch", "2900790"), ("Nukus", "2900970"),
    ("Navoiy", "2900930"), ("Andijon", "2900680"),
    ("Qarshi", "2900750"), ("Jizzax", "2900720"),
    ("Termiz", "2900255"), ("Guliston", "2900850"),
    ("Qo'qon", "2900880"), ("Marg'ilon", "2900920"),
    ("Pop", "2900693"), ("Namangan", "2900940"),
]
CITY = {code: name for name, code in CITIES}

CLASS_NAMES = {
    "1С": "Biznes", "2Е": "Ekonom", "2В": "O'rindiqli", "2С": "O'rindiqli",
    "1Б": "SV", "1Л": "Lyuks", "2К": "Kupe", "2Л": "Kupe", "3П": "Plaskart",
}
# filtrdagi vagon turlari: (tugma nomi, sayt vagon turidagi kalit so'z)
CAR_TYPES = [("O'rindiqli", "o'rindiq"), ("Plaskart", "plaskart"),
             ("Kupe", "kupe"), ("SV", "sv"), ("Lyuks", "lyuks")]
PRICE_STEPS = [0, 150000, 200000, 300000, 400000, 600000]
MIN_SEATS_STEPS = [1, 2, 3, 4, 5]
MONTHS = ["", "Yanvar", "Fevral", "Mart", "Aprel", "May", "Iyun", "Iyul",
          "Avgust", "Sentabr", "Oktabr", "Noyabr", "Dekabr"]
STATE_MARK = "⚙️ BOT HOLATI — o'chirmang, qadab qo'ying"  # eski versiya belgisi (ko'chirish uchun)
STATE_FILE = os.environ.get("STATE_FILE", "state/state.json")
MAX_WATCHES = 12

TG_TOKEN = "".join(os.environ.get("TG_TOKEN", "").split())
TG_CHAT_ID = "".join(os.environ.get("TG_CHAT_ID", "").split())
CHECK_INTERVALS = [max(5, int(x)) for x in
                   os.environ.get("CHECK_INTERVAL", "10,15,20").split(",") if x.strip()]
MAX_RUNTIME = int(os.environ.get("MAX_RUNTIME", "0"))


def log(*a):
    print(datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def money(x):
    return f"{int(x):,}".replace(",", " ") + " so'm" if x else "?"


def now_str():
    return (datetime.utcnow() + timedelta(hours=5)).strftime("%d.%m.%Y %H:%M:%S")


def today():
    return (datetime.utcnow() + timedelta(hours=5)).date()  # Toshkent vaqti


# ================================================================ sayt API
class Blocked(RuntimeError):
    """Sayt 429 qaytardi."""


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
        self.lock = threading.Lock()

    def _token(self):
        self.s.get(SITE + "/api/v1/csrf-token", timeout=20)
        return self.s.cookies.get("XSRF-TOKEN", "")

    def trains(self, dep, arv, day):
        body = {"directions": {"forward": {
            "date": day.isoformat(), "depStationCode": dep, "arvStationCode": arv,
        }}, "routeType": "INTERCITY"}
        with self.lock:
            for attempt in range(2):
                tok = self.s.cookies.get("XSRF-TOKEN") or self._token()
                r = self.s.post(SITE + "/api/v3/handbook/trains/list", json=body,
                                headers={"X-XSRF-TOKEN": tok}, timeout=30)
                if r.status_code == 403 and attempt == 0:
                    self.s.cookies.clear()
                    continue
                if r.status_code == 429:
                    raise Blocked("sayt vaqtincha blokladi (429)")
                if r.status_code == 204:
                    return []
                r.raise_for_status()
                data = r.json().get("data") or {}
                fwd = (data.get("directions") or {}).get("forward") or {}
                return fwd.get("trains") or []
        return []


def offers(trains, flt=None, only=None):
    """Poyezdlardan sotuvdagi joylar ro'yxati (filtrlar qo'llangan).
    Qaytaradi: {kalit: dict}"""
    flt = flt or {}
    out = {}
    for t in trains:
        if only and t["number"] not in only:
            continue
        for car in t.get("cars") or []:
            ctype = car.get("type") or ""
            if flt.get("ct"):
                low = ctype.lower().replace("‘", "'").replace("’", "'")
                if not any(k in low for name, k in CAR_TYPES if name in flt["ct"]):
                    continue
            tariffs = car.get("tariffs") or []
            sd = car.get("seatDetail") or {}
            car_free = car.get("freeSeats") or 0
            # Afrosiyob kabi: joylar tariflar bo'yicha bo'lingan
            split = len(tariffs) > 1 and sum(tf.get("freeSeats") or 0 for tf in tariffs) == car_free
            items = []
            if split:
                for tf in tariffs:
                    items.append((tf.get("classServiceType"), tf.get("freeSeats") or 0,
                                  tf.get("tariff"), None, None))
            else:
                cls = "/".join(tf.get("classServiceType") or "" for tf in tariffs)
                price = min((tf.get("tariff") or 0 for tf in tariffs), default=0)
                lower = (sd.get("down") or 0) + (sd.get("lateralDn") or 0)
                upper = (sd.get("up") or 0) + (sd.get("lateralUp") or 0)
                if lower + upper == 0:
                    lower = upper = None
                items.append((cls, car_free, price, lower, upper))
            for cls, n, price, lower, upper in items:
                if flt.get("low"):
                    if lower is None:
                        continue
                    n = lower
                if flt.get("mx") and price and price > flt["mx"]:
                    continue
                if n < max(1, flt.get("mn") or 1):
                    continue
                key = f"{t['number']}|{ctype}|{cls}"
                out[key] = {
                    "num": t["number"], "brand": t.get("brand") or "",
                    "dep": t.get("departureDate") or "", "arv": t.get("arrivalDate") or "",
                    "ctype": ctype, "cls": cls, "n": n, "price": price,
                    "lower": lower, "upper": upper,
                }
    return out


def buy_link(w, o):
    """Saytning o'z havolasi: poyezdni topib, vagon tanlash sahifasini ochadi."""
    from urllib.parse import quote
    y, m, d = w["d"].split("-")
    q = f"date={d}.{m}.{y}&f={w['f']}&t={w['t']}&number={quote(o['num'])}"
    return f"{SITE}/uz/pages/controller?{q}"


def offer_text(o):
    cls = o["cls"]
    nice = CLASS_NAMES.get(cls)
    seats = f"{o['n']} ta joy"
    if o["lower"] is not None:
        seats += f" (pastki {o['lower']}, yuqori {o['upper']})"
    return (f"<b>{o['num']} ({o['brand']})</b>\n"
            f"<i>{o['dep']} → {o['arv']}</i>\n"
            f"├── Vagon turi: {o['ctype']}\n"
            f"├── Xizmat turi: {cls}{f' ({nice})' if nice else ''}\n"
            f"├── <b>{seats}</b>\n"
            f"└── {money(o['price'])}")


# ================================================================ Telegram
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
            desc = j.get("description", "")
            if "retry after" in desc.lower():
                time.sleep(int((j.get("parameters") or {}).get("retry_after", 3)))
                return self.call(method, **params)
            raise RuntimeError(f"Telegram {method}: {desc}")
        return j["result"]

    def send(self, chat, text, kb=None, silent=False):
        p = dict(chat_id=chat, text=text, parse_mode="HTML",
                 disable_web_page_preview=True, disable_notification=silent)
        if kb:
            p["reply_markup"] = {"inline_keyboard": kb}
        return self.call("sendMessage", **p)

    def edit(self, chat, mid, text, kb=None):
        p = dict(chat_id=chat, message_id=mid, text=text, parse_mode="HTML",
                 disable_web_page_preview=True)
        p["reply_markup"] = {"inline_keyboard": kb or []}
        try:
            return self.call("editMessageText", **p)
        except RuntimeError as e:
            if "not modified" in str(e):
                return None
            raise

    def delete(self, chat, ids):
        """Xabarlarni o'chiradi; o'chirib bo'lmaganini (48 soatdan eski va h.k.) jim o'tkazib yuboradi."""
        ids = sorted({int(i) for i in ids if i})
        for k in range(0, len(ids), 100):
            part = ids[k:k + 100]
            try:
                self.call("deleteMessages", chat_id=chat, message_ids=part)
            except Exception:
                for i in part:  # birortasi xalaqit bersa, bittalab
                    try:
                        self.call("deleteMessage", chat_id=chat, message_id=i)
                    except Exception:
                        pass

    def updates(self, timeout):
        res = self.call("getUpdates", offset=self.offset, timeout=timeout,
                        allowed_updates=["message", "callback_query"])
        if res:
            self.offset = res[-1]["update_id"] + 1
        return res


def btn(text, data):
    return {"text": text, "callback_data": data}


# ================================================================ holat
class Store:
    """Kuzatuvlar serverdagi STATE_FILE faylida saqlanadi (GitHub cache uni ishga tushishlar orasida olib o'tadi).
    watch: {"i": id, "f": kod, "t": kod, "d": "YYYY-MM-DD", "tr": [poyezdlar],
            "fl": {filtr}, "s": {kalit: joy}, "m": holat-kartasi xabar id,
            "b": 1 bo'lsa keyingi tekshiruv faqat boshlang'ich holatni oladi}"""

    def __init__(self, tg, chat):
        self.tg, self.chat = tg, chat
        self.watches = []
        self.next_id = 1
        self.ui = []        # o'chiriladigan bot xabarlari (menyu, kartalar, ogohlantirishlar)
        self.notes = []     # bilet xabarlari: hech qachon o'chirilmaydi
        self.swept = 0      # eski xabarlar bir marta tozalanganmi
        self.old_pin = None  # eski versiyadagi qadalgan holat xabari (o'chiriladi)
        self.lock = threading.RLock()
        self.load()

    def load(self):
        data = None
        try:
            with open(STATE_FILE, encoding="utf-8") as fh:
                data = json.load(fh)
            log("holat fayldan o'qildi")
        except FileNotFoundError:
            pass
        except Exception as e:
            log("holat faylini o'qib bo'lmadi:", e)
        try:  # eski versiya: qadalgan xabar (bir marta ko'chiriladi, keyin o'chiriladi)
            pinned = self.tg.call("getChat", chat_id=self.chat).get("pinned_message")
            if pinned and STATE_MARK in (pinned.get("text") or ""):
                self.old_pin = pinned["message_id"]
                if data is None:
                    txt = pinned["text"]
                    data = json.loads(txt[txt.index("{"):])
                    log("holat qadalgan xabardan ko'chirildi")
        except Exception as e:
            log("qadalgan xabarni o'qib bo'lmadi:", e)
        if not data:
            return
        old_routes = {"tq": ("2900000", "2900750"), "qt": ("2900750", "2900000")}
        for w in data.get("w", []):
            if "r" in w:  # eng eski versiyadan o'tkazish
                f, t = old_routes.get(w["r"], ("2900000", "2900750"))
                w = {"i": 0, "f": f, "t": t, "d": w["d"], "tr": [], "fl": {}, "s": {}, "b": 1}
            if not w.get("i"):
                w["i"] = data.get("n", 1) + len(self.watches) + 100
            self.notes += w.pop("nt", None) or []
            self.watches.append(w)
        self.next_id = max([data.get("n", 1)] + [w["i"] + 1 for w in self.watches])
        self.ui = [int(x) for x in data.get("u", [])]
        self.notes = sorted(set(self.notes + [int(x) for x in data.get("k", [])]))
        self.swept = data.get("c", 0)
        log(f"holat yuklandi: {len(self.watches)} ta kuzatuv")

    def save(self):
        with self.lock:
            text = json.dumps({"n": self.next_id, "c": self.swept, "u": self.ui[-60:],
                               "k": self.notes[-500:], "w": self.watches},
                              ensure_ascii=False, separators=(",", ":"))
        os.makedirs(os.path.dirname(STATE_FILE) or ".", exist_ok=True)
        tmp = STATE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, STATE_FILE)

    def get(self, wid):
        return next((w for w in self.watches if w["i"] == wid), None)

    def add(self, w):
        with self.lock:
            w["i"] = self.next_id
            self.next_id += 1
            self.watches.append(w)
            self.watches.sort(key=lambda x: (x["d"], x["f"], x["t"]))
        return w

    def remove(self, wid):
        with self.lock:
            self.watches = [w for w in self.watches if w["i"] != wid]

    def prune(self):
        t = today().isoformat()
        with self.lock:
            before = len(self.watches)
            gone = [w for w in self.watches if w["d"] < t]
            self.watches = [w for w in self.watches if w["d"] >= t]
        for w in gone:  # o'tib ketgan sananing kartasi o'chadi (bilet xabarlari qoladi)
            if w.get("m"):
                self.tg.delete(self.chat, [w["m"]])
        return before != len(self.watches)


def route_name(f, t):
    return f"{CITY.get(f, f)} → {CITY.get(t, t)}"


def watch_title(w):
    return f"{route_name(w['f'], w['t'])}, {date.fromisoformat(w['d']).strftime('%d.%m.%Y')}"


def filter_summary(fl, trains):
    parts = []
    if trains:
        parts.append("Poyezdlar: " + ", ".join(trains))
    if fl.get("ct"):
        parts.append("Vagon: " + ", ".join(fl["ct"]))
    if fl.get("low"):
        parts.append("Faqat pastki joy")
    if fl.get("mx"):
        parts.append("Maks. narx: " + money(fl["mx"]))
    if (fl.get("mn") or 1) > 1:
        parts.append(f"Kamida {fl['mn']} joy")
    return "\n".join(parts)


# ================================================================ bot
class Bot:
    def __init__(self, tg, rail, store, chat):
        self.tg, self.rail, self.store, self.chat = tg, rail, store, chat
        self.draft = None   # kuzatuv yaratish jarayoni
        self.backoff = 0
        self.block_mid = None  # "sayt blokladi" xabari

    # ------------------------------------------------ toza chat
    def send_ui(self, text, kb=None, silent=False):
        """Keyingi harakatda o'chib ketadigan xabar yuboradi."""
        mid = self.tg.send(self.chat, text, kb, silent=silent)["message_id"]
        with self.store.lock:
            self.store.ui.append(mid)
        return mid

    def clean(self, keep=()):
        """Saqlanadiganlardan (qadalgan holat, bilet xabarlari, keep) boshqa hamma bot xabarini o'chiradi."""
        keep = {k for k in keep if k}
        with self.store.lock:
            drop = [x for x in self.store.ui if x not in keep]
            self.store.ui = [x for x in self.store.ui if x in keep]
            for w in self.store.watches:
                if w.get("m") in drop:
                    w["m"] = None
        if drop:
            self.tg.delete(self.chat, drop)

    def drop_watch_msgs(self, w):
        ids = [w.get("m")]  # faqat karta; bilet xabarlari qoladi
        with self.store.lock:
            self.store.ui = [x for x in self.store.ui if x not in ids]
        self.tg.delete(self.chat, ids)

    def sweep(self, upto):
        """Bir martalik: oxirgi ~1000 ta xabardan keraklilaridan boshqasini o'chiradi."""
        keep = set(self.store.notes)
        ids = [i for i in range(max(1, upto - 1000), upto + 1) if i not in keep]
        self.tg.delete(self.chat, ids)
        with self.store.lock:
            self.store.ui = []
            for w in self.store.watches:
                w["m"] = None
            self.store.swept = 1

    # ------------------------------------------------ ekranlar (matn + tugmalar)
    def main_menu(self):
        kb = []
        for w in self.store.watches:
            kb.append([btn(f"🔎 {watch_title(w)}", f"w:{w['i']}")])
        kb.append([btn("➕ Yangi kuzatuvni boshlash", "new")])
        text = ("🚆 <b>Bilet kuzatuvchi</b>\n\n"
                + (f"Faol kuzatuvlar: {len(self.store.watches)} ta. Ko'rish uchun bosing."
                   if self.store.watches else
                   "Hozircha kuzatuv yo'q. Yangisini boshlang."))
        return text, kb

    def city_menu(self, title, prefix, exclude=None):
        cities = [(n, c) for n, c in CITIES if c != exclude]
        kb = [[btn(n, f"{prefix}:{c}") for n, c in cities[i:i + 2]]
              for i in range(0, len(cities), 2)]
        kb.append([btn("⬅️ Orqaga", "back")])
        return title, kb

    def calendar_menu(self):
        d = self.draft
        y, m = d["ym"]
        first_allowed = today()
        kb = [[btn("<<", "cal:-1"), btn(f"{MONTHS[m]} {y}", "noop"), btn(">>", "cal:1")],
              [btn(x, "noop") for x in ["Du", "Se", "Ch", "Pa", "Ju", "Sh", "Ya"]]]
        for week in calendar.monthcalendar(y, m):
            row = []
            for day in week:
                if day == 0:
                    row.append(btn(" ", "noop"))
                    continue
                dd = date(y, m, day)
                if dd < first_allowed:
                    row.append(btn("·", "noop"))
                elif dd.isoformat() in d["dates"]:
                    row.append(btn(f"✅{day}", f"day:{dd.isoformat()}"))
                else:
                    row.append(btn(str(day), f"day:{dd.isoformat()}"))
            kb.append(row)
        if d["dates"]:
            kb.append([btn(f"Davom etish ({len(d['dates'])} ta sana) ➡️", "dates_ok")])
        kb.append([btn("⬅️ Orqaga", "back")])
        sel = ", ".join(date.fromisoformat(x).strftime("%d.%m") for x in sorted(d["dates"]))
        text = (f"<b>{route_name(d['f'], d['t'])}</b>\n"
                f"Sanani tanlang (bir nechtasini belgilash mumkin):"
                + (f"\n\nTanlangan: {sel}" if sel else ""))
        return text, kb

    def trains_menu(self):
        d = self.draft
        kb = []
        for t in d["trains"]:
            num = t["number"]
            dep = t["departureDate"][-5:]
            arv = t["arrivalDate"][-5:]
            mark = "✅ " if num in d["sel"] else ""
            kb.append([btn(f"{mark}{num} ({t.get('brand') or ''}) ({dep} → {arv})", f"tr:{num}")])
        kb.append([btn("Barchasini tanlash" if len(d["sel"]) < len(d["trains"]) else
                       "Tanlovni bekor qilish", "tr_all")])
        kb.append([btn("⚙️ Filtrlar", "flt")])
        kb.append([btn("▶️ Kuzatuvni boshlash", "go")])
        kb.append([btn("⬅️ Orqaga", "back")])
        dates = ", ".join(date.fromisoformat(x).strftime("%d.%m") for x in sorted(d["dates"]))
        fs = filter_summary(d["fl"], [])
        text = (f"<b>{route_name(d['f'], d['t'])}</b> — {dates}\n\n"
                "Poyezdlarni tanlang. Hech biri tanlanmasa, hammasi kuzatiladi."
                + (f"\n\n{fs}" if fs else ""))
        if not d["trains"]:
            text += "\n\n<i>Bu sanalarda poyezdlar topilmadi, lekin kuzatuvni boshlash mumkin.</i>"
        return text, kb

    def filter_menu(self):
        fl = self.draft["fl"]
        ct = fl.get("ct", [])
        types = [btn(("✅ " if n in ct else "") + n, f"fc:{n}") for n, _ in CAR_TYPES]
        kb = [types[0:3], types[3:5],
              [btn(("✅ " if fl.get("low") else "") + "Faqat pastki joy", "fl_low")],
              [btn("Maks. narx: " + (money(fl["mx"]) if fl.get("mx") else "cheklovsiz"), "fl_mx")],
              [btn(f"Kamida joy: {fl.get('mn') or 1}", "fl_mn")],
              [btn("🧹 Filtrlarni tozalash", "fl_reset")],
              [btn("⬅️ Orqaga", "flt_back")]]
        return "Bildirishnoma faqat tanlangan shartlarga mos joylar haqida keladi.", kb

    def card(self, w, cur=None, err=None):
        text = (f"<b>Kuzatuv: {watch_title(w)}</b>\n")
        fs = filter_summary(w.get("fl") or {}, w.get("tr") or [])
        if fs:
            text += fs + "\n"
        text += "\n"
        if err:
            text += f"⚠️ {err}\n"
        elif cur is not None:
            if cur:
                text += "\n\n".join(offer_text(o) for o in list(cur.values())[:8])
                if len(cur) > 8:
                    text += f"\n\n… yana {len(cur) - 8} ta"
            else:
                text += "Bo'sh joylar mavjud emas. Paydo bo'lishi bilan xabar beraman."
        text += f"\n\n<i>So'nggi yangilanish: {now_str()}</i>"
        kb = [[btn("⏹ Kuzatuvni to'xtatish", f"stop:{w['i']}")],
              [btn("🔄 Yangilash", f"ref:{w['i']}")],
              [{"text": "🎫 Chipta olish (sayt)", "url": BUY_URL}],
              [btn("🔁 Qaytish yo'nalishi", f"rev:{w['i']}"), btn("🏠 Asosiy menyu", "menu")]]
        return text, kb

    # ------------------------------------------------ yordamchilar
    def show(self, mid, screen):
        text, kb = screen
        if mid:
            try:
                self.tg.edit(self.chat, mid, text, kb)
                return mid
            except RuntimeError as e:
                log("edit xato, yangi xabar:", e)
        return self.send_ui(text, kb)

    def new_draft(self, f=None, t=None):
        td = today()
        self.draft = {"f": f, "t": t, "dates": [], "ym": (td.year, td.month),
                      "trains": [], "sel": [], "fl": {}, "step": "from"}

    def load_trains(self):
        d = self.draft
        seen = {}
        for ds in sorted(d["dates"])[:4]:
            try:
                for t in self.rail.trains(d["f"], d["t"], date.fromisoformat(ds)):
                    seen.setdefault(t["number"], t)
            except Exception as e:
                log("poyezdlarni olishda xato:", e)
        d["trains"] = sorted(seen.values(), key=lambda t: t["departureDate"][-5:])

    def refresh_watch(self, w):
        try:
            trains = self.rail.trains(w["f"], w["t"], date.fromisoformat(w["d"]))
            return offers(trains, w.get("fl"), w.get("tr")), None
        except Exception as e:
            return None, str(e)

    def post_card(self, w, cur=None, err=None):
        text, kb = self.card(w, cur, err)
        w["m"] = self.send_ui(text, kb)

    # ------------------------------------------------ tugmalar
    def on_callback(self, cq):
        mid = cq["message"]["message_id"]
        before = set(self.store.ui)
        if mid not in before and not self.is_notice(mid):
            with self.store.lock:  # eski versiyadan qolgan menyu ham hisobga olinsin
                self.store.ui.append(mid)
        self.handle_callback(cq)
        # shu harakatda ko'rsatilgan xabar(lar)dan boshqa hamma eski menyu/kartani o'chiramiz
        new = set(self.store.ui) - before
        self.clean(keep=new | {mid})
        self.store.save()

    def is_notice(self, mid):
        return mid in self.store.notes

    def handle_callback(self, cq):
        data = cq.get("data") or ""
        mid = cq["message"]["message_id"]
        try:
            self.tg.call("answerCallbackQuery", callback_query_id=cq["id"])
        except Exception:
            pass
        st = self.store
        d = self.draft

        if data == "noop":
            return
        if data == "menu":
            self.draft = None
            self.show(mid, self.main_menu())
            return
        if data == "new":
            if len(st.watches) >= MAX_WATCHES:
                text, kb = self.main_menu()
                self.show(mid, (f"⚠️ Ko'pi bilan {MAX_WATCHES} ta kuzatuv. Avval birini to'xtating.\n\n"
                                + text, kb))
                return
            self.new_draft()
            self.show(mid, self.city_menu("Qayerdan?", "from"))
            return
        if data.startswith("w:"):
            w = st.get(int(data[2:]))
            if not w:
                self.show(mid, self.main_menu())
                return
            cur, err = self.refresh_watch(w)
            text, kb = self.card(w, cur, err)
            w["m"] = self.show(mid, (text, kb))
            st.save()
            return
        if data.startswith("stop:"):
            w = st.get(int(data[5:]))
            note = ""
            if w:
                notice = self.is_notice(mid)
                if w.get("m") == mid:
                    w["m"] = None  # shu karta menyuga aylanadi
                st.remove(w["i"])
                self.drop_watch_msgs(w)  # bilet xabarlari va karta
                note = f"⏹ To'xtatildi: {watch_title(w)}\n\n"
                if notice:
                    mid = None
            text, kb = self.main_menu()
            self.show(mid, (note + text, kb))
            return
        if data.startswith("ref:"):
            w = st.get(int(data[4:]))
            if w:
                cur, err = self.refresh_watch(w)
                self.tg.edit(self.chat, mid, *self.card(w, cur, err))
            return
        if data.startswith("rev:"):
            w = st.get(int(data[4:]))
            if w:
                self.new_draft(w["t"], w["f"])
                self.draft["step"] = "dates"
                self.show(mid, self.calendar_menu())
            return

        if d is None:  # eski xabardagi tugma
            self.show(mid, self.main_menu())
            return

        if data.startswith("from:"):
            d["f"] = data[5:]
            d["step"] = "to"
            self.show(mid, self.city_menu(f"Qayerdan: <b>{CITY[d['f']]}</b>\nQayerga?",
                                          "to", exclude=d["f"]))
        elif data.startswith("to:"):
            d["t"] = data[3:]
            d["step"] = "dates"
            self.show(mid, self.calendar_menu())
        elif data.startswith("cal:"):
            y, m = d["ym"]
            m += int(data[4:])
            if m == 0:
                y, m = y - 1, 12
            elif m == 13:
                y, m = y + 1, 1
            td = today()
            if (y, m) >= (td.year, td.month) and (y, m) <= (td.year + 1, td.month):
                d["ym"] = (y, m)
            self.show(mid, self.calendar_menu())
        elif data.startswith("day:"):
            ds = data[4:]
            if ds in d["dates"]:
                d["dates"].remove(ds)
            elif len(d["dates"]) < MAX_WATCHES - len(st.watches):
                d["dates"].append(ds)
            self.show(mid, self.calendar_menu())
        elif data == "dates_ok":
            d["step"] = "trains"
            self.tg.edit(self.chat, mid, "⏳ Poyezdlar qidirilmoqda...")
            self.load_trains()
            self.show(mid, self.trains_menu())
        elif data.startswith("tr:"):
            num = data[3:]
            if num in d["sel"]:
                d["sel"].remove(num)
            else:
                d["sel"].append(num)
            self.show(mid, self.trains_menu())
        elif data == "tr_all":
            all_nums = [t["number"] for t in d["trains"]]
            d["sel"] = [] if len(d["sel"]) == len(all_nums) else all_nums
            self.show(mid, self.trains_menu())
        elif data == "flt":
            d["step"] = "filters"
            self.show(mid, self.filter_menu())
        elif data.startswith("fc:"):
            name = data[3:]
            ct = d["fl"].setdefault("ct", [])
            ct.remove(name) if name in ct else ct.append(name)
            self.show(mid, self.filter_menu())
        elif data == "fl_low":
            d["fl"]["low"] = 0 if d["fl"].get("low") else 1
            self.show(mid, self.filter_menu())
        elif data == "fl_mx":
            cur = d["fl"].get("mx") or 0
            i = PRICE_STEPS.index(cur) if cur in PRICE_STEPS else 0
            d["fl"]["mx"] = PRICE_STEPS[(i + 1) % len(PRICE_STEPS)]
            self.show(mid, self.filter_menu())
        elif data == "fl_mn":
            cur = d["fl"].get("mn") or 1
            i = MIN_SEATS_STEPS.index(cur) if cur in MIN_SEATS_STEPS else 0
            d["fl"]["mn"] = MIN_SEATS_STEPS[(i + 1) % len(MIN_SEATS_STEPS)]
            self.show(mid, self.filter_menu())
        elif data == "fl_reset":
            d["fl"] = {}
            self.show(mid, self.filter_menu())
        elif data == "flt_back":
            d["step"] = "trains"
            self.show(mid, self.trains_menu())
        elif data == "go":
            self.start_watches(mid)
        elif data == "back":
            step = d["step"]
            if step == "from":
                self.draft = None
                self.show(mid, self.main_menu())
            elif step == "to":
                d["step"] = "from"
                self.show(mid, self.city_menu("Qayerdan?", "from"))
            elif step == "dates":
                d["step"] = "to"
                self.show(mid, self.city_menu(f"Qayerdan: <b>{CITY[d['f']]}</b>\nQayerga?",
                                              "to", exclude=d["f"]))
            elif step == "trains":
                d["step"] = "dates"
                self.show(mid, self.calendar_menu())

    def start_watches(self, mid):
        d = self.draft
        fl = {k: v for k, v in d["fl"].items() if v}
        tr = d["sel"] if d["sel"] and len(d["sel"]) < len(d["trains"]) else []
        self.tg.edit(self.chat, mid, f"✅ Kuzatuv boshlandi: {len(d['dates'])} ta sana.")
        for ds in sorted(d["dates"]):
            w = self.store.add({"f": d["f"], "t": d["t"], "d": ds, "tr": tr,
                                "fl": fl, "s": {}, "b": 0})
            cur, err = self.refresh_watch(w)
            if cur is not None:
                w["s"] = {k: o["n"] for k, o in cur.items()}
            else:
                w["b"] = 1
            self.post_card(w, cur, err)
        self.draft = None
        self.store.save()

    # ------------------------------------------------ matnli buyruqlar
    def on_message(self, m):
        text = (m.get("text") or "").strip()
        self.tg.delete(self.chat, [m["message_id"]])  # foydalanuvchi yozgan buyruq ham qolmasin
        self.clean()
        self.draft = None
        if text.startswith("/clean"):
            self.sweep(m["message_id"])
            self.send_ui(*self.main_menu())
        elif text.startswith("/check") or text.startswith("/list"):
            for w in list(self.store.watches):
                cur, err = self.refresh_watch(w)
                self.post_card(w, cur, err)
            if not self.store.watches:
                self.send_ui(*self.main_menu())
        else:
            self.send_ui(*self.main_menu())
        self.store.save()

    # ------------------------------------------------ fon tekshiruvi
    def check_all(self):
        changed = self.store.prune()
        for w in list(self.store.watches):
            if not self.store.get(w["i"]):
                continue
            try:
                trains = self.rail.trains(w["f"], w["t"], date.fromisoformat(w["d"]))
            except Blocked:
                raise
            except Exception as e:
                log("tekshirish xato:", watch_title(w), e)
                continue
            cur = offers(trains, w.get("fl"), w.get("tr"))
            old = w.get("s") or {}
            new_state = {k: o["n"] for k, o in cur.items()}
            fresh = [o for k, o in cur.items() if o["n"] > old.get(k, 0)]
            if w.get("b"):
                fresh = []
                w["b"] = 0
                changed = True
            if new_state != old:
                w["s"] = new_state
                changed = True
                if w.get("m"):
                    try:
                        self.tg.edit(self.chat, w["m"], *self.card(w, cur))
                    except Exception as e:
                        log("kartani yangilab bo'lmadi:", e)
            if fresh:
                log("YANGI JOY:", watch_title(w))
                text = ("🎉 <b>Yangi bilet ochildi!</b>\n\n"
                        f"<b>Sana:</b> {w['d']}\n"
                        f"<b>Yo'nalish:</b> {route_name(w['f'], w['t'])}\n\n"
                        + "\n\n".join(offer_text(o) for o in fresh[:6]))
                kb = [[{"text": f"🛒 {o['num']} {CLASS_NAMES.get(o['cls'], o['cls'])} — band qilish",
                        "url": buy_link(w, o)}] for o in fresh[:4]]
                kb.append([btn("⏹ Kuzatuvni to'xtatish", f"stop:{w['i']}")])
                mid = self.tg.send(self.chat, text, kb)["message_id"]
                with self.store.lock:
                    self.store.notes.append(mid)  # bilet xabarlari hech qachon o'chirilmaydi
                changed = True
            time.sleep(random.uniform(0.5, 1.5))
        if changed:
            self.store.save()

    def checker_loop(self, stop):
        while not stop.is_set():
            delay = random.choice(CHECK_INTERVALS) + random.uniform(-1, 1)
            try:
                self.check_all()
                if self.backoff and self.block_mid:
                    # ogohlantirish o'rniga qisqa xabar; keyingi harakatda o'chadi
                    try:
                        self.tg.edit(self.chat, self.block_mid, "✅ Sayt yana javob beryapti, kuzatish davom etmoqda.")
                    except Exception:
                        pass
                    self.block_mid = None
                self.backoff = 0
            except Blocked:
                self.backoff = min(max(self.backoff * 2, 300), 3600)
                log(f"429: {self.backoff} soniya kutaman")
                msg = (f"⚠️ Sayt so'rovlarni vaqtincha blokladi. "
                       f"{self.backoff // 60} daqiqa kutib, qayta urinaman.")
                try:
                    if self.block_mid:
                        self.tg.edit(self.chat, self.block_mid, msg)
                    else:
                        self.block_mid = self.send_ui(msg)
                        self.store.save()
                except Exception:
                    pass
                delay = self.backoff
            except Exception as e:
                log("check_all xato:", e)
            stop.wait(max(5, delay))


# ================================================================ asosiy
def main():
    if not TG_TOKEN:
        sys.exit("TG_TOKEN berilmagan")
    tg, rail = TG(TG_TOKEN), Rail()
    me = tg.call("getMe")
    log("bot:", "@" + me["username"])
    tg.call("setMyCommands", commands=[
        {"command": "start", "description": "Asosiy menyu"},
        {"command": "check", "description": "Barcha kuzatuvlarni hozir tekshirish"},
        {"command": "clean", "description": "Chatni tozalash"},
    ])

    if not TG_CHAT_ID:
        log("TG_CHAT_ID yo'q: botga /start yozing, u ID'ingizni aytadi.")
        while True:
            for u in tg.updates(30):
                m = u.get("message") or {}
                if m.get("chat"):
                    tg.send(m["chat"]["id"], f"Sizning ID: <code>{m['chat']['id']}</code>")

    chat = int(TG_CHAT_ID)
    store = Store(tg, chat)
    bot = Bot(tg, rail, store, chat)

    try:
        t0 = time.time()
        rail.trains("2900000", "2900750", today())
        log("start:", f"sayt javob beryapti ({time.time() - t0:.1f} s)")
    except Exception as e:
        # faqat muammo bo'lsa xabar beramiz
        log("start: saytga ulanib bo'lmadi:", e)
        bot.send_ui(f"⚠️ Bot qayta ishga tushdi, lekin saytga ulanib bo'lmadi: {e}\n"
                    f"Kuzatuvlar ({len(store.watches)} ta) davom etadi, sayt tiklanishi bilan tekshiraveradi.")
        store.save()

    store.save()
    if store.old_pin:  # holat endi faylda: eski qadalgan xabar kerak emas
        try:
            tg.call("unpinAllChatMessages", chat_id=chat)
        except Exception as e:
            log("unpin xato:", e)
        tg.delete(chat, [store.old_pin])
        log("eski qadalgan holat xabari o'chirildi")

    if not store.swept:
        # yangi versiyaga o'tganda bir marta: eski xabarlarni tozalaymiz
        try:
            probe = tg.send(chat, "🧹", silent=True)["message_id"]
            bot.sweep(probe)
            store.save()
            log("eski xabarlar tozalandi")
        except Exception as e:
            log("tozalashda xato:", e)

    stop = threading.Event()
    threading.Thread(target=bot.checker_loop, args=(stop,), daemon=True).start()

    started = time.time()
    while True:
        if MAX_RUNTIME and time.time() - started > MAX_RUNTIME:
            log("MAX_RUNTIME tugadi, chiqyapman")
            stop.set()
            return
        try:
            for u in tg.updates(25):
                cq = u.get("callback_query")
                m = u.get("message")
                who = (cq or {}).get("from", {}).get("id") or ((m or {}).get("chat") or {}).get("id")
                if who != chat:
                    if m:
                        tg.send(m["chat"]["id"], "Bu shaxsiy bot.")
                    continue
                try:
                    with store.lock:
                        if cq and cq.get("message"):
                            bot.on_callback(cq)
                        elif m and m.get("text"):
                            bot.on_message(m)
                except Exception as e:
                    log("ishlov xato:", repr(e))
                    try:
                        bot.send_ui(f"Xato: {e}")
                    except Exception:
                        pass
        except Exception as e:
            log("telegram xato:", e)
            time.sleep(5)


if __name__ == "__main__":
    if len(sys.argv) > 3 and sys.argv[1] == "--test":
        # Telegram'siz sinov: python bot.py --test 25.12.2026 Toshkent Qarshi
        dd = datetime.strptime(sys.argv[2], "%d.%m.%Y").date()
        code = {n.lower(): c for n, c in CITIES}
        tr = Rail().trains(code[sys.argv[3].lower()], code[sys.argv[4].lower()], dd)
        print(f"{sys.argv[3]} → {sys.argv[4]}, {dd}: {len(tr)} ta poyezd")
        for o in offers(tr).values():
            print(offer_text(o).replace("<b>", "").replace("</b>", "")
                  .replace("<i>", "").replace("</i>", ""), "\n")
        sys.exit(0)
    main()
