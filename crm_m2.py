# -*- coding: utf-8 -*-
"""外贸工作台 Pro · 商业化第二期核心引擎：
1. 低毛利报价审批流（红线校验、自动挂起锁定、主管特批放行/驳回、审计日志）
2. 客户寄样与快递单号台账（DHL/FedEx/UPS/SF 追踪、样品费与客户阶段自动联动、Excel 导出）
3. 老板 BI 业绩驾驶舱（商机加权漏斗、多币种折算、6月趋势、国家贡献、业务员龙虎榜、Excel 报表）
"""
from __future__ import annotations

from datetime import datetime, timedelta

import commercial
import entity
import sea
import xlsx
from core import now_str

SCHEMA = """
CREATE TABLE IF NOT EXISTS quote_approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    quotation_id INTEGER NOT NULL,
    quote_no TEXT DEFAULT '',
    action TEXT DEFAULT '',
    margin_pct REAL DEFAULT 0,
    redline_pct REAL DEFAULT 10.0,
    actor TEXT DEFAULT '',
    note TEXT DEFAULT '',
    ts TEXT
);
CREATE TABLE IF NOT EXISTS samples (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sample_no TEXT NOT NULL UNIQUE,
    customer_id INTEGER,
    customer_name TEXT DEFAULT '',
    contact_person TEXT DEFAULT '',
    country TEXT DEFAULT '',
    product_desc TEXT DEFAULT '',
    qty_desc TEXT DEFAULT '',
    carrier TEXT DEFAULT 'DHL',
    tracking_no TEXT DEFAULT '',
    sample_fee_usd REAL DEFAULT 0,
    courier_fee_cny REAL DEFAULT 0,
    fee_payer TEXT DEFAULT '我方承担',
    shipped_at TEXT DEFAULT '',
    status TEXT DEFAULT 'preparing',
    feedback TEXT DEFAULT '',
    owner_id INTEGER DEFAULT 0,
    owner TEXT DEFAULT '',
    created_at TEXT,
    updated_at TEXT,
    deleted_at TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS customer_visits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    visit_no TEXT NOT NULL UNIQUE,
    customer_id INTEGER DEFAULT 0,
    customer_name TEXT DEFAULT '',
    contact_person TEXT DEFAULT '',
    visit_type TEXT DEFAULT 'onsite',
    visit_date TEXT DEFAULT '',
    location TEXT DEFAULT '',
    participants TEXT DEFAULT '',
    summary TEXT DEFAULT '',
    outcome TEXT DEFAULT 'positive',
    next_plan TEXT DEFAULT '',
    next_date TEXT DEFAULT '',
    owner_id INTEGER DEFAULT 0,
    owner TEXT DEFAULT '',
    created_at TEXT,
    updated_at TEXT,
    deleted_at TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS deals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    deal_no TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL DEFAULT '',
    customer_id INTEGER DEFAULT 0,
    customer_name TEXT DEFAULT '',
    contact_person TEXT DEFAULT '',
    country TEXT DEFAULT '',
    stage TEXT DEFAULT 'lead',
    amount REAL DEFAULT 0,
    currency TEXT DEFAULT 'USD',
    probability INTEGER DEFAULT 15,
    expected_close TEXT DEFAULT '',
    product_summary TEXT DEFAULT '',
    quotation_id INTEGER DEFAULT 0,
    quotation_no TEXT DEFAULT '',
    contract_id INTEGER DEFAULT 0,
    next_step TEXT DEFAULT '',
    next_step_date TEXT DEFAULT '',
    lost_reason TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    owner_id INTEGER DEFAULT 0,
    owner TEXT DEFAULT '',
    created_at TEXT,
    updated_at TEXT,
    deleted_at TEXT DEFAULT ''
);
"""

DEAL_STAGES = [
    ("lead", "初步线索", 15, "#64748b"),
    ("contacted", "需求确认", 30, "#2563eb"),
    ("quoted", "正式报价", 50, "#7c3aed"),
    ("sample", "寄样 / 验厂", 70, "#d97706"),
    ("contract", "合同谈判", 85, "#0891b2"),
    ("won", "赢单成交", 100, "#16a34a"),
    ("lost", "输单关闭", 0, "#9ca3af"),
]
DEAL_STAGE_MAP = {k: (lbl, prob, col) for k, lbl, prob, col in DEAL_STAGES}

VISIT_TYPES = {
    "onsite": "上门拜访",
    "factory": "客户验厂",
    "exhibition": "展会面谈",
    "video": "视频会议",
    "phone": "电话深访",
}

VISIT_OUTCOMES = {
    "positive": "意向积极",
    "quoted": "现场报价",
    "sample": "确认寄样",
    "neutral": "持续跟进",
    "blocker": "存在阻力",
}

CARRIER_URLS = {
    "DHL": "https://www.dhl.com/en/express/tracking.html?AWB={no}",
    "FedEx": "https://www.fedex.com/fedextrack/?trknbr={no}",
    "UPS": "https://www.ups.com/track?tracknum={no}",
    "TNT": "https://www.tnt.com/express/zh_cn/site/shipping-tools/tracking.html?searchType=con&cons={no}",
    "SF": "https://www.sf-express.com/chn/sc/dynamic_function/waybill/#search/bill-number/{no}",
    "EMS": "https://www.ems.com.cn/queryList?mailNum={no}",
}

SAMPLE_STATUS = {
    "preparing": "备样中",
    "shipped": "已寄出",
    "delivered": "已签收",
    "feedback_ok": "客户认可",
    "rejected": "未通过",
}

STAGE_INFO = [
    ("lead", "初步线索", 0.15, 8000.0),
    ("contacted", "已建联沟通", 0.30, 12000.0),
    ("quoted", "已发正式报价", 0.50, 22000.0),
    ("sample", "寄样验证中", 0.70, 28000.0),
    ("contract", "合同推进中", 0.85, 42000.0),
    ("won", "已签单成交", 1.00, 50000.0),
]

FX_TO_USD = {
    "USD": 1.0,
    "CNY": 1.0 / 7.1,
    "RMB": 1.0 / 7.1,
    "EUR": 1.08,
    "GBP": 1.26,
    "AED": 1.0 / 3.67,
    "SAR": 1.0 / 3.75,
}


def ensure(c) -> None:
    try:
        import quotation
        quotation.ensure_tables(c)
    except Exception:
        pass
    c.executescript(SCHEMA)
    qcols = {r[1] for r in c.execute("PRAGMA table_info(quotations)")}
    for col, col_def in (
        ("actual_margin", "REAL DEFAULT 0"),
        ("approval_status", "TEXT DEFAULT 'none'"),
        ("approval_note", "TEXT DEFAULT ''"),
        ("approved_by", "TEXT DEFAULT ''"),
        ("approved_at", "TEXT DEFAULT ''"),
    ):
        if col not in qcols:
            c.execute("ALTER TABLE quotations ADD COLUMN %s %s" % (col, col_def))


def to_usd(amount: float, currency: str = "USD", fx_rate: float = 7.1) -> float:
    amt = float(amount or 0)
    cur = (currency or "USD").strip().upper()
    if cur == "CNY" or cur == "RMB":
        rate = float(fx_rate or 7.1)
        return amt / max(rate, 0.01)
    return amt * FX_TO_USD.get(cur, 1.0)


# ---------------- 1. 低毛利报价审批流 ----------------
def approval_config(cfg: dict | None = None) -> dict:
    pl = commercial.get_plugins(cfg)
    return {
        "approval_enabled": bool(pl.get("approval_enabled", True)),
        "min_margin_pct": float(pl.get("min_margin_pct", 10.0)),
    }


def compute_quote_margin(items: list, fx_rate: float, target_margin: float = 0.14) -> float:
    fx = max(0.01, float(fx_rate or 7.1))
    rev_cny = 0.0
    cost_cny = 0.0
    for it in (items or []):
        qty = float(it.get("qty_sqm") or 0)
        ucost = float(it.get("unit_cost_cny") or 0)
        sub_fx = float(it.get("subtotal_fx") or 0)
        if sub_fx <= 0 and qty > 0:
            sub_fx = float(it.get("unit_price_fx") or 0) * qty
        sub_rev_cny = sub_fx * fx
        if sub_rev_cny > 0:
            rev_cny += sub_rev_cny
            cost_cny += max(0.0, ucost * qty)
    if rev_cny > 0 and cost_cny > 0:
        return round((rev_cny - cost_cny) / rev_cny, 4)
    return round(float(target_margin or 0.14), 4)


def _actor_name(user: dict | None) -> str:
    if not user:
        return "本机管理员"
    return str(user.get("name") or user.get("username") or "用户")


