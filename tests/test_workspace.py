# -*- coding: utf-8 -*-
"""个人工作区：便签、网站导航、客户分类、自定义字段、周历。运行：python tests/test_workspace.py"""
import sys
import tempfile
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

import core

TMP = Path(tempfile.mkdtemp(prefix="crm_ws_test_"))
core.DB_PATH = TMP / "t.db"
core.DATA = TMP
core.CONFIG_PATH = TMP / "config.json"

import demo_data  # noqa: E402
import entity  # noqa: E402
import workspace as ws  # noqa: E402

PASS, FAIL = [], []


def check(name, ok, extra=None):
    (PASS if ok else FAIL).append(name)
    print(("  [OK]   " if ok else "  [FAIL] ") + name + ("" if ok else "  -> " + repr(extra)))


NOW = datetime(2026, 11, 16, 10, 0, 0)       # 周一
core.init_db()
c = core.connect()
demo_data.load(c, NOW)
for tb in ("ws_notes", "ws_links", "ws_categories", "ws_fields", "ws_field_values"):   # 演示数据自带的先清掉
    c.execute("DELETE FROM " + tb)
c.execute("UPDATE customers SET category=''")
c.commit()
H = lambda m, p, d=None: ws.handle(c, m, p, d)

print("便签")
r = H("POST", "/api/ws/note/save", {"content": "  周三前给 Harbor 回样品单  ", "color": "blue"})
check("新建便签", r["ok"] and r["id"], r)
nid = r["id"]
check("空便签被拒绝", not H("POST", "/api/ws/note/save", {"content": "   "})["ok"])
check("非法颜色回落为黄色", H("POST", "/api/ws/note/save", {"content": "x", "color": "<b>"})["ok"]
      and H("GET", "/api/ws/notes")["items"][0]["color"] == "yellow")
H("POST", "/api/ws/note/save", {"id": nid, "content": "改过了", "pinned": True})
items = H("GET", "/api/ws/notes")["items"]
check("置顶的排最前且内容已更新", items[0]["id"] == nid and items[0]["content"] == "改过了", items)
H("POST", "/api/ws/note/delete", {"id": nid})
check("删除便签", all(x["id"] != nid for x in H("GET", "/api/ws/notes")["items"]))

print("网站导航")
check("自动补 https://", H("POST", "/api/ws/link/save", {"title": "阿里国际站", "url": "www.alibaba.com"})["ok"]
      and H("GET", "/api/ws/links")["items"][0]["url"] == "https://www.alibaba.com")
check("拒绝 javascript: 地址", not H("POST", "/api/ws/link/save", {"title": "x", "url": "javascript:alert(1)"})["ok"])
check("拒绝带空格的地址", not H("POST", "/api/ws/link/save", {"title": "x", "url": "http://a b"})["ok"])
n1 = H("POST", "/api/ws/link/seed", {})["created"]
n2 = H("POST", "/api/ws/link/seed", {})["created"]
check("常用网站只添加一次", n1 == len(ws.DEFAULT_LINKS) and n2 == 0, (n1, n2))

print("客户分类")
r = H("POST", "/api/ws/category/save", {"name": "商超渠道", "color": "green"})
cat_id = r["id"]
check("新建分类", r["ok"])
check("重名分类被拒绝", not H("POST", "/api/ws/category/save", {"name": "商超渠道"})["ok"])
check("客户归类", H("POST", "/api/ws/customer/save", {"customer_id": 1, "category": "商超渠道"})["ok"])
check("不存在的分类不能用", not H("POST", "/api/ws/customer/save", {"customer_id": 2, "category": "没有这个"})["ok"])
d = H("GET", "/api/ws/custom")
check("分类下客户数为 1", [x["count"] for x in d["categories"] if x["name"] == "商超渠道"] == [1], d["categories"])
H("POST", "/api/ws/category/save", {"id": cat_id, "name": "KA 商超"})
check("分类改名后客户跟着改", c.execute("SELECT category FROM customers WHERE id=1").fetchone()[0] == "KA 商超")
c.execute("UPDATE customers SET category='老系统分类' WHERE id=3")
check("没登记过的历史分类也列出来", any(x["name"] == "老系统分类" and x["id"] == 0
                                 for x in H("GET", "/api/ws/custom")["categories"]))
r = H("POST", "/api/ws/category/delete", {"id": cat_id})
check("删除分类只清归类、不删客户", r["ok"] and r["cleared"] == 1
      and c.execute("SELECT category FROM customers WHERE id=1").fetchone()[0] == ""
      and c.execute("SELECT COUNT(*) FROM customers WHERE id=1").fetchone()[0] == 1, r)

