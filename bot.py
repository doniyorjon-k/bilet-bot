"""
eticket.uzrailpass.uz uchun bilet kuzatuvchi Telegram bot (hamma uchun ochiq).

Hamma narsa tugmalar orqali: shahar -> shahar -> sana(lar) yoki oraliq ->
poyezdlar -> (qaytish sanalari) -> filtrlar -> kuzatuvni boshlash.
Yangi joy paydo bo'lsa yoki ko'paysa, joy kam qolsa — darhol xabar yuboradi.

Muhit o'zgaruvchilari:
  TG_TOKEN        - @BotFather bergan token (majburiy)
  TG_CHAT_ID      - admin Telegram ID: /stats va statistika faqat unga
  CHECK_INTERVAL  - tekshirish oraliqlari, soniyada, vergul bilan
                    (standart "10,15,20": har safar tasodifan bittasi)
  MAX_RUNTIME     - shuncha soniyadan keyin o'zi to'xtaydi (0 = cheksiz)
  STATE_FILE      - holat fayli (standart state/state.json)
  BILLING_SUB     - Google Cloud byudjet ogohlantirishlari keladigan Pub/Sub obunasi
                    (projects/../subscriptions/..); berilsa, xarajat chiqqanda faqat
                    adminga xabar yuboradi. Faqat Google Cloud serverida ishlaydi.
  HC_URL          - "yurak urishi" manzili (healthchecks.io). Bot sog' bo'lsa, har
                    ~5 daqiqada shu manzilga signal yuboradi; signal kelmay qolsa,
                    healthchecks.io adminga xabar beradi.
"""

import base64
import calendar
import html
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
USER_WATCHES = 5     # oddiy foydalanuvchi uchun kuzatuvlar soni
ADMIN_WATCHES = 12
MAX_DAYS = 7         # bitta kuzatuvdagi sanalar (har yo'nalish uchun)
LOW_N = 3            # shundan kam joy qolsa — "joy kam qoldi" xabari
# jo'nash vaqti filtri: (kod, nom, soatdan, soatgacha)
TIME_SLOTS = [("", "Farqi yo'q", 0, 24), ("m", "Ertalab 05–12", 5, 12),
              ("d", "Kunduzi 12–18", 12, 18), ("e", "Kechqurun 18–24", 18, 24),
              ("n", "Tunda 00–05", 0, 5)]

TG_TOKEN = "".join(os.environ.get("TG_TOKEN", "").split())
TG_CHAT_ID = "".join(os.environ.get("TG_CHAT_ID", "").split())
CHECK_INTERVALS = [max(5, int(x)) for x in
                   os.environ.get("CHECK_INTERVAL", "10,15,20").split(",") if x.strip()]
MAX_RUNTIME = int(os.environ.get("MAX_RUNTIME", "0"))
BILLING_SUB = os.environ.get("BILLING_SUB", "").strip()
HC_URL = os.environ.get("HC_URL", "").strip()
HC_EVERY = 240        # yurak urishi oralig'i, soniya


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
        self.cache = {}      # qisqa kesh: bir xil so'rov bir necha soniya ichida qayta yuborilmaydi
        self.calls = 0

    def _token(self):
        self.s.get(SITE + "/api/v1/csrf-token", timeout=20)
        return self.s.cookies.get("XSRF-TOKEN", "")

    def trains(self, dep, arv, day, max_age=6):
        key = (dep, arv, str(day))
        hit = self.cache.get(key)
        if hit and time.time() - hit[0] < max_age:
            return hit[1]
        res = self._trains(dep, arv, day)
        self.cache[key] = (time.time(), res)
        if len(self.cache) > 500:
            self.cache = {k: v for k, v in self.cache.items() if time.time() - v[0] < 60}
        return res

    def _post(self, body, tok):
        """Sayt bo'sh turgan ulanishni uzib qo'yadi — shunda yangi ulanish bilan qayta urinamiz."""
        for attempt in range(3):
            try:
                return self.s.post(SITE + "/api/v3/handbook/trains/list", json=body,
                                   headers={"X-XSRF-TOKEN": tok}, timeout=30)
            except requests.ConnectionError:
                if attempt == 2:
                    raise
                for ad in self.s.adapters.values():
                    ad.close()  # eski ulanishlarni tashlab, yangisini ochamiz
                time.sleep(1 + attempt)

    def _trains(self, dep, arv, day):
        if isinstance(day, str):
            day = date.fromisoformat(day)
        body = {"directions": {"forward": {
            "date": day.isoformat(), "depStationCode": dep, "arvStationCode": arv,
        }}, "routeType": "INTERCITY"}
        with self.lock:
            for attempt in range(2):
                tok = self.s.cookies.get("XSRF-TOKEN") or self._token()
                self.calls += 1
                r = self._post(body, tok)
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
        if flt.get("tm"):
            slot = next((x for x in TIME_SLOTS if x[0] == flt["tm"]), None)
            try:
                hh = int((t.get("departureDate") or "")[-5:-3])
            except ValueError:
                hh = None
            if slot and hh is not None and not (slot[2] <= hh < slot[3]):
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


def buy_link(o):
    """Saytning o'z havolasi: poyezdni topib, vagon tanlash sahifasini ochadi."""
    from urllib.parse import quote
    y, m, d = o["d"].split("-")
    q = f"date={d}.{m}.{y}&f={o['f']}&t={o['t']}&number={quote(o['num'])}"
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
def iso_now():
    return (datetime.utcnow() + timedelta(hours=5)).strftime("%Y-%m-%d %H:%M")


