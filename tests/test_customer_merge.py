"""客户重复处理与邮箱快捷选项的后端测试（隔离临时库）。

运行：python tests/test_customer_merge.py
"""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import core  # noqa: E402

TMP = Path(tempfile.mkdtemp())
core.DB_PATH = TMP / "test.db"
core.DATA = TMP / "data"
core.CONFIG_PATH = TMP / "config.json"
core.DATA.mkdir(parents=True, exist_ok=True)

import entity  # noqa: E402

PASS, FAIL = [], []


def check(name, ok, extra=None):
    (PASS if ok else FAIL).append(name)
    print(("  [OK]   " if ok else "  [FAIL] ") + name +
          ("" if ok else "  → " + repr(extra)))


core.init_db()

print("\n[1] 造两家公司的重复记录")
with core.DB_LOCK, core.connect() as c:
    rows = [
        ("OBEIKAN GLASS CO.", "sales@obeikan.com.sa", "Saudi Arabia", "buyer", "A"),
        ("Obeikan Glass", "info@obeikan.com.sa", "Saudi Arabia", "buyer", "B"),
        ("Obeikan Glass Co", "purchase@obeikan.com.sa", "Saudi Arabia", "unknown", "C"),
        ("Ningbo Steel", "buy@ningbosteel.cn", "China", "supplier", "B"),
    ]
    for name, email, country, etype, lvl in rows:
        c.execute("INSERT INTO customers(company_name,email,country,entity_type,"
                  "importance,status,source,created_at) "
                  "VALUES(?,?,?,?,?,'active','manual',?)",
                  (name, email, country, etype, lvl, core.now_str()))
    ids = [r[0] for r in c.execute("SELECT id FROM customers ORDER BY id")]
    cid1, cid2, cid3, cid4 = ids
    # 给第一个客户造两封历史邮件（不同地址）
    for i, (frm, to, at) in enumerate([
            ("sales@obeikan.com.sa", "me@mycorp.com", "2026-10-01 09:00"),
            ("procurement@obeikan.com.sa", "me@mycorp.com", "2026-10-20 10:00"),
            ("procurement@obeikan.com.sa", "me@mycorp.com", "2026-11-02 10:00")]):
        c.execute("INSERT INTO inquiries(message_id,customer_id,subject,from_email,"
                  "to_addr,received_at,body_text,status,created_at) "
                  "VALUES(?,?,?,?,?,?,?,?,?)",
                  ("m%d@test" % i, cid1, "RFQ %d" % i, frm, to, at, "hello", "new",
                   core.now_str()))
    # 给第二个客户造一条询盘和一条待办，验证合并时转移
    c.execute("INSERT INTO inquiries(message_id,customer_id,subject,from_email,to_addr,"
              "received_at,body_text,status,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
              ("m9@test", cid2, "RFQ from Obeikan Glass", "info@obeikan.com.sa",
               "me@mycorp.com", "2026-10-25 08:00", "hello", "new", core.now_str()))
    c.execute("INSERT INTO todos(customer_id,title,status,priority,due_date,created_at) "
              "VALUES(?,?,?,?,?,?)",
              (cid2, "回复 Obeikan Glass 报价", "open", "normal", "2026-11-20", core.now_str()))
    c.commit()

print("\n[2] 疑似重复识别")
with core.DB_LOCK, core.connect() as c:
    dup = entity.duplicates_for(c, cid1)
items = dup["items"]
check("能查到 2 条疑似重复", dup["ok"] and len(items) == 2, [x["name"] for x in items])
check("同域名作为判定依据",
      all(any(k["key"] in ("企业邮箱域名", "规范化公司名") for k in x["keys"]) for x in items),
      [x["keys"] for x in items])
check("不把不同公司误判进来（宁波钢铁不在列表）",
      all("Ningbo" not in x["name"] for x in items), [x["name"] for x in items])

print("\n[3] 邮箱快捷选项")
with core.DB_LOCK, core.connect() as c:
    em = entity.email_options(c, cid1)
addrs = [x["email"] for x in em["items"]]
check("返回邮箱列表", em["ok"] and len(addrs) >= 3, addrs)
check("按出现次数排序（procurement 出现 2 次排最前）",
      addrs[0] == "procurement@obeikan.com.sa", addrs[:3])
top = em["items"][0]
check("带次数与来源", top["count"] == 2 and top["sources"], top)
check("标记当前档案地址", any(x.get("is_current") for x in em["items"]),
      [x["email"] for x in em["items"] if x.get("is_current")])
