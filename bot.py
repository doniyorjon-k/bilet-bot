"""
eticket.uzrailpass.uz uchun bilet kuzatuvchi Telegram bot (hamma uchun ochiq).

Hamma narsa tugmalar orqali: shahar -> shahar -> sana(lar) yoki oraliq ->
poyezdlar -> (qaytish sanalari) -> filtrlar -> kuzatuvni boshlash.
Yangi joy paydo bo'lsa yoki ko'paysa, joy kam qolsa — darhol xabar yuboradi.

Muhit o'zgaruvchilari:
  TG_TOKEN        - @BotFather bergan token (majburiy)
  TG_CHAT_ID      - admin Telegram ID: /stats va statistika faqat unga
  OLD_TG_TOKEN    - (ixtiyoriy) eski botning tokeni, bot yangi username'ga ko'chganda:
                    eski bot yozganlarga yangi manzilni ko'rsatadi, yangi botda hali /start
                    bosmaganlarga joy xabarlari eski bot orqali boradi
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
import itertools
import os
import queue
import random
import re
import sys
import urllib.parse
import threading
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import time
from concurrent.futures import Future, TimeoutError as FutureTimeout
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
# Silk Avia aeroportlari: (nom, IATA kodi). Kod harflardan iborat — shundan transport turi aniqlanadi.
AIR_SITE = "https://pss.silk-avia.com"
AIRPORTS = [
    ("Toshkent", "TAS"), ("Samarqand", "SKD"), ("Buxoro", "BHK"), ("Termiz", "TMJ"),
    ("Qarshi", "KSQ"), ("Navoiy", "NVI"), ("Andijon", "AZN"), ("Farg'ona", "FEG"),
    ("Namangan", "NMA"), ("Qo'qon", "OQN"), ("Shahrisabz", "RBZ"), ("Sariosiyo", "IYO"),
    ("Zomin", "OMN"),
]
# avtoticket.uz: viloyat -> tuman/shahar (bekat), saytdagidek. Qidiruv bekat kodi bilan bo'ladi
# (avtoticket.uz/trips/<qayerdan>/<qayerga>/<sana>). Botda bekat kodi: "b" + sayt kodi.
# (viloyat kodi, nomi, ruscha, [(bekat kodi, nomi, ruscha)]) — birinchi bekat viloyat markazi.
BUS_SITE = "https://avtoticket.uz"
BUS_REGIONS = [
    (1726, "Toshkent shahri", "Город Ташкент", [(1726, "Toshkent", "Ташкент")]),
    (1727, "Toshkent viloyati", "Ташкентская область", [(1727407, "Angren", "Ангрен"), (1727419, "Chirchiq", "Чирчик")]),
    (1718, "Samarqand viloyati", "Самаркандская область", [(1718, "Samarqand", "Самарканд"), (1718206, "Bulung'ur", "Булунгур"), (1718224502, "Chelak", "Челак"), (1718203555, "Dahbed", "Дахбед"), (1718212, "Ishtixon", "Иштыхан"), (1718235817, "Jom", "Джам"), (1718209, "Jomboy", "Джамбай"), (1718216810, "Jo'sh", "Джуш"), (1718227501, "Juma", "Джума"), (1706204820, "Jumabozor", "Джумабазар"), (1712251550, "Kadan", "Кадан"), (1718215, "Kattaqo'rg'on", "Каттакурган"), (1718203551, "Loish", "Лаиш"), (1718218554, "Mirbozor", "Мирбазар"), (1718212555, "Mitan", "Митан"), (1718224, "Payariq", "Пайарык"), (1718216551, "Qo'shrobod", "Кушрабад"), (111, "Sariko'l", "Сарыкуль"), (1718238551, "Toyloq", "Тайлок"), (1718236, "Urgut", "Ургут"), (1718216814, "Zarmitan", "Зармитан"), (1718230551, "Ziyovuddin", "Зиадин")]),
    (1706, "Buxoro viloyati", "Бухарская область", [(1706, "Buxoro", "Бухара"), (1706242505, "Gazli", "Газли"), (1706215, "G'ijduvon", "Гиждуван"), (1706246551, "Jondor", "Жондор"), (1706230, "Qorako'l", "Каракуль"), (1706212501, "Vobkent", "Вабкент")]),
    (1712, "Navoiy viloyati", "Навоийская область", [(1712, "Navoiy", "Навои"), (1712238890, "Chuya", "Чуя"), (1712211, "Kanimex", "Канимех"), (1722214586, "Navbaxor", "Навбахор"), (1712238, "Nurota", "Нурата"), (1712216501, "Qiziltepa", "Кызылтепа"), (1712248, "Uchquduq", "Учкудук"), (1712251, "Xatirchi", "Хатирчи"), (1718203816, "Zarafshon", "Зарафшан")]),
    (1710, "Qashqadaryo viloyati", "Кашкадарьинская область", [(1710224, "Qarshi", "Карши"), (1710220866, "Chim", "Чим"), (1710242501, "Chiroqchi", "Чиракчи"), (1710207501, "G'uzor", "Гузар"), (1710245, "Shaxrisabz", "Шахрисабз"), (1710240551, "Yettitom", "Еттитом")]),
    (1722, "Surxondaryo viloyati", "Сурхандарьинская область", [(1722401, "Termiz", "Термез"), (1722202551, "Angor", "Ангор"), (1733212827, "Darband", "Дербент"), (1710212, "Dehqonobod", "Дехканабад"), (1722210, "Denov", "Денау"), (1722212, "Jarqo'rg'on", "Джаркурган"), (1714212855, "Qumqorg'on", "Кумкурган"), (1710232579, "Sariosiyo", "Сариасия"), (1722223, "Sherobod", "Шерабад"), (1722226872, "Sho'rchi", "Шурчи"), (1722221, "Uzun", "Узун")]),
    (1708, "Jizzax viloyati", "Джизакская область", [(1708, "Jizzax", "Джизак"), (1708218503, "Dashtobod", "Даштабад"), (1708209, "G'allaorol", "Галлаарал"), (1708218, "Zomin", "Заамин")]),
    (1724, "Sirdaryo viloyati", "Сырдарьинская область", [(1724226822, "Guliston", "Гулистан"), (1714219811, "Sirdaryo", "Сырдарья"), (1708237840, "Xovos", "Ховос"), (1722214592, "Yangiyer", "Янгиер")]),
    (1733, "Xorazm viloyati", "Хорезмская область", [(1733217, "Urganch", "Ургенч"), (1733204551, "Bog‘ot", "Багат"), (1733208, "Gurlan", "Гурлан"), (1733220, "Hazorasp", "Хазарасп"), (1733230551, "Shovot (chegara-serhet)", "Шават (граница)"), (1733226, "Xiva", "Хива"), (1733223, "Xonqa", "Ханка"), (1712234878, "Yangiariq", "Янгиарык"), (1733236, "Yangibozor", "Янгибазар")]),
    (1735, "Qoraqalpog'iston Respublikasi", "Республика Каракалпакстан", [(1735225, "Nukus", "Нукус"), (1735236811, "Amudaryo", "Амударья"), (1735207501, "Beruniy", "Беруни"), (1735233, "To'rtko'l", "Турткуль")]),
]
BUS_STATIONS = {f"b{c}": (uz, ru, rc) for rc, _, _, st in BUS_REGIONS for c, uz, ru in st}
# birinchi versiyadagi viloyat kodlari (eski kuzatuvlar nomi ko'rinsin)
BUS_OLD = {"b1727": ("Toshkent vil.", "Ташкентская обл."), "b1710": ("Qashqadaryo", "Кашкадарья"),
           "b1722": ("Surxondaryo", "Сурхандарья"), "b1724": ("Sirdaryo", "Сырдарья"),
           "b1733": ("Xorazm", "Хорезм"), "b1735": ("Qoraqalpog'iston", "Каракалпакстан")}
BUS_TTL = max(3, int(os.environ.get("BUS_TTL", "5")))  # bir yo'nalish+sana ko'pi bilan shuncha soniyada bir marta
BUS_PAUSE = 1.0      # avtobus tsikllari orasidagi tanaffus (sahifaning o'zi ~6-8 s oladi)
BUS_GAP = 1.5        # sahifa yuklashlar orasidagi eng kam pauza (sayt uchun)
BUS_KEEP = 1800      # javobdan vaqtincha tushib qolgan reysni shuncha soniya eslab turamiz
BUS_IDLE = 600       # avtobus so'rovi bo'lmasa, brauzer shuncha soniyadan keyin yopiladi
BUS_PRICE_STEPS = [0, 80000, 100000, 150000, 200000, 300000]
CITY = {code: name for name, code in CITIES + AIRPORTS}
CITY.update({c: v[0] for c, v in BUS_OLD.items()})
CITY.update({c: v[0] for c, v in BUS_STATIONS.items()})
AIR_TTL = 120        # bir xil reys qidiruvi 2 daqiqada ko'pi bilan bir marta
AIR_MANY = 9         # sayt joy sonini aytmasa ("joy bor") — shu son deb olamiz
AIR_PRICE_STEPS = [0, 400000, 600000, 800000, 1000000, 1500000]


def is_air(code):
    return bool(code) and str(code).isalpha()


TRANSPORT_ICON = {"rail": "🚆", "air": "✈️", "bus": "🚌"}


def is_bus(code):
    return bool(code) and str(code)[:1] == "b" and str(code)[1:].isdigit()


def kind(code):
    """Shahar kodidan transport turi: 'air' (aeroport, TAS), 'bus' (b1726), 'rail' (temir yo'l, 2900000)."""
    return "air" if is_air(code) else "bus" if is_bus(code) else "rail"


def tp_icon(code):
    return TRANSPORT_ICON[kind(code)]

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
FREE_WATCHES = 1     # bepul tarif: kuzatuvlar soni
FREE_DAYS = 2        # bepul tarif: bitta kuzatuvdagi sanalar (har yo'nalish uchun)
PREM_WATCHES = 10    # 💎 Premium
PREM_DAYS = 10
ADMIN_WATCHES = 12
USER_WATCHES = FREE_WATCHES  # eski nom
MAX_DAYS = PREM_DAYS         # eng ko'p sana (Premium)
# Premium tariflari (Telegram Stars, "XTR"): kalit -> (kun, yulduz)
PLANS = {"p1": (1, int(os.environ.get("PREM_1", "10"))), "p7": (7, int(os.environ.get("PREM_7", "50"))),
         "p30": (30, int(os.environ.get("PREM_30", "150")))}
FRIEND_PLANS = {"p1": 1, "p7": 3, "p30": 5}  # tarif -> nechta taklif qilingan do'st
GIFT_DAYS = 30       # Premium chiqqanda mavjud foydalanuvchilarga sovg'a
LOW_N = 3            # shundan kam joy qolsa — "joy kam qoldi" xabari
# jo'nash vaqti filtri: (kod, nom, soatdan, soatgacha)
TIME_SLOTS = [("", "Farqi yo'q", 0, 24), ("m", "Ertalab 05–12", 5, 12),
              ("d", "Kunduzi 12–18", 12, 18), ("e", "Kechqurun 18–24", 18, 24),
              ("n", "Tunda 00–05", 0, 5)]

TG_TOKEN = "".join(os.environ.get("TG_TOKEN", "").split())
TG_CHAT_ID = "".join(os.environ.get("TG_CHAT_ID", "").split())
OLD_TG_TOKEN = "".join(os.environ.get("OLD_TG_TOKEN", "").split())
# 📊 Admin mini app: bot faqat 127.0.0.1 da tinglaydi, tashqaridan HTTPS (Caddy) orqali.
# WEBAPP_URL — to'liq ommaviy manzil (https://.../<maxfiy yo'l>/), WEBAPP_PATH — o'sha maxfiy yo'l.
WEBAPP_URL = os.environ.get("WEBAPP_URL", "").strip()
WEBAPP_PATH = os.environ.get("WEBAPP_PATH", "").strip().strip("/")
WEBAPP_PORT = int(os.environ.get("WEBAPP_PORT", "8090"))
WEBAPP_TTL = 6 * 3600  # Telegram imzosi (initData) shuncha soniyadan eski bo'lsa — rad
CHECK_INTERVALS = [max(5, int(x)) for x in
                   os.environ.get("CHECK_INTERVAL", "10,15,20").split(",") if x.strip()]
MAX_RUNTIME = int(os.environ.get("MAX_RUNTIME", "0"))
BILLING_SUB = os.environ.get("BILLING_SUB", "").strip()
HC_URL = os.environ.get("HC_URL", "").strip()
HC_EVERY = 240        # yurak urishi oralig'i, soniya


def log(*a):
    print(datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def money(x, lg="uz"):
    return f"{int(x):,}".replace(",", " ") + (" сум" if lg == "ru" else " so'm") if x else "?"


def now_str():
    return (datetime.utcnow() + timedelta(hours=5)).strftime("%d.%m.%Y %H:%M:%S")


def today():
    return (datetime.utcnow() + timedelta(hours=5)).date()  # Toshkent vaqti


# ================================================================ sayt API
class Blocked(RuntimeError):
    """Sayt 429 qaytardi."""


class RailLocked(RuntimeError):
    """Temir yo'l sayti avtomatik so'rovlarni himoya bilan cheklagan (RISK_FLOW_REQUIRED).
    Bu himoyani chetlab o'tmaymiz: poyezd tekshiruvi pauzada, vaqti-vaqti bilan bitta so'rov bilan
    sayt yana ochilganini tekshiramiz."""


# Google Apps Script'dan email javoblarini qabul qilish kaliti (kamida 32 belgi; bo'lmasa o'chiq).
MAILHOOK_KEY = os.environ.get("MAILHOOK_KEY", "").strip()
# Manba (avtobus/samolyot/poyezd sayti) shuncha soniya umuman javob bermasa — adminga ogohlantirish
HEALTH_WAIT = int(os.environ.get("HEALTH_WAIT", "900"))
SRC_NAMES = {"rail": "🚆 Poyezd (eticket.uzrailpass.uz)", "air": "✈️ Samolyot (Silk Avia)",
             "bus": "🚌 Avtobus (avtoticket.uz)"}
RAIL_LOCK_WAIT = int(os.environ.get("RAIL_LOCK_WAIT", "300"))  # himoya bo'lsa, qayta tekshirish oralig'i


def risk_flow(r):
    """403 javobi saytning bot himoyasimi (RISK_FLOW_REQUIRED)."""
    try:
        return "RISK_FLOW" in str(((r.json() or {}).get("parameters") or {}).get("riskCode") or "")
    except ValueError:
        return False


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
        self.locked_at = 0   # sayt himoyasi qachondan beri (0 — yo'q)
        self.retry_at = 0    # keyingi sinov so'rovi vaqti
        self.lock_why = ""   # "risk" — bot himoyasi, "net" — serverdan saytga ulanib bo'lmayapti

    def locked(self):
        """Hozir so'rov yuborilmaydimi (himoya bor va sinov vaqti kelmagan)."""
        return bool(self.locked_at) and time.time() < self.retry_at

    def _lock(self, why):
        now = time.time()
        self.locked_at = self.locked_at or now
        self.retry_at = now + RAIL_LOCK_WAIT
        self.lock_why = why

    def _token(self):
        self.s.get(SITE + "/api/v1/csrf-token", timeout=(10, 20))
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
                                   headers={"X-XSRF-TOKEN": tok}, timeout=(10, 30))
            except requests.ConnectionError as e:
                if attempt == 2 or isinstance(e, requests.ConnectTimeout):  # ulanib bo'lmasa — qayta urinmaymiz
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
            if self.locked():
                raise RailLocked("poyezd sayti avtomatik so'rovlarni cheklagan")
            for attempt in range(2):
                try:
                    tok = self.s.cookies.get("XSRF-TOKEN") or self._token()
                    self.calls += 1
                    r = self._post(body, tok)
                except requests.ConnectionError:
                    # ulanishning o'zi bo'lmayapti (sayt server manzilini to'sgan bo'lishi mumkin):
                    # har tsiklda urinmaymiz — himoyadagi kabi pauza va vaqti-vaqti bilan bitta sinov
                    self._lock("net")
                    raise RailLocked("poyezd saytiga serverdan ulanib bo'lmadi")
                if r.status_code == 403 and risk_flow(r):  # bot himoyasi: qayta urinmaymiz
                    self._lock("risk")
                    raise RailLocked("poyezd sayti avtomatik so'rovlarni cheklagan")
                if r.status_code == 403 and attempt == 0:
                    self.s.cookies.clear()
                    continue
                if r.status_code == 429:
                    raise Blocked("sayt vaqtincha blokladi (429)")
                if r.status_code == 204:
                    self.locked_at = 0
                    return []
                r.raise_for_status()
                self.locked_at = 0
                data = r.json().get("data") or {}
                fwd = (data.get("directions") or {}).get("forward") or {}
                return fwd.get("trains") or []
        return []


class Air:
    """Silk Avia (Hitit Crane) qidiruv sahifasi. Natija Rail.trains() bilan bir xil ko'rinishda:
    har bir reys — "poyezd", har bir tarif (Oddiy, Oson...) — "vagon"."""

    def __init__(self):
        self.s = None
        self.ids = ("", "", "")   # (forma manzili, _sid, _cid)
        self.lock = threading.Lock()
        self.cache = {}
        self.fail = {}            # xato bergan so'rov qayta yuborilmaydigan vaqt
        self.calls = 0

    def _session(self):
        s = requests.Session()
        s.headers.update({
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/131.0 Safari/537.36",
            "Accept-Language": "uz,ru;q=0.8",
        })
        r = s.get(AIR_SITE + "/ibe/search?lang=uz", timeout=20)
        r.raise_for_status()
        act = re.search(r'id="availabilityForm"[^>]*action="([^"]+)"', r.text)
        sid = re.search(r'name="_sid"[^>]*value="([^"]+)"', r.text)
        cid = re.search(r'name="_cid"[^>]*value="([^"]+)"', r.text)
        if not (act and sid and cid):
            raise RuntimeError("Silk Avia: qidiruv formasi topilmadi")
        self.s, self.ids = s, (html.unescape(act.group(1)), sid.group(1), cid.group(1))

    def trains(self, dep, arv, day, max_age=6):
        key = (dep, arv, str(day))
        ttl = max(max_age, AIR_TTL)
        hit = self.cache.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
        if self.fail.get(key, 0) > time.time():
            raise RuntimeError("Silk Avia hozir javob bermadi")
        try:
            res = self._flights(dep, arv, day)
        except Exception:
            self.fail[key] = time.time() + 60
            raise
        self.cache[key] = (time.time(), res)
        if len(self.cache) > 300:
            self.cache = {k: v for k, v in self.cache.items() if time.time() - v[0] < AIR_TTL}
        return res

    def _flights(self, dep, arv, day):
        if isinstance(day, str):
            day = date.fromisoformat(day)
        with self.lock:
            for attempt in range(2):
                if self.s is None or attempt:
                    self._session()
                act, sid, cid = self.ids
                p = {"_sid": sid, "_cid": cid, "tripType": "ONE_WAY",
                     "flightRequestList[0].depPort": dep, "flightRequestList[0].arrPort": arv,
                     "flightRequestList[0].date": day.strftime("%d %b %Y")}
                for i, (pt, q) in enumerate((("ADLT", 1), ("CHLD", 0), ("INFT", 0))):
                    p[f"passengerQuantities[{i}].passengerType"] = pt
                    p[f"passengerQuantities[{i}].quantity"] = q
                self.calls += 1
                try:
                    r = self.s.get(AIR_SITE + act, params=p, timeout=30,
                                   headers={"Referer": AIR_SITE + "/ibe/search?lang=uz"})
                except requests.RequestException:
                    if attempt:
                        raise
                    continue
                if r.status_code == 429:
                    raise RuntimeError("Silk Avia so'rovlarni vaqtincha chekladi (429)")
                if r.ok and "availability-flight-table" in r.text:
                    return parse_air(r.text)
                # sessiya eskirgan bo'lsa, sayt qidiruv sahifasiga qaytaradi — yangisini ochamiz
        raise RuntimeError("Silk Avia: natija sahifasi kelmadi")


def _plain(x):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", x))).strip()


def _tash(ms):
    """Saytdagi vaqt belgisi (UTC, ms) -> Toshkent vaqti 'YYYY-MM-DD HH:MM'."""
    return (datetime.utcfromtimestamp(int(ms) / 1000) + timedelta(hours=5)).strftime("%Y-%m-%d %H:%M")


def parse_air(page):
    out = []
    for b in page.split('<div class="js-journey"')[1:]:
        dep, arv = re.search(r'data-dep-date="(\d+)"', b), re.search(r'data-arr-date="(\d+)"', b)
        nos = []
        for n in re.findall(r'<span class="flight-no">([^<]+)</span>', b):
            n = n.strip()
            if n not in nos:
                nos.append(n)
        if not (dep and arv and nos):
            continue
        names = [(_plain(a), _plain(c)) for a, c in re.findall(
            r'class="pt-1 pl-0 fare-name">(.*?)</div>\s*<div class="float-right pr-0 fare-price">(.*?)</div>',
            b, re.S)]
        lasts = [_plain(x) for x in re.findall(r'branded-fare-last-seat-align">(.*?)</div>', b, re.S)]
        cars = []
        for i, (name, price) in enumerate(names):
            digits = re.sub(r"\D", "", price)
            if not digits:      # "Mavjud emas" — bu tarifda joy yo'q
                continue
            m = re.search(r"(\d+)\s*O.rindiq", lasts[i]) if len(lasts) == len(names) else None
            n = int(m.group(1)) if m else AIR_MANY
            cars.append({"type": name.title(), "freeSeats": n, "many": not m,
                         "tariffs": [{"classServiceType": "", "freeSeats": n, "tariff": int(digits)}],
                         "seatDetail": {}})
        out.append({"number": " / ".join(nos), "brand": "Silk Avia",
                    "departureDate": _tash(dep.group(1)), "arrivalDate": _tash(arv.group(1)),
                    "cars": cars, "air": True})
    return out


class Bus:
    """avtoticket.uz: saytning o'zi ekransiz brauzerda ochiladi va bot sahifa o'zi yuklagan reyslar
    ro'yxatini o'qiydi — har qanday mehmon ko'radigan ma'lumot (bo'sh joylar soni ham).
    Brauzer alohida oqimda ishlaydi; sahifalar navbat bilan, bittadan ochiladi.
    Natija Rail.trains() ko'rinishida: har bir reys — "poyezd", bitta "vagon" (bo'sh joylar)."""

    UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
          "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")

    def __init__(self, ttl=None, fetcher=None):
        self.ttl = ttl or BUS_TTL
        self.fetcher = fetcher     # sinov uchun: fn(dep, arv, day) -> saytning "data" ro'yxati
        self.cache = {}            # (dep, arv, kun) -> (vaqt, [reys])
        self.seen = {}             # (dep, arv, kun) -> {raqam: (oxirgi ko'rilgan vaqt, reys)}
        self.fail = {}
        self.pending = {}          # navbatdagi so'rovlar: bir xil so'rov ikki marta yuborilmaydi
        self.q = queue.PriorityQueue()
        self.seq = itertools.count()
        self.lock = threading.Lock()
        self.cool = 0              # sayt cheklasa — shu vaqtgacha so'rov yubormaymiz
        self.calls = 0
        self.loads = 0
        self.worker = None
        self.pw = self.br = self.page = None

    # ---- tashqi qism (istalgan oqimdan)
    def want(self, dep, arv, day, prio=1, max_age=0):
        """So'rovni navbatga qo'yadi (kutmaydi). Javob keshda yangi bo'lsa — None."""
        key = (dep, arv, str(day))
        hit = self.cache.get(key)
        if hit and time.time() - hit[0] < max(max_age, self.ttl):
            return None
        with self.lock:
            fut = self.pending.get(key)
            if fut is not None:
                return fut
            if self.fail.get(key, 0) > time.time():
                return None
            fut = self.pending[key] = Future()
            self.q.put((prio, next(self.seq), key, fut))
            if self.worker is None or not self.worker.is_alive():
                self.worker = threading.Thread(target=self._run, name="bus", daemon=True)
                self.worker.start()
        return fut

    def trains(self, dep, arv, day, max_age=6):
        key = (dep, arv, str(day))
        fut = self.want(dep, arv, day, prio=0 if max_age > 6 else 1, max_age=max_age)
        if fut is None:
            hit = self.cache.get(key)
            if hit:
                return hit[1]
            raise RuntimeError("avtoticket hozir javob bermadi")
        try:
            return fut.result(timeout=120)
        except FutureTimeout:
            raise RuntimeError("avtoticket javobi kechikdi")

    # ---- brauzer oqimi
    def _run(self):
        last_used, last_load = time.time(), 0.0
        while True:
            try:
                prio, _, key, fut = self.q.get(timeout=30)
            except queue.Empty:
                if self.page is not None and time.time() - last_used > BUS_IDLE:
                    self._close()
                continue
            last_used = time.time()
            try:
                hit = self.cache.get(key)
                if hit and time.time() - hit[0] < 5:  # oldingi sahifa bu sanani ham olib keldi
                    fut.set_result(hit[1])
                    continue
                if self.cool > time.time():
                    raise RuntimeError("avtoticket so'rovlarni vaqtincha chekladi")
                pause = last_load + BUS_GAP - time.time()
                if pause > 0:
                    time.sleep(pause)
                try:
                    data = self.fetcher(*key) if self.fetcher else self._load(*key)
                finally:
                    last_load = time.time()
                fut.set_result(self._store(key, data))
            except Exception as e:
                self.fail[key] = time.time() + 15
                if not fut.done():
                    fut.set_exception(e)
            finally:
                with self.lock:
                    self.pending.pop(key, None)

    def _browser(self):
        if self.page is None:
            try:
                from playwright.sync_api import sync_playwright
            except ImportError:
                raise RuntimeError("avtobus uchun playwright o'rnatilmagan")
            self.pw = sync_playwright().start()
            self.br = self.pw.chromium.launch(
                headless=True, args=["--disable-dev-shm-usage", "--disable-gpu", "--mute-audio"])
            ctx = self.br.new_context(locale="uz-UZ", user_agent=self.UA)
            # rasm, shrift va dizayn kerak emas — sayt uchun ham, server uchun ham yengilroq
            ctx.route("**/*", lambda r: r.abort() if r.request.resource_type in
                      ("image", "font", "media", "stylesheet") else r.continue_())
            self.page = ctx.new_page()
            self.loads = 0
            log("avtobus: brauzer ishga tushdi")
        return self.page

    def _close(self):
        for x in (self.br, self.pw):
            try:
                if x is self.pw and x is not None:
                    x.stop()
                elif x is not None:
                    x.close()
            except Exception:
                pass
        self.pw = self.br = self.page = None

    def _load(self, dep, arv, day):
        pg = self._browser()
        self.calls += 1
        want = f'"date":"{day}"'

        def match(r):
            return ("/api/api-trips" in r.url and r.request.method == "POST"
                    and want in (r.request.post_data or ""))
        try:
            with pg.expect_response(match, timeout=45000) as ri:
                pg.goto(f"{BUS_SITE}/trips/{dep[1:]}/{arv[1:]}/{day}", wait_until="commit", timeout=45000)
            r = ri.value
            st = r.status
            j = r.json() if st == 200 else {}
        except Exception as e:
            self._close()  # brauzer osilib qolgan bo'lishi mumkin — keyingi safar yangisi ochiladi
            raise RuntimeError(f"avtoticket sahifasi ochilmadi: {type(e).__name__}")
        if st in (403, 429):
            self.cool = time.time() + 300
            log(f"avtobus: sayt cheklov qo'ydi ({st}) — 5 daqiqa so'rov yubormayman")
            raise RuntimeError(f"avtoticket so'rovlarni chekladi ({st})")
        if st != 200 or not j.get("success"):
            raise RuntimeError(f"avtoticket javobi: {st}")
        self.loads += 1
        if self.loads >= 300:  # xotira o'sib ketmasin — brauzerni vaqti-vaqti bilan yangilaymiz
            self._close()
        return j.get("data") or []

    def _store(self, key, data):
        """Bitta javobda 3 kunlik reyslar keladi — har bir kunni keshga yozamiz.
        Boshqa tashuvchilar tizimidan keladigan reyslar ba'zan javobdan tushib qoladi: ularni
        BUS_KEEP soniya eslab turamiz, aks holda qaytib kelganda soxta "joy chiqdi" bo'lardi."""
        dep, arv, day = key
        now = time.time()
        nowstr = (datetime.utcnow() + timedelta(hours=5)).strftime("%Y-%m-%d %H:%M")
        out = None
        for dd in data:
            name = str(dd.get("name") or "")
            trips = dd.get("trips") or []
            if not name or (not trips and dd.get("count")):  # bu kunning faqat soni keldi
                continue
            k = (dep, arv, name)
            fresh = parse_bus(trips)
            mem = self.seen.setdefault(k, {})
            for t in fresh:
                mem[t["number"]] = (now, t)
            have = {t["number"] for t in fresh}
            merged = list(fresh)
            for num, (ts, t) in list(mem.items()):
                if num in have:
                    continue
                if now - ts > BUS_KEEP or t["departureDate"] < nowstr:
                    mem.pop(num)
                    continue
                merged.append(dict(t, stale=True))
            merged.sort(key=lambda t: (t["departureDate"], t["number"]))
            self.cache[k] = (now, merged)
            if name == day:
                out = merged
        if len(self.cache) > 400:
            old = [k for k, v in self.cache.items() if now - v[0] > 3600]
            for k in old:
                self.cache.pop(k, None)
                self.seen.pop(k, None)
        if out is None:
            raise RuntimeError("avtoticket: bu sana uchun javob kelmadi")
        return out


