# -*- coding: utf-8 -*-
"""账号与角色（v5.0 第四批）。

默认不启用：没有建任何账号时，系统和以前一样——本机直接用，局域网用访问口令。
建了第一个管理员账号之后：
  · 局域网里的其他电脑必须用「用户名 + 密码」登录，原来的访问口令不再有效；
  · 坐在装软件这台电脑前（本机 127.0.0.1）仍然免登录，视为管理员——避免把自己锁在外面。
角色管的是「能做哪些操作」，不是「能看到哪些客户」：三种角色看到的业务数据是同一份。
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta

ROLES = {"admin": "管理员", "manager": "主管", "sales": "业务员"}
RANK = {"sales": 1, "manager": 2, "admin": 3}
ITER = 200_000
SESSION_DAYS = 14
MAX_FAILS, LOCK_MINUTES = 5, 10
COOKIE = "td_sess"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name TEXT DEFAULT '', role TEXT NOT NULL DEFAULT 'sales', pw_hash TEXT NOT NULL, pw_salt TEXT NOT NULL,
    active INTEGER DEFAULT 1, fails INTEGER DEFAULT 0, locked_until TEXT DEFAULT '',
    created_at TEXT, last_login TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS user_sessions (
    token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, created_at TEXT, expires_at TEXT, ip TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, user_id INTEGER, username TEXT, ip TEXT, action TEXT, detail TEXT DEFAULT '');
"""

# 需要的最低角色：按顺序匹配，先精确、后前缀；没列出来的接口三种角色都能用。
ADMIN_EXACT = {
    "POST /api/settings", "POST /api/access-key", "POST /api/password", "POST /api/reset-cursor",
    "POST /api/test-imap", "POST /api/test-smtp", "POST /api/migrate", "POST /api/payments/seed",
    "POST /api/payments/ai/settings", "POST /api/payments/ai/test", "POST /api/trash/empty",
    "POST /api/trash/purge", "POST /api/customer/cleanup", "GET /api/logs", "GET /api/settings",
    "POST /api/skills/model", "POST /api/skills/model/test", "POST /api/filing/root", "POST /api/filing/office", "POST /api/track/settings", "POST /api/net/settings",
    "POST /api/auth/local-policy",
}
ADMIN_PREFIX = ("/api/backup/", "/api/storage/", "/api/accounts/", "/api/commercial/", "/api/system/update/")
MANAGER_EXACT = {
    "POST /api/customer/merge", "POST /api/dedupe/merge", "POST /api/dedupe/undo", "POST /api/merge/undo",
    "POST /api/documents/delete", "POST /api/payments/delete", "POST /api/node/delete",
    "POST /api/maildigest/rebuild", "POST /api/customer/auto-level", "POST /api/reanalyze",
    "POST /api/skills/custom/save", "POST /api/skills/custom/delete",
    "POST /api/filing/link", "POST /api/filing/project", "POST /api/filing/projects_from_tags",
    "POST /api/customers/discover/apply", "POST /api/customers/excel/commit", "POST /api/customers/imports/undo",
    "POST /api/sea/assign", "POST /api/sea/sweep",
    "POST /api/approvals/decide", "POST /api/approvals/config",
    "GET /api/bi/export.xlsx", "GET /api/samples/export.xlsx", "GET /api/visits/export.xlsx", "GET /api/deals/export.xlsx",
}
MANAGER_PREFIX = ("/api/export/", "/api/ws/category/", "/api/ws/field/", "/api/ops/project/", "/api/ops/projectdoc/")
OPEN_PATHS = {"/api/accounts/me", "/api/accounts/logout", "/api/accounts/my-password", "/api/framework/modules", "/api/brand/public", "/api/brand/logo", "/api/system/version"}   # 登录后人人可用

_cache = {"enabled": None, "sessions": {}}


def _now() -> datetime:
    return datetime.now()


def _ts(d=None) -> str:
    return (d or _now()).strftime("%Y-%m-%d %H:%M:%S")


