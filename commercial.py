# -*- coding: utf-8 -*-
"""外贸工作台商业化能力引擎（白标品牌定制、行业插件开关、离线硬件授权码、本地安装与联网体检）。"""
from __future__ import annotations

import base64
import hashlib
import hmac
import html as html_lib
import json
import os
import platform
import socket
import subprocess
import sys
import time
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

import core

try:
    import netfix
except Exception:  # noqa: BLE001
    netfix = None

DEFAULT_BRAND = {
    "app_name": "外贸工作台 Pro",
    "app_sub": "智能外贸 B2B 客户与订单工作台",
    "company_cn": "北京多维艾斯特国际工程技术有限公司",
    "company_en": "Beijing Duowei EISPT International Project Technology Co., Ltd",
    "company_addr": "Building No. 4, Block 8, 188 West Road, South 4th Ring Road, Fengtai District, Beijing, P.R. China",
    "company_contact": "Tel: 0086-10-56305105 | Email: sales@company.com",
    "contact_person": "Andrew Tang",
    "brand_color": "#0071e3",
    "logo_file": "",
    "logo_rev": 0,
}

BRAND_COLOR_WHITELIST = {"#0071e3", "#0b5c6e", "#1a7f4b", "#1d1d1f", "#5b46e8"}

DEFAULT_PLUGINS = {
    "building_materials_suite": True,
    "news_hub": True,
    "data_isolation": True,
    "sea_inactive_days": 30,
    "sea_max_private": 200,
    "approval_enabled": True,
    "min_margin_pct": 10.0,
}

EDITIONS = {
    "trial": "15 天试用版",
    "standard": "标准单机版",
    "pro": "团队专业版",
    "enterprise": "企业商业版",
}

_CONTENT_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
}


def _license_secret() -> bytes:
    sec = os.environ.get("TD_LICENSE_SECRET", "").strip()
    return (sec or "TradeDeskCRM-Commercial-2026-HMAC-Key-v7").encode("utf-8")


# ---------------- 白标与插件配置 ----------------
def get_brand(cfg: dict | None = None) -> dict:
    cfg = cfg if cfg is not None else core.load_config()
    raw = cfg.get("brand") or {}
    out = dict(DEFAULT_BRAND)
    for k in out:
        if k in raw and raw[k] is not None:
            out[k] = raw[k]
    if out["brand_color"] not in BRAND_COLOR_WHITELIST:
        out["brand_color"] = DEFAULT_BRAND["brand_color"]
    return out


def save_brand(payload: dict) -> dict:
    cfg = core.load_config()
    cur = get_brand(cfg)
    for k in ("app_name", "app_sub", "company_cn", "company_en", "company_addr", "company_contact", "contact_person"):
        if k in payload:
            cur[k] = str(payload[k] or "").strip()[:180]
    if "brand_color" in payload and str(payload["brand_color"]).strip() in BRAND_COLOR_WHITELIST:
        cur["brand_color"] = str(payload["brand_color"]).strip()
    if not cur["app_name"]:
        cur["app_name"] = DEFAULT_BRAND["app_name"]
    cfg["brand"] = cur
    core.save_config(cfg)
    return {"ok": True, "message": "品牌与企业白标已保存", "brand": public_brand()}


def save_logo(filename: str, data_bytes: bytes) -> dict:
    if not data_bytes:
        return {"ok": False, "message": "未接收到图片数据"}
    if len(data_bytes) > 2 * 1024 * 1024:
        return {"ok": False, "message": "Logo 图片请控制在 2 MB 以内"}
    ext = Path(filename or "logo.png").suffix.lower()
    if ext not in _CONTENT_TYPES:
        return {"ok": False, "message": "仅支持 PNG / JPG / WEBP / SVG 格式 Logo"}
    core.DATA.mkdir(parents=True, exist_ok=True)
    for old in _CONTENT_TYPES:
        p = core.DATA / ("brand_logo" + old)
        if p.exists() and old != ext:
            try:
                p.unlink()
            except Exception:
                pass
    target = core.DATA / ("brand_logo" + ext)
    target.write_bytes(data_bytes)
    cfg = core.load_config()
    cur = get_brand(cfg)
    cur["logo_file"] = target.name
    cur["logo_rev"] = int(time.time())
    cfg["brand"] = cur
    core.save_config(cfg)
    return {"ok": True, "message": "企业 Logo 已上传更新", "url": "/api/brand/logo?v=%d" % cur["logo_rev"]}


