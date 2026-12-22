"""文档自动解析成知识树 + 国家归一化的后端测试（隔离临时库）。

运行：python tests/test_doc_tree.py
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

import doc_tree  # noqa: E402
import geo  # noqa: E402
import knowledge  # noqa: E402

PASS, FAIL = [], []


def check(name, ok, extra=None):
    (PASS if ok else FAIL).append(name)
    print(("  [OK]   " if ok else "  [FAIL] ") + name +
          ("" if ok else "  → " + repr(extra)))


CONTRACT = """采购合同 / PURCHASE CONTRACT
合同编号：OGC-2026-001
合同总金额：USD 2,180,272.00
交货期：2026-12-31
付款方式：预付40%，见提单55%，尾款5%

一、产品与数量
钢结构件 120 吨，按图纸加工。
二、包装与标识
木箱包装，箱唛按买方要求。
三、验收标准
按 ASTM 标准验收，异议期 15 天。
"""

QUOTE = """报价单 QUOTATION
报价有效期：2026-12-01
总金额：USD 88,000.00

1. 产品明细
主钢梁 Q355B 45 吨
2. 交付
FOB Shanghai, 30 days
"""

print("\n[1] 文档类型识别")
check("合同被识别为合同", doc_tree.classify_doc("采购合同.docx", CONTRACT)["kind"] == "contract")
check("报价单被识别为报价单", doc_tree.classify_doc("QUOTATION.pdf", QUOTE)["kind"] == "quotation")
check("认不出时归为其它", doc_tree.classify_doc("scan0001.bin", "abc")["kind"] == "other")

print("\n[2] 关键信息抽取")
facts = {f["label"]: f["value"] for f in doc_tree.extract_facts(CONTRACT)}
check("抽出合同号", facts.get("合同号", "").startswith("OGC-2026-001"), facts)
check("抽出总金额", "2,180,272" in facts.get("总金额", ""), facts.get("总金额"))
check("抽出交期", "2026-12-31" in facts.get("交期", ""), facts.get("交期"))
check("抽出付款条款", "预付40%" in facts.get("付款条款", ""), facts.get("付款条款"))

print("\n[3] 章节结构")
r = doc_tree.rule_outline(CONTRACT, "采购合同.docx")
titles = [n["title"] for n in r["nodes"]]
check("生成关键信息分组", "关键信息" in titles, titles)
check("识别出产品与数量章节", any("产品与数量" in t for t in titles), titles)
check("章节类型为 stage/task",
      all(n["node_type"] in ("stage", "task", "note") for n in r["nodes"]),
      [n["node_type"] for n in r["nodes"]])
check("章节下挂了要点",
      any(n["children"] for n in r["nodes"] if n["title"] == "产品与数量"),
      [n["children"] for n in r["nodes"]])
check("引擎标记为 rule", r["engine"] == "rule", r["engine"])

print("\n[4] 无标题文本也能出要点")
r2 = doc_tree.rule_outline("这是一段没有标题的说明。" * 1 + "\n" + "客户要求 12 月前完成发货。",
                           "note.txt")
check("至少产出一个节点", len(r2["nodes"]) >= 1, r2["nodes"])
check("不会抛异常", isinstance(r2["nodes"], list))

print("\n[5] 挂到项目知识树")
core.init_db()
with core.DB_LOCK, core.connect() as c:
    c.execute("INSERT INTO projects(name,code,status,created_at,updated_at) "
              "VALUES(?,?,?,?,?)", ("测试项目", "TP1", "active", core.now_str(),
                                    core.now_str()))
    pid = c.execute("SELECT id FROM projects WHERE code='TP1'").fetchone()[0]
    c.execute("INSERT INTO project_nodes(project_id,parent_id,title,node_type,"
              "sort_order,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
              (pid, None, "测试项目", "root", 0, core.now_str(), core.now_str()))
    c.commit()
    res = knowledge.attach_doc_branch(c, pid, 501, "采购合同.docx", r["nodes"], "合同", "rule")
    c.commit()
check("生成分支成功", res["ok"], res)
check("节点数 = 1 分支 + 子节点", res["nodes"] >= 4, res["nodes"])
with core.DB_LOCK, core.connect() as c:
    rows = [dict(x) for x in c.execute(
        "SELECT id,title,parent_id,source_doc_id,node_type FROM project_nodes "
        "WHERE project_id=? ORDER BY id", (pid,))]
check("分支挂在项目根下",
      any(x["node_type"] == "doc" and x["parent_id"] for x in rows), rows)
check("节点带 source_doc_id 便于追溯",
      all(x["source_doc_id"] == 501 for x in rows if x["node_type"] != "root"),
      [x["source_doc_id"] for x in rows])

print("\n[6] 重复上传同一份文档不重复建分支")
with core.DB_LOCK, core.connect() as c:
    n_before = c.execute("SELECT COUNT(*) FROM project_nodes WHERE project_id=?",
                         (pid,)).fetchone()[0]
    knowledge.attach_doc_branch(c, pid, 501, "采购合同.docx", r["nodes"], "合同", "rule")
    c.commit()
    n_after = c.execute("SELECT COUNT(*) FROM project_nodes WHERE project_id=?",
                        (pid,)).fetchone()[0]
check("节点总数没有翻倍", n_after == n_before, {"before": n_before, "after": n_after})
with core.DB_LOCK, core.connect() as c:
    cnt = c.execute("SELECT COUNT(*) FROM project_nodes WHERE project_id=? AND "
                    "title LIKE '📄%'", (pid,)).fetchone()[0]
check("只剩一个文档分支", cnt == 1, cnt)

print("\n[7] 国家归一化")
cases = [("沙特", "沙特"), ("Saudi Arabia", "沙特"), ("Canada", "加拿大"),
         ("加纳", "加纳"), ("收件箱", ""), ("OBEIKAN 玻璃厂", ""),
         ("加纳国际建筑建材展", ""), ("", ""), ("美国", "美国")]
for raw, want in cases:
    got = geo.normalize_country(raw)[0]
    check("%r → %r" % (raw, want), got == want, got)

print("\n[8] 分布聚合")
agg = geo.aggregate([
    {"country": "沙特", "count": 3, "a_count": 1, "buyer": 2, "logistics": 1,
     "supplier": 0, "names": ["A", "B"]},
    {"country": "Saudi Arabia", "count": 2, "a_count": 0, "buyer": 2,
     "logistics": 0, "supplier": 0, "names": ["C"]},
    {"country": "收件箱", "count": 1, "a_count": 0, "buyer": 0,
     "logistics": 0, "supplier": 0, "names": ["D"]},
])
countries = {x["country"]: x["count"] for x in agg["items"]}
check("同一国家的两种写法合并", countries.get("沙特") == 5, countries)
check("脏值进未识别桶", agg["unknown"] == 1, agg["unknown"])
check("未识别给出来源样本", agg["unknown_samples"] == ["收件箱"], agg["unknown_samples"])
check("国家数正确", agg["countries"] == 1, agg["countries"])

print("\n" + "=" * 54)
print("通过 %d 项，失败 %d 项" % (len(PASS), len(FAIL)))
if FAIL:
    print("失败：" + "、".join(FAIL))
sys.exit(1 if FAIL else 0)
