# -*- coding: utf-8 -*-
"""操作链路补全（v5.1）：直接新建合同、合同所处步骤与下一步、删除/合并项目、删除项目文档、找重复合同。"""
from __future__ import annotations

import json
import re

from pathlib import Path

import payment
from datetime import datetime

from core import now_str

STEPS = [("contract", "建合同"), ("plan", "排付款"), ("ship", "出运"), ("collect", "收款"), ("settled", "结清")]
SHIPPED = ("shipped", "arrived", "delivered")


def _rows(c, sql, args=()):
    return [dict(r) for r in c.execute(sql, args).fetchall()]


# ---------------- 合同：新建 ----------------
def new_contract(c, p: dict) -> dict:
    title = str(p.get("title") or "").strip()
    no = str(p.get("contract_no") or "").strip()
    cust = int(p.get("customer_id") or 0)
    if not cust or not c.execute("SELECT 1 FROM customers WHERE id=?", (cust,)).fetchone():
        return {"ok": False, "message": "请选择客户"}
    if not title:
        return {"ok": False, "message": "请填写合同标题，例如：保温杯 5000 只"}
    try:
        total = float(str(p.get("original_value") or 0).replace(",", ""))
    except ValueError:
        return {"ok": False, "message": "合同金额应该是数字"}
    if total <= 0:
        return {"ok": False, "message": "请填写合同金额"}
    try:
        adv, bl, ret = (float(p.get(k) or 0) for k in ("advance_pct", "bl_pct", "retention_pct"))
    except ValueError:
        return {"ok": False, "message": "付款比例应该是数字"}
    if min(adv, bl, ret) < 0 or abs(adv + bl + ret - 100) > 0.01:
        return {"ok": False, "message": "三段付款比例加起来应该是 100%%，现在是 %g%%" % (adv + bl + ret)}
    if no and not p.get("allow_duplicate"):
        dup = c.execute("SELECT id, title FROM pay_contracts WHERE contract_no=? AND COALESCE(deleted_at,'')=''",
                        (no,)).fetchone()
        if dup:
            return {"ok": False, "duplicate": True, "duplicate_id": dup["id"],
                    "message": "合同号 %s 已经存在（%s）。是同一份的话直接打开它，不用再建" % (no, dup["title"] or "")}
    cur = str(p.get("currency") or "USD").strip().upper()[:6] or "USD"
    r = payment.save_contract(c, {
        "customer_id": cust, "contract_no": no[:60], "title": title[:120], "currency": cur,
        "original_value": total, "advance_pct": adv / 100.0, "bl_pct": bl / 100.0, "retention_pct": ret / 100.0,
        "retention_days": int(float(p.get("retention_days") or 0)), "remark": str(p.get("remark") or "")[:300]})
    if r.get("ok"):
        try:
            from entity import add_activity
            add_activity(c, cust, "contract", "pay_contracts", r["id"], "新建合同 %s" % (no or title),
                         "%s %s" % (cur, format(total, ",.2f")), actor="user")
        except Exception:
            pass
    return r