def evaluate_save_approval(c, qid: int, quote_no: str, actual_margin: float,
                           user: dict | None, submit_note: str = "") -> tuple[str, str]:
    ensure(c)
    acfg = approval_config()
    margin_pct = round(float(actual_margin or 0) * 100.0, 2)
    redline = acfg["min_margin_pct"]
    actor = _actor_name(user)
    ts = now_str()
    role = (user or {}).get("role", "admin")
    is_sales = role == "sales" and not (user or {}).get("local")

    c.execute("UPDATE quotations SET actual_margin=? WHERE id=?", (float(actual_margin or 0), int(qid)))

    if not acfg["approval_enabled"] or margin_pct >= redline - 1e-6:
        c.execute(
            "UPDATE quotations SET approval_status='none', approval_note='', approved_by='', approved_at='' WHERE id=?",
            (int(qid),),
        )
        return "none", ""

    if is_sales or submit_note == "__FORCE_PENDING__":
        note_txt = (submit_note if submit_note != "__FORCE_PENDING__" else "") or (
            "整单毛利 %.1f%% 低于公司红线 %.1f%%，自动进入主管特批" % (margin_pct, redline)
        )
        c.execute(
            "UPDATE quotations SET approval_status='pending', approval_note=?, approved_by='', approved_at='' WHERE id=?",
            (note_txt, int(qid)),
        )
        c.execute(
            "INSERT INTO quote_approvals(quotation_id,quote_no,action,margin_pct,redline_pct,actor,note,ts) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (int(qid), quote_no, "submit", margin_pct, redline, actor, note_txt, ts),
        )
        return "pending", "毛利率 %.1f%% 低于红线 %.1f%%，已自动提交主管审批，放行前将锁定对外导出" % (margin_pct, redline)

    note_txt = submit_note or ("管理权限低于红线（%.1f%% < %.1f%%）默认特批放行" % (margin_pct, redline))
    c.execute(
        "UPDATE quotations SET approval_status='approved', approval_note=?, approved_by=?, approved_at=? WHERE id=?",
        (note_txt, actor, ts, int(qid)),
    )
    c.execute(
        "INSERT INTO quote_approvals(quotation_id,quote_no,action,margin_pct,redline_pct,actor,note,ts) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (int(qid), quote_no, "auto_approve", margin_pct, redline, actor, note_txt, ts),
    )
    return "approved", "毛利率 %.1f%% 低于红线 %.1f%%，已按管理权限记录特批放行" % (margin_pct, redline)


def submit_for_approval(c, cfg: dict, user: dict | None, qid: int, note: str = "") -> dict:
    ensure(c)
    row = c.execute("SELECT * FROM quotations WHERE id=? AND COALESCE(deleted_at,'')=''", (int(qid),)).fetchone()
    if not row:
        return {"ok": False, "message": "未找到报价单"}
    acfg = approval_config(cfg)
    margin_pct = round(float(row["actual_margin"] or row["target_margin"] or 0) * 100.0, 2)
    actor = _actor_name(user)
    ts = now_str()
    msg_note = (note or "").strip() or "业务员申请特价审批"
    c.execute(
        "UPDATE quotations SET approval_status='pending', approval_note=?, approved_by='', approved_at=?, updated_at=? WHERE id=?",
        (msg_note, ts, int(qid)),
    )
    c.execute(
        "INSERT INTO quote_approvals(quotation_id,quote_no,action,margin_pct,redline_pct,actor,note,ts) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (int(qid), row["quote_no"], "submit", margin_pct, acfg["min_margin_pct"], actor, msg_note, ts),
    )
    return {"ok": True, "approval_status": "pending", "message": "已提交报价单 %s 至主管审批队列" % row["quote_no"]}


def decide_approval(c, cfg: dict, actor: dict | None, qid: int, decision: str, note: str = "") -> dict:
    ensure(c)
    if decision not in ("approved", "rejected"):
        return {"ok": False, "message": "无效的审批结论"}
    row = c.execute("SELECT * FROM quotations WHERE id=? AND COALESCE(deleted_at,'')=''", (int(qid),)).fetchone()
    if not row:
        return {"ok": False, "message": "未找到报价单"}
    acfg = approval_config(cfg)
    margin_pct = round(float(row["actual_margin"] or row["target_margin"] or 0) * 100.0, 2)
    act_name = _actor_name(actor)
    ts = now_str()
    clean_note = (note or "").strip() or ("同意特价放行" if decision == "approved" else "毛利过低，请调价重报")
    c.execute(
        "UPDATE quotations SET approval_status=?, approval_note=?, approved_by=?, approved_at=?, updated_at=? WHERE id=?",
        (decision, clean_note, act_name, ts, ts, int(qid)),
    )
    c.execute(
        "INSERT INTO quote_approvals(quotation_id,quote_no,action,margin_pct,redline_pct,actor,note,ts) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (int(qid), row["quote_no"], decision, margin_pct, acfg["min_margin_pct"], act_name, clean_note, ts),
    )
    return {
        "ok": True,
        "approval_status": decision,
        "message": ("已批准放行报价单 %s" if decision == "approved" else "已驳回报价单 %s") % row["quote_no"],
    }


def list_approvals(c, cfg: dict, user: dict | None, status_filter: str = "all") -> dict:
    ensure(c)
    acfg = approval_config(cfg)
    where = ["COALESCE(deleted_at,'')=''", "COALESCE(approval_status,'none')<>'none'"]
    args = []
    if sea.isolation_active(cfg, user):
        uname = str((user or {}).get("username") or "").strip().lower()
        where.append("LOWER(COALESCE(created_by,''))=?")
        args.append(uname)

    all_rows = [
        dict(r) for r in c.execute(
            "SELECT id, quote_no, title, customer_id, customer_name, currency, fx_rate, "
            "total_fx, total_cny, target_margin, actual_margin, approval_status, approval_note, "
            "approved_by, approved_at, created_by, updated_at, created_at "
            "FROM quotations WHERE " + " AND ".join(where) + " ORDER BY updated_at DESC, id DESC LIMIT 200",
            args,
        )
    ]
    counts = {"all": len(all_rows), "pending": 0, "approved": 0, "rejected": 0}
    for r in all_rows:
        st = r.get("approval_status") or "none"
        if st in counts:
            counts[st] += 1
        r["margin_pct"] = round(float(r.get("actual_margin") or r.get("target_margin") or 0) * 100.0, 2)

    if status_filter and status_filter != "all":
        items = [r for r in all_rows if r.get("approval_status") == status_filter]
    else:
        items = all_rows

    logs = [dict(r) for r in c.execute("SELECT * FROM quote_approvals ORDER BY id DESC LIMIT 80")]
    return {"ok": True, "config": acfg, "counts": counts, "items": items, "logs": logs}


def can_export_quote(c, cfg: dict, user: dict | None, qid: int) -> tuple[bool, str]:
    ensure(c)
    acfg = approval_config(cfg)
    if not acfg["approval_enabled"]:
        return True, ""
    if not user or user.get("local") or user.get("role") in ("admin", "manager"):
        return True, ""
    row = c.execute("SELECT approval_status, quote_no FROM quotations WHERE id=?", (int(qid),)).fetchone()
    if not row:
        return True, ""
    st = str(row["approval_status"] or "none")
    if st in ("pending", "rejected"):
        return False, "报价单 %s 当前处于「%s」状态，需主管审批放行后才可导出" % (
            row["quote_no"], "待审批" if st == "pending" else "已驳回"
        )
    return True, ""


# ---------------- 2. 客户寄样与快递单号台账 ----------------
def _next_sample_no(c) -> str:
    yr = datetime.now().strftime("%Y")
    cnt = c.execute("SELECT COUNT(*) FROM samples WHERE sample_no LIKE ?", (f"SMP-{yr}-%",)).fetchone()[0]
    return "SMP-%s-%03d" % (yr, cnt + 1)


def _track_url(carrier: str, tracking_no: str) -> str:
    no = (tracking_no or "").strip()
    if not no:
        return ""
    tpl = CARRIER_URLS.get((carrier or "").strip(), "https://t.17track.net/zh-cn#nums={no}")
    return tpl.format(no=no)


def list_samples(c, cfg: dict, user: dict | None, status_filter: str = "", q: str = "") -> dict:
    ensure(c)
    where = ["COALESCE(s.deleted_at,'')=''"]
    args = []
    if sea.isolation_active(cfg, user):
        uid = int((user or {}).get("id") or 0)
        uname = str((user or {}).get("username") or "").strip().lower()
        dname = str((user or {}).get("name") or uname).strip().lower()
        where.append("(s.owner_id=? OR LOWER(COALESCE(s.owner,'')) IN (?, ?))")
        args += [uid, uname, dname]
    if status_filter and status_filter != "all":
        where.append("s.status=?")
        args.append(status_filter)
    kw = "%" + (q or "").strip() + "%"
    if kw.strip("%"):
        where.append("(s.sample_no LIKE ? OR s.customer_name LIKE ? OR s.product_desc LIKE ? OR s.tracking_no LIKE ? OR s.country LIKE ?)")
        args += [kw] * 5

    rows = [
        dict(r) for r in c.execute(
            "SELECT s.* FROM samples s WHERE " + " AND ".join(where) + " ORDER BY s.id DESC LIMIT 200",
            args,
        )
    ]
    for r in rows:
        r["status_label"] = SAMPLE_STATUS.get(r.get("status") or "preparing", r.get("status") or "")
        r["track_url"] = _track_url(r.get("carrier"), r.get("tracking_no"))

    # KPI 统计基于当前用户可见全集（不受 status 筛选影响）
    base_where = [w for w in where if w != "s.status=?"]
    base_args = args[:]
    if status_filter and status_filter != "all":
        idx_st = where.index("s.status=?")
        del base_args[idx_st - 1]
    all_rows = [
        dict(r) for r in c.execute(
            "SELECT status, sample_fee_usd, courier_fee_cny FROM samples s WHERE " + " AND ".join(base_where),
            base_args,
        )
    ]
    kpis = {
        "total": len(all_rows),
        "in_transit": sum(1 for r in all_rows if r["status"] in ("preparing", "shipped")),
        "delivered": sum(1 for r in all_rows if r["status"] == "delivered"),
        "approved_ok": sum(1 for r in all_rows if r["status"] == "feedback_ok"),
        "total_courier_cny": round(sum(float(r["courier_fee_cny"] or 0) for r in all_rows), 2),
        "total_fee_usd": round(sum(float(r["sample_fee_usd"] or 0) for r in all_rows), 2),
    }

    sc_sql, sc_args = sea.customer_scope_sql(cfg, user, "cu")
    c_where = ["COALESCE(cu.deleted_at,'')=''", "COALESCE(cu.merged_into,0)=0"]
    c_args = []
    if sc_sql:
        c_where.append(sc_sql)
        c_args += sc_args
    customers = [
        dict(r) for r in c.execute(
            "SELECT cu.id, cu.company_name, cu.contact_person, cu.country FROM customers cu WHERE " +
            " AND ".join(c_where) + " ORDER BY cu.id DESC LIMIT 200",
            c_args,
        )
    ]
    return {"ok": True, "items": rows, "kpis": kpis, "statuses": SAMPLE_STATUS, "customers": customers}


