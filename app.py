import json
import os
import html as _html
from io import BytesIO
import calendar
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

st.set_page_config(page_title="بريق الأنوار", layout="wide")

# ---- قفل الدخول (نفس ملف app_lock.py اللي عندك) ----
try:
    from app_lock import require_login
    require_login()
except ImportError:
    pass

# =====================  الإعدادات  =====================
ITEMS = [
    "ريد",
    "يوز",
    "نت فارغ",
    "نت شهري بلانك",
    "مميز",
    "راوتر صغير",
    "راوتر كبير",
    "خطوط مميزة",
]

DEFAULT_STOCK = ["بلانك", "خط انترنيت", "خط ريد", "خط نت 40", "خط يووز", "راوتر", "ماي فاي"]
DEFAULT_OPEN = {"بلانك": 350, "خط انترنيت": 406, "خط ريد": 4818, "خط نت 40": 85,
                "خط يووز": 538, "راوتر": 14, "ماي فاي": 0}
DEFAULT_MAP = {"ريد": "خط ريد", "يوز": "خط يووز", "راوتر صغير": "راوتر", "راوتر كبير": "راوتر"}
DAYS_AR = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
MONTHS_AR = ["كانون الثاني", "شباط", "آذار", "نيسان", "أيار", "حزيران", "تموز", "آب",
             "أيلول", "تشرين الأول", "تشرين الثاني", "كانون الأول"]
IRAQ = timezone(timedelta(hours=3))
try:
    BASE = os.path.dirname(os.path.abspath(__file__))
except NameError:
    BASE = "."
STORE = os.path.join(BASE, "store.json")   # مؤقت: لاحقاً ننقله لقاعدة بيانات (Supabase)


