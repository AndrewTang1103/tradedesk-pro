# -*- coding: utf-8 -*-
"""外贸工作台 Pro · 多业务员数据隔离与客户公海池引擎。"""
from __future__ import annotations

from datetime import datetime

import commercial

SCHEMA = """
CREATE TABLE IF NOT EXISTS pool_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT,
    customer_id INTEGER,
    company_name TEXT DEFAULT '',
    action TEXT DEFAULT '',
    from_owner TEXT DEFAULT '',
    to_owner TEXT DEFAULT '',
    actor TEXT DEFAULT '',
    reason TEXT DEFAULT ''
);
"""


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def ensure(c) -> None:
    c.executescript(SCHEMA)
    cols = {r[1] for r in c.execute("PRAGMA table_info(customers)")}
    for name, col_def in (
        ("owner_id", "INTEGER DEFAULT 0"),
        ("pool_status", "TEXT DEFAULT 'private'"),
        ("pool_updated_at", "TEXT DEFAULT ''"),
        ("pool_reason", "TEXT DEFAULT ''"),
    ):
        if name not in cols:
            c.execute("ALTER TABLE customers ADD COLUMN %s %s" % (name, col_def))


def isolation_active(cfg: dict, user: dict | None) -> bool:
    if not commercial.get_plugins(cfg).get("data_isolation", True):
        return False
    if not user or user.get("local"):
        return False
    return user.get("role") == "sales"


def customer_scope_sql(cfg: dict, user: dict | None, alias: str = "cu") -> tuple[str, list]:
    if not isolation_active(cfg, user):
        return "", []
    uid = int(user.get("id") or 0)
    uname = str(user.get("username") or "").strip().lower()
    dname = str(user.get("name") or uname).strip().lower()
    sql = (
        "(COALESCE(%s.pool_status,'private')!='public_sea' AND "
        "(%s.owner_id=? OR LOWER(COALESCE(%s.owner,'')) IN (?, ?)))"
    ) % (alias, alias, alias)
    return sql, [uid, uname, dname]


def can_access_customer(c, cfg: dict, user: dict | None, cid: int) -> bool:
    ensure(c)
    if not isolation_active(cfg, user):
        return True
    row = c.execute(
        "SELECT id, owner_id, owner, COALESCE(pool_status,'private') AS pool_status "
        "FROM customers WHERE id=?",
        (int(cid),),
    ).fetchone()
    if not row:
        return True
    if row["pool_status"] == "public_sea":
        return True
    uid = int(user.get("id") or 0)
    uname = str(user.get("username") or "").strip().lower()
    dname = str(user.get("name") or uname).strip().lower()
    cur_owner = str(row["owner"] or "").strip().lower()
    return int(row["owner_id"] or 0) == uid or cur_owner in (uname, dname)


def check_collision(c, company_name: str, email: str = "") -> dict | None:
    ensure(c)
    comp = (company_name or "").strip()
    mail = (email or "").strip().lower()
    if comp:
        r = c.execute(
            "SELECT id, company_name, email, owner, owner_id, COALESCE(pool_status,'private') AS pool_status "
            "FROM customers WHERE COALESCE(deleted_at,'')='' AND COALESCE(merged_into,0)=0 "
            "AND LOWER(TRIM(company_name))=LOWER(?)",
            (comp,),
        ).fetchone()
        if r:
            return dict(r)
    if mail:
        r = c.execute(
            "SELECT id, company_name, email, owner, owner_id, COALESCE(pool_status,'private') AS pool_status "
            "FROM customers WHERE COALESCE(deleted_at,'')='' AND COALESCE(merged_into,0)=0 "
            "AND LOWER(TRIM(email))=?",
            (mail,),
        ).fetchone()
        if r:
            return dict(r)
    return None


def _log(c, cid: int, company_name: str, action: str, from_owner: str, to_owner: str, actor: str, reason: str = "") -> None:
    c.execute(
        "INSERT INTO pool_logs(ts,customer_id,company_name,action,from_owner,to_owner,actor,reason) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (_now(), cid, company_name or "", action, from_owner or "", to_owner or "", actor or "", (reason or "")[:200]),
    )


