# -*- coding: utf-8 -*-
"""合同收付款追踪：分批结算、预付款抵扣、进度可视化。

计算口径沿用用户提供的 OGC 二线项目付款表（index.html + js/calc.js）：
  1) 本批货值 = Σ（数量 × 合同单价），逐行四舍五入到分
  2) 海运费差额 = 柜数 ×（实际海运费/柜 − 单价内含运费）
  3) 本批发票额 = 货值 + 运费差额
  4) 见提单应付 = 95% × 发票额 − 本批预付款抵扣
  5) 5% 尾款 = 发票额 × 5%，提单日后 N 天到期
  6) 预付款抵扣：默认留到最后一批（或几批）扣，扣满实收预付款为止；
     可选 pro_rata 模式（每批按货值 40% 抵扣）
所有金额单位与合同币种一致（默认 USD）。
"""
from __future__ import annotations

from datetime import datetime, timedelta

from core import now_str

RECEIPT_TYPES = ["Advance", "Supplemental", "B/L payment", "Retention", "Other"]
TYPE_LABEL = {"Advance": "预付款", "Supplemental": "补充协议",
              "B/L payment": "提单款", "Retention": "尾款", "Other": "其他"}


def r2(x) -> float:
    try:
        return round(float(x or 0) * 100) / 100
    except Exception:
        return 0.0


