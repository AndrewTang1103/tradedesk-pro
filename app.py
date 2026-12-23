# -*- coding: utf-8 -*-
"""InquiryCRM 本地 Web 服务：API + 静态页面 + 后台定时同步 / 每日待办整理。

默认只监听 127.0.0.1；用「启动-局域网.bat」或 --lan 参数可监听 0.0.0.0，
此时会强制启用访问口令，局域网内其他设备需输入口令才能读取数据。
"""
from __future__ import annotations

import base64
import csv
import hashlib
import hmac
import io
import json
import mimetypes
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import webbrowser
from datetime import datetime, timedelta
import socketserver
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

from core import (APP_VERSION, ATT_DIR, BASE, CONFIG_PATH, DB_LOCK, DB_PATH, EML_DIR,
                  ENTITY_LABEL, IMPORTANCE, STAGE_LABEL, WEB_DIR, connect,
                  extract_fields, get_state, has_password, init_db,
                  load_config, log, match_or_create_customer, now_str,
                  save_config, score_inquiry, set_password, set_state)
import backup
import compose
import cust_clean
import doc_tree
import documents
import framework
import geo
import entity
import knowledge
import maildigest_api
import notifier
import today
import receivable
import workspace
import accounts
import commercial
import updater
import crm_m2
import sea
import skills
import ops
import filing
import filing_extract
import office_preview
import office_online
import earth
import tracking
import cust_intake
import netfix
import contextlib
import parser as doc_parser
import payment
import payment_ai
import preview
import trash
import rebuild_maildigest
import storage
import voice_asr
from migrate import import_legacy
from sources import get_status, run_sync, scheduler, test_imap
from todo import (PRIORITY_LABEL, TODO_STATUS_LABEL, build_daily, build_ics,
                  daily_scheduler, get_digest, refresh_suggestions, summarize,
                  sync_sent_local)
from xlsx import build_xlsx

PORT = 8765
FONT_TYPES = {".otf": "font/otf", ".ttf": "font/ttf", ".woff": "font/woff", ".woff2": "font/woff2"}
BIND = "127.0.0.1"
# 公司维度去重：已合并的旧记录只留作审计/撤销，不进入任何业务展示口径
ACTIVE_CUSTOMER = ("(merged_into IS NULL OR merged_into=0) "
                   "AND COALESCE(deleted_at,'')=''")
ACCESS_HASH = ""          # 局域网模式下的访问口令哈希
LAN_URL = ""
_SHOW_WINDOW_CB = None


def register_window_show(cb) -> None:
    """由桌面原生壳（launcher.py / pywebview）注册唤醒主窗口回调。"""
    global _SHOW_WINDOW_CB
    _SHOW_WINDOW_CB = cb


def key_hash(key: str) -> str:
    return hashlib.sha256(("InquiryCRM::" + key).encode("utf-8")).hexdigest()


def lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("223.5.5.5", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:
            return "127.0.0.1"


def ensure_access_key(cfg: dict, lan: bool) -> None:
    """局域网模式必须设口令；首次运行自动生成并写到「访问口令.txt」。"""
    global ACCESS_HASH, LAN_URL
    net = cfg.setdefault("network", {})
    if not lan:
        ACCESS_HASH = ""
        LAN_URL = ""
        return
    key_file = BASE / "访问口令.txt"
    if not net.get("access_key_hash"):
        key = secrets.token_hex(4)
        net["access_key_hash"] = key_hash(key)
        save_config(cfg)
        key_file.write_text(
            "InquiryCRM 局域网访问口令：%s\n"
            "局域网地址：http://%s:%s/\n"
            "本机访问：http://127.0.0.1:%s/ （本机免口令）\n"
            "如需修改口令，请在本机打开「系统设置 → 网络与访问」。\n"
            % (key, lan_ip(), PORT, PORT), encoding="utf-8")
        print("已生成局域网访问口令：%s（同时写入 访问口令.txt）" % key)
    else:
        if key_file.exists():
            print("局域网访问口令见：%s" % key_file)
    ACCESS_HASH = net.get("access_key_hash", "")
    LAN_URL = "http://%s:%s/" % (lan_ip(), PORT)


@contextlib.contextmanager
def locked_db():
    with DB_LOCK, connect() as c:
        yield c


def is_local(handler) -> bool:
    return (handler.client_address[0] or "") in ("127.0.0.1", "::1")


def user_login_page(error: str = "", ctx: dict | None = None) -> str:
    """启用账号或访问登录页时渲染独立账号密码登录门户。"""
    import html as _html
    tpl_path = WEB_DIR / "login.html"
    if tpl_path.exists():
        html_txt = tpl_path.read_text(encoding="utf-8")
        ctx_json = json.dumps(ctx or {}, ensure_ascii=False).replace("</", "<\\/")
        return html_txt.replace("__ERROR__", _html.escape(error or "")).replace("__CTX_JSON__", ctx_json)
    page = LOGIN_PAGE.replace("InquiryCRM · 访问验证", "外贸工作台 · 登录").replace("<h1>InquiryCRM</h1>", "<h1>外贸工作台</h1>")
    page = re.sub(r"<p>.*?</p>", "<p>请用管理员分配给你的账号登录。忘记密码请联系管理员重置。</p>", page, count=1, flags=re.S)
    page = page.replace('<input name="key" type="password" placeholder="访问口令" autofocus autocomplete="off">',
                        '<input name="username" placeholder="用户名" autofocus autocomplete="username" required>'
                        '<input name="password" type="password" placeholder="密码" autocomplete="current-password" required>')
    page = page.replace("进入系统", "登录")
    return page.replace("__ERROR__", _html.escape(error or ""))


LOGIN_PAGE = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><link rel="stylesheet" href="/static/fonts/fonts.css">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>InquiryCRM · 访问验证</title><style>
*{box-sizing:border-box}
body{margin:0;min-height:100vh;display:grid;place-items:center;background:#0b0f19;
font:14px/1.6 "TD Inter","TD Sans SC","Microsoft YaHei","Segoe UI",sans-serif;color:#f5f5f7;overflow:hidden}
.lg-mesh{position:fixed;inset:0;width:100%;height:100%;pointer-events:none;color:rgba(148,163,184,.08)}
.box{position:relative;z-index:2;width:min(420px,92vw);background:#121826;border:1px solid rgba(255,255,255,.1);
border-radius:20px;padding:34px 30px;box-shadow:0 28px 72px -18px rgba(0,0,0,.78)}
.badge{display:inline-block;padding:3px 10px;border-radius:999px;background:rgba(41,151,255,.16);
color:#60a5fa;font-size:11.5px;font-weight:600;margin-bottom:14px}
h1{font-size:22px;font-weight:700;letter-spacing:-.02em;margin:0 0 8px;color:#fff}
p{color:#94a3b8;font-size:13px;line-height:1.6;margin:0 0 22px}
input{width:100%;height:42px;padding:0 14px;border:1px solid rgba(255,255,255,.14);background:#0b101b;
color:#fff;border-radius:10px;font:inherit;margin-bottom:14px}
input:focus{outline:2px solid #2997ff;outline-offset:1px;border-color:#2997ff}
button{width:100%;height:42px;border:0;border-radius:999px;background:#0071e3;color:#fff;
font-size:14px;font-weight:600;cursor:pointer;font-family:inherit}
button:hover{background:#147ce5}
.err{color:#ff6961;font-size:12.5px;margin-top:12px;min-height:18px}
</style></head><body>
<svg class="lg-mesh" aria-hidden="true"><defs><pattern id="m" width="44" height="44" patternUnits="userSpaceOnUse"><path d="M 44 0 L 0 0 0 44" fill="none" stroke="currentColor" stroke-width="1"/></pattern></defs><rect width="100%" height="100%" fill="url(#m)"/></svg>
<form class="box" method="post" action="/api/login-form">
<span class="badge">外贸工作台 Pro · 局域网安全验证</span>
<h1>外贸工作台 Pro</h1><p>这台设备需要通过访问口令才能查看客户与邮件数据。口令见程序目录下的「访问口令.txt」。</p>
<input name="key" type="password" placeholder="访问口令" autofocus autocomplete="off">
<button type="submit">进入系统</button><div class="err">__ERROR__</div></form></body></html>"""


def reanalyze() -> dict:
    """按当前规则重算已归档邮件的抽取字段与询盘判定，不重新下载附件。"""
    cfg = load_config()
    rules = cfg.get("rules", {})
    threshold = int(rules.get("threshold", 5))
    with DB_LOCK, connect() as c:
        rows = c.execute("SELECT * FROM inquiries").fetchall()
        flipped = 0
        for r in rows:
            info = extract_fields(r["subject"], r["body_text"], r["from_name"],
                                  r["from_email"], r["folder"], rules)
            score, hits = score_inquiry(r["subject"], r["body_text"], r["from_email"],
                                        rules, bool(c.execute(
                                            "SELECT 1 FROM attachments WHERE inquiry_id=? LIMIT 1",
                                            (r["id"],)).fetchone()))
            flag = 1 if score >= threshold else 0
            status = r["status"]
            if flag != r["is_inquiry"]:
                status = "new" if flag else "archived"
                flipped += 1
            cid = r["customer_id"]
            if flag and not cid:
                cid = match_or_create_customer(c, info, {
                    "from_email": r["from_email"], "received_at": r["received_at"],
                    "source": r["source"]})
            c.execute("UPDATE inquiries SET company=?,country=?,phone=?,products=?,"
                      "score=?,hits=?,is_inquiry=?,status=?,customer_id=? WHERE id=?",
                      (info["company"], info["country"], info["phone"], info["products"],
                       score, ", ".join(hits), flag, status, cid, r["id"]))
        # 自动建档客户的名称 / 国家按关联询盘众数刷新
        for cu in c.execute("SELECT id,company_name FROM customers "
                            "WHERE source NOT IN ('legacy','manual')").fetchall():
            names = [x[0] for x in c.execute(
                "SELECT company FROM inquiries WHERE customer_id=? AND company<>''",
                (cu["id"],)) if x[0]]
            if names:
                best = max(set(names), key=names.count)
                if best != cu["company_name"] and not c.execute(
                        "SELECT 1 FROM customers WHERE company_name=? AND id<>?",
                        (best, cu["id"])).fetchone():
                    c.execute("UPDATE customers SET company_name=? WHERE id=?",
                              (best[:120], cu["id"]))
            top = c.execute("SELECT country FROM inquiries WHERE customer_id=? "
                            "AND country<>'' GROUP BY country "
                            "ORDER BY COUNT(*) DESC LIMIT 1", (cu["id"],)).fetchone()
            if top:
                c.execute("UPDATE customers SET country=? WHERE id=?",
                          (top[0], cu["id"]))
    msg = "已按当前规则重新识别 %d 封邮件，%d 封询盘判定发生变化" % (len(rows), flipped)
    log("INFO", msg)
    return {"ok": True, "message": msg}


def _json_default(o):
    return str(o)


def len_items_total(items) -> int:
    return sum(int(x.get("count") or 0) for x in (items or []))


def _attach_doc_tree(uploaded: dict, payload: dict | None = None) -> dict:
    """上传完成后同步解析并生成知识树分支。

    只读刚上传的文本（落盘时就抽过），失败不影响上传本身：
    资料归档是主流程，知识树是增值流程。
    """
    try:
        cfg = load_config().get("todo", {})
        if not cfg.get("auto_tree", True):
            return {"ok": False, "skipped": True, "message": "已关闭自动生成知识树"}
        payload = payload or {}
        pid = int(payload.get("project_id") or uploaded.get("project_id") or 0)
        doc_id = int(uploaded.get("id") or 0)
        if not doc_id:
            return {"ok": False, "skipped": True, "message": "文档入库失败"}
        if not pid:
            return {"ok": False, "skipped": True,
                    "message": "未关联项目，未生成知识树（上传时在「关联项目」里选一个即可）"}
        # upload_one 不返回路径，按 id 取回来，避免把整段文本塞进响应
        text_path = uploaded.get("text_path") or ""
        if not text_path:
            try:
                with DB_LOCK, connect() as c0:
                    row = c0.execute("SELECT text_path FROM documents WHERE id=?",
                                     (doc_id,)).fetchone()
                text_path = (row["text_path"] if row else "") or ""
            except Exception:
                text_path = ""
        text = ""
        if text_path and Path(text_path).exists():
            text = Path(text_path).read_text(encoding="utf-8", errors="replace")
        if not text.strip():
            return {"ok": False, "skipped": True,
                    "message": "文档没有可抽取的文字（可能是扫描件），未生成知识树"}
        built = doc_tree.build(text, uploaded.get("file_name") or "",
                               prefer_ai=bool(cfg.get("tree_use_ai")))
        with DB_LOCK, connect() as c:
            r = knowledge.attach_doc_branch(c, pid, doc_id,
                                            uploaded.get("file_name") or "",
                                            built.get("nodes") or [],
                                            (built.get("kind") or {}).get("label", "文档"),
                                            built.get("engine", "rule"))
            c.commit()
        r["engine"] = built.get("engine")
        r["kind"] = (built.get("kind") or {}).get("label")
        r["facts"] = built.get("facts") or []
        if built.get("ai_error"):
            r["ai_error"] = built["ai_error"]
        return r
    except Exception as e:
        log("WARN", "上传后生成知识树失败：%s" % e)
        return {"ok": False, "message": "生成知识树失败：%s" % str(e)[:120]}


class Handler(BaseHTTPRequestHandler):
    server_version = "InquiryCRM/1.0"

    def log_message(self, fmt, *args):
        pass

    # ------------------------------------------------------------ 基础
    def _send(self, code, body: bytes, ctype="application/json; charset=utf-8",
              extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if ctype.startswith("text/html"):
            self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        if not (extra and "Cache-Control" in extra):
            self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False,
                                   default=_json_default).encode("utf-8"))

    def _body(self, limit: int = 4 * 1024 * 1024) -> dict:
        try:
            n = int(self.headers.get("Content-Length", 0))
            if n <= 0 or n > limit:
                return {}
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:
            return {}

    @staticmethod
    def _rows(c, sql, args=()):
        return [dict(r) for r in c.execute(sql, args).fetchall()]

    # ------------------------------------------------------------ 访问口令
    def _provided_key(self) -> str:
        h = self.headers.get("X-Access-Key", "")
        if h:
            return h
        q = parse_qs(urlparse(self.path).query).get("key", [""])[0]
        if q:
            return q
        for part in (self.headers.get("Cookie", "") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "icrm_key":
                return v
        return ""

    def _authed(self) -> bool:
        if not ACCESS_HASH:
            return True
        if (self.client_address[0] or "") in ("127.0.0.1", "::1"):
            return True
        key = self._provided_key()
        return bool(key) and hmac.compare_digest(key_hash(key), ACCESS_HASH)

    def _cookie(self, name: str) -> str:
        for part in (self.headers.get("Cookie", "") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == name:
                return v
        return ""

    def _login_ctx(self, acc_on: bool) -> dict:
        cfg = load_config()
        require_local = bool((cfg.get("auth") or {}).get("require_local_login", False))
        local = is_local(self)
        return {
            "is_local": local,
            "accounts_enabled": bool(acc_on),
            "require_local_login": require_local,
            "can_local_enter": local and not require_local,
            "brand": commercial.public_brand(),
            "license": commercial.license_status(),
            "version": APP_VERSION,
        }

    def _gate(self, p: str) -> bool:
        self._user = None
        if p.startswith("/static/"):
            return True
        if p in ("/office/file", "/office/callback"):     # OnlyOffice 取文件 / 回传：靠签名放行，处理时再校验
            return True
        if p == "/api/health" and is_local(self):
            return True
        if p in ("/login", "/api/brand/public", "/api/brand/logo",
                 "/api/auth/login", "/api/auth/bootstrap", "/api/auth/recover", "/api/auth/local-enter"):
            return True
        # v5.0 / v7.0：建了管理员账号之后改用账号登录（本机可配置是否强制登录，未退出且未开启强制时视为本机管理员）
        try:
            with locked_db() as c:
                acc_on = accounts.enabled(c)
                user = accounts.user_for_token(c, self._cookie(accounts.COOKIE)) if acc_on else None
        except Exception:
            acc_on, user = False, None
        cfg = load_config()
        require_local = bool((cfg.get("auth") or {}).get("require_local_login", False))
        logged_out = self._cookie("td_logged_out") == "1"
        if acc_on:
            if user is None and is_local(self) and not require_local and not logged_out:
                user = dict(accounts.LOCAL_ADMIN)
            if user is None:
                if p in ("/", "/index.html"):
                    self._send(200, user_login_page("", self._login_ctx(acc_on)).encode("utf-8"),
                               "text/html; charset=utf-8")
                else:
                    self._json({"ok": False, "need_auth": True, "message": "请先登录"}, 401)
                return False
            self._user = user
            if not accounts.allowed(user["role"], self.command, p):
                self._json({"ok": False, "forbidden": True, "message": "当前账号（%s）没有这项操作的权限，需要%s"
                            % (user["role_label"], accounts.ROLES[accounts.required_role(self.command, p)])}, 403)
                return False
            return True
        if is_local(self) and (logged_out or require_local):
            if p in ("/", "/index.html"):
                self._send(200, user_login_page("", self._login_ctx(False)).encode("utf-8"),
                           "text/html; charset=utf-8")
            else:
                self._json({"ok": False, "need_auth": True, "need_bootstrap": True,
                            "message": "请先完成首个管理员账号初始化"}, 401)
            return False
        if self._authed():
            return True
        if p in ("/", "/index.html"):
            self._send(200, LOGIN_PAGE.replace("__ERROR__", "").encode("utf-8"),
                       "text/html; charset=utf-8")
        else:
            self._json({"ok": False, "need_auth": True,
                        "message": "需要访问口令"}, 401)
        return False

    def _login_form(self, error: str = ""):
        self._send(200, LOGIN_PAGE.replace("__ERROR__", error).encode("utf-8"),
                   "text/html; charset=utf-8")

    def _login_ok(self, key: str):
        self.send_response(303)
        self.send_header("Location", "/")
        self.send_header("Set-Cookie", "icrm_key=%s; Path=/; SameSite=Lax; HttpOnly" % key)
        self.send_header("Content-Length", "0")
        self.end_headers()

    # ------------------------------------------------------------ GET
    def do_GET(self):
        u = urlparse(self.path)
        p, q = u.path, {k: v[0] for k, v in parse_qs(u.query).items()}
        if not self._gate(p):
            return
        try:
            if p in ("/", "/index.html"):
                return self._static("index.html")
            if p == "/login":
                with locked_db() as c:
                    acc_on = accounts.enabled(c)
                return self._send(200, user_login_page("", self._login_ctx(acc_on)).encode("utf-8"),
                                  "text/html; charset=utf-8")
            if p.startswith("/static/"):
                return self._static(p[len("/static/"):])
            if p == "/api/health":
                if not is_local(self):
                    return self._json({"ok": False, "message": "仅限本机健康检查"}, 403)
                body = json.dumps({
                    "ok": True,
                    "version": APP_VERSION,
                    "base": str(BASE),
                    "port": PORT,
                }, ensure_ascii=False).encode("utf-8")
                return self._send(
                    200,
                    body,
                    "application/json; charset=utf-8",
                    extra={"Access-Control-Allow-Origin": "*"},
                )
            if p == "/api/brand/public":
                return self._json(commercial.public_brand())
            if p == "/api/brand/logo":
                lp, mime = commercial.get_logo_path()
                return self._send(200, lp.read_bytes(), mime, extra={"Cache-Control": "public, max-age=60"})
            if p == "/api/system/version":
                from core import load_version_meta
                vm = load_version_meta()
                return self._json({
                    "ok": True,
                    "version": str(vm.get("version") or APP_VERSION),
                    "runtime_version": APP_VERSION,
                    "channel": str(vm.get("channel") or "stable"),
                    "build_date": str(vm.get("build_date") or ""),
                    "notes": vm.get("notes") if isinstance(vm.get("notes"), list) else [],
                })
            if p == "/api/system/update/status":
                return self._json(updater.get_update_status())
            if p == "/api/commercial/overview":
                with locked_db() as c:
                    lic = commercial.license_status(c)
                return self._json({
                    "ok": True,
                    "brand": commercial.get_brand(),
                    "public_brand": commercial.public_brand(),
                    "plugins": commercial.get_plugins(),
                    "license": lic,
                    "machine_code": commercial.machine_code(),
                    "network": commercial.network_overview(lan_ip(), PORT, BIND),
                })
            if p == "/api/sea/list":
                with locked_db() as c:
                    return self._json(sea.list_sea(c, load_config(), self._user, q.get("q", "")))
            if p == "/api/bi/overview":
                with locked_db() as c:
                    return self._json(crm_m2.bi_overview(c, load_config(), self._user, q.get("period", "all")))
            if p == "/api/bi/export.xlsx":
                with locked_db() as c:
                    data = crm_m2.export_bi_xlsx(c, load_config(), self._user, q.get("period", "all"))
                return self._send(200, data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                  {"Content-Disposition": "attachment; filename*=UTF-8''" + quote("BI_经营业绩报表.xlsx")})
            if p == "/api/approvals/list":
                with locked_db() as c:
                    return self._json(crm_m2.list_approvals(c, load_config(), self._user, q.get("status", "all")))
            if p == "/api/samples/list":
                with locked_db() as c:
                    return self._json(crm_m2.list_samples(c, load_config(), self._user, q.get("status", ""), q.get("q", "")))
            if p == "/api/samples/export.xlsx":
                with locked_db() as c:
                    data = crm_m2.export_samples_xlsx(c, load_config(), self._user)
                return self._send(200, data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                  {"Content-Disposition": "attachment; filename*=UTF-8''" + quote("客户寄样台账.xlsx")})
            if p == "/api/visits/list":
                with locked_db() as c:
                    return self._json(crm_m2.list_visits(
                        c, load_config(), self._user,
                        int(q.get("customer_id") or 0), q.get("visit_type", ""),
                        q.get("outcome", ""), q.get("q", ""), q.get("upcoming") == "1",
                    ))
            if p == "/api/visits/export.xlsx":
                with locked_db() as c:
                    data = crm_m2.export_visits_xlsx(c, load_config(), self._user)
                return self._send(200, data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                  {"Content-Disposition": "attachment; filename*=UTF-8''" + quote("客户拜访台账.xlsx")})
            if p == "/api/deals/list":
                with locked_db() as c:
                    return self._json(crm_m2.list_deals(
                        c, load_config(), self._user,
                        int(q.get("customer_id") or 0), q.get("stage", "all"),
                        q.get("owner", ""), q.get("closing", "all"), q.get("q", ""),
                    ))
            if p == "/api/deals/export.xlsx":
                with locked_db() as c:
                    data = crm_m2.export_deals_xlsx(c, load_config(), self._user)
                return self._send(200, data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                  {"Content-Disposition": "attachment; filename*=UTF-8''" + quote("商机管道台账.xlsx")})
            if p == "/api/quote/export.xlsx":
                with locked_db() as c:
                    ok, msg = crm_m2.can_export_quote(c, load_config(), self._user, int(q.get("id") or 0))
                if not ok:
                    return self._json({"ok": False, "forbidden": True, "message": msg}, 403)
            if p == "/api/framework/modules":
                role = (self._user or accounts.LOCAL_ADMIN)["role"]
                return self._json(framework.REGISTRY.manifest(role))
            if p == "/api/stats":
                return self._json(self.stats())
            if p == "/api/today":
                with DB_LOCK, connect() as c:
                    return self._json(today.summary(c))
            if p == "/api/inquiries":
                return self._json(self.inquiries(q))
            if re.fullmatch(r"/api/inquiries/\d+", p):
                return self._json(self.inquiry_detail(int(p.rsplit("/", 1)[1])))
            if p == "/api/customers":
                return self._json(self.customers(q))
            if re.fullmatch(r"/api/customers/\d+", p):
                return self._json(self.customer_detail(int(p.rsplit("/", 1)[1])))
            if p == "/api/attachments":
                return self._json(self.attachments(q))
            if p == "/api/contracts":
                return self._json(self.contracts())
            if p == "/api/finance":
                return self._json(self.finance())
            if p == "/api/settings":
                cfg = load_config()
                cfg["_password_set"] = has_password()
                cfg["_db_path"] = str(DB_PATH)
                cfg["_config_path"] = str(CONFIG_PATH)
                cfg["_bind"] = BIND
                cfg["_port"] = PORT
                cfg["_lan_url"] = LAN_URL or ("http://%s:%d/" % (lan_ip(), PORT))
                cfg["_access_key_set"] = bool(cfg.get("network", {}).get("access_key_hash"))
                cfg["_version"] = APP_VERSION
                cfg["_base"] = str(BASE)
                return self._json(cfg)
            if p == "/api/todos":
                return self._json(self.todos(q))
            if p == "/api/todo/stats":
                return self._json(self.todo_stats())
            if p == "/api/digest":
                return self._json(get_digest(q.get("day")))
            if p == "/api/todos.ics":
                return self.export_ics(q)
            if p == "/api/todos.csv":
                return self.export_todos_csv(q)
            if p == "/api/export/inquiries.csv":
                return self.export_csv(q)
            if p == "/api/export/customers.xlsx":
                return self.export_customers_xlsx(q)
            if p == "/api/export/todos.xlsx":
                return self.export_todos_xlsx(q)
            if p == "/api/status":
                return self._json(get_status())
            if p == "/api/logs":
                return self._json(self.logs(q))
            if p == "/api/dedupe/candidates":
                return self._json(self.dedupe_candidates(q))
            if p == "/api/merge/logs":
                return self._json(self.merge_logs())
            if p == "/api/customer/360":
                with DB_LOCK, connect() as c:
                    return self._json(entity.customer_360(c, int(q.get("id", 0))))
            if p == "/api/customer/geo":
                return self._json(self.customer_geo())
            if p == "/api/customer/duplicates":
                with DB_LOCK, connect() as c:
                    return self._json(entity.duplicates_for(c, int(q.get("id", 0)),
                                                            int(q.get("limit", 6) or 6)))
            if p == "/api/customer/emails":
                with DB_LOCK, connect() as c:
                    return self._json(entity.email_options(c, int(q.get("id", 0))))
            if p == "/api/customer/merge-preview":
                with DB_LOCK, connect() as c:
                    return self._json(entity.merge_preview(c, int(q.get("keep", 0)),
                                                           int(q.get("merge", 0))))
            if p == "/api/pipeline":
                with DB_LOCK, connect() as c:
                    sc_sql, sc_args = sea.customer_scope_sql(load_config(), self._user, "cu")
                    return self._json(entity.pipeline(c, sc_sql, sc_args))
            if p == "/api/projects":
                with DB_LOCK, connect() as c:
                    return self._json(knowledge.list_projects(c))
            m = re.fullmatch(r"/api/projects/(\d+)/(tree|graph)", p)
            if m:
                with DB_LOCK, connect() as c:
                    return self._json(knowledge.project_tree(c, int(m.group(1)))
                                      if m.group(2) == "tree" else
                                      knowledge.project_graph(c, int(m.group(1))))
            m = re.fullmatch(r"/api/projects/(\d+)/export/(md|json|mermaid|obsidian)", p)
            if m:
                return self.project_export(int(m.group(1)), m.group(2), q)
            if p == "/api/capabilities":
                return self._json(doc_parser.load_capabilities())
            if p == "/api/documents":
                return self._json(documents.list_documents(q))
            if p == "/api/backup/status":
                return self._json(backup.list_backups())
            if p == "/api/payments":
                with DB_LOCK, connect() as c:
                    return self._json(payment.list_contracts(c))
            if p.startswith("/api/ops/"):
                with locked_db() as c:
                    r = ops.handle(c, "GET", p, q)
                if r is not None:
                    return self._json(r)
            if p == "/api/earth":
                with locked_db() as c:
                    return self._json(earth.overview(c))
            if p == "/api/net/diagnose":
                return self._json(netfix.diagnose())
            if p == "/api/net/settings":
                return self._json({"ok": True, **netfix.settings()})
            if p in ("/api/customers/discover", "/api/customers/imports") or re.fullmatch(r"/api/customers/\d+/contacts", p):
                with locked_db() as c:
                    return self._json(cust_intake.handle_get(c, p, q))
            if p == "/api/track/file":
                with locked_db() as c:
                    fp = (tracking.upload_path(c, int(q.get("upload", 0) or 0)) if q.get("upload")
                          else tracking.src_path(c, int(q.get("id", 0) or 0)))
                if not fp:
                    return self._send(404, "找不到提单原件".encode("utf-8"), "text/plain; charset=utf-8")
                ctype = mimetypes.guess_type(fp.name)[0] or "application/octet-stream"
                return self._send(200, fp.read_bytes(), ctype)
            if p.startswith("/api/track"):
                with locked_db() as c:
                    r = tracking.handle_get(c, p, q)
                if r is not None:
                    return self._json(r)
            if p == "/api/filing/raw":
                return self.send_filing_file(int(q.get("id", 0)), bool(q.get("inline")))
            if p == "/office":
                return self._send(200, office_online.PAGE.encode("utf-8"), "text/html; charset=utf-8")
            if p == "/office/file":
                fid = office_online.check_sig(q, "file")
                if not fid:
                    return self._json({"message": "链接无效或已过期"}, 403)
                return self.send_filing_file(fid, True)
            if p == "/api/filing/info":
                with locked_db() as c:
                    return self._json(filing_extract.info(c, int(q.get("id", 0))))
            if p == "/api/filing/preview":
                return self._json(self.filing_preview(int(q.get("id", 0))))
            if p == "/api/filing/search":
                with locked_db() as c:
                    return self._json(filing_extract.search(c, q))
            if p == "/api/filing/extract/status":
                return self._json(filing_extract.status())
            if p == "/api/filing/office":
                return self._json(office_online.status())
            if p == "/api/filing/office_config":
                host = "http://%s" % (self.headers.get("Host") or "127.0.0.1:%d" % PORT)
                with locked_db() as c:
                    return self._json(office_online.editor_config(c, int(q.get("id", 0)), host, self._user))
            if p.startswith("/api/filing"):
                with locked_db() as c:
                    r = filing.handle(c, "GET", p, q)
                if r is not None:
                    return self._json(r)
            if p == "/api/accounts/me":
                req_local = bool((load_config().get("auth") or {}).get("require_local_login", False))
                with locked_db() as c:
                    return self._json(accounts.me(c, self._user, require_local_login=req_local))
            if p == "/api/accounts/users":
                with locked_db() as c:
                    return self._json(accounts.list_users(c))
            if p == "/api/accounts/audit":
                with locked_db() as c:
                    return self._json(accounts.audit_list(c))
            if p == "/api/skills":
                with locked_db() as c:
                    role = (self._user or accounts.LOCAL_ADMIN)["role"]
                    return self._json(skills.catalog(c, accounts.RANK[role] >= 2))
            if p.startswith("/api/ws/"):
                with DB_LOCK, connect() as c:
                    r = workspace.handle(c, "GET", p, q)
                if r is not None:
                    return self._json(r)
            if p == "/api/receivable/aging":
                with DB_LOCK, connect() as c:
                    return self._json(receivable.aging(c))
            if p == "/api/customer/contracts":
                with DB_LOCK, connect() as c:
                    return self._json(receivable.customer_contracts(c, int(q.get("id", 0) or 0)))
            if p == "/api/payments/contract.docx":
                with DB_LOCK, connect() as c:
                    name, data = receivable.contract_docx(c, int(q.get("id", 0) or 0),
                                                          load_config().get("company") or {})
                if not data:
                    return self._json({"ok": False, "message": "合同不存在"}, 404)
                return self._send(200, data,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    {"Content-Disposition": "attachment; filename*=UTF-8''" + quote(name)})
            m = re.fullmatch(r"/api/payments/(\d+)", p)
            if m:
                with DB_LOCK, connect() as c:
                    return self._json(payment.detail(c, int(m.group(1))))
            if p == "/api/trash":
                return self._json(trash.list_items(int(q.get("limit", 300) or 300)))
            if p == "/api/payments/ai/status":
                return self._json(payment_ai.status())
            if p == "/api/payments/ai/history":
                return self._json(payment_ai.history(int(q.get("limit", 8))))
            if p == "/api/payments/ai/detail":
                return self._json(payment_ai.import_detail(int(q.get("id", 0))))
            if p == "/api/payments/ai/file":
                return self.import_file(int(q.get("id", 0)))
            if p == "/api/documents/options":
                return self._json(documents.options())
            if p == "/api/documents/file":
                return self.download_document(int(q.get("id", 0)),
                                              bool(q.get("inline")))
            if p == "/api/compose":
                with DB_LOCK, connect() as c:
                    return self._json(compose.build_draft(c, int(q.get("id", 0))))
            if p == "/api/search":
                with DB_LOCK, connect() as c:
                    return self._json(compose.global_search(c, q.get("q", "")))
            if p == "/api/maildigest":
                return self._json(maildigest_api.load_digest())
            if p == "/api/maildigest/detail":
                return self._json(maildigest_api.detail(int(q.get("id", 0))))
            if p == "/api/maildigest.xlsx":
                d = maildigest_api.load_digest()
                return self._send(200, maildigest_api.build_xlsx(d),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    {"Content-Disposition": "attachment; filename*=UTF-8''" +
                     quote("邮件整编-分组报告.xlsx")})
            if p == "/api/maildigest.md":
                d = maildigest_api.load_digest()
                return self._send(200, ("\ufeff" + maildigest_api.build_markdown(d)).encode("utf-8"),
                    "text/markdown; charset=utf-8",
                    {"Content-Disposition": "attachment; filename*=UTF-8''" +
                     quote("邮件整编-分组报告.md")})
            if p == "/api/maildigest.html":
                d = maildigest_api.load_digest()
                return self._send(200, maildigest_api.build_html(d).encode("utf-8"),
                    "text/html; charset=utf-8",
                    {"Content-Disposition": "attachment; filename*=UTF-8''" +
                     quote("邮件整编-分组报告.html")})
            if re.fullmatch(r"/api/file/\d+", p):
                return self.download(int(p.rsplit("/", 1)[1]), q.get("kind", "attachment"),
                                     q.get("inline") == "1")
            if p == "/api/storage":
                return self._json(storage.info())
            if p == "/api/preview":
                return self.preview_file(q.get("kind", "attachment"), q.get("id"))
            if p == "/api/voice/status":
                return self._json(voice_asr.status())
            if p == "/api/notifications/feed":
                with locked_db() as c:
                    return self._json(notifier.feed(
                        c,
                        int(q.get("since_id", 0) or 0),
                        int(q.get("limit", 30) or 30),
                    ))
            if p == "/api/notifications/settings":
                return self._json({
                    "ok": True,
                    "settings": notifier.get_settings(),
                    "autostart_enabled": commercial._autostart_status(),
                    "platform": sys.platform,
                })
            handled, mod_res = framework.REGISTRY.dispatch_get(p, q, locked_db)
            if handled:
                if isinstance(mod_res, dict) and mod_res.get("__binary__"):
                    return self._send(200, mod_res["data"], mod_res["ctype"], mod_res.get("headers"))
                return self._json(mod_res)
            return self._json({"ok": False, "message": "未找到：%s" % p}, 404)
        except Exception as e:
            log("ERROR", "GET %s 出错：%s" % (p, e))
            return self._json({"ok": False, "message": str(e)}, 500)

    def _static(self, rel):
        rel = rel.split("?")[0]
        target = (WEB_DIR / rel).resolve()
        if WEB_DIR.resolve() not in target.parents and target != WEB_DIR.resolve():
            return self._json({"message": "forbidden"}, 403)
        if not target.exists() or not target.is_file():
            return self._json({"message": "not found"}, 404)
        ctype = FONT_TYPES.get(target.suffix.lower()) or \
            mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if target.suffix in (".html", ".js", ".css"):
            ctype += "; charset=utf-8"
        # 字体和地球组件不会变：让窗口缓存一周，切页面不用每次重读十几 MB
        extra = {"Cache-Control": "max-age=604800"} if rel.startswith(("fonts/", "vendor/")) else None
        self._send(200, target.read_bytes(), ctype, extra)

    # ------------------------------------------------------------ 查询
    def stats(self):
        with DB_LOCK, connect() as c:
            def one(sql, args=()):
                r = c.execute(sql, args).fetchone()
                return r[0] if r else 0
            today = datetime.now().strftime("%Y-%m-%d")
            m30 = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")
            total = one("SELECT COUNT(*) FROM inquiries WHERE is_inquiry=1")
            new30 = one("SELECT COUNT(*) FROM inquiries WHERE is_inquiry=1 AND received_at>=?", (m30,))
            today_n = one("SELECT COUNT(*) FROM inquiries WHERE is_inquiry=1 AND received_at>=?", (today,))
            pending = one("SELECT COUNT(*) FROM inquiries WHERE is_inquiry=1 AND status='new'")
            customers = one("SELECT COUNT(*) FROM customers WHERE "+ACTIVE_CUSTOMER)
            atts = one("SELECT COUNT(*) FROM attachments") + one("SELECT COUNT(*) FROM contract_files")
            all_mail = one("SELECT COUNT(*) FROM inquiries")
            todo_open = one("SELECT COUNT(*) FROM todos WHERE status='open'")
            todo_due = one("SELECT COUNT(*) FROM todos WHERE status='open' AND due_date<=?", (today,))
            digest_today = one("SELECT COUNT(*) FROM digests WHERE day=?", (today,))
            levels = self._rows(c, "SELECT COALESCE(importance,'B') AS level,COUNT(*) n "
                                   "FROM customers WHERE "+ACTIVE_CUSTOMER+" GROUP BY level")
            entity_types = self._rows(c, "SELECT COALESCE(entity_type,'unknown') AS type,"
                                      "COUNT(*) n FROM customers WHERE merged_into IS NULL "
                                      "OR merged_into=0 GROUP BY type")
            dedupe_pending = one("SELECT COUNT(*) FROM dedupe_candidates WHERE status='pending'")
            projects_n = one("SELECT COUNT(*) FROM projects")
            nodes_n = one("SELECT COUNT(*) FROM project_nodes")
            documents_n = one("SELECT COUNT(*) FROM documents")
            by_source = self._rows(c, "SELECT source,COUNT(*) n FROM inquiries GROUP BY source")
            by_status = self._rows(c, "SELECT status,COUNT(*) n FROM inquiries "
                                     "WHERE is_inquiry=1 GROUP BY status")
            trend = self._rows(c, "SELECT substr(received_at,1,10) d,COUNT(*) n "
                                 "FROM inquiries WHERE is_inquiry=1 AND received_at>=? "
                                 "GROUP BY d ORDER BY d", (m30,))
            countries = self._rows(c, "SELECT country,COUNT(*) n FROM inquiries "
                                     "WHERE is_inquiry=1 AND country<>'' "
                                     "GROUP BY country ORDER BY n DESC LIMIT 8")
            products = self._rows(c, "SELECT products FROM inquiries "
                                    "WHERE is_inquiry=1 AND products<>'' LIMIT 400")
            recent = self._rows(c, "SELECT i.id,i.subject,i.from_name,i.from_email,"
                                "i.company,i.country,i.received_at,i.score,i.status,"
                                "c.company_name AS customer,"
                                "(SELECT COUNT(*) FROM attachments a WHERE a.inquiry_id=i.id) AS att_count "
                                "FROM inquiries i LEFT JOIN customers c ON c.id=i.customer_id "
                                "WHERE i.is_inquiry=1 ORDER BY i.received_at DESC LIMIT 8")
            prod_count = {}
            for r in products:
                for t in (r["products"] or "").split(", "):
                    if t:
                        prod_count[t] = prod_count.get(t, 0) + 1
            top_products = [{"name": k, "n": v} for k, v in
                            sorted(prod_count.items(), key=lambda x: -x[1])[:8]]
            return {"total": total, "new30": new30, "today": today_n,
                    "pending": pending, "customers": customers,
                    "attachments": atts, "all_mail": all_mail,
                    "todo_open": todo_open, "todo_due": todo_due,
                    "digest_today": bool(digest_today), "levels": levels,
                    "entity_types": entity_types, "dedupe_pending": dedupe_pending,
                    "projects": projects_n, "nodes": nodes_n,
                    "documents": documents_n,
                    "by_source": by_source, "by_status": by_status,
                    "trend": trend, "countries": countries,
                    "top_products": top_products, "recent": recent,
                    "sync": get_status()}

    def inquiries(self, q, unlimited=False):
        page = 1 if unlimited else max(1, int(q.get("page", 1)))
        size = 100000 if unlimited else min(100, max(5, int(q.get("size", 20))))
        where, args = [], []
        if q.get("q"):
            kw = "%" + q["q"].strip() + "%"
            where.append("(i.subject LIKE ? OR i.from_email LIKE ? OR i.from_name LIKE ? "
                         "OR i.company LIKE ? OR i.body_text LIKE ? OR i.products LIKE ?)")
            args += [kw] * 6
        if q.get("status"):
            where.append("i.status=?"); args.append(q["status"])
        if q.get("source"):
            where.append("i.source=?"); args.append(q["source"])
        if q.get("country"):
            where.append("i.country=?"); args.append(q["country"])
        if q.get("customer_id"):
            where.append("i.customer_id=?"); args.append(int(q["customer_id"]))
        if q.get("only", "inquiry") == "inquiry":
            where.append("i.is_inquiry=1")
        elif q.get("only") == "all":
            pass
        if q.get("has_attachment") == "1":
            where.append("EXISTS(SELECT 1 FROM attachments a WHERE a.inquiry_id=i.id)")
        if q.get("days"):
            d = (datetime.now() - timedelta(days=int(q["days"]))).strftime("%Y-%m-%d")
            where.append("i.received_at>=?"); args.append(d)
        sql_where = (" WHERE " + " AND ".join(where)) if where else ""
        with DB_LOCK, connect() as c:
            total = c.execute("SELECT COUNT(*) FROM inquiries i" + sql_where, args).fetchone()[0]
            rows = self._rows(c,
                "SELECT i.id,i.subject,i.from_name,i.from_email,i.company,i.country,"
                "i.received_at,i.score,i.status,i.is_inquiry,i.source,i.folder,"
                "i.products,i.customer_id,c.company_name AS customer,"
                "(SELECT COUNT(*) FROM attachments a WHERE a.inquiry_id=i.id) AS att_count "
                "FROM inquiries i LEFT JOIN customers c ON c.id=i.customer_id" +
                sql_where + " ORDER BY i.received_at DESC LIMIT ? OFFSET ?",
                args + [size, 0 if unlimited else (page - 1) * size])
            countries = [r[0] for r in c.execute(
                "SELECT DISTINCT country FROM inquiries WHERE country<>'' ORDER BY country")]
        return {"items": rows, "total": total, "page": page, "size": size,
                "pages": (total + size - 1) // size, "countries": countries}

    def inquiry_detail(self, iid):
        with DB_LOCK, connect() as c:
            row = c.execute(
                "SELECT i.*,c.company_name AS customer FROM inquiries i "
                "LEFT JOIN customers c ON c.id=i.customer_id WHERE i.id=?", (iid,)).fetchone()
            if not row:
                return {"ok": False, "message": "不存在"}
            d = dict(row)
            d["attachments"] = self._rows(c, "SELECT * FROM attachments WHERE inquiry_id=? "
                                          "ORDER BY id", (iid,))
            if d.get("customer_id"):
                d["follow_ups"] = self._rows(c, "SELECT * FROM follow_ups "
                                             "WHERE customer_id=? ORDER BY id DESC LIMIT 20",
                                             (d["customer_id"],))
            d["customers"] = self._rows(c, "SELECT id,company_name FROM customers WHERE "+ACTIVE_CUSTOMER+
                                        " ORDER BY company_name LIMIT 500")
            d["todos"] = self._rows(c, "SELECT id,title,status,priority,due_date "
                                    "FROM todos WHERE inquiry_id=? ORDER BY id DESC LIMIT 20",
                                    (iid,))
            d["summary"] = summarize(d["subject"], d["body_text"], d["products"],
                                     len(d["attachments"]))
        return {"ok": True, "item": d}

    def _customer_rows(self, q, limit=300):
        where, args = [ACTIVE_CUSTOMER], []
        kw = "%" + (q.get("q") or "").strip() + "%"
        if kw.strip("%"):
            where.append("(cu.company_name LIKE ? OR cu.contact_person LIKE ? "
                         "OR cu.email LIKE ? OR cu.country LIKE ? OR cu.notes LIKE ?)")
            args += [kw] * 5
        if q.get("level"):
            where.append("COALESCE(cu.importance,'B')=?"); args.append(q["level"])
        if q.get("country"):
            where.append("cu.country=?"); args.append(q["country"])
        if q.get("source"):
            where.append("cu.source=?"); args.append(q["source"])
        if q.get("entity_type"):
            where.append("COALESCE(cu.entity_type,'unknown')=?")
            args.append(q["entity_type"])
        if q.get("category") == "__none__":
            where.append("COALESCE(cu.category,'')=''")
        elif q.get("category"):
            where.append("cu.category=?"); args.append(q["category"])
        if q.get("stage"):
            where.append("COALESCE(cu.stage,'lead')=?"); args.append(q["stage"])
        if q.get("owing"):          # v5.3：有未收款
            where.append("cu.id IN (SELECT pc.customer_id FROM pay_contracts pc WHERE COALESCE(pc.deleted_at,'')='' "
                         "AND COALESCE(pc.original_value,0) > COALESCE((SELECT SUM(r.amount) FROM pay_receipts r "
                         "WHERE r.contract_id=pc.id),0) + 0.005)")
        if q.get("stale"):          # v5.3：该跟进了（超过 10 天没有往来，已成交和已流失的不算）
            where.append("COALESCE(cu.stage,'lead') NOT IN ('won','lost','signed','closed') AND "
                         "COALESCE((SELECT MAX(a.ts) FROM activities a WHERE a.customer_id=cu.id), cu.last_inquiry_at, cu.created_at, '') "
                         "< date('now','localtime','-10 days')")
        if q.get("visited"):
            where.append("EXISTS (SELECT 1 FROM customer_visits v WHERE v.customer_id=cu.id AND COALESCE(v.deleted_at,'')='')")
        if q.get("scope") != "all":
            sc_sql, sc_args = sea.customer_scope_sql(load_config(), self._user, "cu")
            if sc_sql:
                where.append(sc_sql)
                args += sc_args
        sql_where = (" WHERE " + " AND ".join(where)) if where else ""
        order = ("CASE COALESCE(cu.importance,'B') WHEN 'A' THEN 0 WHEN 'B' THEN 1 "
                 "ELSE 2 END, cu.last_inquiry_at DESC" if q.get("sort") == "level"
                 else "cu.last_inquiry_at DESC,cu.id DESC")
        with DB_LOCK, connect() as c:
            has_visits = bool(c.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='customer_visits'"
            ).fetchone())
            visit_cols = (
                ",(SELECT COUNT(*) FROM customer_visits v WHERE v.customer_id=cu.id AND COALESCE(v.deleted_at,'')='') AS visit_count"
                ",(SELECT MAX(COALESCE(NULLIF(v.visit_date,''), substr(v.created_at,1,10))) FROM customer_visits v WHERE v.customer_id=cu.id AND COALESCE(v.deleted_at,'')='') AS last_visit_at"
            ) if has_visits else ",0 AS visit_count,'' AS last_visit_at"
            has_contacts = bool(c.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='customer_contacts'"
            ).fetchone())
            contact_col = (
                ",(SELECT COUNT(*) FROM customer_contacts cc WHERE cc.customer_id=cu.id) AS contact_count"
                if has_contacts else ",0 AS contact_count"
            )
            rows = self._rows(c,
                "SELECT cu.*,COALESCE(cu.importance,'B') AS level,"
                "(SELECT COUNT(*) FROM inquiries i WHERE i.customer_id=cu.id) "
                "AS inquiry_count_real,(SELECT MAX(received_at) FROM inquiries i "
                "WHERE i.customer_id=cu.id) AS last_at,"
                "(SELECT COUNT(*) FROM todos t WHERE t.customer_id=cu.id AND t.status='open') "
                "AS todo_open,(SELECT COUNT(*) FROM attachments a JOIN inquiries i2 "
                "ON i2.id=a.inquiry_id WHERE i2.customer_id=cu.id) AS att_count,"
                "(SELECT COALESCE(SUM(amount),0) FROM finance f WHERE f.customer_id=cu.id) "
                "AS finance_total,"
                "(SELECT COALESCE(SUM(MAX(COALESCE(pc.original_value,0) - COALESCE((SELECT SUM(r.amount) FROM pay_receipts r "
                "WHERE r.contract_id=pc.id),0), 0)),0) FROM pay_contracts pc WHERE pc.customer_id=cu.id "
                "AND COALESCE(pc.deleted_at,'')='') AS owing,"
                "(SELECT pc.currency FROM pay_contracts pc WHERE pc.customer_id=cu.id AND COALESCE(pc.deleted_at,'')='' "
                "LIMIT 1) AS owing_cur,"
                "(SELECT MAX(a.ts) FROM activities a WHERE a.customer_id=cu.id) AS last_act" + visit_cols + contact_col + " FROM customers cu" + sql_where +
                " ORDER BY " + order + " LIMIT ?", args + [limit])
            countries = [r[0] for r in c.execute(
                "SELECT DISTINCT country FROM customers WHERE country<>'' AND ("+ACTIVE_CUSTOMER+") ORDER BY country")]
        return rows, countries

    def customers(self, q):
        rows, countries = self._customer_rows(q, 300)
        return {"items": rows, "total": len(rows), "countries": countries}

    def customer_detail(self, cid):
        with DB_LOCK, connect() as c:
            if not sea.can_access_customer(c, load_config(), self._user, cid):
                return {"ok": False, "forbidden": True, "message": "该客户归属其他业务员私海，请先由主管指派或从公海认领"}
            row = c.execute("SELECT * FROM customers WHERE id=?", (cid,)).fetchone()
            if not row:
                return {"ok": False, "message": "不存在"}
            d = dict(row)
            d["inquiries"] = self._rows(c, "SELECT id,subject,received_at,status,score "
                                        "FROM inquiries WHERE customer_id=? "
                                        "ORDER BY received_at DESC LIMIT 100", (cid,))
            d["follow_ups"] = self._rows(c, "SELECT * FROM follow_ups WHERE customer_id=? "
                                         "ORDER BY follow_up_time DESC", (cid,))
            d["contracts"] = self._rows(c, "SELECT * FROM contracts WHERE customer_id=?", (cid,))
            d["finance"] = self._rows(c, "SELECT * FROM finance WHERE customer_id=?", (cid,))
            d["todos"] = self._rows(c, "SELECT id,title,status,priority,due_date,created_at "
                                    "FROM todos WHERE customer_id=? ORDER BY id DESC LIMIT 50", (cid,))
            full = entity.customer_360(c, cid)
            if full.get("ok"):
                for k in ("profile", "timeline", "projects", "aliases", "stats",
                          "type_label", "level_label", "type_evidence_parsed"):
                    d[k] = full["item"].get(k)
            crm_m2.ensure(c)
            d["visits"] = crm_m2.list_visits(c, load_config(), self._user, customer_id=cid)["items"]
            d["deals"] = crm_m2.list_deals(c, load_config(), self._user, customer_id=cid)["items"]
            try:
                d["contacts"] = self._rows(
                    c,
                    "SELECT id,name,email,phone,position,source,mails_in,mails_out "
                    "FROM customer_contacts WHERE customer_id=? ORDER BY "
                    "CASE WHEN source='primary' THEN 0 WHEN source='merged_contact' THEN 1 ELSE 2 END, id ASC",
                    (cid,),
                )
            except Exception:
                d["contacts"] = []
        return {"ok": True, "item": d}

    def attachments(self, q):
        kw = "%" + (q.get("q") or "").strip() + "%"
        with DB_LOCK, connect() as c:
            a = self._rows(c,
                "SELECT a.id,a.file_name,a.size,a.content_type,a.created_at,"
                "a.inquiry_id,'attachment' AS kind,i.subject,i.from_email,i.received_at "
                "FROM attachments a LEFT JOIN inquiries i ON i.id=a.inquiry_id "
                "WHERE a.file_name LIKE ? OR i.subject LIKE ? "
                "ORDER BY a.created_at DESC LIMIT 500", (kw, kw))
            b = self._rows(c,
                "SELECT f.id,f.file_name,f.size,'' AS content_type,f.created_at,"
                "f.contract_id AS inquiry_id,'contract' AS kind,ct.title AS subject,"
                "'' AS from_email,'' AS received_at FROM contract_files f "
                "LEFT JOIN contracts ct ON ct.id=f.contract_id "
                "WHERE f.file_name LIKE ? ORDER BY f.created_at DESC LIMIT 200", (kw,))
        items = sorted(a + b, key=lambda x: x["created_at"] or "", reverse=True)
        return {"items": items[:600], "total": len(items)}

    def contracts(self):
        with DB_LOCK, connect() as c:
            return {"items": self._rows(c,
                "SELECT ct.*,cu.company_name AS customer FROM contracts ct "
                "LEFT JOIN customers cu ON cu.id=ct.customer_id ORDER BY ct.id DESC")}

    def finance(self):
        with DB_LOCK, connect() as c:
            return {"items": self._rows(c, "SELECT * FROM finance ORDER BY date DESC LIMIT 200")}

    def logs(self, q):
        with DB_LOCK, connect() as c:
            return {"items": self._rows(c, "SELECT * FROM logs ORDER BY id DESC LIMIT 150")}

    def resolve_file(self, kind, fid):
        """(kind, id) → (显示名, 绝对路径, 允许的根目录)。找不到返回 None。

        集中一处做「路径必须落在白名单目录内」的校验，避免每个下载/预览
        入口各写一遍、漏一个就是任意文件读取。
        """
        kind = (kind or "attachment").lower()
        try:
            fid = int(fid)
        except Exception:
            return None
        with DB_LOCK, connect() as c:
            if kind == "contract":
                row = c.execute("SELECT file_name,file_path FROM contract_files WHERE id=?",
                                (fid,)).fetchone()
                root = ATT_DIR
            elif kind in ("raw", "eml"):
                row = c.execute("SELECT raw_path FROM inquiries WHERE id=?", (fid,)).fetchone()
                if row:
                    row = (Path(row[0] or "").name, row[0])
                root = EML_DIR
            elif kind == "doc":
                r = documents.file_row(fid)
                row = (r[0], r[1]) if r else None
                root = documents.DOC_ROOT
            elif kind == "import":
                r = payment_ai.file_row(fid)
                row = (r[0], r[1]) if r else None
                root = payment_ai.IMPORT_ROOT
            else:
                row = c.execute("SELECT file_name,file_path FROM attachments WHERE id=?",
                                (fid,)).fetchone()
                root = ATT_DIR
        if not row or not row[1]:
            return None
        p = Path(row[1]).resolve()
        if root.resolve() not in p.parents or not p.exists():
            return None
        return (row[0] or p.name, p, root)

    def preview_file(self, kind, fid):
        got = self.resolve_file(kind, fid)
        if not got:
            return self._json({"ok": False, "mode": "none",
                               "reason": "文件不存在或已丢失"}, 404)
        name, p, _root = got
        try:
            res = preview.build(p, name)
        except Exception as e:
            res = {"ok": False, "mode": "none", "reason": "预览失败：%s" % str(e)[:120]}
        res.update({"name": name, "kind": kind, "id": fid,
                    "size": p.stat().st_size if p.exists() else 0})
        return self._json(res)

    def open_local_file(self, kind, fid):
        """用本机默认程序打开原件（仅限本机访问时）——桌面版最省事的兜底。"""
        host = (self.client_address[0] if self.client_address else "") or ""
        if host not in ("127.0.0.1", "::1", "localhost"):
            return self._json({"ok": False,
                               "message": "「用本机程序打开」只在本机访问时可用"}, 403)
        got = self.resolve_file(kind, fid)
        if not got:
            return self._json({"ok": False, "message": "文件不存在或已丢失"}, 404)
        name, p, _root = got
        try:
            if os.name == "nt":
                os.startfile(str(p))          # noqa: S606 - 桌面版预期行为
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(p)])
            else:
                subprocess.Popen(["xdg-open", str(p)])
        except Exception as e:
            return self._json({"ok": False, "message": "无法调用本机程序：%s" % str(e)[:120]})
        return self._json({"ok": True, "message": "已用本机默认程序打开：%s" % name})

    def download(self, fid, kind, inline=False):
        got = self.resolve_file(kind, fid)
        if not got:
            return self._json({"message": "文件不存在"}, 404)
        name, p, _root = got
        ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
        # 预览：只有浏览器能安全内嵌的类型才 inline（图片 / PDF / 文本 / 音视频），其余强制下载
        safe = (ctype.startswith("image/") or ctype == "application/pdf"
                or ctype.startswith("text/") or ctype.startswith("audio/")
                or ctype.startswith("video/"))
        if inline and safe:
            if ctype.startswith("text/"):
                ctype += "; charset=utf-8"
            return self.send_file(p, ctype,
                                  "inline; filename*=UTF-8''" + quote(name), ranged=True)
        self.send_file(p, "application/octet-stream",
                       "attachment; filename*=UTF-8''" + quote(name), ranged=False)

    def send_file(self, p: Path, ctype: str, disposition: str, ranged=False):
        """发文件；支持 Range（音视频拖动进度条、PDF 分段加载都依赖它）。"""
        size = p.stat().st_size
        rng = self.headers.get("Range") if ranged else None
        if rng:
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", str(rng).strip())
            if m:
                start = int(m.group(1) or 0)
                end = int(m.group(2)) if m.group(2) else size - 1
                end = min(end, size - 1)
                if start <= end:
                    with open(p, "rb") as f:
                        f.seek(start)
                        chunk = f.read(end - start + 1)
                    self.send_response(206)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
                    self.send_header("Content-Length", str(len(chunk)))
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Disposition", disposition)
                    self.end_headers()
                    try:
                        self.wfile.write(chunk)
                    except (BrokenPipeError, ConnectionResetError):
                        pass
                    return
        self._send(200, p.read_bytes(), ctype,
                   {"Content-Disposition": disposition, "Accept-Ranges": "bytes"})

    def download_document(self, doc_id: int, inline: bool = False):
        """文档中心原件下载/在线打开：路径必须落在 data/documents 内。"""
        row = documents.file_row(doc_id)
        if not row:
            return self._json({"message": "文档不存在"}, 404)
        name, raw = row
        p = Path(raw).resolve()
        if documents.DOC_ROOT.resolve() not in p.parents or not p.exists():
            return self._json({"message": "文件已丢失或路径非法"}, 404)
        ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
        disp = ("inline" if inline else "attachment")
        self._send(200, p.read_bytes(), ctype,
                   {"Content-Disposition": "%s; filename*=UTF-8''%s" %
                    (disp, quote(name))})

    def filing_preview(self, fid: int) -> dict:
        with locked_db() as c:
            r = filing.file_for_send(c, fid)
            kind = None
            if r:
                kind = filing_extract.preview_kind(r[1].suffix.lstrip("."))
                if kind == "text":
                    txt = filing_extract.text_of(c, fid, 200000)
        if not r:
            return {"ok": False, "message": "文件找不到了，重新扫描一下"}
        name, path = r
        if kind == "office":
            if path.stat().st_size > 60 * 1024 * 1024:
                return {"ok": False, "message": "文件太大（超过 60 MB），直接下载或用 OnlyOffice 打开"}
            return office_preview.render(path, path.suffix.lstrip("."))
        if kind == "text":
            if not txt:
                import parser as dp
                txt = dp._decode(path.read_bytes()[:400000])
            return {"ok": True, "text": txt[:200000]}
        return {"ok": False, "message": "这种格式用原件预览"}

    def filing_open_local(self, fid: int, reveal: bool) -> dict:
        """在运行工作台的这台 Windows 电脑上，用本机程序打开（或在资源管理器里定位）。只接受本机发起的请求。"""
        if not is_local(self):
            return {"ok": False, "message": "只能在运行工作台的那台电脑上用；其他设备请用「打开原件」或 OnlyOffice"}
        with locked_db() as c:
            r = filing.file_for_send(c, fid)
        if not r:
            return {"ok": False, "message": "文件找不到了"}
        path = r[1]
        try:
            if os.name == "nt":
                if reveal:
                    subprocess.Popen(["explorer", "/select,", str(path)])
                else:
                    os.startfile(str(path))  # noqa: S606
            else:
                subprocess.Popen(["xdg-open", str(path.parent if reveal else path)])
        except Exception as e:
            return {"ok": False, "message": "打不开：%s" % e}
        return {"ok": True, "message": "已在本机打开" if not reveal else "已在资源管理器里定位"}

    def send_filing_file(self, fid: int, inline: bool = False):
        """客户文件夹里的原件：按块流式发送（大图纸、压缩包动辄上百 MB），路径不能跳出根目录。"""
        with locked_db() as c:
            r = filing.file_for_send(c, fid)
        if not r:
            return self._json({"message": "文件找不到了（可能已在资源管理器里移动或删除，重新扫描一下）"}, 404)
        name, path = r
        ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
        size = path.stat().st_size
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(size))
        self.send_header("Content-Disposition", "%s; filename*=UTF-8''%s" % ("inline" if inline else "attachment", quote(name)))
        self.end_headers()
        try:
            with open(path, "rb") as f:
                while True:
                    chunk = f.read(1 << 20)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def import_file(self, iid: int):
        """收款识别原件下载：路径必须落在 data/payment_imports 内。"""
        row = payment_ai.file_row(iid)
        if not row:
            return self._json({"message": "导入记录不存在"}, 404)
        name, raw = row
        p = Path(raw or "").resolve()
        if payment_ai.IMPORT_ROOT.resolve() not in p.parents or not p.exists():
            return self._json({"message": "原件已丢失或路径非法"}, 404)
        ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
        self._send(200, p.read_bytes(), ctype,
                   {"Content-Disposition": "attachment; filename*=UTF-8''%s" %
                    quote(name)})

    def export_csv(self, q):
        data = self.inquiries({"q": q.get("q", ""), "only": q.get("only", "inquiry"),
                              "status": q.get("status", ""), "source": q.get("source", ""),
                              "days": q.get("days", "")}, unlimited=True)
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["时间", "主题", "发件人", "邮箱", "公司", "国家", "产品", "评分",
                    "状态", "来源", "客户", "附件数"])
        for r in data["items"]:
            w.writerow([r["received_at"], r["subject"], r["from_name"], r["from_email"],
                        r["company"], r["country"], r["products"], r["score"],
                        r["status"], r["source"], r["customer"], r["att_count"]])
        self._send(200, ("\ufeff" + buf.getvalue()).encode("utf-8"),
                   "text/csv; charset=utf-8",
                   {"Content-Disposition": "attachment; filename=inquiries.csv"})

    # ------------------------------------------------------------ 待办 / 简报
    def todo_stats(self):
        today = datetime.now().strftime("%Y-%m-%d")
        with DB_LOCK, connect() as c:
            by_status = self._rows(c, "SELECT status,COUNT(*) n FROM todos GROUP BY status")
            by_priority = self._rows(c, "SELECT priority,COUNT(*) n FROM todos "
                                       "WHERE status='open' GROUP BY priority")
            by_level = self._rows(c, "SELECT COALESCE(importance,'B') level,COUNT(*) n "
                                    "FROM todos WHERE status='open' GROUP BY level")
            today_n = c.execute("SELECT COUNT(*) FROM todos WHERE batch_date=?",
                                (today,)).fetchone()[0]
            overdue = c.execute("SELECT COUNT(*) FROM todos WHERE status='open' "
                                "AND due_date<?", (today,)).fetchone()[0]
            digest = c.execute("SELECT day,generated_at,mail_count,todo_count,pushed "
                               "FROM digests ORDER BY day DESC LIMIT 1").fetchone()
        return {"by_status": by_status, "by_priority": by_priority,
                "by_level": by_level, "today_created": today_n,
                "overdue": overdue, "last_digest": dict(digest) if digest else None,
                "labels": {"priority": PRIORITY_LABEL, "status": TODO_STATUS_LABEL,
                           "importance": IMPORTANCE}}

    def todos(self, q):
        where, args = [], []
        if q.get("q"):
            kw = "%" + q["q"].strip() + "%"
            where.append("(t.title LIKE ? OR t.summary LIKE ? OR t.detail LIKE ? "
                         "OR t.from_email LIKE ? OR c.company_name LIKE ?)")
            args += [kw] * 5
        if q.get("status"):
            where.append("t.status=?"); args.append(q["status"])
        if q.get("priority"):
            where.append("t.priority=?"); args.append(q["priority"])
        if q.get("level"):
            where.append("COALESCE(t.importance,'B')=?"); args.append(q["level"])
        if q.get("kind"):
            where.append("t.kind=?"); args.append(q["kind"])
        if q.get("customer_id"):
            where.append("t.customer_id=?"); args.append(int(q["customer_id"]))
        if q.get("due") == "today":
            where.append("t.due_date<=?"); args.append(datetime.now().strftime("%Y-%m-%d"))
        elif q.get("due") == "week":
            where.append("t.due_date<=?"); args.append(
                (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d"))
        if q.get("batch"):
            where.append("t.batch_date=?"); args.append(q["batch"])
        sql_where = (" WHERE " + " AND ".join(where)) if where else ""
        limit = min(2000, max(1, int(q.get("size", 500))))
        with DB_LOCK, connect() as c:
            total = c.execute("SELECT COUNT(*) FROM todos t "
                              "LEFT JOIN customers c ON c.id=t.customer_id" + sql_where,
                              args).fetchone()[0]
            rows = self._rows(c,
                "SELECT t.*,c.company_name AS customer FROM todos t "
                "LEFT JOIN customers c ON c.id=t.customer_id" + sql_where +
                " ORDER BY CASE t.status WHEN 'open' THEN 0 WHEN 'ignored' THEN 2 ELSE 1 END,"
                "CASE t.priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 "
                "WHEN 'normal' THEN 2 ELSE 3 END, t.due_date, t.id DESC LIMIT ?",
                args + [limit])
        for r in rows:
            try:
                r["points"] = json.loads(r.get("points") or "[]")
            except Exception:
                r["points"] = []
        return {"items": rows, "total": total}

    def export_ics(self, q):
        q = dict(q, size="2000")
        rows = self.todos(q)["items"]
        kind = "event" if q.get("kind") == "event" else "todo"
        body = build_ics(rows, kind, LAN_URL or "http://127.0.0.1:%d/" % PORT)
        name = "InquiryCRM-%s.ics" % ("日历提醒" if kind == "event" else "待办任务")
        self._send(200, body.encode("utf-8"), "text/calendar; charset=utf-8",
                   {"Content-Disposition": "attachment; filename*=UTF-8''" + quote(name)})

    def export_todos_csv(self, q):
        rows = self.todos(dict(q, size="2000"))["items"]
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["待办ID", "任务", "状态", "优先级", "重要级别", "到期日",
                    "客户", "发件邮箱", "邮件主题", "简述", "要点", "生成批次",
                    "创建时间", "完成时间"])
        for r in rows:
            w.writerow([r["id"], r["title"], TODO_STATUS_LABEL.get(r["status"], r["status"]),
                        PRIORITY_LABEL.get(r["priority"], r["priority"]),
                        IMPORTANCE.get(r.get("importance"), "B 常规客户"),
                        r["due_date"], r.get("customer") or "", r["from_email"],
                        r["subject"], r["summary"], "；".join(r.get("points") or []),
                        r["batch_date"], r["created_at"], r["completed_at"]])
        self._send(200, ("\ufeff" + buf.getvalue()).encode("utf-8"),
                   "text/csv; charset=utf-8",
                   {"Content-Disposition": "attachment; filename*=UTF-8''" +
                    quote("InquiryCRM-待办清单.csv")})

    # ------------------------------------------------------------ Excel 导出
    def export_customers_xlsx(self, q):
        rows, _ = self._customer_rows(q, 100000)
        ids = [r["id"] for r in rows]
        mark = ",".join("?" for _ in ids) or "NULL"
        with DB_LOCK, connect() as c:
            inq = self._rows(c,
                "SELECT i.id,i.received_at,i.subject,i.from_name,i.from_email,"
                "i.company,i.country,i.products,i.score,i.status,"
                "COALESCE(i.replied,0) AS replied,c.company_name AS customer,"
                "COALESCE(c.importance,'B') AS level,"
                "(SELECT COUNT(*) FROM attachments a WHERE a.inquiry_id=i.id) AS att_count "
                "FROM inquiries i LEFT JOIN customers c ON c.id=i.customer_id "
                "WHERE i.is_inquiry=1 AND i.customer_id IN (%s) "
                "ORDER BY i.received_at DESC LIMIT 5000" % mark, ids) if ids else []
            todos = self._rows(c,
                "SELECT t.id,t.title,t.status,t.priority,t.due_date,t.summary,"
                "t.from_email,t.subject,t.batch_date,t.created_at,t.completed_at,"
                "COALESCE(t.importance,'B') AS level,c.company_name AS customer "
                "FROM todos t LEFT JOIN customers c ON c.id=t.customer_id "
                "WHERE t.customer_id IN (%s) ORDER BY t.id DESC LIMIT 5000" % mark,
                ids) if ids else []
            follow = self._rows(c,
                "SELECT f.id,f.follow_up_time,f.method,f.content,f.next_follow_up_time,"
                "c.company_name AS customer FROM follow_ups f "
                "LEFT JOIN customers c ON c.id=f.customer_id "
                "WHERE f.customer_id IN (%s) ORDER BY f.id DESC LIMIT 3000" % mark,
                ids) if ids else []
            atts = self._rows(c,
                "SELECT a.id,a.file_name,a.size,a.created_at,i.subject,a.inquiry_id "
                "FROM attachments a LEFT JOIN inquiries i ON i.id=a.inquiry_id "
                "WHERE i.customer_id IN (%s) ORDER BY a.id DESC LIMIT 8000" % mark,
                ids) if ids else []

        def level(v):
            return IMPORTANCE.get(v or "B", "B 常规客户")

        cust_sheet = {
            "name": "客户信息",
            "columns": [("客户ID", 9), ("公司名称", 34), ("重要级别", 15),
                        ("级别备注", 26), ("系统建议", 14), ("联系人", 16),
                        ("职位", 14), ("邮箱", 28), ("电话", 18), ("手机", 16),
                        ("国家/地区", 14), ("地址", 30), ("网站", 24),
                        ("分类", 14), ("状态", 12), ("来源", 14),
                        ("询盘数", 10), ("未完成待办", 12), ("附件数", 10),
                        ("财务金额¥", 15), ("首次询盘", 18), ("最近询盘", 18),
                        ("实体类型", 14), ("销售阶段", 13), ("下一步行动", 30),
                        ("客户背景", 40), ("备注", 34), ("建档时间", 18)],
            "rows": [[r["id"], r["company_name"], level(r["level"]),
                      r["importance_note"], level(r["importance_suggested"]),
                      r["contact_person"], r["position"], r["email"], r["phone"],
                      r["mobile"], r["country"], r["address"], r["website"],
                      r["category"], "活跃" if r["status"] == "active" else r["status"],
                      {"legacy": "原系统导入", "manual": "手动创建", "mail_discover": "邮箱发现", "excel": "Excel 导入"}.get(r["source"], "询盘自动建档"),
                      r["inquiry_count_real"], r["todo_open"], r["att_count"],
                      round(float(r["finance_total"] or 0), 2),
                      r["first_inquiry_at"], r["last_at"] or r["last_inquiry_at"],
                      ENTITY_LABEL.get(r["entity_type"], "待判定"),
                      STAGE_LABEL.get(r["stage"], "线索"),
                      r["next_action"], r["background"],
                      r["notes"], r["created_at"]] for r in rows],
        }
        inq_sheet = {
            "name": "询盘明细",
            "columns": [("询盘ID", 9), ("收件时间", 19), ("主题", 42), ("客户", 28),
                        ("重要级别", 14), ("联系人", 16), ("邮箱", 28),
                        ("公司", 26), ("国家", 14), ("产品关键词", 34),
                        ("识别分", 10), ("状态", 12), ("已回复", 10), ("附件数", 10)],
            "rows": [[r["id"], r["received_at"], r["subject"], r["customer"] or r["company"],
                      level(r["level"]), r["from_name"], r["from_email"], r["company"],
                      r["country"], r["products"], r["score"],
                      {"new": "待处理", "processing": "跟进中", "quoted": "已报价",
                       "closed": "已成交", "junk": "无效"}.get(r["status"], r["status"]),
                      "是" if r["replied"] else "否", r["att_count"]] for r in inq],
        }
        todo_sheet = {
            "name": "待办事项",
            "columns": [("待办ID", 9), ("任务", 46), ("状态", 11), ("优先级", 11),
                        ("重要级别", 14), ("到期日", 13), ("客户", 28),
                        ("发件邮箱", 28), ("邮件主题", 42), ("简述", 60),
                        ("生成批次", 13), ("创建时间", 19), ("完成时间", 19)],
            "rows": [[r["id"], r["title"], TODO_STATUS_LABEL.get(r["status"], r["status"]),
                      PRIORITY_LABEL.get(r["priority"], r["priority"]), level(r["level"]),
                      r["due_date"], r["customer"] or "", r["from_email"], r["subject"],
                      r["summary"], r["batch_date"], r["created_at"], r["completed_at"]]
                     for r in todos],
        }
        att_sheet = {
            "name": "附件清单",
            "columns": [("附件ID", 9), ("文件名", 46), ("所属邮件", 42),
                        ("询盘ID", 10), ("大小(字节)", 14), ("归档时间", 19)],
            "rows": [[r["id"], r["file_name"], r["subject"], r["inquiry_id"],
                      r["size"], r["created_at"]] for r in atts],
        }
        follow_sheet = {
            "name": "跟进记录",
            "columns": [("ID", 8), ("时间", 19), ("客户", 28), ("方式", 14),
                        ("内容", 60), ("下次跟进", 19)],
            "rows": [[r["id"], r["follow_up_time"], r["customer"] or "", r["method"],
                      r["content"], r["next_follow_up_time"]] for r in follow],
        }
        note_sheet = {
            "name": "级别说明",
            "columns": [("级别", 18), ("含义", 46), ("建议跟进节奏", 30)],
            "rows": [["A 重点客户", "已成交 / 大额财务记录 / 多次近期询盘的核心客户",
                      "当天回复，优先报价"],
                     ["B 常规客户", "有多次询盘或较多附件的正常往来客户", "1 个工作日内回复"],
                     ["C 观察客户", "偶发询盘、信息较少或尚待验证的客户", "2-3 个工作日内回复"],
                     ["系统建议", "由询盘数量、近 90 天活跃度、附件数、合同与财务金额自动计算",
                      "手动标记的级别不会被自动覆盖"],
                     ["导出时间", now_str(), ""],
                     ["筛选条件", "搜索词：%s；级别：%s；国家：%s" %
                      (q.get("q", ""), q.get("level", ""), q.get("country", "")), ""]],
        }
        data = build_xlsx([cust_sheet, inq_sheet, todo_sheet, att_sheet,
                           follow_sheet, note_sheet])
        name = "客户资料_%s.xlsx" % datetime.now().strftime("%Y%m%d")
        self._send(200, data,
                   "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                   {"Content-Disposition": "attachment; filename*=UTF-8''" + quote(name)})

    def export_todos_xlsx(self, q):
        rows = self.todos(dict(q, size="2000"))["items"]
        data = build_xlsx([{
            "name": "待办清单",
            "columns": [("待办ID", 9), ("任务", 46), ("状态", 11), ("优先级", 11),
                        ("重要级别", 14), ("到期日", 13), ("客户", 28),
                        ("发件邮箱", 28), ("邮件主题", 42), ("简述", 60),
                        ("要点", 60), ("生成批次", 13), ("创建时间", 19),
                        ("完成时间", 19)],
            "rows": [[r["id"], r["title"], TODO_STATUS_LABEL.get(r["status"], r["status"]),
                      PRIORITY_LABEL.get(r["priority"], r["priority"]),
                      IMPORTANCE.get(r.get("importance"), "B 常规客户"), r["due_date"],
                      r["customer"] or "", r["from_email"], r["subject"], r["summary"],
                      "；".join(r.get("points") or []), r["batch_date"], r["created_at"],
                      r["completed_at"]] for r in rows]}])
        name = "待办清单_%s.xlsx" % datetime.now().strftime("%Y%m%d")
        self._send(200, data,
                   "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                   {"Content-Disposition": "attachment; filename*=UTF-8''" + quote(name)})

    # ------------------------------------------------------------ 去重 / 客户 360 / 项目
    def dedupe_candidates(self, q):
        status = q.get("status", "pending")
        with DB_LOCK, connect() as c:
            rows = self._rows(c,
                "SELECT d.*,a.company_name AS a_name,a.email AS a_email,"
                "a.country AS a_country,a.entity_type AS a_type,"
                "COALESCE(a.importance,'B') AS a_level,"
                "(SELECT COUNT(*) FROM inquiries i WHERE i.customer_id=a.id) AS a_inq,"
                "b.company_name AS b_name,b.email AS b_email,b.country AS b_country,"
                "b.entity_type AS b_type,COALESCE(b.importance,'B') AS b_level,"
                "(SELECT COUNT(*) FROM inquiries i WHERE i.customer_id=b.id) AS b_inq "
                "FROM dedupe_candidates d JOIN customers a ON a.id=d.a_id "
                "JOIN customers b ON b.id=d.b_id WHERE d.status=? "
                "ORDER BY CASE d.tier WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END,"
                "d.score DESC LIMIT 200", (status,))
            counts = self._rows(c, "SELECT tier,COUNT(*) n FROM dedupe_candidates "
                                   "WHERE status='pending' GROUP BY tier")
        for r in rows:
            for k in ("keys_json", "conflicts_json"):
                try:
                    r[k.replace("_json", "")] = json.loads(r.get(k) or "[]")
                except Exception:
                    r[k.replace("_json", "")] = []
            r["a_type_label"] = ENTITY_LABEL.get(r["a_type"], "待判定")
            r["b_type_label"] = ENTITY_LABEL.get(r["b_type"], "待判定")
        return {"items": rows, "total": len(rows), "counts": counts,
                "labels": ENTITY_LABEL}

    def customer_geo(self):
        """客户按国家聚合，供地图打点；同时回传高德 Key 是否已配置。"""
        with DB_LOCK, connect() as c:
            rows = self._rows(c,
                "SELECT COALESCE(NULLIF(TRIM(country),''),'未填写') AS country,"
                "COUNT(*) AS n,"
                "SUM(CASE WHEN COALESCE(importance,'B')='A' THEN 1 ELSE 0 END) AS a_cnt,"
                "SUM(CASE WHEN entity_type='buyer' THEN 1 ELSE 0 END) AS buyer_cnt,"
                "SUM(CASE WHEN entity_type='logistics' THEN 1 ELSE 0 END) AS logi_cnt,"
                "SUM(CASE WHEN entity_type='supplier' THEN 1 ELSE 0 END) AS sup_cnt,"
                "GROUP_CONCAT(company_name,'||') AS names "
                "FROM customers WHERE " + ACTIVE_CUSTOMER +
                " GROUP BY COALESCE(NULLIF(TRIM(country),''),'未填写') "
                "ORDER BY n DESC")
        items = []
        for r in rows:
            names = [x for x in (r["names"] or "").split("||") if x][:8]
            items.append({"country": r["country"], "count": r["n"],
                          "a_count": r["a_cnt"] or 0, "buyer": r["buyer_cnt"] or 0,
                          "logistics": r["logi_cnt"] or 0, "supplier": r["sup_cnt"] or 0,
                          "names": names})
        agg = geo.aggregate(items)
        cfg = load_config()
        mk = (cfg.get("map") or {}).get("amap_key") or ""
        sec = (cfg.get("map") or {}).get("amap_security") or ""
        return {"ok": True, "items": agg["items"], "countries": agg["countries"],
                "total": len_items_total(items), "plotted": agg["plotted"],
                "unknown": agg["unknown"], "unknown_samples": agg["unknown_samples"],
                "amap_key_set": bool(mk.strip()),
                "amap_key": mk.strip(), "amap_security": sec.strip()}

    def merge_logs(self):
        with DB_LOCK, connect() as c:
            rows = self._rows(c,
                "SELECT m.*,w.company_name AS winner_name,l.company_name AS loser_name "
                "FROM entity_merge_log m LEFT JOIN customers w ON w.id=m.winner_id "
                "LEFT JOIN customers l ON l.id=m.loser_id ORDER BY m.id DESC LIMIT 50")
        return {"items": rows}

    def project_export(self, pid, fmt, q):
        with DB_LOCK, connect() as c:
            p = c.execute("SELECT name FROM projects WHERE id=?", (pid,)).fetchone()
            name = knowledge.safe_filename(p["name"] if p else "项目", 40)
            if fmt == "md":
                body = knowledge.export_markdown(c, pid).encode("utf-8")
                ctype, ext = "text/markdown; charset=utf-8", "md"
            elif fmt == "mermaid":
                body = knowledge.export_mermaid(
                    c, pid, q.get("kind", "mindmap")).encode("utf-8")
                ctype, ext = "text/plain; charset=utf-8", "mmd"
            elif fmt == "obsidian":
                body = knowledge.export_obsidian(c, pid)
                ctype, ext = "application/zip", "zip"
            else:
                body = json.dumps(knowledge.export_json(c, pid), ensure_ascii=False,
                                  indent=2, default=_json_default).encode("utf-8")
                ctype, ext = "application/json; charset=utf-8", "json"
        self._send(200, body, ctype,
                   {"Content-Disposition": "attachment; filename*=UTF-8''" +
                    quote("%s_知识树.%s" % (name, ext))})

    # ------------------------------------------------------------ POST
    def do_POST(self):
        global ACCESS_HASH
        p = urlparse(self.path).path
        if p == "/api/window/show":
            if (self.client_address[0] or "") not in ("127.0.0.1", "::1") or \
                    self.headers.get("X-TradeDesk-Launcher") != "1":
                return self._send(403, b"forbidden", "text/plain")
            cb = _SHOW_WINDOW_CB
            shown = False
            if callable(cb):
                try:
                    cb()
                    shown = True
                except Exception:
                    shown = False
            return self._json({"ok": True, "shown": shown})
        if p == "/api/shutdown":
            # 只给本机的启动器用：新版本启动时请旧版本让出端口。
            # 要求自定义请求头，网页里的脚本跨域发不出这个头，别的网站没法借浏览器关掉服务。
            if (self.client_address[0] or "") not in ("127.0.0.1", "::1") or \
                    self.headers.get("X-TradeDesk-Launcher") != "1":
                return self._send(403, b"forbidden", "text/plain")
            self._send(200, b"bye", "text/plain")
            threading.Timer(0.3, lambda: os._exit(0)).start()
            return
        if p == "/api/login-form":
            try:
                n = int(self.headers.get("Content-Length", 0))
                raw = self.rfile.read(n).decode("utf-8", "replace")
                key = parse_qs(raw).get("key", [""])[0]
                form = parse_qs(raw)
            except Exception:
                key, form = "", {}
            remember = form.get("remember", [""])[0] in ("1", "true", "on")
            cfg_days = int(((load_config().get("auth") or {}).get("remember_days") or 30))
            with locked_db() as c:
                acc_on = accounts.enabled(c)
                if acc_on:
                    r = accounts.login(c, form.get("username", [""])[0], form.get("password", [""])[0],
                                       self.client_address[0] or "",
                                       days=(cfg_days if remember else accounts.SESSION_DAYS))
            if acc_on:
                if not r["ok"]:
                    return self._send(200, user_login_page(r["message"], self._login_ctx(True)).encode("utf-8"),
                                      "text/html; charset=utf-8")
                self.send_response(303)
                self.send_header("Location", "/")
                self.send_header("Set-Cookie", "%s=%s; Path=/; SameSite=Lax; HttpOnly; Max-Age=%d"
                                 % (accounts.COOKIE, r["token"], int(r.get("days") or accounts.SESSION_DAYS) * 86400))
                self.send_header("Set-Cookie", "td_logged_out=; Path=/; Max-Age=0; SameSite=Lax; HttpOnly")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if "username" in form or not ACCESS_HASH:
                return self._send(
                    200,
                    user_login_page(
                        "当前为全新安装实例，尚未创建管理员账号，请先完成下方「首次企业初始化」设置用户名和密码。",
                        self._login_ctx(False),
                    ).encode("utf-8"),
                    "text/html; charset=utf-8",
                )
            if ACCESS_HASH and hmac.compare_digest(key_hash(key), ACCESS_HASH):
                return self._login_ok(key)
            return self._login_form("口令不正确，请重试")
        # 别的网站不能借用你浏览器里的登录状态往这里提交数据
        origin = self.headers.get("Origin") or ""
        if origin and urlparse(origin).netloc != (self.headers.get("Host") or ""):
            return self._json({"ok": False, "message": "来源不对，已拒绝"}, 403)
        if not self._gate(p):
            return
        b = self._body(220 * 1024 * 1024 if p == "/api/system/update/upload"
                       else (32 * 1024 * 1024 if p in ("/api/docs/upload",
                                                   "/api/documents/upload",
                                                   "/api/filing/upload",
                                                   "/api/track/upload",
                                                   "/api/customers/excel/preview",
                                                   "/api/payments/ai/extract",
                                                   "/api/quote/profiles/import",
                                                   "/api/quote/materials/import",
                                                   "/api/voice/transcribe")
                             else 4 * 1024 * 1024))
        if p == "/office/callback":
            fid = office_online.check_sig({k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}, "cb")
            if not fid:
                return self._json({"error": 1, "message": "签名无效"}, 403)
            with locked_db() as c:
                return self._json(office_online.callback(c, fid, b, self.headers.get("Authorization") or ""))
        try:
            if p == "/api/login":
                key = (b.get("key") or "").strip()
                if ACCESS_HASH and hmac.compare_digest(key_hash(key), ACCESS_HASH):
                    return self._login_ok(key)
                return self._json({"ok": False, "message": "口令不正确"}, 401)
            if p == "/api/sync":
                return self._json(run_sync(b.get("kind", "all"), background=True))
            if p == "/api/settings":
                cfg = load_config()
                for section in ("imap", "smtp", "local", "rules", "todo",
                                "network", "backup", "map", "notifications"):
                    if isinstance(b.get(section), dict):
                        cfg[section].update(b[section])
                for k in ("poll_minutes", "auto_sync_on_start", "legacy_db"):
                    if k in b:
                        cfg[k] = b[k]
                # 安全：访问口令哈希与监听地址不允许通过普通设置接口改写
                save_config(cfg)
                log("INFO", "系统设置已更新")
                return self._json({"ok": True, "message": "设置已保存"})
            if p == "/api/password":
                pwd = (b.get("password") or "").strip()
                if not pwd:
                    return self._json({"ok": False, "message": "授权码不能为空"})
                set_password(pwd)
                log("INFO", "IMAP 授权码已更新（DPAPI 加密保存）")
                return self._json({"ok": True, "message": "授权码已加密保存到本机"})
            if p == "/api/test-imap":
                cfg = load_config()
                if isinstance(b.get("imap"), dict):
                    cfg["imap"].update(b["imap"])
                return self._json(test_imap(cfg, b.get("password", "")))
            if p == "/api/compose/send":
                return self._json(compose.send_reply(b))
            if p == "/api/compose/mark":
                return self._json(compose.mark_replied_manual(b))
            if p == "/api/test-smtp":
                return self._json(compose.test_smtp(b))
            if p == "/api/inquiry/update":
                iid = int(b.get("id", 0))
                with DB_LOCK, connect() as c:
                    fields, vals = [], []
                    for k in ("status", "notes", "customer_id", "is_inquiry", "replied"):
                        if k in b:
                            fields.append(k + "=?"); vals.append(b[k])
                    if b.get("status") in ("quoted", "closed") and "replied" not in b:
                        fields.append("replied=?"); vals.append(1)
                    if fields:
                        c.execute("UPDATE inquiries SET " + ",".join(fields) + " WHERE id=?",
                                  vals + [iid])
                    # 已报价 / 已成交 / 无效 / 归档：这封询盘的「回复」待办没必要再挂着
                    if b.get("status") in ("quoted", "closed", "junk", "archived"):
                        c.execute("UPDATE todos SET status='done', completed_at=? WHERE inquiry_id=? "
                                  "AND status='open' AND kind='reply'", (now_str(), iid))
                return self._json({"ok": True, "message": "已更新"})
            if p == "/api/customer/update":
                cid = int(b.get("id", 0))
                allowed = ("company_name", "contact_person", "email", "phone", "mobile",
                           "country", "address", "position", "website", "category",
                           "status", "notes", "importance", "importance_note",
                           "entity_type", "stage", "next_action", "next_action_at",
                           "owner", "background", "risk_level")
                fields = [k + "=?" for k in allowed if k in b]
                vals = [b[k] for k in allowed if k in b]
                if "importance" in b:
                    fields.append("importance_set_at=?"); vals.append(now_str())
                if fields:
                    with DB_LOCK, connect() as c:
                        c.execute("UPDATE customers SET " + ",".join(fields) + " WHERE id=?",
                                  vals + [cid])
                return self._json({"ok": True, "message": "客户资料已更新"})
            if p == "/api/customer/add":
                name = (b.get("company_name") or "").strip()
                if not name:
                    return self._json({"ok": False, "message": "公司名称不能为空"})
                with DB_LOCK, connect() as c:
                    hit = sea.check_collision(c, name, b.get("email", ""))
                    if hit and not b.get("force"):
                        return self._json({
                            "ok": False,
                            "collision": True,
                            "existing": hit,
                            "message": "客户库已存在「%s」（归属：%s），为防撞单已拦截新建"
                                       % (hit["company_name"], hit.get("owner") or "公海池"),
                        })
                    u = self._user or accounts.LOCAL_ADMIN
                    uid = int(u.get("id") or 0)
                    uname = str(u.get("name") or u.get("username") or "管理员")
                    cur = c.execute(
                        "INSERT OR IGNORE INTO customers(company_name,contact_person,email,"
                        "phone,country,notes,source,owner_id,owner,pool_status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (name, b.get("contact_person", ""), b.get("email", ""),
                         b.get("phone", ""), b.get("country", ""), b.get("notes", ""),
                         "manual", uid, uname if uid > 0 else "", "private", now_str()))
                return self._json({"ok": True, "message": "客户已添加并归属您名下", "id": cur.lastrowid})
            if p == "/api/followup/add":
                cid = int(b.get("customer_id", 0))
                with DB_LOCK, connect() as c:
                    cur = c.execute(
                        "INSERT INTO follow_ups(customer_id,follow_up_time,method,content,"
                        "next_follow_up_time,created_at,direction,channel,contact_person,"
                        "next_action,outcome,stage,owner) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (cid, now_str(), b.get("method", "邮件"),
                         b.get("content", ""), b.get("next_follow_up_time", ""),
                         now_str(), b.get("direction", "out"), b.get("channel", "邮件"),
                         b.get("contact_person", ""), b.get("next_action", ""),
                         b.get("outcome", ""), b.get("stage", ""), b.get("owner", "")))
                    if b.get("next_action"):
                        c.execute("UPDATE customers SET next_action=?,next_action_at=? "
                                  "WHERE id=?", (b["next_action"],
                                                 b.get("next_action_at", ""), cid))
                    entity.add_activity(c, cid, "followup", "follow_ups", cur.lastrowid,
                                        "跟进记录", b.get("content", "")[:200],
                                        b.get("owner", "") or "user")
                return self._json({"ok": True, "message": "跟进记录已保存并写入客户时间线"})
            if p == "/api/migrate":
                return self._json(import_legacy(b.get("path", ""), bool(b.get("force"))))
            if p == "/api/reanalyze":
                return self._json(reanalyze())
            if p == "/api/reset-cursor":
                with DB_LOCK, connect() as c:
                    c.execute("DELETE FROM settings WHERE k LIKE 'imap_last_uid%'")
                return self._json({"ok": True, "message": "IMAP 增量游标已清空，下次同步会重新扫描近一年的邮件"})
            if p == "/api/daily/run":
                return self._json(build_daily(
                    force=bool(b.get("force", True)), day=(b.get("day") or "").strip() or None))
            if p == "/api/todo/add":
                title = (b.get("title") or "").strip()
                if not title:
                    return self._json({"ok": False, "message": "任务标题不能为空"})
                with DB_LOCK, connect() as c:
                    level = b.get("importance")
                    if not level and b.get("customer_id"):
                        lv = c.execute("SELECT importance FROM customers WHERE id=?",
                                       (b["customer_id"],)).fetchone()
                        level = (lv["importance"] if lv else "B") or "B"
                    cur = c.execute(
                        "INSERT INTO todos(title,kind,priority,status,due_date,summary,"
                        "detail,customer_id,inquiry_id,from_email,subject,importance,auto,"
                        "batch_date,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (title, b.get("kind") or "custom", b.get("priority") or "normal",
                         "open", b.get("due_date") or datetime.now().strftime("%Y-%m-%d"),
                         b.get("summary", ""), b.get("detail", ""),
                         b.get("customer_id") or None, b.get("inquiry_id") or None,
                         b.get("from_email", ""), b.get("subject", ""),
                         level or "B", 0,
                         datetime.now().strftime("%Y-%m-%d"), now_str()))
                notifier.trigger_scan_soon()
                return self._json({"ok": True, "id": cur.lastrowid, "message": "待办已创建"})
            if p == "/api/todo/update":
                tid = int(b.get("id", 0))
                allowed = ("title", "status", "priority", "due_date", "notes",
                           "customer_id", "summary")
                fields = [k + "=?" for k in allowed if k in b]
                vals = [b[k] for k in allowed if k in b]
                status = b.get("status", "")
                if status == "done":
                    fields.append("completed_at=?"); vals.append(now_str())
                elif "status" in b:
                    fields.append("completed_at=?"); vals.append("")
                with DB_LOCK, connect() as c:
                    if fields:
                        c.execute("UPDATE todos SET " + ",".join(fields) + " WHERE id=?",
                                  vals + [tid])
                    if status in ("done", "ignored"):
                        row = c.execute("SELECT inquiry_id FROM todos WHERE id=?",
                                        (tid,)).fetchone()
                        if row and row["inquiry_id"]:
                            # 回复待办勾掉了，询盘也不该再出现在「该回的询盘」里
                            c.execute("UPDATE inquiries SET replied=1, status=CASE WHEN status='new' "
                                      "THEN 'processing' ELSE status END WHERE id=?",
                                      (row["inquiry_id"],))
                return self._json({"ok": True, "message": "待办已更新"})
            if p == "/api/todo/delete":
                tid = int(b.get("id", 0))
                with DB_LOCK, connect() as c:
                    c.execute("DELETE FROM todos WHERE id=? AND auto=0", (tid,))
                return self._json({"ok": True, "message": "手动待办已删除"})
            if p == "/api/customer/auto-level":
                return self._json(refresh_suggestions(apply_auto=bool(b.get("apply", True))))
            if p == "/api/access-key":
                if (self.client_address[0] or "") not in ("127.0.0.1", "::1"):
                    return self._json({"ok": False, "message": "请在本机修改访问口令"}, 403)
                key = (b.get("key") or "").strip()
                if len(key) < 4:
                    return self._json({"ok": False, "message": "口令至少 4 位"})
                cfg = load_config()
                cfg.setdefault("network", {})["access_key_hash"] = key_hash(key)
                save_config(cfg)
                ACCESS_HASH = cfg["network"]["access_key_hash"]
                (BASE / "访问口令.txt").write_text(
                    "InquiryCRM 局域网访问口令：%s\n"
                    "局域网地址：http://%s:%d/\n"
                    "本机访问：http://127.0.0.1:%d/ （本机免口令）\n"
                    % (key, lan_ip(), PORT, PORT), encoding="utf-8")
                log("INFO", "局域网访问口令已更新")
                return self._json({"ok": True, "message": "访问口令已更新，局域网设备需重新输入"})
            if p == "/api/push-digest":
                from todo import push_webhook
                cfg = load_config()
                url = (cfg.get("todo", {}).get("webhook") or "").strip()
                if not url:
                    return self._json({"ok": False, "code": "no_webhook",
                                       "message": "还没有配置 Webhook 地址，请到「系统设置 → 每日整理」填写后再试"})
                d = get_digest(b.get("day") or None)
                if not d.get("exists"):
                    return self._json({"ok": False, "code": "no_digest",
                                       "message": "当天还没有简报，请先点「立即整理今日邮件」"})
                ok, note = push_webhook(url, d["content"], d["day"], {})
                log("INFO" if ok else "WARN", "简报 Webhook 推送%s：%s"
                    % ("成功" if ok else "失败", note))
                return self._json({"ok": ok, "code": "ok" if ok else "push_failed",
                                   "detail": note, "day": d["day"],
                                   "message": ("推送成功" if ok else "推送失败：" + note)})
            # ---- v4.1：实体去重、客户 360、文档解析、项目知识树 ----
            if p == "/api/dedupe/scan":
                with DB_LOCK, connect() as c:
                    ids = [r[0] for r in c.execute(
                        "SELECT id FROM customers WHERE merged_into IS NULL "
                        "OR merged_into=0")]
                    for cid in ids:
                        entity.rebuild_aliases(c, cid)
                    r = entity.scan_candidates(c)
                log("INFO", r["message"])
                return self._json(r)
            if p == "/api/customer/cleanup":
                act = str(b.get("action") or "scan")
                if act == "scan":
                    return self._json(cust_clean.scan(str(b.get("q") or "")))
                if act == "preview":
                    return self._json(cust_clean.preview(b.get("ids") or []))
                if act == "delete":
                    return self._json(cust_clean.delete_customers(b))
                return self._json({"ok": False, "message": "未知操作：%s" % act})
            if p == "/api/customer/merge":
                keep = int(b.get("keep_id", 0) or 0)
                merge = int(b.get("merge_id", 0) or 0)
                reason = str(b.get("reason") or "")[:200]
                if not keep or not merge:
                    return self._json({"ok": False, "message": "请先选择要保留与要并入的客户"})
                if keep == merge:
                    return self._json({"ok": False, "message": "不能与自身合并"})
                with DB_LOCK, connect() as c:
                    r = entity.merge_customers(c, keep, merge, decision="manual",
                                               force_winner=keep, reason=reason)
                    if r.get("ok"):
                        c.execute("UPDATE dedupe_candidates SET status='merged',"
                                  "decided_at=? WHERE status='pending' AND "
                                  "((a_id=? AND b_id=?) OR (a_id=? AND b_id=?))",
                                  (now_str(), keep, merge, merge, keep))
                        row = c.execute("SELECT id FROM entity_merge_log "
                                        "ORDER BY id DESC LIMIT 1").fetchone()
                        r["log_id"] = row[0] if row else 0
                        wname = c.execute("SELECT company_name FROM customers WHERE id=?",
                                          (r["winner"],)).fetchone()
                        r["winner_name"] = wname[0] if wname else ""
                        r["message"] = ("已并入「%s」：#%d 的关联记录已全部转移，"
                                        "可在底部点「撤销」还原" % (r["winner_name"], merge))
                if r.get("ok"):
                    log("INFO", r["message"])
                return self._json(r)
            if p == "/api/merge/undo":
                with DB_LOCK, connect() as c:
                    r = entity.undo_merge(c, int(b.get("log_id", 0) or 0))
                if r.get("ok"):
                    log("INFO", r["message"])
                return self._json(r)
            if p == "/api/dedupe/merge":
                a, b2 = int(b.get("a_id", 0)), int(b.get("b_id", 0))
                with DB_LOCK, connect() as c:
                    r = entity.merge_customers(c, a, b2, b.get("decision", "confirmed"))
                    if r.get("ok"):
                        c.execute("UPDATE dedupe_candidates SET status='merged',"
                                  "decided_at=? WHERE status='pending' AND "
                                  "((a_id=? AND b_id=?) OR (a_id=? AND b_id=?))",
                                  (now_str(), a, b2, b2, a))
                if r.get("ok"):
                    log("INFO", r["message"])
                return self._json(r)
            if p == "/api/dedupe/ignore":
                cid_pair = int(b.get("id", 0))
                with DB_LOCK, connect() as c:
                    c.execute("UPDATE dedupe_candidates SET status='ignored',"
                              "decided_at=? WHERE id=?", (now_str(), cid_pair))
                return self._json({"ok": True, "message": "已标记「非重复」，不再提示"})
            if p == "/api/dedupe/undo":
                with DB_LOCK, connect() as c:
                    return self._json(entity.undo_merge(c, int(b.get("log_id", 0))))
            if p == "/api/entity/classify":
                with DB_LOCK, connect() as c:
                    r = entity.classify_all(c, bool(b.get("overwrite", False)))
                    for cid in [x[0] for x in c.execute(
                            "SELECT id FROM customers WHERE merged_into IS NULL "
                            "OR merged_into=0")]:
                        entity.rebuild_aliases(c, cid)
                log("INFO", r["message"])
                return self._json(r)
            if p == "/api/entity/verify":
                cid = int(b.get("id", 0))
                with DB_LOCK, connect() as c:
                    row = c.execute("SELECT email,website FROM customers WHERE id=?",
                                    (cid,)).fetchone()
                    if not row:
                        return self._json({"ok": False, "message": "客户不存在"})
                    domain = (b.get("domain") or "").strip() or \
                        ((row["email"] or "").rsplit("@", 1)[-1] if "@" in
                         (row["email"] or "") else "")
                    r = entity.verify_domain(domain)
                    if r.get("ok"):
                        c.execute("INSERT OR IGNORE INTO customer_profiles(customer_id) "
                                  "VALUES(?)", (cid,))
                        c.execute("UPDATE customer_profiles SET verify_at=?,verify_url=?,"
                                  "verify_summary=?,domain=?,updated_at=? WHERE customer_id=?",
                                  (now_str(), r.get("url", ""),
                                   "标题：%s\n简介：%s\n命中：%s" % (
                                       r.get("title", ""), r.get("description", ""),
                                       "、".join(r.get("hits", {}).get("logistics", []))),
                                   domain, now_str(), cid))
                        entity.add_activity(c, cid, "verify", "customer", cid,
                                            "联网核验", r.get("title", "")[:120])
                return self._json(r)
            if p == "/api/customer/profile":
                cid = int(b.get("customer_id", 0))
                allowed = ("legal_name", "brand_name", "english_name", "local_name",
                           "group_name", "website", "domain", "country", "region",
                           "city", "industry", "company_size", "business_type",
                           "purchase_pattern", "payment_terms", "source_channel",
                           "certification", "credit_note", "risk_level", "background")
                with DB_LOCK, connect() as c:
                    c.execute("INSERT OR IGNORE INTO customer_profiles(customer_id,"
                              "updated_at) VALUES(?,?)", (cid, now_str()))
                    fields = [k + "=?" for k in allowed if k in b]
                    if fields:
                        c.execute("UPDATE customer_profiles SET " + ",".join(fields) +
                                  ",updated_at=? WHERE customer_id=?",
                                  [b[k] for k in allowed if k in b] + [now_str(), cid])
                    entity.rebuild_aliases(c, cid)
                    if b.get("background"):
                        c.execute("UPDATE customers SET background=? WHERE id=?",
                                  (b["background"], cid))
                    entity.add_activity(c, cid, "note", "customer_profile", cid,
                                        "更新客户背景画像", "已保存背景信息字段")
                return self._json({"ok": True, "message": "客户背景画像已保存"})
            if p == "/api/customer/stage":
                cid = int(b.get("id", 0))
                stage = (b.get("stage") or "lead").strip()
                with DB_LOCK, connect() as c:
                    c.execute("UPDATE customers SET stage=?,next_action=COALESCE(?,next_action),"
                              "next_action_at=COALESCE(?,next_action_at),owner=COALESCE(?,owner) "
                              "WHERE id=?",
                              (stage, b.get("next_action"), b.get("next_action_at"),
                               b.get("owner"), cid))
                    entity.add_activity(c, cid, "note", "customer", cid,
                                        "阶段变更", "阶段 → " + STAGE_LABEL.get(stage, stage))
                return self._json({"ok": True, "message": "阶段已更新"})
            if p == "/api/projects":
                with DB_LOCK, connect() as c:
                    return self._json(knowledge.create_project(c, b))
            m = re.fullmatch(r"/api/projects/(\d+)/nodes", p)
            if m:
                with DB_LOCK, connect() as c:
                    r = knowledge.commit_draft(c, int(m.group(1)),
                                               b.get("draft", []),
                                               b.get("doc_id") or None,
                                               b.get("parent_id") or None)
                    if r.get("ok"):
                        proj = c.execute("SELECT customer_id FROM projects WHERE id=?",
                                         (int(m.group(1)),)).fetchone()
                        if proj and proj["customer_id"]:
                            entity.add_activity(
                                c, proj["customer_id"], "project", "projects",
                                int(m.group(1)), "项目节点入库",
                                "确认 %d 个节点" % r["count"])
                return self._json(r)
            if p == "/api/project/map":
                with DB_LOCK, connect() as c:
                    return self._json(knowledge.sync_map(
                        c, int(b.get("project_id", 0)), b.get("nodes") or []))
            if p == "/api/node":
                with DB_LOCK, connect() as c:
                    return self._json(knowledge.upsert_node(c, int(b.get("project_id", 0)), b))
            if p == "/api/node/delete":
                with DB_LOCK, connect() as c:
                    return self._json(knowledge.delete_node(
                        c, int(b.get("project_id", 0)), int(b.get("id", 0))))
            if p == "/api/node/edge":
                with DB_LOCK, connect() as c:
                    return self._json(knowledge.add_edge(c, int(b.get("project_id", 0)), b))
            if p == "/api/node/ref":
                with DB_LOCK, connect() as c:
                    return self._json(knowledge.add_ref(c, int(b.get("node_id", 0)), b))
            if p == "/api/docs/upload":
                pid = int(b.get("project_id", 0))
                if not pid:
                    return self._json({"ok": False, "message": "请先选择项目"})
                r = doc_parser.save_upload(pid, b.get("file_name", ""),
                                           b.get("data_base64", ""))
                if not r.get("ok"):
                    return self._json(r)
                with DB_LOCK, connect() as c:
                    cur = c.execute(
                        "INSERT INTO project_docs(project_id,file_name,file_path,size,"
                        "ext,text_path,parse_status,parse_summary,capability,"
                        "evidence_json,uploaded_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (pid, r["file_name"], r["file_path"], r["size"], r["ext"],
                         r["text_path"], r["parse_status"], r["parse_summary"],
                         r["capability"],
                         json.dumps({"method": r["parse_method"],
                                     "source": r["file_name"]}, ensure_ascii=False),
                         now_str()))
                    doc_id = cur.lastrowid
                    proj = c.execute("SELECT customer_id FROM projects WHERE id=?",
                                     (pid,)).fetchone()
                    if proj and proj["customer_id"]:
                        entity.add_activity(c, proj["customer_id"], "doc",
                                            "project_docs", doc_id, "上传项目文档",
                                            r["file_name"])
                r["doc_id"] = doc_id
                r["outline"] = doc_parser.extract_outline(r["text"]) if r["text"] else {
                    "ok": False, "count": 0, "draft": [], "message": "无可用文本"}
                r.pop("text", None)
                r["message"] = "文件已保存并解析，生成 %d 个节点草案（未入库）" % \
                    r["outline"].get("count", 0)
                return self._json(r)
            if p == "/api/docs/parse":
                return self._json(doc_parser.extract_outline(b.get("text", "")))
            if p == "/api/documents/upload":
                # 先在事务内完成落盘与入库并提交，再发响应：
                # 客户端中途断开时不会回滚已归档的记录。
                with DB_LOCK, connect() as c:
                    result = documents.upload_one(c, b)
                    c.commit()
                # 上传即解析：关联了项目就把内容挂成知识树分支（可关）
                if result.get("ok"):
                    result["tree"] = _attach_doc_tree(result, b)
                return self._json(result)
            if p == "/api/documents/update":
                return self._json(documents.update_doc(b))
            if p == "/api/trash/restore":
                return self._json(trash.restore(b))
            if p == "/api/trash/purge":
                return self._json(trash.purge(b))
            if p == "/api/trash/empty":
                return self._json(trash.empty_all())
            if p == "/api/documents/delete":
                return self._json(documents.delete_doc(b))
            if p == "/api/documents/reparse":
                return self._json(documents.reparse(b))
            if p == "/api/backup/run":
                return self._json(backup.run_backup(
                    trigger="manual", note=b.get("note", ""),
                    mode=b.get("mode") or "auto"))
            if p == "/api/backup/verify":
                return self._json(backup.verify_backup(b.get("file", "")))
            if p == "/api/backup/restore":
                return self._json(backup.restore_backup(b.get("file", "")))
            if p == "/api/backup/delete":
                return self._json(backup.delete_backup(b.get("file", "")))
            if p == "/api/payments/contract":
                with DB_LOCK, connect() as c:
                    return self._json(payment.save_contract(c, b))
            ip = self.client_address[0] or ""
            if self._user is not None:
                with locked_db() as c:
                    accounts.audit_request(c, self._user, ip, p, b)
            if p in ops.NOLOCK_POST:                 # 要联网调用模型的，不能一直占着数据库锁
                return self._json(ops.NOLOCK_POST[p](locked_db, b))
            if p.startswith("/api/ops/"):
                with locked_db() as c:
                    r = ops.handle(c, "POST", p, b)
                if r is not None:
                    return self._json(r)
            if p.startswith("/api/customers/discover/") or p.startswith("/api/customers/excel/") or p == "/api/customers/imports/undo":
                with locked_db() as c:
                    r = cust_intake.handle_post(c, p, b)
                if r is not None:
                    return self._json(r)
            if p == "/api/net/settings":
                return self._json(netfix.save_settings(b))
            if p == "/api/clientlog":                 # 页面脚本出错的记录（只记日志，不改任何数据）
                log("ERROR", "页面脚本出错：%s %s" % (str(b.get("message") or "")[:300], str(b.get("stack") or "")[:800].replace("\n", " | ")))
                return self._json({"ok": True})
            if p in tracking.NOLOCK:                  # 拉 AIS、调 AI 认提单：联网时不占数据库锁
                return self._json(tracking.handle_nolock(locked_db, p, b))
            if p.startswith("/api/track/"):
                with locked_db() as c:
                    r = tracking.handle_post(c, p, b)
                if r is not None:
                    return self._json(r)
            if p.startswith("/api/earth/"):
                with locked_db() as c:
                    r = earth.handle(c, "POST", p, b)
                if r is not None:
                    return self._json(r)
            if p == "/api/filing/extract":
                return self._json(filing_extract.start(locked_db, int(b.get("customer_id") or 0) or None))
            if p == "/api/filing/ai_read":
                return self._json(filing_extract.ai_read(locked_db, b))
            if p == "/api/filing/office":
                return self._json(office_online.save_settings(b))
            if p == "/api/filing/open_local":
                return self._json(self.filing_open_local(int(b.get("id") or 0), bool(b.get("reveal"))))
            if p.startswith("/api/filing/"):
                with locked_db() as c:
                    r = filing.handle(c, "POST", p, b)
                if r is not None:
                    return self._json(r)
            if p == "/api/auth/login":
                remember = bool(b.get("remember", True))
                cfg_days = int(((load_config().get("auth") or {}).get("remember_days") or 30))
                with locked_db() as c:
                    if not accounts.enabled(c):
                        return self._json({"ok": False, "message": "尚未启用账号登录，请先创建管理员账号"}, 400)
                    r = accounts.login(c, b.get("username", ""), b.get("password", ""), ip,
                                       days=(cfg_days if remember else accounts.SESSION_DAYS))
                if not r.get("ok"):
                    return self._json(r, 401)
                hdrs = {
                    "Set-Cookie": "%s=%s; Path=/; SameSite=Lax; HttpOnly; Max-Age=%d"
                                  % (accounts.COOKIE, r["token"], int(r.get("days") or accounts.SESSION_DAYS) * 86400)
                }
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Set-Cookie", hdrs["Set-Cookie"])
                self.send_header("Set-Cookie", "td_logged_out=; Path=/; Max-Age=0; SameSite=Lax; HttpOnly")
                payload = json.dumps({"ok": True, "user": r["user"]}, ensure_ascii=False).encode("utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return
            if p == "/api/auth/bootstrap":
                if not is_local(self):
                    return self._json({"ok": False, "message": "初始化首个管理员只能在本机操作"}, 403)
                with locked_db() as c:
                    if accounts.enabled(c):
                        return self._json({"ok": False, "message": "已存在管理员账号，请直接登录"}, 400)
                    sr = accounts.save_user(c, {
                        "username": b.get("username", ""),
                        "name": b.get("name", ""),
                        "role": "admin",
                        "password": b.get("password", ""),
                    }, accounts.LOCAL_ADMIN, ip)
                    if not sr.get("ok"):
                        return self._json(sr)
                    lr = accounts.login(c, b.get("username", ""), b.get("password", ""), ip, days=30)
                if b.get("app_name") or b.get("company_cn"):
                    commercial.save_brand({
                        "app_name": b.get("app_name") or "",
                        "company_cn": b.get("company_cn") or "",
                    })
                if b.get("require_local_login"):
                    cfg = load_config()
                    cfg.setdefault("auth", {})["require_local_login"] = True
                    save_config(cfg)
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                if lr.get("ok"):
                    self.send_header("Set-Cookie", "%s=%s; Path=/; SameSite=Lax; HttpOnly; Max-Age=%d"
                                     % (accounts.COOKIE, lr["token"], 30 * 86400))
                    self.send_header("Set-Cookie", "td_logged_out=; Path=/; Max-Age=0; SameSite=Lax; HttpOnly")
                payload = json.dumps({
                    "ok": True,
                    "user": lr.get("user"),
                    "recovery_code": sr.get("recovery_code", ""),
                    "message": "管理员已创建并登录",
                }, ensure_ascii=False).encode("utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return
            if p == "/api/auth/recover":
                with locked_db() as c:
                    r = accounts.recover_password(
                        c, b.get("username", ""), b.get("recovery_code", ""), b.get("password", ""), ip
                    )
                return self._json(r)
            if p == "/api/auth/local-enter":
                if not is_local(self):
                    return self._json({"ok": False, "message": "仅限本机访问使用"}, 403)
                cfg = load_config()
                if (cfg.get("auth") or {}).get("require_local_login", False):
                    return self._json({"ok": False, "message": "管理员已开启本机强制账号登录，请输入账号和密码"}, 403)
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Set-Cookie", "td_logged_out=; Path=/; Max-Age=0; SameSite=Lax; HttpOnly")
                payload = b'{"ok": true}'
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return
            if p == "/api/auth/local-policy":
                if not is_local(self):
                    return self._json({"ok": False, "message": "本机登录策略仅限在本机修改"}, 403)
                cfg = load_config()
                cfg.setdefault("auth", {})["require_local_login"] = bool(b.get("require_local_login"))
                save_config(cfg)
                return self._json({"ok": True, "require_local_login": cfg["auth"]["require_local_login"],
                                   "message": "本机登录策略已更新"})
            if p.startswith("/api/accounts/"):
                with locked_db() as c:
                    if p == "/api/accounts/logout":
                        accounts.logout(c, self._cookie(accounts.COOKIE))
                        self.send_response(200)
                        self.send_header("Content-Type", "application/json; charset=utf-8")
                        self.send_header("Cache-Control", "no-store")
                        self.send_header("Set-Cookie", "%s=; Path=/; Max-Age=0; SameSite=Lax; HttpOnly" % accounts.COOKIE)
                        self.send_header("Set-Cookie", "td_logged_out=1; Path=/; SameSite=Lax; HttpOnly")
                        payload = b'{"ok": true}'
                        self.send_header("Content-Length", str(len(payload)))
                        self.end_headers()
                        self.wfile.write(payload)
                        return
                    if p == "/api/accounts/my-password":
                        return self._json(accounts.change_my_password(c, self._user, b, ip))
                    if not accounts.enabled(c) and not is_local(self):
                        return self._json({"ok": False, "message": "请在装软件的那台电脑上启用账号登录"}, 403)
                    if p == "/api/accounts/user/save":
                        return self._json(accounts.save_user(c, b, self._user, ip))
                    if p == "/api/accounts/user/password":
                        return self._json(accounts.set_password(c, b, self._user, ip))
                    if p == "/api/accounts/recovery-code":
                        uid = int(b.get("id") or (self._user or {}).get("id") or 0)
                        if not uid:
                            adm = c.execute("SELECT id, username FROM users WHERE active=1 AND role='admin' ORDER BY id LIMIT 1").fetchone()
                            if not adm:
                                return self._json({"ok": False, "message": "请先创建管理员账号"})
                            uid = adm["id"]
                        code = accounts.generate_recovery_code(c, uid)
                        accounts.audit(c, self._user, ip, "生成恢复码", "用户#%d" % uid)
                        return self._json({"ok": True, "recovery_code": code, "message": "已生成新离线恢复码，请妥善保管"})
                    if p == "/api/accounts/disable-all":
                        if not is_local(self):
                            return self._json({"ok": False, "message": "关闭账号登录只能在装软件的那台电脑上操作"}, 403)
                        return self._json(accounts.disable_all(c, self._user, ip))
            if p.startswith("/api/system/update/"):
                if p == "/api/system/update/config":
                    return self._json(updater.save_update_config(b))
                if p == "/api/system/update/check":
                    return self._json(updater.check_remote_update(b.get("manifest_url")))
                if p == "/api/system/update/apply_remote":
                    return self._json(updater.apply_remote_update(b.get("manifest_url"), str(b.get("asset_key") or "")))
                if p == "/api/system/update/upload":
                    raw_b64 = str(b.get("data_base64") or "")
                    if "," in raw_b64:
                        raw_b64 = raw_b64.split(",", 1)[1]
                    try:
                        raw = base64.b64decode(raw_b64)
                    except Exception:
                        return self._json({"ok": False, "message": "更新包 Base64 数据无效"})
                    return self._json(updater.apply_update_zip(
                        raw,
                        filename=str(b.get("filename") or "update.zip"),
                        expected_sha256=str(b.get("sha256") or ""),
                        source="offline_zip",
                    ))
            if p.startswith("/api/commercial/"):
                if p == "/api/commercial/brand":
                    return self._json(commercial.save_brand(b))
                if p == "/api/commercial/logo":
                    raw_b64 = str(b.get("data_base64") or "")
                    if "," in raw_b64:
                        raw_b64 = raw_b64.split(",", 1)[1]
                    try:
                        raw = base64.b64decode(raw_b64)
                    except Exception:
                        return self._json({"ok": False, "message": "图片 Base64 数据无效"})
                    return self._json(commercial.save_logo(b.get("filename", "logo.png"), raw))
                if p == "/api/commercial/plugins":
                    return self._json(commercial.save_plugins(b))
                if p == "/api/commercial/license/activate":
                    return self._json(commercial.activate_license(b.get("key", "")))
                if p == "/api/commercial/network":
                    return self._json(commercial.save_network_mode(b))
                if p == "/api/commercial/connectivity":
                    return self._json(commercial.check_connectivity())
                if p == "/api/commercial/desktop":
                    act = str(b.get("action") or "")
                    if act == "shortcut":
                        return self._json(commercial.create_desktop_shortcut())
                    if act == "autostart_on":
                        return self._json(commercial.toggle_autostart(True))
                    if act == "autostart_off":
                        return self._json(commercial.toggle_autostart(False))
                    return self._json({"ok": False, "message": "未知本地部署动作"})
            if p.startswith("/api/sea/"):
                with locked_db() as c:
                    cfg_now = load_config()
                    if p == "/api/sea/claim":
                        return self._json(sea.claim(c, cfg_now, self._user, int(b.get("customer_id") or 0)))
                    if p == "/api/sea/release":
                        return self._json(sea.release(c, cfg_now, self._user, int(b.get("customer_id") or 0), b.get("reason", "")))
                    if p == "/api/sea/assign":
                        return self._json(sea.assign(c, cfg_now, self._user, int(b.get("customer_id") or 0), int(b.get("owner_id") or 0), b.get("reason", "")))
                    if p == "/api/sea/sweep":
                        return self._json(sea.sweep_inactive(c, cfg_now, self._user, b.get("days")))
            if p.startswith("/api/approvals/"):
                if p == "/api/approvals/config":
                    return self._json(commercial.save_plugins({
                        "approval_enabled": bool(b.get("approval_enabled", True)),
                        "min_margin_pct": float(b.get("min_margin_pct") if b.get("min_margin_pct") is not None else 10.0),
                    }))
                with locked_db() as c:
                    if p == "/api/approvals/submit":
                        return self._json(crm_m2.submit_for_approval(c, load_config(), self._user, int(b.get("quotation_id") or 0), b.get("note", "")))
                    if p == "/api/approvals/decide":
                        return self._json(crm_m2.decide_approval(c, load_config(), self._user, int(b.get("quotation_id") or 0), b.get("decision", ""), b.get("note", "")))
            if p.startswith("/api/samples/"):
                with locked_db() as c:
                    if p == "/api/samples/save":
                        return self._json(crm_m2.save_sample(c, load_config(), self._user, b))
                    if p == "/api/samples/status":
                        return self._json(crm_m2.update_sample_status(c, load_config(), self._user, int(b.get("id") or 0), b.get("status", ""), b.get("feedback", "")))
                    if p == "/api/samples/delete":
                        return self._json(crm_m2.delete_sample(c, load_config(), self._user, int(b.get("id") or 0)))
                    if p == "/api/samples/restore":
                        return self._json(crm_m2.restore_sample(c, int(b.get("id") or 0)))
            if p.startswith("/api/visits/"):
                with locked_db() as c:
                    if p == "/api/visits/save":
                        r = crm_m2.save_visit(c, load_config(), self._user, b)
                        return self._json(r, 403 if r.get("forbidden") else 200)
                    if p == "/api/visits/delete":
                        r = crm_m2.delete_visit(c, load_config(), self._user, int(b.get("id") or 0))
                        return self._json(r, 403 if r.get("forbidden") else 200)
                    if p == "/api/visits/restore":
                        return self._json(crm_m2.restore_visit(c, int(b.get("id") or 0)))
            if p.startswith("/api/deals/"):
                with locked_db() as c:
                    if p == "/api/deals/save":
                        r = crm_m2.save_deal(c, load_config(), self._user, b)
                        return self._json(r, 403 if r.get("forbidden") else 200)
                    if p == "/api/deals/stage":
                        r = crm_m2.move_deal_stage(
                            c, load_config(), self._user, int(b.get("id") or 0),
                            b.get("stage", ""), b.get("lost_reason", ""), b.get("probability"),
                        )
                        return self._json(r, 403 if r.get("forbidden") else 200)
                    if p == "/api/deals/to_contract":
                        r = crm_m2.convert_deal_to_contract(c, load_config(), self._user, int(b.get("id") or 0))
                        return self._json(r, 403 if r.get("forbidden") else 200)
                    if p == "/api/deals/seed_from_crm":
                        return self._json(crm_m2.seed_deals_from_crm(c, load_config(), self._user))
                    if p == "/api/deals/delete":
                        r = crm_m2.delete_deal(c, load_config(), self._user, int(b.get("id") or 0))
                        return self._json(r, 403 if r.get("forbidden") else 200)
                    if p == "/api/deals/restore":
                        return self._json(crm_m2.restore_deal(c, int(b.get("id") or 0)))
            if p == "/api/quote/export/contract.docx":
                qobj = b.get("quotation") or b.get("quote") or {}
                qid = int(qobj.get("id") or b.get("quotation_id") or b.get("id") or 0)
                if qid:
                    with locked_db() as c:
                        ok, msg = crm_m2.can_export_quote(c, load_config(), self._user, qid)
                    if not ok:
                        return self._json({"ok": False, "forbidden": True, "message": msg}, 403)
                elif self._user and not self._user.get("local") and self._user.get("role") == "sales" and qobj.get("items"):
                    acfg = crm_m2.approval_config(load_config())
                    m_pct = crm_m2.compute_quote_margin(qobj.get("items"), float(qobj.get("fx_rate") or 7.1), float(qobj.get("target_margin") or 0.14)) * 100.0
                    if acfg["approval_enabled"] and m_pct < acfg["min_margin_pct"] - 1e-6:
                        return self._json({"ok": False, "forbidden": True, "message": "未保存的低毛利报价单（%.1f%% < %.1f%%）请先保存提交主管审批后再导出合同" % (m_pct, acfg["min_margin_pct"])}, 403)
            if p.startswith("/api/skills/"):
                uname = (self._user or {}).get("username", "")
                if p == "/api/skills/run":
                    return self._json(skills.run(locked_db, b, uname))
                if p == "/api/skills/model":
                    return self._json(skills.save_model(b))
                if p == "/api/skills/model/test":
                    return self._json(skills.test_model())
                with locked_db() as c:
                    if p == "/api/skills/prompt":
                        return self._json(skills.prompt_text(c, b))
                    if p == "/api/skills/custom/save":
                        return self._json(skills.save_custom(c, b))
                    if p == "/api/skills/custom/delete":
                        return self._json(skills.delete_custom(c, b))
            if p.startswith("/api/ws/"):
                with DB_LOCK, connect() as c:
                    r = workspace.handle(c, "POST", p, b)
                if r is not None:
                    return self._json(r)
            if p == "/api/payments/shipping":
                with DB_LOCK, connect() as c:
                    return self._json(receivable.save_shipping(c, b))
            if p == "/api/receivable/dun":
                with DB_LOCK, connect() as c:
                    return self._json(receivable.make_dunning_todos(c))
            if p == "/api/payments/batch":
                with DB_LOCK, connect() as c:
                    return self._json(payment.save_batch(c, b))
            if p == "/api/payments/receipt":
                with DB_LOCK, connect() as c:
                    return self._json(payment.save_receipt(c, b))
            if p == "/api/payments/delete":
                with DB_LOCK, connect() as c:
                    return self._json(payment.delete_row(c, b.get("kind", ""),
                                                         int(b.get("id") or 0)))
            if p == "/api/payments/seed":
                with DB_LOCK, connect() as c:
                    r = payment.seed_ogc(c)
                    c.commit()
                return self._json(r)
            if p == "/api/payments/ai/extract":
                return self._json(payment_ai.extract(b))
            if p == "/api/payments/ai/parse-text":
                return self._json(payment_ai.parse_text(b))
            if p == "/api/storage/test":
                return self._json(storage.test(b))
            if p == "/api/storage/save":
                return self._json(storage.save(b))
            if p == "/api/storage/migrate":
                return self._json(storage.migrate(b))
            if p == "/api/file/open":
                return self.open_local_file(b.get("kind", "attachment"), b.get("id"))
            if p == "/api/payments/ai/commit":
                return self._json(payment_ai.commit(b))
            if p == "/api/payments/ai/apply-contract":
                return self._json(payment_ai.apply_contract(b))
            if p == "/api/payments/ai/settings":
                return self._json(payment_ai.save_ai_settings(b))
            if p == "/api/payments/ai/test":
                return self._json(payment_ai.test_ai())
            if p == "/api/maildigest/rebuild":
                r = rebuild_maildigest.build()
                log("INFO", "邮件整编重建：保留 %d 封，忽略广告 %d 封" %
                    (r["kept"], r["ignored_ads"]))
                return self._json({"ok": True,
                    "message": "逐封整编完成：保留 %d 封 / 忽略广告 %d 封 / %d 个分组" %
                               (r["kept"], r["ignored_ads"], len(r["groups"]))})
            if p == "/api/voice/transcribe":
                return self._json(voice_asr.transcribe_b64(b.get("audio_b64", ""), b.get("language"), b.get("use_itn")))
            if p == "/api/voice/settings":
                return self._json(voice_asr.save_settings(b))
            if p == "/api/voice/test":
                return self._json(voice_asr.self_test())
            if p == "/api/voice/download":
                return self._json(voice_asr.start_download())
            if p == "/api/notifications/read":
                with locked_db() as c:
                    return self._json(notifier.mark_read(
                        c,
                        int(b.get("id") or 0),
                        bool(b.get("all")),
                    ))
            if p == "/api/notifications/settings":
                return self._json(notifier.save_settings(b))
            if p == "/api/notifications/test":
                with locked_db() as c:
                    return self._json(notifier.send_test(c))
            handled, mod_res = framework.REGISTRY.dispatch_post(p, b, locked_db, user=self._user)
            if handled:
                if isinstance(mod_res, dict) and mod_res.get("__binary__"):
                    return self._send(200, mod_res["data"], mod_res["ctype"], mod_res.get("headers"))
                return self._json(mod_res)
            return self._json({"ok": False, "message": "未找到：%s" % p}, 404)
        except Exception as e:
            log("ERROR", "POST %s 出错：%s" % (p, e))
            return self._json({"ok": False, "message": str(e)}, 500)


class _QuietHTTPServer(ThreadingHTTPServer):
    """跳过 HTTPServer 默认的 socket.getfqdn()。

    getfqdn 会做一次反向解析；在装了代理/VPN 或 DNS 不稳的机器上，
    它可能让「启动」卡住 30~60 秒（打包后的 exe 上实测必现）。
    服务名对本程序没有任何用处，直接给回环地址即可。
    """
    daemon_threads = True
    allow_reuse_address = True

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = str(host)
        self.server_port = int(port)


def main(open_browser: bool = True):
    import sys
    global PORT, BIND
    args = sys.argv[1:]
    lan = "--lan" in args
    port_args = [a for a in args if a.isdigit()]
    init_db()
    with DB_LOCK, connect() as _c:
        accounts.ensure(_c)
        sea.ensure(_c)
        crm_m2.ensure(_c)
        notifier.ensure(_c)
    framework.register_builtins()
    log("INFO", "=== InquiryCRM / 外贸工作台 v%s 启动 ===" % APP_VERSION)

    def _post_start_housekeeping():
        try:
            with DB_LOCK, connect() as _hc:
                added = entity.backfill_activities(_hc)
                stages = entity.infer_stages(_hc)
                baseline = get_state("v3_entity_baseline")
                if not baseline:
                    r = entity.classify_all(_hc, overwrite=True)
                    for cid in [x[0] for x in _hc.execute(
                            "SELECT id FROM customers WHERE merged_into IS NULL OR merged_into=0")]:
                        entity.rebuild_aliases(_hc, cid)
                    _hc.execute("INSERT INTO settings(k,v) VALUES('v3_entity_baseline','1') "
                                "ON CONFLICT(k) DO UPDATE SET v='1'")
                    log("INFO", "v3 实体基线：%s；时间线回填 %d 条；阶段推断 %d 个" %
                        (r["message"], added, stages))
        except Exception as _he:
            log("WARN", "后台基线整理警告：%s" % _he)
        try:
            with DB_LOCK, connect() as _dc:
                n = receivable.make_dunning_todos(_dc)["created"]
            if n:
                log("INFO", "逾期应收：新建 %d 条催款待办" % n)
        except Exception as _de:
            log("WARN", "催款待办生成失败：%s" % _de)

    cfg = load_config()
    net = cfg.setdefault("network", {})
    PORT = int(port_args[0]) if port_args else int(net.get("port", 8765))
    BIND = "0.0.0.0" if (lan or str(net.get("bind", "127.0.0.1")) != "127.0.0.1") \
        else "127.0.0.1"
    ensure_access_key(cfg, BIND != "127.0.0.1")
    if LAN_URL:
        net["lan_url"] = LAN_URL
        save_config(cfg)
    if not cfg.get("legacy_imported"):
        threading.Thread(target=import_legacy, daemon=True).start()
    stop = threading.Event()
    threading.Thread(target=scheduler, args=(stop,), daemon=True).start()
    threading.Thread(target=daily_scheduler, args=(stop,), daemon=True).start()
    threading.Thread(target=backup.backup_scheduler, args=(stop,), daemon=True).start()
    threading.Thread(target=tracking.scheduler, args=(stop, locked_db), daemon=True).start()
    import news_hub
    threading.Thread(target=news_hub.daily_scheduler, args=(stop, locked_db), daemon=True).start()
    threading.Thread(target=notifier.scheduler, args=(stop, locked_db), daemon=True).start()
    url = "http://127.0.0.1:%d/" % PORT
    server = _QuietHTTPServer((BIND, PORT), Handler)
    threading.Thread(target=_post_start_housekeeping, daemon=True).start()
    server.daemon_threads = True
    print("外贸工作台 v%s 已启动（基于 InquiryCRM v4.9）" % APP_VERSION)
    print("  本机访问：%s" % url)
    if BIND != "127.0.0.1":
        try:
            with locked_db() as _c:
                _acc = accounts.enabled(_c)
        except Exception:
            _acc = False
        print("  局域网访问：http://%s:%d/ （其他设备需%s）" % (lan_ip(), PORT, "用账号登录" if _acc else "输入访问口令"))
    print("  数据目录：%s" % DB_PATH.parent)
    print("  每日整理：%s（%s）" % (
        "启用" if cfg.get("todo", {}).get("enabled", True) else "关闭",
        cfg.get("todo", {}).get("daily_time", "08:30")))
    print("  按 Ctrl+C 停止。")
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()


if __name__ == "__main__":
    main()
