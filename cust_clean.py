# -*- coding: utf-8 -*-
"""客户清理：无效档案的识别、影响面预检、批量软删除与撤销。

为什么单独一个模块
------------------
客户是「一切数据的锚点」：删一个客户，背后可能挂着几十封询盘、合同、收款、
文档。直接给一个「删除」按钮是危险的，所以这里的原则是：

1. **先看后删**：任何删除动作都必须先调 preview() 拿到影响面（前端强制展示）。
2. **只归档不连坐**：默认只把客户档案打上 deleted_at（进回收站），
   询盘 / 合同 / 收款 / 文档一律不动，页面上仍能看到历史往来。
3. **可指定归属**：删除前可把往来记录整体归到另一个客户（reassign_to），
   这是「重复客户清理」最常用的路径——不丢数据，只是换个档案。
4. **限批 + 复核**：单次最多 100 条；超过 5 条要求前端二次确认；
   每批写一条审计日志，回收站里可逐条恢复。
5. **绝不物理删除**：物理删除只在回收站里单独执行（trash.purge）。

重复客户不在这里「自动合并」，而是引导到 merge（entity.merge_customers），
因为合并需要选主、需要保留曾用名，语义比删除强得多。
"""
from __future__ import annotations

import re

from core import DB_LOCK, connect, now_str

MAX_BATCH = 100
CONFIRM_OVER = 5          # 超过这个数量，前端必须让用户手打确认


def _norm(s) -> str:
    return re.sub(r"[\s\-_,.;:，。、（）()【】\[\]]+", "", str(s or "")).lower()


def impact(c, cid: int) -> dict:
    """单个客户的影响面：挂了多少东西，删了会不会「看不见」。"""
    def n(sql, *args):
        try:
            r = c.execute(sql, args).fetchone()
            return (r[0] if r else 0) or 0
        except Exception:
            return 0
    return {
        "inquiries": n("SELECT COUNT(*) FROM inquiries WHERE customer_id=?", cid),
        "contracts": n("SELECT COUNT(*) FROM pay_contracts WHERE customer_id=? "
                       "AND COALESCE(deleted_at,'')=''", cid),
        "documents": n("SELECT COUNT(*) FROM documents WHERE customer_id=? "
                       "AND COALESCE(deleted_at,'')=''", cid),
        "todos": n("SELECT COUNT(*) FROM todos WHERE customer_id=? AND status<>'done'", cid),
        "follow_ups": n("SELECT COUNT(*) FROM follow_ups WHERE customer_id=?", cid),
        "projects": n("SELECT COUNT(*) FROM projects WHERE customer_id=?", cid),
        "quotations": n("SELECT COUNT(*) FROM quotations WHERE customer_id=? AND COALESCE(deleted_at,'')=''", cid),
        "deals": n("SELECT COUNT(*) FROM deals WHERE customer_id=? AND COALESCE(deleted_at,'')=''", cid),
        "visits": n("SELECT COUNT(*) FROM customer_visits WHERE customer_id=? AND COALESCE(deleted_at,'')=''", cid),
        "ship_tracks": n("SELECT COUNT(*) FROM ship_tracks WHERE customer_id=?", cid),
    }


def preview(ids: list) -> dict:
    """删除前的影响面：逐条给数量，并汇总。前端拿它渲染确认弹窗。"""
    ids = [int(x) for x in (ids or []) if str(x).strip().isdigit()][:MAX_BATCH]
    if not ids:
        return {"ok": False, "message": "没有选中客户"}
    out, total = [], {k: 0 for k in ("inquiries", "contracts", "documents",
                                     "todos", "follow_ups", "projects")}
    with DB_LOCK, connect() as c:
        for cid in ids:
            row = c.execute("SELECT * FROM customers WHERE id=? "
                            "AND COALESCE(deleted_at,'')=''", (cid,)).fetchone()
            if not row:
                continue
            d = dict(row)
            imp = impact(c, cid)
            for k in total:
                total[k] += imp[k]
            out.append({"id": cid, "name": d.get("company_name") or ("#%d" % cid),
                        "email": d.get("email") or "", "country": d.get("country") or "",
                        "stage": d.get("stage") or "", "impact": imp,
                        "empty": sum(imp.values()) == 0})
    return {"ok": True, "items": out, "count": len(out), "total": total,
            "need_strong_confirm": len(out) > CONFIRM_OVER,
            "note": "删除只归档客户档案，询盘、合同、收款、文档都不会被删；"
                    "随时可在「回收站」恢复。"}