def list_sea(c, cfg: dict, user: dict | None, q: str = "") -> dict:
    ensure(c)
    pl = commercial.get_plugins(cfg)
    days = int(pl.get("sea_inactive_days") or 30)
    kw = "%" + (q or "").strip() + "%"
    base_filter = "COALESCE(cu.deleted_at,'')='' AND COALESCE(cu.merged_into,0)=0"

    sea_sql = (
        "SELECT cu.id, cu.company_name, cu.contact_person, cu.email, cu.country, "
        "COALESCE(cu.importance,'B') AS importance, COALESCE(cu.stage,'lead') AS stage, "
        "cu.last_inquiry_at, cu.pool_updated_at, cu.pool_reason, "
        "COALESCE(cu.pool_status,'private') AS pool_status, cu.owner_id, cu.owner, "
        "(SELECT COUNT(*) FROM inquiries i WHERE i.customer_id=cu.id) AS inquiry_count "
        "FROM customers cu WHERE " + base_filter +
        " AND (COALESCE(cu.pool_status,'private')='public_sea' OR (COALESCE(cu.owner_id,0)=0 AND COALESCE(cu.owner,'')=''))"
    )
    args = []
    if kw.strip("%"):
        sea_sql += " AND (cu.company_name LIKE ? OR cu.contact_person LIKE ? OR cu.email LIKE ? OR cu.country LIKE ?)"
        args += [kw] * 4
    sea_sql += " ORDER BY CASE WHEN cu.pool_updated_at<>'' THEN cu.pool_updated_at ELSE cu.created_at END DESC LIMIT 200"
    sea_items = [dict(r) for r in c.execute(sea_sql, args)]

    stale_sql = (
        "SELECT cu.id, cu.company_name, cu.contact_person, cu.country, cu.owner, cu.owner_id, "
        "COALESCE(cu.importance,'B') AS importance, COALESCE(cu.stage,'lead') AS stage, "
        "COALESCE((SELECT MAX(a.ts) FROM activities a WHERE a.customer_id=cu.id), cu.last_inquiry_at, cu.created_at, '') AS last_act "
        "FROM customers cu WHERE " + base_filter +
        " AND COALESCE(cu.pool_status,'private')='private' "
        "AND (COALESCE(cu.owner_id,0)>0 OR COALESCE(cu.owner,'')<>'') "
        "AND COALESCE(cu.stage,'lead') NOT IN ('won','closed','signed') "
        "AND COALESCE((SELECT MAX(a.ts) FROM activities a WHERE a.customer_id=cu.id), cu.last_inquiry_at, cu.created_at, '') < date('now','localtime',?) "
        "AND cu.id NOT IN (SELECT pc.customer_id FROM pay_contracts pc WHERE COALESCE(pc.deleted_at,'')='' "
        "AND COALESCE(pc.original_value,0) > COALESCE((SELECT SUM(r.amount) FROM pay_receipts r WHERE r.contract_id=pc.id),0) + 0.005)"
    )
    stale_args = ["-%d days" % days]
    if isolation_active(cfg, user):
        uid = int(user.get("id") or 0)
        uname = str(user.get("username") or "").strip().lower()
        dname = str(user.get("name") or uname).strip().lower()
        stale_sql += " AND (cu.owner_id=? OR LOWER(COALESCE(cu.owner,'')) IN (?, ?))"
        stale_args += [uid, uname, dname]
    stale_sql += " ORDER BY last_act ASC LIMIT 120"
    overdue_items = [dict(r) for r in c.execute(stale_sql, stale_args)]

    team_rows = [
        dict(r) for r in c.execute(
            "SELECT COALESCE(NULLIF(cu.owner,''),'未分配') AS owner_name, COUNT(*) AS n "
            "FROM customers cu WHERE " + base_filter +
            " AND COALESCE(cu.pool_status,'private')='private' AND (COALESCE(cu.owner_id,0)>0 OR COALESCE(cu.owner,'')<>'') "
            "GROUP BY owner_name ORDER BY n DESC"
        )
    ]
    users = [
        dict(r) for r in c.execute(
            "SELECT id, username, COALESCE(NULLIF(name,''), username) AS name, role "
            "FROM users WHERE active=1 ORDER BY id"
        )
    ]
    logs = [dict(r) for r in c.execute("SELECT * FROM pool_logs ORDER BY id DESC LIMIT 60")]
    private_total = sum(r["n"] for r in team_rows)

    return {
        "ok": True,
        "isolation_enabled": bool(pl.get("data_isolation", True)),
        "sea_inactive_days": days,
        "sea_max_private": int(pl.get("sea_max_private") or 200),
        "sea_count": len(sea_items),
        "overdue_count": len(overdue_items),
        "private_total": private_total,
        "sea_items": sea_items,
        "overdue_items": overdue_items,
        "team_stats": team_rows,
        "users": users,
        "logs": logs,
    }


