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
         "راوتر صغير", "راوتر كبير", "خطوط مميزة",
         "راوتر فارغ", "ماي فاي فارغ", "راوتر متوسط فارغ", "خط زيارة"]
# أصناف جرد المخزن
STOCK_ITEMS = ["بلانك", "خط انترنيت", "خط ريد", "خط نت 40", "خط يووز", "راوتر", "ماي فاي",
               "راوتر فارغ", "ماي فاي فارغ", "راوتر متوسط فارغ"]
# كل صنف بالوصل ينخصم من أي صنف بالمخزن (مميز وخطوط مميزة مو بالجرد)
ITEM_TO_STOCK = {
    "ريد": "خط ريد",
    "يوز": "خط يووز",
    "نت فارغ": "خط انترنيت",
    "نت شهري": "خط نت 40",
    "بلانك": "بلانك",
    "راوتر كبير": "راوتر",
    "راوتر صغير": "ماي فاي",
    "راوتر فارغ": "راوتر فارغ",
    "ماي فاي فارغ": "ماي فاي فارغ",
    "راوتر متوسط فارغ": "راوتر متوسط فارغ",
}
OPENING_DEFAULT = {"بلانك": 350, "خط انترنيت": 406, "خط ريد": 4818, "خط نت 40": 85,
                   "خط يووز": 538, "راوتر": 14, "ماي فاي": 0,
                   "راوتر فارغ": 0, "ماي فاي فارغ": 0, "راوتر متوسط فارغ": 0}
DAYS_AR = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
MONTHS_AR = ["كانون الثاني", "شباط", "آذار", "نيسان", "أيار", "حزيران", "تموز", "آب",
             "أيلول", "تشرين الأول", "تشرين الثاني", "كانون الأول"]
# True = السعر وإجمالي كل سطر يطلعون على الوصل | False = يختفون (يبقون بالحسابات بس)
SHOW_PRICES_ON_RECEIPT = True
# True = مجموع الوصل (الإجمالي، الضريبة، الخصم، المدفوع، الباقي، الدين) يطلع تحت الجدول | False = يطلع بس إجمالي الخطوط
SHOW_TOTALS_ON_RECEIPT = True
CUR_PRICES = {}          # جدول الأسعار الحالي (يتحدد بعد تحميل الإعدادات)
IRAQ = timezone(timedelta(hours=3))
KIND_LBL = {"in": "استلام", "ret": "مسترجع"}
KIND_REV = {v: k for k, v in KIND_LBL.items()}
TABB_OPTS = ["بدون", "10", "12", "15", "صفر"]
PRICE_TABBS = ["بدون", "10", "12", "15"]          # أعمدة جدول الأسعار (صفر = سعره 0 دائماً)
# التبب المسموح لكل صنف (الباقي: بدون فقط)
TABB_ALLOWED = {
    "ريد": ["بدون", "15", "صفر"], "يوز": ["بدون", "15", "صفر"],
    "نت فارغ": ["بدون", "10", "12", "صفر"],
    "مميز": ["بدون", "صفر"], "خطوط مميزة": ["بدون", "صفر"],
}
ENTRY_LBL = {"pay": "دفعة مستلمة", "disc": "خصم", "open": "رصيد سابق"}
ENTRY_REV = {v: k for k, v in ENTRY_LBL.items()}
# الخطوط (ريد، يوز، نت فارغ، مميز، خطوط مميزة) كلها 2000. الشهري والبلانك والراوترات تبقى بأسعارها
DEFAULT_PRICES = {it_: {"بدون": 2000, "10": 2000, "12": 2000, "15": 2000}
                  for it_ in ["ريد", "يوز", "نت فارغ", "مميز", "خطوط مميزة"]}
for it_ in ["راوتر فارغ", "ماي فاي فارغ", "راوتر متوسط فارغ", "خط زيارة"]:
    DEFAULT_PRICES[it_] = {"بدون": 0, "10": None, "12": None, "15": None}   # السعر يتغير من الحسابات
for it_, pr_ in [("نت شهري", 40000), ("بلانك", 4500), ("راوتر صغير", 79000), ("راوتر كبير", 129000)]:
    DEFAULT_PRICES[it_] = {"بدون": pr_, "10": None, "12": None, "15": None}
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


def sel_col(label, options, default=None):
    # غير إجباري: الصف الجديد ينقبل فوراً حتى لو لسه ما حددت كل الخانات (ترتيب الاختيار ما يهم)
    try:
        return st.column_config.SelectboxColumn(label, options=options, default=default, required=False)
    except TypeError:
        return st.column_config.SelectboxColumn(label, options=options, required=False)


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

    def max_no(self, table, col):
        r = self._check(requests.get(self.base + "/" + table, headers=self.h,
                                     params={"select": col, "order": col + ".desc", "limit": "1"}, timeout=30))
        j = r.json()
        return int(j[0][col]) if j else 0

    def update_in(self, table, col, values, data):
        vals = ",".join(str(v) for v in values)
        return self._check(requests.patch(self.base + "/" + table, headers=self.h,
                                          params={col: "in.(" + vals + ")"}, json=data, timeout=60))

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
    d.setdefault("entries", [])
    d.setdefault("next_entry", 1)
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


# ---- الإعدادات (الرصيد الافتتاحي) ----
@st.cache_data(ttl=30, show_spinner=False)
def load_settings():
    s = {"base_date": "2026-11-01", "base_qty": dict(OPENING_DEFAULT),
         "prices": {k: dict(v) for k, v in DEFAULT_PRICES.items()}}
    if USE_DB:
        for r in _sb().get_all("settings", {"select": "key,value"}):
            s[r["key"]] = r["value"]
    else:
        s.update(_local_load()["settings"])
    saved_p = s.pop("prices_v3", None)
    s["prices"] = saved_p if isinstance(saved_p, dict) else {k: dict(v) for k, v in DEFAULT_PRICES.items()}
    for it in ITEMS:
        if it not in s["prices"]:
            s["prices"][it] = dict(DEFAULT_PRICES.get(it, {"بدون": 0}))
        cur = s["prices"][it]
        for k_, v_ in DEFAULT_PRICES.get(it, {}).items():
            cur.setdefault(k_, v_)
    return s


def save_setting(key, value):
    if USE_DB:
        _sb().insert("settings", {"key": key, "value": value}, upsert_on="key")
    else:
        d = _local_load()
        d["settings"][key] = value
        _local_save(d)
    load_settings.clear()


# ---- الوصولات ----
@st.cache_data(ttl=5, show_spinner=False)
def load_receipts():
    if USE_DB:
        out = []
        for r in _sb().get_all("receipts", {"select": "*", "order": "no.asc"}):
            out.append({
                "no": r["no"], "date": r["date"], "time": r.get("time") or "",
                "due": r.get("due") or r["date"], "name": r.get("name") or "",
                "number": r.get("number") or "", "rep": r.get("rep") or "",
                "rows": r.get("items") or [], "prev_debt": float(r.get("prev_debt") or 0),
                "discount": float(r.get("discount") or 0), "paid": float(r.get("paid") or 0),
                "total": float(r.get("total") or 0), "cancelled": bool(r.get("cancelled")),
                "line_tax": float(r.get("line_tax") or 0),
            })
        return out
    return _local_load()["receipts"]


def add_receipt(rec):
    # يرجع رقم الوصل (تسلسلي من قاعدة البيانات)
    if USE_DB:
        row = {
            "date": rec["date"], "time": rec["time"], "due": rec["due"], "name": rec["name"],
            "number": rec["number"], "rep": rec["rep"], "items": rec["rows"],
            "prev_debt": rec["prev_debt"], "discount": rec["discount"], "paid": rec["paid"],
            "total": rec["total"], "cancelled": False,
        }
        if rec.get("line_tax"):
            row["line_tax"] = rec["line_tax"]      # يحتاج عمود line_tax (موجود بملف SQL المحدّث)
        db = _sb()
        no = None
        for _try in range(5):
            try:
                no = db.insert("receipts", dict(row, no=db.max_no("receipts", "no") + 1))[0]["no"]
                break
            except RuntimeError as e:
                msg = str(e)
                if "23505" in msg or "409" in msg:          # رقم انحجز بنفس اللحظة: نعيد المحاولة
                    continue
                if "428C9" in msg or "non-DEFAULT" in msg or "identity" in msg.lower():
                    no = db.insert("receipts", row)[0]["no"]   # العمود لسه identity ALWAYS: الطريقة القديمة
                    break
                raise
        if no is None:
            raise RuntimeError("تعذر حجز رقم الوصل، حاول مرة ثانية")
    else:
        d = _local_load()
        no = max([r["no"] for r in d["receipts"]], default=0) + 1
        d["last_no"] = no
        r2 = dict(rec)
        r2["no"] = no
        r2["cancelled"] = False
        d["receipts"].append(r2)
        _local_save(d)
    load_receipts.clear()
    return no


def set_receipt_cancelled(no, flag):
    if USE_DB:
        _sb().update("receipts", "no", no, {"cancelled": bool(flag)})
    else:
        d = _local_load()
        for r in d["receipts"]:
            if r["no"] == no:
                r["cancelled"] = bool(flag)
        _local_save(d)
    load_receipts.clear()


def update_receipt(no, rec, old_tax=0):
    # تعديل وصل محفوظ (الرقم والوقت والإلغاء ما يتغيرون)
    if USE_DB:
        row = {"date": rec["date"], "due": rec["due"], "name": rec["name"], "number": rec["number"],
               "rep": rec["rep"], "items": rec["rows"], "prev_debt": rec["prev_debt"],
               "discount": rec["discount"], "paid": rec["paid"], "total": rec["total"]}
        if rec.get("line_tax") or old_tax:
            row["line_tax"] = rec.get("line_tax", 0)
        _sb().update("receipts", "no", no, row)
    else:
        d = _local_load()
        for r in d["receipts"]:
            if r["no"] == no:
                r.update(rec)
        _local_save(d)
    load_receipts.clear()


def delete_receipt(no):
    # يحذف الوصل نهائياً ويرجّع الترقيم تسلسلي (الوصولات اللي بعده ينزل رقمها واحد). يرجع (نجح الترقيم، رسالة)
    if USE_DB:
        db = _sb()
        db.delete("receipts", "no", "eq", no)
        load_receipts.clear()
        later = db.get_all("receipts", {"select": "no", "no": "gt." + str(no), "order": "no.asc"})
        try:
            for r in later:
                db.update("receipts", "no", r["no"], {"no": int(r["no"]) - 1})
        except RuntimeError:
            load_receipts.clear()
            return False, ("انحذف الوصل بس الترقيم ما رجع تسلسلي. شغّل بـ Supabase مرة وحدة: "
                           "alter table receipts alter column no set generated by default;")
        load_receipts.clear()
        return True, ""
    d = _local_load()
    d["receipts"] = [r for r in d["receipts"] if r["no"] != no]
    for r in d["receipts"]:
        if r["no"] > no:
            r["no"] -= 1
    d["last_no"] = max([r["no"] for r in d["receipts"]], default=0)
    _local_save(d)
    load_receipts.clear()
    return True, ""


