# -*- coding: utf-8 -*-
"""个人工作区（v5.0 第三批）：便签、网站导航、客户分类、自定义字段、周历。

这些功能按业务员的日常用法重写自 CustomerManager，数据放在 ws_ 开头的新表里，
不改动原有表的含义。客户分类沿用 customers.category 这一列（原来就有、一直没用上）。
"""
from __future__ import annotations

import json
import re
from calendar import monthrange
from datetime import date, datetime, timedelta

import receivable

NOTE_COLORS = ("yellow", "blue", "green", "pink", "gray")
FIELD_KINDS = {"text": "文本", "number": "数字", "date": "日期", "select": "下拉选项"}
CAT_COLORS = ("blue", "green", "orange", "red", "purple", "gray")
WEEKDAYS = "一二三四五六日"

SCHEMA = """
CREATE TABLE IF NOT EXISTS ws_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT, content TEXT NOT NULL DEFAULT '',
    color TEXT DEFAULT 'yellow', pinned INTEGER DEFAULT 0, customer_id INTEGER,
    created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS ws_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, url TEXT NOT NULL,
    grp TEXT DEFAULT '', note TEXT DEFAULT '', sort INTEGER DEFAULT 0, created_at TEXT);
CREATE TABLE IF NOT EXISTS ws_categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE,
    color TEXT DEFAULT 'blue', sort INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS ws_fields (
    id INTEGER PRIMARY KEY AUTOINCREMENT, label TEXT NOT NULL, kind TEXT DEFAULT 'text',
    options TEXT DEFAULT '', sort INTEGER DEFAULT 0, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS ws_field_values (
    customer_id INTEGER NOT NULL, field_id INTEGER NOT NULL, value TEXT DEFAULT '',
    PRIMARY KEY (customer_id, field_id));
"""

# 常用网站：只在用户点「添加常用网站」时写入，之后可以随意改删。
DEFAULT_LINKS = [
    ("汇率与金融", "中国银行外汇牌价", "https://www.boc.cn/sourcedb/whpj/", "当天结汇价参考"),
    ("汇率与金融", "XE 汇率换算", "https://www.xe.com/currencyconverter/", ""),
    ("政府与政策", "海关总署", "http://www.customs.gov.cn/", "公告、税则、统计数据"),
    ("政府与政策", "商务部", "https://www.mofcom.gov.cn/", ""),
    ("物流查询", "Track-Trace 集装箱查询", "https://www.track-trace.com/container", "按箱号查船公司轨迹"),
    ("物流查询", "MarineTraffic 船舶位置", "https://www.marinetraffic.com/", ""),
    ("日常工具", "世界时钟", "https://www.timeanddate.com/worldclock/", "发邮件前看一下客户当地时间"),
    ("日常工具", "Google 翻译", "https://translate.google.com/", ""),
]


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def ensure(c) -> None:
    c.executescript(SCHEMA)


def _rows(c, sql, args=()):
    return [dict(r) for r in c.execute(sql, args).fetchall()]