def save_sample(c, cfg: dict, user: dict | None, p: dict) -> dict:
    ensure(c)
    sid = int(p.get("id") or 0)
    cid = int(p.get("customer_id") or 0) or None
    cname = str(p.get("customer_name") or "").strip()
    contact = str(p.get("contact_person") or "").strip()
    country = str(p.get("country") or "").strip()
    prod = str(p.get("product_desc") or "").strip()
    if not prod:
        return {"ok": False, "message": "请填写寄出样品名称与规格"}

    if cid:
        crow = c.execute("SELECT company_name, contact_person, country, stage FROM customers WHERE id=?", (cid,)).fetchone()
        if crow:
            cname = cname or crow["company_name"]
            contact = contact or crow["contact_person"]
            country = country or crow["country"]
    if not cname:
        cname = "散客 / 未建档客户"

    status = p.get("status") if p.get("status") in SAMPLE_STATUS else "preparing"
    carrier = str(p.get("carrier") or "DHL").strip()
    track_no = str(p.get("tracking_no") or "").strip()
    if track_no and status == "preparing" and not p.get("status"):
        status = "shipped"
    now = now_str()
    shipped_at = str(p.get("shipped_at") or "").strip() or (now[:10] if status != "preparing" else "")
    u = user or {"id": 0, "username": "管理员", "name": "管理员"}
    uid = int(u.get("id") or 0)
    uname = _actor_name(u)

    if sid:
        c.execute(
            "UPDATE samples SET customer_id=?, customer_name=?, contact_person=?, country=?, "
            "product_desc=?, qty_desc=?, carrier=?, tracking_no=?, sample_fee_usd=?, courier_fee_cny=?, "
            "fee_payer=?, shipped_at=?, status=?, feedback=?, updated_at=? WHERE id=?",
            (cid, cname, contact, country, prod, str(p.get("qty_desc") or ""), carrier, track_no,
             float(p.get("sample_fee_usd") or 0), float(p.get("courier_fee_cny") or 0),
             str(p.get("fee_payer") or "我方承担"), shipped_at, status, str(p.get("feedback") or ""), now, sid),
        )
        sno = c.execute("SELECT sample_no FROM samples WHERE id=?", (sid,)).fetchone()["sample_no"]
        msg = "寄样记录 %s 已更新" % sno
    else:
        sno = _next_sample_no(c)
        sid = c.execute(
            "INSERT INTO samples(sample_no,customer_id,customer_name,contact_person,country,"
            "product_desc,qty_desc,carrier,tracking_no,sample_fee_usd,courier_fee_cny,"
            "fee_payer,shipped_at,status,feedback,owner_id,owner,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (sno, cid, cname, contact, country, prod, str(p.get("qty_desc") or ""), carrier, track_no,
             float(p.get("sample_fee_usd") or 0), float(p.get("courier_fee_cny") or 0),
             str(p.get("fee_payer") or "我方承担"), shipped_at, status, str(p.get("feedback") or ""),
             uid, uname, now, now),
        ).lastrowid
        msg = "已登记寄样 %s" % sno

    if cid:
        summary = "%s · %s %s" % (prod, carrier, track_no or SAMPLE_STATUS[status])
        entity.add_activity(c, cid, "sample", "samples", sid, "寄样与快递", summary[:180], uname)
        c.execute(
            "UPDATE customers SET stage='sample' WHERE id=? AND COALESCE(stage,'lead') IN ('lead','contacted','quoted')",
            (cid,),
        )
    return {"ok": True, "id": sid, "sample_no": sno, "message": msg}


def update_sample_status(c, cfg: dict, user: dict | None, sid: int, status: str, feedback: str = "") -> dict:
    ensure(c)
    if status not in SAMPLE_STATUS:
        return {"ok": False, "message": "无效的样品状态"}
    row = c.execute("SELECT * FROM samples WHERE id=? AND COALESCE(deleted_at,'')=''", (int(sid),)).fetchone()
    if not row:
        return {"ok": False, "message": "未找到寄样记录"}
    now = now_str()
    fb = (feedback or "").strip() or row["feedback"] or ""
    shipped_at = row["shipped_at"] or (now[:10] if status == "shipped" else "")
    c.execute(
        "UPDATE samples SET status=?, feedback=?, shipped_at=?, updated_at=? WHERE id=?",
        (status, fb, shipped_at, now, int(sid)),
    )
    if row["customer_id"]:
        entity.add_activity(
            c, row["customer_id"], "sample", "samples", int(sid),
            "样品状态更新：" + SAMPLE_STATUS[status], fb or row["product_desc"], _actor_name(user),
        )
    return {"ok": True, "message": "已更新为「%s」" % SAMPLE_STATUS[status]}


def delete_sample(c, cfg: dict, user: dict | None, sid: int) -> dict:
    ensure(c)
    c.execute("UPDATE samples SET deleted_at=? WHERE id=?", (now_str(), int(sid)))
    return {"ok": True, "message": "寄样记录已移入回收站"}


def restore_sample(c, sid: int) -> dict:
    ensure(c)
    c.execute("UPDATE samples SET deleted_at='' WHERE id=?", (int(sid),))
    return {"ok": True, "message": "已恢复寄样记录"}


def export_samples_xlsx(c, cfg: dict, user: dict | None) -> bytes:
    data = list_samples(c, cfg, user, "all", "")
    return xlsx.build_xlsx([{
        "name": "客户寄样与快递台账",
        "columns": [
            ("寄样单号", 16), ("客户公司", 28), ("国家", 14), ("联系人", 14),
            ("样品名称与规格", 32), ("数量", 12), ("承运商", 10), ("快递单号", 20),
            ("样品费(USD)", 12), ("运费(CNY)", 12), ("费用承担", 12),
            ("状态", 12), ("寄出日期", 12), ("归属业务员", 14), ("客户反馈", 28),
        ],
        "rows": [
            [
                r["sample_no"], r["customer_name"], r["country"], r["contact_person"],
                r["product_desc"], r["qty_desc"], r["carrier"], r["tracking_no"],
                r["sample_fee_usd"], r["courier_fee_cny"], r["fee_payer"],
                r["status_label"], r["shipped_at"], r["owner"], r["feedback"],
            ]
            for r in data["items"]
        ],
    }])