def calc(contract: dict, batches: list, items_by_batch: dict,
         receipts: list) -> dict:
    """纯计算：不访问数据库，便于单元测试与复用。"""
    c = contract
    original = float(c.get("original_value") or 0)
    supplemental = float(c.get("supplemental_value") or 0)
    base_freight = float(c.get("base_freight_per_unit") or 0)
    pay_pct = float(c.get("advance_pct") or 0) + float(c.get("bl_pct") or 0)
    ret_pct = float(c.get("retention_pct") or 0)
    ret_days = int(c.get("retention_days") or 0)
    pro = (c.get("advance_offset_mode") or "final_batches") == "pro_rata"

    advance_received = r2(sum(float(x.get("amount") or 0) for x in receipts
                              if x.get("type") == "Advance"))
    balance = advance_received

    def paid(t: str, batch_no) -> float:
        return r2(sum(float(x.get("amount") or 0) for x in receipts
                      if x.get("type") == t and x.get("batch_no") == batch_no))

    rows = []
    for b in sorted(batches, key=lambda x: (x.get("batch_no") or 0, x.get("id") or 0)):
        items = items_by_batch.get(b.get("id")) or []
        if items:
            goods = r2(sum(r2(float(i.get("qty") or 0) * float(i.get("unit_price") or 0))
                           for i in items))
        else:
            goods = None if b.get("goods_value_override") is None \
                else r2(b.get("goods_value_override"))
        freight_adj = None
        if b.get("freight_per_40hq") is not None and goods is not None:
            freight_adj = r2((float(b.get("containers") or 0)) *
                             (float(b.get("freight_per_40hq")) - base_freight))
        invoice = None if goods is None else r2(goods + (freight_adj or 0))
        deduct = (b.get("deduct_advance") or "N").upper() == "Y"
        offset = None
        if invoice is not None:
            if pro:
                offset = r2(min(float(c.get("advance_pct") or 0) * (goods or 0), balance))
            else:
                offset = r2(min(balance, pay_pct * invoice)) if deduct else 0.0
            balance = r2(balance - (offset or 0))
        due = None
        if invoice is not None:
            base_due = (pay_pct * (goods or 0) + (freight_adj or 0)) if pro \
                else pay_pct * invoice
            due = r2(base_due - (offset or 0))
        retention = None if invoice is None else r2(ret_pct * (goods if pro else invoice))
        ret_due = ""
        if b.get("bl_date"):
            try:
                d = datetime.strptime(str(b["bl_date"])[:10], "%Y-%m-%d")
                ret_due = (d + timedelta(days=ret_days)).strftime("%Y-%m-%d")
            except Exception:
                ret_due = ""
        got_bl = paid("B/L payment", b.get("batch_no"))
        got_ret = paid("Retention", b.get("batch_no"))
        rows.append({
            "id": b.get("id"), "batch_no": b.get("batch_no"),
            "pi_no": b.get("pi_no", ""), "invoice_no": b.get("invoice_no", ""),
            "bl_no": b.get("bl_no", ""), "bl_date": b.get("bl_date", ""),
            "vessel_voyage": b.get("vessel_voyage", ""),
            "containers": b.get("containers") or 0,
            "freight_per_40hq": b.get("freight_per_40hq"),
            "deduct_advance": "Y" if deduct else "N",
            "items": items,
            "goods_value": goods, "freight_adj": freight_adj,
            "invoice_total": invoice, "advance_offset": offset,
            "due_bl": due, "bl_received": got_bl,
            "bl_diff": None if due is None else r2(got_bl - due),
            "retention": retention, "retention_due": ret_due,
            "retention_received": got_ret,
            "retention_diff": None if retention is None else r2(got_ret - retention),
            "advance_balance": balance,
        })

    freight_total = r2(sum((x.get("freight_adj") or 0) for x in rows))
    contract_total = r2(original + supplemental + freight_total)
    received_total = r2(sum(float(x.get("amount") or 0) for x in receipts))
    by_type = {t: r2(sum(float(x.get("amount") or 0) for x in receipts
                         if x.get("type") == t)) for t in RECEIPT_TYPES}
    offset_total = r2(sum((x.get("advance_offset") or 0) for x in rows))
    containers = sum(int(x.get("containers") or 0) for x in rows)
    est = int(c.get("est_containers") or 0)

    open_items = []
    for x in rows:
        if x["retention"] is None:
            continue
        if (x["retention_received"] or 0) < (x["retention"] or 0) - 0.005:
            open_items.append({"batch": x["batch_no"], "date": x["retention_due"],
                               "amount": r2((x["retention"] or 0) - (x["retention_received"] or 0)),
                               "kind": "retention"})
        if x["due_bl"] is not None and (x["bl_received"] or 0) < (x["due_bl"] or 0) - 0.005:
            open_items.append({"batch": x["batch_no"], "date": x["bl_date"] or "",
                               "amount": r2((x["due_bl"] or 0) - (x["bl_received"] or 0)),
                               "kind": "bl"})
    open_items.sort(key=lambda x: x["date"] or "9999")

    segments = [
        {"key": "Advance", "label": TYPE_LABEL["Advance"], "amount": by_type["Advance"]},
        {"key": "Supplemental", "label": TYPE_LABEL["Supplemental"],
         "amount": by_type["Supplemental"]},
        {"key": "B/L payment", "label": TYPE_LABEL["B/L payment"],
         "amount": by_type["B/L payment"]},
        {"key": "Retention", "label": TYPE_LABEL["Retention"],
         "amount": by_type["Retention"]},
        {"key": "Other", "label": TYPE_LABEL["Other"], "amount": by_type["Other"]},
    ]
    segments = [s for s in segments if s["amount"] > 0]
    outstanding = r2(max(0.0, contract_total - received_total))
    if outstanding > 0:
        segments.append({"key": "outstanding", "label": "尚未收取", "amount": outstanding})

    return {
        "contract": dict(c),
        "batches": rows,
        "receipts": sorted(receipts, key=lambda x: (x.get("date") or "", x.get("id") or 0)),
        "summary": {
            "currency": c.get("currency") or "USD",
            "contract_total": contract_total,
            "original_value": r2(original), "supplemental_value": r2(supplemental),
            "freight_total": freight_total,
            "received_total": received_total,
            "received_pct": (received_total / contract_total) if contract_total else 0,
            "outstanding": outstanding,
            "by_type": by_type,
            "advance_received": by_type["Advance"],
            "advance_offset": offset_total,
            "advance_balance": r2(by_type["Advance"] - offset_total),
            "containers": containers, "est_containers": est,
            "containers_pct": (containers / est) if est else 0,
            "batches": len(rows),
            "pending_invoice": sum(1 for x in rows if x["goods_value"] is None),
            "open_items": open_items[:8],
            "next_due": open_items[0] if open_items else None,
            "segments": segments,
        },
    }


# ---------------------------------------------------------------- 数据库读写

def _rows(c, sql, args=()):
    return [dict(r) for r in c.execute(sql, args).fetchall()]


LIVE = "COALESCE(deleted_at,'')=''"   # 软删除统一的「未删除」条件


