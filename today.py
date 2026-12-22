# -*- coding: utf-8 -*-
"""今日工作台：把业务员每天最先要看的几件事汇总成一次查询。

只读现有表，不新增表：
- 该回的询盘      inquiries（is_inquiry=1 且 status='new'），超过 24 小时未回的单独计数
- 今天要跟进的客户 customers.next_action_at <= 今天
- 到期待办        todos（status='open' 且 due_date <= 今天）
- 回款            payment.list_contracts 的未收合计与 7 天内到期项、最近到账
- 待你确认        dedupe_candidates（status='pending'）
- 停滞的客户      处于推进阶段但超过 STALE_DAYS 天没有任何往来
"""
from __future__ import annotations

from datetime import datetime, timedelta

import payment

STALE_DAYS = 10
ACTIVE = ("(merged_into IS NULL OR merged_into=0) AND COALESCE(deleted_at,'')=''")
KIND_LABEL = {"advance": "预付款", "bl": "见提单款", "retention": "质保金", "supplemental": "补充款"}
STAGE_LABEL = {"contacted": "已联系", "quoted": "已报价", "sample": "样品/打样", "contract": "合同"}


def _rows(c, sql, args=()):
    cur = c.execute(sql, args)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _hours_since(ts: str, now: datetime):
    try:
        return max(0, int((now - datetime.strptime((ts or "")[:19], "%Y-%m-%d %H:%M:%S")).total_seconds() // 3600))
    except ValueError:
        try:
            return max(0, int((now - datetime.strptime((ts or "")[:10], "%Y-%m-%d")).total_seconds() // 3600))
        except ValueError:
            return None


def summary(c, now: datetime | None = None) -> dict:
    now = now or datetime.now()
    today = now.strftime("%Y-%m-%d")
    week = (now + timedelta(days=7)).strftime("%Y-%m-%d")
    day_ago = (now - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
    stale = (now - timedelta(days=STALE_DAYS)).strftime("%Y-%m-%d")

    # ---- 该回的询盘
    pend = "is_inquiry=1 AND status='new'"
    one = lambda sql, args=(): (c.execute(sql, args).fetchone() or [0])[0] or 0
    pending_n = one("SELECT COUNT(*) FROM inquiries WHERE " + pend)
    overdue_n = one("SELECT COUNT(*) FROM inquiries WHERE " + pend + " AND received_at<?", (day_ago,))
    inquiries = _rows(c,
        "SELECT i.id, i.subject, i.from_name, i.from_email, i.company, i.country, i.received_at, i.score,"
        " i.customer_id, cu.company_name AS customer, COALESCE(cu.importance,'') AS importance"
        " FROM inquiries i LEFT JOIN customers cu ON cu.id=i.customer_id"
        " WHERE i.is_inquiry=1 AND i.status='new' ORDER BY i.received_at ASC LIMIT 6")
    for r in inquiries:
        r["hours"] = _hours_since(r["received_at"], now)
        r["overdue"] = r["hours"] is not None and r["hours"] >= 24

    # ---- 今天要跟进的客户
    fu = "next_action_at IS NOT NULL AND next_action_at<>'' AND substr(next_action_at,1,10)<=? AND " + ACTIVE
    follow_n = one("SELECT COUNT(*) FROM customers WHERE " + fu, (today,))
    follow_late = one("SELECT COUNT(*) FROM customers WHERE " + fu.replace("<=?", "<?"), (today,))
    followups = _rows(c,
        "SELECT id, company_name, country, importance, stage, next_action, substr(next_action_at,1,10) AS due"
        " FROM customers WHERE " + fu + " ORDER BY next_action_at ASC LIMIT 6", (today,))
    for r in followups:
        r["late"] = (r["due"] or "") < today

    # ---- 到期待办
    # 回复类待办如果对应的询盘还列在「该回的询盘」里，就不在这里重复出现
    nodup = (" AND NOT (COALESCE(kind,'')='reply' AND inquiry_id IN"
             " (SELECT id FROM inquiries WHERE is_inquiry=1 AND status='new'))")
    todo_n = one("SELECT COUNT(*) FROM todos WHERE status='open' AND due_date IS NOT NULL AND due_date<>''"
                 " AND substr(due_date,1,10)<=?" + nodup, (today,))
    todos = _rows(c,
        "SELECT t.id, t.title, t.kind, t.priority, substr(t.due_date,1,10) AS due, t.summary, t.inquiry_id,"
        " t.customer_id, cu.company_name AS customer FROM todos t LEFT JOIN customers cu ON cu.id=t.customer_id"
        " WHERE t.status='open' AND t.due_date IS NOT NULL AND t.due_date<>'' AND substr(t.due_date,1,10)<=?"
        + nodup.replace("kind", "t.kind").replace(" inquiry_id", " t.inquiry_id") +
        " ORDER BY CASE t.priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 WHEN 'normal' THEN 2 ELSE 3 END,"
        " t.due_date ASC LIMIT 6", (today,))
    for r in todos:
        r["late"] = (r["due"] or "") < today
    todo_late = one("SELECT COUNT(*) FROM todos WHERE status='open' AND due_date IS NOT NULL AND due_date<>''"
                    " AND substr(due_date,1,10)<?" + nodup, (today,))

    # ---- 回款
    outstanding, due_items, contracts_open = {}, [], 0
    try:
        cons = payment.list_contracts(c).get("items", [])
    except Exception:
        cons = []          # 合同数据异常不应让整个工作台打不开
    names = {r["id"]: r["company_name"] for r in _rows(c, "SELECT id, company_name FROM customers")}
    for it in cons:
        left = float(it.get("outstanding") or 0)
        if left <= 0.005:
            continue
        contracts_open += 1
        cur = it.get("currency") or "USD"
        outstanding[cur] = round(outstanding.get(cur, 0.0) + left, 2)
        nd = it.get("next_due") or {}
        d = str(nd.get("date") or "")[:10]
        if d and d <= week:
            due_items.append({"contract_id": it["id"], "contract_no": it.get("contract_no") or it.get("title") or "",
                              "customer": it.get("customer_name") or names.get(it.get("customer_id"), ""),
                              "customer_id": it.get("customer_id"), "currency": cur,
                              "amount": float(nd.get("amount") or 0), "date": d,
                              "kind": KIND_LABEL.get(nd.get("kind"), nd.get("kind") or ""),
                              "late": d < today})
    due_items.sort(key=lambda x: x["date"])
    due_week = {}
    for x in due_items:
        due_week[x["currency"]] = round(due_week.get(x["currency"], 0.0) + x["amount"], 2)
    receipts = _rows(c,
        "SELECT r.id, r.date, r.amount, r.type, r.contract_id, pc.contract_no, pc.title, pc.currency,"
        " cu.company_name AS customer FROM pay_receipts r JOIN pay_contracts pc ON pc.id=r.contract_id"
        " LEFT JOIN customers cu ON cu.id=pc.customer_id"
        " WHERE COALESCE(pc.archived,0)=0 AND COALESCE(pc.deleted_at,'')=''"
        " ORDER BY r.date DESC, r.id DESC LIMIT 5")

    # ---- 待你确认
    dedupe_n = one("SELECT COUNT(*) FROM dedupe_candidates WHERE status='pending'")

    # ---- 停滞的客户
    stalled = _rows(c,
        "SELECT cu.id, cu.company_name, cu.importance, cu.stage, x.last AS last_ts FROM customers cu"
        " JOIN (SELECT customer_id, MAX(substr(ts,1,10)) AS last FROM activities GROUP BY customer_id) x"
        " ON x.customer_id=cu.id"
        " WHERE cu.stage IN ('contacted','quoted','sample','contract') AND x.last<? AND "
        + ACTIVE.replace("merged_into", "cu.merged_into").replace("deleted_at", "cu.deleted_at")
        + " ORDER BY CASE cu.importance WHEN 'A' THEN 0 WHEN 'B' THEN 1 ELSE 2 END, x.last ASC LIMIT 5", (stale,))
    for r in stalled:
        r["stage_label"] = STAGE_LABEL.get(r["stage"], r["stage"])
        try:
            r["days"] = (now - datetime.strptime(r["last_ts"], "%Y-%m-%d")).days
        except (ValueError, TypeError):
            r["days"] = None

    return {"ok": True, "today": today, "stale_days": STALE_DAYS,
            "cards": {"pending": pending_n, "pending_overdue": overdue_n,
                      "follow": follow_n + todo_n, "follow_late": follow_late + todo_late,
                      "due_week": due_week, "due_week_n": len(due_items),
                      "outstanding": outstanding, "contracts_open": contracts_open,
                      "dedupe": dedupe_n, "stalled": len(stalled)},
            "inquiries": inquiries, "followups": followups, "todos": todos,
            "due_items": due_items[:6], "receipts": receipts, "stalled": stalled}