# ---------------- 3. 老板 BI 业绩驾驶舱 ----------------
def _period_start(period: str) -> str:
    now = datetime.now()
    if period == "month":
        return now.strftime("%Y-%m-01")
    if period == "quarter":
        qm = ((now.month - 1) // 3) * 3 + 1
        return "%04d-%02d-01" % (now.year, qm)
    if period == "year":
        return now.strftime("%Y-01-01")
    return ""


def _recent_months(n: int = 6) -> list[str]:
    now = datetime.now().replace(day=1)
    out = []
    cur = now
    for _ in range(n):
        out.append(cur.strftime("%Y-%m"))
        cur = (cur - timedelta(days=1)).replace(day=1)
    return list(reversed(out))


def bi_overview(c, cfg: dict, user: dict | None, period: str = "all") -> dict:
    ensure(c)
    cutoff = _period_start(period)
    isolated = sea.isolation_active(cfg, user)
    sc_sql, sc_args = sea.customer_scope_sql(cfg, user, "cu")

    # 1. 客户范围
    cu_where = ["COALESCE(cu.deleted_at,'')=''", "COALESCE(cu.merged_into,0)=0"]
    cu_args = []
    if sc_sql:
        cu_where.append(sc_sql)
        cu_args += sc_args
    customers = [
        dict(r) for r in c.execute(
            "SELECT cu.id, cu.company_name, COALESCE(NULLIF(cu.country,''),'未标注') AS country, "
            "COALESCE(NULLIF(cu.stage,''),'lead') AS stage, COALESCE(NULLIF(cu.owner,''),'未分配') AS owner, "
            "cu.owner_id, cu.created_at "
            "FROM customers cu WHERE " + " AND ".join(cu_where),
            cu_args,
        )
    ]
    cust_ids = {r["id"] for r in customers}
    cust_by_id = {r["id"]: r for r in customers}

    # 2. 询盘统计
    inq_sql = "SELECT i.id, i.customer_id, i.status, COALESCE(i.received_at, i.created_at, '') AS dt FROM inquiries i"
    inq_args = []
    if cutoff:
        inq_sql += " WHERE substr(COALESCE(i.received_at, i.created_at, ''),1,10)>=?"
        inq_args.append(cutoff)
    inqs = [dict(r) for r in c.execute(inq_sql, inq_args)]
    if isolated:
        inqs = [x for x in inqs if x["customer_id"] in cust_ids]

    # 3. 报价单统计
    q_where = ["COALESCE(deleted_at,'')=''"]
    q_args = []
    if cutoff:
        q_where.append("substr(COALESCE(created_at,''),1,10)>=?")
        q_args.append(cutoff)
    if isolated:
        uname = str((user or {}).get("username") or "").strip().lower()
        q_where.append("LOWER(COALESCE(created_by,''))=?")
        q_args.append(uname)
    quotes = [
        dict(r) for r in c.execute(
            "SELECT id, quote_no, customer_id, currency, fx_rate, total_fx, total_cny, "
            "target_margin, actual_margin, approval_status, created_by, created_at "
            "FROM quotations WHERE " + " AND ".join(q_where),
            q_args,
        )
    ]

    # 4. 合同与回款统计
    pc_where = ["COALESCE(deleted_at,'')=''"]
    pc_args = []
    if cutoff:
        pc_where.append("substr(COALESCE(created_at,''),1,10)>=?")
        pc_args.append(cutoff)
    contracts = [
        dict(r) for r in c.execute(
            "SELECT id, customer_id, contract_no, currency, COALESCE(original_value,0)+COALESCE(supplemental_value,0) AS val, created_at "
            "FROM pay_contracts WHERE " + " AND ".join(pc_where),
            pc_args,
        )
    ]
    if isolated:
        contracts = [x for x in contracts if x["customer_id"] in cust_ids]

    rc_sql = (
        "SELECT r.id, r.contract_id, r.amount, r.date, pc.currency, pc.customer_id "
        "FROM pay_receipts r JOIN pay_contracts pc ON pc.id=r.contract_id "
        "WHERE COALESCE(pc.deleted_at,'')=''"
    )
    rc_args = []
    if cutoff:
        rc_sql += " AND COALESCE(r.date,'')>=?"
        rc_args.append(cutoff)
    receipts = [dict(r) for r in c.execute(rc_sql, rc_args)]
    if isolated:
        receipts = [x for x in receipts if x["customer_id"] in cust_ids]

    # 5. 寄样与拜访统计
    smp_where = ["COALESCE(deleted_at,'')=''"]
    smp_args = []
    if cutoff:
        smp_where.append("substr(COALESCE(created_at,''),1,10)>=?")
        smp_args.append(cutoff)
    if isolated:
        uid = int((user or {}).get("id") or 0)
        uname = str((user or {}).get("username") or "").strip().lower()
        dname = str((user or {}).get("name") or uname).strip().lower()
        smp_where.append("(owner_id=? OR LOWER(COALESCE(owner,'')) IN (?, ?))")
        smp_args += [uid, uname, dname]
    samples_cnt = c.execute("SELECT COUNT(*) FROM samples WHERE " + " AND ".join(smp_where), smp_args).fetchone()[0]

    vst_where = ["COALESCE(deleted_at,'')=''"]
    vst_args = []
    if cutoff:
        vst_where.append("COALESCE(NULLIF(visit_date,''), substr(created_at,1,10))>=?")
        vst_args.append(cutoff)
    if isolated:
        uid = int((user or {}).get("id") or 0)
        uname = str((user or {}).get("username") or "").strip().lower()
        dname = str((user or {}).get("name") or uname).strip().lower()
        vst_where.append("(owner_id=? OR LOWER(COALESCE(owner,'')) IN (?, ?))")
        vst_args += [uid, uname, dname]
    visits_cnt = c.execute("SELECT COUNT(*) FROM customer_visits WHERE " + " AND ".join(vst_where), vst_args).fetchone()[0]

    # 汇总核心 KPI
    quotes_usd = round(sum(to_usd(q["total_fx"], q["currency"], q["fx_rate"]) for q in quotes), 2)
    margins = [float(q.get("actual_margin") or q.get("target_margin") or 0) * 100 for q in quotes]
    avg_margin_pct = round(sum(margins) / len(margins), 1) if margins else 0.0
    contracts_usd = round(sum(to_usd(pc["val"], pc["currency"]) for pc in contracts), 2)
    receipts_usd = round(sum(to_usd(r["amount"], r["currency"]) for r in receipts), 2)
    outstanding_usd = round(max(0.0, contracts_usd - receipts_usd), 2)
    collection_pct = round((receipts_usd / contracts_usd) * 100.0, 1) if contracts_usd > 0 else 0.0
    inq_total = len(inqs)
    inq_quoted = sum(1 for x in inqs if x["status"] in ("quoted", "closed"))
    inq_conv_pct = round((inq_quoted / inq_total) * 100.0, 1) if inq_total > 0 else 0.0
    pending_apr = c.execute(
        "SELECT COUNT(*) FROM quotations WHERE COALESCE(deleted_at,'')='' AND approval_status='pending'"
    ).fetchone()[0]

    # 若存在真实商机（deals），优先基于商机金额与赢率计算 BI 漏斗与加权预测；否则保持原有客户阶段估算
    dl_where = ["COALESCE(dl.deleted_at,'')=''"]
    dl_args = []
    if cutoff:
        dl_where.append("substr(COALESCE(NULLIF(dl.expected_close,''), dl.created_at, ''),1,10)>=?")
        dl_args.append(cutoff)
    if isolated:
        uid = int((user or {}).get("id") or 0)
        uname = str((user or {}).get("username") or "").strip().lower()
        dname = str((user or {}).get("name") or uname).strip().lower()
        dl_where.append("((dl.customer_id>0 AND " + sc_sql + ") OR (dl.owner_id=? OR LOWER(COALESCE(dl.owner,'')) IN (?, ?)))")
        dl_args += sc_args + [uid, uname, dname]
    deal_rows = [
        dict(r) for r in c.execute(
            "SELECT dl.id, dl.stage, dl.amount, dl.currency, dl.probability "
            "FROM deals dl LEFT JOIN customers cu ON cu.id=dl.customer_id WHERE " + " AND ".join(dl_where),
            dl_args,
        )
    ]

    funnel = []
    weighted_pipeline = 0.0
    if deal_rows:
        deal_buckets = {k: [] for k, _, _, _ in STAGE_INFO}
        for dr in deal_rows:
            stg = dr["stage"] if dr["stage"] in deal_buckets else ("lead" if dr["stage"] != "lost" else None)
            if stg:
                deal_buckets[stg].append(dr)
        max_cnt = max(1, *(len(deal_buckets[k]) for k, _, _, _ in STAGE_INFO))
        for k, lbl, weight, _ in STAGE_INFO:
            lst = deal_buckets[k]
            est_usd = round(sum(to_usd(x["amount"], x["currency"]) for x in lst), 2)
            if k != "won":
                weighted_pipeline += sum(
                    to_usd(x["amount"], x["currency"]) * (float(x.get("probability") if x.get("probability") is not None else int(weight * 100)) / 100.0)
                    for x in lst
                )
            funnel.append({
                "stage": k,
                "label": lbl,
                "count": len(lst),
                "pct_bar": round((len(lst) / max_cnt) * 100.0, 1),
                "weight_pct": int(weight * 100),
                "est_usd": est_usd,
            })
    else:
        quote_val_by_cust = {}
        for q in quotes:
            cid = q.get("customer_id")
            if cid:
                quote_val_by_cust[cid] = quote_val_by_cust.get(cid, 0.0) + to_usd(q["total_fx"], q["currency"], q["fx_rate"])

        stage_buckets = {k: [] for k, _, _, _ in STAGE_INFO}
        for cu in customers:
            stg = cu["stage"] if cu["stage"] in stage_buckets else "lead"
            stage_buckets[stg].append(cu)

        max_cnt = max(1, *(len(stage_buckets[k]) for k, _, _, _ in STAGE_INFO))
        for k, lbl, weight, fallback_val in STAGE_INFO:
            lst = stage_buckets[k]
            est_usd = round(sum(quote_val_by_cust.get(x["id"], fallback_val) for x in lst), 2)
            if k != "won":
                weighted_pipeline += est_usd * weight
            funnel.append({
                "stage": k,
                "label": lbl,
                "count": len(lst),
                "pct_bar": round((len(lst) / max_cnt) * 100.0, 1),
                "weight_pct": int(weight * 100),
                "est_usd": est_usd,
            })

    # 近 6 个月趋势
    months = _recent_months(6)
    tr_map = {m: {"month": m, "inquiries": 0, "quotes_usd": 0.0, "receipts_usd": 0.0} for m in months}
    for x in inqs:
        m = str(x.get("dt") or "")[:7]
        if m in tr_map:
            tr_map[m]["inquiries"] += 1
    for q in quotes:
        m = str(q.get("created_at") or "")[:7]
        if m in tr_map:
            tr_map[m]["quotes_usd"] = round(tr_map[m]["quotes_usd"] + to_usd(q["total_fx"], q["currency"], q["fx_rate"]), 2)
    for r in receipts:
        m = str(r.get("date") or "")[:7]
        if m in tr_map:
            tr_map[m]["receipts_usd"] = round(tr_map[m]["receipts_usd"] + to_usd(r["amount"], r["currency"]), 2)
    monthly_trend = [tr_map[m] for m in months]

    # Top 8 国家分布
    c_map = {}
    for cu in customers:
        co = cu["country"]
        c_map.setdefault(co, {"country": co, "customers": 0, "contracts_usd": 0.0})["customers"] += 1
    for pc in contracts:
        cu = cust_by_id.get(pc["customer_id"])
        co = cu["country"] if cu else "未标注"
        c_map.setdefault(co, {"country": co, "customers": 0, "contracts_usd": 0.0})["contracts_usd"] += to_usd(pc["val"], pc["currency"])
    countries = sorted(c_map.values(), key=lambda x: (x["contracts_usd"], x["customers"]), reverse=True)[:8]
    for co in countries:
        co["contracts_usd"] = round(co["contracts_usd"], 2)

    # 业务员业绩龙虎榜
    lb = {}
    def _slot(name: str) -> dict:
        key = name or "未分配"
        if key not in lb:
            lb[key] = {
                "owner": key, "customers": 0, "inquiries": 0, "quoted_inquiries": 0,
                "quotes_count": 0, "quotes_usd": 0.0, "margins": [],
                "contracts_usd": 0.0, "receipts_usd": 0.0,
            }
        return lb[key]

    user_disp = {}
    for ur in c.execute("SELECT username, COALESCE(NULLIF(name,''), username) AS name FROM users WHERE active=1"):
        user_disp[ur["username"].lower()] = ur["name"]

    for cu in customers:
        _slot(cu["owner"])["customers"] += 1
    for x in inqs:
        cu = cust_by_id.get(x["customer_id"])
        s = _slot(cu["owner"] if cu else "未分配")
        s["inquiries"] += 1
        if x["status"] in ("quoted", "closed"):
            s["quoted_inquiries"] += 1
    for q in quotes:
        raw_by = str(q.get("created_by") or "").strip().lower()
        name = user_disp.get(raw_by, raw_by or "管理员")
        s = _slot(name)
        s["quotes_count"] += 1
        s["quotes_usd"] += to_usd(q["total_fx"], q["currency"], q["fx_rate"])
        s["margins"].append(float(q.get("actual_margin") or q.get("target_margin") or 0) * 100.0)
    for pc in contracts:
        cu = cust_by_id.get(pc["customer_id"])
        _slot(cu["owner"] if cu else "未分配")["contracts_usd"] += to_usd(pc["val"], pc["currency"])
    for r in receipts:
        cu = cust_by_id.get(r["customer_id"])
        _slot(cu["owner"] if cu else "未分配")["receipts_usd"] += to_usd(r["amount"], r["currency"])

    leaderboard = []
    for s in lb.values():
        ms = s.pop("margins")
        s["quotes_usd"] = round(s["quotes_usd"], 2)
        s["contracts_usd"] = round(s["contracts_usd"], 2)
        s["receipts_usd"] = round(s["receipts_usd"], 2)
        s["avg_margin_pct"] = round(sum(ms) / len(ms), 1) if ms else 0.0
        s["conv_pct"] = round((s["quoted_inquiries"] / s["inquiries"]) * 100.0, 1) if s["inquiries"] > 0 else 0.0
        leaderboard.append(s)
    leaderboard.sort(key=lambda x: (x["contracts_usd"], x["quotes_usd"], x["customers"]), reverse=True)

    return {
        "ok": True,
        "period": period,
        "scoped": isolated,
        "kpis": {
            "inquiries_total": inq_total,
            "inquiries_quoted": inq_quoted,
            "inquiry_conv_pct": inq_conv_pct,
            "quotes_count": len(quotes),
            "quotes_usd": quotes_usd,
            "avg_margin_pct": avg_margin_pct,
            "contracts_count": len(contracts),
            "contracts_usd": contracts_usd,
            "receipts_usd": receipts_usd,
            "outstanding_usd": outstanding_usd,
            "collection_pct": collection_pct,
            "weighted_pipeline_usd": round(weighted_pipeline, 2),
            "samples_count": samples_cnt,
            "visits_count": visits_cnt,
            "pending_approvals": pending_apr,
        },
        "funnel": funnel,
        "funnel_source": "deals" if deal_rows else "customers",
        "monthly_trend": monthly_trend,
        "countries": countries,
        "leaderboard": leaderboard,
    }


def export_bi_xlsx(c, cfg: dict, user: dict | None, period: str = "all") -> bytes:
    d = bi_overview(c, cfg, user, period)
    k = d["kpis"]
    return xlsx.build_xlsx([
        {
            "name": "经营核心指标",
            "columns": [("统计维度", 28), ("数值", 22)],
            "rows": [
                ["统计周期", period],
                ["询盘总数", k["inquiries_total"]],
                ["已报价/成交询盘", k["inquiries_quoted"]],
                ["询盘转化率 (%)", k["inquiry_conv_pct"]],
                ["报价单数量", k["quotes_count"]],
                ["报价总额 (USD 折算)", k["quotes_usd"]],
                ["平均报价毛利率 (%)", k["avg_margin_pct"]],
                ["合同总额 (USD 折算)", k["contracts_usd"]],
                ["累计回款 (USD 折算)", k["receipts_usd"]],
                ["回款完成率 (%)", k["collection_pct"]],
                ["加权预测商机池 (USD)", k["weighted_pipeline_usd"]],
                ["寄样总次数", k["samples_count"]],
            ],
        },
        {
            "name": "业务员业绩龙虎榜",
            "columns": [
                ("业务员", 18), ("负责客户数", 12), ("询盘数", 10), ("转化率(%)", 12),
                ("报价单数", 10), ("报价总额(USD)", 16), ("平均毛利(%)", 12),
                ("合同额(USD)", 16), ("回款额(USD)", 16),
            ],
            "rows": [
                [
                    r["owner"], r["customers"], r["inquiries"], r["conv_pct"],
                    r["quotes_count"], r["quotes_usd"], r["avg_margin_pct"],
                    r["contracts_usd"], r["receipts_usd"],
                ]
                for r in d["leaderboard"]
            ],
        },
        {
            "name": "近6月趋势与漏斗",
            "columns": [("月份", 14), ("新增询盘", 12), ("报价额(USD)", 16), ("回款额(USD)", 16)],
            "rows": [
                [m["month"], m["inquiries"], m["quotes_usd"], m["receipts_usd"]]
                for m in d["monthly_trend"]
            ],
        },
    ])


# ---------------- 4. 客户拜访与回访记录 ----------------
def _next_visit_no(c) -> str:
    yr = datetime.now().strftime("%Y")
    cnt = c.execute("SELECT COUNT(*) FROM customer_visits WHERE visit_no LIKE ?", (f"VST-{yr}-%",)).fetchone()[0]
    return "VST-%s-%03d" % (yr, cnt + 1)


def list_visits(c, cfg: dict, user: dict | None, customer_id: int = 0,
                visit_type: str = "", outcome: str = "", q: str = "",
                upcoming_only: bool = False) -> dict:
    ensure(c)
    isolated = sea.isolation_active(cfg, user)
    sc_sql, sc_args = sea.customer_scope_sql(cfg, user, "cu")
    base_where = ["COALESCE(v.deleted_at,'')=''"]
    base_args = []
    if isolated:
        uid = int((user or {}).get("id") or 0)
        uname = str((user or {}).get("username") or "").strip().lower()
        dname = str((user or {}).get("name") or uname).strip().lower()
        base_where.append(
            "((v.customer_id>0 AND " + sc_sql + ") OR (COALESCE(v.customer_id,0)=0 AND (v.owner_id=? OR LOWER(COALESCE(v.owner,'')) IN (?, ?))))"
        )
        base_args += sc_args + [uid, uname, dname]
    if int(customer_id or 0) > 0:
        base_where.append("v.customer_id=?")
        base_args.append(int(customer_id))
    kw = "%" + (q or "").strip() + "%"
    if kw.strip("%"):
        base_where.append(
            "(v.visit_no LIKE ? OR v.customer_name LIKE ? OR v.contact_person LIKE ? "
            "OR v.location LIKE ? OR v.participants LIKE ? OR v.summary LIKE ? OR v.next_plan LIKE ?)"
        )
        base_args += [kw] * 7

    all_rows = [
        dict(r) for r in c.execute(
            "SELECT v.*, COALESCE(NULLIF(cu.country,''),'') AS country "
            "FROM customer_visits v LEFT JOIN customers cu ON cu.id=v.customer_id "
            "WHERE " + " AND ".join(base_where) + " ORDER BY COALESCE(NULLIF(v.visit_date,''), substr(v.created_at,1,10)) DESC, v.id DESC LIMIT 300",
            base_args,
        )
    ]

    today_str = datetime.now().strftime("%Y-%m-%d")
    month_prefix = today_str[:7]
    kpis = {
        "total": len(all_rows),
        "month_count": sum(1 for r in all_rows if str(r.get("visit_date") or r.get("created_at") or "").startswith(month_prefix)),
        "positive_count": sum(1 for r in all_rows if r.get("outcome") in ("positive", "quoted", "sample")),
        "upcoming_count": sum(1 for r in all_rows if (r.get("next_date") or "") >= today_str),
    }

    items = []
    for r in all_rows:
        if visit_type and visit_type != "all":
            if visit_type == "onsite_all":
                if r.get("visit_type") not in ("onsite", "factory"):
                    continue
            elif visit_type == "remote_all":
                if r.get("visit_type") not in ("video", "phone"):
                    continue
            elif r.get("visit_type") != visit_type:
                continue
        if outcome and outcome != "all" and r.get("outcome") != outcome:
            continue
        if upcoming_only and not ((r.get("next_date") or "") >= today_str):
            continue
        r["type_label"] = VISIT_TYPES.get(r.get("visit_type") or "onsite", r.get("visit_type") or "")
        r["outcome_label"] = VISIT_OUTCOMES.get(r.get("outcome") or "positive", r.get("outcome") or "")
        items.append(r)

    c_where = ["COALESCE(cu.deleted_at,'')=''", "COALESCE(cu.merged_into,0)=0"]
    c_args = []
    if sc_sql:
        c_where.append(sc_sql)
        c_args += sc_args
    customers = [
        dict(r) for r in c.execute(
            "SELECT cu.id, cu.company_name, cu.contact_person, cu.country, cu.stage FROM customers cu WHERE " +
            " AND ".join(c_where) + " ORDER BY cu.last_inquiry_at DESC, cu.id DESC LIMIT 200",
            c_args,
        )
    ]
    return {
        "ok": True,
        "items": items,
        "kpis": kpis,
        "types": VISIT_TYPES,
        "outcomes": VISIT_OUTCOMES,
        "customers": customers,
    }


def save_visit(c, cfg: dict, user: dict | None, p: dict) -> dict:
    ensure(c)
    vid = int(p.get("id") or 0)
    cid = int(p.get("customer_id") or 0)
    cname = str(p.get("customer_name") or "").strip()
    summary = str(p.get("summary") or "").strip()
    if not summary and not cname:
        return {"ok": False, "message": "请至少选择客户并填写拜访纪要"}

    if cid > 0 and not sea.can_access_customer(c, cfg, user, cid):
        return {"ok": False, "forbidden": True, "message": "无权为其他业务员私海客户登记拜访"}

    contact = str(p.get("contact_person") or "").strip()
    importance = "B"
    if cid > 0:
        crow = c.execute("SELECT company_name, contact_person, importance FROM customers WHERE id=?", (cid,)).fetchone()
        if crow:
            cname = cname or crow["company_name"]
            contact = contact or crow["contact_person"]
            importance = crow["importance"] or "B"
    if not cname:
        cname = "未建档客户"

    vtype = p.get("visit_type") if p.get("visit_type") in VISIT_TYPES else "onsite"
    outcome = p.get("outcome") if p.get("outcome") in VISIT_OUTCOMES else "positive"
    now = now_str()
    vdate = str(p.get("visit_date") or "").strip() or now[:10]
    loc = str(p.get("location") or "").strip()
    parts = str(p.get("participants") or "").strip()
    next_plan = str(p.get("next_plan") or "").strip()
    next_date = str(p.get("next_date") or "").strip()
    u = user or {"id": 0, "username": "管理员", "name": "管理员"}
    uid = int(u.get("id") or 0)
    uname = _actor_name(u)

    if vid:
        old = c.execute("SELECT visit_no, owner_id, owner FROM customer_visits WHERE id=? AND COALESCE(deleted_at,'')=''", (vid,)).fetchone()
        if not old:
            return {"ok": False, "message": "未找到拜访记录"}
        if sea.isolation_active(cfg, user):
            un = str((user or {}).get("username") or "").strip().lower()
            dn = str((user or {}).get("name") or un).strip().lower()
            if int(old["owner_id"] or 0) != uid and str(old["owner"] or "").strip().lower() not in (un, dn):
                return {"ok": False, "forbidden": True, "message": "只能修改本人登记的拜访记录"}
        c.execute(
            "UPDATE customer_visits SET customer_id=?, customer_name=?, contact_person=?, visit_type=?, "
            "visit_date=?, location=?, participants=?, summary=?, outcome=?, next_plan=?, next_date=?, updated_at=? WHERE id=?",
            (cid, cname, contact, vtype, vdate, loc, parts, summary, outcome, next_plan, next_date, now, vid),
        )
        vno = old["visit_no"]
        msg = "拜访记录 %s 已更新" % vno
    else:
        vno = _next_visit_no(c)
        vid = c.execute(
            "INSERT INTO customer_visits(visit_no,customer_id,customer_name,contact_person,visit_type,"
            "visit_date,location,participants,summary,outcome,next_plan,next_date,owner_id,owner,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (vno, cid, cname, contact, vtype, vdate, loc, parts, summary, outcome, next_plan, next_date, uid, uname, now, now),
        ).lastrowid
        msg = "已登记拜访 %s" % vno

    if cid > 0:
        t_lbl = VISIT_TYPES[vtype]
        o_lbl = VISIT_OUTCOMES[outcome]
        act_sum = "[%s] %s" % (o_lbl, summary or next_plan or cname)
        entity.add_activity(c, cid, "visit", "customer_visits", vid, "客户拜访 · " + t_lbl, act_sum[:180], uname)
        if next_plan:
            c.execute("UPDATE customers SET next_action=? WHERE id=?", (next_plan[:200], cid))
        if next_date:
            c.execute("UPDATE customers SET next_action_at=? WHERE id=?", (next_date, cid))
        if outcome == "sample":
            c.execute("UPDATE customers SET stage='sample' WHERE id=? AND COALESCE(stage,'lead') IN ('lead','contacted','quoted')", (cid,))
        else:
            c.execute("UPDATE customers SET stage='contacted' WHERE id=? AND COALESCE(stage,'lead')='lead'", (cid,))
        if p.get("create_todo") and next_plan:
            c.execute(
                "INSERT INTO todos(title,kind,priority,status,due_date,summary,detail,customer_id,importance,auto,batch_date,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                ("回访：" + cname[:40] + " · " + next_plan[:60], "follow_up", "high", "open",
                 next_date or now[:10], summary[:120], next_plan, cid, importance, 0, now[:10], now),
            )
    return {"ok": True, "id": vid, "visit_no": vno, "message": msg}