def scan(q: str = "", limit: int = 400) -> dict:
    """扫描可疑档案，按原因分组。只读，不改任何数据。"""
    with DB_LOCK, connect() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT id,company_name,email,phone,mobile,country,website,stage,"
            "inquiry_count,created_at,source FROM customers "
            "WHERE COALESCE(deleted_at,'')='' ORDER BY id DESC LIMIT ?", (limit,))]
        # 邮箱 / 域名 / 名称重复分组
        by_name, by_email, by_domain = {}, {}, {}
        for r in rows:
            nm = _norm(r.get("company_name"))
            em = str(r.get("email") or "").strip().lower()
            dom = em.split("@")[-1] if "@" in em else ""
            if dom in ("qq.com", "163.com", "gmail.com", "hotmail.com", "outlook.com",
                       "yahoo.com", "126.com", "sina.com", "foxmail.com"):
                dom = ""
            if nm:
                by_name.setdefault(nm, []).append(r)
            if em:
                by_email.setdefault(em, []).append(r)
            if dom:
                by_domain.setdefault(dom, []).append(r)

    def _group(kind, label, mapping):
        out = []
        for key, items in mapping.items():
            if len(items) < 2:
                continue
            out.append({"kind": kind, "reason": label, "key": key,
                        "items": [{"id": x["id"], "name": x.get("company_name"),
                                   "email": x.get("email") or "",
                                   "country": x.get("country") or "",
                                   "inquiry_count": x.get("inquiry_count") or 0}
                                  for x in items]})
        return out

    order = ["empty", "no_contact", "dup_name", "dup_email", "dup_domain"]
    label = {"empty": "空档案：没有任何往来，也没有联系方式",
             "no_contact": "缺联系方式：没有邮箱、电话和网站",
             "dup_name": "名称完全重复",
             "dup_email": "邮箱完全重复",
             "dup_domain": "同一公司域名下多个档案"}
    groups = []
    empty = [r for r in rows
             if not (r.get("email") or r.get("phone") or r.get("mobile")
                     or r.get("website") or (r.get("inquiry_count") or 0))]
    if empty:
        groups.append({"kind": "empty", "reason": label["empty"], "key": "",
                       "items": [{"id": x["id"], "name": x.get("company_name"),
                                  "email": "", "country": x.get("country") or "",
                                  "inquiry_count": 0} for x in empty]})
    noc = [r for r in rows
           if not (r.get("email") or r.get("phone") or r.get("mobile") or r.get("website"))]
    if noc:
        groups.append({"kind": "no_contact", "reason": label["no_contact"], "key": "",
                       "items": [{"id": x["id"], "name": x.get("company_name"),
                                  "email": "", "country": x.get("country") or "",
                                  "inquiry_count": x.get("inquiry_count") or 0}
                                 for x in noc]})
    groups += _group("dup_name", label["dup_name"], by_name)
    groups += _group("dup_email", label["dup_email"], by_email)
    groups += _group("dup_domain", label["dup_domain"], by_domain)
    groups.sort(key=lambda g: order.index(g["kind"]))
    return {"ok": True, "groups": groups,
            "scanned": len(rows),
            "candidates": sum(len(g["items"]) for g in groups if g["kind"] == "empty"),
            "note": "扫描只读，未改动任何数据。「空档案」可安全批量清理；"
                    "重复档案建议用「合并」而不是删除。"}