def ensure(c) -> None:
    c.executescript(SCHEMA)
    cols = {r[1] for r in c.execute("PRAGMA table_info(users)")}
    if "recovery_hash" not in cols:
        c.execute("ALTER TABLE users ADD COLUMN recovery_hash TEXT DEFAULT ''")


def reset_cache() -> None:
    _cache["enabled"] = None
    _cache["sessions"].clear()


def enabled(c) -> bool:
    if _cache["enabled"] is None:
        ensure(c)
        _cache["enabled"] = bool(c.execute("SELECT 1 FROM users WHERE active=1 AND role='admin' LIMIT 1").fetchone())
    return _cache["enabled"]


def required_role(method: str, path: str) -> str:
    if path in OPEN_PATHS:
        return "sales"
    key = method + " " + path
    if key in ADMIN_EXACT or path.startswith(ADMIN_PREFIX):
        return "admin"
    if key in MANAGER_EXACT or path.startswith(MANAGER_PREFIX):
        return "manager"
    return "sales"


def allowed(role: str, method: str, path: str) -> bool:
    return RANK.get(role, 0) >= RANK[required_role(method, path)]


# ---------------- 密码 ----------------
def _hash(pw: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), bytes.fromhex(salt), ITER).hex()


def check_password_rule(pw: str):
    if len(pw or "") < 8:
        return "密码至少 8 位"
    if len(pw) > 128:
        return "密码太长了"
    if pw.isdigit() or pw.isalpha():
        return "密码不能全是数字或全是字母，请混合使用"
    return None


def _public(u) -> dict:
    return {"id": u["id"], "username": u["username"], "name": u["name"] or u["username"], "role": u["role"],
            "role_label": ROLES.get(u["role"], u["role"]), "active": bool(u["active"]),
            "created_at": u["created_at"], "last_login": u["last_login"],
            "locked": bool(u["locked_until"] and u["locked_until"] > _ts())}


LOCAL_ADMIN = {"id": 0, "username": "本机", "name": "本机管理员", "role": "admin", "role_label": "管理员",
               "active": True, "local": True}


# ---------------- 登录与会话 ----------------
def login(c, username: str, password: str, ip: str = "", days: int | None = None) -> dict:
    ensure(c)
    username = (username or "").strip()
    bad = {"ok": False, "message": "用户名或密码不对"}
    u = c.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    if not u:
        _hash(password or "", "00" * 16)          # 用户不存在也算一次，避免从响应快慢猜出有没有这个用户名
        return bad
    if not u["active"]:
        return {"ok": False, "message": "这个账号已停用，请联系管理员"}
    if u["locked_until"] and u["locked_until"] > _ts():
        return {"ok": False, "message": "密码输错次数太多，请 %d 分钟后再试，或请管理员重置密码" % LOCK_MINUTES}
    if not hmac.compare_digest(_hash(password or "", u["pw_salt"]), u["pw_hash"]):
        fails = (u["fails"] or 0) + 1
        lock = _ts(_now() + timedelta(minutes=LOCK_MINUTES)) if fails >= MAX_FAILS else ""
        c.execute("UPDATE users SET fails=?, locked_until=? WHERE id=?", (0 if lock else fails, lock, u["id"]))
        audit(c, u, ip, "登录失败", "已锁定 %d 分钟" % LOCK_MINUTES if lock else "第 %d 次" % fails)
        return bad
    ttl_days = int(days or SESSION_DAYS)
    token = secrets.token_urlsafe(32)
    c.execute("INSERT INTO user_sessions(token_hash,user_id,created_at,expires_at,ip) VALUES(?,?,?,?,?)",
              (hashlib.sha256(token.encode()).hexdigest(), u["id"], _ts(),
               _ts(_now() + timedelta(days=ttl_days)), ip))
    c.execute("UPDATE users SET fails=0, locked_until='', last_login=? WHERE id=?", (_ts(), u["id"]))
    c.execute("DELETE FROM user_sessions WHERE expires_at<?", (_ts(),))
    audit(c, u, ip, "登录")
    return {"ok": True, "token": token, "days": ttl_days, "user": _public(u)}