def delete_visit(c, cfg: dict, user: dict | None, vid: int) -> dict:
    ensure(c)
    row = c.execute("SELECT id, owner_id, owner FROM customer_visits WHERE id=? AND COALESCE(deleted_at,'')=''", (int(vid),)).fetchone()
    if not row:
        return {"ok": False, "message": "未找到拜访记录"}
    if sea.isolation_active(cfg, user):
        uid = int((user or {}).get("id") or 0)
        un = str((user or {}).get("username") or "").strip().lower()
        dn = str((user or {}).get("name") or un).strip().lower()
        if int(row["owner_id"] or 0) != uid and str(row["owner"] or "").strip().lower() not in (un, dn):
            return {"ok": False, "forbidden": True, "message": "无权删除他人拜访记录"}
    c.execute("UPDATE customer_visits SET deleted_at=? WHERE id=?", (now_str(), int(vid)))
    return {"ok": True, "message": "拜访记录已移入回收站"}


def restore_visit(c, vid: int) -> dict:
    ensure(c)
    c.execute("UPDATE customer_visits SET deleted_at='' WHERE id=?", (int(vid),))
    return {"ok": True, "message": "已恢复拜访记录"}


def export_visits_xlsx(c, cfg: dict, user: dict | None) -> bytes:
    data = list_visits(c, cfg, user, 0, "all", "all", "")
    return xlsx.build_xlsx([{
        "name": "客户拜访与回访台账",
        "columns": [
            ("拜访单号", 16), ("拜访日期", 12), ("拜访方式", 12), ("客户公司", 28),
            ("国家", 12), ("联系人", 14), ("地点 / 场馆", 22), ("参会人员", 20),
            ("意向结论", 12), ("拜访纪要", 40), ("下一步计划", 30), ("计划回访日", 12), ("跟进人", 14),
        ],
        "rows": [
            [
                r["visit_no"], r["visit_date"], r["type_label"], r["customer_name"],
                r.get("country", ""), r["contact_person"], r["location"], r["participants"],
                r["outcome_label"], r["summary"], r["next_plan"], r["next_date"], r["owner"],
            ]
            for r in data["items"]
        ],
    }])