def apply_rep_changes(changes):
    # changes: [(no, name, old_rep, new_rep)] -> يحدّث اسم المندوب بالوصولات
    groups = {}
    for no, _, _, new in changes:
        groups.setdefault(new, []).append(no)
    if USE_DB:
        db = _sb()
        for new, nos in groups.items():
            for i in range(0, len(nos), 100):
                db.update_in("receipts", "no", nos[i:i + 100], {"rep": new})
    else:
        d = _local_load()
        new_by_no = {no: new for no, _, _, new in changes}
        for r in d["receipts"]:
            if r["no"] in new_by_no:
                r["rep"] = new_by_no[r["no"]]
        _local_save(d)
    load_receipts.clear()


# ---- حركات المخزن (استلام / مسترجع) ----
@st.cache_data(ttl=5, show_spinner=False)
def load_movements():
    if USE_DB:
        out = []
        for r in _sb().get_all("stock_movements", {"select": "*", "order": "date.asc,id.asc"}):
            out.append({"id": r["id"], "date": r["date"], "item": r["item"], "kind": r["kind"],
                        "qty": num_or_none(r["qty"]), "note": r.get("note") or ""})
        return out
    return [dict(m, qty=num_or_none(m.get("qty"))) for m in _local_load()["movements"]]


def add_movements(items):
    if USE_DB:
        _sb().insert("stock_movements", items)
    else:
        d = _local_load()
        for m in items:
            m2 = dict(m)
            m2["id"] = d["next_mov"]
            d["next_mov"] += 1
            d["movements"].append(m2)
        _local_save(d)
    load_movements.clear()


def update_movement(mid, data):
    if USE_DB:
        _sb().update("stock_movements", "id", mid, data)
    else:
        d = _local_load()
        for m in d["movements"]:
            if m["id"] == mid:
                m.update(data)
        _local_save(d)
    load_movements.clear()


def delete_movement(mid):
    if USE_DB:
        _sb().delete("stock_movements", "id", "eq", mid)
    else:
        d = _local_load()
        d["movements"] = [m for m in d["movements"] if m["id"] != mid]
        _local_save(d)
    load_movements.clear()


# ---- حركات الحسابات (دفعة / خصم / رصيد سابق) ----
@st.cache_data(ttl=5, show_spinner=False)
def load_entries():
    if USE_DB:
        out = []
        for r in _sb().get_all("account_entries", {"select": "*", "order": "date.asc,id.asc"}):
            out.append({"id": r["id"], "date": r["date"], "name": r.get("name") or "",
                        "number": r.get("number") or "", "kind": r["kind"],
                        "amount": num_or_none(r["amount"]), "reason": r.get("reason") or ""})
        return out
    return [dict(e, amount=num_or_none(e.get("amount"))) for e in _local_load()["entries"]]


def add_entries(items):
    if USE_DB:
        _sb().insert("account_entries", items)
    else:
        d = _local_load()
        for e in items:
            e2 = dict(e)
            e2["id"] = d["next_entry"]
            d["next_entry"] += 1
            d["entries"].append(e2)
        _local_save(d)
    load_entries.clear()


def update_entry(eid, data):
    if USE_DB:
        _sb().update("account_entries", "id", eid, data)
    else:
        d = _local_load()
        for e in d["entries"]:
            if e["id"] == eid:
                e.update(data)
        _local_save(d)
    load_entries.clear()


def delete_entry(eid):
    if USE_DB:
        _sb().delete("account_entries", "id", "eq", eid)
    else:
        d = _local_load()
        d["entries"] = [e for e in d["entries"] if e["id"] != eid]
        _local_save(d)
    load_entries.clear()


# =====================  قراءة ملف الوكلاء  =====================
def _decode_text(raw):
    if raw[:3] == b"\xef\xbb\xbf":
        return raw.decode("utf-8-sig", errors="ignore")
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", errors="ignore")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1256", errors="ignore")