def parse_bus(trips):
    out, used = [], {}
    for x in sorted(trips, key=lambda x: (str(x.get("departure_at")), str(x.get("id")))):
        dep = str(x.get("departure_at") or "")[:16]
        if len(dep) < 16:
            continue
        name = str(x.get("route_name_uz") or x.get("route_name") or "")
        name = re.sub(r"\s*\(\d{2,3}\)\s*[\d -]{7,}", "", name)  # tashuvchi telefoni nomda turadi
        name = re.sub(r"\s*-\s*", " – ", name).strip(" –")
        num = f"{dep[11:16]} {name}".strip()
        used[num] = used.get(num, 0) + 1
        if used[num] > 1:
            num += f" #{used[num]}"
        try:
            free = max(0, int(x.get("seats") or 0) - int(x.get("sold_seats") or 0))
            price = int(float(x.get("price") or 0))
        except (TypeError, ValueError):
            continue
        out.append({"number": num, "brand": str(x.get("bus_model_name") or "").strip(),
                    "departureDate": dep, "arrivalDate": str(x.get("arrive_at") or "")[:16],
                    "cars": [{"type": "", "freeSeats": free, "seatDetail": {},
                              "tariffs": [{"classServiceType": "", "freeSeats": free, "tariff": price}]}],
                    "bus": True})
    return out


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
                if t.get("air"):
                    out[key].update(air=True, many=bool(car.get("many")))
                elif t.get("bus"):
                    out[key]["bus"] = True
    return out


class Offers(dict):
    """watch_offers natijasi: {kalit: offer}. Avtobus uchun qo'shimcha ravishda — sayt javobida
    ko'rilgan hamma reyslar (to'lalari ham): "leg|sana|reys"."""
    known = frozenset()


def trip_key(k):
    return "|".join(k.split("|")[:3])


def buy_link(o, lg="uz"):
    """Saytning o'z havolasi: poyezdni topib, vagon tanlash sahifasini ochadi."""
    from urllib.parse import quote
    if is_air(o.get("f")):  # Silk Avia reysga to'g'ridan-to'g'ri havola bermaydi — qidiruv sahifasi
        return f"{AIR_SITE}/ibe/search?lang={'ru' if lg == 'ru' else 'uz'}"
    if is_bus(o.get("f")):  # avtoticket: shu yo'nalish va sana reyslari sahifasi
        if is_bus(o.get("t")) and o.get("d"):
            return f"{BUS_SITE}/trips/{o['f'][1:]}/{o['t'][1:]}/{o['d']}"
        return BUS_SITE
    y, m, d = o["d"].split("-")
    q = f"date={d}.{m}.{y}&f={o['f']}&t={o['t']}&number={quote(o['num'])}"
    return f"{SITE}/{'ru' if lg == 'ru' else 'uz'}/pages/controller?{q}"


def rail_search_link(f, t, day, lg="uz"):
    """Saytning o'z qidiruv sahifasi: shu yo'nalish va sanadagi poyezdlar ro'yxati."""
    y, m, d = day.split("-")
    return f"{SITE}/{'ru' if lg == 'ru' else 'uz'}/pages/controller?date={d}.{m}.{y}&f={f}&t={t}"


def buy_home(lg="uz"):
    return f"{SITE}/{'ru' if lg == 'ru' else 'uz'}/home"


def air_seats(o, lg="uz", short=False):
    if o.get("many"):
        return T(lg, "a_many_s" if short else "a_many")
    return T(lg, "a_last_s" if short else "a_last", n=o["n"])


def seat_n(o):
    """Joy soni; xabarda yangi qo'shilganlar alohida: 3+1."""
    add = o.get("add") or 0
    return f"{o['n'] - add}+{add}" if 0 < add < o["n"] else o["n"]


def offer_text(o, lg="uz"):
    if o.get("air"):
        was = f" <s>{money(o['was'], lg)}</s>" if o.get("was") else ""
        return (f"<b>✈️ {o['num']} ({o['brand']})</b>\n"
                f"<i>{o['dep']} → {o['arv'][-5:]}</i>\n"
                f"├── {T(lg, 'fare')}: {o['ctype']}\n"
                f"├── <b>{air_seats(o, lg)}</b>\n"
                f"└── {money(o['price'], lg)}{was}")
    if o.get("bus"):
        return (f"<b>🚌 {html.escape(o['num'], quote=False)}</b>\n"
                f"<i>{o['dep']} → {o['arv'][-5:]}</i>\n"
                + (f"├── {html.escape(o['brand'], quote=False)}\n" if o.get("brand") else "")
                + f"├── <b>{T(lg, 'seats', n=seat_n(o))}</b>\n"
                f"└── {money(o['price'], lg)}")
    cls = o["cls"]
    nice = CLASS_NAMES.get(cls)
    seats = T(lg, "seats", n=seat_n(o))
    if o["lower"] is not None:
        seats += T(lg, "seats_lu", l=o["lower"], u=o["upper"])
    return (f"<b>🚆 {o['num']} ({o['brand']})</b>\n"
            f"<i>{o['dep']} → {o['arv']}</i>\n"
            f"├── {T(lg, 'car')}: {ctype_name(o['ctype'], lg)}\n"
            f"├── {T(lg, 'cls')}: {cls}{f' ({nm(nice, lg)})' if nice else ''}\n"
            f"├── <b>{seats}</b>\n"
            f"└── {money(o['price'], lg)}")


# ================================================================ Telegram
class TG:
    def __init__(self, token):
        self.base = f"https://api.telegram.org/bot{token}/"
        self.offset = 0
        self.local = threading.local()  # har bir oqimga o'z doimiy ulanishi

    def _sess(self, fresh=False):
        """Doimiy (keep-alive) ulanish: har so'rovda yangi TLS ulanish ochilmaydi —
        serverdan Telegram'gacha har bir so'rov ~0.3–0.5 s tezlashadi."""
        s = getattr(self.local, "s", None)
        if s is None or fresh:
            if s is not None:
                s.close()
            s = self.local.s = requests.Session()
        return s

    def call(self, method, **params):
        for attempt in range(5):
            try:
                r = self._sess(fresh=attempt > 0).post(self.base + method, json=params, timeout=40)
                break
            except requests.RequestException as e:
                if attempt == 4:
                    raise
                log(f"Telegram {method} ulanish xatosi, qayta urinaman:", type(e).__name__)
                # birinchi qayta urinish darhol yangi ulanish bilan; keyingilari sekinroq
                time.sleep(0.3 if attempt == 0 else 3 * attempt)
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
                        allowed_updates=["message", "callback_query", "pre_checkout_query"])
        if res:
            self.offset = res[-1]["update_id"] + 1
        return res


def btn(text, data, style=None):
    """Tugma. style: "primary" (ko'k), "success" (yashil), "danger" (qizil)."""
    b = {"text": text, "callback_data": data}
    if style:
        b["style"] = style
    return b


def url_btn(text, url, style=None):
    b = {"text": text, "url": url}
    if style:
        b["style"] = style
    return b


# ================================================================ tillar
LANGS = ("uz", "ru")
CITY_RU = {
    "2900000": "Ташкент", "2900700": "Самарканд", "2900800": "Бухара", "2900172": "Хива",
    "2900790": "Ургенч", "2900970": "Нукус", "2900930": "Навои", "2900680": "Андижан",
    "2900750": "Карши", "2900720": "Джизак", "2900255": "Термез", "2900850": "Гулистан",
    "2900880": "Коканд", "2900920": "Маргилан", "2900693": "Пап", "2900940": "Наманган",
    "TAS": "Ташкент", "SKD": "Самарканд", "BHK": "Бухара", "TMJ": "Термез", "KSQ": "Карши",
    "NVI": "Навои", "AZN": "Андижан", "FEG": "Фергана", "NMA": "Наманган", "OQN": "Коканд",
    "RBZ": "Шахрисабз", "IYO": "Сариасия", "OMN": "Заамин",
}
CITY_RU.update({c: v[1] for c, v in BUS_OLD.items()})
CITY_RU.update({c: v[1] for c, v in BUS_STATIONS.items()})
MONTHS_RU = ["", "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь", "Июль",
             "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"]
WEEKDAYS = {"uz": ["Du", "Se", "Ch", "Pa", "Ju", "Sh", "Ya"],
            "ru": ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]}
# filtr va xizmat turlari nomlari (kalit — o'zbekcha nom)
NAMES_RU = {"O'rindiqli": "Сидячий", "Plaskart": "Плацкарт", "Kupe": "Купе", "SV": "СВ",
            "Lyuks": "Люкс", "Biznes": "Бизнес", "Ekonom": "Эконом"}
WEEKDAYS_FULL = {"uz": ["dushanba", "seshanba", "chorshanba", "payshanba", "juma", "shanba", "yakshanba"],
                 "ru": ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]}
SLOTS_RU = {"": "Не важно", "m": "Утро 05–12", "d": "День 12–18", "e": "Вечер 18–24",
            "n": "Ночь 00–05"}