def user_for_token(c, token: str):
    if not token:
        return None
    th = hashlib.sha256(token.encode()).hexdigest()
    hit = _cache["sessions"].get(th)
    if hit and hit[1] > _ts():
        return hit[0]
    r = c.execute("SELECT u.* FROM user_sessions s JOIN users u ON u.id=s.user_id "
                  "WHERE s.token_hash=? AND s.expires_at>? AND u.active=1", (th, _ts())).fetchone()
    if not r:
        _cache["sessions"].pop(th, None)
        return None
    user = _public(r)
    _cache["sessions"][th] = (user, _ts(_now() + timedelta(seconds=30)))     # 30 秒内不重复查库
    return user


def logout(c, token: str) -> dict:
    if token:
        c.execute("DELETE FROM user_sessions WHERE token_hash=?", (hashlib.sha256(token.encode()).hexdigest(),))
    _cache["sessions"].clear()
    return {"ok": True}


def _drop_sessions(c, user_id) -> None:
    c.execute("DELETE FROM user_sessions WHERE user_id=?", (user_id,))
    _cache["sessions"].clear()


def _norm_recovery(code: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (code or "").strip().upper())


def generate_recovery_code(c, user_id: int) -> str:
    ensure(c)
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    seg = lambda n: "".join(secrets.choice(alphabet) for _ in range(n))
    code = "REC-%s-%s-%s" % (seg(4), seg(4), seg(4))
    rh = hashlib.sha256(_norm_recovery(code).encode("utf-8")).hexdigest()
    c.execute("UPDATE users SET recovery_hash=? WHERE id=?", (rh, int(user_id)))
    return code


def recover_password(c, username: str, recovery_code: str, new_password: str, ip: str = "") -> dict:
    ensure(c)
    uname = (username or "").strip()
    u = c.execute("SELECT * FROM users WHERE username=?", (uname,)).fetchone()
    if not u or not u["active"]:
        return {"ok": False, "message": "账号不存在或已停用"}
    stored = str(u["recovery_hash"] or "").strip()
    if not stored:
        return {"ok": False, "message": "该账号尚未生成离线恢复码，请联系管理员重置密码"}
    cand = hashlib.sha256(_norm_recovery(recovery_code).encode("utf-8")).hexdigest()
    if not hmac.compare_digest(cand, stored):
        audit(c, u, ip, "恢复码校验失败")
        return {"ok": False, "message": "恢复码不正确，请核对后重试"}
    err = check_password_rule(new_password or "")
    if err:
        return {"ok": False, "message": err}
    salt = secrets.token_hex(16)
    c.execute("UPDATE users SET pw_hash=?, pw_salt=?, fails=0, locked_until='' WHERE id=?",
              (_hash(new_password, salt), salt, u["id"]))
    _drop_sessions(c, u["id"])
    next_code = generate_recovery_code(c, u["id"])
    audit(c, u, ip, "恢复码重置密码", u["username"])
    return {
        "ok": True,
        "recovery_code": next_code,
        "message": "密码已通过离线恢复码重置，请使用新密码登录，并妥善保存新的恢复码",
    }


# ---------------- 账号管理 ----------------
def list_users(c) -> dict:
    ensure(c)
    return {"ok": True, "enabled": enabled(c), "roles": ROLES,
            "users": [_public(u) for u in c.execute("SELECT * FROM users ORDER BY active DESC, id")]}


def _admin_count(c, exclude_id=0) -> int:
    return c.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND active=1 AND id<>?", (exclude_id,)).fetchone()[0]