def get_logo_path() -> tuple[Path, str]:
    cfg = core.load_config()
    cur = get_brand(cfg)
    fn = str(cur.get("logo_file") or "").strip()
    if fn:
        p = core.DATA / Path(fn).name
        if p.exists() and p.suffix.lower() in _CONTENT_TYPES:
            return p, _CONTENT_TYPES[p.suffix.lower()]
    return core.WEB_DIR / "logo.png", "image/png"


def get_plugins(cfg: dict | None = None) -> dict:
    cfg = cfg if cfg is not None else core.load_config()
    raw = cfg.get("plugins") or {}
    out = dict(DEFAULT_PLUGINS)
    for k in ("building_materials_suite", "news_hub", "data_isolation", "approval_enabled"):
        if k in raw:
            out[k] = bool(raw[k])
    for k, lo, hi in (("sea_inactive_days", 1, 365), ("sea_max_private", 5, 5000)):
        if k in raw:
            try:
                out[k] = max(lo, min(hi, int(raw[k])))
            except Exception:
                pass
    if "min_margin_pct" in raw:
        try:
            out["min_margin_pct"] = max(0.0, min(60.0, round(float(raw["min_margin_pct"]), 1)))
        except Exception:
            pass
    return out


def save_plugins(payload: dict) -> dict:
    cfg = core.load_config()
    cur = get_plugins(cfg)
    for k in ("building_materials_suite", "news_hub", "data_isolation", "approval_enabled"):
        if k in payload:
            cur[k] = bool(payload[k])
    for k, lo, hi in (("sea_inactive_days", 1, 365), ("sea_max_private", 5, 5000)):
        if k in payload:
            try:
                cur[k] = max(lo, min(hi, int(payload[k])))
            except Exception:
                pass
    if "min_margin_pct" in payload:
        try:
            cur["min_margin_pct"] = max(0.0, min(60.0, round(float(payload["min_margin_pct"]), 1)))
        except Exception:
            pass
    cfg["plugins"] = cur
    core.save_config(cfg)
    return {"ok": True, "message": "行业插件与业务隔离策略已保存", "plugins": cur}


def public_brand() -> dict:
    cfg = core.load_config()
    b = get_brand(cfg)
    pl = get_plugins(cfg)
    lic = license_status(None, cfg=cfg)
    rev = int(b.get("logo_rev") or 0)
    return {
        "app_name": b["app_name"],
        "app_sub": b["app_sub"],
        "company_cn": b["company_cn"],
        "company_en": b["company_en"],
        "company_addr": b["company_addr"],
        "company_contact": b["company_contact"],
        "contact_person": b["contact_person"],
        "brand_color": b["brand_color"],
        "has_custom_logo": bool(b.get("logo_file")),
        "logo_url": "/api/brand/logo" + ("?v=%d" % rev if rev else ""),
        "edition": lic["edition"],
        "edition_label": lic["edition_label"],
        "plugins": pl,
        "version": core.APP_VERSION,
    }


# ---------------- 硬件指纹与离线商业授权码 ----------------
def machine_code() -> str:
    raw = "|".join([
        platform.node() or "",
        platform.machine() or "",
        str(uuid.getnode()),
        os.environ.get("COMPUTERNAME", ""),
    ])
    hx = hashlib.sha256(raw.encode("utf-8", "replace")).hexdigest().upper()
    return "TD-%s-%s-%s" % (hx[:4], hx[4:8], hx[8:12])


def _b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64d(text: str) -> bytes:
    pad = "=" * ((4 - len(text) % 4) % 4)
    return base64.urlsafe_b64decode(text + pad)


