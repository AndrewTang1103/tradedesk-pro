# -*- coding: utf-8 -*-
"""项目多合同：验证「一个项目挂多份合同」的聚合口径（不改正式库，用副本）。"""
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

import core

SRC = BASE / "data" / "inquiries.db"
TMP = Path(tempfile.mkdtemp(prefix="crm_proj_test_"))
db = TMP / "copy.db"
# 有正式库就用副本；没有（新装、测试环境）就建空库并载入示例数据，测试自带数据
USE_REAL = SRC.exists()
if USE_REAL:
    # 正式库里还没有项目或合同（比如刚装好），照样用示例数据
    try:
        _c = sqlite3.connect(str(SRC))
        USE_REAL = bool(_c.execute("SELECT 1 FROM projects LIMIT 1").fetchone()) and \
            bool(_c.execute("SELECT 1 FROM pay_contracts LIMIT 1").fetchone())
        _c.close()
    except Exception:
        USE_REAL = False
if USE_REAL:
    shutil.copy(SRC, db)
# 清掉 WAL 影响：SQLite 打开时自动回放到主库
core.DB_PATH = db
core.DATA = TMP
core.CONFIG_PATH = TMP / "config.json"

import payment  # noqa: E402

PASS, FAIL = [], []


def check(name, ok, extra=None):
    (PASS if ok else FAIL).append(name)
    print(("  [OK]   " if ok else "  [FAIL] ") + name + ("" if ok else "  -> " + repr(extra)))


core.init_db()
if not USE_REAL:
    import demo_data  # noqa: E402
    with core.DB_LOCK, core.connect() as c:
        demo_data.load(c)
        c.execute("INSERT INTO projects(code,name,status,created_at,updated_at) "
                  "VALUES('OGC-T','OGC 测试项目','active',datetime('now'),datetime('now'))")
        c.commit()
with core.DB_LOCK, core.connect() as c:
    cols = [r[1] for r in c.execute("PRAGMA table_info(pay_contracts)")]
check("pay_contracts 已有 project_id 列", "project_id" in cols, cols)

pid = None
with core.DB_LOCK, core.connect() as c:
    row = c.execute("SELECT id FROM projects ORDER BY id LIMIT 1").fetchone()
    pid = row[0] if row else None
check("存在项目可用于挂靠", pid is not None, pid)

cid = None
with core.DB_LOCK, core.connect() as c:
    r = c.execute("SELECT id FROM pay_contracts ORDER BY id LIMIT 1").fetchone()
    cid = r[0] if r else None
check("存在合同可用于挂靠", cid is not None, cid)

# 挂靠前先量出这份合同自己的合同额和已收额，后面按它核对（不写死某个库里的数字）
with core.DB_LOCK, core.connect() as c:
    pname = c.execute("SELECT name FROM projects WHERE id=?", (pid,)).fetchone()[0]
    d0 = payment.list_contracts(c)
it0 = next(x for x in d0["items"] if x["id"] == cid)
g0 = next((x for x in d0["projects"] if x["key"] == "p%d" % pid), None)
# 项目原有的合同（cid 若已挂在这个项目里，不重复算）
pre_n = (g0["contracts"] if g0 else 0) - (1 if it0.get("project_id") == pid else 0)
pre_total = (g0["contract_total"] if g0 else 0) - (it0["contract_total"] if it0.get("project_id") == pid else 0)
pre_recv = (g0["received_total"] if g0 else 0) - (it0["received_total"] if it0.get("project_id") == pid else 0)
CUR = it0["currency"] or "USD"

# 1) 把现有合同挂到项目上
with core.DB_LOCK, core.connect() as c:
    out = payment.save_contract(c, {"id": cid, "project_id": pid})
    c.commit()
check("保存 project_id 成功", out.get("ok"), out)

# 2) 新建一份同项目下的第二份合同（补充协议场景）
with core.DB_LOCK, core.connect() as c:
    r2 = payment.save_contract(c, {
        "project_id": pid, "customer_id": None, "contract_no": "OGC-SUP-01",
        "title": "OGC 二期增补合同", "currency": CUR,
        "original_value": 250000, "supplemental_value": 0,
        "advance_pct": 0.4, "bl_pct": 0.55, "retention_pct": 0.05,
        "retention_days": 60, "est_containers": 0, "remark": "测试用"})
    c.commit()
    cid2 = r2.get("id")
check("第二份合同已创建", bool(cid2), r2)

# 3) 列表按项目聚合
with core.DB_LOCK, core.connect() as c:
    d = payment.list_contracts(c)
groups = {g["key"]: g for g in d["projects"]}
g = groups.get("p%d" % pid)
check("两份合同归入同一个项目组", g and g["contracts"] == pre_n + 2, g and g["contracts"])
check("项目组合同额 = 两份相加",
      g and abs(g["contract_total"] - (pre_total + it0["contract_total"] + 250000.0)) < 0.01,
      g and g["contract_total"])
check("项目组已收额来自合同明细",
      g and abs(g["received_total"] - (pre_recv + it0["received_total"])) < 0.01, g and g["received_total"])
check("项目组未收额 = 合同额 - 已收",
      g and abs(g["outstanding"] - (g["contract_total"] - g["received_total"])) < 0.01,
      g and g["outstanding"])
check("项目组带项目名", g and g["name"] == pname, g and g["name"])
check("项目组不再是 unassigned", g and g["unassigned"] is False, g and g["unassigned"])

# 4) 移回未归项目
with core.DB_LOCK, core.connect() as c:
    payment.save_contract(c, {"id": cid2, "project_id": 0})
    c.commit()
with core.DB_LOCK, core.connect() as c:
    d2 = payment.list_contracts(c)
keys = [x["key"] for x in d2["projects"]]
check("未归项目的合同单独成组", any(k.startswith("c") for k in keys), keys)
check("项目组仍剩 %d 份合同" % (pre_n + 1),
      next(x for x in d2["projects"] if x["key"] == "p%d" % pid)["contracts"] == pre_n + 1,
      [(x["key"], x["contracts"]) for x in d2["projects"]])

# 5) 多币种保护
with core.DB_LOCK, core.connect() as c:
    payment.save_contract(c, {"id": cid2, "project_id": pid, "currency": "CNY" if CUR != "CNY" else "USD",
                              "original_value": 1000000})
    c.commit()
with core.DB_LOCK, core.connect() as c:
    d3 = payment.list_contracts(c)
g3 = next(x for x in d3["projects"] if x["key"] == "p%d" % pid)
check("多币种项目不跨币种相加", g3["multi_currency"] is True and g3["currency"] == "", g3)

print("\n" + "=" * 56)
print("通过 %d 项，失败 %d 项" % (len(PASS), len(FAIL)))
if FAIL:
    print("失败项：" + "、".join(FAIL))
print("临时副本：" + str(db))
shutil.rmtree(TMP, ignore_errors=True)
sys.exit(1 if FAIL else 0)
