# -*- coding: utf-8 -*-
"""v5.5：接 OnlyOffice Docs（开源的 Office 三件套，自己部署在极空间 NAS 上），在浏览器里查看 / 编辑
客户文件夹里的 Word、Excel、PPT，改完自动存回原文件（旧版本先备份一份）。

部署：deploy/nas/docker-compose.yml 里已经把工作台和 onlyoffice/documentserver 放在同一个 Docker 网络。
设置里填三项：
  url       浏览器访问 OnlyOffice 的地址，如 http://192.168.1.20:8090
  secret    和 OnlyOffice 容器 JWT_SECRET 一样的密钥
  internal  OnlyOffice 访问工作台的地址（同一个 compose 里就是 http://workbench:8765）

OnlyOffice 取文件、回传保存都不带工作台的登录信息，所以这两个地址用带签名的链接放行
（签名用 secret 做 HMAC，带过期时间），其余接口照常要登录。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import shutil
import time
import urllib.request
from datetime import datetime
from pathlib import Path

from core import DATA, load_config, now_str, save_config
import filing

EDITABLE = {"docx", "xlsx", "pptx", "odt", "ods", "odp", "txt", "csv"}
VIEWABLE = EDITABLE | {"doc", "xls", "ppt", "rtf", "pdf", "xlsm", "dotx", "xltx", "potx", "pps", "ppsx"}
DOC_TYPE = {"docx": "word", "doc": "word", "odt": "word", "rtf": "word", "txt": "word", "dotx": "word",
            "xlsx": "cell", "xls": "cell", "ods": "cell", "csv": "cell", "xlsm": "cell", "xltx": "cell",
            "pptx": "slide", "ppt": "slide", "odp": "slide", "potx": "slide", "pps": "slide", "ppsx": "slide",
            "pdf": "pdf"}
VERSIONS = DATA / "office_versions"


def settings() -> dict:
    o = load_config().get("office") or {}
    return {"url": str(o.get("url") or "").rstrip("/"), "secret": str(o.get("secret") or ""),
            "internal": str(o.get("internal") or "").rstrip("/")}


def status() -> dict:
    s = settings()
    return {"ok": True, "enabled": bool(s["url"] and s["secret"]), "url": s["url"], "internal": s["internal"],
            "secret_set": bool(s["secret"])}


def save_settings(p: dict) -> dict:
    cfg = load_config()
    o = cfg.setdefault("office", {})
    for k in ("url", "internal"):
        if k in p:
            o[k] = str(p[k] or "").strip().rstrip("/")
    if p.get("secret"):
        o["secret"] = str(p["secret"]).strip()
    if p.get("clear"):
        cfg["office"] = {}
    save_config(cfg)
    return dict(status(), message="OnlyOffice 设置已保存")


# ---------------------------------------------------------------- 签名
def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def jwt_encode(payload: dict, secret: str) -> str:
    head = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    body = _b64(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode())
    sig = _b64(hmac.new(secret.encode(), (head + "." + body).encode(), hashlib.sha256).digest())
    return head + "." + body + "." + sig


def jwt_decode(token: str, secret: str) -> dict | None:
    try:
        head, body, sig = token.split(".")
        want = _b64(hmac.new(secret.encode(), (head + "." + body).encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(want, sig):
            return None
        pad = "=" * (-len(body) % 4)
        return json.loads(base64.urlsafe_b64decode(body + pad))
    except Exception:
        return None


def _sig(fid: int, exp: int, purpose: str) -> str:
    s = settings()["secret"]
    return hmac.new(s.encode(), ("%s:%d:%d" % (purpose, fid, exp)).encode(), hashlib.sha256).hexdigest()[:32]


def check_sig(q: dict, purpose: str) -> int:
    """返回文件 id；签名不对或过期返回 0。"""
    try:
        fid, exp = int(q.get("id", 0)), int(q.get("exp", 0))
    except ValueError:
        return 0
    if not settings()["secret"] or exp < time.time():
        return 0
    return fid if hmac.compare_digest(_sig(fid, exp, purpose), str(q.get("sig", ""))) else 0


def _signed(base: str, path: str, fid: int, purpose: str, hours: int = 24) -> str:
    exp = int(time.time()) + hours * 3600
    return "%s%s?id=%d&exp=%d&sig=%s" % (base, path, fid, exp, _sig(fid, exp, purpose))


# ---------------------------------------------------------------- 编辑器配置
def editor_config(c, fid: int, host_base: str, user: dict | None) -> dict:
    s = settings()
    if not (s["url"] and s["secret"]):
        return {"ok": False, "code": "not_configured", "message": "还没接 OnlyOffice。装在 NAS 上后，在文档中心「客户文件夹」右上角的 OnlyOffice 设置里填地址和密钥"}
    f = c.execute("SELECT * FROM file_index WHERE id=?", (fid,)).fetchone()
    if not f:
        return {"ok": False, "message": "文件不存在"}
    ext = (f["ext"] or "").lower()
    if ext not in VIEWABLE:
        return {"ok": False, "message": "OnlyOffice 打不开 .%s 文件" % ext}
    base = s["internal"] or host_base
    key = hashlib.sha1(("%s|%s|%s" % (f["rel_path"], f["size"], f["mtime"])).encode()).hexdigest()[:20]
    can_edit = ext in EDITABLE and (user or {}).get("role", "admin") != "viewer"
    cfg = {
        "document": {"fileType": ext, "key": key, "title": f["name"],
                     "url": _signed(base, "/office/file", fid, "file"),
                     "permissions": {"edit": can_edit, "download": True, "print": True}},
        "documentType": DOC_TYPE.get(ext, "word"),
        "editorConfig": {"mode": "edit" if can_edit else "view", "lang": "zh-CN",
                         "callbackUrl": _signed(base, "/office/callback", fid, "cb", hours=72),
                         "user": {"id": str((user or {}).get("username") or "local"),
                                  "name": str((user or {}).get("display_name") or (user or {}).get("username") or "我")},
                         "customization": {"forcesave": True, "compactHeader": True}},
        "height": "100%", "width": "100%", "type": "desktop",
    }
    cfg["token"] = jwt_encode(cfg, s["secret"])
    return {"ok": True, "server": s["url"], "config": cfg, "editable": can_edit}


def callback(c, fid: int, body: dict, auth_header: str = "") -> dict:
    """OnlyOffice 回传：status 2（关掉后保存）/ 6（强制保存）时把新文件下载回来覆盖原件，先备份旧版。"""
    s = settings()
    data = body
    tok = body.get("token") or (auth_header[7:] if auth_header.lower().startswith("bearer ") else "")
    if tok:
        dec = jwt_decode(tok, s["secret"])
        if dec is None:
            return {"error": 1, "message": "token 不对"}
        data = dec.get("payload", dec)
    st = int(data.get("status") or 0)
    if st not in (2, 6):
        return {"error": 0}
    url = data.get("url") or ""
    f = c.execute("SELECT rel_path, name FROM file_index WHERE id=?", (fid,)).fetchone()
    p = filing.abs_path(f["rel_path"]) if f else None
    if not p or not url:
        return {"error": 1}
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url, timeout=60) as r:
            raw = r.read()
    except Exception:
        return {"error": 1}
    VERSIONS.mkdir(parents=True, exist_ok=True)
    if p.exists():
        bak = VERSIONS / ("%d_%s_%s" % (fid, datetime.now().strftime("%Y%m%d%H%M%S"), p.name))
        shutil.copy2(p, bak)
    tmp = p.with_name(p.name + ".saving")
    tmp.write_bytes(raw)
    tmp.replace(p)
    stt = p.stat()
    c.execute("UPDATE file_index SET size=?, mtime=?, fingerprint='', scanned_at=? WHERE id=?",
              (stt.st_size, stt.st_mtime, now_str(), fid))
    c.commit()
    return {"error": 0}


def file_path(c, fid: int) -> Path | None:
    f = c.execute("SELECT rel_path FROM file_index WHERE id=?", (fid,)).fetchone()
    p = filing.abs_path(f["rel_path"]) if f else None
    return p if p and p.is_file() else None


PAGE = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><link rel="stylesheet" href="/static/fonts/fonts.css"><title>OnlyOffice · 外贸工作台</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>html,body{margin:0;height:100%;font:14px "TD Inter","TD Sans SC",-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;background:#f5f5f7;color:#1d1d1f}
#ed{height:100%}.msg{max-width:520px;margin:15vh auto;background:#fff;border-radius:20px;padding:28px 32px;box-shadow:0 20px 50px -24px rgba(0,0,0,.25)}
.msg h1{font-size:20px;margin:0 0 8px}.msg p{color:#6e6e73;line-height:1.6}</style></head>
<body><div id="ed"></div><script>
(async function(){
  const id = new URLSearchParams(location.search).get('id');
  const fail = (t, d) => { document.body.innerHTML = '<div class="msg"><h1>' + t + '</h1><p>' + (d || '') + '</p></div>'; };
  let r; try { r = await (await fetch('/api/filing/office_config?id=' + id)).json(); } catch (e) { return fail('打不开', e.message); }
  if (!r.ok) return fail('打不开这个文件', r.message);
  document.title = r.config.document.title + ' · OnlyOffice';
  const s = document.createElement('script');
  s.src = r.server + '/web-apps/apps/api/documents/api.js';
  s.onload = () => { new DocsAPI.DocEditor('ed', r.config); };
  s.onerror = () => fail('连不上 OnlyOffice', '检查 NAS 上的 OnlyOffice 容器是否在运行，地址 ' + r.server + ' 在这台设备上能不能打开。');
  document.head.appendChild(s);
})();
</script></body></html>"""