def issue_license(machine: str = "*", edition: str = "enterprise", seats: int = 50,
                  days: int = 365, customer: str = "") -> str:
    ed = edition if edition in EDITIONS and edition != "trial" else "enterprise"
    now = datetime.now()
    exp = "permanent" if int(days) <= 0 else (now + timedelta(days=int(days))).strftime("%Y-%m-%d")
    payload = {
        "m": (machine or "*").strip().upper(),
        "e": ed,
        "s": max(1, int(seats)),
        "exp": exp,
        "c": str(customer or "").strip()[:60],
        "iat": now.strftime("%Y-%m-%d"),
    }
    blob = _b64e(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    sig = hmac.new(_license_secret(), blob.encode("ascii"), hashlib.sha256).hexdigest().upper()[:16]
    return "TDPRO-%s.%s" % (blob, sig)


def verify_license_key(key_str: str, current_machine: str | None = None) -> dict:
    key = (key_str or "").strip()
    if not key.startswith("TDPRO-") or "." not in key:
        return {"ok": False, "message": "授权码格式不正确（应以 TDPRO- 开头）"}
    body = key[len("TDPRO-"):]
    blob, _, sig = body.partition(".")
    if not blob or not sig:
        return {"ok": False, "message": "授权码不完整"}
    expected = hmac.new(_license_secret(), blob.encode("ascii"), hashlib.sha256).hexdigest().upper()[:16]
    if not hmac.compare_digest(sig.upper(), expected):
        return {"ok": False, "message": "授权码签名校验失败，可能已被篡改"}
    try:
        payload = json.loads(_b64d(blob).decode("utf-8"))
    except Exception:
        return {"ok": False, "message": "授权码内容无法解析"}
    mc = (current_machine or machine_code()).upper()
    target_m = str(payload.get("m") or "*").upper()
    if target_m != "*" and target_m != mc:
        return {"ok": False, "message": "该授权码绑定机器码 %s，与本机 %s 不符" % (target_m, mc)}
    exp = str(payload.get("exp") or "")
    if exp and exp != "permanent":
        today = datetime.now().strftime("%Y-%m-%d")
        if exp < today:
            return {"ok": False, "message": "该授权码已于 %s 到期，请联系续期" % exp}
    return {"ok": True, "payload": payload}


def license_status(c=None, cfg: dict | None = None) -> dict:
    cfg = cfg if cfg is not None else core.load_config()
    lic_cfg = cfg.get("license") or {}
    mc = machine_code()
    active_users = 0
    if c is not None:
        try:
            active_users = int(c.execute("SELECT COUNT(*) FROM users WHERE active=1").fetchone()[0])
        except Exception:
            active_users = 0

    key = str(lic_cfg.get("key") or "").strip()
    if key:
        chk = verify_license_key(key, mc)
        if chk.get("ok"):
            p = chk["payload"]
            ed = p.get("e") or "enterprise"
            exp = p.get("exp") or "permanent"
            days_left = 9999 if exp == "permanent" else max(
                0, (datetime.strptime(exp, "%Y-%m-%d").date() - datetime.now().date()).days
            )
            return {
                "ok": True,
                "activated": True,
                "edition": ed,
                "edition_label": EDITIONS.get(ed, "商业版"),
                "max_seats": int(p.get("s") or 20),
                "active_users": active_users,
                "expires_at": "永久授权" if exp == "permanent" else exp,
                "days_left": days_left,
                "expired": False,
                "customer": p.get("c") or "",
                "machine_code": mc,
                "bound_machine": p.get("m") or "*",
                "key_preview": key[:14] + "…" + key[-8:],
            }

    started = str(lic_cfg.get("trial_started_at") or "").strip()
    if not started:
        started = datetime.now().strftime("%Y-%m-%d")
        cfg.setdefault("license", {})["trial_started_at"] = started
        try:
            core.save_config(cfg)
        except Exception:
            pass
    try:
        start_d = datetime.strptime(started, "%Y-%m-%d").date()
    except Exception:
        start_d = datetime.now().date()
    exp_d = start_d + timedelta(days=15)
    left = max(0, (exp_d - datetime.now().date()).days)
    return {
        "ok": True,
        "activated": False,
        "edition": "trial",
        "edition_label": EDITIONS["trial"],
        "max_seats": 5,
        "active_users": active_users,
        "expires_at": exp_d.strftime("%Y-%m-%d"),
        "days_left": left,
        "expired": left <= 0,
        "customer": "试用评估单位",
        "machine_code": mc,
        "bound_machine": mc,
        "key_preview": "",
    }


def activate_license(key_str: str) -> dict:
    mc = machine_code()
    chk = verify_license_key(key_str, mc)
    if not chk.get("ok"):
        return chk
    cfg = core.load_config()
    cfg.setdefault("license", {})["key"] = key_str.strip()
    cfg["license"]["activated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    core.save_config(cfg)
    st = license_status(None, cfg)
    return {
        "ok": True,
        "message": "授权激活成功：%s（%s 坐席，有效期：%s）" % (
            st["edition_label"], st["max_seats"], st["expires_at"]
        ),
        "license": st,
    }


# ---------------- 本地桌面部署 & 局域网 / 公网联网中心 ----------------
def _desktop_shortcut_path() -> Path | None:
    if os.name != "nt":
        return None
    desk = Path(os.environ.get("USERPROFILE", "")) / "Desktop"
    if not desk.exists():
        return None
    return desk / "外贸工作台 Pro.lnk"


def _macos_plist_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / "com.duowei.tradedesk.crm.plist"


def build_macos_launchagent_plist(program_args: list[str], log_path: str) -> str:
    """生成 macOS LaunchAgents 后台静默开机自启 plist XML。"""
    args_xml = "\n".join("        <string>%s</string>" % html_lib.escape(str(a)) for a in program_args)
    log_esc = html_lib.escape(str(log_path))
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
        '<plist version="1.0">\n'
        '<dict>\n'
        '    <key>Label</key>\n'
        '    <string>com.duowei.tradedesk.crm</string>\n'
        '    <key>ProgramArguments</key>\n'
        '    <array>\n'
        '%s\n'
        '    </array>\n'
        '    <key>RunAtLoad</key>\n'
        '    <true/>\n'
        '    <key>KeepAlive</key>\n'
        '    <false/>\n'
        '    <key>StandardOutPath</key>\n'
        '    <string>%s</string>\n'
        '    <key>StandardErrorPath</key>\n'
        '    <string>%s</string>\n'
        '</dict>\n'
        '</plist>\n'
    ) % (args_xml, log_esc, log_esc)


def _autostart_status() -> bool:
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_READ) as k:
                val, _ = winreg.QueryValueEx(k, "TradeDeskCRM")
                return bool(val)
        except Exception:
            return False
    if sys.platform == "darwin":
        try:
            return _macos_plist_path().exists()
        except Exception:
            return False
    return False