# ---------------- 合同：走到哪一步、下一步做什么 ----------------
def flow(c, cid: int) -> dict:
    d = payment.detail(c, cid)
    if not d.get("ok", True) or not d.get("contract"):
        return {"ok": False, "message": "没有找到这份合同"}
    ct, s = d["contract"], d["summary"]
    total, got, out = s["contract_total"] or 0, s["received_total"] or 0, s["outstanding"] or 0
    ship = (ct.get("ship_status") or "") if isinstance(ct, dict) else (ct["ship_status"] or "")
    has_plan = bool(d["batches"]) or any((ct.get(k) or 0) > 0 for k in ("advance_pct", "bl_pct", "retention_pct"))
    shipped = ship in SHIPPED or any((b.get("bl_date") or "") for b in d["batches"])
    done = {"contract": True, "plan": has_plan, "ship": shipped, "collect": got > 0,
            "settled": total > 0 and out <= 0.005}
    overdue = [x for x in s.get("open_items") or [] if (x.get("date") or "9999") < now_str()[:10]]
    cur = s["currency"]
    money = lambda v: "%s %s" % (cur, format(v, ",.2f"))                       # noqa: E731
    if done["settled"]:
        nxt = {"key": "settled", "title": "这份合同已结清", "hint": "合同额 %s 全部到账。" % money(total), "action": ""}
    elif overdue:
        x = overdue[0]
        nxt = {"key": "collect", "title": "有 %d 笔款已过约定日期，先催款" % len(overdue),
               "hint": "最早一笔约定 %s 付 %s。到账后点「登记到账」。" % (x.get("date"), money(x.get("amount") or 0)),
               "action": "receipt"}
    elif not has_plan:
        nxt = {"key": "plan", "title": "下一步：排付款计划", "hint": "写清楚预付多少、见提单付多少、尾款多少，系统才能算出每笔款什么时候到期。",
               "action": "plan"}
    elif got <= 0 and (ct.get("advance_pct") or 0) > 0:
        nxt = {"key": "collect", "title": "下一步：等预付款到账",
               "hint": "按合同应先收预付款。客户付款后点「登记到账」，或上传水单让系统识别。", "action": "receipt"}
    elif not shipped:
        nxt = {"key": "ship", "title": "下一步：安排出运", "hint": "订舱后在下方「出运进度」点到对应的一步，并登记这一批的发票和提单。",
               "action": "batch"}
    else:
        nxt = {"key": "collect", "title": "下一步：收回余款 %s" % money(out),
               "hint": "货已出运。每到一笔就登记一次，直到未收为 0。", "action": "receipt"}
    return {"ok": True, "contract_id": cid, "steps": [{"key": k, "label": lab, "done": done[k]} for k, lab in STEPS],
            "current": nxt["key"], "next": nxt, "overdue": len(overdue),
            "total": total, "received": got, "outstanding": out, "currency": cur}


def duplicate_contracts(c) -> dict:
    """同一个合同号、或同一客户下标题和金额都一样的合同，多半是重复录入。"""
    rows = _rows(c, "SELECT id, contract_no, title, customer_id, original_value, created_at FROM pay_contracts "
                    "WHERE COALESCE(deleted_at,'')='' ORDER BY id")
    groups, seen = {}, {}
    for r in rows:
        keys = []
        if (r["contract_no"] or "").strip():
            keys.append("no:" + r["contract_no"].strip().upper())
        if (r["title"] or "").strip():
            keys.append("t:%s|%s|%s" % (r["customer_id"], r["title"].strip().lower(), round(r["original_value"] or 0, 2)))
        for k in keys:
            groups.setdefault(k, []).append(r["id"])
    ids = {}
    for k, v in groups.items():
        if len(v) > 1:
            for i in v:
                ids.setdefault(i, sorted(set(v) - {i}))
    return {"ok": True, "duplicates": ids}


# ---------------- 项目：删除 / 合并 ----------------
def _has(c, table, col):
    return any(r[1] == col for r in c.execute("PRAGMA table_info(%s)" % table))


def project_impact(c, pid: int) -> dict:
    n = lambda sql: c.execute(sql, (pid,)).fetchone()[0]                        # noqa: E731
    return {"contracts": n("SELECT COUNT(*) FROM pay_contracts WHERE project_id=? AND COALESCE(deleted_at,'')=''"),
            "documents": n("SELECT COUNT(*) FROM documents WHERE project_id=? AND COALESCE(deleted_at,'')=''")
            if _has(c, "documents", "project_id") else 0,
            "project_docs": n("SELECT COUNT(*) FROM project_docs WHERE project_id=?"),
            "nodes": n("SELECT COUNT(*) FROM project_nodes WHERE project_id=?")}