def _int(v, default=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


# ---------------- 便签 ----------------
def notes(c):
    items = _rows(c, "SELECT n.*, cu.company_name AS customer FROM ws_notes n "
                     "LEFT JOIN customers cu ON cu.id=n.customer_id "
                     "ORDER BY n.pinned DESC, n.updated_at DESC, n.id DESC")
    return {"ok": True, "items": items}


def save_note(c, p):
    content = (p.get("content") or "").strip()
    if not content:
        return {"ok": False, "message": "便签内容不能为空"}
    if len(content) > 4000:
        return {"ok": False, "message": "便签太长了（最多 4000 字），长内容建议放到文档中心"}
    color = p.get("color") if p.get("color") in NOTE_COLORS else "yellow"
    pinned = 1 if p.get("pinned") else 0
    cust = _int(p.get("customer_id")) or None
    nid = _int(p.get("id"))
    if nid:
        if not c.execute("SELECT 1 FROM ws_notes WHERE id=?", (nid,)).fetchone():
            return {"ok": False, "message": "这条便签已经不在了"}
        c.execute("UPDATE ws_notes SET content=?,color=?,pinned=?,customer_id=?,updated_at=? WHERE id=?",
                  (content, color, pinned, cust, _now(), nid))
    else:
        nid = c.execute("INSERT INTO ws_notes(content,color,pinned,customer_id,created_at,updated_at) "
                        "VALUES(?,?,?,?,?,?)", (content, color, pinned, cust, _now(), _now())).lastrowid
    return {"ok": True, "id": nid}


def delete_note(c, p):
    c.execute("DELETE FROM ws_notes WHERE id=?", (_int(p.get("id")),))
    return {"ok": True}


# ---------------- 网站导航 ----------------
def links(c):
    return {"ok": True, "items": _rows(c, "SELECT * FROM ws_links ORDER BY grp, sort, id")}


def _clean_url(url: str) -> str:
    url = (url or "").strip()
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:(?!\d)", url) and not re.match(r"^https?://", url, re.I):
        return ""                      # javascript:、file: 之类一律不收（域名:端口 不受影响）
    if url and not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    # 只允许网页地址，防止把 javascript: 之类的东西存进来再被点击执行
    return url if re.match(r"^https?://[^\s]+$", url) else ""


def save_link(c, p):
    title = (p.get("title") or "").strip()
    url = _clean_url(p.get("url"))
    if not title:
        return {"ok": False, "message": "请填写网站名称"}
    if not url:
        return {"ok": False, "message": "网址不对，应该是 http:// 或 https:// 开头的地址"}
    grp = (p.get("grp") or "").strip()[:30]
    note = (p.get("note") or "").strip()[:200]
    lid = _int(p.get("id"))
    if lid:
        c.execute("UPDATE ws_links SET title=?,url=?,grp=?,note=? WHERE id=?", (title, url, grp, note, lid))
    else:
        lid = c.execute("INSERT INTO ws_links(title,url,grp,note,sort,created_at) VALUES(?,?,?,?,"
                        "(SELECT COALESCE(MAX(sort),0)+1 FROM ws_links),?)",
                        (title, url, grp, note, _now())).lastrowid
    return {"ok": True, "id": lid}


def delete_link(c, p):
    c.execute("DELETE FROM ws_links WHERE id=?", (_int(p.get("id")),))
    return {"ok": True}


def seed_links(c, p=None):
    have = {r[0] for r in c.execute("SELECT url FROM ws_links")}
    n = 0
    for grp, title, url, note in DEFAULT_LINKS:
        if url not in have:
            save_link(c, {"title": title, "url": url, "grp": grp, "note": note})
            n += 1
    return {"ok": True, "created": n, "message": "已添加 %d 个常用网站" % n if n else "常用网站都已经在了"}


# ---------------- 客户分类与自定义字段 ----------------
ACTIVE = "(merged_into IS NULL OR merged_into=0) AND COALESCE(deleted_at,'')=''"


def _has_col(c, table, col):
    return any(r[1] == col for r in c.execute("PRAGMA table_info(%s)" % table))


def _active(c):
    return ACTIVE if _has_col(c, "customers", "deleted_at") else "1=1"


def custom(c):
    act = _active(c)
    counts = {r[0]: r[1] for r in c.execute(
        "SELECT category, COUNT(*) FROM customers WHERE COALESCE(category,'')<>'' AND " + act +
        " GROUP BY category")}
    cats = _rows(c, "SELECT * FROM ws_categories ORDER BY sort, id")
    known = {x["name"] for x in cats}
    for x in cats:
        x["count"] = counts.get(x["name"], 0)
    # 历史数据里已经写在客户身上、但没登记过的分类，也列出来，免得看不见
    for name in sorted(set(counts) - known):
        cats.append({"id": 0, "name": name, "color": "gray", "sort": 999, "count": counts[name]})
    fields = _rows(c, "SELECT * FROM ws_fields ORDER BY sort, id")
    for f in fields:
        f["kind_label"] = FIELD_KINDS.get(f["kind"], f["kind"])
        f["option_list"] = [o for o in (f["options"] or "").split("\n") if o]
        f["used"] = c.execute("SELECT COUNT(*) FROM ws_field_values WHERE field_id=? AND value<>''",
                              (f["id"],)).fetchone()[0]
    uncategorized = c.execute("SELECT COUNT(*) FROM customers WHERE COALESCE(category,'')='' AND " + act).fetchone()[0]
    return {"ok": True, "categories": cats, "fields": fields, "uncategorized": uncategorized,
            "kinds": FIELD_KINDS, "colors": CAT_COLORS}


def save_category(c, p):
    name = (p.get("name") or "").strip()
    if not name:
        return {"ok": False, "message": "请填写分类名称"}
    if len(name) > 20:
        return {"ok": False, "message": "分类名称最多 20 个字"}
    color = p.get("color") if p.get("color") in CAT_COLORS else "blue"
    cid = _int(p.get("id"))
    dup = c.execute("SELECT id FROM ws_categories WHERE name=? AND id<>?", (name, cid)).fetchone()
    if dup:
        return {"ok": False, "message": "已经有一个叫「%s」的分类" % name}
    if cid:
        old = c.execute("SELECT name FROM ws_categories WHERE id=?", (cid,)).fetchone()
        if not old:
            return {"ok": False, "message": "这个分类已经不在了"}
        c.execute("UPDATE ws_categories SET name=?,color=? WHERE id=?", (name, color, cid))
        if old["name"] != name:        # 改名时，已经归到这个分类的客户跟着改
            c.execute("UPDATE customers SET category=? WHERE category=?", (name, old["name"]))
    else:
        cid = c.execute("INSERT INTO ws_categories(name,color,sort) VALUES(?,?,"
                        "(SELECT COALESCE(MAX(sort),0)+1 FROM ws_categories))", (name, color)).lastrowid
    return {"ok": True, "id": cid}


def delete_category(c, p):
    cid, name = _int(p.get("id")), (p.get("name") or "").strip()
    row = c.execute("SELECT name FROM ws_categories WHERE id=?", (cid,)).fetchone() if cid else None
    name = row["name"] if row else name
    if not name:
        return {"ok": False, "message": "没有找到这个分类"}
    n = c.execute("UPDATE customers SET category='' WHERE category=?", (name,)).rowcount
    c.execute("DELETE FROM ws_categories WHERE name=?", (name,))
    return {"ok": True, "cleared": n,
            "message": "已删除分类「%s」" % name + ("，%d 家客户变回未分类（客户本身不受影响）" % n if n else "")}


def save_field(c, p):
    label = (p.get("label") or "").strip()
    if not label:
        return {"ok": False, "message": "请填写字段名称"}
    if len(label) > 20:
        return {"ok": False, "message": "字段名称最多 20 个字"}
    kind = p.get("kind") if p.get("kind") in FIELD_KINDS else "text"
    opts = [o.strip() for o in re.split(r"[\n,，;；]", p.get("options") or "") if o.strip()]
    if kind == "select" and len(opts) < 2:
        return {"ok": False, "message": "下拉选项至少要有两个，用逗号或换行隔开"}
    options = "\n".join(dict.fromkeys(opts)) if kind == "select" else ""
    fid = _int(p.get("id"))
    if c.execute("SELECT 1 FROM ws_fields WHERE label=? AND id<>?", (label, fid)).fetchone():
        return {"ok": False, "message": "已经有一个叫「%s」的字段" % label}
    if c.execute("SELECT COUNT(*) FROM ws_fields").fetchone()[0] >= 30 and not fid:
        return {"ok": False, "message": "自定义字段最多 30 个"}
    if fid:
        old = c.execute("SELECT kind FROM ws_fields WHERE id=?", (fid,)).fetchone()
        if not old:
            return {"ok": False, "message": "这个字段已经不在了"}
        if old["kind"] != kind and c.execute(
                "SELECT 1 FROM ws_field_values WHERE field_id=? AND value<>''", (fid,)).fetchone():
            return {"ok": False, "message": "这个字段已经有客户填了内容，不能再改类型；可以新建一个字段"}
        c.execute("UPDATE ws_fields SET label=?,kind=?,options=? WHERE id=?", (label, kind, options, fid))
    else:
        fid = c.execute("INSERT INTO ws_fields(label,kind,options,sort) VALUES(?,?,?,"
                        "(SELECT COALESCE(MAX(sort),0)+1 FROM ws_fields))", (label, kind, options)).lastrowid
    return {"ok": True, "id": fid}


def delete_field(c, p):
    fid = _int(p.get("id"))
    n = c.execute("SELECT COUNT(*) FROM ws_field_values WHERE field_id=? AND value<>''", (fid,)).fetchone()[0]
    if n and not p.get("confirm"):
        return {"ok": False, "need_confirm": True, "used": n,
                "message": "有 %d 家客户填了这个字段，删除后这些内容会一起清掉，且不能恢复" % n}
    c.execute("DELETE FROM ws_field_values WHERE field_id=?", (fid,))
    c.execute("DELETE FROM ws_fields WHERE id=?", (fid,))
    return {"ok": True}


def _check_value(f, v):
    v = ("" if v is None else str(v)).strip()
    if not v:
        return "", None
    if f["kind"] == "number":
        try:
            float(v.replace(",", ""))
        except ValueError:
            return None, "「%s」应该填数字" % f["label"]
        v = v.replace(",", "")
    elif f["kind"] == "date":
        try:
            datetime.strptime(v, "%Y-%m-%d")
        except ValueError:
            return None, "「%s」的日期格式不对" % f["label"]
    elif f["kind"] == "select":
        if v not in (f["options"] or "").split("\n"):
            return None, "「%s」只能从给定的选项里选" % f["label"]
    return v[:500], None


def customer_custom(c, customer_id):
    row = c.execute("SELECT id, category FROM customers WHERE id=?", (customer_id,)).fetchone()
    if not row:
        return {"ok": False, "message": "没有找到这家客户"}
    d = custom(c)
    vals = {r[0]: r[1] for r in c.execute(
        "SELECT field_id, value FROM ws_field_values WHERE customer_id=?", (customer_id,))}
    fields = [dict(f, value=vals.get(f["id"], "")) for f in d["fields"] if f["active"]]
    return {"ok": True, "customer_id": customer_id, "category": row["category"] or "",
            "categories": d["categories"], "fields": fields}


def save_customer_custom(c, p):
    cid = _int(p.get("customer_id"))
    if not c.execute("SELECT 1 FROM customers WHERE id=?", (cid,)).fetchone():
        return {"ok": False, "message": "没有找到这家客户"}
    if "category" in p:
        cat = (p.get("category") or "").strip()
        if cat and not c.execute("SELECT 1 FROM ws_categories WHERE name=?", (cat,)).fetchone() \
                and not c.execute("SELECT 1 FROM customers WHERE category=?", (cat,)).fetchone():
            return {"ok": False, "message": "没有「%s」这个分类，请先在「分类与字段」里添加" % cat}
        c.execute("UPDATE customers SET category=? WHERE id=?", (cat, cid))
    values = p.get("values") or {}
    fields = {f["id"]: f for f in _rows(c, "SELECT * FROM ws_fields")}
    cleaned = []
    for k, v in values.items():                 # 先全部校验，有一项不对就整体不保存
        f = fields.get(_int(k))
        if not f:
            continue
        val, err = _check_value(f, v)
        if err:
            return {"ok": False, "message": err}
        cleaned.append((f["id"], val))
    for fid, val in cleaned:
        c.execute("INSERT INTO ws_field_values(customer_id,field_id,value) VALUES(?,?,?) "
                  "ON CONFLICT(customer_id,field_id) DO UPDATE SET value=excluded.value", (cid, fid, val))
    return {"ok": True, "message": "已保存"}


def copy_customer_values(c, src_id, dst_id):
    """合并客户时调用：把被合并客户的分类和自定义字段抄一份过去，保留方已填的不覆盖。
    只抄不删——合并可以撤销，撤销后被合并的那条档案上的内容还在。"""
    ensure(c)
    for r in c.execute("SELECT field_id, value FROM ws_field_values WHERE customer_id=? AND value<>''",
                       (src_id,)).fetchall():
        have = c.execute("SELECT value FROM ws_field_values WHERE customer_id=? AND field_id=?",
                         (dst_id, r[0])).fetchone()
        if not have or not have[0]:
            c.execute("INSERT OR REPLACE INTO ws_field_values(customer_id,field_id,value) VALUES(?,?,?)",
                      (dst_id, r[0], r[1]))
    c.execute("UPDATE customers SET category=(SELECT category FROM customers WHERE id=?) "
              "WHERE id=? AND COALESCE(category,'')=''", (src_id, dst_id))


# ---------------- 周历与月历 ----------------
def _collect_calendar_items(c, s0: str, s1: str, days: dict, now: datetime) -> None:
    def put(dt_str, item):
        k = (dt_str or "")[:10]
        if k in days:
            days[k].append(item)

    for r in c.execute(
            "SELECT t.id,t.title,t.kind,t.priority,t.status,t.due_date,t.customer_id,cu.company_name "
            "FROM todos t LEFT JOIN customers cu ON cu.id=t.customer_id "
            "WHERE t.due_date BETWEEN ? AND ? AND t.status IN ('open','done') ORDER BY t.id", (s0, s1 + " 99")):
        put(r["due_date"], {"type": "todo", "id": r["id"], "title": r["title"], "sub": r["company_name"] or "",
                            "done": r["status"] == "done", "urgent": r["priority"] in ("urgent", "high"),
                            "customer_id": r["customer_id"]})
    if _has_col(c, "customers", "next_action_at"):
        for r in c.execute("SELECT id,company_name,next_action,next_action_at FROM customers "
                           "WHERE next_action_at BETWEEN ? AND ? AND " + _active(c), (s0, s1 + " 99")):
            put(r["next_action_at"], {"type": "follow", "id": r["id"], "title": r["next_action"] or "跟进客户",
                                      "sub": r["company_name"], "customer_id": r["id"]})
    for x in receivable.aging(c, now)["items"]:
        if x["date"]:
            put(x["date"], {"type": "pay", "id": x["contract_id"], "sub": x["customer"] or x["contract_no"],
                            "title": "%s 应收 %s %s" % (x["kind_label"], x["currency"], format(x["amount"], ",.2f")),
                            "customer_id": x["customer_id"]})
    if _has_col(c, "pay_contracts", "etd"):
        dele = " AND COALESCE(deleted_at,'')=''" if _has_col(c, "pay_contracts", "deleted_at") else ""
        for r in c.execute("SELECT id,contract_no,title,etd,eta FROM pay_contracts WHERE 1=1" + dele):
            name = r["contract_no"] or r["title"] or ""
            put(r["etd"], {"type": "ship", "id": r["id"], "title": "预计开船", "sub": name})
            put(r["eta"], {"type": "ship", "id": r["id"], "title": "预计到港", "sub": name})
    has_visits = bool(c.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='customer_visits'"
    ).fetchone())
    if has_visits:
        for r in c.execute(
                "SELECT id,customer_id,customer_name,visit_date,location,summary "
                "FROM customer_visits WHERE COALESCE(deleted_at,'')='' AND visit_date BETWEEN ? AND ? ORDER BY id",
                (s0, s1 + " 99")):
            put(r["visit_date"], {"type": "visit", "id": r["id"],
                                  "title": "客户拜访 · " + (r["customer_name"] or "未建档"),
                                  "sub": r["location"] or (r["summary"] or "")[:36],
                                  "customer_id": r["customer_id"]})