def _load(c, cid: int) -> dict:
    con = c.execute("SELECT * FROM pay_contracts WHERE id=? AND " + LIVE,
                    (cid,)).fetchone()
    if not con:
        return {}
    batches = _rows(c, "SELECT * FROM pay_batches WHERE contract_id=? AND " + LIVE +
                       " ORDER BY batch_no,id", (cid,))
    items = {}
    for b in batches:
        items[b["id"]] = _rows(c, "SELECT id,item,qty,unit,unit_price,sort_order "
                                   "FROM pay_items WHERE batch_id=? AND " + LIVE +
                              " ORDER BY sort_order,id", (b["id"],))
    receipts = _rows(c, "SELECT * FROM pay_receipts WHERE contract_id=? AND " + LIVE +
                        " ORDER BY date,id", (cid,))
    out = calc(dict(con), batches, items, receipts)
    pid = con["project_id"] if "project_id" in con.keys() else None
    out["contract"]["project_id"] = pid
    out["contract"]["project_name"] = ""
    if pid:
        pr = c.execute("SELECT name,code FROM projects WHERE id=?", (pid,)).fetchone()
        if pr:
            out["contract"]["project_name"] = pr["name"] or ""
            out["contract"]["project_code"] = pr["code"] or ""
    return out


def list_contracts(c) -> dict:
    cons = _rows(c, "SELECT pc.*, pj.name AS project_name, pj.code AS project_code, "
                    "cu.company_name AS customer_name "
                    "FROM pay_contracts pc LEFT JOIN projects pj ON pj.id=pc.project_id "
                    "LEFT JOIN customers cu ON cu.id=pc.customer_id "
                    "WHERE COALESCE(pc.archived,0)=0 AND COALESCE(pc.deleted_at,'')='' "
                    "ORDER BY pc.id DESC")
    out = []
    for con in cons:
        d = _load(c, con["id"])
        s = d.get("summary") or {}
        out.append({"id": con["id"], "contract_no": con.get("contract_no", ""),
                    "po_no": con.get("po_no", ""), "title": con.get("title", ""),
                    "customer_id": con.get("customer_id"),
                    "customer_name": con.get("customer_name", ""),
                    "project_id": con.get("project_id") or None,
                    "project_name": con.get("project_name") or "",
                    "project_code": con.get("project_code") or "",
                    "currency": s.get("currency", "USD"),
                    "contract_total": s.get("contract_total", 0),
                    "received_total": s.get("received_total", 0),
                    "received_pct": s.get("received_pct", 0),
                    "outstanding": s.get("outstanding", 0),
                    "batches": s.get("batches", 0),
                    "next_due": s.get("next_due"),
                    "updated_at": con.get("updated_at", "")})

    # 按项目聚合：一个项目下可以挂多份合同（主合同 + 补充协议 + 后续批次合同）
    groups, order = {}, []
    for it in out:
        pid = it.get("project_id")
        key = ("p%d" % pid) if pid else ("c%d" % it["id"])
        g = groups.get(key)
        if g is None:
            g = groups[key] = {"key": key, "project_id": pid, "name": it.get("project_name") or "",
                               "project_code": it.get("project_code") or "",
                               "contract_ids": [], "contracts": 0,
                               "by_currency": {}, "next_due": None}
            order.append(key)
        g["contract_ids"].append(it["id"])
        g["contracts"] += 1
        cur = it["currency"] or "USD"
        b = g["by_currency"].setdefault(cur, {"total": 0.0, "received": 0.0, "outstanding": 0.0})
        b["total"] += float(it["contract_total"] or 0)
        b["received"] += float(it["received_total"] or 0)
        b["outstanding"] += float(it["outstanding"] or 0)
        nd = it.get("next_due")
        if nd and nd.get("date") and (not g["next_due"]
                                      or str(nd["date"]) < str(g["next_due"].get("date") or "")):
            g["next_due"] = nd
        if not g["name"]:
            g["name"] = it.get("title") or ("合同#%d" % it["id"])

    projs = []
    for k in order:
        g = groups[k]
        curs = list(g["by_currency"].keys())
        single = curs[0] if len(curs) == 1 else ""
        agg = g["by_currency"][single] if single else {}
        total = float(agg.get("total") or 0)
        recv = float(agg.get("received") or 0)
        projs.append({
            "key": g["key"], "project_id": g["project_id"], "name": g["name"],
            "project_code": g["project_code"],
            "unassigned": not g["project_id"],
            "contract_ids": g["contract_ids"], "contracts": g["contracts"],
            "currency": single, "multi_currency": len(curs) > 1,
            "currencies": curs,
            "contract_total": round(total, 2), "received_total": round(recv, 2),
            "outstanding": round(float(agg.get("outstanding") or 0), 2),
            "received_pct": (recv / total) if total else 0,
            "next_due": g["next_due"],
        })

    pj_opts = _rows(c, "SELECT id,name,code FROM projects ORDER BY id DESC")
    return {"ok": True, "items": out, "projects": projs, "total": len(out),
            "project_options": [{"id": r["id"], "name": r["name"] or ("项目#%d" % r["id"]),
                                 "code": r["code"] or ""} for r in pj_opts],
            "receipt_types": [{"value": t, "label": TYPE_LABEL[t]} for t in RECEIPT_TYPES]}


