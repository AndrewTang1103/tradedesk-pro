# -*- coding: utf-8 -*-
"""示例数据：往空库里写入一套虚构的外贸业务数据，用来熟悉界面。

    python demo_data.py          仅当库里还没有客户和询盘时写入
所有公司名、人名、邮箱都是虚构的（example.com 域名）。
"""
from __future__ import annotations

from datetime import datetime, timedelta

import core
import entity
import payment


def load(c, now: datetime | None = None) -> dict:
    if c.execute("SELECT COUNT(*) FROM customers").fetchone()[0] or \
            c.execute("SELECT COUNT(*) FROM inquiries").fetchone()[0]:
        return {"ok": False, "message": "库里已有数据，示例数据只能载入空库"}
    now = now or datetime.now()
    ts = lambda **kw: (now - timedelta(**kw)).strftime("%Y-%m-%d %H:%M:%S")
    day = lambda n: (now + timedelta(days=n)).strftime("%Y-%m-%d")
    custs = {}
    for name, person, mail, country, imp, stage, action, action_day in (
            ("Northwind Trading LLC", "John Miller", "j.miller@northwind-trading.example.com", "United States", "A", "quoted", "回复交期并发更新后的 PI", 0),
            ("Harbor Home Goods Inc.", "Emma Clark", "purchasing@harborhome.example.com", "United States", "B", "contract", "催尾款", 0),
            ("Lumen Retail GmbH", "Klaus Braun", "k.braun@lumen-retail.example.com", "Germany", "A", "sample", "跟进样品反馈", -2),
            ("Pacific Outdoor Pty", "Sarah Lee", "info@pacific-outdoor.example.com", "Australia", "C", "lead", "", None),
            ("Maple Leaf Imports", "Daniel Roy", "d.roy@mapleleaf-imports.example.com", "Canada", "B", "contacted", "", None),
            ("Nordic Living AB", "Anna Berg", "anna@nordic-living.example.com", "Sweden", "B", "quoted", "", None)):
        cur = c.execute(
            "INSERT INTO customers(company_name,contact_person,email,country,importance,source,created_at,"
            "first_inquiry_at,last_inquiry_at,inquiry_count) VALUES(?,?,?,?,?,?,?,?,?,1)",
            (name, person, mail, country, imp, "inquiry", ts(days=40), ts(days=40), ts(days=1)))
        cid = custs[name] = cur.lastrowid
        c.execute("UPDATE customers SET stage=?, next_action=?, next_action_at=? WHERE id=?",
                  (stage, action, day(action_day) if action_day is not None else None, cid))
    inq = []
    for i, (cust, sub, hours, snippet, status) in enumerate((
            ("Northwind Trading LLC", "RE: Quotation for 5,000 pcs vacuum flask", 26,
             "Could you confirm whether shipment before Dec 20 is possible? We need them for the January promotion.", "new"),
            ("Harbor Home Goods Inc.", "Inquiry: storage boxes, 40HQ", 3,
             "Please quote CIF Los Angeles for one 40HQ of the 60L storage box, mixed colours.", "new"),
            ("Pacific Outdoor Pty", "Request for catalogue and MOQ", 1,
             "We are an outdoor retailer in Brisbane and are looking for stainless steel bottles.", "new"),
            ("Lumen Retail GmbH", "Sample feedback - LED desk lamp", 50,
             "The sample arrived. The arm feels solid. Can you also offer 3000K?", "processing"))):
        row = c.execute("SELECT contact_person,email,country FROM customers WHERE id=?", (custs[cust],)).fetchone()
        cur = c.execute(
            "INSERT INTO inquiries(message_id,dedup_key,source,from_name,from_email,subject,received_at,body_text,"
            "snippet,company,country,score,is_inquiry,status,customer_id,replied,created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,1,?,?,?,?)",
            ("<demo-%d@example.com>" % i, "demo-%d" % i, "demo", row[0], row[1], sub, ts(hours=hours), snippet,
             snippet, cust, row[2], 80 - i * 10, status, custs[cust], 1 if status != "new" else 0, ts(hours=hours)))
        inq.append(cur.lastrowid)
        entity.add_activity(c, custs[cust], "inquiry", "inquiry", cur.lastrowid, sub, snippet[:80])
    c.execute("UPDATE activities SET ts=? WHERE customer_id=?", (ts(days=14), custs["Maple Leaf Imports"]))
    c.execute("INSERT INTO activities(customer_id,ts,kind,title,summary,created_at) VALUES(?,?,?,?,?,?)",
              (custs["Maple Leaf Imports"], ts(days=14), "note", "首次电话", "对方说内部评估后回复", ts(days=14)))
    c.execute("INSERT INTO activities(customer_id,ts,kind,title,summary,created_at) VALUES(?,?,?,?,?,?)",
              (custs["Nordic Living AB"], ts(days=12), "note", "已发报价 USD 18,200", "等对方回复", ts(days=12)))
    for title, kind, prio, due, cust, inq_id in (
            ("回复 Northwind 的交期追问", "reply", "urgent", 0, "Northwind Trading LLC", inq[0]),
            ("给 Lumen Retail 报 3000K 版本的价格", "follow", "high", -1, "Lumen Retail GmbH", None),
            ("跟工厂确认十二月出货排期", "task", "normal", 2, None, None)):
        c.execute("INSERT INTO todos(title,kind,priority,status,due_date,summary,inquiry_id,customer_id,auto,created_at)"
                  " VALUES(?,?,?,'open',?,?,?,?,0,?)",
                  (title, kind, prio, day(due), "", inq_id, custs.get(cust), ts(days=1)))
    # 两份合同：一份尾款本周到期，一份已出运待收见提单款
    r = payment.save_contract(c, {"customer_id": custs["Harbor Home Goods Inc."], "contract_no": "SC-2026-034",
                                  "title": "收纳箱 + 台灯", "currency": "USD", "original_value": 33350,
                                  "advance_pct": 0.6, "bl_pct": 0.4, "retention_pct": 0, "base_freight_per_unit": 0,
                                  "est_containers": 1})
    con = r["id"]
    payment.save_receipt(c, {"contract_id": con, "date": day(-6), "type": "Advance", "amount": 20010,
                             "bank_ref": "DEMO-TT-1120", "remark": "60% 预付款"})
    b = payment.save_batch(c, {"contract_id": con, "batch_no": 1, "pi_no": "PI-2026-034", "invoice_no": "CI-2026-034",
                               "bl_no": "MSKU7200002", "bl_date": day(-3), "containers": 1, "freight_per_40hq": 0,
                               "deduct_advance": "Y", "goods_value_override": 33350})
    r2 = payment.save_contract(c, {"customer_id": custs["Northwind Trading LLC"], "contract_no": "SC-2026-031",
                                   "title": "保温杯 5000 只", "currency": "USD", "original_value": 32000,
                                   "advance_pct": 0.3, "bl_pct": 0.7, "retention_pct": 0, "base_freight_per_unit": 0,
                                   "est_containers": 1})
    payment.save_receipt(c, {"contract_id": r2["id"], "date": day(-20), "type": "Advance", "amount": 9600,
                             "bank_ref": "DEMO-TT-1027", "remark": "30% 预付款"})
    c.execute("UPDATE pay_contracts SET ship_status='shipped', etd=?, eta=? WHERE id=?", (day(-3), day(18), con))
    c.execute("UPDATE pay_contracts SET ship_status='preparing', etd=? WHERE id=?", (day(20), r2["id"]))
    c.execute("INSERT INTO dedupe_candidates(a_id,b_id,tier,score,keys_json,conflicts_json,status,created_at)"
              " VALUES(?,?,?,?,?,?,'pending',?)",
              (custs["Harbor Home Goods Inc."], custs["Maple Leaf Imports"], "low", 0.4, "[]", "[]", ts(days=1)))
    # 第三批：分类、自定义字段、便签（网站导航留给用户自己点「添加一组常用网站」）
    import workspace as ws
    ws.ensure(c)
    for name, color in (("连锁零售", "blue"), ("批发商", "green"), ("电商卖家", "orange")):
        ws.save_category(c, {"name": name, "color": color})
    f1 = ws.save_field(c, {"label": "付款习惯", "kind": "select", "options": "TT, LC, OA"})["id"]
    f2 = ws.save_field(c, {"label": "年采购额(万美元)", "kind": "number"})["id"]
    f3 = ws.save_field(c, {"label": "主营品类"})["id"]
    ws.save_customer_custom(c, {"customer_id": custs["Harbor Home Goods Inc."], "category": "连锁零售",
                                "values": {f1: "TT", f2: "120", f3: "家居收纳、灯具"}})
    ws.save_customer_custom(c, {"customer_id": custs["Northwind Trading LLC"], "category": "批发商",
                                "values": {f1: "LC", f3: "杯壶"}})
    ws.save_customer_custom(c, {"customer_id": custs["Lumen Retail GmbH"], "category": "连锁零售"})
    ws.save_note(c, {"content": "Harbor 的 Emma 电话里说：下一单想把外箱换成五层瓦楞，先问工厂差价。", "color": "yellow"})
    ws.save_note(c, {"content": "Northwind 要求随货附 FDA 检测报告复印件。", "color": "blue"})
    ws.save_note(c, {"content": "十二月第二周广州展，带保温杯新色样品。", "color": "green"})
    return {"ok": True, "message": "示例数据已载入：6 个客户、4 封询盘、3 条待办、2 份合同", "batch": b}


if __name__ == "__main__":
    core.init_db()
    with core.DB_LOCK, core.connect() as conn:
        print(load(conn)["message"])