def week(c, start=None, now=None):
    now = now or datetime.now()
    today = now.date()
    try:
        d0 = datetime.strptime(start, "%Y-%m-%d").date() if start else today
    except ValueError:
        d0 = today
    d0 = d0 - timedelta(days=d0.weekday())          # 周一开头
    d1 = d0 + timedelta(days=6)
    s0, s1 = d0.isoformat(), d1.isoformat()
    days = {(d0 + timedelta(days=i)).isoformat(): [] for i in range(7)}
    _collect_calendar_items(c, s0, s1, days, now)

    out = []
    for i, (dt_s, items) in enumerate(days.items()):
        out.append({"date": dt_s, "weekday": "周" + WEEKDAYS[i], "is_today": dt_s == today.isoformat(),
                    "past": dt_s < today.isoformat(), "items": items})
    overdue = c.execute("SELECT COUNT(*) FROM todos WHERE status='open' AND due_date<>'' AND due_date<?",
                        (min(s0, today.isoformat()),)).fetchone()[0]
    return {"ok": True, "start": s0, "end": s1, "prev": (d0 - timedelta(days=7)).isoformat(),
            "next": (d0 + timedelta(days=7)).isoformat(), "this_week": d0 <= today <= d1,
            "days": out, "total": sum(len(d["items"]) for d in out), "overdue_before": overdue}


