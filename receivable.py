# -*- coding: utf-8 -*-
"""回款跟踪（v5.0 第二批）：未收款账龄、逾期催款待办、出运进度、客户名下合同、合同导出 Word。

口径全部取自 payment.py 的现有计算（open_items / outstanding），这里只做归集，不另起一套算法。
"""
from __future__ import annotations

import io
import zipfile
from datetime import datetime
from xml.sax.saxutils import escape

import contract_doc
import payment
from core import now_str

SHIP_STATUS = [("", "未安排"), ("preparing", "备货中"), ("booked", "已订舱"), ("shipped", "已出运"),
               ("arrived", "已到港"), ("delivered", "已签收")]
SHIP_LABEL = dict(SHIP_STATUS)
KIND_LABEL = {"bl": "见提单款", "retention": "质保金", "advance": "预付款", "unscheduled": "未排期余款"}
BUCKETS = [("not_due", "未到期"), ("d1_30", "逾期 1–30 天"), ("d31_60", "逾期 31–60 天"),
           ("d61_90", "逾期 61–90 天"), ("d90p", "逾期 90 天以上"), ("unscheduled", "未排期")]
LIVE = "COALESCE(archived,0)=0 AND COALESCE(deleted_at,'')=''"


def _rows(c, sql, args=()):
    cur = c.execute(sql, args)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _bucket(days: int) -> str:
    if days <= 0:
        return "not_due"
    if days <= 30:
        return "d1_30"
    if days <= 60:
        return "d31_60"
    if days <= 90:
        return "d61_90"
    return "d90p"


def _open_rows(c, now: datetime) -> list:
    """每份未结清合同的每笔应收一行；没有排到任何批次的余款单列一行「未排期」。"""
    today = now.strftime("%Y-%m-%d")
    names = {r["id"]: r["company_name"] for r in _rows(c, "SELECT id, company_name FROM customers")}
    out = []
    for con in _rows(c, "SELECT * FROM pay_contracts WHERE " + LIVE + " ORDER BY id"):
        s = (payment.detail(c, con["id"]) or {}).get("summary") or {}
        left = float(s.get("outstanding") or 0)
        if left <= 0.005:
            continue
        base = {"contract_id": con["id"], "contract_no": con.get("contract_no") or con.get("title") or "",
                "title": con.get("title") or "", "customer_id": con.get("customer_id"),
                "customer": names.get(con.get("customer_id"), ""), "currency": s.get("currency") or "USD",
                "ship_status": con.get("ship_status") or "", "ship_label": SHIP_LABEL.get(con.get("ship_status") or "", "")}
        scheduled = 0.0
        for it in s.get("open_items") or []:
            amount = float(it.get("amount") or 0)
            if amount <= 0.005:
                continue
            scheduled += amount
            d = str(it.get("date") or "")[:10]
            days = 0
            if d:
                try:
                    days = (datetime.strptime(today, "%Y-%m-%d") - datetime.strptime(d, "%Y-%m-%d")).days
                except ValueError:
                    d = ""
            out.append(dict(base, amount=round(amount, 2), date=d, kind=it.get("kind") or "",
                            kind_label=KIND_LABEL.get(it.get("kind"), it.get("kind") or ""),
                            batch=it.get("batch"), days=max(days, 0) if d else 0,
                            bucket=_bucket(days) if d else "unscheduled"))
        rest = round(left - scheduled, 2)
        if rest > 0.005:
            out.append(dict(base, amount=rest, date="", kind="unscheduled", kind_label=KIND_LABEL["unscheduled"],
                            batch=None, days=0, bucket="unscheduled"))
    return out


def aging(c, now: datetime | None = None) -> dict:
    now = now or datetime.now()
    rows = _open_rows(c, now)
    rows.sort(key=lambda x: (-x["days"], x["date"] or "9999"))
    by_cur = {}
    for r in rows:
        g = by_cur.setdefault(r["currency"], {k: 0.0 for k, _ in BUCKETS})
        g[r["bucket"]] = round(g[r["bucket"]] + r["amount"], 2)
    totals = [{"currency": cur, "total": round(sum(g.values()), 2),
               "overdue": round(sum(v for k, v in g.items() if k.startswith("d")), 2),
               "buckets": [{"key": k, "label": lab, "amount": g[k]} for k, lab in BUCKETS]}
              for cur, g in sorted(by_cur.items(), key=lambda kv: -sum(kv[1].values()))]
    return {"ok": True, "today": now.strftime("%Y-%m-%d"), "totals": totals, "items": rows,
            "overdue_count": sum(1 for r in rows if r["bucket"].startswith("d"))}