def detail(c, cid: int) -> dict:
    d = _load(c, cid)
    if not d:
        return {"ok": False, "message": "合同不存在"}
    row = c.execute("SELECT cu.company_name FROM customers cu "
                    "JOIN pay_contracts pc ON pc.customer_id=cu.id WHERE pc.id=?",
                    (cid,)).fetchone()
    d["contract"]["customer_name"] = row["company_name"] if row else ""
    d["ok"] = True
    return d


CONTRACT_FIELDS = ("customer_id", "project_id", "contract_no", "po_no", "title", "currency",
                   "original_value", "supplemental_value", "advance_pct", "bl_pct",
                   "retention_pct", "retention_days", "base_freight_per_unit",
                   "est_containers", "advance_offset_mode", "remark", "archived")


def save_contract(c, p: dict) -> dict:
    cid = int(p.get("id") or 0)
    vals = []
    for k in CONTRACT_FIELDS:
        if k not in p:
            continue
        v = p[k]
        if k in ("original_value", "supplemental_value", "advance_pct", "bl_pct",
                 "retention_pct", "base_freight_per_unit"):
            v = float(v or 0)
        elif k in ("retention_days", "est_containers", "archived"):
            v = int(float(v or 0))
        elif k in ("customer_id", "project_id"):
            v = int(v or 0) or None
        vals.append((k, v))
    if not vals:
        return {"ok": False, "message": "没有可保存的字段"}
    if cid:
        sets = ",".join("%s=?" % k for k, _ in vals)
        c.execute("UPDATE pay_contracts SET %s,updated_at=? WHERE id=?" % sets,
                  [v for _, v in vals] + [now_str(), cid])
    else:
        keys = ",".join(k for k, _ in vals) + ",created_at,updated_at"
        ph = ",".join("?" * (len(vals) + 2))
        cur = c.execute("INSERT INTO pay_contracts(%s) VALUES(%s)" % (keys, ph),
                        [v for _, v in vals] + [now_str(), now_str()])
        cid = cur.lastrowid
    return {"ok": True, "id": cid, "message": "合同已保存"}