def claim(c, cfg: dict, user: dict | None, cid: int) -> dict:
    ensure(c)
    u = user or {"id": 0, "username": "本机", "name": "本机管理员", "role": "admin"}
    row = c.execute(
        "SELECT id, company_name, owner_id, owner, COALESCE(pool_status,'private') AS pool_status "
        "FROM customers WHERE id=? AND COALESCE(deleted_at,'')=''",
        (int(cid),),
    ).fetchone()
    if not row:
        return {"ok": False, "message": "未找到该客户"}
    if row["pool_status"] == "private" and (int(row["owner_id"] or 0) > 0 or str(row["owner"] or "").strip()):
        return {"ok": False, "message": "该客户已在「%s」私海中，无法直接认领" % (row["owner"] or "其他业务员")}

    uid = int(u.get("id") or 0)
    uname = str(u.get("name") or u.get("username") or "本机管理员")
    max_priv = int(commercial.get_plugins(cfg).get("sea_max_private") or 200)
    if uid > 0:
        cur_cnt = c.execute(
            "SELECT COUNT(*) FROM customers WHERE owner_id=? AND COALESCE(pool_status,'private')='private' "
            "AND COALESCE(deleted_at,'')='' AND COALESCE(merged_into,0)=0",
            (uid,),
        ).fetchone()[0]
        if cur_cnt >= max_priv:
            return {"ok": False, "message": "您的私海客户已达上限（%d 家），请先释放无意向客户回公海" % max_priv}

    c.execute(
        "UPDATE customers SET owner_id=?, owner=?, pool_status='private', pool_updated_at=?, pool_reason='' WHERE id=?",
        (uid, uname, _now(), row["id"]),
    )
    _log(c, row["id"], row["company_name"], "公海认领", row["owner"] or "公海池", uname, uname, "业务员主动认领")
    return {"ok": True, "message": "已认领「%s」到您名下" % row["company_name"]}


def release(c, cfg: dict, user: dict | None, cid: int, reason: str = "") -> dict:
    ensure(c)
    u = user or {"id": 0, "username": "本机", "name": "本机管理员", "role": "admin"}
    row = c.execute(
        "SELECT id, company_name, owner_id, owner, COALESCE(pool_status,'private') AS pool_status "
        "FROM customers WHERE id=? AND COALESCE(deleted_at,'')=''",
        (int(cid),),
    ).fetchone()
    if not row:
        return {"ok": False, "message": "未找到该客户"}
    if not can_access_customer(c, cfg, u, int(cid)):
        return {"ok": False, "message": "只能释放自己名下的客户"}
    prev = row["owner"] or "私海"
    actor = str(u.get("name") or u.get("username") or "管理员")
    why = (reason or "主动释放回公海").strip()
    c.execute(
        "UPDATE customers SET owner_id=0, owner='', pool_status='public_sea', pool_updated_at=?, pool_reason=? WHERE id=?",
        (_now(), why, row["id"]),
    )
    _log(c, row["id"], row["company_name"], "退回公海", prev, "公海池", actor, why)
    return {"ok": True, "message": "已将「%s」放入公海池" % row["company_name"]}


def assign(c, cfg: dict, actor: dict | None, cid: int, target_user_id: int, reason: str = "") -> dict:
    ensure(c)
    act_name = str((actor or {}).get("name") or (actor or {}).get("username") or "管理员")
    row = c.execute("SELECT id, company_name, owner FROM customers WHERE id=? AND COALESCE(deleted_at,'')=''", (int(cid),)).fetchone()
    if not row:
        return {"ok": False, "message": "未找到该客户"}
    tu = c.execute("SELECT id, username, COALESCE(NULLIF(name,''), username) AS name FROM users WHERE id=? AND active=1", (int(target_user_id),)).fetchone()
    if not tu:
        return {"ok": False, "message": "目标业务员账号不存在或已停用"}
    c.execute(
        "UPDATE customers SET owner_id=?, owner=?, pool_status='private', pool_updated_at=?, pool_reason='' WHERE id=?",
        (tu["id"], tu["name"], _now(), row["id"]),
    )
    _log(c, row["id"], row["company_name"], "主管指派", row["owner"] or "公海池", tu["name"], act_name, reason or "主管分配客户")
    return {"ok": True, "message": "已将「%s」指派给 %s" % (row["company_name"], tu["name"])}


def sweep_inactive(c, cfg: dict, actor: dict | None, days: int | None = None) -> dict:
    ensure(c)
    act_name = str((actor or {}).get("name") or (actor or {}).get("username") or "管理员")
    d = int(days or commercial.get_plugins(cfg).get("sea_inactive_days") or 30)
    data = list_sea(c, cfg, actor)
    rows = data["overdue_items"]
    names = []
    for r in rows:
        c.execute(
            "UPDATE customers SET owner_id=0, owner='', pool_status='public_sea', pool_updated_at=?, pool_reason=? WHERE id=?",
            (_now(), "超过 %d 天未跟进自动回收" % d, r["id"]),
        )
        _log(c, r["id"], r["company_name"], "超期回收", r.get("owner") or "私海", "公海池", act_name, "超 %d 天未跟进" % d)
        names.append(r["company_name"])
    return {"ok": True, "swept": len(names), "names": names, "message": "已将 %d 家超期未跟进客户回收至公海池" % len(names)}