TXT = {
    # asosiy menyu
    "title": ("🎫 <b>Biletchi</b> — poyezd, samolyot va avtobus biletlari bir joyda",
              "🎫 <b>Biletchi</b> — билеты на поезд, самолёт и автобус в одном месте"),
    "intro": ("\n🚆 Poyezd  ·  ✈️ Samolyot  ·  🚌 Avtobus\n\n"
              "Bilet tugaganmi? Kuzatuvga qo'ying — kimdir qaytargan yoki yangi joy chiqishi bilan "
              "<b>birinchi bo'lib</b> xabar beraman ⚡️",
              "\n🚆 Поезд  ·  ✈️ Самолёт  ·  🚌 Автобус\n\n"
              "Билетов нет? Поставьте отслеживание — как только кто-то сдаст билет или появится место, "
              "сообщу <b>первым</b> ⚡️"),
    "n_watches": ("📋 Kuzatuvlaringiz: <b>{n} ta</b> — ochish uchun bosing 👇",
                  "📋 Ваши отслеживания: <b>{n}</b> — нажмите, чтобы открыть 👇"),
    "no_watches": ("➕ <b>Yangi kuzatuv</b> boshlang yoki 🔍 hozir qayerda joy borligini ko'ring 👇",
                   "➕ Начните <b>новое отслеживание</b> или 🔍 посмотрите, где места есть сейчас 👇"),
    "moved": ("🚚 <b>Bot yangi manzilga ko'chdi:</b> @{u}\n\n"
              "Kuzatuvlaringiz va sozlamalaringiz saqlangan — yangi botda <b>/start</b> bosing, "
              "hammasi joyida bo'ladi. Joy xabarlari endi u yerdan keladi.",
              "🚚 <b>Бот переехал:</b> @{u}\n\n"
              "Ваши отслеживания и настройки сохранены — нажмите <b>/start</b> в новом боте, "
              "всё будет на месте. Уведомления о местах теперь приходят оттуда."),
    "moved_tail": ("🚚 Bot ko'chdi: @{u} — /start bosing, xabarlar u yerdan keladi.",
                   "🚚 Бот переехал: @{u} — нажмите /start, уведомления будут приходить оттуда."),
    "b_moved": ("➡️ @{u} ga o'tish", "➡️ Перейти в @{u}"),
    "b_prem": ("💎 Premium", "💎 Premium"),
    "prem_on_line": ("💎 Premium: <b>{d}</b> gacha", "💎 Premium: до <b>{d}</b>"),
    "prem_title": ("💎 <b>Biletchi Premium</b>", "💎 <b>Biletchi Premium</b>"),
    "prem_body": ("Bilet tugagan reysda joy kimdir biletini qaytarganda chiqadi — va bir necha daqiqada yana "
                  "sotilib ketadi. <b>Kim birinchi xabar olsa, bilet o'shaniki.</b>\n\n"
                  "🆓 <b>Bepul:</b>\n"
                  "• {fw} ta kuzatuv\n"
                  "• kuzatuvda {fd} ta sana\n\n"
                  "💎 <b>Premium bilan:</b>\n"
                  "• 🔎 <b>{pw} tagacha kuzatuv</b> — masalan, borish va qaytish, poyezd va avtobus bir vaqtda\n"
                  "• 📅 <b>kuzatuvda {pd} tagacha sana</b> — \"shu hafta qaysi kun bo'lsa ham\" deb qo'yasiz\n"
                  "• ⚡️ <b>birinchi navbat</b> — bot avval sizning yo'nalishingizni tekshiradi, joy chiqsa "
                  "xabar sizga boshqalardan oldin keladi\n\n"
                  "<b>Qanday olinadi:</b>\n"
                  "⭐ Telegram Stars bilan — Telegramning o'zida, 1 daqiqada\n"
                  "🎁 yoki <b>bepul</b> — do'stlaringizni taklif qiling",
                  "Место в распроданном рейсе появляется, когда кто-то сдаёт билет, — и через несколько минут "
                  "его снова покупают. <b>Кто первым узнал, тот и купил.</b>\n\n"
                  "🆓 <b>Бесплатно:</b>\n"
                  "• {fw} отслеживание\n"
                  "• {fd} даты в отслеживании\n\n"
                  "💎 <b>С Premium:</b>\n"
                  "• 🔎 <b>до {pw} отслеживаний</b> — например, туда и обратно, поезд и автобус одновременно\n"
                  "• 📅 <b>до {pd} дат в отслеживании</b> — «любой день на этой неделе»\n"
                  "• ⚡️ <b>первая очередь</b> — бот сначала проверяет ваши направления, и уведомление о месте "
                  "приходит вам раньше других\n\n"
                  "<b>Как получить:</b>\n"
                  "⭐ за Telegram Stars — прямо в Telegram, за минуту\n"
                  "🎁 или <b>бесплатно</b> — пригласите друзей"),
    "b_friends": ("🎁 Bepul olish — do'st taklif qilish", "🎁 Бесплатно — пригласить друзей"),
    "fr_title": ("🎁 <b>Do'st taklif qiling — Premium bepul</b>", "🎁 <b>Пригласите друзей — Premium бесплатно</b>"),
    "fr_body": ("Do'stingizga havolani yuboring. U botga kirib til tanlasa — sizga 1 do'st qo'shiladi.\n\n"
                "• 1 do'st → 💎 1 kun\n• 3 do'st → 💎 7 kun\n• 5 do'st → 💎 30 kun\n\n"
                "Sizning havolangiz:\n<code>{link}</code>\n\n"
                "👥 Ishlatilmagan do'stlar: <b>{n}</b> (jami taklif qilgan: {t})",
                "Отправьте другу ссылку. Когда он зайдёт в бота и выберет язык — вам засчитается 1 друг.\n\n"
                "• 1 друг → 💎 1 день\n• 3 друга → 💎 7 дней\n• 5 друзей → 💎 30 дней\n\n"
                "Ваша ссылка:\n<code>{link}</code>\n\n"
                "👥 Неиспользованные друзья: <b>{n}</b> (всего приглашено: {t})"),
    "b_share": ("📨 Do'stlarga yuborish", "📨 Отправить друзьям"),
    "share_text": ("Poyezd, samolyot va avtobus biletlari tugaganmi? Bu bot joy chiqishi bilan xabar beradi 🎫",
                   "Нет билетов на поезд, самолёт или автобус? Этот бот сообщит, как только появится место 🎫"),
    "b_fr_plan": ("🎁 {days} kun — {need} do'st", "🎁 {days} дн. — {need} друз."),
    "fr_short": ("⚠️ Yana {k} ta do'st kerak.", "⚠️ Нужно ещё друзей: {k}."),
    "fr_new": ("🎉 Do'stingiz qo'shildi! Ishlatilmagan do'stlar: <b>{n}</b>. 💎 Premium → 🎁 bo'limida "
               "Premium kunlariga almashtiring.",
               "🎉 Ваш друг присоединился! Неиспользованных друзей: <b>{n}</b>. Обменяйте их на дни Premium "
               "в разделе 💎 Premium → 🎁."),
    "fr_got": ("✅ 💎 Premium +{days} kun ({d} gacha). Rahmat, do'stlaringiz bilan baham ko'rganingiz uchun!",
               "✅ 💎 Premium +{days} дн. (до {d}). Спасибо, что делитесь с друзьями!"),
    "prem_status_on": ("✅ Sizda Premium bor: <b>{d}</b> gacha. Uzaytirish mumkin 👇",
                       "✅ У вас Premium до <b>{d}</b>. Можно продлить 👇"),
    "prem_status_admin": ("👑 Admin: cheklovlar yo'q.", "👑 Админ: без ограничений."),
    "b_plan": ("💎 {days} kun — {stars} ⭐", "💎 {days} дней — {stars} ⭐"),
    "inv_title": ("Biletchi Premium — {days} kun", "Biletchi Premium — {days} дней"),
    "inv_desc": ("{pw} tagacha kuzatuv, kuzatuvda {pd} tagacha sana, tekshiruvda birinchi navbat.",
                 "До {pw} отслеживаний, до {pd} дат в каждом, первая очередь проверки."),
    "paid": ("✅ <b>Premium yoqildi!</b> {d} gacha.\n\nRahmat! Endi {pw} tagacha kuzatuv va kuzatuvda {pd} tagacha sana "
             "qo'ya olasiz, xabarlar sizga birinchi keladi ⚡️",
             "✅ <b>Premium включён!</b> До {d}.\n\nСпасибо! Теперь до {pw} отслеживаний и до {pd} дат в каждом, "
             "уведомления приходят вам первым ⚡️"),
    "limit_free": ("⚠️ Bepul tarifda {n} ta kuzatuv. Yangisini qo'shish uchun avvalgisini to'xtating "
                   "yoki 💎 Premium oling — {pw} tagacha kuzatuv.",
                   "⚠️ В бесплатном тарифе {n} отслеживание. Остановите текущее "
                   "или возьмите 💎 Premium — до {pw} отслеживаний."),
    "days_free": ("Bepul tarifda bitta kuzatuvda {n} ta sana. 💎 Premium bilan — {pd} tagacha.",
                  "В бесплатном тарифе {n} даты в отслеживании. С 💎 Premium — до {pd}."),
    "paused": ("⏸ <b>To'xtatilgan</b> — Premium tugagan. Bepul tarifda {n} ta kuzatuv tekshiriladi; "
               "💎 Premium olsangiz, bu kuzatuv yana ishlaydi.",
               "⏸ <b>Приостановлено</b> — Premium закончился. В бесплатном тарифе проверяется {n} "
               "отслеживание; с 💎 Premium это снова заработает."),
    "paused_days": ("⏸ Bepul tarifda faqat birinchi {n} ta sana tekshirilmoqda. 💎 Premium bilan — hammasi.",
                    "⏸ В бесплатном тарифе проверяются только первые {n} даты. С 💎 Premium — все."),
    "prem_soon": ("⏳ 💎 Premium ertaga tugaydi ({d}). Uzaytirsangiz, kuzatuvlaringiz to'xtamaydi 👇",
                  "⏳ 💎 Premium заканчивается завтра ({d}). Продлите, чтобы отслеживания не остановились 👇"),
    "prem_end": ("💎 Premium tugadi. Bepul tarifda {n} ta kuzatuv va {d} ta sana tekshiriladi, qolganlari "
                 "o'chirilmadi — to'xtab turibdi. Premium olsangiz, hammasi yana ishlaydi 👇",
                 "💎 Premium закончился. В бесплатном тарифе проверяется {n} отслеживание и {d} даты, "
                 "остальные не удалены — приостановлены. С Premium всё снова заработает 👇"),
    "b_quick": ("🔍 Hozir qidirish", "🔍 Поиск сейчас"),
    "b_new": ("➕ Yangi kuzatuv", "➕ Новое отслеживание"),
    "b_checkall": ("🔄 Hammasini tekshirish", "🔄 Проверить все"),
    "b_more": ("⚙️ Boshqa", "⚙️ Ещё"),
    "b_back": ("⬅️ Orqaga", "⬅️ Назад"),
    "b_menu": ("🏠 Menyu", "🏠 Меню"),
    "limit": ("⚠️ Ko'pi bilan {n} ta kuzatuv. Avval birini to'xtating.",
              "⚠️ Не больше {n} отслеживаний. Сначала остановите одно."),
    # boshqa
    "more_title": ("⚙️ <b>Boshqa</b>\n\nSozlamalar va yordam.", "⚙️ <b>Ещё</b>\n\nНастройки и помощь."),
    "b_feedback": ("💬 Taklif yoki muammo yozish", "💬 Предложение или проблема"),
    "b_lang": ("🌐 Til: O'zbekcha → Русский", "🌐 Язык: Русский → O'zbekcha"),
    "b_help": ("❓ Bot qanday ishlaydi", "❓ Как работает бот"),
    "help": ("❓ <b>Bot qanday ishlaydi</b>\n\n"
             "1. <b>➕ Yangi kuzatuv</b> — 🚆 Poyezd, ✈️ Samolyot yoki 🚌 Avtobus, qayerdan, qayerga va sana(lar)ni tanlang.\n"
             "2. Xohlasangiz 🚆 poyezd, vagon turi, jo'nash vaqti va narx bo'yicha filtr qo'ying.\n"
             "3. 🚆 Bot saytni har 10–20 soniyada tekshiradi. Joy paydo bo'lsa, darhol xabar keladi; "
             "<b>🛒 Band qilish</b> tugmasi saytning o'zida o'sha poyezdni ochadi.\n\n"
             "• Bitta kuzatuvda {d} kungacha sana\n"
             "• 🔁 Qaytish bilan: ikkala tomonda ham joy bo'lsa xabar beradi\n"
             "• ⏳ Joy {low} tadan kam qolsa ogohlantiradi\n"
             "• Bir kishiga {n} tagacha kuzatuv\n\n"
             "<b>🔍 Hozir qidirish</b> — kuzatuvsiz, shu zahoti qaysi 🚆 poyezd, ✈️ samolyot va 🚌 avtobusda joy borligini ko'rsatadi.\n"
             "<b>⭐ Sevimli yo'nalishlar</b> — shahar tanlashda tepada turadi (🚆, ✈️ va 🚌 uchun alohida, 2 tadan), "
             "bir bosishda tanlanadi.\n"
             "<b>⏰</b> Kuzatuv sanalari o'tib ketsa, xabar beraman va yangi sanaga qo'yishni taklif qilaman.\n\n"
             "<b>✈️ Samolyot</b> — shahar tanlashda ✈️ ni bosing: Silk Avia reyslari. Arzonroq tarif "
             "ochilsa yoki narx tushsa xabar keladi; sayt har 2 daqiqada tekshiriladi.\n\n"
             "<b>🚌 Avtobus</b> — shahar tanlashda 🚌 ni bosing: avtoticket.uz reyslari (viloyatlar bo'yicha). "
             "Reysda bo'sh joy paydo bo'lishi bilan xabar keladi; sayt taxminan har 10 soniyada tekshiriladi.\n\n"
             "Bilet sotib olish va to'lov saytning o'zida qilinadi — bot faqat xabar beradi.",
             "❓ <b>Как работает бот</b>\n\n"
             "1. <b>➕ Новое отслеживание</b> — выберите 🚆 Поезд, ✈️ Самолёт или 🚌 Автобус, откуда, куда и дату(ы).\n"
             "2. При желании задайте фильтр: 🚆 поезд, тип вагона, время отправления, цена.\n"
             "3. 🚆 Бот проверяет сайт каждые 10–20 секунд. Как только появятся места, придёт "
             "сообщение; кнопка <b>🛒 Забронировать</b> откроет этот поезд на самом сайте.\n\n"
             "• До {d} дат в одном отслеживании\n"
             "• 🔁 С обратным билетом: сообщу, когда места есть в обе стороны\n"
             "• ⏳ Предупрежу, если мест осталось {low} или меньше\n"
             "• До {n} отслеживаний на человека\n\n"
             "<b>🔍 Поиск сейчас</b> — без отслеживания, сразу покажет, где есть места: 🚆 поезда, ✈️ самолёты и 🚌 автобусы.\n"
             "<b>⭐ Избранные направления</b> — вверху при выборе города (отдельно для 🚆, ✈️ и 🚌, по 2), "
             "выбираются одним нажатием.\n"
             "<b>⏰</b> Когда даты отслеживания пройдут, сообщу и предложу поставить на новую дату.\n\n"
             "<b>✈️ Самолёт</b> — при выборе города нажмите ✈️: рейсы Silk Avia. Сообщу, если откроется "
             "более дешёвый тариф или цена снизится; сайт проверяется каждые 2 минуты.\n\n"
             "<b>🚌 Автобус</b> — при выборе города нажмите 🚌: рейсы avtoticket.uz (по областям). "
             "Сообщу, как только в рейсе появятся места; сайт проверяется примерно каждые 10 секунд.\n\n"
             "Покупка и оплата билета — на самом сайте, бот только уведомляет."),
    # tezkor qidiruv
    "q_date": ("🔍 <b>{r}</b>\nQaysi sanaga qidiray?", "🔍 <b>{r}</b>\nНа какую дату искать?"),
    "today": ("Bugun", "Сегодня"),
    "tomorrow": ("Ertaga", "Завтра"),
    "after": ("Indinga", "Послезавтра"),
    "q_head": ("🔍 <b>{r}</b>\n📅 {d}", "🔍 <b>{r}</b>\n📅 {d}"),
    "q_seats": ("{n} joy", "мест: {n}"),
    "q_none": ("😔 Bu sanada bo'sh joy yo'q.", "😔 На эту дату свободных мест нет."),
    "q_notrains": ("Bu sanada poyezd topilmadi.", "На эту дату поезда не найдены."),
    "q_full": ("Joy yo'q: {s}", "Мест нет: {s}"),
    "q_more": ("… yana {n} ta poyezd", "… ещё поездов: {n}"),
    "rail_locked": ("⚠️ <b>Poyezd sayti avtomatik tekshirishni vaqtincha cheklagan.</b> Kuzatuvingiz saqlanib "
                    "turibdi — sayt ochilishi bilan tekshirish o'zi davom etadi.",
                    "⚠️ <b>Сайт железной дороги временно ограничил автоматическую проверку.</b> Отслеживание "
                    "сохранено — проверка возобновится сама, как только сайт откроется."),
    "q_rail_locked": ("⚠️ Poyezd sayti avtomatik qidiruvni vaqtincha cheklagan. Joylarni hozircha "
                      "eticket.uzrailpass.uz saytida o'zingiz tekshirib ko'ring.",
                      "⚠️ Сайт железной дороги временно ограничил автоматический поиск. Пока проверьте "
                      "места сами на eticket.uzrailpass.uz."),
    "q_err": ("⚠️ Sayt hozir javob bermadi. Birozdan keyin qayta urinib ko'ring.",
              "⚠️ Сайт сейчас не отвечает. Попробуйте чуть позже."),
    "q_hint_none": ("👇 Kuzatuvni boshlasangiz, joy chiqishi bilan xabar beraman.",
                    "👇 Начните отслеживание — сообщу, как только появятся места."),
    "q_hint_some": ("👇 🛒 tugmasi saytda o'sha poyezdni ochadi. Joy tugab qolsa, kuzatuv qo'ying.",
                    "👇 Кнопка 🛒 откроет этот поезд на сайте. Если места кончатся — поставьте отслеживание."),
    "q_time": ("<i>Tekshirildi: {t}</i>", "<i>Проверено: {t}</i>"),
    "b_q_watch": ("👁 Shu sanani kuzatish", "👁 Отслеживать эту дату"),
    "b_q_cal": ("📅 Boshqa sana", "📅 Другая дата"),
    "b_retry": ("🔄 Qayta urinish", "🔄 Повторить"),
    "buy_tr": ("🛒 {num} · {t} — band qilish", "🛒 {num} · {t} — забронировать"),
    # sevimlilar
    "fav_hint": ("⭐ — siz tez-tez tanlagan yo'nalishlar", "⭐ — ваши частые направления"),
    "b_fav_clear": ("🧹 Sevimli yo'nalishlarni tozalash", "🧹 Очистить избранные направления"),
    "fav_cleared": ("✅ Sevimli yo'nalishlar tozalandi.\n\n", "✅ Избранные направления очищены.\n\n"),
    # kuzatuv tugadi
    "ended": ("⏰ <b>Kuzatuv tugadi</b>\n\n{w}\n\nBarcha sanalar o'tib ketdi. Boshqa sanaga kuzatuv qo'yaymi?",
              "⏰ <b>Отслеживание завершено</b>\n\n{w}\n\nВсе даты прошли. Поставить отслеживание на другую дату?"),
    "b_renew": ("📅 Yangi sana tanlash", "📅 Выбрать новую дату"),
    "renew_note": ("Yo'nalish va filtrlar oldingi kuzatuvdan olindi.",
                   "Направление и фильтры взяты из прошлого отслеживания."),
    "choose_lang": ("🌐 Tilni tanlang / Выберите язык", "🌐 Tilni tanlang / Выберите язык"),
    # taklif
    "fb_ask": ("💬 <b>Taklif yoki muammo</b>\n\nXabaringizni bitta matn bilan yozib yuboring — "
               "u bot egasiga boradi. Javob shu yerga keladi.",
               "💬 <b>Предложение или проблема</b>\n\nНапишите сообщение одним текстом — "
               "оно уйдёт владельцу бота. Ответ придёт сюда."),
    "b_cancel": ("❌ Bekor qilish", "❌ Отмена"),
    "fb_sent": ("✅ Xabaringiz yuborildi. Rahmat!\n\n", "✅ Сообщение отправлено. Спасибо!\n\n"),
    "fb_limit": ("⚠️ Bugun juda ko'p xabar yubordingiz. Ertaga qayta urinib ko'ring.\n\n",
                 "⚠️ Сегодня отправлено слишком много сообщений. Попробуйте завтра.\n\n"),
    "admin_reply": ("💬 <b>Bot egasidan javob:</b>\n\n{t}", "💬 <b>Ответ владельца бота:</b>\n\n{t}"),
    # shaharlar, kalendar
    "from_q": ("🚆 <b>Qayerdan?</b>", "🚆 <b>Откуда?</b>"),
    "to_q": ("Qayerdan: <b>{c}</b>\n🏁 <b>Qayerga?</b>", "Откуда: <b>{c}</b>\n🏁 <b>Куда?</b>"),
    "ret_prefix": ("⬅️ Qaytish: ", "⬅️ Обратно: "),
    "cal_help": ("Sanani bosing — bir nechta kunni belgilash mumkin. Ketma-ket kunlar uchun "
                 "↔️ Oraliq tugmasini bosib, boshlang'ich va oxirgi kunni tanlang. "
                 "Ko'pi bilan {n} kun, hammasi bitta kuzatuv bo'ladi.",
                 "Нажмите на дату — можно отметить несколько. Для нескольких дней подряд "
                 "нажмите ↔️ Период и выберите первый и последний день. "
                 "Не больше {n} дней, всё это — одно отслеживание."),
    "selected": ("Tanlangan: {s}", "Выбрано: {s}"),
    "b_rng": ("↔️ Oraliqni belgilash (masalan 25–30)", "↔️ Выбрать период (например 25–30)"),
    "b_rng_a": ("↔️ Boshlang'ich kunni bosing (bekor qilish)", "↔️ Нажмите первый день (отмена)"),
    "b_rng_b": ("↔️ Endi oxirgi kunni bosing (bekor qilish)", "↔️ Теперь последний день (отмена)"),
    "b_next": ("Davom etish ({n} ta sana) ➡️", "Далее ({n} дат) ➡️"),
    "b_clear": ("🧹 Tanlovni tozalash", "🧹 Очистить выбор"),
    "max_days": ("Bitta kuzatuvda ko'pi bilan {n} kun — ortiqchasi olib tashlandi.",
                 "Не больше {n} дней в одном отслеживании — лишние убраны."),
    "searching": ("🚆 Poyezdlar qidirilmoqda...", "🚆 Ищу поезда..."),
    # poyezdlar
    "pair_note": ("⬅️ Qaytish: {d} — faqat ikkala tomonda ham joy bo'lsa xabar beraman.\n",
                  "⬅️ Обратно: {d} — сообщу, только когда места есть в обе стороны.\n"),
    "pick_trains": ("Poyezdlarni tanlang. Hech biri tanlanmasa, hammasi kuzatiladi.",
                    "Выберите поезда. Если ничего не выбрать — отслеживаются все."),
    "no_trains": ("<i>Bu sanalarda poyezdlar topilmadi, lekin kuzatuvni boshlash mumkin.</i>",
                  "<i>На эти даты поезда не найдены, но отслеживание можно начать.</i>"),
    "b_all": ("Barchasini tanlash", "Выбрать все"),
    "b_none": ("Tanlovni bekor qilish", "Снять выбор"),
    "b_filters": ("⚙️ Filtrlar (vagon, vaqt, narx...)", "⚙️ Фильтры (вагон, время, цена...)"),
    "b_ret_edit": ("🔁 Qaytish: {d} (o'zgartirish)", "🔁 Обратно: {d} (изменить)"),
    "b_ret": ("🔁 Qaytish ham kerak (ikkala tomonga)", "🔁 Нужен и обратный (в обе стороны)"),
    "b_start": ("▶️ Kuzatuvni boshlash", "▶️ Начать отслеживание"),
    "b_save": ("💾 O'zgarishlarni saqlash", "💾 Сохранить изменения"),
    # filtrlar
    "flt_help": ("Bildirishnoma faqat tanlangan shartlarga mos joylar haqida keladi.\n"
                 "Jo'nash vaqti va narxni bosib, variantlarni almashtiring.",
                 "Уведомления придут только о местах, подходящих под условия.\n"
                 "Нажимайте на время и цену, чтобы переключать варианты."),
    "b_time": ("🕐 Jo'nash vaqti: {s}", "🕐 Время отправления: {s}"),
    "b_low": ("Faqat pastki joy", "Только нижние места"),
    "b_maxp": ("💰 Maks. narx: {s}", "💰 Макс. цена: {s}"),
    "nolimit": ("cheklovsiz", "без ограничения"),
    "b_minn": ("👥 Kamida joy: {n}", "👥 Минимум мест: {n}"),
    "b_lowmsg": ("\"Joy kam qoldi\" xabari (≤{n})", "Сообщение «мест мало» (≤{n})"),
    "b_freset": ("🧹 Filtrlarni tozalash", "🧹 Сбросить фильтры"),
    "b_done": ("✅ Tayyor", "✅ Готово"),
    # kuzatuv kartasi
    "watch": ("Kuzatuv", "Отслеживание"),
    "pair_only": ("<i>Faqat ikkala yo'nalishda ham joy bo'lsa xabar beraman.</i>",
                  "<i>Сообщу, только когда места есть в обе стороны.</i>"),
    "no_seats": ("Bo'sh joylar mavjud emas. Paydo bo'lishi bilan xabar beraman.",
                 "Свободных мест нет. Сообщу, как только появятся."),
    "go": ("➡️ <b>Borish</b>", "➡️ <b>Туда</b>"),
    "back_leg": ("⬅️ <b>Qaytish</b>", "⬅️ <b>Обратно</b>"),
    "no_seat_short": ("Joy yo'q.", "Мест нет."),
    "more_n": ("… yana {n} ta", "… ещё {n}"),
    "updated": ("So'nggi yangilanish: {t}", "Обновлено: {t}"),
    "b_edit": ("✏️ O'zgartirish", "✏️ Изменить"),
    "b_refresh": ("🔄 Yangilash", "🔄 Обновить"),
    "b_stop": ("⏹ To'xtatish", "⏹ Остановить"),
    "b_stop_long": ("⏹ Kuzatuvni to'xtatish", "⏹ Остановить отслеживание"),
    "b_site": ("🎫 Saytni ochish", "🎫 Открыть сайт"),
    "b_site_check": ("🔎 Saytda tekshirish", "🔎 Проверить на сайте"),
    "b_reverse": ("🔁 Teskari yo'nalish", "🔁 Обратное направление"),
    "stop_q": ("⏹ <b>Kuzatuvni to'xtatasizmi?</b>\n\n{w}\n\nBu kuzatuv bo'yicha xabarlar endi kelmaydi.",
               "⏹ <b>Остановить отслеживание?</b>\n\n{w}\n\nСообщения по нему больше не придут."),
    "b_stop_yes": ("⏹ Ha, to'xtatish", "⏹ Да, остановить"),
    "b_stop_no": ("⬅️ Yo'q, davom etsin", "⬅️ Нет, продолжить"),
    "stopped": ("⏹ To'xtatildi: {w}\n\n", "⏹ Остановлено: {w}\n\n"),
    "edited": ("✏️ Kuzatuv o'zgartirildi.\n\n", "✏️ Отслеживание изменено.\n\n"),
    "started": ("✅ Kuzatuv boshlandi. Joy paydo bo'lishi bilan xabar beraman.\n\n",
                "✅ Отслеживание запущено. Сообщу, как только появятся места.\n\n"),
    "err": ("⚠️ Xatolik yuz berdi. /start ni bosib qayta urinib ko'ring.",
            "⚠️ Произошла ошибка. Нажмите /start и попробуйте снова."),
    # joy matni
    "seats": ("{n} ta joy", "Мест: {n}"),
    "seats_lu": (" (pastki {l}, yuqori {u})", " (нижних {l}, верхних {u})"),
    "car": ("Vagon turi", "Тип вагона"),
    "cls": ("Xizmat turi", "Класс"),
    "sum": ("so'm", "сум"),
    "buy": ("🛒 {num} {cls}, {d} — band qilish", "🛒 {num} {cls}, {d} — забронировать"),
    # filtr qisqa
    "fs_trains": ("Poyezdlar: {s}", "Поезда: {s}"),
    "fs_car": ("Vagon: {s}", "Вагон: {s}"),
    "fs_time": ("Jo'nash: {s}", "Отправление: {s}"),
    "fs_low": ("Faqat pastki joy", "Только нижние места"),
    "fs_max": ("Maks. narx: {s}", "Макс. цена: {s}"),
    "fs_min": ("Kamida {n} joy", "Мест не меньше: {n}"),
    "fs_nolw": ("\"Joy kam qoldi\" xabari o'chirilgan", "Сообщение «мест мало» выключено"),
    # bildirishnomalar
    "both": ("🎉 <b>Ikkala yo'nalishda ham joy bor!</b>", "🎉 <b>Места есть в обе стороны!</b>"),
    "fresh": ("🎉 <b>Yangi bilet ochildi!</b>", "🎉 <b>Появились билеты!</b>"),
    "low": ("⏳ <b>Joy kam qoldi!</b>", "⏳ <b>Мест осталось мало!</b>"),
    "route": ("<b>Yo'nalish:</b> {r}", "<b>Направление:</b> {r}"),
    # samolyot
    "tp_rail": ("🚆 Poyezd", "🚆 Поезд"),
    "tp_air": ("✈️ Samolyot", "✈️ Самолёт"),
    "tp_bus": ("🚌 Avtobus", "🚌 Автобус"),
    "bus_note": ("🚌 avtoticket.uz reyslari: avval viloyat, keyin tuman yoki shahar",
                 "🚌 Рейсы avtoticket.uz: сначала область, потом район или город"),
    "bus_pick": ("📍 <b>{r}</b> — tuman yoki shaharni tanlang", "📍 <b>{r}</b> — выберите район или город"),
    "b_regions": ("⬅️ Viloyatlar", "⬅️ Области"),
    "buy_bus": ("🛒 avtoticket.uz — {d} reyslari", "🛒 avtoticket.uz — рейсы на {d}"),
    "air_note": ("✈️ Silk Avia reyslari (silk-avia.com)", "✈️ Рейсы Silk Avia (silk-avia.com)"),
    "fare": ("Tarif", "Тариф"),
    "a_many": ("Joy bor", "Места есть"),
    "a_many_s": ("joy bor", "места есть"),
    "a_last": ("Oxirgi {n} ta joy", "Последние места: {n}"),
    "a_last_s": ("oxirgi {n} joy", "последние {n}"),
    "drop": ("📉 <b>Narx tushdi!</b>", "📉 <b>Цена снизилась!</b>"),
    "buy_air": ("🛒 Silk Avia saytida band qilish", "🛒 Забронировать на сайте Silk Avia"),
}