def save_user(c, p: dict, actor=None, ip="") -> dict:
    ensure(c)
    uid = int(p.get("id") or 0)
    username = (p.get("username") or "").strip()
    name = (p.get("name") or "").strip()[:30]
    role = p.get("role") if p.get("role") in ROLES else "sales"
    first = not c.execute("SELECT 1 FROM users LIMIT 1").fetchone()
    if first:
        role = "admin"                                  # 第一个账号必须是管理员
    recovery_code = ""
    if uid:
        u = c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        if not u:
            return {"ok": False, "message": "没有找到这个账号"}
        active = 1 if p.get("active", u["active"]) else 0
        if u["role"] == "admin" and u["active"] and (role != "admin" or not active) and _admin_count(c, uid) == 0:
            return {"ok": False, "message": "至少要保留一个可用的管理员账号"}
        c.execute("UPDATE users SET name=?, role=?, active=? WHERE id=?", (name or u["name"], role, active, uid))
        if not active or role != u["role"]:
            _drop_sessions(c, uid)                      # 停用或改角色后，让对方重新登录
        audit(c, actor, ip, "修改账号", "%s → %s%s" % (u["username"], ROLES[role], "" if active else "（停用）"))
    else:
        if not re.fullmatch(r"[A-Za-z0-9_.\-一-鿿]{2,20}", username):
            return {"ok": False, "message": "用户名 2–20 位，可以用字母、数字、中文、下划线"}
        if c.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
            return {"ok": False, "message": "用户名「%s」已经有人用了" % username}
        err = check_password_rule(p.get("password") or "")
        if err:
            return {"ok": False, "message": err}
        if not first:
            try:
                import commercial
                st = commercial.license_status(c)
                if st["active_users"] >= st["max_seats"]:
                    return {"ok": False, "message": "当前%s最多支持 %d 个有效账号坐席，请在「商业部署与授权」升级授权码" % (st["edition_label"], st["max_seats"])}
            except Exception:
                pass
        salt = secrets.token_hex(16)
        uid = c.execute("INSERT INTO users(username,name,role,pw_hash,pw_salt,created_at) VALUES(?,?,?,?,?,?)",
                        (username, name or username, role, _hash(p["password"], salt), salt, _ts())).lastrowid
        if first or role == "admin":
            recovery_code = generate_recovery_code(c, uid)
        audit(c, actor, ip, "新建账号", "%s（%s）" % (username, ROLES[role]))
    reset_cache()
    out = {"ok": True, "id": uid, "first": first,
           "message": "已启用账号登录。局域网里的其他电脑现在要用用户名和密码登录，原来的访问口令不再有效。" if first else "已保存"}
    if recovery_code:
        out["recovery_code"] = recovery_code
    return out


def set_password(c, p: dict, actor=None, ip="") -> dict:
    """管理员重置别人的密码。"""
    u = c.execute("SELECT * FROM users WHERE id=?", (int(p.get("id") or 0),)).fetchone()
    if not u:
        return {"ok": False, "message": "没有找到这个账号"}
    err = check_password_rule(p.get("password") or "")
    if err:
        return {"ok": False, "message": err}
    salt = secrets.token_hex(16)
    c.execute("UPDATE users SET pw_hash=?, pw_salt=?, fails=0, locked_until='' WHERE id=?",
              (_hash(p["password"], salt), salt, u["id"]))
    _drop_sessions(c, u["id"])
    audit(c, actor, ip, "重置密码", u["username"])
    return {"ok": True, "message": "密码已重置，%s 需要用新密码重新登录" % u["username"]}


def change_my_password(c, user: dict, p: dict, ip="") -> dict:
    if not user or not user.get("id"):
        return {"ok": False, "message": "本机免登录状态下没有密码可改；要改某个账号的密码，请在账号列表里点「重置密码」"}
    u = c.execute("SELECT * FROM users WHERE id=?", (user["id"],)).fetchone()
    if not hmac.compare_digest(_hash(p.get("old") or "", u["pw_salt"]), u["pw_hash"]):
        return {"ok": False, "message": "原密码不对"}
    err = check_password_rule(p.get("password") or "")
    if err:
        return {"ok": False, "message": err}
    salt = secrets.token_hex(16)
    c.execute("UPDATE users SET pw_hash=?, pw_salt=? WHERE id=?", (_hash(p["password"], salt), salt, u["id"]))
    audit(c, user, ip, "修改自己的密码")
    return {"ok": True, "message": "密码已修改"}


