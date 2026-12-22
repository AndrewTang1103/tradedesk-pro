# -*- coding: utf-8 -*-
"""回款跟踪：账龄、催款待办、出运进度、客户合同、Word 导出。运行：python tests/test_receivable.py"""
import io
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from xml.dom import minidom

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

import core

TMP = Path(tempfile.mkdtemp(prefix="crm_recv_test_"))
core.DB_PATH = TMP / "t.db"
core.DATA = TMP
core.CONFIG_PATH = TMP / "config.json"

import demo_data  # noqa: E402
import payment  # noqa: E402
import receivable  # noqa: E402

PASS, FAIL = [], []


def check(name, ok, extra=None):
    (PASS if ok else FAIL).append(name)
    print(("  [OK]   " if ok else "  [FAIL] ") + name + ("" if ok else "  -> " + repr(extra)))


NOW = datetime(2026, 11, 16, 10, 0, 0)
core.init_db()
with core.DB_LOCK, core.connect() as c:
    check("空库账龄为空", receivable.aging(c, NOW)["items"] == [])
    demo_data.load(c, NOW)
    a = receivable.aging(c, NOW)
    total_out = sum(float(x["outstanding"]) for x in payment.list_contracts(c)["items"])
t = a["totals"][0]
bk = {b["key"]: b["amount"] for b in t["buckets"]}
check("账龄合计 = 各合同未收合计", abs(t["total"] - total_out) < 0.01 and t["total"] == 35740.0, (t, total_out))
check("见提单款 13340 逾期 3 天，落在 1–30 天段", bk["d1_30"] == 13340.0 and a["items"][0]["days"] == 3, a["items"][:1])
check("没有批次的合同余款 22400 归入未排期", bk["unscheduled"] == 22400.0, bk)
check("逾期合计只算已过期的", t["overdue"] == 13340.0 and a["overdue_count"] == 1, t)

with core.DB_LOCK, core.connect() as c:
    r1 = receivable.make_dunning_todos(c, NOW)
    r2 = receivable.make_dunning_todos(c, NOW)
    todo = dict(c.execute("SELECT * FROM todos WHERE kind='collect'").fetchone())
    c.execute("UPDATE todos SET status='done' WHERE id=?", (todo["id"],))
    r3 = receivable.make_dunning_todos(c, NOW)
check("逾期款自动建 1 条催款待办", r1["created"] == 1 and "SC-2026-034" in todo["title"] and "13,340.00" in todo["title"], r1)
check("催款待办挂到客户并带邮件草稿", todo["customer_id"] and "Payment reminder" in todo["detail"] and todo["priority"] == "high", todo)
check("同一笔款不重复建", r2["created"] == 0, r2)
check("待办完成后也不会再冒出来", r3["created"] == 0, r3)

with core.DB_LOCK, core.connect() as c:
    cust = c.execute("SELECT id FROM customers WHERE company_name='Harbor Home Goods Inc.'").fetchone()[0]
    con = c.execute("SELECT id FROM pay_contracts WHERE contract_no='SC-2026-034'").fetchone()[0]
    bad = receivable.save_shipping(c, {"id": con, "ship_status": "flying"})
    bad2 = receivable.save_shipping(c, {"id": con, "ship_status": "arrived", "eta": "12/01"})
    ok = receivable.save_shipping(c, {"id": con, "ship_status": "arrived", "etd": "2026-11-13", "eta": "2026-12-04", "ship_note": "LA"})
    row = dict(c.execute("SELECT ship_status, etd, eta, ship_note FROM pay_contracts WHERE id=?", (con,)).fetchone())
    act = c.execute("SELECT title FROM activities WHERE customer_id=? AND ref_type='pay_contract'", (cust,)).fetchall()
    cc = receivable.customer_contracts(c, cust)
    name, data = receivable.contract_docx(c, con, {"name": "宁波示例进出口有限公司", "address": "宁波市"})
    none = receivable.contract_docx(c, 99999)
check("非法出运状态和日期被拒绝", not bad["ok"] and not bad2["ok"], (bad, bad2))
check("出运进度保存成功", ok["ok"] and row == {"ship_status": "arrived", "etd": "2026-11-13", "eta": "2026-12-04", "ship_note": "LA"}, row)
check("出运状态变化写入客户时间线", len(act) == 1 and "已到港" in act[0][0], act)
check("客户名下合同与收款", len(cc["items"]) == 1 and cc["items"][0]["outstanding"] == 13340.0
      and cc["items"][0]["ship_label"] == "已到港" and len(cc["receipts"]) == 1, cc)
z = zipfile.ZipFile(io.BytesIO(data))
xml = z.read("word/document.xml").decode("utf-8")
minidom.parseString(xml)                       # 必须是合法 XML
minidom.parseString(z.read("[Content_Types].xml"))
check("Word 合同是合法的 docx，含合同号、买卖双方、金额、付款条件",
      name == "销售合同-SC-2026-034.docx" and all(k in xml for k in
      ("SC-2026-034", "Harbor Home Goods Inc.", "宁波示例进出口有限公司", "33,350.00", "60%", "2026-12-04")), name)
check("合同不存在时不生成文件", none == (None, None), none)
try:
    import docx  # python-docx，仅用于校验，产品不依赖
    d = docx.Document(io.BytesIO(data))
    check("python-docx 能打开，表格 3 行 5 列", len(d.tables) == 1 and len(d.tables[0].rows) == 3 and len(d.tables[0].columns) == 5)
except ImportError:
    print("  [跳过] 未安装 python-docx，未做第三方打开校验")

print("\n通过 %d 项，失败 %d 项" % (len(PASS), len(FAIL)))
sys.exit(1 if FAIL else 0)