def toggle_autostart(enable: bool) -> dict:
    if os.name == "nt":
        try:
            import winreg
            exe_p = core.BASE / "外贸工作台.exe"
            launcher_py = core.BASE / "launcher.py"
            bat_p = core.BASE / "启动.bat"
            if getattr(sys, "frozen", False):
                target = '"%s" --background' % sys.executable
            elif exe_p.exists():
                target = '"%s" --background' % exe_p
            elif launcher_py.exists():
                py_exe = Path(sys.executable)
                pyw = py_exe.with_name("pythonw.exe")
                runner = pyw if pyw.exists() else py_exe
                target = '"%s" "%s" --background' % (runner, launcher_py)
            else:
                target = '"%s"' % bat_p
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE) as k:
                if enable:
                    winreg.SetValueEx(k, "TradeDeskCRM", 0, winreg.REG_SZ, target)
                else:
                    try:
                        winreg.DeleteValue(k, "TradeDeskCRM")
                    except FileNotFoundError:
                        pass
            return {
                "ok": True,
                "enabled": enable,
                "message": "已开启 Windows 开机静默后台启动（常驻右下角托盘）" if enable else "已关闭开机自动启动",
            }
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "message": "设置开机自启失败：%s" % e}

    if sys.platform == "darwin":
        plist_p = _macos_plist_path()
        try:
            if enable:
                plist_p.parent.mkdir(parents=True, exist_ok=True)
                app_bin = Path("/Applications/外贸工作台 Pro.app/Contents/MacOS/外贸工作台Pro")
                if getattr(sys, "frozen", False):
                    args = [sys.executable, "--background"]
                elif app_bin.exists():
                    args = [str(app_bin), "--background"]
                else:
                    args = [sys.executable, str(core.BASE / "launcher.py"), "--background"]
                log_p = str(core.LOG_DIR / "launchagent.log")
                plist_p.write_text(build_macos_launchagent_plist(args, log_p), encoding="utf-8")
                try:
                    subprocess.run(["launchctl", "unload", "-w", str(plist_p)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
                except Exception:
                    pass
                subprocess.run(["launchctl", "load", "-w", str(plist_p)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
                return {"ok": True, "enabled": True, "path": str(plist_p), "message": "已开启 macOS 登录自动后台运行"}
            else:
                if plist_p.exists():
                    try:
                        subprocess.run(["launchctl", "unload", "-w", str(plist_p)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
                    except Exception:
                        pass
                    plist_p.unlink(missing_ok=True)
                return {"ok": True, "enabled": False, "path": str(plist_p), "message": "已关闭 macOS 登录自动启动"}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "message": "设置 macOS 开机自启失败：%s" % e}

    return {"ok": False, "message": "当前系统暂不支持自动注册开机启动项"}


def create_desktop_shortcut() -> dict:
    if os.name != "nt":
        return {"ok": False, "message": "桌面快捷方式创建仅在 Windows 下可用"}
    lnk = _desktop_shortcut_path()
    if not lnk:
        return {"ok": False, "message": "未找到当前用户的桌面目录"}
    exe_p = core.BASE / "外贸工作台.exe"
    bat_p = core.BASE / "启动.bat"
    target = exe_p if exe_p.exists() else bat_p
    icon_p = core.BASE / "tradedesk_app.ico"
    if not icon_p.exists():
        icon_p = core.BASE / "logo.ico"
    vbs = (
        'Set ws = CreateObject("WScript.Shell")\n'
        'Set sc = ws.CreateShortcut("%s")\n'
        'sc.TargetPath = "%s"\n'
        'sc.WorkingDirectory = "%s"\n'
        'sc.IconLocation = "%s,0"\n'
        'sc.Save\n'
    ) % (
        str(lnk).replace('"', '""'),
        str(target).replace('"', '""'),
        str(core.BASE).replace('"', '""'),
        str(icon_p if icon_p.exists() else target).replace('"', '""'),
    )
    tmp_vbs = core.DATA / "_mk_shortcut.vbs"
    try:
        core.DATA.mkdir(parents=True, exist_ok=True)
        tmp_vbs.write_text(vbs, encoding="gbk", errors="replace")
        subprocess.run(["cscript", "//nologo", str(tmp_vbs)], check=True, timeout=10,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       **core.win_no_window_kwargs())
        try:
            import ctypes
            ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)
        except Exception:
            pass
        return {"ok": True, "path": str(lnk), "message": "已在桌面创建「%s」快捷方式" % lnk.name}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "message": "创建桌面快捷方式失败：%s" % e}
    finally:
        try:
            tmp_vbs.unlink(missing_ok=True)
        except Exception:
            pass


def network_overview(lan_ip: str, port: int, bind: str) -> dict:
    cfg = core.load_config()
    net = cfg.get("network") or {}
    saved_bind = str(net.get("bind") or bind or "127.0.0.1")
    saved_port = int(net.get("port") or port or 8765)
    remote_url = str(net.get("remote_url") or "").strip()
    tunnel_mode = str(net.get("tunnel_mode") or "cloudflare")
    lan_enabled = saved_bind == "0.0.0.0" or bind == "0.0.0.0"
    local_url = "http://127.0.0.1:%d/" % port
    lan_url = "http://%s:%d/" % (lan_ip, port)
    db_mb = round(core.DB_PATH.stat().st_size / (1024 * 1024), 2) if core.DB_PATH.exists() else 0.0
    lnk = _desktop_shortcut_path()
    return {
        "bind": saved_bind,
        "port": saved_port,
        "lan_enabled": lan_enabled,
        "lan_ip": lan_ip,
        "local_url": local_url,
        "lan_url": lan_url,
        "remote_url": remote_url,
        "tunnel_mode": tunnel_mode,
        "snippets": {
            "cloudflare": "cloudflared tunnel --url http://127.0.0.1:%d" % saved_port,
            "frp": (
                "serverAddr = \"您的公网服务器IP\"\n"
                "serverPort = 7000\n\n"
                "[[proxies]]\nname = \"tradedesk-crm\"\ntype = \"http\"\n"
                "localPort = %d\ncustomDomains = [\"crm.yourcompany.com\"]" % saved_port
            ),
            "nginx": (
                "location / {\n"
                "    proxy_pass http://127.0.0.1:%d;\n"
                "    proxy_set_header Host $host;\n"
                "    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;\n"
                "}" % saved_port
            ),
        },
        "base_dir": str(core.BASE),
        "data_dir": str(core.DATA),
        "db_size_mb": db_mb,
        "desktop_shortcut_exists": bool(lnk and lnk.exists()),
        "autostart_enabled": _autostart_status(),
        "has_exe": (core.BASE / "外贸工作台.exe").exists(),
        "platform": sys.platform,
    }


def save_network_mode(payload: dict) -> dict:
    cfg = core.load_config()
    net = cfg.setdefault("network", {})
    if "lan_enabled" in payload:
        net["bind"] = "0.0.0.0" if payload["lan_enabled"] else "127.0.0.1"
    elif "bind" in payload and payload["bind"] in ("127.0.0.1", "0.0.0.0"):
        net["bind"] = payload["bind"]
    if "port" in payload:
        try:
            pt = int(payload["port"])
            if 1024 <= pt <= 65535:
                net["port"] = pt
        except Exception:
            pass
    if "remote_url" in payload:
        net["remote_url"] = str(payload["remote_url"] or "").strip()[:200]
    if "tunnel_mode" in payload and payload["tunnel_mode"] in ("none", "cloudflare", "frp", "nginx"):
        net["tunnel_mode"] = payload["tunnel_mode"]
    core.save_config(cfg)
    return {"ok": True, "message": "联网与访问配置已保存（端口或监听模式修改后重启软件生效）", "network": net}


def check_connectivity() -> dict:
    cfg = core.load_config()

    def probe_tcp(label: str, host: str, port: int, detail: str = ""):
        t0 = time.time()
        try:
            with socket.create_connection((host, int(port)), timeout=2.5):
                return {"label": label, "ok": True, "ms": int((time.time() - t0) * 1000), "detail": detail or ("%s:%s 连接正常" % (host, port))}
        except Exception as e:  # noqa: BLE001
            return {"label": label, "ok": False, "ms": int((time.time() - t0) * 1000), "detail": "%s:%s 不可达（%s）" % (host, port, e)}

    def probe_http(label: str, url: str):
        t0 = time.time()
        try:
            if netfix and hasattr(netfix, "open_url"):
                with netfix.open_url(url, timeout=3.0) as r:
                    return {"label": label, "ok": 200 <= r.status < 500, "ms": int((time.time() - t0) * 1000), "detail": "HTTP %s 畅通" % r.status}
            with urllib.request.urlopen(url, timeout=3.0) as r:
                return {"label": label, "ok": 200 <= r.status < 500, "ms": int((time.time() - t0) * 1000), "detail": "HTTP %s 畅通" % r.status}
        except Exception as e:  # noqa: BLE001
            return {"label": label, "ok": False, "ms": int((time.time() - t0) * 1000), "detail": str(e)[:80]}

    tasks = [
        ("tcp", ("本机数据库引擎", "127.0.0.1", int((cfg.get("network") or {}).get("port") or 8765), "本地 SQLite WAL 就绪")),
        ("http", ("公网国内网络连通性", "https://www.baidu.com")),
        ("http", ("国际行情 / RSS 源通道", "https://www.bing.com")),
    ]
    imap_cfg = cfg.get("imap") or {}
    if imap_cfg.get("host"):
        tasks.append(("tcp", ("企业邮箱 IMAP 服务器", imap_cfg["host"], int(imap_cfg.get("port") or 993), "")))
    ai_cfg = cfg.get("ai") or {}
    if ai_cfg.get("enabled") and ai_cfg.get("endpoint"):
        from urllib.parse import urlparse
        u = urlparse(ai_cfg["endpoint"])
        if u.hostname:
            tasks.append(("tcp", ("AI 大模型接口", u.hostname, u.port or (443 if u.scheme == "https" else 80), "")))

    rows = []
    with ThreadPoolExecutor(max_workers=5) as ex:
        futs = [ex.submit(probe_tcp if kind == "tcp" else probe_http, *args) for kind, args in tasks]
        for f in futs:
            try:
                rows.append(f.result(timeout=4.0))
            except Exception as e:  # noqa: BLE001
                rows.append({"label": "探测任务", "ok": False, "ms": 0, "detail": str(e)})

    net_state = netfix.status() if (netfix and hasattr(netfix, "status")) else {}
    return {
        "ok": True,
        "rows": rows,
        "proxy_mode": net_state.get("mode", "direct"),
        "checked_at": datetime.now().strftime("%H:%M:%S"),
    }