def month(c, ym=None, now=None):
    now = now or datetime.now()
    today = now.date()
    try:
        if ym and re.fullmatch(r"\d{4}-\d{2}", ym.strip()):
            yr, mo = [int(x) for x in ym.strip().split("-")]
            m0 = date(yr, mo, 1)
        elif ym and re.fullmatch(r"\d{4}-\d{2}-\d{2}", ym.strip()):
            dt_parsed = datetime.strptime(ym.strip(), "%Y-%m-%d").date()
            m0 = dt_parsed.replace(day=1)
        else:
            m0 = today.replace(day=1)
    except ValueError:
        m0 = today.replace(day=1)

    m1 = m0.replace(day=monthrange(m0.year, m0.month)[1])
    prev_m = (m0 - timedelta(days=1)).strftime("%Y-%m")
    next_m = (m1 + timedelta(days=1)).strftime("%Y-%m")

    g0 = m0 - timedelta(days=m0.weekday())
    g1 = m1 + timedelta(days=(6 - m1.weekday()))
    span = (g1 - g0).days + 1
    days = {(g0 + timedelta(days=i)).isoformat(): [] for i in range(span)}
    _collect_calendar_items(c, g0.isoformat(), g1.isoformat(), days, now)

    out = []
    counts = {}
    in_month_total = 0
    for i, (dt_s, items) in enumerate(days.items()):
        cur_d = g0 + timedelta(days=i)
        in_m = m0 <= cur_d <= m1
        if in_m:
            in_month_total += len(items)
            for it in items:
                counts[it["type"]] = counts.get(it["type"], 0) + 1
        out.append({
            "date": dt_s,
            "day_num": cur_d.day,
            "weekday": "周" + WEEKDAYS[cur_d.weekday()],
            "in_month": in_m,
            "is_today": dt_s == today.isoformat(),
            "past": dt_s < today.isoformat(),
            "items": items,
        })
    overdue = c.execute("SELECT COUNT(*) FROM todos WHERE status='open' AND due_date<>'' AND due_date<?",
                        (min(m0.isoformat(), today.isoformat()),)).fetchone()[0]
    return {
        "ok": True,
        "month": m0.strftime("%Y-%m"),
        "label": "%d年%d月" % (m0.year, m0.month),
        "start": g0.isoformat(),
        "end": g1.isoformat(),
        "prev": prev_m,
        "next": next_m,
        "this_month": m0 <= today <= m1,
        "days": out,
        "total": in_month_total,
        "overdue_before": overdue,
        "counts": counts,
    }


