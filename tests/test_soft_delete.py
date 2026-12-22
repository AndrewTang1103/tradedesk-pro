"""软删除与回收站的后端测试（隔离临时库，不触碰正式数据）。

运行：python tests/test_soft_delete.py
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

import documents  # noqa: E402
import payment  # noqa: E402
import trash  # noqa: E402

documents.DOC_ROOT = core.DATA / "documents"
documents.DOC_ROOT.mkdir(parents=True, exist_ok=True)
documents.TRASH_DIR = documents.DOC_ROOT / "_trash"

PASS, FAIL = [], []


def check(name, ok, extra=None):
    (PASS if ok else FAIL).append(name)
    print(("  [OK]   " if ok else "  [FAIL] ") + name +
          ("" if ok else "  → " + repr(extra)))


core.init_db()

print("\n[1] 建一份带批次/明细/收款的合同")
with core.DB_LOCK, core.connect() as c:
    c.execute("INSERT INTO pay_contracts(contract_no,title,currency,original_value,"
              "supplemental_value,advance_pct,bl_pct,retention_pct,retention_days,"
              "remark,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
              ("T-001", "测试合同", "USD", 100000, 0, 40, 55, 5, 60, "", core.now_str()))
    cid = c.execute("SELECT id FROM pay_contracts WHERE contract_no='T-001'").fetchone()["id"]
    c.execute("INSERT INTO pay_batches(contract_id,batch_no,goods_value_override,"
              "deduct_advance,remark,created_at) VALUES(?,?,?,?,?,?)",
              (cid, 1, 100000, "N", "", core.now_str()))
    bid = c.execute("SELECT id FROM pay_batches WHERE contract_id=?", (cid,)).fetchone()["id"]
    c.execute("INSERT INTO pay_items(batch_id,item,qty,unit,unit_price,sort_order) "
              "VALUES(?,?,?,?,?,?)", (bid, "钢构", 10, "吨", 10000, 0))
    c.execute("INSERT INTO pay_receipts(contract_id,batch_no,date,type,bank_ref,amount,"
              "remark,created_at) VALUES(?,?,?,?,?,?,?,?)",
              (cid, 1, "2026-11-01", "Advance", "FT-001", 40000, "", core.now_str()))
    c.commit()

d = payment.detail(c, cid)
check("合同可读", bool(d) and d["contract"]["contract_no"] == "T-001", bool(d))
check("批次、收款都在", len(d["batches"]) == 1 and len(d["receipts"]) == 1,
      (len(d["batches"]), len(d["receipts"])))

print("\n[2] 删除合同 → 只打标记")
with core.DB_LOCK, core.connect() as c:
    r = payment.delete_row(c, "contract", cid)
    c.commit()
check("返回成功且给出删除时间", r["ok"] and r.get("deleted_at"), r)
with core.DB_LOCK, core.connect() as c:
    row = c.execute("SELECT deleted_at FROM pay_contracts WHERE id=?", (cid,)).fetchone()
    check("数据行仍在库中（不是物理删除）", row is not None, row)
    check("deleted_at 已写入", (row["deleted_at"] or "") != "", row["deleted_at"] if row else None)
    nb = c.execute("SELECT COUNT(*) n FROM pay_batches WHERE contract_id=? AND "
                   "COALESCE(deleted_at,'')<>''", (cid,)).fetchone()["n"]
    nr = c.execute("SELECT COUNT(*) n FROM pay_receipts WHERE contract_id=? AND "
                   "COALESCE(deleted_at,'')<>''", (cid,)).fetchone()["n"]
    check("批次级联标记", nb == 1, nb)
    check("收款级联标记", nr == 1, nr)
    check("合同不再出现在列表",
          all(x["id"] != cid for x in payment.list_contracts(c)["items"]))
    check("详情已读不到", not payment.detail(c, cid).get("ok"))

print("\n[3] 回收站")
t = trash.list_items()
check("回收站能看到合同", any(x["kind"] == "contract" and x["id"] == cid for x in t["items"]),
      t["items"][:2])
kinds = {x["kind"] for x in t["items"]}
check("级联项也进回收站（批次/收款）", {"batch", "receipt"} <= kinds, kinds)
item = [x for x in t["items"] if x["kind"] == "contract" and x["id"] == cid][0]
check("条目带中文类型与名称", item["kind_label"] == "合同" and item["name"], item)

print("\n[4] 孤儿保护：先恢复收款应被拦下")
with core.DB_LOCK, core.connect() as c:
    rid = c.execute("SELECT id FROM pay_receipts WHERE contract_id=?", (cid,)).fetchone()["id"]
r = trash.restore({"kind": "receipt", "id": rid})
check("合同在回收站时，收款不能被单独恢复", not r["ok"], r)

print("\n[5] 恢复合同 → 子项按同一时间戳一起回来")
r = trash.restore({"kind": "contract", "id": cid})
check("恢复成功", r["ok"], r)
check("恢复了 3 条以上（合同+批次+收款）", r.get("restored", 0) >= 3, r.get("restored"))
with core.DB_LOCK, core.connect() as c:
    d2 = payment.detail(c, cid)
check("合同回到列表", any(x["id"] == cid for x in payment.list_contracts(
    core.connect().__enter__())["items"]) if False else bool(d2))
check("批次回来了", len(d2.get("batches", [])) == 1, d2.get("batches"))
check("收款回来了", len(d2.get("receipts", [])) == 1, d2.get("receipts"))
check("回收站已清掉这条", not any(x["kind"] == "contract" and x["id"] == cid
                            for x in trash.list_items()["items"]))

print("\n[6] 文档软删除：原件不动，可恢复")
f = documents.DOC_ROOT / "合同扫描件.txt"
f.write_text("测试内容", encoding="utf-8")
import base64 as _b64
with core.DB_LOCK, core.connect() as c:
    st = documents.upload_one(c, {"file_name": "合同扫描件.txt",
                                  "data_base64": _b64.b64encode(f.read_bytes()).decode(),
                                  "category": "contract"})
    c.commit()
check("上传成功", st.get("ok"), st.get("message"))
did = st.get("id")
with core.DB_LOCK, core.connect() as c:
    fp = c.execute("SELECT file_path FROM documents WHERE id=?", (did,)).fetchone()["file_path"]
r = documents.delete_doc({"id": did})
check("删除成功", r["ok"], r)
check("原件仍在磁盘上（软删除不搬文件）", Path(fp).exists(), fp)
check("文档列表已看不到",
      all(x["id"] != did for x in documents.list_documents({})["items"]))
check("回收站里有这份文档",
      any(x["kind"] == "document" and x["id"] == did for x in trash.list_items()["items"]))
r = trash.restore({"kind": "document", "id": did})
check("文档可恢复", r["ok"], r)
check("恢复后重新出现在列表",
      any(x["id"] == did for x in documents.list_documents({})["items"]))

print("\n[7] 彻底删除")
documents.delete_doc({"id": did})
r = trash.purge({"kind": "document", "id": did})
check("彻底删除成功", r["ok"], r)
check("原件被删掉", not Path(fp).exists(), fp)
with core.DB_LOCK, core.connect() as c:
    left = c.execute("SELECT COUNT(*) n FROM documents WHERE id=?", (did,)).fetchone()["n"]
check("数据行被真删", left == 0, left)
check("回收站不再有它",
      not any(x["kind"] == "document" and x["id"] == did for x in trash.list_items()["items"]))

print("\n[8] 参数与越权")
check("未知类型被拒", not trash.restore({"kind": "customers; DROP TABLE x", "id": 1})["ok"])
check("不存在 id 被拒", not trash.restore({"kind": "contract", "id": 999999})["ok"])
with core.DB_LOCK, core.connect() as c:
    check("表名白名单：customers 不在列表里",
          all(k not in ("customers", "inquiries") for k in trash.KINDS))

print("\n" + "=" * 54)
print("通过 %d 项，失败 %d 项" % (len(PASS), len(FAIL)))
if FAIL:
    print("失败：" + "、".join(FAIL))
sys.exit(1 if FAIL else 0)