def disable_all(c, actor=None, ip="") -> dict:
    """关闭账号登录，回到访问口令方式。账号本身保留（全部停用），以后可以再启用。"""
    c.execute("UPDATE users SET active=0")
    c.execute("DELETE FROM user_sessions")
    audit(c, actor, ip, "关闭账号登录")
    reset_cache()
    return {"ok": True, "message": "已关闭账号登录，局域网访问恢复为使用访问口令"}


# ---------------- 操作记录 ----------------
def audit(c, user, ip, action, detail="") -> None:
    try:
        uid = (user["id"] if user else None)
        uname = (user["username"] if user else "") or ""
        c.execute("INSERT INTO audit_log(ts,user_id,username,ip,action,detail) VALUES(?,?,?,?,?,?)",
                  (_ts(), uid, uname, ip or "", action, (detail or "")[:300]))
    except Exception:
        pass


AUDIT_NAMES = {
    "/api/customer/add": "新建客户", "/api/customer/update": "修改客户", "/api/customer/merge": "合并客户",
    "/api/customer/cleanup": "清理客户", "/api/dedupe/merge": "合并重复客户", "/api/merge/undo": "撤销合并",
    "/api/payments/contract": "保存合同", "/api/ops/contract/new": "新建合同", "/api/ops/project/delete": "删除项目",
    "/api/ops/project/merge": "合并项目", "/api/ops/projectdoc/delete": "删除项目文档", "/api/payments/batch": "保存收款批次", "/api/payments/receipt": "登记收款",
    "/api/payments/delete": "删除合同/收款记录", "/api/payments/shipping": "更新出运进度",
    "/api/documents/upload": "上传文档", "/api/docs/upload": "上传文档", "/api/documents/delete": "删除文档",
    "/api/compose/send": "发送邮件", "/api/settings": "修改系统设置", "/api/backup/run": "执行备份",
    "/api/backup/restore": "恢复备份", "/api/trash/empty": "清空回收站", "/api/trash/purge": "彻底删除",
    "/api/ws/category/save": "保存客户分类", "/api/ws/category/delete": "删除客户分类",
    "/api/ws/field/save": "保存自定义字段", "/api/ws/field/delete": "删除自定义字段",
    "/api/skills/run": "运行技能", "/api/filing/upload": "上传到客户文件夹", "/api/filing/scan": "扫描客户文件夹",
    "/api/filing/project": "保存项目编号", "/api/filing/projects_from_tags": "按标签建项目", "/api/filing/file": "改文件归属",
    "/api/filing/link": "关联客户文件夹", "/api/filing/root": "设置客户文件夹根目录", "/api/filing/office": "修改 OnlyOffice 设置", "/api/filing/ai_read": "让 AI 读文件", "/api/skills/model": "修改模型设置", "/api/access-key": "修改访问口令",
    "/api/approvals/decide": "报价特价审批", "/api/samples/save": "登记客户寄样", "/api/samples/delete": "删除寄样记录",
    "/api/visits/save": "登记客户拜访", "/api/visits/delete": "删除拜访记录",
}


def audit_request(c, user, ip, path, body) -> None:
    """只记要紧的操作（上表），不记每一次点击。"""
    name = AUDIT_NAMES.get(path)
    if not name:
        return
    b = body if isinstance(body, dict) else {}
    hint = b.get("company_name") or b.get("contract_no") or b.get("title") or b.get("name") or b.get("skill") or ""
    ref = b.get("id") or b.get("customer_id") or b.get("contract_id") or ""
    audit(c, user, ip, name, ("%s %s" % (hint, ("#%s" % ref) if ref else "")).strip())


def audit_list(c, limit=200) -> dict:
    ensure(c)
    return {"ok": True, "items": [dict(r) for r in c.execute(
        "SELECT ts,username,ip,action,detail FROM audit_log ORDER BY id DESC LIMIT ?", (int(limit),))]}


def me(c, user, require_local_login: bool = False) -> dict:
    on = enabled(c)
    user = user or LOCAL_ADMIN
    role = user["role"]
    return {"ok": True, "accounts_enabled": on, "require_local_login": bool(require_local_login),
            "user": user, "roles": ROLES,
            "can": {"admin": RANK[role] >= 3, "manager": RANK[role] >= 2}}