class Store:
    """Hamma foydalanuvchilar va kuzatuvlar STATE_FILE faylida (GitHub cache uni olib o'tadi).
    watch: {"i": id, "u": egasi, "f", "t": kodlar, "ds": [borish sanalari], "rd": [qaytish sanalari],
            "tr": [poyezdlar], "fl": {filtr}, "s": {kalit: joy}, "lw": [kam-qoldi aytilgan kalitlar],
            "m": karta xabari, "b": 1 = keyingi tekshiruv faqat boshlang'ich holatni oladi}
    user:  {"name", "un", "since", "last", "ui": [o'chadigan xabarlar], "k": [bilet xabarlari],
            "nt": yuborilgan bilet xabarlari soni, "blk": 1 = botni bloklagan}"""

    def __init__(self, admin):
        self.admin = admin
        self.watches = []
        self.next_id = 1
        self.users = {}
        self.stats = {"tot": {}, "days": {}}
        self.lock = threading.RLock()
        self.load()

    def load(self):
        try:
            with open(STATE_FILE, encoding="utf-8") as fh:
                data = json.load(fh)
        except FileNotFoundError:
            return
        except Exception as e:
            log("holat faylini o'qib bo'lmadi:", e)
            return
        if "users" not in data:  # bitta foydalanuvchili eski versiyadan ko'chirish
            data = {"n": data.get("n", 1), "w": data.get("w", []), "stats": {},
                    "users": {str(self.admin): {"ui": data.get("u", []), "k": data.get("k", [])}}}
        self.users = data["users"]
        for u in self.users.values():
            for k, v in (("ui", []), ("k", []), ("nt", 0), ("name", ""), ("un", ""),
                         ("since", iso_now()), ("last", iso_now())):
                u.setdefault(k, v)
        for w in data.get("w", []):
            if "d" in w:  # eski: bitta sana
                w = {"i": w["i"], "u": self.admin, "f": w["f"], "t": w["t"], "ds": [w["d"]],
                     "rd": [], "tr": w.get("tr") or [], "fl": w.get("fl") or {},
                     "s": {}, "lw": [], "m": w.get("m"), "b": 1}
            self.watches.append(w)
        self.next_id = max([data.get("n", 1)] + [w["i"] + 1 for w in self.watches])
        self.stats = data.get("stats") or {}
        self.stats.setdefault("tot", {})
        self.stats.setdefault("days", {})
        log(f"holat yuklandi: {len(self.users)} foydalanuvchi, {len(self.watches)} kuzatuv")

    def save(self):
        with self.lock:
            for u in self.users.values():
                u["ui"] = u["ui"][-60:]
                u["k"] = u["k"][-300:]
            text = json.dumps({"v": 2, "n": self.next_id, "users": self.users,
                               "w": self.watches, "stats": self.stats},
                              ensure_ascii=False, separators=(",", ":"))
        os.makedirs(os.path.dirname(STATE_FILE) or ".", exist_ok=True)
        tmp = STATE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, STATE_FILE)

    def user(self, uid):
        with self.lock:
            u = self.users.get(str(uid))
            if u is None:
                u = self.users[str(uid)] = {"ui": [], "k": [], "nt": 0, "name": "", "un": "",
                                            "since": iso_now(), "last": iso_now()}
                self.bump("nu")
            return u

    def bump(self, field, n=1):
        with self.lock:
            tot = self.stats["tot"]
            tot[field] = tot.get(field, 0) + n
            days = self.stats["days"]
            day = days.setdefault(today().isoformat(), {})
            day[field] = day.get(field, 0) + n
            for old in sorted(days)[:-40]:
                del days[old]

    def mine(self, uid):
        return [w for w in self.watches if w["u"] == uid]

    def get(self, wid, uid=None):
        w = next((w for w in self.watches if w["i"] == wid), None)
        if w and uid is not None and w["u"] != uid:
            return None
        return w

    def add(self, w):
        with self.lock:
            w["i"] = self.next_id
            self.next_id += 1
            self.watches.append(w)
            self.watches.sort(key=lambda x: (x["ds"][0], x["f"], x["t"]))
        return w

    def remove(self, wid):
        with self.lock:
            self.watches = [w for w in self.watches if w["i"] != wid]

    def prune(self):
        """O'tib ketgan sanalarni olib tashlaydi; borish sanalari qolmagan kuzatuv o'chadi."""
        t = today().isoformat()
        gone = []
        with self.lock:
            for w in self.watches:
                w["ds"] = [d for d in w["ds"] if d >= t]
                w["rd"] = [d for d in (w.get("rd") or []) if d >= t]
                if not w["ds"]:
                    gone.append(w)
            self.watches = [w for w in self.watches if w["ds"]]
        return gone


def route_name(f, t):
    return f"{CITY.get(f, f)} → {CITY.get(t, t)}"


def dates_label(ds):
    ds = sorted(ds)
    if not ds:
        return ""
    dd = [date.fromisoformat(x) for x in ds]
    if len(dd) == 1:
        return dd[0].strftime("%d.%m.%Y")
    if all((dd[i + 1] - dd[i]).days == 1 for i in range(len(dd) - 1)):
        return f"{dd[0].strftime('%d.%m')}–{dd[-1].strftime('%d.%m.%Y')}"
    s = ", ".join(x.strftime("%d.%m") for x in dd[:4])
    return s + (f" +{len(dd) - 4}" if len(dd) > 4 else "")


def watch_title(w):
    t = f"{route_name(w['f'], w['t'])}, {dates_label(w['ds'])}"
    if w.get("rd"):
        t += f" ⇄ {dates_label(w['rd'])}"
    return t


def slot_name(code):
    return next((x[1] for x in TIME_SLOTS if x[0] == (code or "")), TIME_SLOTS[0][1])


def filter_summary(fl, trains):
    parts = []
    if trains:
        parts.append("Poyezdlar: " + ", ".join(trains))
    if fl.get("ct"):
        parts.append("Vagon: " + ", ".join(fl["ct"]))
    if fl.get("tm"):
        parts.append("Jo'nash: " + slot_name(fl["tm"]))
    if fl.get("low"):
        parts.append("Faqat pastki joy")
    if fl.get("mx"):
        parts.append("Maks. narx: " + money(fl["mx"]))
    if (fl.get("mn") or 1) > 1:
        parts.append(f"Kamida {fl['mn']} joy")
    if fl.get("nolw"):
        parts.append("\"Joy kam qoldi\" xabari o'chirilgan")
    return "\n".join(parts)


def short_cls(o):
    return CLASS_NAMES.get(o["cls"], o["cls"])


def buy_buttons(offs, limit=4):
    kb = []
    for o in offs[:limit]:
        dd = date.fromisoformat(o["d"]).strftime("%d.%m")
        kb.append([{"text": f"🛒 {o['num']} {short_cls(o)}, {dd} — band qilish", "url": buy_link(o)}])
    return kb