def delete_project(c, p: dict) -> dict:
    pid = int(p.get("id") or 0)
    row = c.execute("SELECT name FROM projects WHERE id=?", (pid,)).fetchone()
    if not row:
        return {"ok": False, "message": "没有找到这个项目"}
    imp = project_impact(c, pid)
    if not p.get("confirm"):
        return {"ok": False, "need_confirm": True, "impact": imp, "name": row["name"],
                "message": "删除项目「%s」：知识树的 %d 个节点和 %d 份项目文档会一起删除，不能恢复；"
                           "%d 份合同和 %d 份文档只是不再归到这个项目，本身保留。"
                           % (row["name"], imp["nodes"], imp["project_docs"], imp["contracts"], imp["documents"])}
    for r in c.execute("SELECT id FROM project_docs WHERE project_id=?", (pid,)).fetchall():
        delete_project_doc(c, {"id": r["id"], "confirm": True})
    for t in ("node_links", "project_edges"):
        c.execute("DELETE FROM %s WHERE project_id=?" % t, (pid,))
    try:
        c.execute("DELETE FROM node_refs WHERE node_id IN (SELECT id FROM project_nodes WHERE project_id=?)", (pid,))
    except Exception:
        pass
    c.execute("DELETE FROM project_nodes WHERE project_id=?", (pid,))
    c.execute("UPDATE pay_contracts SET project_id=NULL WHERE project_id=?", (pid,))
    if _has(c, "documents", "project_id"):
        c.execute("UPDATE documents SET project_id=NULL WHERE project_id=?", (pid,))
    c.execute("DELETE FROM projects WHERE id=?", (pid,))
    return {"ok": True, "message": "项目「%s」已删除" % row["name"]}


def merge_projects(c, p: dict) -> dict:
    keep, gone = int(p.get("keep_id") or 0), int(p.get("merge_id") or 0)
    if not keep or not gone or keep == gone:
        return {"ok": False, "message": "请选择两个不同的项目"}
    a = c.execute("SELECT name FROM projects WHERE id=?", (keep,)).fetchone()
    b = c.execute("SELECT name FROM projects WHERE id=?", (gone,)).fetchone()
    if not a or not b:
        return {"ok": False, "message": "没有找到项目"}
    for t in ("pay_contracts", "project_docs", "project_nodes", "project_edges", "node_links"):
        c.execute("UPDATE %s SET project_id=? WHERE project_id=?" % t, (keep, gone))
    if _has(c, "documents", "project_id"):
        c.execute("UPDATE documents SET project_id=? WHERE project_id=?", (keep, gone))
    c.execute("DELETE FROM projects WHERE id=?", (gone,))
    return {"ok": True, "message": "「%s」已并入「%s」：合同、文档和知识树都搬过去了" % (b["name"], a["name"])}


def delete_project_doc(c, p: dict) -> dict:
    did = int(p.get("id") or 0)
    row = c.execute("SELECT * FROM project_docs WHERE id=?", (did,)).fetchone()
    if not row:
        return {"ok": False, "message": "文档不存在或已删除"}
    if not p.get("confirm"):
        return {"ok": False, "need_confirm": True, "message": "删除项目文档「%s」？原件会一起删掉，不能恢复。" % row["file_name"]}
    import core
    base = Path(core.DATA).resolve()
    for key in ("file_path", "text_path"):
        try:
            f = Path(row[key] or "")
            if row[key] and f.is_file() and base in f.resolve().parents:     # 只删数据目录里面的文件
                f.unlink()
        except Exception:
            pass
    c.execute("DELETE FROM project_docs WHERE id=?", (did,))
    return {"ok": True, "message": "项目文档已删除"}


# ---------------- v5.3：合同右栏（付款计划、文件、最近动态） ----------------
KIND_LABEL = {"Advance": "预付款", "advance": "预付款", "adv": "预付款", "B/L payment": "见提单款", "bl": "见提单款", "BL": "见提单款",
              "Retention": "尾款", "retention": "尾款", "ret": "尾款"}