def _parse_iso_date(val, fallback: date) -> date:
    s = (val or "").strip()[:10]
    if s:
        try:
            return datetime.strptime(s, "%Y-%m-%d").date()
        except ValueError:
            pass
    return fallback


def calendar_range(c, start=None, end=None, now=None):
    now = now or datetime.now()
    today = now.date()
    m0 = today.replace(day=1)
    m1 = m0.replace(day=monthrange(m0.year, m0.month)[1])
    def_start = m0 - timedelta(days=m0.weekday())
    def_end = m1 + timedelta(days=(6 - m1.weekday()))
    d0 = _parse_iso_date(start, def_start)
    d1 = _parse_iso_date(end, def_end)
    if d1 < d0:
        d1 = d0 + timedelta(days=6)
    if (d1 - d0).days > 92:
        d1 = d0 + timedelta(days=92)
    s0, s1 = d0.isoformat(), d1.isoformat()
    span = (d1 - d0).days + 1
    days = {(d0 + timedelta(days=i)).isoformat(): [] for i in range(span)}
    _collect_calendar_items(c, s0, s1, days, now)

    out_days = []
    events = []
    for i, (dt_s, items) in enumerate(days.items()):
        cur_d = d0 + timedelta(days=i)
        out_days.append({
            "date": dt_s,
            "weekday": "周" + WEEKDAYS[cur_d.weekday()],
            "is_today": dt_s == today.isoformat(),
            "past": dt_s < today.isoformat(),
            "items": items,
        })
        for idx, it in enumerate(items):
            events.append({
                "id": "%s:%s:%s:%d" % (it["type"], it["id"], dt_s, idx),
                "date": dt_s,
                "type": it["type"],
                "raw_id": it["id"],
                "title": it["title"],
                "sub": it.get("sub", ""),
                "customer_id": it.get("customer_id"),
                "done": bool(it.get("done")),
                "urgent": bool(it.get("urgent")),
                "movable": it["type"] in ("todo", "visit", "follow"),
            })
    overdue = c.execute("SELECT COUNT(*) FROM todos WHERE status='open' AND due_date<>'' AND due_date<?",
                        (min(s0, today.isoformat()),)).fetchone()[0]
    return {
        "ok": True,
        "start": s0,
        "end": s1,
        "days": out_days,
        "events": events,
        "total": len(events),
        "overdue_before": overdue,
    }