# ================================================================ bot
class Bot:
    def __init__(self, tg, rail, store, admin):
        self.tg, self.rail, self.store, self.admin = tg, rail, store, admin
        self.drafts = {}       # foydalanuvchi -> kuzatuv yaratish/tahrirlash jarayoni
        self.backoff = 0
        self.block_mid = None  # adminga "sayt blokladi" xabari
        self.started = time.time()
        self.last_cycle = (0, 0.0)  # (so'rovlar soni, soniya)
        self.hits = {}         # oddiy spam himoyasi
        self.tg_alive = time.time()  # Telegram tsikli oxirgi marta aylangan payt
        self.hc_last = 0

    # ------------------------------------------------ toza chat
    def send_ui(self, uid, text, kb=None, silent=False):
        """Keyingi harakatda o'chib ketadigan xabar."""
        mid = self.tg.send(uid, text, kb, silent=silent)["message_id"]
        with self.store.lock:
            self.store.user(uid)["ui"].append(mid)
        return mid

    def send_note(self, uid, text, kb=None):
        """Bilet xabari: hech qachon o'chirilmaydi."""
        u = self.store.user(uid)
        if u.get("blk"):
            return None
        try:
            mid = self.tg.send(uid, text, kb)["message_id"]
        except RuntimeError as e:
            if any(x in str(e) for x in ("blocked", "deactivated", "chat not found")):
                u["blk"] = 1
                log("foydalanuvchi botni bloklagan:", uid)
                return None
            raise
        with self.store.lock:
            u["k"].append(mid)
        return mid

    def clean(self, uid, keep=()):
        keep = {k for k in keep if k}
        with self.store.lock:
            u = self.store.user(uid)
            drop = [x for x in u["ui"] if x not in keep]
            u["ui"] = [x for x in u["ui"] if x in keep]
            for w in self.store.mine(uid):
                if w.get("m") in drop:
                    w["m"] = None
        if drop:
            self.tg.delete(uid, drop)

    def show(self, uid, mid, screen):
        text, kb = screen
        if mid:
            try:
                self.tg.edit(uid, mid, text, kb)
                return mid
            except RuntimeError as e:
                log("edit xato, yangi xabar:", e)
        return self.send_ui(uid, text, kb)

    def is_note(self, uid, mid):
        return mid in self.store.user(uid)["k"]

    def limit(self, uid):
        return ADMIN_WATCHES if uid == self.admin else USER_WATCHES

    # ------------------------------------------------ ekranlar
    def main_menu(self, uid, note=""):
        mine = self.store.mine(uid)
        kb = [[btn(f"🔎 {watch_title(w)}", f"w:{w['i']}")] for w in mine]
        kb.append([btn("➕ Yangi kuzatuvni boshlash", "new")])
        if uid == self.admin:
            kb.append([btn("📊 Statistika", "stats")])
        text = (note + "🚆 <b>Bilet kuzatuvchi</b>\n"
                "eticket.uzrailpass.uz saytida bo'sh joy paydo bo'lishi bilan xabar beraman.\n\n"
                + (f"Sizning kuzatuvlaringiz: {len(mine)} ta. Ko'rish uchun bosing."
                   if mine else "Hozircha kuzatuv yo'q. Yangisini boshlang."))
        return text, kb

    def city_menu(self, title, prefix, exclude=None):
        cities = [(n, c) for n, c in CITIES if c != exclude]
        kb = [[btn(n, f"{prefix}:{c}") for n, c in cities[i:i + 2]]
              for i in range(0, len(cities), 2)]
        kb.append([btn("⬅️ Orqaga", "back")])
        return title, kb

    def calendar_menu(self, uid):
        d = self.drafts[uid]
        ret = d["step"] == "rdates"
        key = "rdates" if ret else "dates"
        sel = d[key]
        y, m = d["ym"]
        first = today()
        if ret and d["dates"]:
            first = max(first, date.fromisoformat(min(d["dates"])))
        kb = [[btn("<<", "cal:-1"), btn(f"{MONTHS[m]} {y}", "noop"), btn(">>", "cal:1")],
              [btn(x, "noop") for x in ["Du", "Se", "Ch", "Pa", "Ju", "Sh", "Ya"]]]
        for week in calendar.monthcalendar(y, m):
            row = []
            for day in week:
                if day == 0:
                    row.append(btn(" ", "noop"))
                    continue
                dd = date(y, m, day)
                if dd < first:
                    row.append(btn("·", "noop"))
                elif dd.isoformat() == d.get("anchor"):
                    row.append(btn(f"▶{day}", f"day:{dd.isoformat()}"))
                elif dd.isoformat() in sel:
                    row.append(btn(f"✅{day}", f"day:{dd.isoformat()}"))
                else:
                    row.append(btn(str(day), f"day:{dd.isoformat()}"))
            kb.append(row)
        if d.get("rng"):
            kb.append([btn("↔️ Endi oxirgi kunni bosing (bekor qilish)" if d.get("anchor")
                           else "↔️ Boshlang'ich kunni bosing (bekor qilish)", "rng")])
        else:
            kb.append([btn("↔️ Oraliqni belgilash (masalan 25–30)", "rng")])
        if sel:
            kb.append([btn(f"Davom etish ({len(sel)} ta sana) ➡️", "rdates_ok" if ret else "dates_ok")])
            kb.append([btn("🧹 Tanlovni tozalash", "day_clear")])
        kb.append([btn("⬅️ Orqaga", "back")])
        route = route_name(d["t"], d["f"]) if ret else route_name(d["f"], d["t"])
        text = (f"<b>{'⬅️ Qaytish: ' if ret else ''}{route}</b>\n"
                f"Sanani bosing — bir nechta kunni belgilash mumkin. Ketma-ket kunlar uchun "
                f"↔️ Oraliq tugmasini bosib, boshlang'ich va oxirgi kunni tanlang. "
                f"Ko'pi bilan {MAX_DAYS} kun, hammasi bitta kuzatuv bo'ladi."
                + (f"\n\nTanlangan: {dates_label(sel)}" if sel else ""))
        if d.get("warn"):
            text += f"\n\n⚠️ {d.pop('warn')}"
        return text, kb

    def trains_menu(self, uid):
        d = self.drafts[uid]
        kb = []
        for t in d["trains"]:
            num = t["number"]
            mark = "✅ " if num in d["sel"] else ""
            kb.append([btn(f"{mark}{num} ({t.get('brand') or ''}) "
                           f"({t['departureDate'][-5:]} → {t['arrivalDate'][-5:]})", f"tr:{num}")])
        if d["trains"]:
            kb.append([btn("Barchasini tanlash" if len(d["sel"]) < len(d["trains"]) else
                           "Tanlovni bekor qilish", "tr_all")])
        kb.append([btn("⚙️ Filtrlar (vagon, vaqt, narx...)", "flt")])
        if d["rdates"]:
            kb.append([btn(f"🔁 Qaytish: {dates_label(d['rdates'])} (o'zgartirish)", "ret"),
                       btn("❌", "ret_del")])
        else:
            kb.append([btn("🔁 Qaytish ham kerak (ikkala tomonga)", "ret")])
        kb.append([btn("💾 O'zgarishlarni saqlash" if d.get("edit") else "▶️ Kuzatuvni boshlash", "go")])
        kb.append([btn("⬅️ Orqaga", "back")])
        fs = filter_summary(d["fl"], [])
        text = (f"<b>{route_name(d['f'], d['t'])}</b> — {dates_label(d['dates'])}\n"
                + (f"⬅️ Qaytish: {dates_label(d['rdates'])} — faqat ikkala tomonda ham joy "
                   f"bo'lsa xabar beraman.\n" if d["rdates"] else "")
                + "\nPoyezdlarni tanlang. Hech biri tanlanmasa, hammasi kuzatiladi."
                + (f"\n\n{fs}" if fs else ""))
        if not d["trains"]:
            text += "\n\n<i>Bu sanalarda poyezdlar topilmadi, lekin kuzatuvni boshlash mumkin.</i>"
        return text, kb

    def filter_menu(self, uid):
        fl = self.drafts[uid]["fl"]
        ct = fl.get("ct", [])
        types = [btn(("✅ " if n in ct else "") + n, f"fc:{n}") for n, _ in CAR_TYPES]
        kb = [types[0:3], types[3:5],
              [btn(f"🕐 Jo'nash vaqti: {slot_name(fl.get('tm'))}", "fl_tm")],
              [btn(("✅ " if fl.get("low") else "") + "Faqat pastki joy", "fl_low")],
              [btn("Maks. narx: " + (money(fl["mx"]) if fl.get("mx") else "cheklovsiz"), "fl_mx")],
              [btn(f"Kamida joy: {fl.get('mn') or 1}", "fl_mn")],
              [btn(("❌" if fl.get("nolw") else "✅") + f" \"Joy kam qoldi\" xabari (≤{LOW_N})", "fl_lw")],
              [btn("🧹 Filtrlarni tozalash", "fl_reset")],
              [btn("⬅️ Orqaga", "flt_back")]]
        return ("Bildirishnoma faqat tanlangan shartlarga mos joylar haqida keladi.\n"
                "Jo'nash vaqti va narxni bosib, variantlarni almashtiring."), kb

    def card(self, w, cur=None, err=None, head=""):
        text = head + f"<b>Kuzatuv: {watch_title(w)}</b>\n"
        fs = filter_summary(w.get("fl") or {}, w.get("tr") or [])
        if fs:
            text += fs + "\n"
        if w.get("rd"):
            text += "<i>Faqat ikkala yo'nalishda ham joy bo'lsa xabar beraman.</i>\n"
        text += "\n"
        if err:
            text += f"⚠️ {html.escape(err)}\n"
        elif cur is not None:
            fw = [o for o in cur.values() if o["leg"] == "F"]
            rw = [o for o in cur.values() if o["leg"] == "R"]
            if not cur:
                text += "Bo'sh joylar mavjud emas. Paydo bo'lishi bilan xabar beraman."
            else:
                parts = []
                for title, offs in (("➡️ <b>Borish</b>", fw), ("⬅️ <b>Qaytish</b>", rw)):
                    if not w.get("rd") and title.startswith("⬅️"):
                        continue
                    body = "\n\n".join(offer_text(o) for o in offs[:5]) or "Joy yo'q."
                    if len(offs) > 5:
                        body += f"\n\n… yana {len(offs) - 5} ta"
                    parts.append((title + "\n" if w.get("rd") else "") + body)
                text += "\n\n".join(parts)
        text += f"\n\n<i>So'nggi yangilanish: {now_str()}</i>"
        kb = [[btn("✏️ O'zgartirish", f"edit:{w['i']}"), btn("🔄 Yangilash", f"ref:{w['i']}")],
              [btn("⏹ Kuzatuvni to'xtatish", f"stop:{w['i']}")],
              [{"text": "🎫 Saytni ochish", "url": BUY_URL}],
              [btn("🔁 Teskari yo'nalish", f"rev:{w['i']}"), btn("🏠 Asosiy menyu", "menu")]]
        return text, kb

    def stats_screen(self):
        st = self.store
        td = today().isoformat()
        day = st.stats["days"].get(td, {})
        tot = st.stats["tot"]
        week_ago = (today() - timedelta(days=7)).isoformat()
        active = sum(1 for u in st.users.values() if u.get("last", "") >= week_ago)
        owners = {w["u"] for w in st.watches}
        routes = {}
        for w in st.watches:
            r = route_name(w["f"], w["t"])
            routes[r] = routes.get(r, 0) + 1
        top = sorted(routes.items(), key=lambda x: -x[1])[:5]
        newest = sorted(st.users.items(), key=lambda x: x[1].get("since", ""), reverse=True)[:5]
        n, secs = self.last_cycle
        up = int(time.time() - self.started)
        lines = [
            "📊 <b>Statistika</b>",
            "",
            f"👥 Foydalanuvchilar: <b>{len(st.users)}</b> (bugun yangi: {day.get('nu', 0)}, "
            f"7 kunda faol: {active})",
            f"🔎 Faol kuzatuvlar: <b>{len(st.watches)}</b> ({len(owners)} kishida)",
            f"🎉 Bilet xabarlari: bugun {day.get('nt', 0)}, jami {tot.get('nt', 0)}",
            f"⏳ \"Joy kam qoldi\": bugun {day.get('lw', 0)}, jami {tot.get('lw', 0)}",
            f"🌐 Saytga so'rovlar: bugun {day.get('rq', 0)}, jami {tot.get('rq', 0)}",
            f"🚫 Sayt bloklashi (429): bugun {day.get('bl', 0)}, jami {tot.get('bl', 0)}",
            f"⏱ So'nggi aylanish: {n} so'rov, {secs:.1f} s",
            f"🤖 Shu nusxa ishlayapti: {up // 3600} soat {up % 3600 // 60} daqiqa",
        ]
        if top:
            lines += ["", "🏆 <b>Mashhur yo'nalishlar</b>"]
            lines += [f"{i + 1}. {r} — {c}" for i, (r, c) in enumerate(top)]
        if newest:
            lines += ["", "🆕 <b>Oxirgi foydalanuvchilar</b>"]
            for uid, u in newest:
                nm = html.escape(u.get("name") or uid)
                un = f" @{html.escape(u['un'])}" if u.get("un") else ""
                cnt = len(st.mine(int(uid)))
                blk = " (bloklagan)" if u.get("blk") else ""
                lines.append(f"• {nm}{un} — {cnt} kuzatuv, {u.get('since', '')[:10]}{blk}")
        lines.append(f"\n<i>{now_str()}</i>")
        kb = [[btn("🔄 Yangilash", "stats")], [btn("🏠 Asosiy menyu", "menu")]]
        return "\n".join(lines), kb

    # ------------------------------------------------ ma'lumot
    def new_draft(self, uid, f=None, t=None):
        td = today()
        self.drafts[uid] = {"f": f, "t": t, "dates": [], "rdates": [], "ym": (td.year, td.month),
                            "trains": [], "sel": [], "fl": {}, "step": "from", "anchor": None}
        return self.drafts[uid]

    def load_trains(self, d):
        seen = {}
        for ds in sorted(d["dates"]):
            try:
                for t in self.rail.trains(d["f"], d["t"], ds, max_age=60):
                    seen.setdefault(t["number"], t)
            except Exception as e:
                log("poyezdlarni olishda xato:", e)
        d["trains"] = sorted(seen.values(), key=lambda t: t["departureDate"][-5:])

    def watch_offers(self, w, fetch):
        """Kuzatuvdagi hamma sanalar (va qaytish) bo'yicha mos joylar: {kalit: offer}."""
        cur = {}
        legs = [("F", w["f"], w["t"], w["ds"], w.get("tr"))]
        if w.get("rd"):
            legs.append(("R", w["t"], w["f"], w["rd"], None))
        for leg, f, t, ds, only in legs:
            for d in sorted(ds):
                for k, o in offers(fetch(f, t, d), w.get("fl"), only).items():
                    o.update(f=f, t=t, d=d, leg=leg)
                    cur[f"{leg}|{d}|{k}"] = o
        return cur

    def refresh_watch(self, w):
        try:
            return self.watch_offers(w, lambda f, t, d: self.rail.trains(f, t, d)), None
        except Exception as e:
            return None, str(e)

    def save_watch(self, w, cur):
        w["s"] = {k: o["n"] for k, o in cur.items()} if cur is not None else {}
        w["b"] = 0 if cur is not None else 1
        w["lw"] = []

    # ------------------------------------------------ tugmalar
    def on_callback(self, uid, cq):
        mid = cq["message"]["message_id"]
        u = self.store.user(uid)
        before = set(u["ui"])
        if mid not in before and not self.is_note(uid, mid):
            with self.store.lock:
                u["ui"].append(mid)
        try:
            self.tg.call("answerCallbackQuery", callback_query_id=cq["id"])
        except Exception:
            pass
        self.handle_callback(uid, cq.get("data") or "", mid)
        new = set(u["ui"]) - before
        self.clean(uid, keep=new | {mid})
        self.store.save()

    def handle_callback(self, uid, data, mid):
        st = self.store
        d = self.drafts.get(uid)

        if data == "noop":
            return
        if data == "menu":
            self.drafts.pop(uid, None)
            self.show(uid, mid, self.main_menu(uid))
            return
        if data == "stats":
            if uid == self.admin:
                self.show(uid, mid, self.stats_screen())
            return
        if data == "new":
            if len(st.mine(uid)) >= self.limit(uid):
                self.show(uid, mid, self.main_menu(
                    uid, f"⚠️ Ko'pi bilan {self.limit(uid)} ta kuzatuv. Avval birini to'xtating.\n\n"))
                return
            self.new_draft(uid)
            self.show(uid, mid, self.city_menu("Qayerdan?", "from"))
            return
        if data.startswith(("w:", "ref:")):
            w = st.get(int(data.split(":")[1]), uid)
            if not w:
                self.show(uid, mid, self.main_menu(uid))
                return
            cur, err = self.refresh_watch(w)
            w["m"] = self.show(uid, mid, self.card(w, cur, err))
            return
        if data.startswith("stop:"):
            w = st.get(int(data[5:]), uid)
            note = ""
            if w:
                if w.get("m") and w["m"] != mid:
                    self.tg.delete(uid, [w["m"]])
                st.remove(w["i"])
                note = f"⏹ To'xtatildi: {watch_title(w)}\n\n"
            if self.is_note(uid, mid):
                mid = None  # bilet xabari o'z joyida qoladi, menyu alohida chiqadi
            self.show(uid, mid, self.main_menu(uid, note))
            return
        if data.startswith("rev:"):
            w = st.get(int(data[4:]), uid)
            if w:
                if len(st.mine(uid)) >= self.limit(uid):
                    self.show(uid, mid, self.main_menu(
                        uid, f"⚠️ Ko'pi bilan {self.limit(uid)} ta kuzatuv.\n\n"))
                    return
                d = self.new_draft(uid, w["t"], w["f"])
                d["step"] = "dates"
                self.show(uid, mid, self.calendar_menu(uid))
            return
        if data.startswith("edit:"):
            w = st.get(int(data[5:]), uid)
            if not w:
                self.show(uid, mid, self.main_menu(uid))
                return
            d = self.new_draft(uid, w["f"], w["t"])
            first = date.fromisoformat(min(w["ds"]))
            d.update(dates=list(w["ds"]), rdates=list(w.get("rd") or []), sel=list(w.get("tr") or []),
                     fl=json.loads(json.dumps(w.get("fl") or {})), edit=w["i"], step="dates",
                     ym=(first.year, first.month))
            self.show(uid, mid, self.calendar_menu(uid))
            return

        if d is None:  # eski xabardagi tugma
            self.show(uid, mid, self.main_menu(uid))
            return

        if data.startswith("from:"):
            d["f"] = data[5:]
            d["step"] = "to"
            self.show(uid, mid, self.city_menu(f"Qayerdan: <b>{CITY[d['f']]}</b>\nQayerga?",
                                               "to", exclude=d["f"]))
        elif data.startswith("to:"):
            d["t"] = data[3:]
            d["step"] = "dates"
            self.show(uid, mid, self.calendar_menu(uid))
        elif data.startswith("cal:"):
            y, m = d["ym"]
            m += int(data[4:])
            if m == 0:
                y, m = y - 1, 12
            elif m == 13:
                y, m = y + 1, 1
            td = today()
            if (td.year, td.month) <= (y, m) <= (td.year + 1, td.month):
                d["ym"] = (y, m)
            self.show(uid, mid, self.calendar_menu(uid))
        elif data == "rng":
            d["anchor"] = None
            d["rng"] = not d.get("rng")
            self.show(uid, mid, self.calendar_menu(uid))
        elif data.startswith("day:"):
            ds = data[4:]
            sel = d["rdates" if d["step"] == "rdates" else "dates"]
            if d.get("rng"):
                if not d.get("anchor"):
                    d["anchor"] = ds
                else:
                    a, b = sorted([date.fromisoformat(d["anchor"]), date.fromisoformat(ds)])
                    for i in range((b - a).days + 1):
                        x = (a + timedelta(days=i)).isoformat()
                        if x not in sel:
                            sel.append(x)
                    d["anchor"] = None
                    d["rng"] = False
            elif ds in sel:
                sel.remove(ds)
            else:
                sel.append(ds)
            sel.sort()
            if len(sel) > MAX_DAYS:
                del sel[MAX_DAYS:]
                d["warn"] = f"Bitta kuzatuvda ko'pi bilan {MAX_DAYS} kun — ortiqchasi olib tashlandi."
            self.show(uid, mid, self.calendar_menu(uid))
        elif data == "day_clear":
            d["rdates" if d["step"] == "rdates" else "dates"].clear()
            d["anchor"], d["rng"] = None, False
            self.show(uid, mid, self.calendar_menu(uid))
        elif data == "dates_ok":
            d["step"] = "trains"
            d["anchor"], d["rng"] = None, False
            self.tg.edit(uid, mid, "⏳ Poyezdlar qidirilmoqda...")
            self.load_trains(d)
            nums = {t["number"] for t in d["trains"]}
            d["sel"] = [x for x in d["sel"] if x in nums] if nums else d["sel"]
            self.show(uid, mid, self.trains_menu(uid))
        elif data == "ret":
            d["step"] = "rdates"
            d["anchor"], d["rng"] = None, False
            base = date.fromisoformat(min(d["rdates"] or d["dates"]))
            d["ym"] = (base.year, base.month)
            self.show(uid, mid, self.calendar_menu(uid))
        elif data == "rdates_ok":
            d["step"] = "trains"
            d["anchor"], d["rng"] = None, False
            self.show(uid, mid, self.trains_menu(uid))
        elif data == "ret_del":
            d["rdates"] = []
            self.show(uid, mid, self.trains_menu(uid))
        elif data.startswith("tr:"):
            num = data[3:]
            d["sel"].remove(num) if num in d["sel"] else d["sel"].append(num)
            self.show(uid, mid, self.trains_menu(uid))
        elif data == "tr_all":
            all_nums = [t["number"] for t in d["trains"]]
            d["sel"] = [] if len(d["sel"]) == len(all_nums) else all_nums
            self.show(uid, mid, self.trains_menu(uid))
        elif data == "flt":
            d["step"] = "filters"
            self.show(uid, mid, self.filter_menu(uid))
        elif data.startswith("fc:"):
            name = data[3:]
            ct = d["fl"].setdefault("ct", [])
            ct.remove(name) if name in ct else ct.append(name)
            self.show(uid, mid, self.filter_menu(uid))
        elif data == "fl_tm":
            codes = [x[0] for x in TIME_SLOTS]
            cur = d["fl"].get("tm") or ""
            d["fl"]["tm"] = codes[(codes.index(cur) + 1) % len(codes)] if cur in codes else ""
            self.show(uid, mid, self.filter_menu(uid))
        elif data == "fl_low":
            d["fl"]["low"] = 0 if d["fl"].get("low") else 1
            self.show(uid, mid, self.filter_menu(uid))
        elif data == "fl_lw":
            d["fl"]["nolw"] = 0 if d["fl"].get("nolw") else 1
            self.show(uid, mid, self.filter_menu(uid))
        elif data == "fl_mx":
            cur = d["fl"].get("mx") or 0
            i = PRICE_STEPS.index(cur) if cur in PRICE_STEPS else 0
            d["fl"]["mx"] = PRICE_STEPS[(i + 1) % len(PRICE_STEPS)]
            self.show(uid, mid, self.filter_menu(uid))
        elif data == "fl_mn":
            cur = d["fl"].get("mn") or 1
            i = MIN_SEATS_STEPS.index(cur) if cur in MIN_SEATS_STEPS else 0
            d["fl"]["mn"] = MIN_SEATS_STEPS[(i + 1) % len(MIN_SEATS_STEPS)]
            self.show(uid, mid, self.filter_menu(uid))
        elif data == "fl_reset":
            d["fl"] = {}
            self.show(uid, mid, self.filter_menu(uid))
        elif data == "flt_back":
            d["step"] = "trains"
            self.show(uid, mid, self.trains_menu(uid))
        elif data == "go":
            self.start_watch(uid, mid)
        elif data == "back":
            step = d["step"]
            d["anchor"], d["rng"] = None, False
            if step == "from" or (step == "dates" and d.get("edit")):
                self.drafts.pop(uid, None)
                w = st.get(d.get("edit"), uid) if d.get("edit") else None
                if w:
                    cur, err = self.refresh_watch(w)
                    w["m"] = self.show(uid, mid, self.card(w, cur, err))
                else:
                    self.show(uid, mid, self.main_menu(uid))
            elif step == "to":
                d["step"] = "from"
                self.show(uid, mid, self.city_menu("Qayerdan?", "from"))
            elif step == "dates":
                d["step"] = "to"
                self.show(uid, mid, self.city_menu(f"Qayerdan: <b>{CITY[d['f']]}</b>\nQayerga?",
                                                   "to", exclude=d["f"]))
            elif step == "trains":
                d["step"] = "dates"
                self.show(uid, mid, self.calendar_menu(uid))
            elif step == "rdates":
                d["step"] = "trains"
                self.show(uid, mid, self.trains_menu(uid))

    def start_watch(self, uid, mid):
        st = self.store
        d = self.drafts.pop(uid)
        fl = {k: v for k, v in d["fl"].items() if v}
        tr = d["sel"] if d["sel"] and len(d["sel"]) < len(d["trains"]) else []
        fields = {"f": d["f"], "t": d["t"], "ds": sorted(d["dates"]), "rd": sorted(d["rdates"]),
                  "tr": tr, "fl": fl}
        w = st.get(d.get("edit"), uid) if d.get("edit") else None
        if w:
            w.update(fields)
            head = "✏️ Kuzatuv o'zgartirildi.\n\n"
        else:
            if len(st.mine(uid)) >= self.limit(uid):
                self.show(uid, mid, self.main_menu(
                    uid, f"⚠️ Ko'pi bilan {self.limit(uid)} ta kuzatuv.\n\n"))
                return
            w = st.add(dict(fields, u=uid, s={}, lw=[], b=0))
            head = "✅ Kuzatuv boshlandi. Joy paydo bo'lishi bilan xabar beraman.\n\n"
        cur, err = self.refresh_watch(w)
        self.save_watch(w, cur)
        w["m"] = self.show(uid, mid, self.card(w, cur, err, head))

    # ------------------------------------------------ matnli buyruqlar
    def on_message(self, uid, m):
        text = (m.get("text") or "").strip()
        self.tg.delete(uid, [m["message_id"]])
        self.clean(uid)
        self.drafts.pop(uid, None)
        if text.startswith("/stats") and uid == self.admin:
            self.send_ui(uid, *self.stats_screen())
        elif text.startswith("/check") or text.startswith("/list"):
            mine = self.store.mine(uid)
            for w in mine:
                cur, err = self.refresh_watch(w)
                w["m"] = self.send_ui(uid, *self.card(w, cur, err))
            if not mine:
                self.send_ui(uid, *self.main_menu(uid))
        else:
            self.send_ui(uid, *self.main_menu(uid))
        self.store.save()

    def spam(self, uid):
        now = time.time()
        q = [t for t in self.hits.get(uid, []) if now - t < 60]
        q.append(now)
        self.hits[uid] = q
        return len(q) > 40

    # ------------------------------------------------ fon tekshiruvi
    def check_all(self):
        st = self.store
        for w in st.prune():
            if w.get("m"):
                self.tg.delete(w["u"], [w["m"]])
        with st.lock:
            watches = [w for w in st.watches if not st.user(w["u"]).get("blk")]
        # bir xil yo'nalish+sana uchun bitta so'rov — hamma foydalanuvchiga umumiy
        queries = []
        for w in watches:
            for f, t, ds in ((w["f"], w["t"], w["ds"]), (w["t"], w["f"], w.get("rd") or [])):
                for dd in ds:
                    if (f, t, dd) not in queries:
                        queries.append((f, t, dd))
        t0 = time.time()
        results = {}
        for q in queries:
            try:
                results[q] = self.rail.trains(*q)
            except Blocked:
                raise
            except Exception as e:
                log("so'rov xato:", q, e)
                results[q] = None
            time.sleep(random.uniform(0.4, 1.2))
        self.last_cycle = (len(queries), time.time() - t0)
        st.bump("rq", len(queries))

        def fetch(f, t, dd):
            r = results.get((f, t, dd))
            if r is None:
                raise RuntimeError("so'rov bajarilmadi")
            return r

        changed = False
        for w in watches:
            try:
                cur = self.watch_offers(w, fetch)
            except Exception:
                continue
            with st.lock:
                if not st.get(w["i"]):
                    continue
                changed |= self.process(w, cur)
        if changed:
            st.save()

    def process(self, w, cur):
        """Bitta kuzatuv uchun yangi holatni solishtiradi va kerak bo'lsa xabar yuboradi."""
        uid = w["u"]
        old = w.get("s") or {}
        new_state = {k: o["n"] for k, o in cur.items()}
        fresh = [o for k, o in cur.items() if o["n"] > old.get(k, 0)]
        base = w.get("b")
        changed = False
        if base:
            fresh = []
            w["b"] = 0
            changed = True
        paired = bool(w.get("rd"))
        fw = [o for o in cur.values() if o["leg"] == "F"]
        rw = [o for o in cur.values() if o["leg"] == "R"]
        ready = bool(fw) and (bool(rw) or not paired)

        lw = set(w.get("lw") or [])
        lows = []
        for k, o in cur.items():
            if o["n"] > LOW_N:
                lw.discard(k)
            elif not base and k not in lw and old.get(k, 0) > LOW_N:
                lw.add(k)
                lows.append(o)
        lw &= set(cur)
        if sorted(lw) != (w.get("lw") or []):
            w["lw"] = sorted(lw)
            changed = True
        if (w.get("fl") or {}).get("nolw") or not ready:
            lows = []

        if new_state != old:
            w["s"] = new_state
            changed = True
            if w.get("m"):
                try:
                    self.tg.edit(uid, w["m"], *self.card(w, cur))
                except Exception as e:
                    log("kartani yangilab bo'lmadi:", e)

        stop_kb = [[btn("⏹ Kuzatuvni to'xtatish", f"stop:{w['i']}")]]
        if fresh and ready:
            log("YANGI JOY:", uid, watch_title(w))
            if paired:
                ff = [o for o in fresh if o["leg"] == "F"] + [o for o in fw if o not in fresh]
                rr = [o for o in fresh if o["leg"] == "R"] + [o for o in rw if o not in fresh]
                text = ("🎉 <b>Ikkala yo'nalishda ham joy bor!</b>\n\n"
                        f"<b>Yo'nalish:</b> {route_name(w['f'], w['t'])} ⇄\n\n"
                        "➡️ <b>Borish</b>\n" + "\n\n".join(offer_text(o) for o in ff[:3])
                        + "\n\n⬅️ <b>Qaytish</b>\n" + "\n\n".join(offer_text(o) for o in rr[:3]))
                kb = buy_buttons(ff, 2) + buy_buttons(rr, 2)
            else:
                text = ("🎉 <b>Yangi bilet ochildi!</b>\n\n"
                        f"<b>Yo'nalish:</b> {route_name(w['f'], w['t'])}\n\n"
                        + "\n\n".join(offer_text(o) for o in fresh[:6]))
                kb = buy_buttons(fresh)
            if self.send_note(uid, text, kb + stop_kb):
                st = self.store
                st.bump("nt")
                st.user(uid)["nt"] = st.user(uid).get("nt", 0) + 1
            changed = True
        elif lows:
            log("JOY KAM:", uid, watch_title(w))
            text = ("⏳ <b>Joy kam qoldi!</b>\n\n"
                    f"<b>Yo'nalish:</b> {route_name(w['f'], w['t'])}\n\n"
                    + "\n\n".join(offer_text(o) for o in lows[:6]))
            if self.send_note(uid, text, buy_buttons(lows) + stop_kb):
                self.store.bump("lw")
            changed = True
        return changed

    def checker_loop(self, stop):
        while not stop.is_set():
            delay = random.choice(CHECK_INTERVALS) + random.uniform(-1, 1)
            try:
                self.check_all()
                if self.backoff and self.block_mid:
                    try:
                        self.tg.edit(self.admin, self.block_mid,
                                     "✅ Sayt yana javob beryapti, kuzatish davom etmoqda.")
                    except Exception:
                        pass
                    self.block_mid = None
                self.backoff = 0
            except Blocked:
                self.backoff = min(max(self.backoff * 2, 300), 3600)
                self.store.bump("bl")
                log(f"429: {self.backoff} soniya kutaman")
                msg = (f"⚠️ Sayt so'rovlarni vaqtincha blokladi. "
                       f"{self.backoff // 60} daqiqa kutib, qayta urinaman.")
                try:
                    if self.block_mid:
                        self.tg.edit(self.admin, self.block_mid, msg)
                    else:
                        self.block_mid = self.send_ui(self.admin, msg)
                    self.store.save()
                except Exception:
                    pass
                delay = self.backoff
            except Exception as e:
                log("check_all xato:", repr(e))
            # uzoq kutishda ham (sayt bloklaganda) yurak urishi to'xtamasin
            end = time.time() + max(5, delay)
            while not stop.is_set() and time.time() < end:
                self.heartbeat()
                stop.wait(min(60, max(0, end - time.time())))

    def heartbeat(self):
        """Tekshiruv ham, Telegram tsikli ham ishlayotgan bo'lsa — "tirikman" signali."""
        if not HC_URL or time.time() - self.hc_last < HC_EVERY:
            return
        if time.time() - self.tg_alive > 180:
            log("yurak urishi: Telegram tsikli 3 daqiqadan beri jim — signal yuborilmadi")
            return
        self.hc_last = time.time()
        try:
            requests.get(HC_URL, timeout=10)
        except requests.RequestException as e:
            log("yurak urishi yuborilmadi:", type(e).__name__)


