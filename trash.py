"""回收站：软删除记录的查看、恢复与彻底清除。

设计原则
--------
1. **删除只打标记**（`deleted_at`），数据行与原件都留在原处，恢复是零成本的。
2. **整单恢复**：合同/批次删除时子项被打上同一时间戳，恢复时按时间戳一起还原，
   不会出现「合同回来了、批次和收款没回来」的半截数据。
3. **彻底删除才动文件**：只有用户在回收站里点「彻底删除」，才真正 DELETE 行并删原件。
4. 每个动作都过一遍表名白名单，不接受外部传任意表名。
"""

import shutil
from pathlib import Path

from core import DB_LOCK, connect, now_str

# kind -> 表、中文名、展示用列、附加展示列
KINDS = {
    "document": {"table": "documents", "label": "文档", "name": "file_name",
                 "extra": ("category", "size")},
    "contract": {"table": "pay_contracts", "label": "合同", "name": "title",
                 "extra": ("contract_no", "currency")},
    "batch": {"table": "pay_batches", "label": "批次", "name": "batch_no",
              "extra": ("contract_id", "invoice_amount")},
    "receipt": {"table": "pay_receipts", "label": "收款", "name": "bank_ref",
                "extra": ("amount", "date")},
    "item": {"table": "pay_items", "label": "明细行", "name": "item",
             "extra": ("qty", "unit_price")},
    # 客户单独一套删除逻辑（带影响面检查），这里只负责「列出 / 恢复 / 彻底删」
    "customer": {"table": "customers", "label": "客户", "name": "company_name",
                 "extra": ("email", "country")},
}

# 恢复/彻底删除时的父子关系：父类 kind -> [(子表, 关联列)]
CHILDREN = {
    "contract": [("pay_batches", "contract_id"), ("pay_receipts", "contract_id")],
    "batch": [("pay_items", "batch_id")],
}


def _doc_root() -> Path:
    try:
        import documents
        return Path(documents.DOC_ROOT)
    except Exception:
        return Path("")


def list_items(limit: int = 300) -> dict:
    """列出回收站内容，按删除时间倒序。"""
    out = []
    with DB_LOCK, connect() as c:
        for kind, meta in KINDS.items():
            try:
                rows = c.execute(
                    "SELECT * FROM %s WHERE COALESCE(deleted_at,'')<>'' "
                    "ORDER BY deleted_at DESC LIMIT ?" % meta["table"],
                    (limit,)).fetchall()
            except Exception:
                continue          # 老库还没这一列，跳过而不是整页报错
            for r in rows:
                d = dict(r)
                name = str(d.get(meta["name"]) or "").strip()
                if not name:
                    name = "#%s" % d.get("id")
                detail = []
                for col in meta["extra"]:
                    v = d.get(col)
                    if v not in (None, "", 0):
                        detail.append(str(v))
                out.append({
                    "kind": kind, "kind_label": meta["label"],
                    "id": d.get("id"), "name": name[:120],
                    "detail": " · ".join(detail)[:120],
                    "deleted_at": d.get("deleted_at") or "",
                })
    out.sort(key=lambda x: x["deleted_at"], reverse=True)
    return {"ok": True, "items": out[:limit], "total": len(out),
            "kinds": [{"value": k, "label": v["label"]} for k, v in KINDS.items()],
            "server_time": now_str()}


