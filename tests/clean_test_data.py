"""清理自动化测试留下的临时数据（只删 ZZTEST / ZZMAP 前缀）。

测试会创建临时客户与项目；因业务上没有「删除客户/项目」入口，
这里用前缀白名单把它们清掉，避免污染正式数据。
运行：python tests/clean_test_data.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import connect  # noqa: E402

PREFIXES = ("ZZTEST%", "ZZMAP%")

with connect() as c:
    pids = [r["id"] for r in c.execute(
        "SELECT id FROM projects WHERE " + " OR ".join("name LIKE ?" for _ in PREFIXES),
        PREFIXES)]
    cids = [r["id"] for r in c.execute(
        "SELECT id FROM customers WHERE " + " OR ".join("company_name LIKE ?" for _ in PREFIXES),
        PREFIXES)]
    for pid in pids:
        c.execute("DELETE FROM project_nodes WHERE project_id=?", (pid,))
        c.execute("DELETE FROM project_docs WHERE project_id=?", (pid,))
        c.execute("DELETE FROM projects WHERE id=?", (pid,))
    for cid in cids:
        c.execute("DELETE FROM inquiries WHERE customer_id=?", (cid,))
        c.execute("DELETE FROM todos WHERE customer_id=?", (cid,))
        c.execute("DELETE FROM activities WHERE customer_id=?", (cid,))
        c.execute("DELETE FROM entity_aliases WHERE entity_type='customer' AND entity_id=?",
                  (cid,))
        c.execute("DELETE FROM customers WHERE id=?", (cid,))
    c.commit()
    print("已清理项目 %d 个、客户 %d 个" % (len(pids), len(cids)))