print("自定义字段")
f_text = H("POST", "/api/ws/field/save", {"label": "主营品类"})["id"]
f_num = H("POST", "/api/ws/field/save", {"label": "年采购额(万美元)", "kind": "number"})["id"]
f_date = H("POST", "/api/ws/field/save", {"label": "下次展会", "kind": "date"})["id"]
check("下拉字段至少两个选项", not H("POST", "/api/ws/field/save", {"label": "付款习惯", "kind": "select", "options": "TT"})["ok"])
f_sel = H("POST", "/api/ws/field/save", {"label": "付款习惯", "kind": "select", "options": "TT，LC, OA；TT"})["id"]
check("选项按逗号分号拆开并去重", [f for f in H("GET", "/api/ws/custom")["fields"] if f["id"] == f_sel][0]["option_list"] == ["TT", "LC", "OA"])
ok = H("POST", "/api/ws/customer/save", {"customer_id": 1, "values": {f_text: "家居收纳", f_num: "1,250.5", f_date: "2027-03-10", f_sel: "LC"}})
vals = {f["id"]: f["value"] for f in H("GET", "/api/ws/customer", {"id": 1})["fields"]}
check("四种字段都能保存", ok["ok"] and vals == {f_text: "家居收纳", f_num: "1250.5", f_date: "2027-03-10", f_sel: "LC"}, vals)
bad = H("POST", "/api/ws/customer/save", {"customer_id": 1, "values": {f_text: "改了", f_num: "很多"}})
vals = {f["id"]: f["value"] for f in H("GET", "/api/ws/customer", {"id": 1})["fields"]}
check("有一项不对时整体不保存", not bad["ok"] and vals[f_text] == "家居收纳", (bad, vals))
check("日期格式不对被拒绝", not H("POST", "/api/ws/customer/save", {"customer_id": 1, "values": {f_date: "明年3月"}})["ok"])
check("下拉只能选给定选项", not H("POST", "/api/ws/customer/save", {"customer_id": 1, "values": {f_sel: "DP"}})["ok"])
check("填过内容的字段不能改类型", not H("POST", "/api/ws/field/save", {"id": f_num, "label": "年采购额", "kind": "text"})["ok"])
r = H("POST", "/api/ws/field/delete", {"id": f_text})
check("删除有内容的字段要先确认", not r["ok"] and r.get("need_confirm") and r["used"] == 1, r)
check("确认后删除", H("POST", "/api/ws/field/delete", {"id": f_text, "confirm": True})["ok"]
      and c.execute("SELECT COUNT(*) FROM ws_field_values WHERE field_id=?", (f_text,)).fetchone()[0] == 0)

print("客户合并")
H("POST", "/api/ws/category/save", {"name": "电商卖家"})
H("POST", "/api/ws/customer/save", {"customer_id": 4, "category": "电商卖家", "values": {f_sel: "OA", f_num: "88"}})
m = entity.merge_customers(c, 1, 4, force_winner=1)
vals = {f["id"]: f["value"] for f in H("GET", "/api/ws/customer", {"id": 1})["fields"]}
check("合并后保留方已填的不被覆盖、没填的补上", m["ok"] and vals[f_sel] == "LC" and vals[f_num] == "1250.5"
      and c.execute("SELECT category FROM customers WHERE id=1").fetchone()[0] == "电商卖家", (m, vals))
check("被合并的客户不再计入分类人数", [x["count"] for x in H("GET", "/api/ws/custom")["categories"] if x["name"] == "电商卖家"] == [1])

print("周历")
c.execute("INSERT INTO todos(title,kind,priority,status,due_date,created_at) VALUES('周三寄样','task','high','open','2026-11-18',?)", (core.now_str(),))
c.execute("INSERT INTO todos(title,kind,priority,status,due_date,created_at) VALUES('下周的事','task','normal','open','2026-11-25',?)", (core.now_str(),))
c.execute("UPDATE pay_contracts SET etd='2026-11-20', eta='2026-12-30' WHERE id=1")
w = ws.week(c, "2026-11-19", NOW)
check("任意一天都对齐到周一至周日", (w["start"], w["end"]) == ("2026-11-16", "2026-11-22") and len(w["days"]) == 7, w["start"])
wed = w["days"][2]
check("周三有寄样待办", any(x["type"] == "todo" and x["title"] == "周三寄样" for x in wed["items"]), wed)
check("下周的待办不在本周", not any(x.get("title") == "下周的事" for d in w["days"] for x in d["items"]))
check("开船日在周五、到港日不在本周", any(x["type"] == "ship" and x["title"] == "预计开船" for x in w["days"][4]["items"])
      and not any(x.get("title") == "预计到港" for d in w["days"] for x in d["items"]))