# =====================  التخزين  =====================
def load_store():
    try:
        with open(STORE, "r", encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        d = {}
    d.setdefault("last_no", 0)
    d.setdefault("receipts", [])
    d.setdefault("agents", [])
    d.setdefault("stock_items", list(DEFAULT_STOCK))
    d.setdefault("item_map", dict(DEFAULT_MAP))
    d.setdefault("base_date", "2026-11-01")
    d.setdefault("base_qty", dict(DEFAULT_OPEN))
    d.setdefault("movements", [])
    d.setdefault("next_mov", 1)
    return d


def save_store(d):
    try:
        with open(STORE, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        return True
    except Exception:
        return False


def now_iraq():
    return datetime.now(IRAQ)


def fmt_time(dt):
    h = dt.hour
    suffix = "ص" if h < 12 else "م"
    h12 = h % 12 or 12
    return "{:02d}:{:02d} {}".format(h12, dt.minute, suffix)


def n0(v):
    return "{:,.0f}".format(v)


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
                 prev_debt, discount, paid, printable, preview, autoprint=False):
    subtotal = sum(r["qty"] * r["price"] for r in rows)
    remaining = subtotal - discount - paid
    total_debt = prev_debt + remaining

    body_rows = ""
    for i, r in enumerate(rows, start=1):
        body_rows += (
            "<tr><td>{}</td><td class='item'>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>"
        ).format(i, _html.escape(r["item"]), n0(r["qty"]), n0(r["price"]), n0(r["qty"] * r["price"]))

    watermark = "<div class='wm'>معاينة</div>" if preview else ""
    script = ""
    if autoprint:
        script = "<script>window.onload=function(){setTimeout(function(){window.print()},700)}</script>"
    btn = ""
    if printable:
        btn = "<div class='noprint'><button onclick='window.print()'>🖨️ طباعة الوصل</button></div>"

    return """
<html dir="rtl"><head><meta charset="utf-8">
<link href="https://fonts.googleapis.com/css2?family=Aref+Ruqaa:wght@700&family=Cairo:wght@400;600;700&display=swap" rel="stylesheet">
<style>
:root{--navy:#14213d;--gold:#c9a24a;--gold2:#f1d98a;--cream:#fbf7ec;--ink:#1d1d1d;}
*{box-sizing:border-box}
body{margin:0;font-family:'Cairo',Tahoma,sans-serif;color:var(--ink);background:#fff}
.sheet{position:relative;width:auto;max-width:780px;margin:8px auto;padding:22px 26px;border:3px double var(--gold);background:var(--cream)}
.wm{position:absolute;top:40%;left:25%;font-size:90px;color:rgba(20,33,61,.07);transform:rotate(-20deg);font-weight:700;pointer-events:none}
.head{display:flex;align-items:center;justify-content:space-between;border-bottom:2px solid var(--gold);padding-bottom:10px}
.brand{text-align:center;flex:1}
.brand .t{font-family:'Aref Ruqaa',serif;font-size:50px;line-height:1.1;
 background:linear-gradient(90deg,#9c7a22,#f1d98a,#9c7a22);-webkit-background-clip:text;background-clip:text;color:transparent;
 text-shadow:0 0 1px rgba(0,0,0,.15)}
.brand .orn{color:var(--gold);letter-spacing:8px;font-size:15px}
.brand .s{font-size:12px;color:#555;letter-spacing:3px}
.box{background:var(--navy);color:#fff;border-radius:8px;padding:10px 18px;text-align:center;min-width:140px}
.box b{display:block;font-size:20px;color:var(--gold2)}
.info{display:flex;gap:12px;margin:14px 0}
.cust{flex:2;border:1.5px solid var(--gold);border-radius:8px;overflow:hidden}
.cust div{display:flex;border-bottom:1px solid #e6dcc0}
.cust div:last-child{border:0}
.cust span{background:var(--navy);color:var(--gold2);padding:6px 12px;width:100px;font-weight:600;font-size:14px}
.cust em{font-style:normal;padding:6px 12px;font-weight:600;flex:1}
.meta{flex:3;display:grid;grid-template-columns:repeat(4,1fr);gap:6px}
.meta div{border:1.5px solid var(--gold);border-radius:8px;text-align:center;overflow:hidden}
.meta .h{background:var(--navy);color:var(--gold2);font-size:12px;padding:4px}
.meta .v{padding:6px 2px;font-weight:700;font-size:15px}
table{width:100%;border-collapse:collapse;margin-top:6px}
th{background:var(--navy);color:var(--gold2);padding:8px;font-size:14px}
td{padding:8px;text-align:center;border-bottom:1px solid #e1d6b5;font-size:15px}
td.item{text-align:right;font-weight:600}
.bottom{display:flex;gap:16px;margin-top:16px;align-items:flex-start}
.tot{flex:1;border:1.5px solid var(--gold);border-radius:8px;overflow:hidden}
.tot div{display:flex;justify-content:space-between;padding:7px 12px;border-bottom:1px solid #e6dcc0}
.tot div:last-child{border:0}
.tot .rem{background:var(--navy);color:var(--gold2);font-weight:700;font-size:17px}
.sign{flex:1;text-align:center;padding-top:10px;color:#444}
.sign hr{border:0;border-top:1px dashed #888;margin:40px 30px 4px}
.foot{text-align:center;margin-top:14px;color:var(--gold);font-size:13px;letter-spacing:4px}
.noprint{text-align:center;margin:10px}
button{background:var(--navy);color:var(--gold2);border:0;border-radius:8px;padding:10px 28px;font-size:16px;cursor:pointer;font-family:inherit}
@media print{.noprint{display:none} body{background:#fff} .sheet{margin:0}}
</style></head><body>
<div class="sheet">{wm}
 <div class="head">
  <div class="box">وصل تجهيز<b>مبيعات</b></div>
  <div class="brand">
   <div class="orn">✦ ✧ ✦</div>
   <div class="t">بريق الأنوار</div>
   <div class="s">BAREEQ AL-ANWAR</div>
  </div>
  <div style="width:140px"></div>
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
   <div style="grid-column:span 4"><div class="h">الرصيد الحالي</div><div class="v" style="font-size:20px">{debt}</div></div>
  </div>
 </div>
 <table>
  <tr><th>م</th><th>الصنف</th><th>الكمية</th><th>السعر</th><th>الإجمالي</th></tr>
  {rows}
 </table>
 <div class="bottom">
  <div class="tot">
   <div><span>الإجمالي</span><b>{subtotal}</b></div>
   <div><span>الخصم</span><b>{discount}</b></div>
   <div><span>المدفوع</span><b>{paid}</b></div>
   <div class="rem"><span>الباقي</span><b>{remaining}</b></div>
   <div><span>الدين السابق</span><b>{prev}</b></div>
   <div><span>الدين الكلي</span><b>{debt}</b></div>
  </div>
  <div class="sign">توقيع المستلم<hr>توقيع المجهّز</div>
 </div>
 <div class="foot">✦ شكراً لتعاملكم معنا ✦</div>
</div>
{btn}{script}
</body></html>
""".replace("{wm}", watermark).replace("{name}", _html.escape(name)).replace(
        "{number}", _html.escape(number)).replace("{rep}", _html.escape(rep)).replace(
        "{no}", str(no)).replace("{date}", date_s).replace("{time}", time_s).replace(
        "{due}", due_s).replace("{rows}", body_rows).replace("{subtotal}", n0(subtotal)).replace(
        "{discount}", n0(discount)).replace("{paid}", n0(paid)).replace(
        "{remaining}", n0(remaining)).replace("{prev}", n0(prev_debt)).replace(
        "{debt}", n0(total_debt)).replace("{btn}", btn).replace("{script}", script)



# =====================  حسابات المخزن  =====================
def stock_report(store, start, end):
    # start / end: تواريخ نصية YYYY-MM-DD (شاملة). يرجع صفوف الجرد + الأصناف غير المربوطة
    items = store["stock_items"]
    base_date = store["base_date"]
    opening = {i: float(store["base_qty"].get(i, 0)) for i in items}
    got = {i: 0.0 for i in items}
    ret = {i: 0.0 for i in items}
    out = {i: 0.0 for i in items}
    unmapped = {}
    for m in store["movements"]:
        it = m["item"]
        d = m["date"]
        if it not in opening or d < base_date or d > end:
            continue
        if d < start:
            opening[it] += m["qty"]
        elif m["kind"] == "in":
            got[it] += m["qty"]
        else:
            ret[it] += m["qty"]
    for r in store["receipts"]:
        d = r["date"]
        if r.get("cancelled") or d < base_date or d > end:
            continue
        for row in r["rows"]:
            tgt = store["item_map"].get(row["item"], "")
            if tgt not in opening:
                unmapped[row["item"]] = unmapped.get(row["item"], 0) + row["qty"]
            elif d < start:
                opening[tgt] -= row["qty"]
            else:
                out[tgt] += row["qty"]
    rows = []
    for i in items:
        rem = opening[i] + got[i] + ret[i] - out[i]
        rows.append([i, got[i], opening[i], out[i], ret[i], rem])
    return rows, unmapped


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
    h += "</table></div>"
    return h


# =====================  الواجهة  =====================
store = load_store()

st.title("✦ بريق الأنوار ✦")
tab_dispatch, tab_store, tab_receipts, tab_reports = st.tabs(
    ["التجهيز", "المخزن", "الوصولات", "التقارير"]
)

# ---------------- تبويب التجهيز ----------------
with tab_dispatch:
    agents = store["agents"]
    with st.expander("ملف الوكلاء", expanded=not agents):
        up = st.file_uploader("ارفع ملف الوكلاء (مرة وحدة وينحفظ)", key="agents_up")
        if up is not None:
            sig = up.name + "|" + str(up.size)
            if st.session_state.get("agents_sig") != sig:
                try:
                    agents_new = parse_agents(up.getvalue())
                    if agents_new:
                        store["agents"] = agents_new
                        save_store(store)
                        st.session_state["agents_sig"] = sig
                        st.success("تم تحميل " + str(len(agents_new)) + " مكتب")
                        agents = agents_new
                    else:
                        st.error("انقرأ الملف بس ما لكيت مكاتب. المطلوب: A اسم المكتب، B الرقم، C المندوب.")
                except Exception as e:
                    st.error("تعذر قراءة الملف: " + repr(e))
        if agents:
            st.caption("عدد المكاتب المحفوظة: " + str(len(agents)))

    seen = {}
    for a_ in agents:
        seen[a_["name"]] = seen.get(a_["name"], 0) + 1
    labels = [a_["name"] if seen[a_["name"]] == 1 else a_["name"] + " - " + a_["number"] for a_ in agents]

    kv = str(st.session_state.get("form_v", 0))
    nxt = store["last_no"] + 1
    today = now_iraq().date()

    # الوصل يسار، التجهيز (الإدخال) يمين
    col_receipt, col_form = st.columns([3, 2], gap="large")

    # ---------- اليمين: التجهيز ----------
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

        st.write("الأصناف (الكمية والسعر يدوي، والإجمالي يتحسب):")
        base = pd.DataFrame({"الصنف": ["ريد"], "الكمية": [0], "السعر": [0]})
        edited = st.data_editor(
            base, num_rows="dynamic", use_container_width=True, key="items_ed" + kv,
            column_config={
                "الصنف": st.column_config.SelectboxColumn("الصنف", options=ITEMS, required=True),
                "الكمية": st.column_config.NumberColumn("الكمية", min_value=0, step=1, format="%d"),
                "السعر": st.column_config.NumberColumn("السعر", min_value=0, step=250, format="%d"),
            },
        )
        k1, k2, k3 = st.columns(3)
        with k1:
            prev_debt = st.number_input("الدين السابق", min_value=0, value=0, step=1000, key="pd" + kv)
        with k2:
            discount = st.number_input("الخصم", min_value=0, value=0, step=1000, key="ds" + kv)
        with k3:
            paid = st.number_input("المدفوع", min_value=0, value=0, step=1000, key="pa" + kv)

    rows = []
    for _, r in edited.iterrows():
        if pd.notna(r["الصنف"]) and pd.notna(r["الكمية"]) and pd.notna(r["السعر"]) and r["الكمية"] > 0:
            rows.append({"item": str(r["الصنف"]), "qty": float(r["الكمية"]), "price": float(r["السعر"])})

    cur_name = agents[idx]["name"] if idx is not None else (man_name or "—")
    cur_num = agents[idx]["number"] if idx is not None else (man_num or "—")
    cur_rep = agents[idx]["rep"] if idx is not None else (man_rep or "—")

    # ---------- اليسار: الوصل ----------
    with col_receipt:
        fn = st.session_state.get("final_no")
        rec = next((r for r in store["receipts"] if r["no"] == fn), None) if fn else None

        if rec:
            st.success("تم حفظ الوصل رقم " + str(fn) + " بتبويب الوصولات")
            auto = st.session_state.pop("autoprint_no", None) == fn
            components.html(
                receipt_html(rec["no"], rec["date"], rec["time"], rec["due"], rec["name"],
                             rec["number"], rec["rep"], rec["rows"], rec["prev_debt"],
                             rec["discount"], rec["paid"], printable=True, preview=False,
                             autoprint=auto),
                height=800, scrolling=True,
            )
            if st.button("➕ وصل جديد", type="primary", use_container_width=True):
                st.session_state["form_v"] = int(kv) + 1
                st.session_state.pop("final_no", None)
                st.rerun()
        else:
            components.html(
                receipt_html(nxt, str(date_val), fmt_time(now_iraq()), str(due_val), cur_name,
                             cur_num, cur_rep, rows, prev_debt, discount, paid,
                             printable=False, preview=True),
                height=760, scrolling=True,
            )
            if st.button("🖨️ طباعة وحفظ الوصل", type="primary", use_container_width=True):
                if cur_name == "—":
                    st.error("اختار المكتب أو اكتب اسمه أول.")
                elif not rows:
                    st.error("اكتب كمية صنف واحد على الأقل.")
                else:
                    store = load_store()
                    store["last_no"] += 1
                    no = store["last_no"]
                    t = now_iraq()
                    store["receipts"].append({
                        "no": no, "date": str(date_val), "time": fmt_time(t), "due": str(due_val),
                        "name": cur_name, "number": cur_num, "rep": cur_rep, "rows": rows,
                        "prev_debt": prev_debt, "discount": discount, "paid": paid,
                        "total": sum(r["qty"] * r["price"] for r in rows), "cancelled": False,
                    })
                    if not save_store(store):
                        st.warning("ما كدرت أحفظ على السيرفر، الوصل يبقى للجلسة الحالية بس.")
                    st.session_state["final_no"] = no
                    st.session_state["autoprint_no"] = no
                    st.rerun()

# ---------------- تبويب المخزن ----------------
with tab_store:
    st.subheader("جرد مخزن البريق")
    stock_items = store["stock_items"]
    today_d = now_iraq().date()

    # ---- اختيار الفترة ----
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

    report, unmapped = stock_report(store, str(start_d), str(end_d))

    if str(start_d) < store["base_date"]:
        st.warning("الفترة قبل تاريخ الرصيد الافتتاحي (" + store["base_date"] + ")، الأرقام تبدأ من الرصيد الافتتاحي.")
    if unmapped:
        st.warning("أصناف مجهّزة بالوصولات وغير مربوطة بالمخزن (ما انخصمت): "
                   + " ، ".join(k + " (" + n0(v) + ")" for k, v in unmapped.items())
                   + " — اربطها من الإعدادات تحت.")

    st.markdown(stock_table_html(head1, head2, report), unsafe_allow_html=True)

    xdf = pd.DataFrame(report, columns=["الصنف", "استلام", "المخزن", "التجهيز", "المسترجع", "المتبقي"])
    xbuf = BytesIO()
    xdf.to_excel(xbuf, index=False)
    st.download_button("⬇️ تحميل الجرد (إكسل)", data=xbuf.getvalue(),
                       file_name="جرد_المخزن_" + str(end_d) + ".xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    st.caption("المتبقي = المخزن (العابر من قبل) + الاستلام + المسترجع − التجهيز. التجهيز يجي تلقائياً من الوصولات المحفوظة.")

    # ---- استلام أوردر ----
    rv = str(st.session_state.get("rc_v", 0))
    with st.expander("➕ استلام أوردر جديد"):
        r1, r2 = st.columns(2)
        with r1:
            r_date = st.date_input("تاريخ الاستلام", value=today_d, key="rc_date" + rv)
        with r2:
            r_ref = st.text_input("رقم / ملاحظة الأوردر", key="rc_ref" + rv)
        r_base = pd.DataFrame({"الصنف": [stock_items[0]], "الكمية": [0]})
        r_ed = st.data_editor(
            r_base, num_rows="dynamic", use_container_width=True, key="rc_ed" + rv,
            column_config={
                "الصنف": st.column_config.SelectboxColumn("الصنف", options=stock_items, required=True),
                "الكمية": st.column_config.NumberColumn("الكمية", min_value=0, step=1, format="%d"),
            },
        )
        if st.button("حفظ الاستلام", type="primary", key="rc_save"):
            added = 0
            for _, r in r_ed.iterrows():
                if pd.notna(r["الصنف"]) and pd.notna(r["الكمية"]) and r["الكمية"] > 0 and r["الصنف"] in stock_items:
                    store["movements"].append({
                        "id": store["next_mov"], "date": str(r_date), "item": str(r["الصنف"]),
                        "kind": "in", "qty": float(r["الكمية"]), "note": r_ref,
                    })
                    store["next_mov"] += 1
                    added += 1
            if added == 0:
                st.error("اكتب كمية صنف واحد على الأقل.")
            else:
                save_store(store)
                st.session_state["rc_v"] = int(rv) + 1
                st.rerun()

    # ---- مسترجع ----
    tv = str(st.session_state.get("rt_v", 0))
    with st.expander("↩️ تسجيل مسترجع"):
        t1, t2, t3 = st.columns(3)
        with t1:
            t_date = st.date_input("التاريخ", value=today_d, key="rt_date" + tv)
        with t2:
            t_item = st.selectbox("الصنف", stock_items, key="rt_item" + tv)
        with t3:
            t_qty = st.number_input("الكمية", min_value=0, value=0, step=1, key="rt_qty" + tv)
        t_note = st.text_input("المكتب / السبب", key="rt_note" + tv)
        if st.button("حفظ المسترجع", type="primary", key="rt_save"):
            if t_qty <= 0:
                st.error("اكتب الكمية.")
            else:
                store["movements"].append({
                    "id": store["next_mov"], "date": str(t_date), "item": t_item,
                    "kind": "ret", "qty": float(t_qty), "note": t_note,
                })
                store["next_mov"] += 1
                save_store(store)
                st.session_state["rt_v"] = int(tv) + 1
                st.rerun()

    # ---- سجل الحركات ----
    with st.expander("📋 سجل الحركات (الاستلام والمسترجع)"):
        movs = store["movements"]
        if not movs:
            st.info("ما كو حركات بعد.")
        else:
            mdf = pd.DataFrame([{
                "#": m_["id"], "التاريخ": m_["date"], "الصنف": m_["item"],
                "النوع": "استلام" if m_["kind"] == "in" else "مسترجع",
                "الكمية": int(m_["qty"]), "ملاحظة": m_.get("note", ""),
            } for m_ in reversed(movs[-300:])])
            st.dataframe(mdf, use_container_width=True, hide_index=True)
            del_id = st.selectbox("حذف حركة (اختار الرقم #)", [m_["id"] for m_ in reversed(movs)], key="mv_del")
            if st.button("🗑️ حذف الحركة", key="mv_del_btn"):
                store["movements"] = [m_ for m_ in movs if m_["id"] != del_id]
                save_store(store)
                st.rerun()

    # ---- الإعدادات ----
    with st.expander("⚙️ الرصيد الافتتاحي والأصناف والربط"):
        st.write("**الرصيد الافتتاحي** (المخزن العابر): الكميات الموجودة بأول يوم من تاريخ البداية.")
        b_date = st.date_input("تاريخ البداية", value=date.fromisoformat(store["base_date"]), key="bs_date")
        b_df = pd.DataFrame({
            "الصنف": stock_items,
            "الكمية": [int(store["base_qty"].get(i_, 0)) for i_ in stock_items],
        })
        b_ed = st.data_editor(b_df, use_container_width=True, hide_index=True, disabled=["الصنف"], key="bs_ed")
        if st.button("حفظ الرصيد الافتتاحي", key="bs_save"):
            store["base_date"] = str(b_date)
            store["base_qty"] = {str(r["الصنف"]): float(r["الكمية"] or 0) for _, r in b_ed.iterrows()}
            save_store(store)
            st.success("انحفظ")
            st.rerun()

        st.write("**إضافة صنف جديد للمخزن**")
        n1, n2 = st.columns([3, 1])
        with n1:
            new_item = st.text_input("اسم الصنف", key="new_item", label_visibility="collapsed", placeholder="اسم الصنف")
        with n2:
            if st.button("إضافة", key="new_item_btn"):
                ni = new_item.strip()
                if ni and ni not in stock_items:
                    store["stock_items"].append(ni)
                    save_store(store)
                    st.rerun()

        st.write("**ربط أصناف الوصل بأصناف المخزن** (حتى يتخصم التجهيز تلقائياً):")
        NONE_LBL = "(غير مربوط)"
        m_df = pd.DataFrame({
            "صنف الوصل": ITEMS,
            "صنف المخزن": [store["item_map"].get(i_, "") or NONE_LBL for i_ in ITEMS],
        })
        m_ed = st.data_editor(
            m_df, use_container_width=True, hide_index=True, disabled=["صنف الوصل"], key="map_ed",
            column_config={"صنف المخزن": st.column_config.SelectboxColumn(
                "صنف المخزن", options=[NONE_LBL] + stock_items, required=True)},
        )
        if st.button("حفظ الربط", key="map_save"):
            store["item_map"] = {
                str(r["صنف الوصل"]): ("" if r["صنف المخزن"] == NONE_LBL else str(r["صنف المخزن"]))
                for _, r in m_ed.iterrows()
            }
            save_store(store)
            st.success("انحفظ")
            st.rerun()

# ---------------- تبويب الوصولات ----------------
with tab_receipts:
    recs = store["receipts"]
    if not recs:
        st.info("ما كو وصولات محفوظة بعد.")
    else:
        df = pd.DataFrame([{
            "رقم الوصل": r["no"], "التاريخ": r["date"], "المكتب": r["name"],
            "الإجمالي": r["total"], "ملغي": "نعم" if r.get("cancelled") else "",
        } for r in reversed(recs)])
        st.dataframe(df, use_container_width=True, hide_index=True)
        pick = st.selectbox("اختار وصل لإعادة الطباعة", [r["no"] for r in reversed(recs)])
        rec = next(r for r in recs if r["no"] == pick)
        components.html(
            receipt_html(rec["no"], rec["date"], rec["time"], rec["due"], rec["name"],
                         rec["number"], rec["rep"], rec["rows"], rec["prev_debt"],
                         rec["discount"], rec["paid"], printable=True, preview=bool(rec.get("cancelled"))),
            height=780, scrolling=True,
        )

# ---------------- تبويب التقارير ----------------
with tab_reports:
    st.info("هنا نضيف تقاريرك الحالية (التوزيع، الكوالتي، الحافز...) بعد ما نخلص التجهيز.")