def contract_side(c, cid: int) -> dict:
    d = payment.detail(c, cid)
    ct = d.get("contract") if isinstance(d, dict) else None
    if not ct:
        return {"ok": False, "message": "没有找到这份合同"}
    ct = dict(ct)
    s = d["summary"]
    cur, total = s["currency"], s["contract_total"] or 0
    today = now_str()[:10]
    paid_by = {}
    for r in d["receipts"]:
        k = KIND_LABEL.get(r.get("type") or "", "见提单款")
        paid_by[k] = paid_by.get(k, 0) + (r.get("amount") or 0)
    open_by = {}
    for x in s.get("open_items") or []:
        k = KIND_LABEL.get(x.get("kind") or "", x.get("kind") or "")
        open_by.setdefault(k, []).append(x)
    plan = []
    for key, label in (("advance_pct", "预付款"), ("bl_pct", "见提单款"), ("retention_pct", "尾款")):
        pct = ct.get(key) or 0
        pct = pct * 100 if pct <= 1 else pct
        amt = round(total * pct / 100.0, 2)
        got = round(paid_by.get(label, 0), 2)
        items = open_by.get(label, [])
        late = [x for x in items if (x.get("date") or "9999") < today]
        if pct <= 0:
            st, tone = "没有这一段", "mute"
        elif got >= amt - 0.005 and amt > 0:
            st, tone = "已收齐", "ok"
        elif late:
            days = max((datetime.strptime(today, "%Y-%m-%d") - datetime.strptime(x["date"][:10], "%Y-%m-%d")).days for x in late)
            st, tone = "逾期 %d 天" % days, "due"
        elif items and items[0].get("date"):
            st, tone = "约定 %s" % items[0]["date"][5:10], "mute"
        elif got > 0:
            st, tone = "已收 %s" % format(got, ",.2f"), "mute"
        else:
            st, tone = "还没到期", "mute"
        plan.append({"label": label, "pct": round(pct, 1), "amount": amt, "received": got, "status": st, "tone": tone})
    files = [dict(r) for r in c.execute(
        "SELECT id, file_name, category, uploaded_at FROM documents WHERE COALESCE(deleted_at,'')='' AND "
        "(contract_id=? OR (contract_id IS NULL AND customer_id=? AND customer_id IS NOT NULL)) "
        "ORDER BY (contract_id=?) DESC, uploaded_at DESC LIMIT 6", (cid, ct.get("customer_id"), cid))]
    for f in files:
        f["url"] = "/api/documents/file?id=%d&inline=1" % f["id"]
    # 客户文件夹里这个项目的合同、发票、提单、水单（v5.4 文档中心的索引）
    try:
        if ct.get("project_id") and c.execute("SELECT 1 FROM sqlite_master WHERE name='file_index'").fetchone():
            for r in c.execute(
                    "SELECT id, name, doc_type, doc_date FROM file_index WHERE project_id=? AND missing=0 AND dup_of IS NULL "
                    "AND doc_type IN ('CTR','AMD','PO','PI','INV','PAY','BG','BL','PL','CO','CUS','CIN') "
                    "ORDER BY doc_date DESC LIMIT 8", (ct["project_id"],)):
                files.append({"id": r["id"], "file_name": r["name"], "category": r["doc_type"],
                              "uploaded_at": "%s-%s-%s" % (r["doc_date"][:4], r["doc_date"][4:6], r["doc_date"][6:8]),
                              "url": "/api/filing/raw?id=%d&inline=1" % r["id"], "code": r["doc_type"]})
    except Exception:
        pass
    log = []
    for r in c.execute("SELECT ts, title, summary FROM activities WHERE ref_type IN ('pay_contracts','contract') AND ref_id=? "
                       "ORDER BY ts DESC LIMIT 8", (cid,)):
        log.append({"ts": (r["ts"] or "")[:10], "text": r["title"] or ""})
    for r in d["receipts"]:
        log.append({"ts": (r.get("date") or "")[:10], "text": "%s到账 %s" % (KIND_LABEL.get(r.get("type") or "", "款项"), format(r.get("amount") or 0, ",.2f"))})
    for b in d["batches"]:
        if b.get("bl_date"):
            log.append({"ts": b["bl_date"][:10], "text": "第 %s 批开船%s" % (b.get("batch_no") or "", "，提单 " + b["bl_no"] if b.get("bl_no") else "")})
    if ct.get("created_at"):
        log.append({"ts": ct["created_at"][:10], "text": "建立合同"})
    seen, uniq = set(), []
    for x in sorted(log, key=lambda x: x["ts"], reverse=True):
        k = (x["ts"], x["text"])
        if x["ts"] and k not in seen:
            seen.add(k)
            uniq.append(x)
    return {"ok": True, "currency": cur, "plan": plan, "files": files, "log": uniq[:8]}


ASKS = [("价格", r"price|quot|cost|报价|价格|单价"), ("交期", r"lead time|delivery|ship|交期|交货"), ("MOQ", r"\bmoq\b|minimum order|起订"),
        ("样品", r"sample|样品"), ("付款方式", r"payment|t/t|l/c|付款"), ("认证", r"\b(ce|fda|rohs|lfgb|reach|iso|bsci)\b|certif|认证|检测|test report"),
        ("目录", r"catalog|catalogue|brochure|目录"), ("包装", r"pack|carton|包装|外箱"), ("定制", r"oem|odm|logo|custom|定制")]