def _dun_text(r: dict) -> str:
    amt = "%s %s" % (r["currency"], "{:,.2f}".format(r["amount"]))
    what = {"bl": "the balance against B/L", "retention": "the retention payment"}.get(r["kind"], "the payment")
    return ("Subject: Payment reminder - %s\n\nDear Sir/Madam,\n\nThis is a friendly reminder that %s of %s under "
            "contract %s was due on %s.\nCould you let us know when the transfer will be arranged? "
            "If it has already been sent, please share the bank slip so we can trace it.\n\nThank you.\n"
            % (r["contract_no"], what, amt, r["contract_no"], r["date"]))


def make_dunning_todos(c, now: datetime | None = None) -> dict:
    """为每笔已逾期的应收建一条催款待办。同一笔款只建一次：处理过（完成或忽略）后不会再冒出来。"""
    now = now or datetime.now()
    today = now.strftime("%Y-%m-%d")
    created = []
    for r in _open_rows(c, now):
        if not r["bucket"].startswith("d"):
            continue
        key = "pay:%s:%s:%s:%s" % (r["contract_id"], r["kind"], r["batch"] or 0, r["date"])
        if c.execute("SELECT 1 FROM todos WHERE thread_key=? LIMIT 1", (key,)).fetchone():
            continue
        title = "催款：%s %s %s %s（已逾期 %d 天）" % (
            r["contract_no"], r["kind_label"], r["currency"], "{:,.2f}".format(r["amount"]), r["days"])
        prio = "urgent" if r["days"] > 30 else "high"
        summary = "%s 约定 %s 付款，至今未到账。" % (r["customer"] or "客户", r["date"])
        c.execute("INSERT INTO todos(title,kind,priority,status,due_date,summary,detail,customer_id,auto,batch_date,"
                  "thread_key,created_at) VALUES(?,?,?,'open',?,?,?,?,1,?,?,?)",
                  (title, "collect", prio, today, summary, "催款邮件草稿（发送前请核对）：\n\n" + _dun_text(r),
                   r["customer_id"], today, key, now_str()))
        created.append(title)
    return {"ok": True, "created": len(created), "titles": created,
            "message": "新建 %d 条催款待办" % len(created) if created else "没有新的逾期款项"}


def save_shipping(c, p: dict) -> dict:
    cid = int(p.get("id") or 0)
    if not c.execute("SELECT 1 FROM pay_contracts WHERE id=?", (cid,)).fetchone():
        return {"ok": False, "message": "合同不存在"}
    status = str(p.get("ship_status") or "")
    if status not in SHIP_LABEL:
        return {"ok": False, "message": "出运状态不正确"}
    vals = [status]
    for k in ("etd", "eta"):
        v = str(p.get(k) or "")[:10]
        if v:
            try:
                datetime.strptime(v, "%Y-%m-%d")
            except ValueError:
                return {"ok": False, "message": "日期格式应为 YYYY-MM-DD"}
        vals.append(v)
    vals.append(str(p.get("ship_note") or "")[:300])
    old = c.execute("SELECT ship_status, customer_id, contract_no FROM pay_contracts WHERE id=?", (cid,)).fetchone()
    c.execute("UPDATE pay_contracts SET ship_status=?, etd=?, eta=?, ship_note=?, updated_at=? WHERE id=?",
              vals + [now_str(), cid])
    if old and (old[0] or "") != status and old[1]:
        try:
            import entity
            entity.add_activity(c, old[1], "note", "pay_contract", cid,
                                "合同 %s 出运进度：%s" % (old[2] or cid, SHIP_LABEL[status]), "")
        except Exception:
            pass                # 时间线写不进去不影响保存
    return {"ok": True, "message": "出运进度已保存", "ship_label": SHIP_LABEL[status]}


def customer_contracts(c, customer_id: int) -> dict:
    items = []
    for con in _rows(c, "SELECT * FROM pay_contracts WHERE customer_id=? AND " + LIVE + " ORDER BY id DESC",
                     (customer_id,)):
        s = (payment.detail(c, con["id"]) or {}).get("summary") or {}
        nd = s.get("next_due") or {}
        items.append({"id": con["id"], "contract_no": con.get("contract_no") or "", "title": con.get("title") or "",
                      "currency": s.get("currency") or "USD", "contract_total": s.get("contract_total", 0),
                      "received_total": s.get("received_total", 0), "outstanding": s.get("outstanding", 0),
                      "received_pct": s.get("received_pct", 0), "next_due_date": str(nd.get("date") or "")[:10],
                      "next_due_amount": nd.get("amount") or 0,
                      "ship_status": con.get("ship_status") or "",
                      "ship_label": SHIP_LABEL.get(con.get("ship_status") or "", "未安排"),
                      "etd": con.get("etd") or "", "eta": con.get("eta") or ""})
    receipts = _rows(c, "SELECT r.date, r.amount, r.type, pc.contract_no, pc.currency FROM pay_receipts r"
                        " JOIN pay_contracts pc ON pc.id=r.contract_id WHERE pc.customer_id=? AND "
                     + LIVE.replace("archived", "pc.archived").replace("deleted_at", "pc.deleted_at")
                     + " ORDER BY r.date DESC, r.id DESC LIMIT 8", (customer_id,))
    return {"ok": True, "items": items, "receipts": receipts}