def save_batch(c, p: dict) -> dict:
    cid = int(p.get("contract_id") or 0)
    if not cid:
        return {"ok": False, "message": "缺少合同"}
    bid = int(p.get("id") or 0)
    fields = {"batch_no": int(p.get("batch_no") or 1),
              "pi_no": str(p.get("pi_no") or "")[:120],
              "invoice_no": str(p.get("invoice_no") or "")[:120],
              "bl_no": str(p.get("bl_no") or "")[:120],
              "vessel_voyage": str(p.get("vessel_voyage") or "")[:160],
              "bl_date": str(p.get("bl_date") or "")[:10],
              "containers": int(float(p.get("containers") or 0)),
              "freight_per_40hq": (None if p.get("freight_per_40hq") in (None, "")
                                   else float(p.get("freight_per_40hq"))),
              "deduct_advance": "Y" if str(p.get("deduct_advance") or "N").upper() == "Y" else "N",
              "goods_value_override": (None if p.get("goods_value_override") in (None, "")
                                       else float(p.get("goods_value_override"))),
              "remark": str(p.get("remark") or "")[:500]}
    if bid:
        sets = ",".join("%s=?" % k for k in fields)
        c.execute("UPDATE pay_batches SET %s WHERE id=?" % sets,
                  list(fields.values()) + [bid])
    else:
        keys = ",".join(fields) + ",contract_id,created_at"
        ph = ",".join("?" * (len(fields) + 2))
        cur = c.execute("INSERT INTO pay_batches(%s) VALUES(%s)" % (keys, ph),
                        list(fields.values()) + [cid, now_str()])
        bid = cur.lastrowid
    # 明细整体替换（前端提交完整列表）
    if isinstance(p.get("items"), list):
        c.execute("DELETE FROM pay_items WHERE batch_id=?", (bid,))
        for i, it in enumerate(p["items"]):
            name = str(it.get("item") or "").strip()
            if not name:
                continue
            c.execute("INSERT INTO pay_items(batch_id,item,qty,unit,unit_price,sort_order) "
                      "VALUES(?,?,?,?,?,?)",
                      (bid, name[:160], float(it.get("qty") or 0),
                       str(it.get("unit") or "")[:16],
                       float(it.get("unit_price") or 0), i))
    # 登了提单号或提单日期，说明货已经走了：出运进度跟着到「已出运」（已到港/已签收不往回改）
    msg = "批次已保存"
    if fields["bl_no"] or fields["bl_date"]:
        row = c.execute("SELECT ship_status, etd FROM pay_contracts WHERE id=?", (cid,)).fetchone()
        if row and (row[0] or "") in ("", "preparing", "booked"):
            c.execute("UPDATE pay_contracts SET ship_status='shipped', etd=CASE WHEN COALESCE(etd,'')='' "
                      "THEN ? ELSE etd END, updated_at=? WHERE id=?", (fields["bl_date"], now_str(), cid))
            msg = "批次已保存，出运进度已改为「已出运」"
    return {"ok": True, "id": bid, "message": msg}


def save_receipt(c, p: dict) -> dict:
    cid = int(p.get("contract_id") or 0)
    if not cid:
        return {"ok": False, "message": "缺少合同"}
    rid = int(p.get("id") or 0)
    fields = {"date": str(p.get("date") or "")[:10],
              "type": str(p.get("type") or "B/L payment")[:32],
              "batch_no": (None if p.get("batch_no") in (None, "")
                           else int(float(p.get("batch_no")))),
              "bank_ref": str(p.get("bank_ref") or "")[:120],
              "amount": float(p.get("amount") or 0),
              "remark": str(p.get("remark") or "")[:500]}
    if rid:
        sets = ",".join("%s=?" % k for k in fields)
        c.execute("UPDATE pay_receipts SET %s WHERE id=?" % sets,
                  list(fields.values()) + [rid])
    else:
        keys = ",".join(fields) + ",contract_id,created_at"
        ph = ",".join("?" * (len(fields) + 2))
        cur = c.execute("INSERT INTO pay_receipts(%s) VALUES(%s)" % (keys, ph),
                        list(fields.values()) + [cid, now_str()])
        rid = cur.lastrowid
    return {"ok": True, "id": rid, "message": "收款已保存"}


def delete_row(c, kind: str, row_id: int) -> dict:
    """软删除：只打 deleted_at 标记，数据仍在库里，可在回收站恢复。

    级联删除的子项打**同一时间戳**，恢复整单时按时间戳一起还原，
    避免出现「合同回来了、批次和收款没回来」的半截数据。
    """
    kind = (kind or "").strip()
    ts = now_str()
    if kind == "contract":
        c.execute("UPDATE pay_items SET deleted_at=? WHERE deleted_at='' AND batch_id IN "
                  "(SELECT id FROM pay_batches WHERE contract_id=?)", (ts, row_id))
        c.execute("UPDATE pay_batches SET deleted_at=? WHERE contract_id=? AND deleted_at=''",
                  (ts, row_id))
        c.execute("UPDATE pay_receipts SET deleted_at=? WHERE contract_id=? AND deleted_at=''",
                  (ts, row_id))
        cur = c.execute("UPDATE pay_contracts SET deleted_at=? WHERE id=? AND deleted_at=''",
                        (ts, row_id))
        if not cur.rowcount:
            return {"ok": False, "message": "合同不存在或已删除"}
        return {"ok": True, "deleted_at": ts,
                "message": "合同及其批次、收款已移入回收站，可恢复"}
    if kind == "batch":
        c.execute("UPDATE pay_items SET deleted_at=? WHERE batch_id=? AND deleted_at=''",
                  (ts, row_id))
        cur = c.execute("UPDATE pay_batches SET deleted_at=? WHERE id=? AND deleted_at=''",
                        (ts, row_id))
        if not cur.rowcount:
            return {"ok": False, "message": "批次不存在或已删除"}
        return {"ok": True, "deleted_at": ts, "message": "批次已移入回收站，可恢复"}
    if kind == "receipt":
        cur = c.execute("UPDATE pay_receipts SET deleted_at=? WHERE id=? AND deleted_at=''",
                        (ts, row_id))
        if not cur.rowcount:
            return {"ok": False, "message": "收款记录不存在或已删除"}
        return {"ok": True, "deleted_at": ts, "message": "收款记录已移入回收站，可恢复"}
    if kind == "item":
        cur = c.execute("UPDATE pay_items SET deleted_at=? WHERE id=? AND deleted_at=''",
                        (ts, row_id))
        if not cur.rowcount:
            return {"ok": False, "message": "明细行不存在或已删除"}
        return {"ok": True, "deleted_at": ts, "message": "明细行已移入回收站，可恢复"}
    return {"ok": False, "message": "未知类型"}