QTY = re.compile(r"(\d[\d,\.]*\s*(?:k\s*)?(?:pcs|pieces|units|sets|cartons|ctns|containers?|只|个|台|套|箱))|((?:\b\d+\s*[x×]\s*)?\b(?:40|20)\s*(?:hq|gp|'|ft)\b)", re.I)


def inquiry_facts(c, iid: int) -> dict:
    r = c.execute("SELECT i.subject, i.body_text, i.products, i.company, i.customer_id, cu.company_name, cu.importance, cu.stage "
                  "FROM inquiries i LEFT JOIN customers cu ON cu.id=i.customer_id WHERE i.id=?", (iid,)).fetchone()
    if not r:
        return {"ok": False, "message": "没有找到这封询盘"}
    text = "%s\n%s" % (r["subject"] or "", (r["body_text"] or "")[:6000])
    prod = (r["products"] or "").strip().strip("[]").replace('"', "")
    if not prod:                                   # 没有识别出产品时，从标题里取
        t = re.sub(r"^\s*((re|fw|fwd|回复|转发)\s*[:：]\s*)+", "", r["subject"] or "", flags=re.I)
        t = re.sub(r"^(inquiry|enquiry|quotation|request|rfq|price request)\s*(for|of|on)?\s*[:：-]?\s*", "", t, flags=re.I)
        t = re.sub(r"^(for|of)\s+", "", t, flags=re.I)
        t = QTY.sub("", t)
        prod = re.split(r"[,，;；|]|\s-\s", t)[0].strip(" :-")
    m = QTY.search(text)
    asks = [k for k, pat in ASKS if re.search(pat, text, re.I)]
    level, note = (r["importance"] or ""), ""
    if r["customer_id"]:
        owing = c.execute("SELECT COUNT(*) FROM pay_contracts pc WHERE pc.customer_id=? AND COALESCE(pc.deleted_at,'')='' AND "
                          "COALESCE(pc.original_value,0) > COALESCE((SELECT SUM(amount) FROM pay_receipts WHERE contract_id=pc.id),0)+0.005",
                          (r["customer_id"],)).fetchone()[0]
        running = c.execute("SELECT COUNT(*) FROM pay_contracts WHERE customer_id=? AND COALESCE(deleted_at,'')=''", (r["customer_id"],)).fetchone()[0]
        note = "有 %d 份合同在执行" % running if running else "还没有合同"
        try:
            import receivable
            late = [x for x in receivable.aging(c)["items"] if x.get("customer_id") == r["customer_id"] and x.get("days", 0) > 0]
            if late:
                note = "有 %d 笔款逾期" % len(late)
        except Exception:
            pass
    else:
        note = "新客户"
    return {"ok": True, "facts": [
        {"k": "产品", "v": prod[:40] or "没识别出来", "warn": not prod},
        {"k": "数量", "v": m.group(0).strip() if m else "没说", "warn": not m},
        {"k": "客户在问", "v": "、".join(asks[:4]) or "没识别出具体问题", "warn": False},
        {"k": "客户", "v": ("%s 级　" % level if level else "") + note, "warn": "逾期" in note}]}


FACTS_PROMPT = (
    "你是外贸业务员的助手，读一封客户询盘，提炼要点。只输出 JSON，用中文，简短。\n"
    '{"product":"产品（含规格，20 字内）","quantity":"数量和单位，没说就空字符串",'
    '"asks":["客户在问的事，每条 8 字内，最多 4 条，如 报价、交期、MOQ、样品、认证、付款方式"],'
    '"destination":"目的港或国家，没说就空","deadline":"客户要求的时间，没说就空",'
    '"summary":"一句话说清客户要什么、业务员下一步该做什么，30 字内"}'
)


def _facts_table(c):
    c.execute("CREATE TABLE IF NOT EXISTS ai_inquiry_facts (inquiry_id INTEGER PRIMARY KEY, "
              "data TEXT NOT NULL, model TEXT DEFAULT '', created_at TEXT)")


