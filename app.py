import calendar
import json
import os
import html as _html
from io import BytesIO
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import requests
import streamlit as st
import streamlit.components.v1 as components

st.set_page_config(page_title="بريق الأنوار", layout="wide")

# ---- قفل الدخول (ملف app_lock.py) ----
try:
    from app_lock import require_login
    require_login()
except ImportError:
    pass

# =====================  الإعدادات  =====================
# أصناف الوصل (التجهيز)
ITEMS = ["ريد", "يوز", "نت فارغ", "نت شهري", "بلانك", "مميز",
         "راوتر صغير", "راوتر كبير", "خطوط مميزة"]
# أصناف جرد المخزن
STOCK_ITEMS = ["بلانك", "خط انترنيت", "خط ريد", "خط نت 40", "خط يووز", "راوتر", "ماي فاي"]
# كل صنف بالوصل ينخصم من أي صنف بالمخزن (مميز وخطوط مميزة مو بالجرد)
ITEM_TO_STOCK = {
    "ريد": "خط ريد",
    "يوز": "خط يووز",
    "نت فارغ": "خط انترنيت",
    "نت شهري": "خط نت 40",
    "بلانك": "بلانك",
    "راوتر كبير": "راوتر",
    "راوتر صغير": "ماي فاي",
}
OPENING_DEFAULT = {"بلانك": 350, "خط انترنيت": 406, "خط ريد": 4818, "خط نت 40": 85,
                   "خط يووز": 538, "راوتر": 14, "ماي فاي": 0}
DAYS_AR = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
MONTHS_AR = ["كانون الثاني", "شباط", "آذار", "نيسان", "أيار", "حزيران", "تموز", "آب",
             "أيلول", "تشرين الأول", "تشرين الثاني", "كانون الأول"]
IRAQ = timezone(timedelta(hours=3))
KIND_LBL = {"in": "استلام", "ret": "مسترجع"}
KIND_REV = {v: k for k, v in KIND_LBL.items()}
try:
    BASE = os.path.dirname(os.path.abspath(__file__))
except NameError:
    BASE = "."
LOCAL_FILE = os.path.join(BASE, "store.json")   # تخزين مؤقت يستخدم فقط إذا Supabase مو مربوط


def _secret(name):
    try:
        if name in st.secrets:
            return str(st.secrets[name]).strip()
    except Exception:
        pass
    return os.environ.get(name, "").strip()


SB_URL = _secret("SUPABASE_URL")
SB_KEY = _secret("SUPABASE_KEY")
USE_DB = bool(SB_URL and SB_KEY)


def now_iraq():
    return datetime.now(IRAQ)


def fmt_time(dt):
    h = dt.hour
    suffix = "ص" if h < 12 else "م"
    h12 = h % 12 or 12
    return "{:02d}:{:02d} {}".format(h12, dt.minute, suffix)


def n0(v):
    return "{:,.0f}".format(v)


def num_or_none(v):
    try:
        f = float(v)
        return None if f != f else f
    except Exception:
        return None


def to_int(v):
    try:
        f = float(v)
        return 0 if f != f else int(f)
    except Exception:
        return 0


# =====================  طبقة البيانات (Supabase أو ملف محلي)  =====================
class SB:
    def __init__(self, url, key):
        self.base = url.rstrip("/") + "/rest/v1"
        self.h = {"apikey": key, "Content-Type": "application/json"}
        if not key.startswith("sb_"):          # المفاتيح القديمة (JWT) تحتاج Bearer، الجديدة (sb_secret_...) لا
            self.h["Authorization"] = "Bearer " + key

    @staticmethod
    def _check(r):
        if not r.ok:
            raise RuntimeError("Supabase " + str(r.status_code) + ": " + r.text[:300])
        return r

    def get_all(self, table, params=None):
        out, step, off = [], 1000, 0
        while True:
            h = dict(self.h)
            h["Range-Unit"] = "items"
            h["Range"] = str(off) + "-" + str(off + step - 1)
            r = self._check(requests.get(self.base + "/" + table, headers=h, params=params or {}, timeout=30))
            chunk = r.json()
            out += chunk
            if len(chunk) < step:
                return out
            off += step

    def insert(self, table, data, upsert_on=None):
        h = dict(self.h)
        h["Prefer"] = "return=representation" + (",resolution=merge-duplicates" if upsert_on else "")
        params = {"on_conflict": upsert_on} if upsert_on else {}
        r = self._check(requests.post(self.base + "/" + table, headers=h, params=params, json=data, timeout=60))
        return r.json()

    def update(self, table, col, val, data):
        r = self._check(requests.patch(self.base + "/" + table, headers=self.h,
                                       params={col: "eq." + str(val)}, json=data, timeout=30))
        return r

    def delete(self, table, col, op, val):
        return self._check(requests.delete(self.base + "/" + table, headers=self.h,
                                           params={col: op + "." + str(val)}, timeout=30))


def _sb():
    return SB(SB_URL, SB_KEY)


def _local_load():
    try:
        with open(LOCAL_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        d = {}
    d.setdefault("agents", [])
    d.setdefault("settings", {})
    d.setdefault("receipts", [])
    d.setdefault("movements", [])
    d.setdefault("last_no", 0)
    d.setdefault("next_mov", 1)
    return d


def _local_save(d):
    with open(LOCAL_FILE, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)


# ---- الوكلاء ----
@st.cache_data(ttl=30, show_spinner=False)
def load_agents():
    if USE_DB:
        return _sb().get_all("agents", {"select": "name,number,rep", "order": "name.asc"})
    return _local_load()["agents"]


def save_agents(agents):
    if USE_DB:
        db = _sb()
        db.delete("agents", "number", "not.is", "null")
        for i in range(0, len(agents), 500):
            db.insert("agents", agents[i:i + 500], upsert_on="number")
    else:
        d = _local_load()
        d["agents"] = agents
        _local_save(d)
    load_agents.clear()


# ---- الإعدادات (الرصيد