# ================================================================ Google Cloud xarajatlari
class SendFailed(Exception):
    pass


class Billing:
    """Byudjet ogohlantirishlarini Pub/Sub'dan o'qib, faqat adminga yuboradi.

    Google bu obunaga kuniga bir necha marta joriy xarajatni yuboradi; xabar
    faqat yangi chegara (1%, 50%, 100% ...) birinchi marta oshganda chiqadi.
    """
    META = "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token"

    def __init__(self, sub, tg, admin):
        self.sub, self.tg, self.admin = sub, tg, admin
        self.file = os.path.join(os.path.dirname(STATE_FILE) or ".", "billing.json")
        self.tok, self.tok_exp = "", 0
        try:
            with open(self.file) as f:
                self.seen = json.load(f)
        except (OSError, ValueError):
            self.seen = {}

    def _token(self):
        if time.time() > self.tok_exp - 60:
            r = requests.get(self.META, headers={"Metadata-Flavor": "Google"}, timeout=10)
            r.raise_for_status()
            j = r.json()
            self.tok, self.tok_exp = j["access_token"], time.time() + j["expires_in"]
        return {"Authorization": "Bearer " + self.tok}

    def _api(self, action, body):
        r = requests.post(f"https://pubsub.googleapis.com/v1/{self.sub}:{action}",
                          json=body, headers=self._token(), timeout=70)
        r.raise_for_status()
        return r.json()

    def text(self, d, key, what):
        cur = d.get("currencyCode", "USD")
        cost, budget = float(d.get("costAmount", 0)), float(d.get("budgetAmount", 0))
        name = html.escape(d.get("budgetDisplayName", "byudjet"))
        if what == "f":
            head = (f"📈 <b>Google Cloud: oy oxirigacha xarajat {budget:.2f} {cur} dan "
                    f"oshishi kutilmoqda</b>")
        else:
            pct = float(d["alertThresholdExceeded"]) * 100
            head = f"💳 <b>Google Cloud: xarajat chiqdi ({pct:g}% chegarasi oshdi)</b>"
        return (f"{head}\nByudjet: {name}\n"
                f"Shu oy sarflangan: <b>{cost:.2f} {cur}</b> / {budget:.2f} {cur}\n"
                f"Davr boshi: {html.escape(str(d.get('costIntervalStart', ''))[:10])}\n\n"
                f"Tekshiring: https://console.cloud.google.com/billing")

    def handle(self, msg):
        """Xabarni ko'rib chiqadi. Telegram'ga yuborib bo'lmasa, SendFailed (ack qilinmaydi)."""
        try:
            d = json.loads(base64.b64decode(msg.get("data", "")) or b"{}")
        except ValueError as e:
            log("billing xabarini o'qib bo'lmadi:", repr(e))
            return
        attrs = msg.get("attributes") or {}
        key = f"{attrs.get('budgetId', '?')}|{d.get('costIntervalStart', '')}"
        seen = self.seen.get(key, {"a": 0, "f": 0})
        for kind, field in (("a", "alertThresholdExceeded"), ("f", "forecastThresholdExceeded")):
            val = d.get(field)
            if not val or float(val) <= seen[kind]:
                continue
            try:
                self.tg.send(self.admin, self.text(d, key, kind))  # o'chirilmaydi
            except Exception as e:
                raise SendFailed(e)
            seen[kind] = float(val)
            self.seen[key] = seen
            log("billing xabari adminga yuborildi:", key, kind, val)
            self._save()

    def _save(self):
        if len(self.seen) > 50:  # eski oylarni unutamiz
            self.seen = dict(list(self.seen.items())[-24:])
        tmp = self.file + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(self.seen, fh)
        os.replace(tmp, self.file)

    def loop(self, stop):
        log("billing: kuzatilmoqda", self.sub.rsplit("/", 1)[-1])
        wait = 60
        while not stop.is_set():
            try:
                res = self._api("pull", {"maxMessages": 20})
                acks = []
                for rm in res.get("receivedMessages", []):
                    try:
                        self.handle(rm["message"])
                    except SendFailed as e:
                        log("billing: Telegram'ga yuborilmadi, keyin qayta urinaman:", e)
                        continue  # ack qilmaymiz — Pub/Sub qayta beradi
                    acks.append(rm["ackId"])
                if acks:
                    self._api("acknowledge", {"ackIds": acks})
                wait = 60
            except Exception as e:
                log("billing xato:", repr(e)[:200])
                wait = min(wait * 2, 1800)
            stop.wait(wait)