# samolyot uchun boshqacha matnlar (qolganlari umumiy)
TXT_AIR = {
    "from_q": ("✈️ <b>Qayerdan?</b>", "✈️ <b>Откуда?</b>"),
    "searching": ("✈️ Reyslar qidirilmoqda...", "✈️ Ищу рейсы..."),
    "pick_trains": ("Reyslarni tanlang. Hech biri tanlanmasa, hammasi kuzatiladi.",
                    "Выберите рейсы. Если ничего не выбрать — отслеживаются все."),
    "no_trains": ("<i>Bu sanalarda reys topilmadi, lekin kuzatuvni boshlash mumkin.</i>",
                  "<i>На эти даты рейсы не найдены, но отслеживание можно начать.</i>"),
    "b_filters": ("⚙️ Filtrlar (vaqt, narx...)", "⚙️ Фильтры (время, цена...)"),
    "fs_trains": ("Reyslar: {s}", "Рейсы: {s}"),
    "q_notrains": ("Bu sanada reys topilmadi.", "На эту дату рейсы не найдены."),
    "q_none": ("😔 Bu sanada sotuvda chipta yo'q.", "😔 На эту дату билетов в продаже нет."),
    "q_more": ("… yana {n} ta reys", "… ещё рейсов: {n}"),
    "q_hint_some": ("👇 🛒 tugmasi Silk Avia saytini ochadi — u yerda yo'nalish va sanani tanlang. "
                    "Arzonroq tarif kutsangiz, kuzatuv qo'ying.",
                    "👇 Кнопка 🛒 откроет сайт Silk Avia — выберите там направление и дату. "
                    "Ждёте тариф дешевле — поставьте отслеживание."),
    "q_hint_none": ("👇 Kuzatuvni boshlasangiz, chipta chiqishi bilan xabar beraman.",
                    "👇 Начните отслеживание — сообщу, как только появятся билеты."),
    "no_seats": ("Sotuvda chipta yo'q. Paydo bo'lishi bilan xabar beraman.",
                 "Билетов в продаже нет. Сообщу, как только появятся."),
    "fresh": ("🎉 <b>Yangi chipta / tarif ochildi!</b>", "🎉 <b>Появились билеты / новый тариф!</b>"),
    "flt_help": ("Bildirishnoma faqat tanlangan shartlarga mos chiptalar haqida keladi.\n"
                 "Jo'nash vaqti va narxni bosib, variantlarni almashtiring.",
                 "Уведомления придут только о билетах, подходящих под условия.\n"
                 "Нажимайте на время и цену, чтобы переключать варианты."),
}


# avtobus uchun boshqacha matnlar
TXT_BUS = {
    "from_q": ("🚌 <b>Qayerdan?</b>", "🚌 <b>Откуда?</b>"),
    "searching": ("🚌 Reyslar qidirilmoqda... (5–10 soniya)", "🚌 Ищу рейсы... (5–10 секунд)"),
    "pick_trains": ("Reyslarni tanlang. Hech biri tanlanmasa, hammasi kuzatiladi.",
                    "Выберите рейсы. Если ничего не выбрать — отслеживаются все."),
    "no_trains": ("<i>Bu sanalarda reys topilmadi, lekin kuzatuvni boshlash mumkin.</i>",
                  "<i>На эти даты рейсы не найдены, но отслеживание можно начать.</i>"),
    "b_filters": ("⚙️ Filtrlar (vaqt, narx, joylar soni)", "⚙️ Фильтры (время, цена, число мест)"),
    "fs_trains": ("Reyslar: {s}", "Рейсы: {s}"),
    "q_notrains": ("Bu sanada reys topilmadi.", "На эту дату рейсы не найдены."),
    "q_none": ("😔 Bu sanada bo'sh joy yo'q.", "😔 На эту дату свободных мест нет."),
    "q_more": ("… yana {n} ta reys", "… ещё рейсов: {n}"),
    "q_hint_some": ("👇 🛒 tugmasi avtoticket.uz da shu sana reyslarini ochadi. "
                    "Kerakli reysda joy bo'lmasa, kuzatuv qo'ying.",
                    "👇 Кнопка 🛒 откроет рейсы этой даты на avtoticket.uz. "
                    "Нет мест на нужный рейс — поставьте отслеживание."),
    "q_hint_none": ("👇 Kuzatuvni boshlasangiz, joy chiqishi bilan xabar beraman.",
                    "👇 Начните отслеживание — сообщу, как только появятся места."),
    "no_seats": ("Bo'sh joy yo'q. Paydo bo'lishi bilan xabar beraman.",
                 "Свободных мест нет. Сообщу, как только появятся."),
    "fresh": ("🎉 <b>Avtobusda joy ochildi!</b>", "🎉 <b>В автобусе появились места!</b>"),
    "flt_help": ("Bildirishnoma faqat tanlangan shartlarga mos reyslar haqida keladi.\n"
                 "Jo'nash vaqti, narx va joylar sonini bosib, variantlarni almashtiring.",
                 "Уведомления придут только о рейсах, подходящих под условия.\n"
                 "Нажимайте на время, цену и число мест, чтобы переключать варианты."),
}


def T(lg, key, **kw):
    s = TXT[key][1 if lg == "ru" else 0]
    return s.format(**kw) if kw else s


def TA(lg, key, tp, **kw):
    """Transport turiga xos matn bo'lsa — o'sha, bo'lmasa umumiy.
    tp: "rail" / "air" / "bus" (yoki eski usulda True — samolyot)."""
    tp = tp if isinstance(tp, str) else ("air" if tp else "rail")
    table = {"air": TXT_AIR, "bus": TXT_BUS}.get(tp)
    if table and key in table:
        s = table[key][1 if lg == "ru" else 0]
        return s.format(**kw) if kw else s
    return T(lg, key, **kw)


def city(code, lg="uz"):
    return (CITY_RU if lg == "ru" else CITY).get(code, code)


CTYPE_RU = {"o'rindiqli": "Сидячий", "plaskartli": "Плацкарт", "plaskart": "Плацкарт", "kupe": "Купе",
            "sv": "СВ", "lyuks": "Люкс", "umumiy": "Общий"}


def ctype_name(ct, lg="uz"):
    """Saytdagi vagon turi (o'zbekcha keladi) — tanlangan tilda."""
    if lg != "ru":
        return ct
    key = (ct or "").replace("‘", "'").replace("’", "'").replace("ʻ", "'").strip().lower()
    return CTYPE_RU.get(key, ct)


def car_label(o, lg="uz"):
    """'Vagon turi · klass', klass vagon turini takrorlamasa."""
    ct = ctype_name(o["ctype"], lg)
    nice = CLASS_NAMES.get(o["cls"])
    if nice and nm(nice, lg).lower() != ct.lower():
        return f"{ct} · {nm(nice, lg)}"
    if not nice and o.get("cls"):
        return f"{ct} ({o['cls']})"  # nomi noma'lum klass — kodini ko'rsatamiz
    return ct


def nm(name, lg="uz"):
    """Filtr/xizmat turi nomi tanlangan tilda."""
    return NAMES_RU.get(name, name) if lg == "ru" else name


# ================================================================ holat
EV_MAX = int(os.environ.get("EV_MAX", "2500"))   # jurnalda saqlanadigan yozuvlar
FB_MAX = 1000                                      # takliflar qutisi
EV_TEXT = 900                                      # bitta yozuvdagi matn uzunligi


def plain(text):
    """Telegram HTML matnidan oddiy matn."""
    return html.unescape(re.sub(r"<[^>]+>", "", text or "")).strip()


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
        self.ev = []           # jurnal: [{"i", "t", "k": tur, "u": foydalanuvchi, ...}], oxirgi EV_MAX tasi
        self.fbs = []          # takliflar/muammolar qutisi: [{"i", "t", "u", "x": matn, "a": [javoblar], "ok": hal qilingan}]
        self.ev_n = 0
        self.lock = threading.RLock()
        self.wlock = threading.Lock()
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
        self.ev = data.get("ev") or []
        self.fbs = data.get("fbs") or []
        self.ev_n = max([data.get("evn", 0)] + [e["i"] for e in self.ev] + [f["i"] for f in self.fbs])
        log(f"holat yuklandi: {len(self.users)} foydalanuvchi, {len(self.watches)} kuzatuv")

    def save(self):
        with self.lock:
            for u in self.users.values():
                u["ui"] = u["ui"][-60:]
                u["k"] = u["k"][-300:]
            del self.ev[:-EV_MAX]
            del self.fbs[:-FB_MAX]
            text = json.dumps({"v": 2, "n": self.next_id, "users": self.users,
                               "w": self.watches, "stats": self.stats,
                               "ev": self.ev, "fbs": self.fbs, "evn": self.ev_n},
                              ensure_ascii=False, separators=(",", ":"))
        with self.wlock:  # bir nechta oqim bir vaqtda yozmasin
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
                self.event("join", int(uid))
            return u

    def event(self, k, uid=None, **kw):
        """Jurnalga yozuv. x — matn (HTML teglarisiz, qisqartirilgan)."""
        with self.lock:
            self.ev_n += 1
            e = {"i": self.ev_n, "t": iso_now(), "k": k}
            if uid is not None:
                e["u"] = uid
            if "x" in kw:
                kw["x"] = plain(kw["x"])[:EV_TEXT]
            e.update(kw)
            self.ev.append(e)
            if len(self.ev) > EV_MAX + 200:
                del self.ev[:-EV_MAX]
            return e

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
                old_ds, old_rd = w["ds"], w.get("rd") or []
                w["ds"] = [d for d in w["ds"] if d >= t]
                w["rd"] = [d for d in old_rd if d >= t]
                if not w["ds"]:
                    gone.append(dict(w, ds=old_ds, rd=old_rd))
            self.watches = [w for w in self.watches if w["ds"]]
        return gone


def route_name(f, t, lg="uz"):
    return f"{tp_icon(f)} {city(f, lg)} → {city(t, lg)}"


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


def watch_title(w, lg="uz"):
    t = f"{route_name(w['f'], w['t'], lg)}, {dates_label(w['ds'])}"
    if w.get("rd"):
        t += f" ⇄ {dates_label(w['rd'])}"
    return t


def slot_name(code, lg="uz"):
    code = code or ""
    if lg == "ru":
        return SLOTS_RU.get(code, SLOTS_RU[""])
    return next((x[1] for x in TIME_SLOTS if x[0] == code), TIME_SLOTS[0][1])


def filter_summary(fl, trains, lg="uz", air=False):
    parts = []
    if trains:
        parts.append(TA(lg, "fs_trains", air, s=", ".join(trains)))
    if fl.get("ct"):
        parts.append(T(lg, "fs_car", s=", ".join(nm(x, lg) for x in fl["ct"])))
    if fl.get("tm"):
        parts.append(T(lg, "fs_time", s=slot_name(fl["tm"], lg)))
    if fl.get("low"):
        parts.append(T(lg, "fs_low"))
    if fl.get("mx"):
        parts.append(T(lg, "fs_max", s=money(fl["mx"], lg)))
    if (fl.get("mn") or 1) > 1:
        parts.append(T(lg, "fs_min", n=fl["mn"]))
    if fl.get("nolw"):
        parts.append(T(lg, "fs_nolw"))
    return "\n".join(parts)


def short_cls(o, lg="uz"):
    if o.get("bus"):
        return ""
    if o.get("air"):
        return o["ctype"]
    nice = CLASS_NAMES.get(o["cls"])
    return nm(nice, lg) if nice else o["cls"]


def buy_buttons(offs, limit=4, lg="uz"):
    if offs and offs[0].get("air"):  # Silk Avia: bitta havola — sayt qidiruv sahifasi
        return [[url_btn(T(lg, "buy_air"), buy_link(offs[0], lg), "success")]]
    if offs and offs[0].get("bus"):  # avtoticket: har bir sana uchun o'sha kun reyslari sahifasi
        kb, seen = [], []
        for o in offs:
            key = (o.get("f"), o.get("t"), o.get("d"))
            if key in seen or not o.get("d"):
                continue
            seen.append(key)
            dd = date.fromisoformat(o["d"]).strftime("%d.%m")
            kb.append([url_btn(T(lg, "buy_bus", d=dd), buy_link(o, lg), "success")])
            if len(kb) >= min(limit, 2):
                break
        return kb
    kb = []
    for o in offs[:limit]:
        dd = date.fromisoformat(o["d"]).strftime("%d.%m")
        kb.append([url_btn(T(lg, "buy", num=o["num"], cls=short_cls(o, lg), d=dd),
                           buy_link(o, lg), "success")])
    return kb