# ---------------- 5. 商机管道（Deals / Opportunities） ----------------
def _next_deal_no(c) -> str:
    yr = datetime.now().strftime("%Y")
    n = c.execute("SELECT COUNT(*) FROM deals WHERE deal_no LIKE ?", (f"DL-{yr}-%",)).fetchone()[0] + 1
    while c.execute("SELECT 1 FROM deals WHERE deal_no=?", ("DL-%s-%03d" % (yr, n),)).fetchone():
        n += 1
    return "DL-%s-%03d" % (yr, n)


def _deal_can_access(c, cfg: dict, user: dict | None, row: dict) -> bool:
    if not sea.isolation_active(cfg, user):
        return True
    cid = int(row.get("customer_id") or 0)
    if cid > 0 and sea.can_access_customer(c, cfg, user, cid):
        return True
    uid = int((user or {}).get("id") or 0)
    un = str((user or {}).get("username") or "").strip().lower()
    dn = str((user or {}).get("name") or un).strip().lower()
    return int(row.get("owner_id") or 0) == uid or str(row.get("owner") or "").strip().lower() in (un, dn)


def list_deals(c, cfg: dict, user: dict | None, customer_id: int = 0,
               stage: str = "all", owner: str = "", closing: str = "all", q: str = "") -> dict:
    ensure(c)
    isolated = sea.isolation_active(cfg, user)
    sc_sql, sc_args = sea.customer_scope_sql(cfg, user, "cu")
    base_where = ["COALESCE(dl.deleted_at,'')=''"]
    base_args = []
    if isolated:
        uid = int((user or {}).get("id") or 0)
        uname = str((user or {}).get("username") or "").strip().lower()
        dname = str((user or {}).get("name") or uname).strip().lower()
        base_where.append(
            "((dl.customer_id>0 AND " + sc_sql + ") OR (dl.owner_id=? OR LOWER(COALESCE(dl.owner,'')) IN (?, ?)))"
        )
        base_args += sc_args + [uid, uname, dname]
    if int(customer_id or 0) > 0:
        base_where.append("dl.customer_id=?")
        base_args.append(int(customer_id))

    all_rows = [
        dict(r) for r in c.execute(
            "SELECT dl.*, COALESCE(NULLIF(dl.country,''), COALESCE(cu.country,'')) AS resolved_country, "
            "COALESCE(NULLIF(dl.customer_name,''), COALESCE(cu.company_name,'')) AS resolved_customer, "
            "COALESCE(cu.importance,'B') AS customer_importance, "
            "COALESCE(pc.contract_no,'') AS contract_no "
            "FROM deals dl "
            "LEFT JOIN customers cu ON cu.id=dl.customer_id "
            "LEFT JOIN pay_contracts pc ON pc.id=dl.contract_id AND COALESCE(pc.deleted_at,'')='' "
            "WHERE " + " AND ".join(base_where) + " ORDER BY dl.updated_at DESC, dl.id DESC LIMIT 500",
            base_args,
        )
    ]

    today_str = datetime.now().strftime("%Y-%m-%d")
    month_prefix = today_str[:7]
    open_stages = {"lead", "contacted", "quoted", "sample", "contract"}

    enriched = []
    owners_set = set()
    for r in all_rows:
        stg = r.get("stage") if r.get("stage") in DEAL_STAGE_MAP else "lead"
        lbl, def_prob, col = DEAL_STAGE_MAP[stg]
        prob = int(r["probability"] if r.get("probability") is not None else def_prob)
        prob = max(0, min(100, prob))
        amt = float(r.get("amount") or 0)
        cur = (r.get("currency") or "USD").strip().upper() or "USD"
        amt_usd = round(to_usd(amt, cur), 2)
        wt_usd = round(amt_usd * (prob / 100.0), 2)
        exp_close = (r.get("expected_close") or "").strip()
        ns_date = (r.get("next_step_date") or "").strip()
        is_open = stg in open_stages
        is_overdue = bool(is_open and ((exp_close and exp_close < today_str) or (ns_date and ns_date < today_str)))
        r["stage"] = stg
        r["stage_label"] = lbl
        r["stage_color"] = col
        r["probability"] = prob
        r["currency"] = cur
        r["amount"] = amt
        r["amount_usd"] = amt_usd
        r["weighted_usd"] = wt_usd
        r["customer_name"] = r.pop("resolved_customer") or r.get("customer_name") or ""
        r["country"] = r.pop("resolved_country") or r.get("country") or ""
        r["overdue"] = is_overdue
        if r.get("owner"):
            owners_set.add(r["owner"])
        enriched.append(r)

    open_rows = [r for r in enriched if r["stage"] in open_stages]
    won_rows = [r for r in enriched if r["stage"] == "won"]
    lost_rows = [r for r in enriched if r["stage"] == "lost"]
    closing_month = [r for r in open_rows if (r.get("expected_close") or "").startswith(month_prefix)]
    closed_total = len(won_rows) + len(lost_rows)
    kpis = {
        "total_count": len(enriched),
        "open_count": len(open_rows),
        "open_amount_usd": round(sum(r["amount_usd"] for r in open_rows), 2),
        "weighted_usd": round(sum(r["weighted_usd"] for r in open_rows), 2),
        "closing_month_count": len(closing_month),
        "closing_month_usd": round(sum(r["amount_usd"] for r in closing_month), 2),
        "won_count": len(won_rows),
        "won_amount_usd": round(sum(r["amount_usd"] for r in won_rows), 2),
        "lost_count": len(lost_rows),
        "win_rate_pct": round((len(won_rows) / closed_total) * 100.0, 1) if closed_total > 0 else 0.0,
        "overdue_count": sum(1 for r in open_rows if r["overdue"]),
    }

    kw = (q or "").strip().lower()
    items = []
    for r in enriched:
        if stage and stage not in ("all", ""):
            if stage == "active":
                if r["stage"] not in open_stages:
                    continue
            elif r["stage"] != stage:
                continue
        if owner and owner != "all" and (r.get("owner") or "") != owner:
            continue
        if closing == "month":
            if not (r.get("expected_close") or "").startswith(month_prefix):
                continue
        elif closing == "overdue":
            if not r["overdue"]:
                continue
        if kw:
            hay = " ".join([
                str(r.get("deal_no") or ""), str(r.get("title") or ""),
                str(r.get("customer_name") or ""), str(r.get("country") or ""),
                str(r.get("product_summary") or ""), str(r.get("quotation_no") or ""),
                str(r.get("next_step") or ""),
            ]).lower()
            if kw not in hay:
                continue
        items.append(r)

    stage_buckets = {k: [] for k, _, _, _ in DEAL_STAGES}
    for r in items:
        stage_buckets[r["stage"]].append(r)
    stages = []
    for k, lbl, def_prob, col in DEAL_STAGES:
        lst = stage_buckets[k]
        stages.append({
            "key": k,
            "label": lbl,
            "default_prob": def_prob,
            "color": col,
            "count": len(lst),
            "amount_usd": round(sum(x["amount_usd"] for x in lst), 2),
            "weighted_usd": round(sum(x["weighted_usd"] for x in lst), 2),
            "items": lst,
        })

    c_where = ["COALESCE(cu.deleted_at,'')=''", "COALESCE(cu.merged_into,0)=0"]
    c_args = []
    if sc_sql:
        c_where.append(sc_sql)
        c_args += sc_args
    customers = [
        dict(r) for r in c.execute(
            "SELECT cu.id, cu.company_name, cu.contact_person, cu.country, cu.stage, cu.importance "
            "FROM customers cu WHERE " + " AND ".join(c_where) + " ORDER BY cu.last_inquiry_at DESC, cu.id DESC LIMIT 200",
            c_args,
        )
    ]

    q_where = ["COALESCE(deleted_at,'')=''"]
    q_args = []
    if isolated:
        uname = str((user or {}).get("username") or "").strip().lower()
        q_where.append("LOWER(COALESCE(created_by,''))=?")
        q_args.append(uname)
    quotations = [
        dict(r) for r in c.execute(
            "SELECT id, quote_no, customer_id, currency, total_fx, created_at FROM quotations WHERE " +
            " AND ".join(q_where) + " ORDER BY id DESC LIMIT 120",
            q_args,
        )
    ]

    return {
        "ok": True,
        "items": items,
        "kpis": kpis,
        "stages": stages,
        "stages_meta": [{"key": k, "label": lbl, "default_prob": dp, "color": col} for k, lbl, dp, col in DEAL_STAGES],
        "customers": customers,
        "quotations": quotations,
        "owners": sorted(owners_set),
    }