def reschedule_item(c, p):
    kind = (p.get("type") or "").strip()
    rid = _int(p.get("id"))
    new_date = (p.get("date") or "").strip()[:10]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", new_date):
        return {"ok": False, "message": "日期格式不正确，应为 YYYY-MM-DD"}
    try:
        datetime.strptime(new_date, "%Y-%m-%d")
    except ValueError:
        return {"ok": False, "message": "日期无效"}

    if kind == "todo":
        if not rid or not c.execute("SELECT 1 FROM todos WHERE id=?", (rid,)).fetchone():
            return {"ok": False, "message": "待办事项不存在"}
        if _has_col(c, "todos", "updated_at"):
            c.execute("UPDATE todos SET due_date=?, updated_at=? WHERE id=?", (new_date, _now(), rid))
        else:
            c.execute("UPDATE todos SET due_date=? WHERE id=?", (new_date, rid))
        return {"ok": True, "id": rid, "type": kind, "date": new_date, "message": "已调整待办日期至 " + new_date}

    if kind == "visit":
        has_visits = bool(c.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='customer_visits'"
        ).fetchone())
        if not has_visits or not rid or not c.execute(
                "SELECT 1 FROM customer_visits WHERE id=? AND COALESCE(deleted_at,'')=''", (rid,)).fetchone():
            return {"ok": False, "message": "客户拜访记录不存在"}
        c.execute("UPDATE customer_visits SET visit_date=? WHERE id=?", (new_date, rid))
        return {"ok": True, "id": rid, "type": kind, "date": new_date, "message": "已调整拜访日期至 " + new_date}

    if kind == "follow":
        if not rid or not _has_col(c, "customers", "next_action_at") or not c.execute("SELECT 1 FROM customers WHERE id=?", (rid,)).fetchone():
            return {"ok": False, "message": "客户记录不存在"}
        c.execute("UPDATE customers SET next_action_at=? WHERE id=?", (new_date, rid))
        return {"ok": True, "id": rid, "type": kind, "date": new_date, "message": "已调整下次跟进日期至 " + new_date}

    if kind in ("pay", "ship"):
        return {"ok": False, "message": "应收款与船期来自合同排期，请在合同与收款页面调整"}

    return {"ok": False, "message": "不支持调整此日程类型"}