def restore(payload: dict) -> dict:
    """恢复一条记录；父类会连同同一批删除的子项一起还原。"""
    kind = str(payload.get("kind") or "").strip()
    rid = int(payload.get("id") or 0)
    meta = KINDS.get(kind)
    if not meta or not rid:
        return {"ok": False, "message": "参数不正确"}

    restored = 0
    with DB_LOCK, connect() as c:
        row = c.execute("SELECT * FROM %s WHERE id=? AND COALESCE(deleted_at,'')<>''"
                        % meta["table"], (rid,)).fetchone()
        if not row:
            return {"ok": False, "message": "%s不存在或未被删除" % meta["label"]}
        ts = (dict(row).get("deleted_at") or "").strip()

        # 父记录先恢复检查：若所属合同仍在回收站，直接恢复子项会造成「孤儿可见」
        parent = None
        if kind == "batch":
            parent = ("pay_contracts", dict(row).get("contract_id"))
        elif kind == "receipt":
            parent = ("pay_contracts", dict(row).get("contract_id"))
        elif kind == "item":
            bid = dict(row).get("batch_id")
            b = c.execute("SELECT contract_id FROM pay_batches WHERE id=?", (bid,)).fetchone()
            parent = ("pay_contracts", b["contract_id"] if b else None)
        if parent and parent[1]:
            p = c.execute("SELECT deleted_at FROM %s WHERE id=?" % parent[0],
                          (parent[1],)).fetchone()
            if p and str(p["deleted_at"] or "").strip():
                return {"ok": False,
                        "message": "所属合同还在回收站，请先恢复合同"}

        c.execute("UPDATE %s SET deleted_at='' WHERE id=?" % meta["table"], (rid,))
        restored += 1

        if kind in CHILDREN and ts:
            for table, col in CHILDREN[kind]:
                cur = c.execute(
                    "UPDATE %s SET deleted_at='' WHERE %s=? AND deleted_at=?" % (table, col),
                    (rid, ts))
                restored += cur.rowcount or 0
                # 批次恢复时，明细行也按同一时间戳带走
                if table == "pay_batches":
                    for b in c.execute("SELECT id FROM pay_batches WHERE %s=? AND deleted_at=''"
                                       % col, (rid,)).fetchall():
                        cur2 = c.execute(
                            "UPDATE pay_items SET deleted_at='' WHERE batch_id=? AND deleted_at=?",
                            (b["id"], ts))
                        restored += cur2.rowcount or 0
        c.commit()
    child = max(0, restored - 1)
    return {"ok": True, "restored": restored,
            "message": "已恢复%s%s" % (meta["label"], "（连同 %d 条子项）" % child if child else "")}


def purge(payload: dict) -> dict:
    """彻底删除：DELETE 行；文档还会删掉原件。不可恢复。"""
    kind = str(payload.get("kind") or "").strip()
    rid = int(payload.get("id") or 0)
    meta = KINDS.get(kind)
    if not meta or not rid:
        return {"ok": False, "message": "参数不正确"}

    removed_files = 0
    with DB_LOCK, connect() as c:
        row = c.execute("SELECT * FROM %s WHERE id=? AND COALESCE(deleted_at,'')<>''"
                        % meta["table"], (rid,)).fetchone()
        if not row:
            return {"ok": False, "message": "%s不存在或未被删除" % meta["label"]}
        d = dict(row)

        if kind == "document":
            fp = str(d.get("file_path") or "")
            if fp:
                try:
                    f = Path(fp).resolve()
                    root = _doc_root().resolve()
                    if root and root in f.parents and f.exists():
                        f.unlink()
                        removed_files += 1
                except Exception:
                    pass

        if kind == "contract":
            c.execute("DELETE FROM pay_items WHERE batch_id IN "
                      "(SELECT id FROM pay_batches WHERE contract_id=?)", (rid,))
            c.execute("DELETE FROM pay_batches WHERE contract_id=?", (rid,))
            c.execute("DELETE FROM pay_receipts WHERE contract_id=?", (rid,))
        elif kind == "batch":
            c.execute("DELETE FROM pay_items WHERE batch_id=?", (rid,))
        elif kind == "customer":
            # 客户是数据锚点：物理删除前必须先把引用断开，否则外键会拦住 DELETE。
            # 这里只断引用不删数据——询盘、合同、文档都还在，只是不再归属任何客户。
            for table in ("inquiries", "follow_ups", "contracts", "finance", "todos",
                          "projects", "documents", "pay_contracts", "activities"):
                try:
                    c.execute("UPDATE %s SET customer_id=NULL WHERE customer_id=?"
                              % table, (rid,))
                except Exception:
                    pass
            try:
                c.execute("DELETE FROM customer_profiles WHERE customer_id=?", (rid,))
            except Exception:
                pass
        c.execute("DELETE FROM %s WHERE id=?" % meta["table"], (rid,))
        c.commit()
    return {"ok": True, "files": removed_files,
            "message": "已彻底删除%s%s" % (meta["label"], "（含原件）" if removed_files else "")}


def empty_all() -> dict:
    """清空回收站。"""
    n = 0
    for kind in list(KINDS.keys()):
        with DB_LOCK, connect() as c:
            rows = c.execute("SELECT id FROM %s WHERE COALESCE(deleted_at,'')<>''"
                             % KINDS[kind]["table"]).fetchall()
        for r in rows:
            res = purge({"kind": kind, "id": r["id"]})
            if res.get("ok"):
                n += 1
    return {"ok": True, "removed": n, "message": "已清空回收站（%d 条）" % n}