# ================================================================ bot
class Bot:
    def __init__(self, tg, rail, store, admin, air=None, bus=None):
        self.tg, self.rail, self.store, self.admin = tg, rail, store, admin
        self.air = air or Air()
        self.bus = bus or Bus()
        self.drafts = {}       # foydalanuvchi -> kuzatuv yaratish/tahrirlash jarayoni
        self.modes = {}        # foydalanuvchi -> matn kutilyapti (taklif, e'lon, javob)
        self.backoff = 0
        self.health = {}       # manba -> {"since": ishlamay qolgan vaqt, "err": oxirgi xato, "noted": aytildimi}
        self.rail_note = 0     # poyezd sayti himoyasi haqida adminga aytilgan (boshlangan vaqti)
        self.block_mid = None  # adminga "sayt blokladi" xabari
        self.started = time.time()
        self.last_cycle = (0, 0.0)  # (so'rovlar soni, soniya)
        self.last_bus = (0, 0.0)    # avtobus tsikli
        self.hits = {}         # oddiy spam himoyasi
        self.tg_alive = time.time()  # Telegram tsikli oxirgi marta aylangan payt
        self.old_tg = None   # eski bot (ko'chishdan keyin): OLD_TG_TOKEN
        self.me = ""         # botning username'i (ko'chish xabari uchun)
        self.me_id = 0       # botning ID si: boshqa botdagi xabar raqamlari bilan aralashmasin
        self.moved_at = {}   # eski botda ko'chish xabari oxirgi marta ko'rsatilgan payt
        self.hc_last = 0
        self.bc_busy = False

    def lg(self, uid):
        return self.store.user(uid).get("lg") or "uz"

    def src(self, code):
        """Shahar kodiga qarab manba: aeroport (TAS) — Silk Avia, b1726 — avtoticket, aks holda temir yo'l."""
        return {"air": self.air, "bus": self.bus}.get(kind(code), self.rail)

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
            if self.old_tg and any(x in str(e) for x in ("chat not found", "can't initiate")):
                # yangi botda hali /start bosmagan — xabar eski bot orqali, yangi manzil bilan
                lg = self.lg(uid)
                try:
                    return self.old_tg.send(uid, text + "\n\n" + T(lg, "moved_tail", u=self.me),
                                            (kb or []) + self.moved_kb(lg))["message_id"]
                except RuntimeError as e2:
                    e = e2
            if any(x in str(e) for x in ("blocked", "deactivated", "chat not found")):
                if not u.get("blk"):
                    self.store.event("blk", uid)
                u["blk"] = 1
                log("foydalanuvchi botni bloklagan:", uid)
                return None
            raise
        with self.store.lock:
            u["k"].append(mid)
        return mid

    def moved_kb(self, lg):
        return [[url_btn(T(lg, "b_moved", u=self.me), f"https://t.me/{self.me}", "success")]]

    def touch(self, uid, frm):
        """Foydalanuvchidan (shu botga) xabar keldi. store.lock ichida chaqiriladi."""
        u = self.store.user(uid)
        u["name"] = " ".join(x for x in (frm.get("first_name"), frm.get("last_name")) if x)
        u["un"] = frm.get("username") or ""
        u["last"] = iso_now()
        if u.pop("blk", None):
            self.store.event("unblk", uid)
        if self.me_id and u.get("bt") != self.me_id:
            if u.get("bt") or self.old_tg:
                # boshqa botdan ko'chib kelgan: eski chatdagi xabar raqamlari bu yerda yaroqsiz
                u["ui"], u["k"] = [], []
                for w in self.store.mine(uid):
                    w["m"] = None
            u["bt"] = self.me_id

    def old_loop(self, stop):
        """Eski bot: unga yozgan har kimga yangi manzilni ko'rsatadi (foydalanuvchiga daqiqada bir marta)."""
        while not stop.is_set():
            try:
                for upd in self.old_tg.updates(25):
                    cq = upd.get("callback_query")
                    m = upd.get("message")
                    chat = ((cq or {}).get("message") or m or {}).get("chat") or {}
                    if cq:
                        try:
                            self.old_tg.call("answerCallbackQuery", callback_query_id=cq["id"],
                                             text=f"→ @{self.me}")
                        except Exception:
                            pass
                    if chat.get("type") != "private":
                        continue
                    uid = chat["id"]
                    if time.time() - self.moved_at.get(uid, 0) < 60:
                        continue
                    self.moved_at[uid] = time.time()
                    lg = self.lg(uid) if str(uid) in self.store.users else "uz"
                    try:
                        self.old_tg.send(uid, T(lg, "moved", u=self.me), self.moved_kb(lg))
                    except Exception as e:
                        log("eski bot javobi:", uid, e)
            except Exception as e:
                log("eski bot xato:", e)
                stop.wait(5)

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

    # ------------------------------------------------ 💎 Premium
    def is_prem(self, uid):
        return uid == self.admin or (self.store.user(uid).get("pr") or 0) > time.time()

    def limit(self, uid):
        if uid == self.admin:
            return ADMIN_WATCHES
        return PREM_WATCHES if self.is_prem(uid) else FREE_WATCHES

    def days_limit(self, uid):
        return PREM_DAYS if self.is_prem(uid) else FREE_DAYS

    def prem_until(self, uid, lg):
        ts = self.store.user(uid).get("pr") or 0
        return (datetime.utcfromtimestamp(ts) + timedelta(hours=5)).strftime("%d.%m.%Y")

    def active(self, w):
        """Tekshiriladigan qism: (borish sanalari, qaytish sanalari) yoki None — to'xtatilgan.
        Premium bo'lmasa: faqat birinchi FREE_WATCHES kuzatuv, unda birinchi FREE_DAYS sana."""
        uid = w["u"]
        if self.is_prem(uid):
            return w["ds"], w.get("rd") or []
        first = sorted(x["i"] for x in self.store.mine(uid))[:FREE_WATCHES]
        if w["i"] not in first:
            return None
        return sorted(w["ds"])[:FREE_DAYS], sorted(w.get("rd") or [])[:FREE_DAYS]

    def limit_screen(self, uid):
        lg = self.lg(uid)
        if self.is_prem(uid):
            return self.limit_screen(uid)
        return self.prem_screen(uid, T(lg, "limit_free", n=FREE_WATCHES, pw=PREM_WATCHES) + "\n\n")

    def prem_screen(self, uid, note=""):
        lg = self.lg(uid)
        text = (note + T(lg, "prem_title") + "\n\n"
                + T(lg, "prem_body", fw=FREE_WATCHES, fd=FREE_DAYS, pw=PREM_WATCHES, pd=PREM_DAYS))
        if uid == self.admin:
            text += "\n\n" + T(lg, "prem_status_admin")
        elif self.is_prem(uid):
            text += "\n\n" + T(lg, "prem_status_on", d=self.prem_until(uid, lg))
        kb = [[btn(T(lg, "b_plan", days=dd, stars=stars), f"buy:{k}", "success")] for k, (dd, stars) in PLANS.items()]
        kb.append([btn(T(lg, "b_friends"), "fr", "primary")])
        kb.append([btn(T(lg, "b_back"), "menu")])
        return text, kb

    def ref_link(self, uid):
        return f"https://t.me/{self.me or 'biletkuzatuvchi_bot'}?start=r{uid}"

    def friends_screen(self, uid, note=""):
        lg = self.lg(uid)
        u = self.store.user(uid)
        link = self.ref_link(uid)
        text = (note + T(lg, "fr_title") + "\n\n"
                + T(lg, "fr_body", link=link, n=u.get("fr", 0), t=u.get("frt", 0)))
        share = "https://t.me/share/url?" + urllib.parse.urlencode({"url": link, "text": T(lg, "share_text")})
        kb = [[url_btn(T(lg, "b_share"), share, "primary")]]
        kb += [[btn(T(lg, "b_fr_plan", days=PLANS[k][0], need=need), f"frx:{k}",
                    "success" if u.get("fr", 0) >= need else None)] for k, need in FRIEND_PLANS.items()]
        kb.append([btn(T(lg, "b_back"), "prem")])
        return text, kb

    def friend_joined(self, uid):
        """Taklif bilan kelgan yangi foydalanuvchi til tanladi — taklif qilganga 1 do'st."""
        u = self.store.user(uid)
        ref = u.get("ref")
        if not ref or u.get("refok") or str(ref) not in self.store.users or ref == uid:
            return
        u["refok"] = 1
        self.store.event("ref", ref, f=uid)
        r = self.store.user(ref)
        r["fr"] = r.get("fr", 0) + 1
        r["frt"] = r.get("frt", 0) + 1
        self.store.bump("ref")
        log("taklif:", ref, "->", uid)
        try:
            self.send_note(ref, T(self.lg(ref), "fr_new", n=r["fr"]), [[btn(T(self.lg(ref), "b_friends"), "fr", "primary")]])
        except Exception as e:
            log("taklif xabari:", e)

    def redeem(self, uid, plan):
        lg = self.lg(uid)
        need = FRIEND_PLANS[plan]
        with self.store.lock:
            u = self.store.user(uid)
            have = u.get("fr", 0)
            if have < need:
                return self.friends_screen(uid, T(lg, "fr_short", k=need - have) + "\n\n")
            days = PLANS[plan][0]
            u["fr"] = have - need
            u["pr"] = max(time.time(), u.get("pr") or 0) + days * 86400
            u.pop("prs", None)
            u.pop("pre", None)
            self.store.bump("frx")
            self.store.event("frx", uid, d=days, n=need)
        self.store.save()
        return self.main_menu(uid, T(lg, "fr_got", days=days, d=self.prem_until(uid, lg)) + "\n\n")

    def send_invoice(self, uid, plan):
        lg = self.lg(uid)
        days, stars = PLANS[plan]
        res = self.tg.call("sendInvoice", chat_id=uid, title=T(lg, "inv_title", days=days),
                           description=T(lg, "inv_desc", pw=PREM_WATCHES, pd=PREM_DAYS),
                           payload=f"{plan}:{uid}", currency="XTR",
                           prices=[{"label": T(lg, "inv_title", days=days), "amount": stars}])
        with self.store.lock:
            self.store.user(uid)["ui"].append(res["message_id"])

    def on_precheckout(self, q):
        """To'lovdan oldingi tekshiruv: 10 soniya ichida javob berish shart."""
        plan, _, who = (q.get("invoice_payload") or "").partition(":")
        good = (plan in PLANS and q.get("currency") == "XTR" and q.get("total_amount") == PLANS[plan][1]
                and who == str((q.get("from") or {}).get("id")))
        p = {"pre_checkout_query_id": q["id"], "ok": good}
        if not good:
            p["error_message"] = "Tarif eskirgan — /start bosib qayta urinib ko'ring."
        self.tg.call("answerPreCheckoutQuery", **p)

    def on_paid(self, uid, sp):
        """Muvaffaqiyatli to'lov: Premium muddatini uzaytiradi."""
        plan = (sp.get("invoice_payload") or "").partition(":")[0]
        days = PLANS.get(plan, (0, 0))[0]
        stars = int(sp.get("total_amount") or 0)
        with self.store.lock:
            u = self.store.user(uid)
            base = max(time.time(), u.get("pr") or 0)
            u["pr"] = base + days * 86400
            u.pop("prs", None)
            u.pop("pre", None)
            u.setdefault("pay", []).append({"t": iso_now(), "p": plan, "s": stars,
                                            "c": sp.get("telegram_payment_charge_id", "")})
            self.store.bump("pay")
            self.store.bump("st", stars)
            self.store.event("pay", uid, s=stars, d=days, p=plan)
        self.store.save()
        lg = self.lg(uid)
        log("TO'LOV:", uid, plan, stars, "yulduz")
        self.send_note(uid, T(lg, "paid", d=self.prem_until(uid, lg), pw=PREM_WATCHES, pd=PREM_DAYS))
        self.send_ui(uid, *self.main_menu(uid))
        if uid != self.admin:
            u = self.store.user(uid)
            who = html.escape(u.get("name") or "") + (f" @{u['un']}" if u.get("un") else "")
            try:
                self.tg.send(self.admin, f"💰 <b>To'lov:</b> {stars} ⭐ — {days} kun\n{who} (<code>{uid}</code>)\n"
                                         f"Premium: {self.prem_until(uid, 'uz')} gacha")
            except Exception as e:
                log("admin to'lov xabari:", e)

    def prem_tick(self):
        """Premium tugashidan 1 kun oldin eslatma va tugaganda xabar (har biri bir marta)."""
        now = time.time()
        for uid_s, u in list(self.store.users.items()):
            pr = u.get("pr") or 0
            if not pr or u.get("blk"):
                continue
            uid = int(uid_s)
            lg = u.get("lg") or "uz"
            kb = [[btn(T(lg, "b_plan", days=dd, stars=stars), f"buy:{k}", "success")]
                  for k, (dd, stars) in PLANS.items()]
            try:
                if now < pr <= now + 86400 and u.get("prs") != pr:
                    u["prs"] = pr
                    self.send_note(uid, T(lg, "prem_soon", d=self.prem_until(uid, lg)), kb)
                elif pr <= now and u.get("pre") != pr:
                    u["pre"] = pr
                    self.store.event("pexp", uid)
                    if self.store.mine(uid):
                        self.send_note(uid, T(lg, "prem_end", n=FREE_WATCHES, d=FREE_DAYS), kb)
            except Exception as e:
                log("premium eslatma:", uid, e)

    def gift_existing(self):
        """Premium chiqqan kuni: mavjud foydalanuvchilarga GIFT_DAYS kun sovg'a (bir marta)."""
        st = self.store
        if st.stats.get("gift"):
            return 0
        n = 0
        with st.lock:
            for uid_s, u in st.users.items():
                if int(uid_s) != self.admin and not u.get("pr"):
                    u["pr"] = time.time() + GIFT_DAYS * 86400
                    u["gift"] = 1
                    n += 1
            st.stats["gift"] = n or 1
        st.save()
        log("premium sovg'a:", n, "foydalanuvchiga", GIFT_DAYS, "kun")
        return n

    def admin_cmd(self, text, by="bot"):
        """/premium <id> <kun> — Premium berish (0 — olib qo'yish); /refund <id> — oxirgi to'lovni qaytarish."""
        parts = text.split()
        try:
            uid = int(parts[1])
        except (IndexError, ValueError):
            return "Format: /premium &lt;id&gt; &lt;kun&gt;  yoki  /refund &lt;id&gt;"
        if str(uid) not in self.store.users:
            return f"Foydalanuvchi topilmadi: {uid}"
        u = self.store.user(uid)
        if parts[0] == "/premium":
            try:
                days = int(parts[2]) if len(parts) > 2 else 30
            except ValueError:
                return "Kun soni raqam bo'lsin"
            with self.store.lock:
                u["pr"] = (max(time.time(), u.get("pr") or 0) + days * 86400) if days > 0 else 0
                u.pop("prs", None)
                u.pop("pre", None)
                self.store.event("prem", uid, d=days, by=by)
            self.store.save()
            return (f"✅ {uid}: Premium {self.prem_until(uid, 'uz')} gacha" if days > 0
                    else f"✅ {uid}: Premium olib qo'yildi")
        pays = [x for x in u.get("pay") or [] if x.get("c") and not x.get("r")]
        if len(parts) > 2:  # aniq to'lov: /refund <id> <charge_id>
            pays = [x for x in pays if x["c"] == parts[2]]
        if not pays:
            return f"{uid}: qaytariladigan to'lov yo'q"
        last = pays[-1]
        try:
            self.tg.call("refundStarPayment", user_id=uid, telegram_payment_charge_id=last["c"])
        except Exception as e:
            return f"⚠️ Qaytarib bo'lmadi: {html.escape(str(e))}"
        with self.store.lock:
            last["r"] = 1
            last["rt"] = iso_now()
            days = PLANS.get(last.get("p"), (0, 0))[0]
            u["pr"] = max(0, (u.get("pr") or 0) - days * 86400)
            self.store.bump("st", -int(last.get("s") or 0))
            self.store.event("rfd", uid, s=int(last.get("s") or 0), d=days, by=by)
        self.store.save()
        return f"↩️ {uid}: {last.get('s')} ⭐ qaytarildi, Premium {days} kunga qisqardi"

    # ------------------------------------------------ ekranlar
    def main_menu(self, uid, note=""):
        lg = self.lg(uid)
        mine = self.store.mine(uid)
        kb = [[btn(T(lg, "b_new"), "new", "success")],
              [btn(T(lg, "b_quick"), "qs")]]
        kb += [[btn(("" if self.active(w) else "⏸ ") + watch_title(w, lg), f"w:{w['i']}",
                    "primary" if self.active(w) else None)] for w in mine]
        kb.append(([btn(T(lg, "b_checkall"), "chk")] if mine else []) + [btn(T(lg, "b_more"), "more")])
        kb.insert(-1, [btn(T(lg, "b_prem"), "prem", None if self.is_prem(uid) else "primary")])
        prem = (T(lg, "prem_on_line", d=self.prem_until(uid, lg)) + "\n"
                if uid != self.admin and self.is_prem(uid) else "")
        text = (note + T(lg, "title") + "\n" + T(lg, "intro") + "\n\n" + prem
                + (T(lg, "n_watches", n=len(mine)) if mine else T(lg, "no_watches")))
        return text, kb

    def favs(self, uid, n=3, tp=None):
        """Tez-tez tanlangan yo'nalishlar: [(f, t)], ko'pi bilan n ta; tp berilsa — faqat shu transport."""
        fav = self.store.user(uid).get("fav") or {}
        items = []
        for key, (cnt, last) in fav.items():
            f, _, t = key.partition("-")
            if f in CITY and t in CITY and f != t and (tp is None or kind(f) == tp):
                items.append((cnt, last, f, t))
        items.sort(key=lambda x: (x[0], x[1]), reverse=True)  # ko'p ishlatilgan, keyin yangi
        return [(f, t) for _, _, f, t in items[:n]]

    def bump_fav(self, uid, f, t):
        with self.store.lock:
            fav = self.store.user(uid).setdefault("fav", {})
            cnt = (fav.get(f"{f}-{t}") or [0, ""])[0]
            fav[f"{f}-{t}"] = [cnt + 1, iso_now()]
            if len(fav) > 12:  # eng kam ishlatilganini unutamiz
                drop = min(fav.items(), key=lambda kv: (kv[1][0], kv[1][1]))[0]
                fav.pop(drop, None)

    def more_menu(self, uid):
        lg = self.lg(uid)
        kb = [[btn(T(lg, "b_prem"), "prem", "primary")],
              [btn(T(lg, "b_feedback"), "fb")],
              [btn(T(lg, "b_help"), "help")],
              [btn(T(lg, "b_lang"), "lang")]]
        if self.favs(uid):
            kb.append([btn(T(lg, "b_fav_clear"), "fav_clr")])
        if uid == self.admin:  # admin bo'limi faqat o'zbekcha
            kb.append([btn("📊 Statistika", "stats"), btn("📣 E'lon yuborish", "bc")])
            if WEBAPP_URL.startswith("https://"):
                kb.append([{"text": "📈 Batafsil statistika (mini app)", "web_app": {"url": WEBAPP_URL}}])
        kb.append([btn(T(lg, "b_back"), "menu")])
        return T(lg, "more_title"), kb

    def help_screen(self, uid):
        lg = self.lg(uid)
        text = T(lg, "help", d=self.days_limit(uid), low=LOW_N, n=self.limit(uid))
        return text, [[btn(T(lg, "b_new"), "new", "success")], [btn(T(lg, "b_back"), "more")]]

    def lang_menu(self):
        return (T("uz", "choose_lang"),
                [[btn("🇺🇿 O'zbekcha", "lang:uz", "primary"), btn("🇷🇺 Русский", "lang:ru", "primary")]])

    def city_menu(self, uid, title, prefix, exclude=None):
        lg = self.lg(uid)
        d = self.drafts.get(uid) or {}
        tp = kind(exclude) if prefix == "to" else (d.get("tp") or "rail")
        kb = []
        if prefix == "from":  # transport turi: poyezd (asosiy), samolyot yoki avtobus
            kb.append([btn(("✅ " if tp == x else "") + T(lg, f"tp_{x}"), f"tp:{x}", "primary" if tp == x else None)
                       for x in ("rail", "air", "bus")])
        favs = self.favs(uid, 2, tp) if prefix == "from" else []
        if favs:  # tez-tez tanlanganlar eng tepada: bir bosishda ikkala shahar
            kb += [[btn(f"⭐ {route_name(f, t, lg)}", f"fav:{f}:{t}", "primary")] for f, t in favs]
            title += "\n<i>" + T(lg, "fav_hint") + "</i>"
        if tp != "rail":
            title += "\n" + T(lg, f"{tp}_note")
        if tp == "bus":
            reg = next((r for r in BUS_REGIONS if r[0] == d.get("breg")), None)
            if reg:  # tanlangan viloyatning tuman va shaharlari
                title += "\n\n" + T(lg, "bus_pick", r=reg[2] if lg == "ru" else reg[1])
                cities = [f"b{c}" for c, _, _ in reg[3] if f"b{c}" != exclude]
                kb += [[btn(city(c, lg), f"{prefix}:{c}") for c in cities[i:i + 3]]
                       for i in range(0, len(cities), 3)]
                kb.append([btn(T(lg, "b_regions"), f"breg:{prefix}:")])
                return title, kb
            regs = [r for r in BUS_REGIONS if any(f"b{c}" != exclude for c, _, _ in r[3])]
            kb += [[btn(r[2] if lg == "ru" else r[1], f"breg:{prefix}:{r[0]}") for r in regs[i:i + 2]]
                   for i in range(0, len(regs), 2)]
            kb.append([btn(T(lg, "b_back"), "back")])
            return title, kb
        cities = [c for _, c in {"air": AIRPORTS}.get(tp, CITIES) if c != exclude]
        kb += [[btn(city(c, lg), f"{prefix}:{c}") for c in cities[i:i + 2]]
               for i in range(0, len(cities), 2)]
        kb.append([btn(T(lg, "b_back"), "back")])
        return title, kb

    def city_screen(self, uid, prefix):
        """"Qayerdan?" yoki "Qayerga?" ekrani — joriy qoralama bo'yicha."""
        lg = self.lg(uid)
        d = self.drafts[uid]
        if prefix == "from":
            return self.city_menu(uid, TA(lg, "from_q", d.get("tp") or "rail"), "from")
        return self.city_menu(uid, T(lg, "to_q", c=f"{tp_icon(d['f'])} {city(d['f'], lg)}"), "to",
                              exclude=d["f"])

    def qcal_menu(self, uid):
        """Tezkor qidiruv uchun bitta sana: tez tugmalar + kalendar."""
        lg = self.lg(uid)
        d = self.drafts[uid]
        y, m = d["ym"]
        td = today()
        quick = [btn(f"{T(lg, k)} {(td + timedelta(days=i)).strftime('%d.%m')}",
                     f"qd:{(td + timedelta(days=i)).isoformat()}", "primary")
                 for i, k in enumerate(("today", "tomorrow", "after"))]
        month = (MONTHS_RU if lg == "ru" else MONTHS)[m]
        kb = [quick,
              [btn("◀️", "cal:-1"), btn(f"{month} {y}", "noop"), btn("▶️", "cal:1")],
              [btn(x, "noop") for x in WEEKDAYS[lg]]]
        for week in calendar.monthcalendar(y, m):
            row = []
            for day in week:
                if day == 0:
                    row.append(btn(" ", "noop"))
                    continue
                dd = date(y, m, day)
                row.append(btn("·", "noop") if dd < td else btn(str(day), f"qd:{dd.isoformat()}"))
            kb.append(row)
        kb.append([btn(T(lg, "b_back"), "back")])
        return T(lg, "q_date", r=route_name(d["f"], d["t"], lg)), kb

    def quick_screen(self, uid):
        """Tanlangan sanada hozir qaysi poyezdlarda joy bor."""
        lg = self.lg(uid)
        d = self.drafts[uid]
        ds = d["qd"]
        dd = date.fromisoformat(ds)
        head = T(lg, "q_head", r=route_name(d["f"], d["t"], lg),
                 d=f"{dd.strftime('%d.%m.%Y')}, {WEEKDAYS_FULL[lg][dd.weekday()]}")
        prev, nxt = dd - timedelta(days=1), dd + timedelta(days=1)
        nav = [btn(f"◀️ {prev.strftime('%d.%m')}", f"qd:{prev.isoformat()}") if prev >= today()
               else btn("·", "noop"),
               btn(T(lg, "b_q_cal"), "q_cal"),
               btn(f"{nxt.strftime('%d.%m')} ▶️", f"qd:{nxt.isoformat()}")]
        trains = None
        tk = kind(d["f"])
        air, bus = tk == "air", tk == "bus"
        if tk != "rail" or not (self.backoff or (self.rail_locked() and self.rail.locked())):  # sayt bloklagan paytda so'rov yubormaymiz
            try:
                trains = self.src(d["f"]).trains(d["f"], d["t"], ds, max_age=30)
            except RailLocked:
                pass
            except Exception as e:
                log("tezkor qidiruv xato:", repr(e)[:120])
        if trains is None:
            err = "q_rail_locked" if tk == "rail" and self.rail_locked() else "q_err"
            kb = [[btn(T(lg, "b_retry"), f"qd:{ds}", "primary")], nav, [btn(T(lg, "b_menu"), "menu")]]
            if err == "q_rail_locked":
                kb.insert(0, [url_btn(T(lg, "b_site_check"), rail_search_link(d["f"], d["t"], ds, lg))])
            return head + "\n\n" + T(lg, err), kb
        trains = sorted(trains, key=lambda t: (t.get("departureDate") or "")[-5:])
        d["qtrains"] = trains
        groups = {}
        for o in offers(trains).values():
            groups.setdefault(o["num"], []).append(o)
        blocks, full, shown = [], [], []
        for t in trains:
            num = t["number"]
            offs = groups.get(num)
            if not offs:
                full.append(num[:5] if bus else num)
                continue
            dep, arv = t.get("departureDate") or "", t.get("arrivalDate") or ""
            plus = " (+1)" if dep[:10] and arv[:10] and dep[:10] != arv[:10] else ""
            if bus:  # reys "raqami" — vaqt va yo'nalish; bitta qatorda joy soni ham
                o = offs[0]
                blocks.append(f"🚌 <b>{dep[-5:]} → {arv[-5:]}{plus}</b> {html.escape(num[6:], quote=False)}\n"
                              f"   • <b>{T(lg, 'q_seats', n=o['n'])}</b> · {money(o['price'], lg)}"
                              + (f" · <i>{html.escape(t['brand'], quote=False)}</i>" if t.get("brand") else ""))
                shown.append((num, dep[-5:]))
                continue
            lines = [f"{'✈️' if air else '🚆'} <b>{html.escape(num, quote=False)}</b> "
                     f"{html.escape(t.get('brand') or '', quote=False)} · {dep[-5:]} → {arv[-5:]}{plus}"]
            for o in sorted(offs, key=lambda o: o["price"] or 0):
                seats = air_seats(o, lg, short=True) if air else T(lg, 'q_seats', n=o['n'])
                lines.append(f"   • {html.escape(car_label(o, lg), quote=False)}: "
                             f"<b>{seats}</b> · {money(o['price'], lg)}")
            blocks.append("\n".join(lines))
            shown.append((num, dep[-5:]))
        body, used, cut = [], len(head) + 400, 0
        for b in blocks:
            if used + len(b) > 3500:
                cut += 1
                continue
            body.append(b)
            used += len(b) + 2
        text = head + "\n\n"
        if not trains:
            text += TA(lg, "q_notrains", tk)
        elif not blocks:
            text += TA(lg, "q_none", tk)
        else:
            text += "\n\n".join(body)
            if cut:
                text += "\n\n" + TA(lg, "q_more", tk, n=cut)
        if full and blocks:
            text += "\n\n<i>" + T(lg, "q_full", s=", ".join(full[:8]) + (" …" if len(full) > 8 else "")) + "</i>"
        text += "\n\n" + TA(lg, "q_hint_some" if blocks else "q_hint_none", tk)
        text += "\n" + T(lg, "q_time", t=now_str())
        if air:
            kb = [[url_btn(T(lg, "buy_air"), buy_link({"f": d["f"]}, lg), "success")]] if shown else []
        elif bus:
            kb = ([[url_btn(T(lg, "buy_bus", d=dd.strftime("%d.%m")),
                            buy_link({"f": d["f"], "t": d["t"], "d": ds}, lg), "success")]] if shown else [])
        else:
            kb = [[url_btn(T(lg, "buy_tr", num=num, t=tm),
                           buy_link({"d": ds, "f": d["f"], "t": d["t"], "num": num}, lg), "success")]
                  for num, tm in shown[:3]]
        kb.append([btn(T(lg, "b_q_watch"), "q_watch", "primary" if blocks else "success")])
        kb.append(nav)
        kb.append([btn(T(lg, "b_reverse"), "q_rev"), btn(T(lg, "b_menu"), "menu")])
        return text, kb

    def calendar_menu(self, uid):
        lg = self.lg(uid)
        d = self.drafts[uid]
        ret = d["step"] == "rdates"
        sel = d["rdates" if ret else "dates"]
        y, m = d["ym"]
        first = today()
        if ret and d["dates"]:
            first = max(first, date.fromisoformat(min(d["dates"])))
        month = (MONTHS_RU if lg == "ru" else MONTHS)[m]
        kb = [[btn("◀️", "cal:-1"), btn(f"{month} {y}", "noop"), btn("▶️", "cal:1")],
              [btn(x, "noop") for x in WEEKDAYS[lg]]]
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
                    row.append(btn(f"▶{day}", f"day:{dd.isoformat()}", "primary"))
                elif dd.isoformat() in sel:
                    row.append(btn(f"✅{day}", f"day:{dd.isoformat()}", "success"))
                else:
                    row.append(btn(str(day), f"day:{dd.isoformat()}"))
            kb.append(row)
        if d.get("rng"):
            kb.append([btn(T(lg, "b_rng_b" if d.get("anchor") else "b_rng_a"), "rng", "primary")])
        else:
            kb.append([btn(T(lg, "b_rng"), "rng")])
        if sel:
            kb.append([btn(T(lg, "b_next", n=len(sel)), "rdates_ok" if ret else "dates_ok", "success")])
            kb.append([btn(T(lg, "b_clear"), "day_clear", "danger")])
        kb.append([btn(T(lg, "b_back"), "back")])
        route = route_name(d["t"], d["f"], lg) if ret else route_name(d["f"], d["t"], lg)
        text = (f"<b>{T(lg, 'ret_prefix') if ret else '📅 '}{route}</b>\n"
                + T(lg, "cal_help", n=self.days_limit(uid))
                + ("\n\n" + T(lg, "selected", s=dates_label(sel)) if sel else ""))
        if d.get("warn"):
            text += f"\n\n⚠️ {d.pop('warn')}"
        return text, kb

    def trains_menu(self, uid):
        lg = self.lg(uid)
        d = self.drafts[uid]
        kb = []
        for t in d["trains"]:
            num = t["number"]
            on = num in d["sel"]
            if t.get("bus"):  # raqamda vaqt va yo'nalish bor
                label = f"🚌 {num} → {t['arrivalDate'][-5:]}"
            else:
                label = (f"{'✈️' if t.get('air') else '🚆'} {num} ({t.get('brand') or ''}) "
                         f"({t['departureDate'][-5:]} → {t['arrivalDate'][-5:]})")
            kb.append([btn(("✅ " if on else "") + label, f"tr:{num}", "primary" if on else None)])
        if d["trains"]:
            kb.append([btn(T(lg, "b_all") if len(d["sel"]) < len(d["trains"]) else T(lg, "b_none"),
                           "tr_all")])
        tk = kind(d["f"])
        kb.append([btn(TA(lg, "b_filters", tk), "flt")])
        if d["rdates"]:
            kb.append([btn(T(lg, "b_ret_edit", d=dates_label(d["rdates"])), "ret"),
                       btn("❌", "ret_del", "danger")])
        else:
            kb.append([btn(T(lg, "b_ret"), "ret")])
        kb.append([btn(T(lg, "b_save") if d.get("edit") else T(lg, "b_start"), "go", "success")])
        kb.append([btn(T(lg, "b_back"), "back")])
        fs = filter_summary(d["fl"], [], lg, tk)
        text = (f"<b>{route_name(d['f'], d['t'], lg)}</b> — {dates_label(d['dates'])}\n"
                + (T(lg, "pair_note", d=dates_label(d["rdates"])) if d["rdates"] else "")
                + "\n" + TA(lg, "pick_trains", tk)
                + (f"\n\n{fs}" if fs else ""))
        if not d["trains"]:
            text += "\n\n" + TA(lg, "no_trains", tk)
        return text, kb

    def filter_menu(self, uid):
        lg = self.lg(uid)
        fl = self.drafts[uid]["fl"]
        ct = fl.get("ct", [])
        types = [btn(("✅ " if n in ct else "") + nm(n, lg), f"fc:{n}", "primary" if n in ct else None)
                 for n, _ in CAR_TYPES]
        lowmsg = not fl.get("nolw")
        tk = kind(self.drafts[uid].get("f"))
        kb = [] if tk != "rail" else [types[0:3], types[3:5]]
        kb += [[btn(T(lg, "b_time", s=slot_name(fl.get("tm"), lg)), "fl_tm", "primary" if fl.get("tm") else None)]]
        if tk == "rail":
            kb += [[btn(("✅ " if fl.get("low") else "") + T(lg, "b_low"), "fl_low",
                        "primary" if fl.get("low") else None)]]
        kb += [[btn(T(lg, "b_maxp", s=money(fl["mx"], lg) if fl.get("mx") else T(lg, "nolimit")), "fl_mx",
                   "primary" if fl.get("mx") else None)],
              [btn(T(lg, "b_minn", n=fl.get("mn") or 1), "fl_mn", "primary" if (fl.get("mn") or 1) > 1 else None)],
              [btn(("✅ " if lowmsg else "❌ ") + T(lg, "b_lowmsg", n=LOW_N), "fl_lw")],
              [btn(T(lg, "b_freset"), "fl_reset", "danger"), btn(T(lg, "b_done"), "flt_back", "success")]]
        return "⚙️ " + TA(lg, "flt_help", tk), kb

    def card(self, w, cur=None, err=None, head=""):
        lg = self.lg(w["u"])
        text = head + f"<b>{T(lg, 'watch')}: {watch_title(w, lg)}</b>\n"
        act = self.active(w) if w.get("i") else (w["ds"], w.get("rd") or [])
        if act is None:
            text += T(lg, "paused", n=FREE_WATCHES) + "\n"
        elif len(act[0]) < len(w["ds"]) or len(act[1]) < len(w.get("rd") or []):
            text += T(lg, "paused_days", n=FREE_DAYS) + "\n"
        tk = kind(w["f"])
        air = tk == "air"
        if tk == "rail" and self.rail_locked():
            text += T(lg, "rail_locked") + "\n"
        fs = filter_summary(w.get("fl") or {}, w.get("tr") or [], lg, tk)
        if fs:
            text += fs + "\n"
        if w.get("rd"):
            text += T(lg, "pair_only") + "\n"
        text += "\n"
        offs = []
        if err:
            text += f"⚠️ {html.escape(err)}\n"
        elif cur is not None:
            fw = [o for o in cur.values() if o["leg"] == "F"]
            rw = [o for o in cur.values() if o["leg"] == "R"]
            if air:  # samolyotda eng arzoni birinchi
                fw.sort(key=lambda o: o["price"] or 0)
                rw.sort(key=lambda o: o["price"] or 0)
            if not cur:
                text += TA(lg, "no_seats", tk)
            else:
                parts = []
                for title, legs in ((T(lg, "go"), fw), (T(lg, "back_leg"), rw)):
                    if not w.get("rd") and legs is rw:
                        continue
                    body = "\n\n".join(offer_text(o, lg) for o in legs[:5]) or T(lg, "no_seat_short")
                    if len(legs) > 5:
                        body += "\n\n" + T(lg, "more_n", n=len(legs) - 5)
                    parts.append((title + "\n" if w.get("rd") else "") + body)
                text += "\n\n".join(parts)
                if fw and (rw or not w.get("rd")):
                    offs = fw[:1] + rw[:1] if w.get("rd") else fw[:2]
        text += "\n\n<i>" + T(lg, "updated", t=now_str()) + "</i>"
        site = (buy_link({"f": w["f"]}, lg) if air else
                buy_link({"f": w["f"], "t": w["t"], "d": min(w["ds"]) if w.get("ds") else ""}, lg)
                if tk == "bus" else buy_home(lg))
        lbl = "b_site"
        if tk == "rail":
            days = sorted(d for d in w.get("ds") or [] if d >= today().isoformat())
            if days:
                site = rail_search_link(w["f"], w["t"], days[0], lg)
            if self.rail_locked():
                lbl = "b_site_check"
        kb = buy_buttons(offs, 2, lg) or [[url_btn(T(lg, lbl), site)]]
        kb += [[btn(T(lg, "b_refresh"), f"ref:{w['i']}", "primary"), btn(T(lg, "b_edit"), f"edit:{w['i']}")],
               [btn(T(lg, "b_reverse"), f"rev:{w['i']}")],
               [btn(T(lg, "b_stop"), f"stop:{w['i']}", "danger"), btn(T(lg, "b_menu"), "menu")]]
        return text, kb

    def stop_confirm(self, uid, w):
        lg = self.lg(uid)
        return (T(lg, "stop_q", w=watch_title(w, lg)),
                [[btn(T(lg, "b_stop_yes"), f"stopy:{w['i']}", "danger")],
                 [btn(T(lg, "b_stop_no"), f"w:{w['i']}")]])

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
        ru = sum(1 for u in st.users.values() if u.get("lg") == "ru")
        n, secs = self.last_cycle
        up = int(time.time() - self.started)
        lines = [
            "📊 <b>Statistika</b>",
            "",
            f"👥 Foydalanuvchilar: <b>{len(st.users)}</b> (bugun yangi: {day.get('nu', 0)}, "
            f"7 kunda faol: {active}, ruscha: {ru})",
            f"🔎 Faol kuzatuvlar: <b>{len(st.watches)}</b> ({len(owners)} kishida, "
            f"🚆 {sum(1 for w in st.watches if kind(w['f']) == 'rail')}, "
            f"✈️ {sum(1 for w in st.watches if kind(w['f']) == 'air')}, "
            f"🚌 {sum(1 for w in st.watches if kind(w['f']) == 'bus')})",
            f"💎 Premium: <b>{sum(1 for k, u in st.users.items() if int(k) != self.admin and (u.get('pr') or 0) > time.time())}</b> "
            f"kishi; to'lovlar: bugun {day.get('pay', 0)}, jami {tot.get('pay', 0)}; "
            f"tushum: bugun {day.get('st', 0)} ⭐, jami {tot.get('st', 0)} ⭐",
            f"🎁 Takliflar: bugun {day.get('ref', 0)}, jami {tot.get('ref', 0)}; "
            f"Premium'ga almashtirilgan: {tot.get('frx', 0)} marta",
            f"🎉 Bilet xabarlari: bugun {day.get('nt', 0)}, jami {tot.get('nt', 0)}",
            f"⏳ \"Joy kam qoldi\": bugun {day.get('lw', 0)}, jami {tot.get('lw', 0)}",
            f"💬 Takliflar: bugun {day.get('fb', 0)}, jami {tot.get('fb', 0)}",
            f"🔍 Tezkor qidiruvlar: bugun {day.get('qs', 0)}, jami {tot.get('qs', 0)}",
            f"🌐 Saytga so'rovlar: bugun {day.get('rq', 0)}, jami {tot.get('rq', 0)}",
            f"🚫 Sayt bloklashi (429): bugun {day.get('bl', 0)}, jami {tot.get('bl', 0)}",
            f"⏱ So'nggi aylanish: {n} so'rov, {secs:.1f} s",
            f"🚌 Avtobus aylanishi: {self.last_bus[0]} sahifa, {self.last_bus[1]:.1f} s",
            f"🤖 Shu nusxa ishlayapti: {up // 3600} soat {up % 3600 // 60} daqiqa",
        ]
        if top:
            lines += ["", "🏆 <b>Mashhur yo'nalishlar</b>"]
            lines += [f"{i + 1}. {r} — {c}" for i, (r, c) in enumerate(top)]
        if newest:
            lines += ["", "🆕 <b>Oxirgi foydalanuvchilar</b>"]
            for uid, u in newest:
                name = html.escape(u.get("name") or uid)
                un = f" @{html.escape(u['un'])}" if u.get("un") else ""
                cnt = len(st.mine(int(uid)))
                blk = " (bloklagan)" if u.get("blk") else ""
                lines.append(f"• {name}{un} — {cnt} kuzatuv, {u.get('since', '')[:10]}{blk}")
        lines.append(f"\n<i>{now_str()}</i>")
        kb = [[btn("🔄 Yangilash", "stats", "primary")], [btn("⬅️ Orqaga", "more")]]
        return "\n".join(lines), kb

    # ------------------------------------------------ matn kiritish (taklif, e'lon, javob)
    def ask_input(self, uid, mid, mode, text, cancel="more"):
        lg = self.lg(uid)
        self.drafts.pop(uid, None)
        self.modes[uid] = dict(mode, back=cancel)
        self.show(uid, None if self.is_note(uid, mid) else mid,
                  (text, [[btn(T(lg, "b_cancel"), "inp_x", "danger")]]))

    def who(self, uid):
        u = self.store.user(uid)
        name = html.escape(u.get("name") or str(uid))
        un = f" @{html.escape(u['un'])}" if u.get("un") else ""
        return f"{name}{un} (<code>{uid}</code>, {u.get('lg') or 'uz'})"

    def on_input(self, uid, mode, text):
        lg = self.lg(uid)
        body = html.escape(text[:3500])
        m = mode["m"]
        if m == "fb":
            u = self.store.user(uid)
            fb = u.get("fb") or {}
            if fb.get("d") != today().isoformat():
                fb = {"d": today().isoformat(), "n": 0}
            if fb["n"] >= 5:
                self.send_ui(uid, *self.main_menu(uid, T(lg, "fb_limit")))
                return
            fb["n"] += 1
            u["fb"] = fb
            self.store.bump("fb")
            with self.store.lock:
                e = self.store.event("fb", uid, x=text)
                self.store.fbs.append({"i": e["i"], "t": e["t"], "u": uid, "x": plain(text)[:3500], "a": [], "ok": 0})
            self.send_note(self.admin, f"💬 <b>Taklif / muammo</b>\nKimdan: {self.who(uid)}\n\n{body}",
                           [[btn("↩️ Javob yozish", f"reply:{uid}", "primary")]])
            self.send_ui(uid, *self.main_menu(uid, T(lg, "fb_sent")))
        elif m == "reply" and uid == self.admin:
            ok = self.reply_to(mode["to"], text)
            note = "✅ Javob yuborildi.\n\n" if ok else "⚠️ Yuborilmadi: foydalanuvchi botni bloklagan.\n\n"
            self.send_ui(uid, *self.main_menu(uid, note))
        elif m == "bc" and uid == self.admin:
            n = sum(1 for u in self.store.users.values() if not u.get("blk"))
            self.modes[uid] = {"m": "bc_ready", "text": body}
            self.send_ui(uid, f"📣 <b>E'lon ko'rinishi</b>\n\n📣 <b>E'lon</b>\n\n{body}\n\n"
                              f"<i>{n} ta foydalanuvchiga yuboriladi.</i>",
                         [[btn(f"✅ Yuborish ({n} kishiga)", "bc_send", "success")],
                          [btn("✏️ Qayta yozish", "bc"), btn("❌ Bekor qilish", "bc_x", "danger")]])

    def reply_to(self, to, text, fb_id=None, by="bot"):
        """Admin foydalanuvchiga yozadi (taklifga javob yoki oddiy xabar). Javob takliflar qutisiga ham yoziladi."""
        ok = bool(self.send_note(to, T(self.lg(to), "admin_reply", t=html.escape(text[:3500]))))
        with self.store.lock:
            self.store.event("rep", to, x=text, ok=int(ok), by=by)
            if ok:
                open_fb = [f for f in self.store.fbs if f["u"] == to and (fb_id is None and not f["ok"] or f["i"] == fb_id)]
                if open_fb:
                    f = open_fb[-1] if fb_id is None else open_fb[0]
                    f["a"].append({"t": iso_now(), "x": plain(text)[:3500]})
                    f["ok"] = 1
        self.store.save()
        return ok

    def broadcast(self, text):
        sent = fail = 0
        heads = {"uz": "📣 <b>E'lon</b>\n\n", "ru": "📣 <b>Объявление</b>\n\n"}
        try:
            for uid in list(self.store.users):
                u = self.store.user(int(uid))
                if u.get("blk"):
                    continue
                try:
                    if self.send_note(int(uid), heads.get(u.get("lg") or "uz", heads["uz"]) + text):
                        sent += 1
                    else:
                        fail += 1
                except Exception as e:
                    fail += 1
                    log("e'lon yuborilmadi:", uid, e)
                time.sleep(0.07)  # Telegram cheklovi: sekundiga ~30 xabar
            self.store.event("bc", x=text, n=sent, f=fail)
            self.store.save()
            log(f"e'lon: {sent} ta yuborildi, {fail} ta yo'q")
            self.send_ui(self.admin, *self.main_menu(
                self.admin, f"📣 E'lon yuborildi: <b>{sent}</b> ta. Yetib bormadi: {fail} ta.\n\n"))
        except Exception as e:
            log("e'lon xato:", repr(e))
        finally:
            self.bc_busy = False

    # ------------------------------------------------ ma'lumot
    def new_draft(self, uid, f=None, t=None):
        td = today()
        self.modes.pop(uid, None)
        self.drafts[uid] = {"f": f, "t": t, "dates": [], "rdates": [], "ym": (td.year, td.month),
                            "trains": [], "sel": [], "fl": {}, "step": "from", "anchor": None,
                            "tp": kind(f) if f else "rail"}
        return self.drafts[uid]

    def load_trains(self, d):
        seen = {}
        for ds in sorted(d["dates"]):
            try:
                for t in self.src(d["f"]).trains(d["f"], d["t"], ds, max_age=60):
                    seen.setdefault(t["number"], t)
            except Exception as e:
                log("poyezdlarni olishda xato:", e)
        d["trains"] = sorted(seen.values(), key=lambda t: t["departureDate"][-5:])

    def watch_offers(self, w, fetch):
        """Kuzatuvdagi hamma sanalar (va qaytish) bo'yicha mos joylar: {kalit: offer}."""
        cur, known = Offers(), set()
        legs = [("F", w["f"], w["t"], w["ds"], w.get("tr"))]
        if w.get("rd"):
            legs.append(("R", w["t"], w["f"], w["rd"], None))
        for leg, f, t, ds, only in legs:
            for d in sorted(ds):
                trains = fetch(f, t, d)
                if is_bus(f):
                    known.update(f"{leg}|{d}|{x['number']}" for x in trains)
                for k, o in offers(trains, w.get("fl"), only).items():
                    o.update(f=f, t=t, d=d, leg=leg)
                    cur[f"{leg}|{d}|{k}"] = o
        cur.known = frozenset(known)
        return cur

    def refresh_watch(self, w):
        try:
            return self.watch_offers(w, lambda f, t, d: self.src(f).trains(f, t, d)), None
        except Exception as e:
            return None, str(e)

    def save_watch(self, w, cur):
        w["s"] = {k: o["n"] for k, o in cur.items()} if cur is not None else {}
        if is_air(w["f"]):
            w["px"] = {k: o["price"] for k, o in cur.items()} if cur is not None else {}
        if is_bus(w["f"]):
            w["kn"] = sorted(getattr(cur, "known", ()) or ()) if cur is not None else []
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
        lg = self.lg(uid)
        if data == "noop":
            return
        mode = self.modes.pop(uid, None)  # har qanday tugma matn kutishni tugatadi
        here = None if self.is_note(uid, mid) else mid  # bilet xabari o'z joyida qoladi

        if data == "menu":
            self.drafts.pop(uid, None)
            self.modes.pop(uid, None)
            self.show(uid, here, self.main_menu(uid))
            return
        if data == "more":
            self.drafts.pop(uid, None)
            self.show(uid, here, self.more_menu(uid))
            return
        if data == "help":
            self.show(uid, here, self.help_screen(uid))
            return
        if data == "lang":
            u = st.user(uid)
            u["lg"] = "uz" if lg == "ru" else "ru"
            self.show(uid, here, self.more_menu(uid))
            return
        if data == "prem":
            self.show(uid, here, self.prem_screen(uid))
            return
        if data == "fr":
            self.show(uid, here, self.friends_screen(uid))
            return
        if data.startswith("frx:") and data[4:] in FRIEND_PLANS:
            self.show(uid, here, self.redeem(uid, data[4:]))
            return
        if data.startswith("buy:") and data[4:] in PLANS:
            self.send_invoice(uid, data[4:])
            return
        if data.startswith("lang:"):
            st.user(uid)["lg"] = data[5:] if data[5:] in LANGS else "uz"
            self.friend_joined(uid)
            self.show(uid, here, self.main_menu(uid))
            return
        if data == "fb":
            self.ask_input(uid, mid, {"m": "fb"}, T(lg, "fb_ask"))
            return
        if data == "inp_x":
            back = (mode or {}).get("back", "more")
            self.show(uid, here, self.more_menu(uid) if back == "more" else self.main_menu(uid))
            return
        if data == "stats":
            if uid == self.admin:
                self.show(uid, here, self.stats_screen())
            return
        if uid == self.admin and data.startswith("reply:"):
            to = int(data[6:])
            self.ask_input(uid, mid, {"m": "reply", "to": to},
                           f"↩️ {self.who(to)} ga javob yozing — bitta matn bilan.", cancel="menu")
            return
        if uid == self.admin and data == "bc":
            if self.bc_busy:
                self.show(uid, here, self.main_menu(uid, "⏳ Oldingi e'lon hali yuborilmoqda.\n\n"))
                return
            n = sum(1 for u in st.users.values() if not u.get("blk"))
            self.ask_input(uid, mid, {"m": "bc"},
                           f"📣 <b>E'lon yuborish</b>\n\nMatnni bitta xabar bilan yozib yuboring. "
                           f"Yuborishdan oldin ko'rsataman. Hammasi bo'lib {n} ta foydalanuvchi.\n\n"
                           f"<i>Ikkala tilda yozsangiz, hamma tushunadi.</i>")
            return
        if uid == self.admin and data == "bc_x":
            self.show(uid, here, self.more_menu(uid))
            return
        if uid == self.admin and data == "bc_send":
            if not mode or mode.get("m") != "bc_ready" or self.bc_busy:
                self.show(uid, here, self.more_menu(uid))
                return
            self.bc_busy = True
            self.show(uid, here, ("⏳ E'lon yuborilmoqda... Tugagach xabar beraman.", []))
            threading.Thread(target=self.broadcast, args=(mode["text"],), daemon=True).start()
            return
        if data == "fav_clr":
            st.user(uid)["fav"] = {}
            self.show(uid, here, self.main_menu(uid, T(lg, "fav_cleared")))
            return
        if data == "qs" or data.startswith("qs:"):
            d = self.new_draft(uid)
            d["q"] = True
            if data.startswith("qs:"):
                _, f, t = data.split(":")
                d.update(f=f, t=t, step="qdate")
                self.show(uid, here, self.qcal_menu(uid))
            else:
                self.show(uid, here, self.city_menu(uid, T(lg, "from_q"), "from"))
            return
        if data.startswith("fav:"):
            _, f, t = data.split(":")
            if d is not None and d.get("q"):
                d.update(f=f, t=t, step="qdate")
                self.show(uid, here, self.qcal_menu(uid))
                return
            if len(st.mine(uid)) >= self.limit(uid):
                self.show(uid, here, self.limit_screen(uid))
                return
            d = self.new_draft(uid, f, t)
            d["step"] = "dates"
            self.show(uid, here, self.calendar_menu(uid))
            return
        if data.startswith("renew:"):
            _, f, t, k = data.split(":")
            if len(st.mine(uid)) >= self.limit(uid):
                self.show(uid, here, self.limit_screen(uid))
                return
            old = (st.user(uid).get("ended") or {}).get(k) or {}
            d = self.new_draft(uid, f, t)
            d["step"] = "dates"
            if old.get("fl"):
                d["fl"] = json.loads(json.dumps(old["fl"]))
                d["warn"] = T(lg, "renew_note")
            self.show(uid, here, self.calendar_menu(uid))
            return
        if data == "new":
            if len(st.mine(uid)) >= self.limit(uid):
                self.show(uid, here, self.limit_screen(uid))
                return
            self.new_draft(uid)
            self.show(uid, here, self.city_menu(uid, T(lg, "from_q"), "from"))
            return
        if data == "chk":
            mine = st.mine(uid)
            if not mine:
                self.show(uid, here, self.main_menu(uid))
                return
            for i, w in enumerate(mine):
                cur, err = self.refresh_watch(w)
                w["m"] = self.show(uid, here if i == 0 else None, self.card(w, cur, err))
            return
        if data.startswith(("w:", "ref:")):
            w = st.get(int(data.split(":")[1]), uid)
            if not w:
                self.show(uid, here, self.main_menu(uid))
                return
            cur, err = self.refresh_watch(w)
            w["m"] = self.show(uid, here, self.card(w, cur, err))
            return
        if data.startswith("stop:"):
            w = st.get(int(data[5:]), uid)
            if not w:
                self.show(uid, here, self.main_menu(uid))
                return
            self.show(uid, here, self.stop_confirm(uid, w))
            return
        if data.startswith("stopy:"):
            w = st.get(int(data[6:]), uid)
            note = ""
            if w:
                if w.get("m") and w["m"] != mid:
                    self.tg.delete(uid, [w["m"]])
                st.remove(w["i"])
                st.event("wdel", uid, w=w["i"], r=watch_title(w), by="user")
                note = T(lg, "stopped", w=watch_title(w, lg))
            self.show(uid, here, self.main_menu(uid, note))
            return
        if data.startswith("rev:"):
            w = st.get(int(data[4:]), uid)
            if w:
                if len(st.mine(uid)) >= self.limit(uid):
                    self.show(uid, here, self.limit_screen(uid))
                    return
                d = self.new_draft(uid, w["t"], w["f"])
                d["step"] = "dates"
                self.show(uid, here, self.calendar_menu(uid))
            return
        if data.startswith("edit:"):
            w = st.get(int(data[5:]), uid)
            if not w:
                self.show(uid, here, self.main_menu(uid))
                return
            d = self.new_draft(uid, w["f"], w["t"])
            first = date.fromisoformat(min(w["ds"]))
            d.update(dates=list(w["ds"]), rdates=list(w.get("rd") or []), sel=list(w.get("tr") or []),
                     fl=json.loads(json.dumps(w.get("fl") or {})), edit=w["i"], step="dates",
                     ym=(first.year, first.month))
            self.show(uid, here, self.calendar_menu(uid))
            return

        if d is None:  # eski xabardagi tugma
            self.show(uid, here, self.main_menu(uid))
            return
        mid = here

        if data.startswith("tp:"):
            d["tp"] = data[3:] if data[3:] in ("rail", "air", "bus") else "rail"
            d["step"] = "from"
            d.pop("breg", None)
            self.show(uid, mid, self.city_screen(uid, "from"))
        elif data.startswith("breg:"):  # avtobus: viloyat tanlandi (yoki viloyatlarga qaytish)
            _, prefix, rc = (data.split(":") + ["", ""])[:3]
            prefix = "to" if prefix == "to" else "from"
            reg = next((r for r in BUS_REGIONS if str(r[0]) == rc), None)
            if not reg:
                d.pop("breg", None)
            else:
                d["breg"] = reg[0]
                left = [f"b{c}" for c, _, _ in reg[3] if not (prefix == "to" and f"b{c}" == d.get("f"))]
                if len(left) == 1:  # viloyatda bitta bekat (Toshkent shahri) — darhol tanlaymiz
                    return self.handle_callback(uid, f"{prefix}:{left[0]}", mid)
            self.show(uid, mid, self.city_screen(uid, prefix))
        elif data.startswith("from:"):
            d["f"] = data[5:]
            d["tp"] = kind(d["f"])
            d["step"] = "to"
            d.pop("breg", None)
            self.show(uid, mid, self.city_screen(uid, "to"))
        elif data.startswith("to:"):
            d["t"] = data[3:]
            d.pop("breg", None)
            if d.get("q"):
                d["step"] = "qdate"
                self.show(uid, mid, self.qcal_menu(uid))
            else:
                d["step"] = "dates"
                self.show(uid, mid, self.calendar_menu(uid))
        elif data.startswith("qd:") and d.get("q"):
            d["qd"] = data[3:]
            d["step"] = "qres"
            st.bump("qs")
            if not d.get("qfav"):
                self.bump_fav(uid, d["f"], d["t"])
                d["qfav"] = 1
            mid = self.show(uid, mid, (TA(lg, "searching", kind(d["f"])), []))
            self.show(uid, mid, self.quick_screen(uid))
        elif data == "q_cal" and d.get("q"):
            base = date.fromisoformat(d.get("qd") or today().isoformat())
            d["ym"] = (base.year, base.month)
            d["step"] = "qdate"
            self.show(uid, mid, self.qcal_menu(uid))
        elif data == "q_rev" and d.get("q") and d.get("qd"):
            d["f"], d["t"] = d["t"], d["f"]
            d["qfav"] = 0
            self.handle_callback(uid, f"qd:{d['qd']}", mid)
        elif data == "q_watch" and d.get("q") and d.get("qd"):
            if len(st.mine(uid)) >= self.limit(uid):
                self.drafts.pop(uid, None)
                self.show(uid, mid, self.limit_screen(uid))
                return
            qd = date.fromisoformat(d["qd"])
            d.update(q=False, dates=[d["qd"]], sel=[], step="trains", ym=(qd.year, qd.month))
            if d.get("qtrains") is not None:
                d["trains"] = d["qtrains"]
            else:
                mid = self.show(uid, mid, (TA(lg, "searching", kind(d["f"])), []))
                self.load_trains(d)
            self.show(uid, mid, self.trains_menu(uid))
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
            self.show(uid, mid, self.qcal_menu(uid) if d.get("q") else self.calendar_menu(uid))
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
            lim = self.days_limit(uid)
            if len(sel) > lim:
                del sel[lim:]
                d["warn"] = (T(lg, "max_days", n=lim) if self.is_prem(uid)
                             else T(lg, "days_free", n=lim, pd=PREM_DAYS))
            self.show(uid, mid, self.calendar_menu(uid))
        elif data == "day_clear":
            d["rdates" if d["step"] == "rdates" else "dates"].clear()
            d["anchor"], d["rng"] = None, False
            self.show(uid, mid, self.calendar_menu(uid))
        elif data == "dates_ok":
            d["step"] = "trains"
            d["anchor"], d["rng"] = None, False
            mid = self.show(uid, mid, (TA(lg, "searching", kind(d["f"])), []))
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
            steps = {"air": AIR_PRICE_STEPS, "bus": BUS_PRICE_STEPS}.get(kind(d.get("f")), PRICE_STEPS)
            cur = d["fl"].get("mx") or 0
            i = steps.index(cur) if cur in steps else 0
            d["fl"]["mx"] = steps[(i + 1) % len(steps)]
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
            if step in ("from", "to") and d.get("breg"):  # tuman ro'yxatidan — viloyatlarga
                d.pop("breg", None)
                self.show(uid, mid, self.city_screen(uid, step))
            elif step == "from" or (step == "dates" and d.get("edit")):
                self.drafts.pop(uid, None)
                w = st.get(d.get("edit"), uid) if d.get("edit") else None
                if w:
                    cur, err = self.refresh_watch(w)
                    w["m"] = self.show(uid, mid, self.card(w, cur, err))
                else:
                    self.show(uid, mid, self.main_menu(uid))
            elif step == "to":
                d["step"] = "from"
                self.show(uid, mid, self.city_screen(uid, "from"))
            elif step == "dates":
                d["step"] = "to"
                self.show(uid, mid, self.city_screen(uid, "to"))
            elif step == "trains":
                d["step"] = "dates"
                self.show(uid, mid, self.calendar_menu(uid))
            elif step == "rdates":
                d["step"] = "trains"
                self.show(uid, mid, self.trains_menu(uid))
            elif step == "qdate":
                d["step"] = "to"
                self.show(uid, mid, self.city_screen(uid, "to"))
            elif step == "qres":
                d["step"] = "qdate"
                self.show(uid, mid, self.qcal_menu(uid))

    def start_watch(self, uid, mid):
        st = self.store
        lg = self.lg(uid)
        d = self.drafts.pop(uid)
        fl = {k: v for k, v in d["fl"].items() if v}
        tr = d["sel"] if d["sel"] and len(d["sel"]) < len(d["trains"]) else []
        lim = self.days_limit(uid)
        fields = {"f": d["f"], "t": d["t"], "ds": sorted(d["dates"])[:lim], "rd": sorted(d["rdates"])[:lim],
                  "tr": tr, "fl": fl}
        w = st.get(d.get("edit"), uid) if d.get("edit") else None
        if w:
            w.update(fields)
            head = T(lg, "edited")
        else:
            if len(st.mine(uid)) >= self.limit(uid):
                self.show(uid, mid, self.limit_screen(uid))
                return
            w = st.add(dict(fields, u=uid, s={}, lw=[], b=0))
            st.event("wadd", uid, w=w["i"], r=watch_title(w))
            self.bump_fav(uid, w["f"], w["t"])
            head = T(lg, "started")
        cur, err = self.refresh_watch(w)
        self.save_watch(w, cur)
        w["m"] = self.show(uid, mid, self.card(w, cur, err, head))

    # ------------------------------------------------ matnli buyruqlar
    def on_message(self, uid, m):
        text = (m.get("text") or "").strip()
        self.tg.delete(uid, [m["message_id"]])
        self.clean(uid)
        mode = self.modes.pop(uid, None)
        if mode and mode["m"] in ("fb", "reply", "bc") and text and not text.startswith("/"):
            self.on_input(uid, mode, text)
            self.store.save()
            return
        self.drafts.pop(uid, None)
        u = self.store.user(uid)
        mref = re.match(r"/start\s+r(\d+)$", text)
        if mref and not u.get("lg") and "ref" not in u and int(mref.group(1)) != uid:
            u["ref"] = int(mref.group(1))
        if not u.get("lg") and not text.startswith(("/stats", "/check", "/list", "/help")):
            self.send_ui(uid, *self.lang_menu())
        elif text.startswith(("/premium", "/refund")) and uid == self.admin:
            self.send_ui(uid, *self.main_menu(uid, self.admin_cmd(text) + "\n\n"))
        elif text.startswith("/stats") and uid == self.admin:
            self.send_ui(uid, *self.stats_screen())
        elif text.startswith("/check") or text.startswith("/list"):
            mine = self.store.mine(uid)
            for w in mine:
                cur, err = self.refresh_watch(w)
                w["m"] = self.send_ui(uid, *self.card(w, cur, err))
            if not mine:
                self.send_ui(uid, *self.main_menu(uid))
        elif text.startswith("/help"):
            self.send_ui(uid, *self.help_screen(uid))
        else:
            self.send_ui(uid, *self.main_menu(uid))
        self.store.save()

    def spam(self, uid):
        now = time.time()
        q = [t for t in self.hits.get(uid, []) if now - t < 60]
        q.append(now)
        self.hits[uid] = q
        return len(q) > 40

    def expired(self, w):
        """Kuzatuv sanalari o'tib ketdi: foydalanuvchiga xabar va yangi sanaga qo'yish taklifi."""
        uid = w["u"]
        u = self.store.user(uid)
        self.store.event("wexp", uid, w=w["i"], r=watch_title(w))
        if u.get("blk"):
            return
        lg = self.lg(uid)
        with self.store.lock:
            ended = u.setdefault("ended", {})
            k = str(u.get("endk", 0) % 1000 + 1)
            u["endk"] = int(k)
            ended[k] = {"fl": w.get("fl") or {}}
            for old in list(ended)[:-10]:
                ended.pop(old, None)
        try:
            self.send_note(uid, T(lg, "ended", w=watch_title(w, lg)),
                           [[btn(T(lg, "b_renew"), f"renew:{w['f']}:{w['t']}:{k}", "success")],
                            [btn(T(lg, "b_quick"), f"qs:{w['f']}:{w['t']}")]])
            log("kuzatuv tugadi:", uid, watch_title(w))
        except Exception as e:
            log("tugash xabari yuborilmadi:", uid, e)

    def check_all(self, kinds=None, prune=True):
        """Kuzatuvlarni tekshiradi. kinds — faqat shu transport turlari (None — hammasi).
        Qaytaradi: bajarilmagan so'rovlar soni."""
        st = self.store
        if prune:
            for w in st.prune():
                if w.get("m"):
                    self.tg.delete(w["u"], [w["m"]])
                self.expired(w)
        with st.lock:
            watches = [w for w in st.watches if not st.user(w["u"]).get("blk")
                       and (kinds is None or kind(w["f"]) in kinds)]
            acts = {w["i"]: self.active(w) for w in watches}
            prem = {w["i"] for w in watches if self.is_prem(w["u"])}
        # to'xtatilganlar (Premium tugagan) tekshirilmaydi; 💎 Premium kuzatuvlari birinchi navbatda
        watches = [w for w in watches if acts[w["i"]] is not None]
        watches.sort(key=lambda w: w["i"] not in prem)
        # bir xil yo'nalish+sana uchun bitta so'rov — hamma foydalanuvchiga umumiy
        queries, pq = [], set()
        for w in watches:
            ds, rd = acts[w["i"]]
            for f, t, dd_list in ((w["f"], w["t"], ds), (w["t"], w["f"], rd)):
                for dd in dd_list:
                    if (f, t, dd) not in queries:
                        queries.append((f, t, dd))
                    if w["i"] in prem:
                        pq.add((f, t, dd))
        t0 = time.time()
        results = {}
        sent = 0
        # avtobus sahifalari o'z oqimida ochiladi: oldindan navbatga qo'yamiz (sana tartibida — bitta
        # sahifa 3 kunni olib keladi), poyezd va samolyot so'rovlari esa shu vaqtda bajariladi
        queries.sort(key=lambda q: (kind(q[0]) == "bus", q not in pq, q))
        for q in queries:
            if kind(q[0]) == "bus":
                self.bus.want(*q, prio=0 if q in pq else 1)
        bus_calls = self.bus.calls
        errs = {}
        for q in queries:
            src = self.src(q[0])
            before = getattr(src, "calls", None)
            try:
                results[q] = src.trains(*q)
            except Blocked:
                raise
            except RailLocked:
                results[q] = None
                continue
            except Exception as e:
                log("so'rov xato:", q, e)
                results[q] = None
                errs[kind(q[0])] = str(e)
            if src is self.bus:
                continue  # avtobus o'zi navbat va pauzani boshqaradi
            if before is None or src.calls != before:  # keshdan olinmagan bo'lsa — biroz kutamiz
                sent += 1
                time.sleep(random.uniform(0.4, 1.2))
        sent += self.bus.calls - bus_calls
        good = {}
        for q in queries:
            k = kind(q[0])
            if k == "rail" and self.rail_locked():
                continue  # himoya holatini rail_tick o'zi xabar qiladi
            good[k] = good.get(k, False) or results.get(q) is not None
        for k, g in good.items():
            self.health_mark(k, g, errs.get(k, ""))
        if kinds is None or "rail" in kinds:
            self.last_cycle = (sent, time.time() - t0)
        else:
            self.last_bus = (sent, time.time() - t0)
        st.bump("rq", sent)

        def fetch(f, t, dd):
            r = results.get((f, t, dd))
            if r is None:
                raise RuntimeError("so'rov bajarilmadi")
            return r

        changed = False
        for w in watches:
            ds, rd = acts[w["i"]]
            part = len(ds) < len(w["ds"]) or len(rd) < len(w.get("rd") or [])
            try:
                cur = self.watch_offers(dict(w, ds=ds, rd=rd) if part else w, fetch)
            except Exception:
                continue
            with st.lock:
                if not st.get(w["i"]):
                    continue
                skip = set(w["ds"]) - set(ds) | set(w.get("rd") or []) - set(rd) if part else ()
                changed |= self.process(w, cur, skip)
        if changed:
            st.save()
        return sum(1 for r in results.values() if r is None)

    def process(self, w, cur, skip=()):
        """Bitta kuzatuv uchun yangi holatni solishtiradi va kerak bo'lsa xabar yuboradi.
        skip — tekshirilmagan (to'xtatilgan) sanalar: ularning eski holati saqlanadi."""
        uid = w["u"]
        old = w.get("s") or {}
        new_state = {k: o["n"] for k, o in cur.items()}
        if skip:
            new_state.update({k: v for k, v in old.items() if k.split("|")[1] in skip})
        tk = kind(w["f"])
        air = tk == "air"
        drops, px_moved, kn_moved = [], False, False
        adds = {}  # id(o) -> yangi qo'shilgan joylar ("3+1" uchun)
        if tk == "bus":
            # avtobusda joy soni tez-tez bittaga o'zgaradi (bron qaytadi va h.k.) — faqat avval to'la
            # deb ko'rilgan reysda joy paydo bo'lsa (yoki "kamida N joy" sharti endi bajarilsa) xabar
            # beramiz. Birinchi marta ko'ringan reys — jim: boshqa tashuvchilar reyslari sayt javobida
            # goh bor, goh yo'q bo'ladi, ularning paydo bo'lishi "joy chiqdi" degani emas.
            kn = set(w.get("kn") or [])
            fresh = [o for k, o in cur.items() if k not in old and trip_key(k) in kn]
            # bor reysda joy ko'paysa — faqat shu paytgacha ko'rilgan eng katta sondan oshsa ("3+1"),
            # aks holda bron qaytib-olinishi (3→4→3→4) har safar xabar bo'lib ketadi
            bx = w.get("bx") or {}
            for k, o in cur.items():
                if k in old and o["n"] > max(old[k], bx.get(k, 0)):
                    fresh.append(o)
                    adds[id(o)] = o["n"] - old[k]
            new_bx = {k: max(bx.get(k, 0), o["n"]) for k, o in cur.items()}
            if new_bx != bx:
                w["bx"] = new_bx
                kn_moved = True
            now_kn = kn | set(getattr(cur, "known", ()) or ())
            td = today().isoformat()
            now_kn = sorted(x for x in now_kn if x.split("|")[1] >= td)
            if now_kn != (w.get("kn") or []):
                w["kn"] = now_kn
                kn_moved = True
        elif air:
            # samolyotda "oxirgi N joy" tez-tez o'zgaradi — faqat yangi tarif ochilsa yoki narx tushsa
            fresh = [o for k, o in cur.items() if k not in old]
            px = w.get("px") or {}
            for k, o in cur.items():
                if k in old and px.get(k) and o["price"] and o["price"] < px[k]:
                    drops.append(dict(o, was=px[k]))
            new_px = {k: o["price"] for k, o in cur.items()}
            if new_px != px:
                w["px"] = new_px
                px_moved = True
        else:
            # joy ko'paysa ham xabar; avval joy bo'lgan bo'lsa matnda "3+1" ko'rinishida
            fresh = [o for k, o in cur.items() if o["n"] > old.get(k, 0)]
            adds = {id(o): o["n"] - old[k] for k, o in cur.items() if 0 < old.get(k, 0) < o["n"]}
        base = w.get("b")
        changed = kn_moved
        if base:
            fresh, drops = [], []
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

        if new_state != old or px_moved:
            w["s"] = new_state
            changed = True
            if w.get("m"):
                try:
                    self.tg.edit(uid, w["m"], *self.card(w, cur))
                except Exception as e:
                    log("kartani yangilab bo'lmadi:", e)

        lg = self.lg(uid)
        stop_kb = [[btn(T(lg, "b_stop_long"), f"stop:{w['i']}", "danger")]]
        route = T(lg, "route", r=route_name(w['f'], w['t'], lg))
        if air and ready and drops and not fresh:
            log("NARX TUSHDI:", uid, watch_title(w))
            drops.sort(key=lambda o: o["price"])
            text = (T(lg, "drop") + "\n\n" + route + "\n\n"
                    + "\n\n".join(offer_text(o, lg) for o in drops[:6]))
            if self.send_note(uid, text, buy_buttons(drops, 1, lg) + stop_kb):
                self.store.event("nt", uid, w=w["i"], r=watch_title(w), x=text, s="drop")
                self.store.bump("nt")
                self.store.user(uid)["nt"] = self.store.user(uid).get("nt", 0) + 1
            changed = True
        elif fresh and ready:
            log("YANGI JOY:", uid, watch_title(w))

            def ot(o):
                return offer_text(dict(o, add=adds[id(o)]) if id(o) in adds else o, lg)
            if paired:
                ff = [o for o in fresh if o["leg"] == "F"] + [o for o in fw if o not in fresh]
                rr = [o for o in fresh if o["leg"] == "R"] + [o for o in rw if o not in fresh]
                text = (T(lg, "both") + "\n\n" + route + " ⇄\n\n"
                        + T(lg, "go") + "\n" + "\n\n".join(ot(o) for o in ff[:3])
                        + "\n\n" + T(lg, "back_leg") + "\n" + "\n\n".join(ot(o) for o in rr[:3]))
                kb = buy_buttons(ff, 2, lg) + buy_buttons(rr, 2, lg)
            else:
                if air:
                    fresh.sort(key=lambda o: o["price"] or 0)
                text = (TA(lg, "fresh", tk) + "\n\n" + route + "\n\n"
                        + "\n\n".join(ot(o) for o in fresh[:6]))
                kb = buy_buttons(fresh, 4, lg)
            if self.send_note(uid, text, kb + stop_kb):
                st = self.store
                st.event("nt", uid, w=w["i"], r=watch_title(w), x=text)
                st.bump("nt")
                st.user(uid)["nt"] = st.user(uid).get("nt", 0) + 1
            changed = True
        elif lows:
            log("JOY KAM:", uid, watch_title(w))
            text = (T(lg, "low") + "\n\n" + route + "\n\n"
                    + "\n\n".join(offer_text(o, lg) for o in lows[:6]))
            if self.send_note(uid, text, buy_buttons(lows, 4, lg) + stop_kb):
                self.store.event("lw", uid, w=w["i"], r=watch_title(w), x=text)
                self.store.bump("lw")
            changed = True
        return changed

    def checker_loop(self, stop):
        while not stop.is_set():
            delay = random.choice(CHECK_INTERVALS) + random.uniform(-1, 1)
            try:
                self.check_all(kinds=("rail", "air"))
                self.prem_tick()
                self.rail_tick()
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

    def health_mark(self, k, ok, err=""):
        """Manba holati: HEALTH_WAIT davomida birorta ham javob bo'lmasa — adminga bir marta xabar,
        qayta ishlasa — yana bir marta."""
        h = self.health.setdefault(k, {"since": 0, "err": "", "noted": False})
        now = time.time()
        if ok:
            if h["noted"]:
                mins = int((now - h["since"]) // 60)
                log("manba yana ishlayapti:", k, f"({mins} daqiqa)")
                self.store.event("sup", s=k, d=mins)
                self.health_note(f"✅ <b>{SRC_NAMES.get(k, k)}</b> yana javob beryapti "
                                 f"({mins} daqiqa ishlamadi). Kuzatuv davom etmoqda.")
            h.update(since=0, err="", noted=False)
            return
        if not h["since"]:
            h["since"] = now
        h["err"] = (err or h["err"])[:200]
        if not h["noted"] and now - h["since"] >= HEALTH_WAIT:
            h["noted"] = True
            mins = int((now - h["since"]) // 60)
            log("manba ishlamayapti:", k, h["err"])
            self.store.event("sdown", s=k, x=h["err"])
            self.health_note(f"⚠️ <b>{SRC_NAMES.get(k, k)} sayti {mins} daqiqadan beri javob bermayapti.</b>\n\n"
                             f"Oxirgi xato: <code>{html.escape(h['err'] or 'nomaʼlum', quote=False)}</code>\n\n"
                             "Kuzatuvlar saqlanadi, tekshirish davom etadi. Sayt qayta ishlasa, xabar beraman.")

    def health_note(self, msg):
        try:
            self.send_note(self.admin, msg)
        except Exception as e:
            log("manba holati xabari:", e)
        self.store.save()

    def rail_locked(self):
        """Poyezd sayti himoyasi qachondan beri (0 — yo'q)."""
        return getattr(self.rail, "locked_at", 0) or 0

    def rail_tick(self):
        """Poyezd sayti himoyasi boshlansa yoki tugasa — adminga bir marta xabar va jurnalga yozuv."""
        on = bool(self.rail_locked())
        if on == bool(self.rail_note):
            return
        if on:
            net = getattr(self.rail, "lock_why", "") == "net"
            log("poyezd saytiga ulanib bo'lmayapti" if net else "poyezd sayti avtomatik so'rovlarni cheklagan",
                "— poyezd tekshiruvi pauzada")
            self.store.event("rlock", s="net" if net else "risk")
            msg = (("⚠️ <b>Serverdan poyezd saytiga ulanib bo'lmayapti</b> (sayt server manzilini to'sgan "
                    "bo'lishi mumkin).\n\n") if net else
                   "⚠️ <b>Poyezd sayti avtomatik so'rovlarni cheklab qo'ydi</b> (bot himoyasi).\n\n") + (
                   "Poyezd tekshiruvi pauzada, kuzatuvlar saqlanadi. Har "
                   f"{RAIL_LOCK_WAIT // 60} daqiqada bitta so'rov bilan sayt ochilganini tekshiraman. "
                   "Samolyot va avtobus ishlashda davom etadi.")
        else:
            log("poyezd sayti yana javob beryapti — poyezd tekshiruvi davom etadi")
            self.store.event("runlock", d=int((time.time() - self.rail_note) // 60))
            msg = "✅ <b>Poyezd sayti yana ochildi</b> — poyezd tekshiruvi davom etmoqda."
        self.rail_note = self.rail_locked()
        try:
            self.send_note(self.admin, msg)
        except Exception as e:
            log("poyezd holati xabari:", e)
        self.store.save()

    def bus_loop(self, stop):
        """Avtobus kuzatuvlari — alohida, uzluksiz tsikl: sahifa yuklanishi bilan (~6-8 s) keyingisi.
        Poyezd tsikli (10-20 s tanaffus) avtobusni kutmaydi, avtobus ham poyezdni kutmaydi."""
        while not stop.is_set():
            with self.store.lock:
                has = any(is_bus(w["f"]) for w in self.store.watches)
            if not has:
                stop.wait(5)
                continue
            wait = BUS_PAUSE
            try:
                if self.check_all(kinds=("bus",), prune=False):
                    wait = 10  # sayt javob bermadi — biroz kutamiz, jurnalni to'ldirmaymiz
            except Exception as e:
                log("avtobus tsikli xato:", repr(e))
                wait = 10
            if self.bus.cool > time.time():
                wait = max(wait, self.bus.cool - time.time())
            stop.wait(wait)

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


# ================================================================ 📊 admin mini app
WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "webapp")
WEB_FILES = {"": ("admin.html", "text/html; charset=utf-8"),
             "admin.js": ("admin.js", "application/javascript; charset=utf-8"),
             "admin.css": ("admin.css", "text/css; charset=utf-8")}
WEB_CSP = ("default-src 'none'; script-src 'self' https://telegram.org; style-src 'self' 'unsafe-inline'; "
           "img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'none'; "
           "frame-ancestors https://web.telegram.org https://*.telegram.org")


def check_init_data(init_data, token, admin, ttl=WEBAPP_TTL, now=None):
    """Telegram Mini App imzosini tekshiradi (core.telegram.org/bots/webapps#validating-data).
    Faqat imzo to'g'ri, yangi va foydalanuvchi admin bo'lsa — True."""
    if not init_data or not token or len(init_data) > 4096:
        return False
    try:
        pairs = urllib.parse.parse_qsl(init_data, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        return False
    data = dict(pairs)
    if len(data) != len(pairs):
        return False  # takroriy kalitlar — rad
    got = data.pop("hash", "")
    check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    want = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(want, got):
        return False
    try:
        age = (now or time.time()) - int(data.get("auth_date", "0"))
        uid = int(json.loads(data.get("user", "{}")).get("id", 0))
    except (ValueError, TypeError, AttributeError):
        return False
    return 0 <= age + 60 and age <= ttl and uid == admin


class AdminWeb:
    """Admin statistikasi uchun ichki HTTP server (faqat 127.0.0.1). Har bir API so'rovi Telegram
    imzosi bilan tekshiriladi; xato urinishlar IP bo'yicha cheklanadi."""

    def __init__(self, bot, token, path, port=WEBAPP_PORT):
        self.bot, self.token, self.path, self.port = bot, token, path.strip("/"), port
        self.fails = {}          # ip -> [vaqtlar]
        self.lock = threading.Lock()

    # ---------------- himoya
    def blocked(self, ip):
        with self.lock:
            now = time.time()
            xs = [t for t in self.fails.get(ip, []) if now - t < 600]
            self.fails[ip] = xs
            return len(xs) >= 10

    def failed(self, ip, why):
        with self.lock:
            self.fails.setdefault(ip, []).append(time.time())
            n = len(self.fails[ip])
        log("mini app: rad etildi", ip, why, f"({n})")

    # ---------------- ma'lumot
    def stats(self):
        b, st = self.bot, self.bot.store
        now = time.time()
        with st.lock:
            users_raw = {k: dict(v) for k, v in st.users.items()}
            watches_raw = [dict(w) for w in st.watches]
            days = {d: dict(v) for d, v in st.stats["days"].items()}
            tot = dict(st.stats["tot"])
            acts = {w["i"]: b.active(w) for w in st.watches}
            fbs = [dict(f, a=list(f["a"])) for f in st.fbs]
            evc = {}
            for e in st.ev:
                evc[e["k"]] = evc.get(e["k"], 0) + 1
        users, pays = [], []
        for k, u in users_raw.items():
            uid = int(k)
            mine = [w for w in watches_raw if w["u"] == uid]
            up = u.get("pay") or []
            users.append({
                "id": uid, "name": u.get("name") or "", "un": u.get("un") or "", "lg": u.get("lg") or "",
                "since": u.get("since") or "", "last": u.get("last") or "", "blk": bool(u.get("blk")),
                "admin": uid == b.admin, "pr": u.get("pr") or 0, "prem": uid == b.admin or (u.get("pr") or 0) > now,
                "gift": bool(u.get("gift")), "w": len(mine), "nt": u.get("nt", 0),
                "fr": u.get("fr", 0), "frt": u.get("frt", 0), "ref": u.get("ref") or 0, "refok": bool(u.get("refok")),
                "fbn": sum(1 for f in fbs if f["u"] == uid), "fbo": sum(1 for f in fbs if f["u"] == uid and not f["ok"]),
                "paid": sum(int(x.get("s") or 0) for x in up if not x.get("r")), "npay": len(up),
                "kinds": sorted({kind(w["f"]) for w in mine}),
            })
            for x in up:
                pays.append({"uid": uid, "name": u.get("name") or "", "un": u.get("un") or "", "t": x.get("t"),
                             "plan": x.get("p"), "days": PLANS.get(x.get("p"), (0, 0))[0],
                             "stars": int(x.get("s") or 0), "refunded": bool(x.get("r")), "rt": x.get("rt") or "",
                             "c": x.get("c") or ""})
        pays.sort(key=lambda x: x["t"] or "", reverse=True)
        names = {int(k): v.get("name") or "" for k, v in users_raw.items()}
        watches = []
        for w in watches_raw:
            a = acts.get(w["i"])
            watches.append({
                "id": w["i"], "uid": w["u"], "user": names.get(w["u"], ""), "kind": kind(w["f"]),
                "route": route_name(w["f"], w["t"]), "ds": w["ds"], "rd": w.get("rd") or [],
                "tr": len(w.get("tr") or []), "filters": filter_summary(w.get("fl") or {}, w.get("tr") or [],
                                                                       "uz", kind(w["f"])),
                "offers": sum(1 for v in (w.get("s") or {}).values() if v), "seats": sum((w.get("s") or {}).values()),
                "err": bool(w.get("b")), "paused": a is None,
                "partial": a is not None and (len(a[0]) < len(w["ds"]) or len(a[1]) < len(w.get("rd") or [])),
            })
        series = []
        for i in range(29, -1, -1):
            d = (today() - timedelta(days=i)).isoformat()
            v = days.get(d, {})
            series.append({"d": d, **{f: v.get(f, 0) for f in
                                       ("nu", "nt", "lw", "qs", "rq", "bl", "fb", "pay", "st", "ref", "frx")}})
        mem = {}
        try:
            for line in open("/proc/meminfo"):
                k2, v2 = line.split(":")
                if k2 in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree"):
                    mem[k2] = int(v2.split()[0]) // 1024
            mem["rss"] = int(next(x for x in open("/proc/self/status") if x.startswith("VmRSS")).split()[1]) // 1024
            mem["load"] = open("/proc/loadavg").read().split()[:3]
        except Exception:
            pass
        rev = ""
        try:
            gd = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".git")
            head = open(os.path.join(gd, "HEAD")).read().strip()
            rev = open(os.path.join(gd, head[5:])).read().strip()[:7] if head.startswith("ref:") else head[:7]
        except Exception:
            pass
        return {
            "now": now_str(), "bot": b.me, "rev": rev, "uptime": int(now - b.started),
            "tot": tot, "series": series, "users": users, "watches": watches, "pays": pays,
            "fbs": fbs[::-1], "evc": evc, "bc_busy": bool(b.bc_busy),
            "plans": {k: {"days": v[0], "stars": v[1], "friends": FRIEND_PLANS.get(k)} for k, v in PLANS.items()},
            "limits": {"free_w": FREE_WATCHES, "free_d": FREE_DAYS, "prem_w": PREM_WATCHES, "prem_d": PREM_DAYS},
            "cycle": {"rail_n": b.last_cycle[0], "rail_s": round(b.last_cycle[1], 1),
                      "bus_n": b.last_bus[0], "bus_s": round(b.last_bus[1], 1),
                      "backoff": b.backoff, "bus_cool": max(0, int(b.bus.cool - now)),
                      "intervals": CHECK_INTERVALS, "old_bot": bool(b.old_tg),
                      "rail_lock": int(getattr(b.rail, "locked_at", 0) or 0),
                      "rail_retry": max(0, int((getattr(b.rail, "retry_at", 0) or 0) - now))},
            "mem": mem,
        }

    def events(self, req):
        """Jurnal: eng yangisidan boshlab. before — shu id dan eskilari; kinds — turlar; uid; q — matn qidiruvi."""
        before, uid, q = req.get("before"), req.get("uid"), str(req.get("q") or "").strip().lower()[:100]
        kinds = req.get("kinds")
        kinds = set(kinds) if isinstance(kinds, list) and all(isinstance(k, str) for k in kinds) else None
        st = self.bot.store
        with st.lock:
            evs = list(st.ev)
            names = {k: (v.get("name") or "", v.get("un") or "") for k, v in st.users.items()}
        out = []
        for e in reversed(evs):
            if isinstance(before, int) and e["i"] >= before:
                continue
            if kinds and e["k"] not in kinds:
                continue
            if isinstance(uid, int) and e.get("u") != uid and e.get("f") != uid:
                continue
            nm_, un_ = names.get(str(e.get("u")), ("", ""))
            if q and not any(q in str(v).lower() for v in (e.get("x"), e.get("r"), nm_, un_, e.get("u"))):
                continue
            out.append(dict(e, name=nm_, un=un_))
            if len(out) >= 150:
                break
        return {"ev": out, "more": len(out) >= 150}

    def action(self, req):
        b, st = self.bot, self.bot.store
        act, uid = req.get("act"), req.get("uid")
        text = req.get("text")
        if act == "bc":
            if not isinstance(text, str) or not text.strip() or len(text) > 3500:
                return {"ok": False, "msg": "Matn bo'sh yoki juda uzun"}
            if b.bc_busy:
                return {"ok": False, "msg": "Oldingi e'lon hali yuborilmoqda"}
            b.bc_busy = True
            threading.Thread(target=b.broadcast, args=(html.escape(text.strip()),), daemon=True).start()
            log("mini app amal: e'lon boshlandi")
            n = sum(1 for u in st.users.values() if not u.get("blk"))
            return {"ok": True, "msg": f"📣 E'lon {n} ta foydalanuvchiga yuborilmoqda. Tugagach botda xabar keladi."}
        if act == "fbdone":
            fid = req.get("id")
            with st.lock:
                f = next((f for f in st.fbs if f["i"] == fid), None)
                if not f:
                    return {"ok": False, "msg": "Taklif topilmadi"}
                f["ok"] = 0 if f["ok"] else 1
            st.save()
            return {"ok": True, "msg": "✅ Hal qilindi" if f["ok"] else "↩️ Qayta ochildi"}
        if act == "wdel":
            wid = req.get("wid")
            w = st.get(wid) if isinstance(wid, int) else None
            if not w:
                return {"ok": False, "msg": "Kuzatuv topilmadi"}
            if w.get("m"):
                try:
                    b.tg.delete(w["u"], [w["m"]])
                except Exception:
                    pass
            st.remove(wid)
            st.event("wdel", w["u"], w=wid, r=watch_title(w), by="admin")
            st.save()
            log("mini app amal: kuzatuv o'chirildi", wid)
            return {"ok": True, "msg": f"🗑 O'chirildi: {watch_title(w)}"}
        if not isinstance(uid, int) or str(uid) not in st.users:
            return {"ok": False, "msg": "Foydalanuvchi topilmadi"}
        if act == "premium":
            days = req.get("days")
            if not isinstance(days, int) or not -1 < days <= 3650:
                return {"ok": False, "msg": "Kun noto'g'ri"}
            msg = b.admin_cmd(f"/premium {uid} {days}", by="app")
        elif act == "refund":
            c = req.get("c")
            if c is not None and (not isinstance(c, str) or not re.fullmatch(r"[\w.:-]{1,200}", c)):
                return {"ok": False, "msg": "To'lov noto'g'ri"}
            msg = b.admin_cmd(f"/refund {uid}" + (f" {c}" if c else ""), by="app")
        elif act == "msg":
            if not isinstance(text, str) or not text.strip() or len(text) > 3500:
                return {"ok": False, "msg": "Matn bo'sh yoki juda uzun"}
            fid = req.get("fb")
            ok = b.reply_to(uid, text.strip(), fb_id=fid if isinstance(fid, int) else None, by="app")
            msg = "✅ Yuborildi" if ok else "⚠️ Yuborilmadi: foydalanuvchi botni bloklagan"
        else:
            return {"ok": False, "msg": "Noma'lum amal"}
        log("mini app amal:", act, uid, req.get("days", ""), "->", re.sub(r"<[^>]+>", "", msg))
        return {"ok": not msg.startswith("⚠️"), "msg": re.sub(r"<[^>]+>", "", html.unescape(msg))}

    def mail(self, req):
        """Apps Script topgan email javobini adminga yuboradi."""
        def f(k, n):
            v = req.get(k, "")
            return v.strip()[:n] if isinstance(v, str) else ""
        frm, sub, dt, text, url = f("from", 200), f("subject", 300), f("date", 60), f("text", 3300), f("url", 400)
        if not (frm or text):
            return {"ok": False}
        def e(v, quote=False):
            return html.escape(v, quote=quote)
        msg = (f"📬 <b>{e(f('title', 80) or 'Email javobi')}</b>\nKimdan: {e(frm)}\nMavzu: {e(sub)}\n"
               f"Sana: {e(dt)}\n\n{e(text)}")
        if url.startswith("https://mail.google.com/"):
            msg += f"\n\n<a href=\"{e(url, quote=True)}\">Gmail'da ochish</a>"
        ok = self.bot.send_note(self.bot.admin, msg) is not None
        self.bot.store.event("mail", x=f"{frm}: {sub}")
        log("email javobi adminga yuborildi:", frm)
        return {"ok": ok}

    # ---------------- HTTP
    def handler(self):
        web = self

        class H(BaseHTTPRequestHandler):
            server_version = "x"
            sys_version = ""

            def log_message(self, *a):
                pass

            def ip(self):
                return (self.headers.get("X-Forwarded-For") or self.client_address[0]).split(",")[0].strip()

            def send(self, code, body=b"", ctype="text/plain; charset=utf-8"):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Content-Security-Policy", WEB_CSP)
                self.send_header("Strict-Transport-Security", "max-age=31536000")
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            def route(self):
                pre = "/" + web.path + "/"
                p = urllib.parse.urlsplit(self.path).path
                if not web.path or not p.startswith(pre):
                    return None
                return p[len(pre):]

            def do_GET(self):
                r = self.route()
                if r is None or r not in WEB_FILES:
                    return self.send(404, b"not found")
                fn, ctype = WEB_FILES[r]
                try:
                    body = open(os.path.join(WEB_DIR, fn), "rb").read()
                except OSError:
                    return self.send(404, b"not found")
                self.send(200, body, ctype)

            do_HEAD = do_GET

            def do_POST(self):
                r = self.route()
                ip = self.ip()
                if r not in ("api/stats", "api/action", "api/events", "api/mail"):
                    return self.send(404, b"not found")
                if web.blocked(ip):
                    return self.send(429, b"too many")
                try:
                    n = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    n = -1
                if not 0 < n <= 16384:
                    web.failed(ip, "hajm")
                    return self.send(400, b"bad")
                try:
                    req = json.loads(self.rfile.read(n))
                    assert isinstance(req, dict)
                except Exception:
                    web.failed(ip, "json")
                    return self.send(400, b"bad")
                if r == "api/mail":
                    key = req.get("key")
                    if not (len(MAILHOOK_KEY) >= 32 and isinstance(key, str)
                            and hmac.compare_digest(key.encode(), MAILHOOK_KEY.encode())):
                        web.failed(ip, "mail kaliti")
                        return self.send(403, b"forbidden")
                    try:
                        out = web.mail(req)
                    except Exception as e:
                        log("mail xato:", repr(e))
                        return self.send(500, b"error")
                    return self.send(200, json.dumps(out).encode(), "application/json")
                if not check_init_data(req.get("initData"), web.token, web.bot.admin):
                    web.failed(ip, "imzo")
                    return self.send(403, b"forbidden")
                try:
                    out = (web.stats() if r == "api/stats" else web.events(req) if r == "api/events"
                           else web.action(req))
                except Exception as e:
                    log("mini app xato:", repr(e))
                    return self.send(500, b"error")
                self.send(200, json.dumps(out, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        return H

    def serve(self):
        srv = ThreadingHTTPServer(("127.0.0.1", self.port), self.handler())
        srv.daemon_threads = True
        log("mini app:", f"127.0.0.1:{self.port} da ishlayapti")
        srv.serve_forever()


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
            {"command": "check", "description": "Kuzatuvlarimni hozir tekshirish"},
            {"command": "help", "description": "Bot qanday ishlaydi"}]
    tg.call("setMyCommands", commands=cmds)
    try:
        tg.call("setMyCommands", language_code="ru", commands=[
            {"command": "start", "description": "Главное меню"},
            {"command": "check", "description": "Проверить мои отслеживания"},
            {"command": "help", "description": "Как работает бот"}])
    except Exception as e:
        log("ruscha buyruqlar:", e)
    admin = int(TG_CHAT_ID)
    try:  # adminning o'zida /stats ham ko'rinadi
        tg.call("setMyCommands", commands=cmds + [{"command": "stats", "description": "Statistika"}],
                scope={"type": "chat", "chat_id": admin})
    except Exception as e:
        log("admin buyruqlari:", e)

    store = Store(admin)
    bot = Bot(tg, rail, store, admin)
    bot.me, bot.me_id = me["username"], me["id"]
    bot.gift_existing()
    if OLD_TG_TOKEN and OLD_TG_TOKEN != TG_TOKEN:
        bot.old_tg = TG(OLD_TG_TOKEN)
        log("eski bot:", "@" + bot.old_tg.call("getMe")["username"], "-> yangi manzilni ko'rsatadi")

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
    threading.Thread(target=bot.bus_loop, args=(stop,), daemon=True).start()
    if bot.old_tg:
        threading.Thread(target=bot.old_loop, args=(stop,), daemon=True).start()
    if WEBAPP_PATH and len(WEBAPP_PATH) >= 16:
        threading.Thread(target=AdminWeb(bot, TG_TOKEN, WEBAPP_PATH).serve, daemon=True).start()
        if WEBAPP_URL.startswith("https://"):
            try:  # mini app tugmasi faqat admin chatida (pastki chap "Menu" tugmasi)
                tg.call("setChatMenuButton", chat_id=admin, menu_button={
                    "type": "web_app", "text": "📊 Statistika", "web_app": {"url": WEBAPP_URL}})
            except Exception as e:
                log("mini app tugmasi:", e)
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
                if upd.get("pre_checkout_query"):
                    try:
                        bot.on_precheckout(upd["pre_checkout_query"])
                    except Exception as e:
                        log("to'lov tekshiruvi xato:", repr(e))
                    continue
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
                        bot.touch(uid, frm)
                        if cq and cq.get("message"):
                            bot.on_callback(uid, cq)
                        elif m and m.get("successful_payment"):
                            bot.on_paid(uid, m["successful_payment"])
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
        # samolyot: python bot.py --test 18.12.2026 TAS TMJ
        code = {n.lower(): c for n, c in CITIES}
        a, b = sys.argv[3], sys.argv[4]
        if is_bus(a):  # avtobus: python bot.py --test 17.12.2026 b1726 b1718
            tr = Bus().trains(a, b, dd)
        elif is_air(a) and a.isupper():
            tr = Air().trains(a, b, dd)
        else:
            tr = Rail().trains(code[a.lower()], code[b.lower()], dd)
        print(f"{a} → {b}, {dd}: {len(tr)} ta reys/poyezd")
        for o in offers(tr).values():
            print(offer_text(o).replace("<b>", "").replace("</b>", "")
                  .replace("<i>", "").replace("</i>", ""), "\n")
        sys.exit(0)
    main()
