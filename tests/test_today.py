# -*- coding: utf-8 -*-
"""今日工作台汇总口径（用临时库 + 示例数据，不碰正式库）。运行：python tests/test_today.py"""
import sys
import tempfile
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

import core

TMP = Path(tempfile.mkdtemp(prefix="crm_today_test_"))
core.DB_PATH = TMP / "t.db"
core.DATA = TMP
core.CONFIG_PATH = TMP / "config.json"

import demo_data  # noqa: E402
import today  # noqa: E402

PASS, FAIL = [], []


def check(name, ok, extra=None):
    (PASS if ok else FAIL).append(name)
    print(("  [OK]   " if ok else "  [FAIL] ") + name + ("" if ok else "  -> " + repr(extra)))


NOW = datetime(2026, 11, 16, 10, 0, 0)
core.init_db()
with core.DB_LOCK, core.connect() as c:
    empty = today.summary(c, NOW)
check("空库也能打开，不报错", empty["ok"] and empty["cards"]["pending"] == 0 and empty["inquiries"] == [], empty)

with core.DB_LOCK, core.connect() as c:
    r = demo_data.load(c, NOW)
    again = demo_data.load(c, NOW)
    d = today.summary(c, NOW)
cards = d["cards"]
check("示例数据只能载入空库", r["ok"] and not again["ok"], again)
check("待回询盘 3 封，其中 1 封超过 24 小时", (cards["pending"], cards["pending_overdue"]) == (3, 1), cards)
check("询盘按等待时间从长到短排", [x["hours"] for x in d["inquiries"]] == [26, 3, 1], d["inquiries"])
check("已回复的询盘不出现", all("Sample feedback" not in x["subject"] for x in d["inquiries"]))
check("到期跟进 3 家，1 家逾期", len(d["followups"]) == 3 and sum(x["late"] for x in d["followups"]) == 1, d["followups"])
check("回复类待办不与待回询盘重复", [x["title"] for x in d["todos"]] == ["给 Lumen Retail 报 3000K 版本的价格"], d["todos"])
check("今天要做的事 = 跟进 3 + 待办 1", cards["follow"] == 4 and cards["follow_late"] == 2, cards)
check("未收款合计 = 13340 + 22400", cards["outstanding"] == {"USD": 35740.0} and cards["contracts_open"] == 2, cards)
due = d["due_items"]
check("7 天内到期 1 笔：SC-2026-034 见提单款 13340，带客户名",
      len(due) == 1 and due[0]["amount"] == 13340.0 and due[0]["customer"] == "Harbor Home Goods Inc." and due[0]["late"], due)
check("最近到账按日期倒序", [x["amount"] for x in d["receipts"]] == [20010.0, 9600.0], d["receipts"])
check("停滞客户 2 家，A/B 级在前", [x["company_name"] for x in d["stalled"]] == ["Maple Leaf Imports", "Nordic Living AB"]
      and d["stalled"][0]["days"] == 14, d["stalled"])
check("待确认的重复客户 1 组", cards["dedupe"] == 1, cards)

with core.DB_LOCK, core.connect() as c:
    c.execute("UPDATE inquiries SET status='processing' WHERE subject LIKE 'RE: Quotation%'")
    d2 = today.summary(c, NOW)
check("询盘处理后从待回里消失，对应的回复待办回到今天要做的事",
      d2["cards"]["pending"] == 2 and "回复 Northwind 的交期追问" in [x["title"] for x in d2["todos"]], d2["todos"])

print("\n通过 %d 项，失败 %d 项" % (len(PASS), len(FAIL)))
sys.exit(1 if FAIL else 0)