# ================================================================ asosiy
def main():
    if not TG_TOKEN:
        sys.exit("TG_TOKEN berilmagan")
    if not TG_CHAT_ID:
        sys.exit("TG_CHAT_ID (admin ID) berilmagan")
    tg, rail = TG(TG_TOKEN), Rail()
    me = tg.call("getMe")
    log("bot:", "@" + me["username"])
    cmds = [{"command": "start", "description": "Asosiy menyu"},
            {"command": "check", "description": "Kuzatuvlarimni hozir tekshirish"}]
    tg.call("setMyCommands", commands=cmds)
    admin = int(TG_CHAT_ID)
    try:  # adminning o'zida /stats ham ko'rinadi
        tg.call("setMyCommands", commands=cmds + [{"command": "stats", "description": "Statistika"}],
                scope={"type": "chat", "chat_id": admin})
    except Exception as e:
        log("admin buyruqlari:", e)

    store = Store(admin)
    bot = Bot(tg, rail, store, admin)

    try:
        t0 = time.time()
        rail.trains("2900000", "2900750", today())
        log("start:", f"sayt javob beryapti ({time.time() - t0:.1f} s)")
    except Exception as e:
        log("start: saytga ulanib bo'lmadi:", e)
        bot.send_ui(admin, f"⚠️ Bot qayta ishga tushdi, lekin saytga ulanib bo'lmadi: "
                           f"{html.escape(str(e))}\nKuzatuvlar ({len(store.watches)} ta) davom etadi.")
    store.save()

    stop = threading.Event()
    threading.Thread(target=bot.checker_loop, args=(stop,), daemon=True).start()
    if BILLING_SUB:
        threading.Thread(target=Billing(BILLING_SUB, tg, admin).loop, args=(stop,), daemon=True).start()

    started = time.time()
    while True:
        if MAX_RUNTIME and time.time() - started > MAX_RUNTIME:
            log("MAX_RUNTIME tugadi, chiqyapman")
            stop.set()
            store.save()
            return
        bot.tg_alive = time.time()
        try:
            for upd in tg.updates(25):
                cq = upd.get("callback_query")
                m = upd.get("message")
                chat = ((cq or {}).get("message") or m or {}).get("chat") or {}
                if chat.get("type") != "private":
                    continue  # guruhlarda ishlamaydi
                uid = chat["id"]
                frm = (cq or m or {}).get("from") or {}
                if bot.spam(uid):
                    continue
                try:
                    with store.lock:
                        u = store.user(uid)
                        u["name"] = " ".join(x for x in (frm.get("first_name"), frm.get("last_name")) if x)
                        u["un"] = frm.get("username") or ""
                        u["last"] = iso_now()
                        u.pop("blk", None)
                        if cq and cq.get("message"):
                            bot.on_callback(uid, cq)
                        elif m and m.get("text"):
                            bot.on_message(uid, m)
                except Exception as e:
                    log("ishlov xato:", uid, repr(e))
                    try:
                        bot.send_ui(uid, "⚠️ Xatolik yuz berdi. /start ni bosib qayta urinib ko'ring.")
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