def _read_table(raw):
    # يتعرف على نوع الملف الحقيقي (xlsx / xls / html / csv) بغض النظر عن امتداده
    head = raw[:2048]
    if head[:4] == b"PK\x03\x04":
        return pd.read_excel(BytesIO(raw), dtype=str, engine="openpyxl", usecols=[0, 1, 2])
    if head[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return pd.read_excel(BytesIO(raw), dtype=str, engine="xlrd", usecols=[0, 1, 2])
    text = _decode_text(raw)
    low = head.lower()
    if b"<html" in low or b"<table" in low or b"<!doctype" in low:
        from io import StringIO
        return pd.read_html(StringIO(text))[0].astype(str)
    from io import StringIO
    sep = "\t" if text[:4096].count("\t") > text[:4096].count(",") else ","
    return pd.read_csv(StringIO(text), sep=sep, dtype=str)


@st.cache_data(show_spinner="جاري قراءة ملف الوكلاء (مرة وحدة بس)...", max_entries=2)
def parse_agents(raw):
    df = _read_table(raw)
    cols = df.shape[1]
    name = df.iloc[:, 0].fillna("").astype(str).str.strip()
    num = (df.iloc[:, 1].fillna("").astype(str).str.strip() if cols > 1 else pd.Series([""] * len(df)))
    rep = (df.iloc[:, 2].fillna("").astype(str).str.strip() if cols > 2 else pd.Series([""] * len(df)))
    num = num.str.replace(r"\.0$", "", regex=True)
    out = pd.DataFrame({"name": name, "number": num, "rep": rep})
    bad = {"", "nan", "none"}
    out = out[~out["name"].str.lower().isin(bad) & ~out["number"].str.lower().isin(bad)]
    out = out.drop_duplicates(subset="number")
    out["rep"] = out["rep"].where(~out["rep"].str.lower().isin(bad), "")
    return out.to_dict("records")


# =====================  تصميم الوصل  =====================
def receipt_html(no, date_s, time_s, due_s, name, number, rep, rows,
                 prev_debt, discount, paid, printable, preview, autoprint=False, line_tax=0):
    if CUR_PRICES:      # السعر ينحسب حياً من جدول الأسعار (إلا اللي تعدّل يدوياً بالحسابات)
        rows = [dict(r, price=line_price(r, CUR_PRICES)) for r in rows]
    subtotal = sum(r["qty"] * r["price"] for r in rows)
    remaining = subtotal + line_tax - discount - paid
    total_debt = prev_debt + remaining

    show = SHOW_PRICES_ON_RECEIPT
    body_rows = ""
    for i, r in enumerate(rows, start=1):
        tb_ = r.get("tabb")
        lbl_ = r["item"] + (" (" + tabb_label(tb_) + ")" if tabb_label(tb_) else "")
        if show:
            body_rows += ("<tr><td>{}</td><td class='item'>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>"
                          ).format(i, _html.escape(lbl_), n0(r["qty"]), n0(r["price"]), n0(r["qty"] * r["price"]))
        else:
            body_rows += ("<tr><td>{}</td><td class='item'>{}</td><td>{}</td></tr>"
                          ).format(i, _html.escape(lbl_), n0(r["qty"]))
    total_qty = sum(r["qty"] for r in rows)
    thead = ("<tr><th>م</th><th>الصنف</th><th>الكمية</th><th>السعر</th><th>الإجمالي</th></tr>" if show
             else "<tr><th>م</th><th>الصنف</th><th>الكمية</th></tr>")
    bal_cell = ('<div style="grid-column:span 4"><div class="h">الرصيد الحالي</div>'
                '<div class="v" style="font-size:15px">{debt}</div></div>') if (show and SHOW_TOTALS_ON_RECEIPT) else ""

    watermark = "<div class='wm'>معاينة</div>" if preview else ""
    script = ""
    btn = ""
    if printable:
        btn = ("<div class='noprint'>"
               "<button onclick='pr(1)'>🖨️ طباعة وصل واحد</button> "
               "<button onclick='pr(2)'>🖨️ طباعة نسختين على ورقة A4</button></div>")
        script = ("<script>"
                  "function fit(){var d=document.body.classList.contains('dbl');var av=d?500:1040;"
                  "document.querySelectorAll('.sheet').forEach(function(sh){var w=sh.parentNode;"
                  "sh.style.transform='';w.style.height='';var h=sh.offsetHeight;if(!h)return;var k=Math.min(1,av/h);"
                  "if(k<1){sh.style.transformOrigin='top center';sh.style.transform='scale('+k+')';w.style.height=(h*k)+'px';}});}"
                  "function unfit(){document.querySelectorAll('.sheet').forEach(function(sh){sh.style.transform='';sh.parentNode.style.height='';});}"
                  "function pr(n){document.body.classList.toggle('dbl',n==2);fit();window.print();}"
                  "window.onbeforeprint=fit;"
                  "window.onafterprint=function(){unfit();document.body.classList.remove('dbl')};"
                  + ("window.onload=function(){setTimeout(function(){pr(2)},700)};" if autoprint else "")
                  + "</script>")

    head = """
<html dir="rtl"><head><meta charset="utf-8">
<link href="https://fonts.googleapis.com/css2?family=Aref+Ruqaa:wght@700&family=Cairo:wght@400;600;700&display=swap" rel="stylesheet">
<style>
@page{size:A4 portrait;margin:6mm}
:root{--navy:#14213d;--gold:#c9a24a;--gold2:#f1d98a;--cream:#fbf7ec;--ink:#111}
*{box-sizing:border-box}
body{margin:0;font-family:'Cairo',Tahoma,sans-serif;color:var(--ink);background:#fff;-webkit-print-color-adjust:exact;print-color-adjust:exact}
.sheet{position:relative;width:100%;max-width:198mm;margin:4px auto;padding:10px 14px;border:2px double var(--gold);background:var(--cream);overflow:hidden;break-inside:avoid;page-break-inside:avoid}
.sheet>*:not(.asia):not(.wm){position:relative}
.asia{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%) rotate(-25deg);font:700 100px Arial,Helvetica,sans-serif;color:rgba(193,18,31,.08);pointer-events:none;white-space:nowrap}
.wm{position:absolute;top:4px;left:8px;font-size:12px;color:#999;font-weight:700}
.head{display:flex;align-items:center;justify-content:space-between;border-bottom:1.5px solid var(--gold);padding-bottom:4px}
.brand{text-align:center;flex:1}
.brand .orn{color:#000;letter-spacing:8px;font-size:11px;line-height:1.2}
.brand .t{font-family:'Aref Ruqaa',serif;font-size:clamp(34px,7vw,48px);line-height:1.05;color:#000;white-space:nowrap}
.brand .ln{height:1.5px;width:60%;margin:0 auto 2px;background:linear-gradient(90deg,transparent,#000,transparent)}
.brand .s{font-size:9px;color:#000;letter-spacing:4px}
.box{background:var(--navy);color:#fff;border-radius:6px;padding:4px 10px;text-align:center;min-width:84px;font-size:11px}
.box b{display:block;font-size:14px;color:var(--gold2)}
.sp{width:84px}
.info{display:flex;gap:8px;margin:6px 0}
.cust{flex:2;border:1px solid var(--gold);border-radius:6px;overflow:hidden}
.cust div{display:flex;border-bottom:1px solid #e6dcc0}
.cust div:last-child{border:0}
.cust span{background:var(--navy);color:var(--gold2);padding:3px 8px;width:78px;font-weight:600;font-size:11px}
.cust em{font-style:normal;padding:3px 8px;font-weight:700;flex:1;font-size:12px}
.meta{flex:3;display:grid;grid-template-columns:repeat(4,1fr);gap:4px}
.meta>div{border:1px solid var(--gold);border-radius:6px;text-align:center;overflow:hidden}
.meta .h{background:var(--navy);color:var(--gold2);font-size:10px;padding:2px}
.meta .v{padding:3px 2px;font-weight:700;font-size:12px}
table{width:100%;border-collapse:collapse}
th{background:var(--navy);color:var(--gold2);padding:4px;font-size:11px}
td{padding:4px;text-align:center;border-bottom:1px solid #e1d6b5;font-size:12px}
td.item{text-align:right;font-weight:600}
.bottom{display:flex;gap:10px;margin-top:6px;align-items:stretch}
.tot{width:46%;border:1px solid var(--gold);border-radius:6px;overflow:hidden}
.tot div{display:flex;justify-content:space-between;padding:2px 8px;border-bottom:1px solid #e6dcc0;font-size:11px}
.tot div:last-child{border:0}
.tot .rem{background:var(--navy);color:var(--gold2);font-weight:700;font-size:13px}
.sigs{flex:1;display:flex;gap:6px;align-items:flex-end}
.sigs div{flex:1;text-align:center;font-size:10px}
.sigs hr{border:0;border-top:1px dashed #777;margin:26px 2px 3px}
.foot{text-align:center;margin-top:4px;color:var(--gold);font-size:10px;letter-spacing:3px}
.sw{overflow:hidden}
.copy2{display:none}
body.dbl .copy2{display:block}
.cut{text-align:center;color:#888;font-size:10px;letter-spacing:2px;margin:6px 0 2px}
.noprint{text-align:center;margin:10px}
button{background:var(--navy);color:var(--gold2);border:0;border-radius:8px;padding:8px 18px;font-size:14px;cursor:pointer;font-family:inherit;margin:2px}
@media print{.noprint{display:none} body{background:#fff} .sheet{margin:0 auto}}
</style></head><body>
"""
    sheet = """
<div class="sheet"><div class="asia">Asiacell</div>{wm}
 <div class="head">
  <div class="box">وصل تجهيز<b>مبيعات</b></div>
  <div class="brand">
   <div class="orn">❖ ✦ ❖</div>
   <div class="t">بريق الأنوار</div>
   <div class="ln"></div>
   <div class="s">BAREEQ AL-ANWAR</div>
  </div>
  <div class="sp"></div>
 </div>
 <div class="info">
  <div class="cust">
   <div><span>الاسم</span><em>{name}</em></div>
   <div><span>رقم المكتب</span><em>{number}</em></div>
   <div><span>المندوب</span><em>{rep}</em></div>
  </div>
  <div class="meta">
   <div><div class="h">رقم الوصل</div><div class="v">{no}</div></div>
   <div><div class="h">التاريخ</div><div class="v">{date}</div></div>
   <div><div class="h">الوقت</div><div class="v">{time}</div></div>
   <div><div class="h">الاستحقاق</div><div class="v">{due}</div></div>
   {balcell}
  </div>
 </div>
 <table>
  {thead}
  {rows}
 </table>
 <div class="bottom">
  {totblock}
  <div class="sigs"><div><hr>توقيع المستلم</div><div><hr>توقيع المجهّز</div><div><hr>توقيع مدير المبيعات</div></div>
 </div>
 <div class="foot">✦ شكراً لتعاملكم معنا ✦</div>
</div>
"""
    tot_full = """  <div class="tot">
   <div><span>الإجمالي</span><b>{subtotal}</b></div>
   <div><span>ضريبة خطوط</span><b>{tax}</b></div>
   <div><span>الخصم</span><b>{discount}</b></div>
   <div><span>المدفوع</span><b>{paid}</b></div>
   <div class="rem"><span>الباقي</span><b>{remaining}</b></div>
   <div><span>الدين السابق</span><b>{prev}</b></div>
   <div><span>الدين الكلي</span><b>{debt}</b></div>
  </div>"""
    tot_simple = '<div class="tot"><div><span>إجمالي الخطوط</span><b>' + n0(total_qty) + '</b></div></div>'
    totblock = tot_full if (show and SHOW_TOTALS_ON_RECEIPT) else tot_simple
    full = (head + "<div class='sw'>" + sheet + "</div>"
            + "<div class='copy2'><div class='cut'>✂ - - - - - - - - - - - - - - - - - - - - - -</div>"
            + "<div class='sw'>" + sheet + "</div></div>{btn}{script}</body></html>")
    full = full.replace("{totblock}", totblock).replace("{balcell}", bal_cell).replace("{thead}", thead)
    return full.replace("{wm}", watermark).replace("{name}", _html.escape(name)).replace(
        "{number}", _html.escape(number)).replace("{rep}", _html.escape(rep)).replace(
        "{no}", str(no)).replace("{date}", date_s).replace("{time}", time_s).replace(
        "{due}", due_s).replace("{rows}", body_rows).replace("{subtotal}", n0(subtotal)).replace(
        "{discount}", n0(discount)).replace("{paid}", n0(paid)).replace(
        "{remaining}", n0(remaining)).replace("{prev}", n0(prev_debt)).replace(
        "{debt}", n0(total_debt)).replace("{btn}", btn).replace("{script}", script).replace("{tax}", n0(line_tax))






def rep_changes(receipts, agents):
    # يطابق كل وصل مع المكتب بملف الوكلاء (بالرقم، وإذا ما لقى بالاسم) ويرجع الوصولات اللي مندوبها مختلف
    by_num = {str(a["number"]).strip(): a for a in agents}
    by_name = {}
    for a in agents:
        by_name.setdefault(str(a["name"]).strip(), a)
    out = []
    for r in receipts:
        a = by_num.get(str(r["number"]).strip()) or by_name.get(str(r["name"]).strip())
        if not a:
            continue
        new = str(a.get("rep") or "").strip()
        old = str(r.get("rep") or "").strip()
        if new and new != old:
            out.append((r["no"], r["name"], old, new))
    return out


def live_reps(receipts, agents):
    # اسم المندوب ينسحب دائماً من ملف الوكلاء الحالي (بالرقم، وإذا ما لقى بالاسم)
    by_num = {str(a["number"]).strip(): a for a in agents}
    by_name = {}
    for a in agents:
        by_name.setdefault(str(a["name"]).strip(), a)
    out = []
    for r in receipts:
        a = by_num.get(str(r["number"]).strip()) or by_name.get(str(r["name"]).strip())
        new = str(a.get("rep") or "").strip() if a else ""
        out.append(dict(r, rep=new) if new else r)
    return out


def receipts_table(shown, by_rep=False):
    # جدول الوصولات: عدد الخطوط المجهّزة لكل صنف. الوصل الملغي يطلع بالسالب. الصف الأول = المجموع الصافي
    cols = list(ITEMS)
    for r in shown:
        for row in r["rows"]:
            if row["item"] not in cols:
                cols.append(row["item"])
    cols = [c for c in cols if any(row["item"] == c for r in shown for row in r["rows"])]
    data = []
    order = (sorted(shown, key=lambda x: ((x.get("rep") or "\uffff"), -int(x["no"]))) if by_rep
             else list(reversed(shown)))
    for r in order:
        sg = -1 if r.get("cancelled") else 1
        cnt = {c: 0.0 for c in cols}
        for row in r["rows"]:
            cnt[row["item"]] += row["qty"]
        d = {"رقم الوصل": str(r["no"]), "التاريخ": r["date"], "المكتب": r["name"],
             "المندوب": r.get("rep") or "", "الحالة": "ملغي" if r.get("cancelled") else ""}
        for c in cols:
            d[c] = cnt[c] * sg
        d["إجمالي الخطوط"] = sum(cnt.values()) * sg
        data.append(d)
    df = pd.DataFrame(data)
    num_cols = cols + ["إجمالي الخطوط"]
    tot = {"رقم الوصل": "المجموع الصافي", "التاريخ": "", "المكتب": "", "المندوب": "", "الحالة": ""}
    for c in num_cols:
        tot[c] = float(df[c].sum())
    df = pd.concat([pd.DataFrame([tot]), df], ignore_index=True)
    return df, num_cols


def price_for(prices, item, tabb):
    # سعر الصنف حسب التبب. الخانة الفارغة = نفس سعر (بدون)
    if tabb == "صفر":
        return 0.0
    p = prices.get(item, {})
    v = p.get(tabb)
    if v is None or v != v:
        v = p.get("بدون")
    return float(v) if v is not None and v == v else 0.0


def allowed_tabbs(item):
    return TABB_ALLOWED.get(item, ["بدون"])


def tabb_problems(df):
    out = []
    for _, r in df.iterrows():
        q = float(r["الكمية"]) if pd.notna(r["الكمية"]) else 0.0
        if q <= 0:
            continue
        if pd.isna(r["الصنف"]):
            out.append("في صف بكمية " + "{:,.0f}".format(q) + " بدون صنف (اختار الصنف وإلا ما يطلع بالوصل)")
            continue
        item = str(r["الصنف"])
        tb = str(r["التبب"]) if pd.notna(r["التبب"]) else "بدون"
        if tb not in allowed_tabbs(item):
            out.append(item + ": تبب " + tb + " مو متاح (المتاح: " + " / ".join(allowed_tabbs(item)) + ")")
    return out


def line_price(row, prices):
    # السعر ينحسب حياً من جدول الأسعار (صنف + تبب)، إلا إذا انغيّر يدوياً من تبويب الحسابات (manual)
    if row.get("manual"):
        return float(row.get("price") or 0)
    return price_for(prices, row["item"], row.get("tabb") or "بدون")


def receipt_total(r, prices):
    return sum(float(x["qty"]) * line_price(x, prices) for x in r["rows"]) + float(r.get("line_tax") or 0)


def tabb_label(tabb):
    if not tabb or tabb == "بدون":
        return ""
    return "مجاني" if tabb == "صفر" else "تبب " + str(tabb)


def rows_from_editor(df, prices, keep=None):
    # السعر ينحسب تلقائياً من الصنف + التبب (جدول الأسعار). keep = أسعار وصل محفوظ تبقى مثل ما هي إذا الصنف والتبب ما تغيروا
    rows = []
    for _, r in df.iterrows():
        q = float(r["الكمية"]) if pd.notna(r["الكمية"]) else 0.0
        if pd.isna(r["الصنف"]) or q <= 0:
            continue
        item = str(r["الصنف"])
        tabb = str(r["التبب"]) if pd.notna(r["التبب"]) else "بدون"
        if keep and (item, tabb) in keep:
            rows.append({"item": item, "tabb": tabb, "qty": q, "price": float(keep[(item, tabb)]), "manual": True})
        else:
            rows.append({"item": item, "tabb": tabb, "qty": q, "price": price_for(prices, item, tabb)})
    return rows


ACC_COLS = ["المكتب", "الرقم", "مجهّز", "رصيد سابق", "مطلوب", "مستلم", "خصم", "سبب الخصم", "متبقي"]
ACC_NUM = ["مجهّز", "رصيد سابق", "مطلوب", "مستلم", "خصم", "متبقي"]


def acct_key(name, number):
    return (str(name).strip(), str(number).strip())


def accounts_table(receipts, entries, prices):
    # كل مكتب (نفس الاسم + نفس الرقم) = حساب واحد. الوصل الملغي ما ينحسب
    acc = {}

    def get(k):
        return acc.setdefault(k, {"sup": 0.0, "open": 0.0, "recv": 0.0, "disc": 0.0, "why": [], "cnt": {}})

    for r in receipts:
        if r.get("cancelled"):
            continue
        a = get(acct_key(r["name"], r["number"]))
        a["sup"] += receipt_total(r, prices)
        a["recv"] += float(r.get("paid") or 0)
        for row in r["rows"]:
            a["cnt"][row["item"]] = a["cnt"].get(row["item"], 0.0) + float(row["qty"])
        d = float(r.get("discount") or 0)
        if d:
            a["disc"] += d
            a["why"].append("خصم بالوصل " + str(r["no"]))
    for e in entries:
        if e.get("amount") is None:
            continue
        a = get(acct_key(e["name"], e["number"]))
        if e["kind"] == "open":
            a["open"] += e["amount"]
        elif e["kind"] == "pay":
            a["recv"] += e["amount"]
        else:
            a["disc"] += e["amount"]
            a["why"].append(e.get("reason") or "")
    items_used = [it for it in ITEMS if any(a["cnt"].get(it) for a in acc.values())]
    for a in acc.values():
        for it in a["cnt"]:
            if it not in items_used:
                items_used.append(it)
    num_cols = list(ACC_NUM) + items_used + ["إجمالي الخطوط"]
    rows = []
    for (name, number), a in acc.items():
        need = a["sup"] + a["open"]
        row = {"المكتب": name, "الرقم": number, "مجهّز": a["sup"], "رصيد سابق": a["open"],
               "مطلوب": need, "مستلم": a["recv"], "خصم": a["disc"],
               "سبب الخصم": " ، ".join(x for x in a["why"] if x),
               "متبقي": need - a["recv"] - a["disc"]}
        for it in items_used:
            row[it] = a["cnt"].get(it, 0.0)
        row["إجمالي الخطوط"] = sum(a["cnt"].values())
        rows.append(row)
    cols = ACC_COLS + items_used + ["إجمالي الخطوط"]
    df = pd.DataFrame(rows, columns=cols)
    if df.empty:
        return df, num_cols
    df = df.sort_values("متبقي", ascending=False).reset_index(drop=True)
    tot = {"المكتب": "المجموع", "الرقم": "", "سبب الخصم": ""}
    for c in num_cols:
        tot[c] = float(df[c].sum())
    return pd.concat([pd.DataFrame([tot]), df], ignore_index=True), num_cols


def account_statement(receipts, entries, name, number, prices):
    key = acct_key(name, number)
    ev = []
    for r in receipts:
        if r.get("cancelled") or acct_key(r["name"], r["number"]) != key:
            continue
        d, n = str(r["date"]), int(r["no"])
        det = " ، ".join(
            x["item"] + ((" " + tabb_label(x.get("tabb"))) if tabb_label(x.get("tabb")) else "")
            + " × " + "{:,.0f}".format(x["qty"]) for x in r["rows"])
        ev.append((d, n * 10, "وصل رقم " + str(n) + (": " + det if det else ""), receipt_total(r, prices), 0.0))
        if r.get("paid"):
            ev.append((d, n * 10 + 1, "مدفوع بالوصل " + str(n), 0.0, float(r["paid"])))
        if r.get("discount"):
            ev.append((d, n * 10 + 2, "خصم بالوصل " + str(n), 0.0, float(r["discount"])))
    for e in entries:
        if e.get("amount") is None or acct_key(e["name"], e["number"]) != key:
            continue
        seq = 10 ** 9 + int(e["id"])
        why = (" - " + e["reason"]) if e.get("reason") else ""
        if e["kind"] == "open":
            ev.append((str(e["date"]), seq, "رصيد سابق" + why, e["amount"], 0.0))
        elif e["kind"] == "pay":
            ev.append((str(e["date"]), seq, "دفعة مستلمة" + why, 0.0, e["amount"]))
        else:
            ev.append((str(e["date"]), seq, "خصم" + why, 0.0, e["amount"]))
    ev.sort(key=lambda x: (x[0], x[1]))
    bal, out = 0.0, []
    for d, _, desc, deb, cred in ev:
        bal += deb - cred
        out.append({"التاريخ": d, "البيان": desc, "مدين": deb, "دائن": cred, "الرصيد": bal})
    return pd.DataFrame(out, columns=["التاريخ", "البيان", "مدين", "دائن", "الرصيد"])

# =====================  حسابات المخزن  =====================
def stock_report(settings, receipts, movements, start, end):
    # start / end: تواريخ نصية YYYY-MM-DD (شاملة)
    items = STOCK_ITEMS
    base_date = settings["base_date"]
    opening = {i: float(settings["base_qty"].get(i, 0) or 0) for i in items}
    got = {i: 0.0 for i in items}
    ret = {i: 0.0 for i in items}
    out = {i: 0.0 for i in items}
    untracked = {}
    for m in movements:
        it, d, q_ = m["item"], m["date"], m.get("qty")
        if q_ is None or it not in opening or d < base_date or d > end:
            continue
        if d < start:
            opening[it] += q_
        elif m["kind"] == "in":
            got[it] += q_
        else:
            ret[it] += q_
    for r in receipts:
        d = r["date"]
        if r.get("cancelled") or d < base_date or d > end:
            continue
        for row in r["rows"]:
            tgt = ITEM_TO_STOCK.get(row["item"])
            if tgt is None:
                if d >= start:
                    untracked[row["item"]] = untracked.get(row["item"], 0) + row["qty"]
            elif d < start:
                opening[tgt] -= row["qty"]
            else:
                out[tgt] += row["qty"]
    rows = []
    for i in items:
        rows.append([i, got[i], opening[i], out[i], ret[i], opening[i] + got[i] + ret[i] - out[i]])
    return rows, untracked


def stock_table_html(head1, head2, rows):
    def td(v, bg, blank_zero=False):
        if isinstance(v, float):
            txt = "" if (blank_zero and v == 0) else "{:,.0f}".format(v)
        else:
            txt = _html.escape(str(v))
        return ("<td style='background:" + bg + ";color:#000;border:1px solid #888;padding:10px'>" + txt + "</td>")

    h = ("<div dir='rtl' style='overflow-x:auto'><table style='border-collapse:collapse;width:100%;"
         "text-align:center;font-size:18px;font-weight:700'>")
    h += "<tr><td colspan='6' style='background:#fff;color:#000;border:1px solid #888;padding:12px;font-size:22px'>" + head1 + "</td></tr>"
    h += "<tr><td colspan='6' style='background:#278b96;color:#000;border:1px solid #888;padding:10px'>" + head2 + "</td></tr>"
    h += "<tr><td colspan='6' style='background:#c4b27c;color:#000;border:1px solid #888;padding:10px'>جرد مخزن البريق</td></tr>"
    heads = [("الصنف", "#9a8a56"), ("استلام", "#d0d0d0"), ("المخزن", "#d0d0d0"),
             ("التجهيز", "#9a8a56"), ("المسترجع", "#d0d0d0"), ("المتبقي", "#d0d0d0")]
    h += "<tr>" + "".join(
        "<td style='background:" + bg + ";color:#000;border:1px solid #888;padding:10px'>" + t + "</td>"
        for t, bg in heads) + "</tr>"
    for r in rows:
        h += "<tr>" + td(r[0], "#e6e6e6") + td(r[1], "#e6d9b6", True) + td(r[2], "#e6d9b6") \
             + td(r[3], "#e6d9b6", True) + td(r[4], "#e6d9b6", True) + td(r[5], "#e6e6e6") + "</tr>"
    h += "<tr>" + td("مجموع الاستلامات", "#9a8a56") + td(float(sum(r[1] for r in rows)), "#d9c98f", True) \
         + "<td colspan='4' style='background:#e6e6e6;border:1px solid #888'></td></tr>"
    h += "</table></div>"
    return h


def received_totals(settings, movements, start, end):
    # مجموع الاستلامات: للفترة، ومن الرصيد الافتتاحي لحد نهاية الفترة
    base = settings["base_date"]
    per = {i: 0.0 for i in STOCK_ITEMS}
    allt = {i: 0.0 for i in STOCK_ITEMS}
    for m in movements:
        q_, it, d = m.get("qty"), m["item"], m["date"]
        if q_ is None or it not in per or m["kind"] != "in" or d < base or d > end:
            continue
        allt[it] += q_
        if d >= start:
            per[it] += q_
    return [[i, per[i], allt[i]] for i in STOCK_ITEMS]




# =====================  الواجهة  =====================
st.title("✦ بريق الأنوار ✦")

# على Streamlit Cloud الملفات المحلية تنمسح عند كل إعادة تشغيل، فنمنع العمل بدون قاعدة بيانات
ON_CLOUD = BASE.startswith("/mount") or BASE.startswith("/app")
if not USE_DB and ON_CLOUD:
    st.error("⚠️ قاعدة البيانات مو مربوطة، والبيانات (المخزن والوصولات) راح تضيع مع أي تحديث للصفحة. "
             "وقفت التطبيق لحد ما تربطها.")
    st.markdown(
        "1. اعمل مشروع مجاني بـ supabase.com\n"
        "2. SQL Editor ← الصق ملف `supabase_setup.sql` ← Run\n"
        "3. Streamlit Cloud ← Settings ← Secrets وأضف:\n"
    )
    st.code('SUPABASE_URL = "https://xxxx.supabase.co"\nSUPABASE_KEY = "مفتاح service_role"')
    st.stop()

try:
    agents = load_agents()
    settings = load_settings()
    receipts = load_receipts()
    movements = load_movements()
    receipts = live_reps(receipts, agents)
    CUR_PRICES = settings["prices"]
except Exception as e:
    st.error("تعذر الاتصال بقاعدة البيانات: " + str(e))
    st.info("تأكد من SUPABASE_URL و SUPABASE_KEY بالـ Secrets، ومن تشغيل ملف supabase_setup.sql.")
    st.stop()

if USE_DB and SB_KEY.startswith("sb_publishable_"):
    st.error("المفتاح اللي حاطه بالـ Secrets هو المفتاح العام (Publishable) وما يكدر يكتب بالقاعدة. "
             "ارجع لـ Supabase ← Project Settings ← API Keys وانسخ مفتاح Secret (يبدأ بـ sb_secret_) "
             "أو service_role من Legacy API keys.")
    st.stop()

if USE_DB:
    _kind = "secret" if SB_KEY.startswith("sb_secret_") else ("legacy" if SB_KEY.startswith("eyJ") else "؟")
    st.caption("✅ متصل بقاعدة البيانات (نوع المفتاح: " + _kind + ")")
    if st.button("🔄 تحديث البيانات", key="refresh_all"):
        st.cache_data.clear()
        st.rerun()
else:
    st.warning("⚠️ قاعدة البيانات مو مربوطة: البيانات تنحفظ مؤقتاً بملف محلي وتضيع عند إعادة التشغيل. "
               "أضف SUPABASE_URL و SUPABASE_KEY بالـ Secrets.")

tab_dispatch, tab_store, tab_receipts, tab_accounts = st.tabs(
    ["التجهيز", "المخزن", "الوصولات", "الحسابات"]
)

# ---------------- تبويب التجهيز ----------------
with tab_dispatch:
    with st.expander("ملف الوكلاء", expanded=not agents):
        up = st.file_uploader("ارفع ملف الوكلاء (مرة وحدة وينحفظ بقاعدة البيانات)", key="agents_up")
        if up is not None:
            sig = up.name + "|" + str(up.size)
            if st.session_state.get("agents_sig") != sig:
                try:
                    agents_new = parse_agents(up.getvalue())
                    if agents_new:
                        save_agents(agents_new)
                        try:
                            load_receipts.clear()
                            apply_rep_changes(rep_changes(load_receipts(), agents_new))
                        except Exception:
                            pass
                        st.session_state["agents_sig"] = sig
                        agents = agents_new
                        st.success("تم تحميل " + str(len(agents_new)) + " مكتب")
                    else:
                        st.error("انقرأ الملف بس ما لكيت مكاتب. المطلوب: A اسم المكتب، B الرقم، C المندوب.")
                except Exception as e:
                    st.error("تعذر قراءة/حفظ الملف: " + repr(e))
        if agents:
            st.caption("عدد المكاتب المحفوظة: " + str(len(agents)))

    seen = {}
    for a_ in agents:
        seen[a_["name"]] = seen.get(a_["name"], 0) + 1
    labels = [a_["name"] if seen[a_["name"]] == 1 else a_["name"] + " - " + a_["number"] for a_ in agents]

    kv = str(st.session_state.get("form_v", 0))
    nxt = (max([r["no"] for r in receipts]) + 1) if receipts else 1
    today = now_iraq().date()

    # الوصل يسار، التجهيز (الإدخال) يمين
    col_receipt, col_form = st.columns([3, 2], gap="large")

    with col_form:
        st.subheader("التجهيز")
        idx = st.selectbox("اسم المكتب (اكتب للبحث)", range(len(agents)),
                           format_func=lambda i: labels[i], index=None,
                           placeholder="ابحث عن المكتب...", key="office_sel" + kv)
        man_name = man_num = man_rep = ""
        if idx is not None:
            ag = agents[idx]
            st.caption("رقم المكتب: " + ag["number"] + "   |   المندوب: " + (ag["rep"] or "-"))
        else:
            if not agents:
                st.warning("ما انحمل ملف الوكلاء، اكتب المكتب يدوياً.")
            man_name = st.text_input("اسم المكتب (يدوي)", key="mn" + kv)
            m2, m3 = st.columns(2)
            with m2:
                man_num = st.text_input("رقم المكتب (يدوي)", key="mm" + kv)
            with m3:
                man_rep = st.text_input("المندوب (يدوي)", key="mr" + kv)

        d1, d2 = st.columns(2)
        with d1:
            date_val = st.date_input("التاريخ", value=today, key="d_date" + kv)
        with d2:
            due_val = st.date_input("الاستحقاق", value=today, key="d_due" + kv)

        st.write("الأصناف:")
        base = pd.DataFrame({"الصنف": ["ريد"], "التبب": ["بدون"], "الكمية": [0]})
        edited = st.data_editor(
            base, num_rows="dynamic", use_container_width=True, key="items_ed" + kv,
            column_config={
                "الصنف": sel_col("الصنف", ITEMS),
                "التبب": sel_col("التبب", TABB_OPTS, default="بدون"),
                "الكمية": st.column_config.NumberColumn("الكمية", min_value=0, step=1, format="%d"),
            },
        )
        st.caption("اختار الصنف والتبب والكمية بس. الأسعار تنحسب تلقائياً بتبويب الحسابات حسب التبب، وما تطلع على الوصل. "
                   "ريد ويوز: بدون أو 15 | نت فارغ: بدون أو 10 أو 12 | صفر = مجاني.")
        tabb_probs = tabb_problems(edited)
        if tabb_probs:
            st.warning(" | ".join(tabb_probs))
        k1, k2, k3 = st.columns(3)
        with k1:
            prev_debt = st.number_input("الدين السابق", min_value=0, value=0, step=1000, key="pd" + kv)
        with k2:
            discount = st.number_input("الخصم", min_value=0, value=0, step=1000, key="ds" + kv)
        with k3:
            paid = st.number_input("المدفوع", min_value=0, value=0, step=1000, key="pa" + kv)
        line_tax = st.number_input("ضريبة خطوط", min_value=0, value=0, step=1000, key="lt" + kv)

    rows = rows_from_editor(edited, settings["prices"])

    cur_name = agents[idx]["name"] if idx is not None else (man_name or "—")
    cur_num = agents[idx]["number"] if idx is not None else (man_num or "—")
    cur_rep = agents[idx]["rep"] if idx is not None else (man_rep or "—")

    if st.session_state.get("final_rec") and (idx is not None or rows or man_name):
        st.session_state.pop("final_rec", None)      # بدأت وصل جديد: نخفي الوصل المحفوظ تلقائياً

    with col_receipt:
        rec = st.session_state.get("final_rec")
        if rec:
            st.success("تم حفظ الوصل رقم " + str(rec["no"]) + " (وانخصم من المخزن تلقائياً). تكدر تطبعه من الأزرار تحته، والحقول صارت فارغة لوصل جديد.")
            auto = st.session_state.pop("autoprint", False)
            components.html(
                receipt_html(rec["no"], rec["date"], rec["time"], rec["due"], rec["name"],
                             rec["number"], rec["rep"], rec["rows"], rec["prev_debt"],
                             rec["discount"], rec["paid"], printable=True, preview=False,
                             autoprint=auto, line_tax=rec.get("line_tax", 0)),
                height=640, scrolling=True,
            )
            if st.button("➕ وصل جديد", type="primary", use_container_width=True):
                st.session_state["form_v"] = int(kv) + 1
                st.session_state.pop("final_rec", None)
                st.rerun()
        else:
            components.html(
                receipt_html(nxt, str(date_val), fmt_time(now_iraq()), str(due_val), cur_name,
                             cur_num, cur_rep, rows, prev_debt, discount, paid,
                             printable=False, preview=True, line_tax=line_tax),
                height=560, scrolling=True,
            )
            b_save, b_print = st.columns(2)
            with b_save:
                do_save = st.button("💾 حفظ فقط", use_container_width=True)
            with b_print:
                do_print = st.button("🖨️ حفظ وطباعة", type="primary", use_container_width=True)
            if do_save or do_print:
                if cur_name == "—":
                    st.error("اختار المكتب أو اكتب اسمه أول.")
                elif not rows:
                    st.error("اكتب كمية صنف واحد على الأقل.")
                elif tabb_probs:
                    st.error("صحح التبب أول: " + " | ".join(tabb_probs))
                else:
                    new_rec = {
                        "date": str(date_val), "time": fmt_time(now_iraq()), "due": str(due_val),
                        "name": cur_name, "number": cur_num, "rep": cur_rep, "rows": rows,
                        "prev_debt": prev_debt, "discount": discount, "paid": paid, "line_tax": line_tax,
                        "total": sum(r["qty"] * r["price"] for r in rows) + line_tax,
                    }
                    try:
                        new_rec["no"] = add_receipt(new_rec)
                        st.session_state["final_rec"] = new_rec
                        st.session_state["autoprint"] = bool(do_print)
                        st.session_state["form_v"] = int(kv) + 1      # يفرّغ كل الحقول للوصل الجاي
                        st.rerun()
                    except Exception as e:
                        st.error("ما كدرت أحفظ الوصل: " + str(e))

# ---------------- تبويب المخزن ----------------
with tab_store:
    st.subheader("جرد مخزن البريق")
    today_d = now_iraq().date()

    mode = st.radio("نوع الجرد", ["يومي", "شهري"], horizontal=True, key="st_mode")
    if mode == "يومي":
        p_day = st.date_input("التاريخ", value=today_d, key="st_day")
        start_d = end_d = p_day
        head1 = str(p_day.day) + "/" + str(p_day.month) + "/" + str(p_day.year)
        head2 = DAYS_AR[p_day.weekday()]
    else:
        mc1, mc2 = st.columns(2)
        with mc1:
            p_year = st.number_input("السنة", min_value=2024, max_value=2100, value=today_d.year, step=1, key="st_year")
        with mc2:
            p_month = st.selectbox("الشهر", list(range(1, 13)), index=today_d.month - 1,
                                   format_func=lambda m_: MONTHS_AR[m_ - 1], key="st_month")
        start_d = date(int(p_year), int(p_month), 1)
        end_d = date(int(p_year), int(p_month), calendar.monthrange(int(p_year), int(p_month))[1])
        head1 = "شهر " + MONTHS_AR[int(p_month) - 1] + " " + str(int(p_year))
        head2 = "من " + str(start_d.day) + "/" + str(start_d.month) + " إلى " + str(end_d.day) + "/" + str(end_d.month)

    report, untracked = stock_report(settings, receipts, movements, str(start_d), str(end_d))
    if str(start_d) < settings["base_date"]:
        st.warning("الفترة قبل تاريخ الرصيد الافتتاحي (" + settings["base_date"] + ")، الأرقام تبدأ منه.")
    st.markdown(stock_table_html(head1, head2, report), unsafe_allow_html=True)
    if untracked:
        st.caption("أصناف مجهّزة مو داخل الجرد: " + " ، ".join(k + " (" + n0(v) + ")" for k, v in untracked.items()))

    xdf = pd.DataFrame(report, columns=["الصنف", "استلام", "المخزن", "التجهيز", "المسترجع", "المتبقي"])
    xbuf = BytesIO()
    xdf.to_excel(xbuf, index=False)
    st.download_button("⬇️ تحميل الجرد (إكسل)", data=xbuf.getvalue(),
                       file_name="جرد_المخزن_" + str(end_d) + ".xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    rt = received_totals(settings, movements, str(start_d), str(end_d))
    with st.expander("📥 مجموع الاستلامات (محسوب تلقائياً)", expanded=True):
        rdf = pd.DataFrame(rt, columns=["الصنف", "استلامات هذي الفترة", "إجمالي الاستلامات من الرصيد الافتتاحي"])
        rdf.loc[len(rdf)] = ["المجموع", rdf.iloc[:, 1].sum(), rdf.iloc[:, 2].sum()]
        for c_ in rdf.columns[1:]:
            rdf[c_] = rdf[c_].map(lambda v_: int(v_))
        st.dataframe(rdf, hide_index=True, use_container_width=True)
    st.caption("المتبقي = المخزن (العابر) + الاستلام + المسترجع − التجهيز. التجهيز ينخصم تلقائياً من الوصولات.")

    # ---- استلام أوردر ----
    rv = str(st.session_state.get("rc_v", 0))
    with st.expander("➕ استلام أوردر جديد"):
        r1, r2 = st.columns(2)
        with r1:
            r_date = st.date_input("تاريخ الاستلام", value=today_d, key="rc_date" + rv)
        with r2:
            r_ref = st.text_input("رقم / ملاحظة الأوردر", key="rc_ref" + rv)
        r_ed = st.data_editor(
            pd.DataFrame({"الصنف": [STOCK_ITEMS[0]], "الكمية": [0]}),
            num_rows="dynamic", use_container_width=True, key="rc_ed" + rv,
            column_config={
                "الصنف": st.column_config.SelectboxColumn("الصنف", options=STOCK_ITEMS, required=True),
                "الكمية": st.column_config.NumberColumn("الكمية", min_value=0, step=1, format="%d"),
            },
        )
        if st.button("حفظ الاستلام", type="primary", key="rc_save"):
            batch = []
            for _, r in r_ed.iterrows():
                if pd.notna(r["الصنف"]) and pd.notna(r["الكمية"]) and r["الكمية"] > 0 and r["الصنف"] in STOCK_ITEMS:
                    batch.append({"date": str(r_date), "item": str(r["الصنف"]), "kind": "in",
                                  "qty": float(r["الكمية"]), "note": r_ref})
            if not batch:
                st.error("اكتب كمية صنف واحد على الأقل.")
            else:
                try:
                    add_movements(batch)
                    st.session_state["rc_v"] = int(rv) + 1
                    st.rerun()
                except Exception as e:
                    st.error("ما انحفظ: " + str(e))

    # ---- مسترجع ----
    tv = str(st.session_state.get("rt_v", 0))
    with st.expander("↩️ تسجيل مسترجع"):
        t1, t2, t3 = st.columns(3)
        with t1:
            t_date = st.date_input("التاريخ", value=today_d, key="rt_date" + tv)
        with t2:
            t_item = st.selectbox("الصنف", STOCK_ITEMS, key="rt_item" + tv)
        with t3:
            t_qty = st.number_input("الكمية", min_value=0, value=0, step=1, key="rt_qty" + tv)
        t_note = st.text_input("المكتب / السبب", key="rt_note" + tv)
        if st.button("حفظ المسترجع", type="primary", key="rt_save"):
            if t_qty <= 0:
                st.error("اكتب الكمية.")
            else:
                try:
                    add_movements([{"date": str(t_date), "item": t_item, "kind": "ret",
                                    "qty": float(t_qty), "note": t_note}])
                    st.session_state["rt_v"] = int(tv) + 1
                    st.rerun()
                except Exception as e:
                    st.error("ما انحفظ: " + str(e))

    # ---- سجل الحركات: تعديل وحذف ----
    ev = str(st.session_state.get("mv_v", 0))
    with st.expander("✏️ تعديل وحذف الاستلام والمسترجع"):
        st.caption("عدّل مباشرة بالجدول. للحذف حدّد الصف (المربع بأول الصف) واضغط أيقونة الحذف 🗑️ أو Delete، بعدها اضغط حفظ التعديلات.")
        bad_movs = [m_ for m_ in movements if m_.get("qty") is None or m_["qty"] <= 0]
        if bad_movs:
            st.warning("في " + str(len(bad_movs)) + " حركة بدون كمية (ما تنحسب بالجرد). اكتب الكمية لكل وحدة منها، أو احذفها كلها بالزر:")
            if st.button("🧹 حذف الحركات اللي بدون كمية", key="mv_clean"):
                try:
                    for m_ in bad_movs:
                        delete_movement(m_["id"])
                    st.session_state["mv_v"] = int(ev) + 1
                    st.rerun()
                except Exception as e:
                    st.error("ما انحذفت: " + str(e))
        mdf = pd.DataFrame(
            [{"id": m_["id"], "التاريخ": date.fromisoformat(str(m_["date"])), "الصنف": m_["item"],
              "النوع": KIND_LBL[m_["kind"]], "الكمية": float(m_["qty"]), "ملاحظة": m_.get("note", "")}
             for m_ in reversed(movements)],
            columns=["id", "التاريخ", "الصنف", "النوع", "الكمية", "ملاحظة"],
        )
        m_ed = st.data_editor(
            mdf, num_rows="dynamic", use_container_width=True, hide_index=True,
            disabled=["id"], key="mv_ed" + ev,
            column_config={
                "id": None,
                "التاريخ": st.column_config.DateColumn("التاريخ", format="YYYY-MM-DD"),
                "الصنف": st.column_config.SelectboxColumn("الصنف", options=STOCK_ITEMS, required=True),
                "النوع": st.column_config.SelectboxColumn("النوع", options=list(KIND_REV.keys()), required=True),
                "الكمية": st.column_config.NumberColumn("الكمية", min_value=0, step=1, format="%d"),
            },
        )
        if st.button("💾 حفظ التعديلات", type="primary", key="mv_save"):
            old = {m_["id"]: m_ for m_ in movements}
            keep, to_add, to_upd, errs = set(), [], [], []
            for pos, (_, r) in enumerate(m_ed.iterrows(), start=1):
                has_id = pd.notna(r["id"])
                if not has_id and pd.isna(r["الصنف"]) and pd.isna(r["التاريخ"]):
                    continue
                ok = (pd.notna(r["التاريخ"]) and r["الصنف"] in STOCK_ITEMS and r["النوع"] in KIND_REV
                      and pd.notna(r["الكمية"]) and r["الكمية"] > 0)
                if not ok:
                    errs.append(pos)
                    continue
                rowd = {"date": pd.Timestamp(r["التاريخ"]).date().isoformat(), "item": str(r["الصنف"]),
                        "kind": KIND_REV[r["النوع"]], "qty": float(r["الكمية"]),
                        "note": "" if pd.isna(r["ملاحظة"]) else str(r["ملاحظة"])}
                if has_id:
                    mid = int(r["id"])
                    keep.add(mid)
                    o = old.get(mid)
                    if o and (o["date"] != rowd["date"] or o["item"] != rowd["item"] or o["kind"] != rowd["kind"]
                              or o["qty"] is None or abs(o["qty"] - rowd["qty"]) > 1e-9
                              or (o.get("note") or "") != rowd["note"]):
                        to_upd.append((mid, rowd))
                else:
                    to_add.append(rowd)
            if errs:
                st.error("الصفوف رقم " + " ، ".join(str(x) for x in errs)
                         + " ناقصة: اكتب الكمية (أكبر من 0) أو احذف الصف، وبعدها اضغط حفظ.")
            else:
                try:
                    for mid in old:
                        if mid not in keep:
                            delete_movement(mid)
                    for mid, rowd in to_upd:
                        update_movement(mid, rowd)
                    if to_add:
                        add_movements(to_add)
                    st.session_state["mv_v"] = int(ev) + 1
                    st.rerun()
                except Exception as e:
                    st.error("ما انحفظ: " + str(e))

    # ---- الرصيد الافتتاحي ----
    with st.expander("⚙️ الرصيد الافتتاحي (المخزن العابر)"):
        st.caption("الكميات الموجودة بأول يوم من تاريخ البداية. من هنا يبدأ الترحيل من يوم ليوم ومن شهر لشهر.")
        try:
            bd0 = date.fromisoformat(str(settings["base_date"]))
        except Exception:
            bd0 = date(2026, 11, 1)
        b_date = st.date_input("تاريخ البداية", value=bd0, key="bs_date")
        b_ed = st.data_editor(
            pd.DataFrame({"الصنف": STOCK_ITEMS,
                          "الكمية": [to_int(settings["base_qty"].get(i_, 0)) for i_ in STOCK_ITEMS]}),
            use_container_width=True, hide_index=True, disabled=["الصنف"], key="bs_ed",
            column_config={"الكمية": st.column_config.NumberColumn("الكمية", min_value=0, step=1, format="%d")},
        )
        if st.button("حفظ الرصيد الافتتاحي", key="bs_save"):
            try:
                save_setting("base_date", str(b_date))
                save_setting("base_qty", {str(r["الصنف"]): to_int(r["الكمية"]) for _, r in b_ed.iterrows()})
                st.success("انحفظ")
                st.rerun()
            except Exception as e:
                st.error("ما انحفظ: " + str(e))

# ---------------- تبويب الوصولات ----------------
with tab_receipts:
    _flash = st.session_state.pop("flash", None)
    if _flash:
        st.success(_flash)
    if not receipts:
        st.info("ما كو وصولات محفوظة بعد.")
    else:
        f_mode = st.radio("عرض الوصولات", ["الكل", "اليوم", "هذا الشهر"], horizontal=True, key="rc_filter")
        t_today = str(now_iraq().date())
        shown = [r for r in receipts
                 if f_mode == "الكل" or (f_mode == "اليوم" and str(r["date"]) == t_today)
                 or (f_mode == "هذا الشهر" and str(r["date"])[:7] == t_today[:7])]
        if not shown:
            st.info("ما كو وصولات بهالفترة.")
        else:
            sort_mode = st.radio("ترتيب الجدول", ["الأحدث أولاً", "حسب المندوب"], horizontal=True, key="rc_sort")
            tdf, tnum = receipts_table(shown, by_rep=(sort_mode == "حسب المندوب"))
            show_df = tdf.copy()
            show_df[tnum] = show_df[tnum].where(show_df[tnum] != 0)      # الأصفار تطلع فارغة
            st.dataframe(
                show_df, use_container_width=True, hide_index=True,
                column_config={c: st.column_config.NumberColumn(c, format="%d") for c in tnum},
            )
            st.caption("الوصل الملغي يطلع بالسالب، والصف الأول هو المجموع الصافي.")
            xb = BytesIO()
            tdf.to_excel(xb, index=False)
            st.download_button("⬇️ تحميل جدول الوصولات (إكسل)", data=xb.getvalue(),
                               file_name="الوصولات_" + t_today + ".xlsx",
                               mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

        pick = st.selectbox("اختار وصل", [r["no"] for r in reversed(receipts)])
        rec = next(r for r in receipts if r["no"] == pick)
        if rec.get("cancelled"):
            st.warning("هذا وصل ملغي قديم (ما ينحسب بالمخزن).")
            if st.button("↩️ إرجاع الوصل"):
                set_receipt_cancelled(pick, False)
                st.rerun()
        del_ok = st.checkbox("أأكد حذف الوصل رقم " + str(pick) + " نهائياً: الوصولات اللي بعده ينزل رقمها واحد "
                             "ويرجع الترقيم تسلسلي، والخطوط ترجع للمخزن والحسابات", key="del_ok" + str(pick))
        if st.button("🗑️ حذف الوصل", disabled=not del_ok, key="del_btn" + str(pick)):
            try:
                ok_, msg_ = delete_receipt(pick)
                st.session_state["flash"] = "تم حذف الوصل رقم " + str(pick) + (" وإعادة الترقيم." if ok_ else ". " + msg_)
                st.rerun()
            except Exception as e:
                st.error("ما انحذف: " + str(e))
        if not rec.get("cancelled"):
            # ---- تعديل الوصل ----
            ev2 = str(st.session_state.get("rcpt_edit_v", 0))
            with st.expander("✏️ تعديل هذا الوصل"):
                k_ = str(pick) + "_" + ev2
                e_pick = st.selectbox("غيّر المكتب من القائمة (اختياري)", range(len(agents)),
                                      format_func=lambda i: labels[i], index=None,
                                      placeholder="اتركه فارغ إذا ما تريد تغيير المكتب", key="e_off" + k_)
                ec1, ec2, ec3 = st.columns(3)
                with ec1:
                    e_name = st.text_input("اسم المكتب", value=rec["name"], key="e_nm" + k_)
                with ec2:
                    e_num = st.text_input("رقم المكتب", value=rec["number"], key="e_nu" + k_)
                with ec3:
                    e_rep = st.text_input("المندوب", value=rec["rep"], key="e_rp" + k_)
                try:
                    d_date0 = date.fromisoformat(str(rec["date"]))
                    d_due0 = date.fromisoformat(str(rec["due"]))
                except Exception:
                    d_date0 = d_due0 = now_iraq().date()
                ed1, ed2 = st.columns(2)
                with ed1:
                    e_date = st.date_input("التاريخ", value=d_date0, key="e_dt" + k_)
                with ed2:
                    e_due = st.date_input("الاستحقاق", value=d_due0, key="e_du" + k_)
                item_opts = list(ITEMS) + [r_["item"] for r_ in rec["rows"] if r_["item"] not in ITEMS]
                e_items = st.data_editor(
                    pd.DataFrame({"الصنف": [r_["item"] for r_ in rec["rows"]],
                                  "التبب": [r_.get("tabb", "بدون") for r_ in rec["rows"]],
                                  "الكمية": [r_["qty"] for r_ in rec["rows"]]}),
                    num_rows="dynamic", use_container_width=True, key="e_it" + k_,
                    column_config={
                        "الصنف": sel_col("الصنف", item_opts),
                        "التبب": sel_col("التبب", TABB_OPTS, default="بدون"),
                        "الكمية": st.column_config.NumberColumn("الكمية", min_value=0, step=1, format="%d"),
                    },
                )
                en1, en2, en3, en4 = st.columns(4)
                with en1:
                    e_prev = st.number_input("الدين السابق", min_value=0, value=int(rec["prev_debt"]), step=1000, key="e_pd" + k_)
                with en2:
                    e_disc = st.number_input("الخصم", min_value=0, value=int(rec["discount"]), step=1000, key="e_ds" + k_)
                with en3:
                    e_paid = st.number_input("المدفوع", min_value=0, value=int(rec["paid"]), step=1000, key="e_pa" + k_)
                with en4:
                    e_tax = st.number_input("ضريبة خطوط", min_value=0, value=int(rec.get("line_tax", 0)), step=1000, key="e_tx" + k_)
                if st.button("💾 حفظ التعديل", type="primary", key="e_save" + k_):
                    e_rows = rows_from_editor(e_items, settings["prices"],
                                              keep={(x["item"], x.get("tabb", "بدون")): x["price"] for x in rec["rows"] if x.get("manual")})
                    e_probs = tabb_problems(e_items)
                    if not e_rows:
                        st.error("لازم يبقى صنف واحد على الأقل بكمية أكبر من 0.")
                    elif e_probs:
                        st.error("صحح التبب أول: " + " | ".join(e_probs))
                    else:
                        if e_pick is not None:
                            e_name, e_num, e_rep = agents[e_pick]["name"], agents[e_pick]["number"], agents[e_pick]["rep"]
                        new_rec = {
                            "date": str(e_date), "due": str(e_due), "name": e_name, "number": e_num,
                            "rep": e_rep, "rows": e_rows, "prev_debt": e_prev, "discount": e_disc,
                            "paid": e_paid, "line_tax": e_tax,
                            "total": sum(x["qty"] * x["price"] for x in e_rows) + e_tax,
                        }
                        try:
                            update_receipt(pick, new_rec, old_tax=rec.get("line_tax", 0))
                            st.session_state["rcpt_edit_v"] = int(ev2) + 1
                            st.rerun()
                        except Exception as e:
                            st.error("ما انحفظ التعديل: " + str(e))

        components.html(
            receipt_html(rec["no"], rec["date"], rec["time"], rec["due"], rec["name"],
                         rec["number"], rec["rep"], rec["rows"], rec["prev_debt"],
                         rec["discount"], rec["paid"], printable=True, preview=bool(rec.get("cancelled")),
                         line_tax=rec.get("line_tax", 0)),
            height=640, scrolling=True,
        )

# ---------------- تبويب الحسابات ----------------
ACC_SQL = """create table if not exists account_entries (
  id         bigint generated always as identity primary key,
  date       date not null,
  name       text not null,
  number     text not null default '',
  kind       text not null check (kind in ('open', 'pay', 'disc')),
  amount     numeric not null check (amount > 0),
  reason     text default '',
  created_at timestamptz default now()
);
alter table account_entries enable row level security;"""

with tab_accounts:
    st.subheader("الحسابات")
    with st.expander("💰 جدول الأسعار (حسب التبب)"):
        st.caption("الخانة الفارغة = نفس سعر (بدون). السعر ينحسب تلقائياً بالوصل حسب الصنف والتبب اللي تكتبه. تبب (صفر) = مجاني دائماً.")
        pr_df = pd.DataFrame([
            dict({"الصنف": it_}, **{c_: settings["prices"].get(it_, {}).get(c_) for c_ in PRICE_TABBS})
            for it_ in ITEMS
        ])
        pr_ed = st.data_editor(
            pr_df, hide_index=True, use_container_width=True, disabled=["الصنف"], key="price_ed",
            column_config={c_: st.column_config.NumberColumn(c_, min_value=0, step=500, format="%d") for c_ in TABB_OPTS},
        )
        if st.button("حفظ الأسعار", key="price_save"):
            newp = {}
            for _, r_ in pr_ed.iterrows():
                newp[str(r_["الصنف"])] = {c_: (None if pd.isna(r_[c_]) else float(r_[c_])) for c_ in PRICE_TABBS}
            try:
                save_setting("prices_v3", newp)
                st.success("انحفظت الأسعار")
                st.rerun()
            except Exception as e:
                st.error("ما انحفظت: " + str(e))

    try:
        entries = load_entries()
    except Exception as e:
        entries = None
        st.error("جدول الحسابات مو موجود بقاعدة البيانات بعد: " + str(e))
        st.info("شغّل هذا بـ Supabase ← SQL Editor ← Run، وبعدها حدّث الصفحة:")
        st.code(ACC_SQL, language="sql")

    if entries is not None:
        today_a = now_iraq().date()
        adf, acc_num = accounts_table(receipts, entries, settings["prices"])
        if adf.empty:
            st.info("ما كو حسابات بعد. تظهر المكاتب هنا بمجرد ما تحفظ وصل أو تسجل حركة.")
        else:
            q_ = st.text_input("بحث عن مكتب (اسم أو رقم)", key="acc_search")
            vdf = adf
            if q_.strip():
                m_ = adf["المكتب"].astype(str).str.contains(q_.strip(), case=False, na=False) | \
                     adf["الرقم"].astype(str).str.contains(q_.strip(), na=False)
                vdf = pd.concat([adf.iloc[:1], adf.iloc[1:][m_.iloc[1:]]], ignore_index=True)
            st.dataframe(
                vdf, use_container_width=True, hide_index=True,
                column_config={c_: st.column_config.NumberColumn(c_, format="%d") for c_ in acc_num},
            )
            st.caption("مطلوب = مجهّز + رصيد سابق. متبقي = مطلوب − مستلم − خصم. المكاتب بنفس الاسم والرقم تنجمع بحساب واحد. "
                       "المدفوع والخصم المكتوبين بالوصل ينحسبون تلقائياً. الأعمدة الأخيرة هي أعداد الخطوط المجهّزة لكل صنف.")
            axb = BytesIO()
            adf.to_excel(axb, index=False)
            st.download_button("⬇️ تحميل الحسابات (إكسل)", data=axb.getvalue(),
                               file_name="الحسابات_" + str(today_a) + ".xlsx",
                               mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

        # ---- إضافة دفعة / خصم / رصيد سابق ----
        av = str(st.session_state.get("ac_v", 0))
        with st.expander("➕ تسجيل دفعة / خصم / رصيد سابق"):
            x1, x2 = st.columns(2)
            with x1:
                a_kind = st.selectbox("النوع", list(ENTRY_REV.keys()), key="ac_kind" + av)
            with x2:
                a_date = st.date_input("التاريخ", value=today_a, key="ac_date" + av)
            a_off = st.selectbox("المكتب", range(len(agents)), format_func=lambda i: labels[i],
                                 index=None, placeholder="ابحث عن المكتب...", key="ac_off" + av)
            a_mname = a_mnum = ""
            if a_off is None:
                y1, y2 = st.columns(2)
                with y1:
                    a_mname = st.text_input("اسم المكتب (يدوي)", key="ac_mn" + av)
                with y2:
                    a_mnum = st.text_input("رقم المكتب (يدوي)", key="ac_mu" + av)
            z1, z2 = st.columns(2)
            with z1:
                a_amt = st.number_input("المبلغ", min_value=0, value=0, step=1000, key="ac_amt" + av)
            with z2:
                a_why = st.text_input("السبب / ملاحظة (مطلوب للخصم)", key="ac_why" + av)
            if st.button("حفظ", type="primary", key="ac_save"):
                nm_ = agents[a_off]["name"] if a_off is not None else a_mname.strip()
                nu_ = agents[a_off]["number"] if a_off is not None else a_mnum.strip()
                if not nm_:
                    st.error("اختار المكتب أو اكتب اسمه.")
                elif a_amt <= 0:
                    st.error("اكتب المبلغ.")
                elif ENTRY_REV[a_kind] == "disc" and not a_why.strip():
                    st.error("اكتب سبب الخصم.")
                else:
                    try:
                        add_entries([{"date": str(a_date), "name": nm_, "number": nu_,
                                      "kind": ENTRY_REV[a_kind], "amount": float(a_amt), "reason": a_why.strip()}])
                        st.session_state["ac_v"] = int(av) + 1
                        st.rerun()
                    except Exception as e:
                        st.error("ما انحفظ: " + str(e))

        # ---- تعديل وحذف ----
        aev = str(st.session_state.get("ae_v", 0))
        with st.expander("✏️ تعديل وحذف حركات الحسابات"):
            st.caption("عدّل مباشرة بالجدول. للحذف حدّد الصف واضغط أيقونة الحذف 🗑️، بعدها حفظ التعديلات.")
            edf = pd.DataFrame(
                [{"id": e_["id"], "التاريخ": date.fromisoformat(str(e_["date"])), "المكتب": e_["name"],
                  "الرقم": e_["number"], "النوع": ENTRY_LBL[e_["kind"]],
                  "المبلغ": e_["amount"], "السبب": e_.get("reason", "")} for e_ in reversed(entries)],
                columns=["id", "التاريخ", "المكتب", "الرقم", "النوع", "المبلغ", "السبب"],
            )
            e_ed = st.data_editor(
                edf, num_rows="dynamic", use_container_width=True, hide_index=True,
                disabled=["id"], key="ae_ed" + aev,
                column_config={
                    "id": None,
                    "التاريخ": st.column_config.DateColumn("التاريخ", format="YYYY-MM-DD"),
                    "النوع": st.column_config.SelectboxColumn("النوع", options=list(ENTRY_REV.keys()), required=True),
                    "المبلغ": st.column_config.NumberColumn("المبلغ", min_value=0, step=1000, format="%d"),
                },
            )
            if st.button("💾 حفظ التعديلات", type="primary", key="ae_save"):
                old_e = {e_["id"]: e_ for e_ in entries}
                keep_e, add_e, upd_e, bad_e = set(), [], [], []
                for pos, (_, r_) in enumerate(e_ed.iterrows(), start=1):
                    has_id = pd.notna(r_["id"])
                    if not has_id and pd.isna(r_["المكتب"]) and pd.isna(r_["التاريخ"]):
                        continue
                    ok = (pd.notna(r_["التاريخ"]) and pd.notna(r_["المكتب"]) and str(r_["المكتب"]).strip() != ""
                          and r_["النوع"] in ENTRY_REV and pd.notna(r_["المبلغ"]) and r_["المبلغ"] > 0)
                    if not ok:
                        bad_e.append(pos)
                        continue
                    rowd = {"date": pd.Timestamp(r_["التاريخ"]).date().isoformat(), "name": str(r_["المكتب"]).strip(),
                            "number": "" if pd.isna(r_["الرقم"]) else str(r_["الرقم"]).strip(),
                            "kind": ENTRY_REV[r_["النوع"]], "amount": float(r_["المبلغ"]),
                            "reason": "" if pd.isna(r_["السبب"]) else str(r_["السبب"])}
                    if has_id:
                        eid = int(r_["id"])
                        keep_e.add(eid)
                        o = old_e.get(eid)
                        if o and any(o[k] != rowd[k] for k in ("date", "name", "number", "kind", "reason")) or \
                                (o and (o["amount"] is None or abs(o["amount"] - rowd["amount"]) > 1e-9)):
                            upd_e.append((eid, rowd))
                    else:
                        add_e.append(rowd)
                if bad_e:
                    st.error("الصفوف رقم " + " ، ".join(str(x) for x in bad_e)
                             + " ناقصة (التاريخ، المكتب، النوع، المبلغ أكبر من 0).")
                else:
                    try:
                        for eid in old_e:
                            if eid not in keep_e:
                                delete_entry(eid)
                        for eid, rowd in upd_e:
                            update_entry(eid, rowd)
                        if add_e:
                            add_entries(add_e)
                        st.session_state["ae_v"] = int(aev) + 1
                        st.rerun()
                    except Exception as e:
                        st.error("ما انحفظ: " + str(e))

        # ---- أسعار الوصولات (تعديل السعر لكل سطر) ----
        pr_ver = str(st.session_state.get("pr_v", 0))
        with st.expander("💲 أسعار الوصولات (تعديل سعر كل سطر)"):
            st.caption("السعر ينكتب تلقائياً من التبب (جدول الأسعار فوق) وتكدر تغيره هنا لأي سطر. ما يظهر على الوصل المطبوع.")
            acc_keys = [(r_["المكتب"], r_["الرقم"]) for _, r_ in adf.iloc[1:].iterrows()] if not adf.empty else []
            if not acc_keys:
                st.info("ما كو حسابات.")
            else:
                pi = st.selectbox("المكتب", range(len(acc_keys)),
                                  format_func=lambda i: acc_keys[i][0] + " - " + str(acc_keys[i][1]), key="pr_acc")
                key2 = acct_key(acc_keys[pi][0], acc_keys[pi][1])
                lines = []
                for r_ in receipts:
                    if r_.get("cancelled") or acct_key(r_["name"], r_["number"]) != key2:
                        continue
                    for ix, row in enumerate(r_["rows"]):
                        lines.append({"no": r_["no"], "ix": ix, "الوصل": str(r_["no"]), "التاريخ": r_["date"],
                                      "الصنف": row["item"], "التبب": tabb_label(row.get("tabb")) or "بدون",
                                      "الكمية": row["qty"], "السعر": line_price(row, settings["prices"]),
                                      "الإجمالي": row["qty"] * line_price(row, settings["prices"])})
                if not lines:
                    st.info("ما كو أسطر لهذا المكتب.")
                else:
                    ldf = pd.DataFrame(lines)
                    l_ed = st.data_editor(
                        ldf, hide_index=True, use_container_width=True,
                        disabled=["الوصل", "التاريخ", "الصنف", "التبب", "الكمية", "الإجمالي"],
                        key="pr_ed" + str(pi) + "_" + pr_ver,
                        column_config={"no": None, "ix": None,
                                       "السعر": st.column_config.NumberColumn("السعر", min_value=0, step=250, format="%d"),
                                       "الإجمالي": st.column_config.NumberColumn("الإجمالي", format="%d"),
                                       "الكمية": st.column_config.NumberColumn("الكمية", format="%d")},
                    )
                    if st.button("💾 حفظ الأسعار", type="primary", key="pr_save" + str(pi)):
                        by_no = {}
                        for k_ in range(len(ldf)):
                            newp = l_ed.iloc[k_]["السعر"]
                            if pd.isna(newp):
                                newp = 0.0
                            if abs(float(newp) - float(ldf.iloc[k_]["السعر"])) > 1e-9:
                                by_no.setdefault(int(ldf.iloc[k_]["no"]), []).append((int(ldf.iloc[k_]["ix"]), float(newp)))
                        try:
                            for no_, chg_ in by_no.items():
                                r0 = next(x for x in receipts if x["no"] == no_)
                                nrows = [dict(x) for x in r0["rows"]]
                                for ix_, pv_ in chg_:
                                    nrows[ix_]["price"] = pv_
                                    nrows[ix_]["manual"] = True
                                tax_ = float(r0.get("line_tax") or 0)
                                update_receipt(no_, {
                                    "date": str(r0["date"]), "due": str(r0["due"]), "name": r0["name"],
                                    "number": r0["number"], "rep": r0["rep"], "rows": nrows,
                                    "prev_debt": r0["prev_debt"], "discount": r0["discount"], "paid": r0["paid"],
                                    "line_tax": tax_, "total": sum(x["qty"] * line_price(x, settings["prices"]) for x in nrows) + tax_},
                                    old_tax=tax_)
                            st.session_state["pr_v"] = int(pr_ver) + 1
                            st.rerun()
                        except Exception as e:
                            st.error("ما انحفظت: " + str(e))

        # ---- كشف حساب ----
        with st.expander("📄 كشف حساب مكتب"):
            ks = [(r_["المكتب"], r_["الرقم"]) for _, r_ in adf.iloc[1:].iterrows()] if not adf.empty else []
            if not ks:
                st.info("ما كو حسابات.")
            else:
                ki = st.selectbox("المكتب", range(len(ks)), format_func=lambda i: ks[i][0] + " - " + str(ks[i][1]), key="st_acc")
                sdf = account_statement(receipts, entries, ks[ki][0], ks[ki][1], settings["prices"])
                st.dataframe(sdf, use_container_width=True, hide_index=True,
                             column_config={c_: st.column_config.NumberColumn(c_, format="%d") for c_ in ["مدين", "دائن", "الرصيد"]})
                sxb = BytesIO()
                sdf.to_excel(sxb, index=False)
                st.download_button("⬇️ تحميل كشف الحساب (إكسل)", data=sxb.getvalue(),
                                   file_name="كشف_حساب_" + str(ks[ki][0]) + ".xlsx",
                                   mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