# ---------------- 路由 ----------------
GET = {
    "/api/ws/notes": lambda c, q: notes(c),
    "/api/ws/links": lambda c, q: links(c),
    "/api/ws/custom": lambda c, q: custom(c),
    "/api/ws/customer": lambda c, q: customer_custom(c, _int(q.get("id"))),
    "/api/ws/week": lambda c, q: week(c, q.get("start")),
    "/api/ws/month": lambda c, q: month(c, q.get("month")),
    "/api/ws/calendar": lambda c, q: calendar_range(c, q.get("start"), q.get("end")),
}
POST = {
    "/api/ws/note/save": save_note, "/api/ws/note/delete": delete_note,
    "/api/ws/link/save": save_link, "/api/ws/link/delete": delete_link, "/api/ws/link/seed": seed_links,
    "/api/ws/category/save": save_category, "/api/ws/category/delete": delete_category,
    "/api/ws/field/save": save_field, "/api/ws/field/delete": delete_field,
    "/api/ws/customer/save": save_customer_custom,
    "/api/ws/calendar/reschedule": reschedule_item,
}


def handle(c, method, path, data):
    """匹配到就返回结果字典，否则返回 None（交回 app.py 继续往下走）。"""
    fn = (GET if method == "GET" else POST).get(path)
    if not fn:
        return None
    ensure(c)
    return fn(c, data or {})