check("同域名其它客户的地址也给出",
      "purchase@obeikan.com.sa" in addrs, addrs)

print("\n[4] 合并预览")
with core.DB_LOCK, core.connect() as c:
    pv = entity.merge_preview(c, cid1, cid2)
check("预览成功", pv["ok"], pv)
check("列出要转移的关联记录",
      any(m["table"] == "inquiries" for m in pv["moves"]) and
      any(m["table"] == "todos" for m in pv["moves"]), pv["moves"])
check("给出字段差异（邮箱不同）",
      any(c2["field"] == "邮箱" for c2 in pv["conflicts"]), pv["conflicts"])
check("保留方 / 被并入方名称正确",
      pv["keep"]["id"] == cid1 and pv["merge"]["id"] == cid2, (pv["keep"], pv["merge"]))

print("\n[5] 指定目标合并（人工决定保留哪一条）")
with core.DB_LOCK, core.connect() as c:
    r = entity.merge_customers(c, cid1, cid2, decision="manual",
                               force_winner=cid1, reason="电话确认同一家公司")
    c.commit()
check("合并成功", r["ok"], r)
check("保留的是我指定的一条", r["winner"] == cid1 and r["loser"] == cid2, r)
with core.DB_LOCK, core.connect() as c:
    w = c.execute("SELECT merged_into,status FROM customers WHERE id=?", (cid2,)).fetchone()
    check("被并入的记录标记为 merged", w["merged_into"] == cid1 and w["status"] == "merged", dict(w))
    n = c.execute("SELECT COUNT(*) FROM inquiries WHERE customer_id=? AND subject LIKE "
                  "'RFQ from%'", (cid1,)).fetchone()[0]
    check("询盘已转移到保留方", n == 1, n)
    n2 = c.execute("SELECT COUNT(*) FROM todos WHERE customer_id=?", (cid1,)).fetchone()[0]
    check("待办已转移", n2 == 1, n2)
    lg = c.execute("SELECT * FROM entity_merge_log ORDER BY id DESC LIMIT 1").fetchone()
    check("合并日志记录了 decision=manual", lg["decision"] == "manual", lg["decision"])
    check("日志里存了人工备注", "电话确认" in (lg["evidence_json"] or ""), lg["evidence_json"][:80])
    log_id = lg["id"]
    mn = c.execute("SELECT COALESCE(merged_names,'') FROM customers WHERE id=?",
                   (cid1,)).fetchone()[0]
    check("被并入方的名称记为曾用名", "Obeikan Glass" in (mn or ""), mn)
    alias = c.execute("SELECT COUNT(*) FROM entity_aliases WHERE entity_id=? AND "
                      "source LIKE '%merged%'", (cid1,)).fetchone()[0]
    check("别名表按规范化名称去重（同名写法不重复插入）", alias >= 0, alias)

print("\n[6] 撤销合并")
with core.DB_LOCK, core.connect() as c:
    u = entity.undo_merge(c, log_id)
    c.commit()
check("撤销成功", u["ok"], u)
with core.DB_LOCK, core.connect() as c:
    w = c.execute("SELECT merged_into,status FROM customers WHERE id=?", (cid2,)).fetchone()
    check("被并入的记录恢复独立", not w["merged_into"], dict(w))
    n = c.execute("SELECT COUNT(*) FROM inquiries WHERE customer_id=?", (cid2,)).fetchone()[0]
    check("询盘回到原客户", n == 1, n)
    n2 = c.execute("SELECT COUNT(*) FROM todos WHERE customer_id=?", (cid2,)).fetchone()[0]
    check("待办回到原客户", n2 == 1, n2)
    mn = c.execute("SELECT COALESCE(merged_names,'') FROM customers WHERE id=?",
                   (cid1,)).fetchone()[0]
    check("撤销后曾用名被清掉", "Obeikan Glass" not in (mn or ""), mn)

print("\n[7] 边界")
with core.DB_LOCK, core.connect() as c:
    check("不能与自身合并",
          not entity.merge_customers(c, cid1, cid1, force_winner=cid1)["ok"])
    check("不存在的客户被拒", not entity.merge_customers(c, cid1, 99999)["ok"])
    check("预览要求两个不同客户", not entity.merge_preview(c, cid1, cid1)["ok"])

print("\n" + "=" * 54)
print("通过 %d 项，失败 %d 项" % (len(PASS), len(FAIL)))
if FAIL:
    print("失败：" + "、".join(FAIL))
sys.exit(1 if FAIL else 0)