def save_deal(c, cfg: dict, user: dict | None, p: dict) -> dict:
    ensure(c)
    did = int(p.get("id") or 0)
    title = str(p.get("title") or "").strip()
    if not title:
        return {"ok": False, "message": "请填写商机名称（例如：75mm 岩棉夹芯板二期采购）"}

    cid = int(p.get("customer_id") or 0)
    if cid > 0 and not sea.can_access_customer(c, cfg, user, cid):
        return {"ok": False, "forbidden": True, "message": "无权为其他业务员私海客户创建商机"}

    cname = str(p.get("customer_name") or "").strip()
    contact = str(p.get("contact_person") or "").strip()
    country = str(p.get("country") or "").strip()
    if cid > 0:
        crow = c.execute("SELECT company_name, contact_person, country FROM customers WHERE id=?", (cid,)).fetchone()
        if crow:
            cname = cname or crow["company_name"]
            contact = contact or crow["contact_person"]
            country = country or crow["country"]

    stg = str(p.get("stage") or "lead").strip()
    if stg not in DEAL_STAGE_MAP:
        stg = "lead"
    _, def_prob, _ = DEAL_STAGE_MAP[stg]
    raw_prob = p.get("probability")
    try:
        prob = int(def_prob if raw_prob in (None, "") else float(raw_prob))
    except (TypeError, ValueError):
        prob = def_prob
    prob = max(0, min(100, prob))

    try:
        amount = max(0.0, float(p.get("amount") or 0))
    except (TypeError, ValueError):
        amount = 0.0
    cur = str(p.get("currency") or "USD").strip().upper() or "USD"

    qid = int(p.get("quotation_id") or 0)
    qno = str(p.get("quotation_no") or "").strip()
    if qid > 0:
        qrow = c.execute("SELECT quote_no, total_fx, currency FROM quotations WHERE id=? AND COALESCE(deleted_at,'')=''", (qid,)).fetchone()
        if qrow:
            qno = qno or qrow["quote_no"]
            if amount <= 0 and float(qrow["total_fx"] or 0) > 0:
                amount = float(qrow["total_fx"])
                cur = (qrow["currency"] or cur).strip().upper()

    exp_close = str(p.get("expected_close") or "").strip()[:10]
    prod_sum = str(p.get("product_summary") or "").strip()[:300]
    next_step = str(p.get("next_step") or "").strip()[:200]
    next_date = str(p.get("next_step_date") or "").strip()[:10]
    lost_reason = str(p.get("lost_reason") or "").strip()[:300]
    notes = str(p.get("notes") or "").strip()[:2000]

    u = user or {"id": 0, "username": "管理员", "name": "管理员"}
    uid = int(u.get("id") or 0)
    uname = _actor_name(u)
    now = now_str()

    if did:
        old = c.execute("SELECT * FROM deals WHERE id=? AND COALESCE(deleted_at,'')=''", (did,)).fetchone()
        if not old:
            return {"ok": False, "message": "未找到该商机"}
        if not _deal_can_access(c, cfg, user, dict(old)):
            return {"ok": False, "forbidden": True, "message": "只能修改自己负责的商机"}
        c.execute(
            "UPDATE deals SET title=?, customer_id=?, customer_name=?, contact_person=?, country=?, "
            "stage=?, amount=?, currency=?, probability=?, expected_close=?, product_summary=?, "
            "quotation_id=?, quotation_no=?, next_step=?, next_step_date=?, lost_reason=?, notes=?, updated_at=? "
            "WHERE id=?",
            (title, cid, cname, contact, country, stg, amount, cur, prob, exp_close, prod_sum,
             qid, qno, next_step, next_date, lost_reason, notes, now, did),
        )
        dno = old["deal_no"]
        msg = "商机 %s 已更新" % dno
    else:
        dno = _next_deal_no(c)
        did = c.execute(
            "INSERT INTO deals(deal_no,title,customer_id,customer_name,contact_person,country,"
            "stage,amount,currency,probability,expected_close,product_summary,quotation_id,quotation_no,"
            "next_step,next_step_date,lost_reason,notes,owner_id,owner,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (dno, title, cid, cname, contact, country, stg, amount, cur, prob, exp_close, prod_sum,
             qid, qno, next_step, next_date, lost_reason, notes, uid, uname, now, now),
        ).lastrowid
        msg = "已创建商机 %s" % dno
        if cid > 0:
            entity.add_activity(
                c, cid, "deal", "deals", did,
                "新建商机 · " + dno,
                "%s (%s %s)" % (title[:80], cur, format(amount, ",.0f")),
                uname,
            )

    return {"ok": True, "id": did, "deal_no": dno, "message": msg}