def _merge_ai_facts(base: dict, ai: dict, provider: str) -> dict:
    """把模型读出的要点套进四格；「客户」一格仍用本地账上的数据（模型不知道欠款）。"""
    f = {x["k"]: x for x in base["facts"]}
    if ai.get("product"):
        f["产品"] = {"k": "产品", "v": str(ai["product"])[:40], "warn": False}
    q = str(ai.get("quantity") or "").strip()
    f["数量"] = {"k": "数量", "v": q[:30] or "没说", "warn": not q}
    asks = [str(x)[:12] for x in (ai.get("asks") or []) if str(x).strip()][:4]
    if asks:
        f["客户在问"] = {"k": "客户在问", "v": "、".join(asks), "warn": False}
    extra = [x for x in (("目的地", ai.get("destination")), ("要求时间", ai.get("deadline"))) if str(x[1] or "").strip()]
    out = dict(base)
    out["facts"] = [f["产品"], f["数量"], f["客户在问"], f["客户"]]
    out["summary"] = str(ai.get("summary") or "")[:80]
    out["extra"] = [{"k": k, "v": str(v)[:40]} for k, v in extra]
    out["engine"] = "ai"
    out["provider"] = provider
    return out


def inquiry_facts_view(c, iid: int) -> dict:
    """GET：本地规则先出四格；有缓存的 AI 结果就直接套上；告诉前端 AI 是否可用。"""
    base = inquiry_facts(c, iid)
    if not base.get("ok"):
        return base
    import payment_ai
    st = payment_ai.ai_status()
    base["engine"] = "local"
    base["ai_ready"] = bool(st.get("ready"))
    base["provider"] = st.get("provider") or ""
    _facts_table(c)
    row = c.execute("SELECT data FROM ai_inquiry_facts WHERE inquiry_id=?", (iid,)).fetchone()
    if row:
        try:
            return dict(_merge_ai_facts(base, json.loads(row[0]), st.get("provider") or "AI"),
                        ai_ready=base["ai_ready"], cached=True)
        except Exception:
            pass
    return base


def inquiry_facts_ai(locked_db, p: dict) -> dict:
    """POST：调用模型读询盘。读库和写缓存各自短暂加锁，联网调用时不占数据库锁。"""
    import payment_ai
    iid = int(p.get("id") or 0)
    with locked_db() as c:
        r = c.execute("SELECT subject, body_text, from_name, company FROM inquiries WHERE id=?", (iid,)).fetchone()
        if not r:
            return {"ok": False, "message": "没有找到这封询盘"}
        text = "标题：%s\n发件人：%s %s\n\n%s" % (r["subject"] or "", r["from_name"] or "", r["company"] or "",
                                              re.sub(r"\n{3,}", "\n\n", r["body_text"] or "")[:8000])
    res = payment_ai.ai_json(FACTS_PROMPT, text, timeout=45)
    if not res.get("ok"):
        return res
    data = res["data"]
    with locked_db() as c:
        _facts_table(c)
        c.execute("INSERT OR REPLACE INTO ai_inquiry_facts(inquiry_id, data, model, created_at) VALUES(?,?,?,datetime('now','localtime'))",
                  (iid, json.dumps(data, ensure_ascii=False), res.get("model") or ""))
        c.commit()
        view = inquiry_facts_view(c, iid)
    return view


NOLOCK_POST = {"/api/ops/inquiry/facts_ai": inquiry_facts_ai}

GET = {"/api/ops/contract/flow": lambda c, q: flow(c, int(q.get("id") or 0)),
       "/api/ops/contract/duplicates": lambda c, q: duplicate_contracts(c),
       "/api/ops/contract/side": lambda c, q: contract_side(c, int(q.get("id") or 0)),
       "/api/ops/inquiry/facts": lambda c, q: inquiry_facts_view(c, int(q.get("id") or 0))}
POST = {"/api/ops/contract/new": new_contract, "/api/ops/project/delete": delete_project,
        "/api/ops/project/merge": merge_projects, "/api/ops/projectdoc/delete": delete_project_doc}


def handle(c, method, path, data):
    fn = (GET if method == "GET" else POST).get(path)
    return fn(c, data or {}) if fn else None