def delete_customers(payload: dict) -> dict:
    """批量软删除客户档案。

    payload:
      ids: [int]           必填，最多 100 条
      reason: str          删除原因（empty / duplicate / invalid / manual）
      reassign_to: int     可选，把往来记录整体归到这个客户（不填则不动）
      confirm: bool        必填 true —— 前端必须经过影响面预览才允许提交
    """
    if not payload.get("confirm"):
        return {"ok": False, "message": "缺少确认标记：请先查看影响面再确认删除"}
    ids = [int(x) for x in (payload.get("ids") or []) if str(x).strip().isdigit()]
    ids = list(dict.fromkeys(ids))
    if not ids:
        return {"ok": False, "message": "没有选中客户"}
    if len(ids) > MAX_BATCH:
        return {"ok": False, "message": "单次最多删除 %d 个客户，请分批操作" % MAX_BATCH}
    reason = str(payload.get("reason") or "manual")[:40]
    reassign = int(payload.get("reassign_to") or 0)
    if reassign and reassign in ids:
        return {"ok": False, "message": "不能把往来记录归到「即将被删除」的客户"}

    done, skipped, moved = [], [], 0
    with DB_LOCK, connect() as c:
        if reassign:
            if not c.execute("SELECT 1 FROM customers WHERE id=? AND "
                             "COALESCE(deleted_at,'')=''", (reassign,)).fetchone():
                return {"ok": False, "message": "目标客户不存在或已被删除"}
        for cid in ids:
            row = c.execute("SELECT company_name FROM customers WHERE id=? AND "
                            "COALESCE(deleted_at,'')=''", (cid,)).fetchone()
            if not row:
                skipped.append({"id": cid, "reason": "客户不存在或已删除"})
                continue
            name = row["company_name"] or ("#%d" % cid)
            if reassign:
                for table in ("inquiries", "documents", "todos", "follow_ups",
                              "projects", "contracts", "finance", "pay_contracts",
                              "activities", "quotations", "ship_tracks", "ship_uploads",
                              "customer_visits", "deals", "samples", "file_index",
                              "ws_notes", "pool_logs"):
                    try:
                        cur = c.execute("UPDATE %s SET customer_id=? WHERE customer_id=?"
                                        % table, (reassign, cid))
                        moved += cur.rowcount or 0
                    except Exception:
                        pass
                try:
                    for lc in c.execute("SELECT id,email FROM customer_contacts WHERE customer_id=?", (cid,)).fetchall():
                        em = (lc["email"] or "").strip().lower()
                        exists = c.execute(
                            "SELECT 1 FROM customer_contacts WHERE customer_id=? AND lower(email)=?",
                            (reassign, em),
                        ).fetchone() if em else None
                        if not exists:
                            c.execute("UPDATE customer_contacts SET customer_id=? WHERE id=?", (reassign, lc["id"]))
                            moved += 1
                except Exception:
                    pass
            c.execute("UPDATE customers SET deleted_at=?, deleted_reason=? WHERE id=?",
                      (now_str(), reason, cid))
            done.append({"id": cid, "name": name})
        c.commit()

    tag = {"empty": "清理空档案", "duplicate": "清理重复客户",
           "invalid": "清理无效客户", "manual": "手动删除"}.get(reason, "删除客户")
    msg = "%s：已归档 %d 个客户档案" % (tag, len(done))
    if moved:
        msg += "，%d 条往来记录已转移到指定客户" % moved
    if skipped:
        msg += "，跳过 %d 个" % len(skipped)
    msg += "（可在「回收站」恢复）"
    try:
        from core import log
        log("INFO", msg)
    except Exception:
        pass
    return {"ok": True, "deleted": done, "skipped": skipped, "moved": moved,
            "message": msg, "undo": {"kind": "customer", "ids": [x["id"] for x in done]}}