check("今天标记正确", [d["date"] for d in w["days"] if d["is_today"]] == ["2026-11-16"])
check("上一周/下一周", (w["prev"], w["next"]) == ("2026-11-09", "2026-11-23"))
check("错误的日期参数回落到本周", ws.week(c, "abc", NOW)["start"] == "2026-11-16")
check("未知路径返回 None", H("GET", "/api/ws/nope") is None and H("POST", "/api/ws/nope", {}) is None)

print("月历")
mo = H("GET", "/api/ws/month", {"month": "2026-11"})
check("月历返回整月周一对齐网格（35或42天）", mo["ok"] and mo["month"] == "2026-11" and len(mo["days"]) in (35, 42) and mo["days"][0]["weekday"] == "周一", mo)
check("月历跨月标记与今天标记正确",
      sum(1 for d in mo["days"] if d["in_month"]) == 30
      and mo["prev"] == "2026-10" and mo["next"] == "2026-12"
      and any(d["date"] == "2026-11-18" and any(x["title"] == "周三寄样" for x in d["items"]) for d in mo["days"]),
      (mo["prev"], mo["next"]))
mo_cur = ws.month(c, "2026-11", NOW)
check("月历 this_month 与 today 识别正确", mo_cur["this_month"] is True and [d["date"] for d in mo_cur["days"] if d["is_today"]] == ["2026-11-16"])

print("区间查询与拖拽改期")
import crm_m2  # noqa: E402
crm_m2.ensure(c)
v_res = crm_m2.save_visit(c, {}, None, {"customer_id": 1, "visit_date": "2026-11-18", "visit_type": "拜访", "summary": "现场核样"})
vid = v_res["id"]
c.execute("UPDATE customers SET next_action_at='2026-11-19', next_action='核对报价' WHERE id=1")
cal = H("GET", "/api/ws/calendar", {"start": "2026-11-16T00:00:00", "end": "2026-11-23T00:00:00"})
check("区间日历返回 events 且区分可拖拽类型",
      cal["ok"] and len(cal["events"]) >= 3
      and any(e["type"] == "todo" and e["title"] == "周三寄样" and e["movable"] is True for e in cal["events"])
      and any(e["type"] == "visit" and e["raw_id"] == vid and e["movable"] is True for e in cal["events"])
      and any(e["type"] == "follow" and e["raw_id"] == 1 and e["movable"] is True for e in cal["events"])
      and all(e["movable"] is False for e in cal["events"] if e["type"] in ("pay", "ship")), cal)
todo_id = c.execute("SELECT id FROM todos WHERE title='周三寄样'").fetchone()[0]
r_td = H("POST", "/api/ws/calendar/reschedule", {"type": "todo", "id": todo_id, "date": "2026-11-21"})
r_vs = H("POST", "/api/ws/calendar/reschedule", {"type": "visit", "id": vid, "date": "2026-11-22"})
r_fu = H("POST", "/api/ws/calendar/reschedule", {"type": "follow", "id": 1, "date": "2026-11-24"})
r_pay = H("POST", "/api/ws/calendar/reschedule", {"type": "pay", "id": 1, "date": "2026-11-25"})
r_bad = H("POST", "/api/ws/calendar/reschedule", {"type": "todo", "id": todo_id, "date": "not-a-date"})
check("待办/拜访/跟进拖拽改期成功且写库生效",
      r_td["ok"] and r_vs["ok"] and r_fu["ok"]
      and c.execute("SELECT due_date FROM todos WHERE id=?", (todo_id,)).fetchone()[0] == "2026-11-21"
      and c.execute("SELECT visit_date FROM customer_visits WHERE id=?", (vid,)).fetchone()[0] == "2026-11-22"
      and c.execute("SELECT next_action_at FROM customers WHERE id=1").fetchone()[0] == "2026-11-24",
      (r_td, r_vs, r_fu))
check("应收款禁止拖拽改期、非法日期被拒绝", not r_pay["ok"] and not r_bad["ok"], (r_pay, r_bad))

c.close()
print("\n通过 %d 项，失败 %d 项" % (len(PASS), len(FAIL)))
sys.exit(1 if FAIL else 0)