def move_deal_stage(c, cfg: dict, user: dict | None, did: int, new_stage: str,
                    lost_reason: str = "", probability=None) -> dict:
    ensure(c)
    if new_stage not in DEAL_STAGE_MAP:
        return {"ok": False, "message": "无效的商机阶段"}
    old = c.execute("SELECT * FROM deals WHERE id=? AND COALESCE(deleted_at,'')=''", (int(did),)).fetchone()
    if not old:
        return {"ok": False, "message": "未找到该商机"}
    old_d = dict(old)
    if not _deal_can_access(c, cfg, user, old_d):
        return {"ok": False, "forbidden": True, "message": "无权调整他人商机阶段"}

    lbl, def_prob, _ = DEAL_STAGE_MAP[new_stage]
    prob = def_prob if probability in (None, "") else max(0, min(100, int(float(probability))))
    lr = (lost_reason or old_d.get("lost_reason") or "").strip()[:300] if new_stage == "lost" else old_d.get("lost_reason", "")
    c.execute(
        "UPDATE deals SET stage=?, probability=?, lost_reason=?, updated_at=? WHERE id=?",
        (new_stage, prob, lr, now_str(), int(did)),
    )
    if int(old_d.get("customer_id") or 0) > 0:
        entity.add_activity(
            c, int(old_d["customer_id"]), "deal", "deals", int(did),
            "商机推进 · " + lbl,
            "%s 阶段变更为【%s】（赢率 %d%%）" % (old_d["title"][:60], lbl, prob),
            _actor_name(user),
        )
    return {"ok": True, "id": int(did), "stage": new_stage, "stage_label": lbl, "probability": prob, "message": "商机已推进至「%s」" % lbl}


def convert_deal_to_contract(c, cfg: dict, user: dict | None, did: int) -> dict:
    ensure(c)
    import payment
    row = c.execute("SELECT * FROM deals WHERE id=? AND COALESCE(deleted_at,'')=''", (int(did),)).fetchone()
    if not row:
        return {"ok": False, "message": "未找到该商机"}
    d = dict(row)
    if not _deal_can_access(c, cfg, user, d):
        return {"ok": False, "forbidden": True, "message": "无权将他人商机转为合同"}

    existing_cid = int(d.get("contract_id") or 0)
    if existing_cid > 0:
        pc = c.execute("SELECT id, contract_no FROM pay_contracts WHERE id=? AND COALESCE(deleted_at,'')=''", (existing_cid,)).fetchone()
        if pc:
            return {"ok": True, "already": True, "contract_id": pc["id"], "contract_no": pc["contract_no"],
                    "message": "该商机已关联正式合同 " + (pc["contract_no"] or "")}

    base_no = "CON-" + str(d["deal_no"] or ("D" + str(did))).replace("DL-", "")
    cno = base_no
    suffix = 2
    while c.execute("SELECT 1 FROM pay_contracts WHERE contract_no=?", (cno,)).fetchone():
        cno = "%s-%d" % (base_no, suffix)
        suffix += 1

    res = payment.save_contract(c, {
        "customer_id": int(d.get("customer_id") or 0) or None,
        "contract_no": cno,
        "title": d["title"],
        "currency": d.get("currency") or "USD",
        "original_value": float(d.get("amount") or 0),
        "supplemental_value": 0,
        "advance_pct": 0.30,
        "bl_pct": 0.70,
        "retention_pct": 0.0,
        "remark": "由商机 %s 赢单自动转化" % d["deal_no"],
    })
    if not res.get("ok"):
        return res
    new_cid = int(res["id"])
    c.execute("UPDATE deals SET contract_id=?, stage='won', probability=100, updated_at=? WHERE id=?",
              (new_cid, now_str(), int(did)))
    cust_id = int(d.get("customer_id") or 0)
    if cust_id > 0:
        c.execute("UPDATE customers SET stage='won' WHERE id=?", (cust_id,))
        entity.add_activity(
            c, cust_id, "deal", "pay_contracts", new_cid,
            "赢单转合同 · " + cno,
            "商机 %s 已赢单并生成正式合同 %s" % (d["deal_no"], cno),
            _actor_name(user),
        )
    return {"ok": True, "contract_id": new_cid, "contract_no": cno, "message": "已转为正式合同 " + cno}


def seed_deals_from_crm(c, cfg: dict, user: dict | None) -> dict:
    ensure(c)
    sc_sql, sc_args = sea.customer_scope_sql(cfg, user, "cu")
    c_where = ["COALESCE(cu.deleted_at,'')=''", "COALESCE(cu.merged_into,0)=0"]
    c_args = []
    if sc_sql:
        c_where.append(sc_sql)
        c_args += sc_args
    custs = [
        dict(r) for r in c.execute(
            "SELECT cu.id, cu.company_name, cu.contact_person, cu.country, COALESCE(NULLIF(cu.stage,''),'lead') AS stage, "
            "cu.next_action, cu.next_action_at, cu.owner_id, cu.owner "
            "FROM customers cu WHERE " + " AND ".join(c_where) + " ORDER BY cu.last_inquiry_at DESC, cu.id DESC LIMIT 20",
            c_args,
        )
    ]
    stage_amt_default = {"lead": 12000.0, "contacted": 18000.0, "quoted": 28000.0, "sample": 35000.0, "contract": 52000.0, "won": 65000.0}
    default_close = (datetime.now() + timedelta(days=25)).strftime("%Y-%m-%d")
    u = user or {"id": 0, "username": "管理员", "name": "管理员"}
    created = 0
    for cu in custs:
        if created >= 15:
            break
        has = c.execute("SELECT 1 FROM deals WHERE customer_id=? AND COALESCE(deleted_at,'')=''", (cu["id"],)).fetchone()
        if has:
            continue
        qrow = c.execute(
            "SELECT id, quote_no, currency, total_fx FROM quotations WHERE customer_id=? AND COALESCE(deleted_at,'')='' ORDER BY id DESC LIMIT 1",
            (cu["id"],),
        ).fetchone()
        stg = cu["stage"] if cu["stage"] in DEAL_STAGE_MAP else "lead"
        _, def_prob, _ = DEAL_STAGE_MAP[stg]
        amt = float(qrow["total_fx"]) if (qrow and float(qrow["total_fx"] or 0) > 0) else stage_amt_default.get(stg, 18000.0)
        cur = (qrow["currency"] if qrow else "USD") or "USD"
        dno = _next_deal_no(c)
        c.execute(
            "INSERT INTO deals(deal_no,title,customer_id,customer_name,contact_person,country,"
            "stage,amount,currency,probability,expected_close,product_summary,quotation_id,quotation_no,"
            "next_step,next_step_date,owner_id,owner,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (dno, (cu["company_name"][:36] + " · 围护板材采购商机"), cu["id"], cu["company_name"],
             cu.get("contact_person") or "", cu.get("country") or "", stg, amt, cur, def_prob, default_close,
             "由客户现有跟进/报价同步生成的初始商机", (qrow["id"] if qrow else 0), (qrow["quote_no"] if qrow else ""),
             cu.get("next_action") or "", cu.get("next_action_at") or "",
             int(cu.get("owner_id") or u.get("id") or 0), cu.get("owner") or _actor_name(u), now_str(), now_str()),
        )
        created += 1
    return {"ok": True, "created": created, "message": ("已从现有客户同步生成 %d 笔商机" % created) if created else "现有活跃客户均已建有商机"}


def delete_deal(c, cfg: dict, user: dict | None, did: int) -> dict:
    ensure(c)
    row = c.execute("SELECT id, customer_id, owner_id, owner FROM deals WHERE id=? AND COALESCE(deleted_at,'')=''", (int(did),)).fetchone()
    if not row:
        return {"ok": False, "message": "未找到该商机"}
    if not _deal_can_access(c, cfg, user, dict(row)):
        return {"ok": False, "forbidden": True, "message": "无权删除他人商机"}
    c.execute("UPDATE deals SET deleted_at=? WHERE id=?", (now_str(), int(did)))
    return {"ok": True, "message": "商机已移入回收站"}


def restore_deal(c, did: int) -> dict:
    ensure(c)
    c.execute("UPDATE deals SET deleted_at='' WHERE id=?", (int(did),))
    return {"ok": True, "message": "已恢复商机记录"}


def export_deals_xlsx(c, cfg: dict, user: dict | None) -> bytes:
    data = list_deals(c, cfg, user, 0, "all", "", "all", "")
    return xlsx.build_xlsx([{
        "name": "商机管道台账",
        "columns": [
            ("商机编号", 16), ("商机名称", 32), ("客户公司", 28), ("国家", 12),
            ("联系人", 14), ("阶段", 14), ("币种", 8), ("预估金额", 14),
            ("折算USD", 14), ("赢率%", 10), ("加权预测USD", 14),
            ("预计签单日", 12), ("关联报价单", 16), ("负责人", 14),
        ],
        "rows": [
            [
                r["deal_no"], r["title"], r["customer_name"], r.get("country", ""),
                r.get("contact_person", ""), r["stage_label"], r["currency"], r["amount"],
                r["amount_usd"], r["probability"], r["weighted_usd"],
                r.get("expected_close", ""), r.get("quotation_no", ""), r.get("owner", ""),
            ]
            for r in data["items"]
        ],
    }])