# ---------------------------------------------------------------- 初始数据

def seed_ogc(c) -> dict:
    """导入用户提供的 OGC 二线项目付款数据（仅当库中没有合同时执行）。"""
    if c.execute("SELECT COUNT(*) FROM pay_contracts WHERE " + LIVE).fetchone()[0]:
        return {"ok": False, "message": "已存在付款合同，未重复导入"}
    cur = c.execute(
        "INSERT INTO pay_contracts(customer_id,contract_no,po_no,title,currency,"
        "original_value,supplemental_value,advance_pct,bl_pct,retention_pct,"
        "retention_days,base_freight_per_unit,est_containers,advance_offset_mode,"
        "remark,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (None, "DW-T-20251118-56", "25001331",
         "OGC 二线项目付款进度", "USD", 2070772, 75000, 0.40, 0.55, 0.05, 60,
         2500, 120, "final_batches",
         "数据来自 OGC 二线项目付款表；预付款留到最后批次抵扣", now_str(), now_str()))
    cid = cur.lastrowid
    cust = c.execute("SELECT id FROM customers WHERE company_name LIKE '%Obeikan%' "
                     "LIMIT 1").fetchone()
    if cust:
        c.execute("UPDATE pay_contracts SET customer_id=? WHERE id=?", (cust["id"], cid))
    cur = c.execute(
        "INSERT INTO pay_batches(contract_id,batch_no,pi_no,invoice_no,bl_no,"
        "vessel_voyage,bl_date,containers,freight_per_40hq,deduct_advance,remark,"
        "created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (cid, 1, "PI-20261020-01", "DW-T-20251118-56-D1", "800610277546",
         "TS HONGKONG 2604W", "2026-09-28", 5, 9400, "N", "", now_str()))
    bid = cur.lastrowid
    for i, (name, qty, price) in enumerate([
            ("Roof panel single skin OTN750", 10156.05, 9.80),
            ("Accessories for roof single skin", 10156.05, 2.00),
            ("Wall panel single skin OTN840", 6711.44, 8.80),
            ("Accessories for wall single skin", 6711.44, 2.00)]):
        c.execute("INSERT INTO pay_items(batch_id,item,qty,unit,unit_price,sort_order) "
                  "VALUES(?,?,?,?,?,?)", (bid, name, qty, "m2", price, i))
    for date, typ, batch, ref, amt in [
            ("2025-11-13", "Advance", None, "FT25317513077870", 200000.00),
            ("2025-12-08", "Advance", None, "FT25342980155340", 300000.00),
            ("2025-12-10", "Advance", None, "FT25344697525536", 328309.13),
            ("2026-10-01", "Supplemental", None, "FT26274069834311", 75000.00),
            ("2026-10-27", "B/L payment", 1, "FT26300051385049", 215483.69)]:
        c.execute("INSERT INTO pay_receipts(contract_id,batch_no,date,type,bank_ref,"
                  "amount,remark,created_at) VALUES(?,?,?,?,?,?,?,?)",
                  (cid, batch, date, typ, ref, amt, "", now_str()))
    return {"ok": True, "id": cid, "message": "已导入 OGC 二线项目付款数据（1 个合同 / 1 批 / 5 条收款）"}