# ---------------------------------------------------------------- 合同导出 Word（零依赖）
def _p(text: str, bold: bool = False, size: int = 21, align: str = "", space: int = 80) -> str:
    rpr = "<w:rPr><w:rFonts w:ascii=\"Calibri\" w:hAnsi=\"Calibri\" w:eastAsia=\"Microsoft YaHei\"/>%s<w:sz w:val=\"%d\"/></w:rPr>" % (
        "<w:b/>" if bold else "", size)
    ppr = "<w:pPr>%s<w:spacing w:after=\"%d\"/></w:pPr>" % ("<w:jc w:val=\"%s\"/>" % align if align else "", space)
    return "<w:p>%s<w:r>%s<w:t xml:space=\"preserve\">%s</w:t></w:r></w:p>" % (ppr, rpr, escape(text))


def _table(rows: list, widths: list) -> str:
    border = "".join("<w:%s w:val=\"single\" w:sz=\"4\" w:space=\"0\" w:color=\"808080\"/>" % k
                     for k in ("top", "left", "bottom", "right", "insideH", "insideV"))
    out = ["<w:tbl><w:tblPr><w:tblW w:w=\"%d\" w:type=\"dxa\"/><w:tblBorders>%s</w:tblBorders></w:tblPr><w:tblGrid>%s</w:tblGrid>" % (
        sum(widths), border, "".join("<w:gridCol w:w=\"%d\"/>" % w for w in widths))]
    for ri, row in enumerate(rows):
        out.append("<w:tr>")
        for ci, cell in enumerate(row):
            out.append("<w:tc><w:tcPr><w:tcW w:w=\"%d\" w:type=\"dxa\"/></w:tcPr>%s</w:tc>" % (
                widths[ci], _p(str(cell), bold=(ri == 0), size=19, align="right" if ci >= 2 and ri else "", space=40)))
        out.append("</w:tr>")
    out.append("</w:tbl>")
    return "".join(out)


def contract_docx(c, cid: int, seller: dict | None = None):
    """返回 (文件名, docx 字节)。使用法务审定 19 条中英双语销售合同模板 + 附件一报价单。合同不存在时返回 (None, None)。"""
    con = c.execute("SELECT * FROM pay_contracts WHERE id=?", (cid,)).fetchone()
    if not con:
        return None, None
    con = dict(con)
    d = payment.detail(c, cid) or {}
    s = d.get("summary") or {}
    cur = s.get("currency") or "USD"
    cust = c.execute("SELECT company_name, address, country, contact_person, email FROM customers WHERE id=?",
                     (con.get("customer_id") or 0,)).fetchone()
    seller = seller or {}
    items = _rows(c, "SELECT i.item, i.qty, i.unit, i.unit_price FROM pay_items i JOIN pay_batches b ON b.id=i.batch_id"
                     " WHERE b.contract_id=? AND COALESCE(b.deleted_at,'')='' AND COALESCE(i.deleted_at,'')=''"
                     " ORDER BY b.batch_no, i.sort_order, i.id", (cid,))
    total = s.get("contract_total") or con.get("original_value") or 0
    meta = {
        "contract_no": con.get("contract_no") or str(cid),
        "po_no": con.get("po_no") or "",
        "title": con.get("title") or "",
        "currency": cur,
        "contract_total": total,
        "buyer_name": (cust and cust["company_name"]) or "",
        "buyer_address": ", ".join(x for x in ((cust and cust["address"]) or "", (cust and cust["country"]) or "") if x),
        "buyer_contact": " ".join(x for x in ((cust and cust["contact_person"]) or "", (cust and cust["email"]) or "") if x),
        "seller_name": seller.get("name") or "",
        "seller_address": seller.get("address") or "",
        "advance_pct": float(con.get("advance_pct") or 0),
        "bl_pct": float(con.get("bl_pct") or 0),
        "retention_pct": float(con.get("retention_pct") or 0),
        "retention_days": int(con.get("retention_days") or 0),
        "etd": con.get("etd") or "",
        "eta": con.get("eta") or "",
        "remark": con.get("remark") or "",
    }
    doc_items = [
        {"name": it["item"] or "", "qty": float(it["qty"] or 0), "unit": it["unit"] or "", "unit_price": float(it["unit_price"] or 0)}
        for it in items
    ]
    data = contract_doc.build_sales_contract_docx(meta, doc_items)
    name = "销售合同-%s.docx" % (con.get("contract_no") or cid)
    return name, data
