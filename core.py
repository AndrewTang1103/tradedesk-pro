# -*- coding: utf-8 -*-
"""InquiryCRM 核心层：路径、配置、凭据加密、数据库、日志、询盘识别与信息抽取。

只依赖 Python 标准库。所有数据都保存在本程序目录下的 data/ 中，
不会写入或修改原有的 CustomerManager 系统。
"""
from __future__ import annotations

import base64
import ctypes
import hashlib
import html as html_lib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import unicodedata
import zlib
from datetime import datetime
from email.header import decode_header
from email.utils import getaddresses, parseaddr
from pathlib import Path


def win_no_window_kwargs() -> dict:
    """Windows 下调用后台控制台程序（powershell/cmd/cscript/pdftotext/tesseract）时隐藏黑框。"""
    if sys.platform != "win32":
        return {}
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0  # SW_HIDE
    return {
        "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
        "startupinfo": si,
    }


def _runtime_paths():
    """兼容源码运行、Windows 打包版 (.exe) 与 macOS 应用包 (.app)。

    资源文件（web/assets）优先取可写目录下的覆盖版，否则回落到打包资源目录 RES_DIR；
    可写数据目录（data/config/secrets）绝不落入 macOS .app 只读包内或无写权限系统目录。
    """
    src_dir = Path(__file__).resolve().parent
    frozen = bool(getattr(sys, "frozen", False))
    res_dir = Path(getattr(sys, "_MEIPASS", str(Path(sys.executable).resolve().parent))) if frozen else src_dir

    env_dir = (os.environ.get("CRM_DATA_DIR") or os.environ.get("TRADEDESK_DATA_DIR") or "").strip()
    if env_dir:
        base = Path(env_dir).expanduser()
        base.mkdir(parents=True, exist_ok=True)
    elif sys.platform == "darwin" and (frozen or ".app/Contents/" in str(src_dir)):
        base = Path.home() / "Library" / "Application Support" / "TradeDeskCRM"
        base.mkdir(parents=True, exist_ok=True)
    elif frozen:
        exe_dir = Path(sys.executable).resolve().parent
        try:
            probe = exe_dir / ".crm_write_probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            base = exe_dir
        except Exception:
            base = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "TradeDeskCRM"
            base.mkdir(parents=True, exist_ok=True)
    else:
        base = src_dir

    ext_web = base / "web"
    web = ext_web if (ext_web / "index.html").exists() else (res_dir / "web")
    return base, web, res_dir


BASE, WEB_DIR, RES_DIR = _runtime_paths()

def load_version_meta() -> dict:
    """从 VERSION.json 读取单一来源版本元数据（若外部存在更新版本覆盖则优先外部）。"""
    fallback = {
        "version": "7.1.0",
        "channel": "stable",
        "build_date": "2026-12-22",
        "min_compatible_db": "7.0.0",
        "notes": [],
    }
    res_vf = RES_DIR / "VERSION.json"
    ext_vf = BASE / "VERSION.json"
    chosen = None
    candidates = []
    for p in (ext_vf, res_vf):
        try:
            if p.exists():
                d = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(d, dict) and d.get("version"):
                    candidates.append(d)
        except Exception:
            pass
    if candidates:
        def _vtuple(v: str):
            parts = []
            for tok in str(v).strip().lstrip("vV").split("."):
                num = "".join(ch for ch in tok if ch.isdigit())
                parts.append(int(num) if num else 0)
            while len(parts) < 3:
                parts.append(0)
            return tuple(parts[:3])
        chosen = max(candidates, key=lambda d: _vtuple(d.get("version", "0.0.0")))
    if chosen:
        out = dict(fallback)
        out.update(chosen)
        return out
    return fallback


VERSION_META = load_version_meta()
# 版本号：启动器、更新中心与发行脚本统一从 VERSION.json 读取
APP_VERSION = str(VERSION_META.get("version") or "7.1.0")
CONFIG_PATH = BASE / "config.json"


def _storage_root() -> Path:
    """存储根目录：本地 data/ 或外部共享盘（极空间 SMB / WebDAV 挂载点）。

    只把**文件**放到共享盘；SQLite 数据库始终留在本机 ——
    WAL 模式在网络盘上锁语义不可靠，多人同时写会直接坏库。
    这一条是硬约束，写在代码里而不是文档里，避免以后被「顺手」改掉。
    配置项：config.json → storage.root（绝对路径）
    """
    try:
        cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8")) if CONFIG_PATH.exists() else {}
        root = str(((cfg.get("storage") or {}).get("root")) or "").strip()
        if root:
            p = Path(root).expanduser()
            p.mkdir(parents=True, exist_ok=True)
            probe = p / ".crm_write_test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            return p
    except Exception:
        pass          # 共享盘掉线/无权限：静默回落到本地，绝不让程序起不来
    return BASE / "data"


DATA = _storage_root()
DB_PATH = BASE / "data" / "inquiries.db"       # 数据库永远在本机
ATT_DIR = DATA / "attachments"
EML_DIR = DATA / "eml"
LOG_DIR = DATA / "logs"
SECRET_PATH = BASE / "secrets.bin"

for _d in (DATA, ATT_DIR, EML_DIR, LOG_DIR, DB_PATH.parent):
    try:
        _d.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass

# ---------------------------------------------------------------- 配置

PUBLIC_RELEASES_REPO = "AndrewTang1103/tradedesk-pro-releases"
DEFAULT_UPDATE_MANIFEST_URL = (
    f"https://github.com/{PUBLIC_RELEASES_REPO}/releases/latest/download/release-manifest.json"
)

DEFAULT_CONFIG = {
    "imap": {
        "enabled": False,
        "host": "imap.qiye.163.com",
        "port": 993,
        "user": "tangshizhang@duowei.net.cn",
        "folder": "INBOX",
        "days_back": 365,
    },
    "local": {
        "enabled": True,
        "data_dir": "D:/MailMasterData/tangshizhang@duowei.net.cn_5588",
        "months_back": 12,
    },
    "smtp": {
        "enabled": False,
        "host": "smtp.qiye.163.com",
        "port": 465,
        "user": "",
        "ssl": True,
    },
    "poll_minutes": 5,
    "auto_sync_on_start": True,
    "map": {
        # 高德 JS API Key（个人/企业均可申请，纯前端只用于展示）
        "amap_key": "",
        "amap_security": "",
    },
    "backup": {
        "enabled": True,
        "interval_hours": 24,
        "full_every_days": 7,
        "keep": 7,
        "keep_full": 4,
        "dest_dir": "",
        "mirror_dir": "",
        "encrypt": False,
        "include_secrets": True,
    },
    # AI 收款识别：默认只走本地引擎；开启后仅在本地置信度不足时调用外部模型
    "ai": {
        "enabled": False,
        "endpoint": "https://api.openai.com/v1/chat/completions",
        "model": "gpt-4o-mini",
        "api_key_enc": "",
        "timeout": 60,
        "max_chars": 12000,
    },
    "todo": {
        "enabled": True,
        "daily_time": "08:30",
        "lookback_days": 30,
        "max_items": 40,
        "include_all_mail": False,
        "reply_detection": "loose",
        "webhook": "",
        # 资料库上传后是否自动解析成知识树；AI 解析默认关闭（可选开启）
        "auto_tree": True,
        "tree_use_ai": False,
        "catch_up_on_start": True,
    },
    "network": {
        "bind": "127.0.0.1",
        "port": 8765,
        "access_key_hash": "",
    },
    "auth": {
        "require_local_login": False,
        "remember_days": 30,
    },
    "brand": {},
    "plugins": {},
    "license": {},
    "news": {
        "enabled": True,
        "refresh_minutes": 15,
        "daily_time": "08:00",
        "auto_fetch_on_start": True,
    },
    "voice": {
        "enabled": True,
        "language": "auto",
        "use_itn": True,
    },
    "notifications": {
        "enabled": True,
        "desktop_popup": True,
        "browser_popup": True,
        "notify_email": True,
        "email_inquiries_only": False,
        "notify_todo_new": True,
        "notify_todo_due": True,
        "sound": True,
        "poll_seconds": 20,
        "quiet_start": "",
        "quiet_end": "",
    },
    "update": {
        "channel": "stable",
        "manifest_url": DEFAULT_UPDATE_MANIFEST_URL,
        "auto_check": True,
        "last_checked_at": "",
        "last_remote_version": "",
    },
    "rules": {
        "threshold": 5,
        "keywords": [
            "inquiry", "enquiry", "quotation", "quote", "rfq", "price", "pricing",
            "catalog", "catalogue", "moq", "fob", "cif", "cfr", "exw", "sample",
            "purchase", "order", "supply", "supplier", "interest", "requirement",
            "specification", "drawing", "project", "tender", "bid",
            "sandwich panel", "pu panel", "pir panel", "rockwool", "eps panel",
            "steel structure", "color coated", "ppgi", "ppgl", "roofing sheet",
            "cladding", "cold room", "prefab", "warehouse", "galvanized",
            "询价", "询盘", "报价", "价格", "采购", "订购", "求购", "意向",
            "规格", "图纸", "项目", "招标", "夹芯板", "彩钢", "钢结构", "屋面板",
        ],
        "negative": [
            "newsletter", "unsubscribe", "mail delivery", "delivery failure",
            "out of office", "automatic reply", "system notification", "退订",
            "系统通知", "退信", "自动回复", "mailer-daemon",
        ],
        "exclude_senders": [
            "noreply", "no-reply", "donotreply", "postmaster", "mailer-daemon",
            "notice@", "notification@", "newsletter@", "bounce@",
        ],
        "own_domains": ["duowei.net.cn"],
        "skip_inline_images": True,
    },
    "legacy_db": "D:/Softwares-NEW/CustomerManager/data/app_data.db",
    "legacy_imported": False,
}


def _merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config() -> dict:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if CONFIG_PATH.exists():
        try:
            cfg = _merge(cfg, json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
        except Exception:
            pass
    return cfg


def save_config(cfg: dict) -> None:
    tmp = CONFIG_PATH.with_suffix(".tmp")
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(CONFIG_PATH)


# ---------------------------------------------------------------- 凭据（Windows DPAPI）

class _BLOB(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_ulong), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _mkblob(raw: bytes):
    buf = ctypes.create_string_buffer(raw, max(len(raw), 1))
    return _BLOB(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def dpapi_protect_bytes(raw: bytes) -> bytes:
    """Windows DPAPI 加密任意字节（用于备份包分块加密）。

    只能由「同一台电脑 + 同一 Windows 用户」解密，拷贝到别的机器无法读取。
    """
    if os.name != "nt":
        return b"PLAIN1" + raw
    c32 = ctypes.windll.crypt32
    k32 = ctypes.windll.kernel32
    c32.CryptProtectData.argtypes = [ctypes.POINTER(_BLOB), ctypes.c_wchar_p,
                                     ctypes.c_void_p, ctypes.c_void_p,
                                     ctypes.c_void_p, ctypes.c_ulong,
                                     ctypes.POINTER(_BLOB)]
    c32.CryptProtectData.restype = ctypes.c_bool
    k32.LocalFree.argtypes = [ctypes.c_void_p]
    src, _keep = _mkblob(raw)
    dst = _BLOB()
    if not c32.CryptProtectData(ctypes.byref(src), "InquiryCRM-Backup", None, None,
                                None, 0, ctypes.byref(dst)):
        raise RuntimeError("DPAPI 加密失败")
    out = ctypes.string_at(dst.pbData, dst.cbData)
    k32.LocalFree(dst.pbData)
    return out


def dpapi_unprotect_bytes(raw: bytes) -> bytes:
    if raw.startswith(b"PLAIN1"):
        return raw[6:]
    if os.name != "nt":
        raise RuntimeError("非 Windows 环境无法解密 DPAPI 数据")
    c32 = ctypes.windll.crypt32
    k32 = ctypes.windll.kernel32
    c32.CryptUnprotectData.argtypes = [ctypes.POINTER(_BLOB), ctypes.c_void_p,
                                       ctypes.c_void_p, ctypes.c_void_p,
                                       ctypes.c_void_p, ctypes.c_ulong,
                                       ctypes.POINTER(_BLOB)]
    c32.CryptUnprotectData.restype = ctypes.c_bool
    k32.LocalFree.argtypes = [ctypes.c_void_p]
    src, _keep = _mkblob(raw)
    dst = _BLOB()
    if not c32.CryptUnprotectData(ctypes.byref(src), None, None, None, None, 0,
                                  ctypes.byref(dst)):
        raise RuntimeError("DPAPI 解密失败（备份可能来自其他电脑或用户账户）")
    out = ctypes.string_at(dst.pbData, dst.cbData)
    k32.LocalFree(dst.pbData)
    return out


def dpapi_protect(text: str) -> str:
    raw = text.encode("utf-8")
    if os.name != "nt":
        return "plain:" + base64.b64encode(raw).decode()
    c32 = ctypes.windll.crypt32
    k32 = ctypes.windll.kernel32
    c32.CryptProtectData.argtypes = [ctypes.POINTER(_BLOB), ctypes.c_wchar_p,
                                     ctypes.c_void_p, ctypes.c_void_p,
                                     ctypes.c_void_p, ctypes.c_ulong,
                                     ctypes.POINTER(_BLOB)]
    c32.CryptProtectData.restype = ctypes.c_bool
    k32.LocalFree.argtypes = [ctypes.c_void_p]
    src, _keep = _mkblob(raw)
    dst = _BLOB()
    if not c32.CryptProtectData(ctypes.byref(src), "InquiryCRM", None, None, None, 0,
                                ctypes.byref(dst)):
        raise RuntimeError("DPAPI 加密失败")
    out = ctypes.string_at(dst.pbData, dst.cbData)
    k32.LocalFree(dst.pbData)
    return "dpapi:" + base64.b64encode(out).decode()


def dpapi_unprotect(token: str) -> str:
    if token.startswith("plain:"):
        return base64.b64decode(token[6:]).decode("utf-8")
    raw = base64.b64decode(token[6:])
    if os.name != "nt":
        return ""
    c32 = ctypes.windll.crypt32
    k32 = ctypes.windll.kernel32
    c32.CryptUnprotectData.argtypes = [ctypes.POINTER(_BLOB), ctypes.c_void_p,
                                       ctypes.c_void_p, ctypes.c_void_p,
                                       ctypes.c_void_p, ctypes.c_ulong,
                                       ctypes.POINTER(_BLOB)]
    c32.CryptUnprotectData.restype = ctypes.c_bool
    k32.LocalFree.argtypes = [ctypes.c_void_p]
    src, _keep = _mkblob(raw)
    dst = _BLOB()
    descr = ctypes.c_wchar_p()
    if not c32.CryptUnprotectData(ctypes.byref(src), ctypes.byref(descr), None, None,
                                  None, 0, ctypes.byref(dst)):
        raise RuntimeError("DPAPI 解密失败")
    out = ctypes.string_at(dst.pbData, dst.cbData)
    k32.LocalFree(dst.pbData)
    return out.decode("utf-8")


def set_password(pwd: str) -> None:
    SECRET_PATH.write_text(dpapi_protect(pwd), encoding="ascii")


def get_password() -> str:
    if not SECRET_PATH.exists():
        return ""
    try:
        return dpapi_unprotect(SECRET_PATH.read_text(encoding="ascii").strip())
    except Exception:
        return ""


def has_password() -> bool:
    return bool(get_password())


# ---------------------------------------------------------------- 数据库

DB_LOCK = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_name TEXT NOT NULL UNIQUE,
    contact_person TEXT DEFAULT '',
    email TEXT DEFAULT '',
    phone TEXT DEFAULT '',
    mobile TEXT DEFAULT '',
    country TEXT DEFAULT '',
    address TEXT DEFAULT '',
    position TEXT DEFAULT '',
    website TEXT DEFAULT '',
    category TEXT DEFAULT '',
    status TEXT DEFAULT 'active',
    source TEXT DEFAULT 'inquiry',
    importance TEXT DEFAULT 'B',
    importance_note TEXT DEFAULT '',
    importance_suggested TEXT DEFAULT '',
    importance_set_at TEXT,
    notes TEXT DEFAULT '',
    first_inquiry_at TEXT,
    last_inquiry_at TEXT,
    inquiry_count INTEGER DEFAULT 0,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS inquiries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id TEXT NOT NULL UNIQUE,
    dedup_key TEXT DEFAULT '',
    source TEXT DEFAULT '',
    folder TEXT DEFAULT '',
    from_name TEXT DEFAULT '',
    from_email TEXT DEFAULT '',
    to_addr TEXT DEFAULT '',
    subject TEXT DEFAULT '',
    received_at TEXT,
    body_text TEXT DEFAULT '',
    body_html TEXT DEFAULT '',
    snippet TEXT DEFAULT '',
    company TEXT DEFAULT '',
    country TEXT DEFAULT '',
    phone TEXT DEFAULT '',
    products TEXT DEFAULT '',
    score INTEGER DEFAULT 0,
    hits TEXT DEFAULT '',
    is_inquiry INTEGER DEFAULT 0,
    status TEXT DEFAULT 'new',
    notes TEXT DEFAULT '',
    customer_id INTEGER,
    replied INTEGER DEFAULT 0,
    raw_path TEXT DEFAULT '',
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS attachments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    inquiry_id INTEGER NOT NULL,
    file_name TEXT NOT NULL,
    file_path TEXT NOT NULL,
    size INTEGER DEFAULT 0,
    content_type TEXT DEFAULT '',
    created_at TEXT,
    FOREIGN KEY(inquiry_id) REFERENCES inquiries(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS follow_ups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL,
    follow_up_time TEXT,
    method TEXT DEFAULT '',
    content TEXT DEFAULT '',
    next_follow_up_time TEXT,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS contracts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER,
    contract_number TEXT DEFAULT '',
    title TEXT DEFAULT '',
    amount REAL DEFAULT 0,
    signing_date TEXT,
    remarks TEXT DEFAULT '',
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS contract_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contract_id INTEGER,
    file_name TEXT,
    file_path TEXT,
    size INTEGER DEFAULT 0,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS finance (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER,
    company_name TEXT DEFAULT '',
    amount REAL DEFAULT 0,
    cost REAL DEFAULT 0,
    profit REAL DEFAULT 0,
    date TEXT,
    description TEXT DEFAULT '',
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS settings (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    level TEXT, message TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS sent_mails (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    to_email TEXT DEFAULT '',
    subject TEXT DEFAULT '',
    norm_subject TEXT DEFAULT '',
    sent_at TEXT,
    source TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS todos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    kind TEXT DEFAULT 'reply',
    priority TEXT DEFAULT 'normal',
    status TEXT DEFAULT 'open',
    due_date TEXT,
    summary TEXT DEFAULT '',
    detail TEXT DEFAULT '',
    points TEXT DEFAULT '',
    inquiry_id INTEGER,
    customer_id INTEGER,
    from_email TEXT DEFAULT '',
    subject TEXT DEFAULT '',
    att_count INTEGER DEFAULT 0,
    importance TEXT DEFAULT '',
    auto INTEGER DEFAULT 1,
    batch_date TEXT,
    thread_key TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    created_at TEXT,
    completed_at TEXT
);
CREATE TABLE IF NOT EXISTS digests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    day TEXT UNIQUE,
    generated_at TEXT,
    mail_count INTEGER DEFAULT 0,
    todo_count INTEGER DEFAULT 0,
    content TEXT DEFAULT '',
    pushed INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_inq_time ON inquiries(received_at DESC);
CREATE INDEX IF NOT EXISTS idx_inq_cust ON inquiries(customer_id);
CREATE INDEX IF NOT EXISTS idx_inq_flag ON inquiries(is_inquiry);
CREATE INDEX IF NOT EXISTS idx_att_inq ON attachments(inquiry_id);
CREATE INDEX IF NOT EXISTS idx_sent_to ON sent_mails(to_email, sent_at);
CREATE INDEX IF NOT EXISTS idx_todo_status ON todos(status, due_date);
CREATE INDEX IF NOT EXISTS idx_todo_inq ON todos(inquiry_id);
CREATE TABLE IF NOT EXISTS customer_profiles (
    customer_id INTEGER PRIMARY KEY,
    legal_name TEXT DEFAULT '', brand_name TEXT DEFAULT '',
    english_name TEXT DEFAULT '', local_name TEXT DEFAULT '',
    group_name TEXT DEFAULT '', website TEXT DEFAULT '', domain TEXT DEFAULT '',
    country TEXT DEFAULT '', region TEXT DEFAULT '', city TEXT DEFAULT '',
    industry TEXT DEFAULT '', company_size TEXT DEFAULT '',
    business_type TEXT DEFAULT '', purchase_pattern TEXT DEFAULT '',
    payment_terms TEXT DEFAULT '', source_channel TEXT DEFAULT '',
    certification TEXT DEFAULT '', credit_note TEXT DEFAULT '',
    risk_level TEXT DEFAULT 'normal', background TEXT DEFAULT '',
    verify_at TEXT, verify_url TEXT, verify_summary TEXT DEFAULT '',
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS entity_aliases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT DEFAULT 'customer', entity_id INTEGER NOT NULL,
    alias TEXT NOT NULL, alias_norm TEXT NOT NULL,
    source TEXT DEFAULT '', confidence REAL DEFAULT 1, created_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_alias_norm
    ON entity_aliases(entity_type, entity_id, alias_norm);
CREATE TABLE IF NOT EXISTS entity_merge_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    winner_id INTEGER, loser_id INTEGER, decision TEXT DEFAULT '',
    evidence_json TEXT DEFAULT '', loser_snapshot TEXT DEFAULT '',
    operator TEXT DEFAULT 'user', created_at TEXT,
    undone INTEGER DEFAULT 0, undo_at TEXT
);
CREATE TABLE IF NOT EXISTS dedupe_candidates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    a_id INTEGER, b_id INTEGER, tier TEXT DEFAULT 'low', score REAL DEFAULT 0,
    keys_json TEXT DEFAULT '', conflicts_json TEXT DEFAULT '',
    status TEXT DEFAULT 'pending', created_at TEXT, decided_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_dedupe_status ON dedupe_candidates(status, tier);
CREATE TABLE IF NOT EXISTS activities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER, ts TEXT, kind TEXT DEFAULT 'note',
    ref_type TEXT DEFAULT '', ref_id INTEGER,
    title TEXT DEFAULT '', summary TEXT DEFAULT '', actor TEXT DEFAULT '',
    created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_act_customer ON activities(customer_id, ts DESC);
CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT DEFAULT '', name TEXT NOT NULL, customer_id INTEGER,
    description TEXT DEFAULT '', status TEXT DEFAULT 'active',
    stage TEXT DEFAULT 'planning', owner TEXT DEFAULT '',
    start_date TEXT, due_date TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS project_docs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER, file_name TEXT NOT NULL, file_path TEXT NOT NULL,
    size INTEGER DEFAULT 0, ext TEXT DEFAULT '', text_path TEXT DEFAULT '',
    parse_status TEXT DEFAULT 'pending', parse_summary TEXT DEFAULT '',
    capability TEXT DEFAULT '', evidence_json TEXT DEFAULT '', uploaded_at TEXT
);
CREATE TABLE IF NOT EXISTS project_nodes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL, parent_id INTEGER,
    title TEXT NOT NULL, node_type TEXT DEFAULT 'task',
    content_md TEXT DEFAULT '', status TEXT DEFAULT 'open',
    priority TEXT DEFAULT 'normal', owner TEXT DEFAULT '',
    start_date TEXT, due_date TEXT, progress INTEGER DEFAULT 0,
    sort_order INTEGER DEFAULT 0, source_doc_id INTEGER,
    source_line INTEGER DEFAULT 0, created_at TEXT, updated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_node_project ON project_nodes(project_id, parent_id);
CREATE TABLE IF NOT EXISTS project_edges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER, from_node INTEGER, to_node INTEGER,
    relation TEXT DEFAULT 'relates', label TEXT DEFAULT '', created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_edge_from ON project_edges(project_id, from_node);
CREATE TABLE IF NOT EXISTS node_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER, from_node INTEGER, to_node INTEGER,
    link_type TEXT DEFAULT 'wikilink', anchor TEXT DEFAULT '', created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_link_to ON node_links(project_id, to_node);
CREATE TABLE IF NOT EXISTS node_refs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    node_id INTEGER, ref_type TEXT DEFAULT '', ref_id INTEGER, created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_noderef_node ON node_refs(node_id);
CREATE TABLE IF NOT EXISTS parse_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pattern TEXT NOT NULL, node_type TEXT DEFAULT 'task',
    priority INTEGER DEFAULT 0, hits INTEGER DEFAULT 0,
    approved INTEGER DEFAULT 1, created_at TEXT
);
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_name TEXT NOT NULL, file_path TEXT NOT NULL,
    size INTEGER DEFAULT 0, ext TEXT DEFAULT '', md5 TEXT DEFAULT '',
    category TEXT DEFAULT 'other',
    customer_id INTEGER, project_id INTEGER,
    inquiry_id INTEGER, contract_id INTEGER,
    parse_status TEXT DEFAULT 'stored', parse_summary TEXT DEFAULT '',
    text_path TEXT DEFAULT '', capability TEXT DEFAULT '',
    note TEXT DEFAULT '', batch_id TEXT DEFAULT '',
    uploaded_at TEXT, created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_doc_time ON documents(uploaded_at DESC);
CREATE INDEX IF NOT EXISTS idx_doc_cat ON documents(category);
CREATE INDEX IF NOT EXISTS idx_doc_cust ON documents(customer_id);
CREATE INDEX IF NOT EXISTS idx_doc_md5 ON documents(md5);
CREATE TABLE IF NOT EXISTS pay_contracts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER,
    project_id INTEGER,
    contract_no TEXT DEFAULT '', po_no TEXT DEFAULT '',
    title TEXT DEFAULT '付款进度', currency TEXT DEFAULT 'USD',
    original_value REAL DEFAULT 0, supplemental_value REAL DEFAULT 0,
    advance_pct REAL DEFAULT 0.40, bl_pct REAL DEFAULT 0.55,
    retention_pct REAL DEFAULT 0.05, retention_days INTEGER DEFAULT 60,
    base_freight_per_unit REAL DEFAULT 2500, est_containers INTEGER DEFAULT 0,
    advance_offset_mode TEXT DEFAULT 'final_batches',
    remark TEXT DEFAULT '', archived INTEGER DEFAULT 0,
    created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS pay_batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contract_id INTEGER NOT NULL,
    batch_no INTEGER DEFAULT 1,
    pi_no TEXT DEFAULT '', invoice_no TEXT DEFAULT '', bl_no TEXT DEFAULT '',
    vessel_voyage TEXT DEFAULT '', bl_date TEXT,
    containers INTEGER DEFAULT 0,
    freight_per_40hq REAL,
    deduct_advance TEXT DEFAULT 'N',
    goods_value_override REAL,
    remark TEXT DEFAULT '', created_at TEXT
);
CREATE TABLE IF NOT EXISTS pay_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER NOT NULL, item TEXT DEFAULT '',
    qty REAL DEFAULT 0, unit TEXT DEFAULT 'm2', unit_price REAL DEFAULT 0,
    sort_order INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS pay_receipts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contract_id INTEGER NOT NULL, batch_no INTEGER,
    date TEXT, type TEXT DEFAULT 'B/L payment',
    bank_ref TEXT DEFAULT '', amount REAL DEFAULT 0,
    remark TEXT DEFAULT '', created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_pay_batch ON pay_batches(contract_id,batch_no);
CREATE INDEX IF NOT EXISTS idx_pay_item ON pay_items(batch_id);
CREATE INDEX IF NOT EXISTS idx_pay_rcpt ON pay_receipts(contract_id);
CREATE TABLE IF NOT EXISTS pay_imports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contract_id INTEGER,
    file_name TEXT DEFAULT '', ext TEXT DEFAULT '', size INTEGER DEFAULT 0,
    md5 TEXT DEFAULT '', file_path TEXT DEFAULT '', text_path TEXT DEFAULT '',
    engine TEXT DEFAULT 'local', method TEXT DEFAULT '',
    rows_found INTEGER DEFAULT 0, rows_selected INTEGER DEFAULT 0,
    total_amount REAL DEFAULT 0, currency TEXT DEFAULT '',
    status TEXT DEFAULT 'parsed', issues TEXT DEFAULT '[]',
    rows_json TEXT DEFAULT '[]', created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_pay_imp ON pay_imports(contract_id,id DESC);
"""

STAGES = ["lead", "contacted", "quoted", "sample", "contract", "won", "lost"]
STAGE_LABEL = {"lead": "线索", "contacted": "已联系", "quoted": "已报价",
               "sample": "样品/打样", "contract": "合同", "won": "成交",
               "lost": "流失"}
ENTITY_LABEL = {"buyer": "终端客户", "distributor": "贸易商/经销商", "contractor": "承包商/设计院",
                "logistics": "物流/货代", "supplier": "供应商", "service": "服务机构", "unknown": "待判定"}

IMPORTANCE = {
    "A": "A 重点客户",
    "B": "B 常规客户",
    "C": "C 观察客户",
}

# 旧数据库升级时需要补齐的列
EXTRA_COLUMNS = {
    "pay_contracts": {
        "project_id": "INTEGER",
        "deleted_at": "TEXT DEFAULT ''",
        # v5.0 出运进度
        "ship_status": "TEXT DEFAULT ''", "etd": "TEXT DEFAULT ''",
        "eta": "TEXT DEFAULT ''", "ship_note": "TEXT DEFAULT ''",
    },
    "pay_batches": {"deleted_at": "TEXT DEFAULT ''"},
    "pay_items": {"deleted_at": "TEXT DEFAULT ''"},
    "documents": {"deleted_at": "TEXT DEFAULT ''"},
    "customers": {
        "merged_names": "TEXT DEFAULT ''",
        "importance": "TEXT DEFAULT 'B'",
        "importance_note": "TEXT DEFAULT ''",
        "importance_suggested": "TEXT DEFAULT ''",
        "importance_set_at": "TEXT",
        "entity_type": "TEXT DEFAULT 'unknown'",
        "type_confidence": "REAL DEFAULT 0",
        "type_evidence": "TEXT DEFAULT ''",
        "canonical_key": "TEXT DEFAULT ''",
        "stage": "TEXT DEFAULT 'lead'",
        "next_action": "TEXT DEFAULT ''",
        "next_action_at": "TEXT",
        "owner": "TEXT DEFAULT ''",
        "background": "TEXT DEFAULT ''",
        "risk_level": "TEXT DEFAULT 'normal'",
        "merged_into": "INTEGER",
        # 客户软删除：与其它表统一用 deleted_at，删除只是打标记，
        # 询盘/合同/文档一律不动，回收站里可原样恢复。
        "deleted_at": "TEXT DEFAULT ''",
        "deleted_reason": "TEXT DEFAULT ''",     # 删除原因（无效/重复/手动）
    },
    "inquiries": {"replied": "INTEGER DEFAULT 0",
                  "dedup_key": "TEXT DEFAULT ''",
                  "entity_type": "TEXT DEFAULT ''",
                  "dedup_customer_id": "INTEGER",
                  "mail_category": "TEXT DEFAULT ''",
                  "mail_group": "TEXT DEFAULT ''",
                  "group_type": "TEXT DEFAULT ''",
                  "mail_reason": "TEXT DEFAULT ''",
                  "mail_confidence": "REAL DEFAULT 0",
                  "legacy_is_inquiry": "INTEGER"},
    "todos": {"thread_key": "TEXT DEFAULT ''"},
    "pay_receipts": {
        "deleted_at": "TEXT DEFAULT ''",
        "source": "TEXT DEFAULT 'manual'",   # manual / ai
        "import_id": "INTEGER",              # 来源识别批次
        "confidence": "REAL DEFAULT 0",      # 识别置信度（人工录入为 0）
    },
    "follow_ups": {
        "direction": "TEXT DEFAULT 'out'", "channel": "TEXT DEFAULT ''",
        "contact_person": "TEXT DEFAULT ''", "next_action": "TEXT DEFAULT ''",
        "outcome": "TEXT DEFAULT ''", "stage": "TEXT DEFAULT ''",
        "owner": "TEXT DEFAULT ''", "todo_id": "INTEGER",
    },
}


def ensure_columns(c: sqlite3.Connection) -> None:
    for table, cols in EXTRA_COLUMNS.items():
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                         (table,)).fetchone():
            continue
        have = {r[1] for r in c.execute("PRAGMA table_info(%s)" % table)}
        for name, decl in cols.items():
            if name not in have:
                c.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, name, decl))


def connect() -> sqlite3.Connection:
    c = sqlite3.connect(str(DB_PATH), timeout=30, check_same_thread=False)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA foreign_keys=ON")
    return c


def init_db() -> None:
    with DB_LOCK:
        c = connect()
        try:
            c.executescript(SCHEMA)
            ensure_columns(c)
            c.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "version TEXT PRIMARY KEY, "
                "applied_at TEXT NOT NULL, "
                "note TEXT DEFAULT ''"
                ")"
            )
            c.execute(
                "INSERT OR IGNORE INTO schema_migrations(version, applied_at, note) VALUES(?, ?, ?)",
                (APP_VERSION, now_str(), "auto-init"),
            )
            c.commit()
            try:
                c.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_inq_dedup "
                          "ON inquiries(dedup_key) WHERE dedup_key<>''")
                c.commit()
            except sqlite3.IntegrityError:
                pass  # 旧库尚未清理重复邮件时跳过，save_mail 仍会做去重查询
            try:
                import framework
                framework.register_builtins()
                framework.ensure_all(c)
                c.commit()
            except Exception as e:
                log("WARN", "扩展模块表初始化警告：%s" % e)
        finally:
            c.close()


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def get_state(key: str, default: str = "") -> str:
    with DB_LOCK, connect() as c:
        row = c.execute("SELECT v FROM settings WHERE k=?", (key,)).fetchone()
        return row[0] if row else default


def set_state(key: str, value: str) -> None:
    with DB_LOCK, connect() as c:
        c.execute("INSERT INTO settings(k,v) VALUES(?,?) "
                  "ON CONFLICT(k) DO UPDATE SET v=excluded.v", (key, str(value)))


def log(level: str, msg: str) -> None:
    line = "%s [%s] %s" % (now_str(), level, msg)
    try:
        with open(LOG_DIR / ("app-%s.log" % datetime.now().strftime("%Y%m")),
                  "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    # 写库只为「界面里能看日志」，绝不能因为库被占用而卡住调用方：
    # 用 1.5 秒超时 + 显式 close，宁可少一条库内日志，也不让启动流程干等 30 秒。
    try:
        c = sqlite3.connect(str(DB_PATH), timeout=1.5)
        try:
            c.execute("INSERT INTO logs(level,message,created_at) VALUES(?,?,?)",
                      (level, str(msg)[:1200], now_str()))
            c.execute("DELETE FROM logs WHERE id NOT IN "
                      "(SELECT id FROM logs ORDER BY id DESC LIMIT 400)")
            c.commit()
        finally:
            c.close()
    except Exception:
        pass


# ---------------------------------------------------------------- 文本工具

FREE_DOMAINS = {
    "gmail.com", "yahoo.com", "yahoo.co.uk", "hotmail.com", "outlook.com",
    "live.com", "msn.com", "aol.com", "icloud.com", "me.com", "mail.com",
    "163.com", "126.com", "qq.com", "foxmail.com", "139.com", "sina.com",
    "sohu.com", "yeah.net", "21cn.com", "proton.me", "protonmail.com",
    "gmx.com", "yandex.com", "zoho.com", "rediffmail.com",
}

COUNTRY_WORDS = {
    "guinea": "几内亚", "algeria": "阿尔及利亚", "honduras": "洪都拉斯",
    "canada": "加拿大", "papua new guinea": "巴布亚新几内亚", "thailand": "泰国",
    "italy": "意大利", "japan": "日本", "ghana": "加纳", "serbia": "塞尔维亚",
    "saudi": "沙特", "saudi arabia": "沙特", "uae": "阿联酋", "dubai": "阿联酋",
    "qatar": "卡塔尔", "egypt": "埃及", "kenya": "肯尼亚", "nigeria": "尼日利亚",
    "south africa": "南非", "brazil": "巴西", "mexico": "墨西哥", "chile": "智利",
    "peru": "秘鲁", "usa": "美国", "united states": "美国", "uk": "英国",
    "germany": "德国", "france": "法国", "spain": "西班牙", "poland": "波兰",
    "turkey": "土耳其", "india": "印度", "pakistan": "巴基斯坦",
    "bangladesh": "孟加拉国", "vietnam": "越南", "indonesia": "印度尼西亚",
    "malaysia": "马来西亚", "philippines": "菲律宾", "korea": "韩国",
    "australia": "澳大利亚", "new zealand": "新西兰", "russia": "俄罗斯",
    "uzbekistan": "乌兹别克斯坦", "kazakhstan": "哈萨克斯坦", "iraq": "伊拉克",
    "jordan": "约旦", "kuwait": "科威特", "oman": "阿曼", "libya": "利比亚",
    "morocco": "摩洛哥", "tunisia": "突尼斯", "senegal": "塞内加尔",
    "cameroon": "喀麦隆", "ivory coast": "科特迪瓦", "tanzania": "坦桑尼亚",
    "uganda": "乌干达", "ethiopia": "埃塞俄比亚", "zambia": "赞比亚",
    "zimbabwe": "津巴布韦", "namibia": "纳米比亚", "botswana": "博茨瓦纳",
    "panama": "巴拿马", "colombia": "哥伦比亚", "ecuador": "厄瓜多尔",
    "bolivia": "玻利维亚", "paraguay": "巴拉圭", "uruguay": "乌拉圭",
    "argentina": "阿根廷", "netherlands": "荷兰", "belgium": "比利时",
    "sweden": "瑞典", "norway": "挪威", "finland": "芬兰", "denmark": "丹麦",
    "switzerland": "瑞士", "austria": "奥地利", "greece": "希腊",
    "portugal": "葡萄牙", "romania": "罗马尼亚", "ukraine": "乌克兰",
    "china": "中国", "hong kong": "中国香港", "taiwan": "中国台湾",
    "macao": "中国澳门", "singapore": "新加坡", "israel": "以色列",
}

COMPANY_HINT = re.compile(
    r"\b[A-Z][A-Za-z0-9&'\-]*(?:\s+[A-Z][A-Za-z0-9&'\-]*){0,5}\s+"
    r"(?:Co\.?\s*,?\s*Ltd\.?|Co\.?\s*,?\s*Limited|LLC|L\.L\.C|Inc\.?|"
    r"Incorporated|Corporation|Corp\.?|GmbH|S\.?A\.?R\.?L|S\.?A\.?|"
    r"SDN\.?\s*BHD|PTE\.?\s*LTD|Trading|Industries|Industrial|Group|"
    r"Company|Enterprise|Import|Export|Steel|Building|Construction|"
    r"Materials|Engineering|Contracting|Est\.?)\b")

PHONE_RE = re.compile(r"(?<!\d)(?:\+\d{1,3}[\s\-.]?)?(?:\(?\d{2,4}\)?[\s\-.]?)?"
                      r"\d{3,4}[\s\-.]?\d{3,4}(?:\d{1,4})?(?!\d)")

SYSTEM_FOLDERS = {
    "收件箱", "已发送", "已删除", "草稿箱", "垃圾邮件", "红旗邮件", "发件箱",
    "本地草稿", "本地回收站", "本地临时", "inbox", "sent", "drafts", "trash",
    "junk", "spam", "deleted", "outbox",
}

GENERIC_COMPANY_WORDS = {
    "steel", "building", "buildings", "material", "materials", "construction",
    "structural", "engineering", "engineer", "first", "shop", "fabricated",
    "project", "group", "company", "import", "imports", "export", "exports",
    "china", "international", "general", "industrial", "industries", "new",
    "trading", "services", "service", "supply", "supplier", "products", "product",
    "works", "work", "solution", "solutions", "the", "and", "co", "ltd", "inc",
    "llc", "gmbh", "corp", "corporation", "limited", "enterprise", "house",
    "drawing", "drawings", "panel", "panels", "sheet", "sheets", "line",
}


def _clean_company(value: str) -> str:
    s = re.sub(r"\s+", " ", (value or "")).strip(" .,;:，。；：")
    if len(s) < 5:
        return ""
    words = [w for w in re.findall(r"[A-Za-z]+", s.lower()) if len(w) > 2]
    meaningful = [w for w in words if w not in GENERIC_COMPANY_WORDS]
    if not meaningful:
        return ""
    return s[:120]


def decode_mime(value: str) -> str:
    if not value:
        return ""
    try:
        parts = decode_header(str(value))
        out = []
        for chunk, enc in parts:
            if isinstance(chunk, bytes):
                out.append(chunk.decode(enc or "utf-8", errors="replace"))
            else:
                out.append(chunk)
        return "".join(out)
    except Exception:
        return str(value)


def safe_name(name: str, maxlen: int = 140) -> str:
    name = decode_mime(name or "attachment.bin")
    name = name.replace("\\", "_").replace("/", "_").replace(":", "_")
    name = re.sub(r"[\x00-\x1f<>\"|?*]", "_", name).strip(" .")
    if not name:
        name = "attachment.bin"
    if len(name) > maxlen:
        stem, dot, ext = name.rpartition(".")
        name = (stem[:maxlen - len(ext) - 1] + "." + ext) if dot else name[:maxlen]
    return name


def html_to_text(src: str) -> str:
    if not src:
        return ""
    txt = re.sub(r"(?is)<(script|style|head).*?</\1>", " ", src)
    txt = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>", "\n", txt)
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = html_lib.unescape(txt)
    txt = re.sub(r"[ \t\xa0]+", " ", txt)
    txt = re.sub(r"\n\s*\n\s*\n+", "\n\n", txt)
    return txt.strip()


def parse_people(raw: str) -> list[tuple[str, str]]:
    """兼容 JSON（邮箱大师）与普通邮件头字符串。"""
    raw = (raw or "").strip()
    if not raw:
        return []
    if raw.startswith(("{", "[")):
        try:
            obj = json.loads(raw)
            items = obj if isinstance(obj, list) else [obj]
            out = []
            for it in items:
                if isinstance(it, str):
                    try:
                        it = json.loads(it)
                    except Exception:
                        out.append(parseaddr(it))
                        continue
                if isinstance(it, dict):
                    out.append((it.get("name", "") or "", it.get("mail", "") or ""))
            return out
        except Exception:
            pass
    return getaddresses([raw])


def domain_of(email_addr: str) -> str:
    email_addr = (email_addr or "").lower().strip()
    return email_addr.rsplit("@", 1)[-1] if "@" in email_addr else ""


def ts_to_str(ms) -> str:
    try:
        return datetime.fromtimestamp(int(ms) / 1000).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return now_str()


# ---------------------------------------------------------------- 询盘识别 / 抽取

def score_inquiry(subject: str, body: str, from_email: str, rules: dict,
                  has_attachment: bool = False) -> tuple[int, list[str]]:
    sub = (subject or "").lower()
    text = (body or "")[:4000].lower()
    kws = [k.strip().lower() for k in rules.get("keywords", []) if k.strip()]
    hits = []
    sub_hits = [k for k in kws if k in sub]
    body_hits = [k for k in kws if k in text and k not in sub_hits]
    score = 3 * min(len(sub_hits), 2) + min(len(body_hits), 3)
    hits = (sub_hits + body_hits)[:8]
    if has_attachment:
        score += 1
    if domain_of(from_email) and domain_of(from_email) not in FREE_DOMAINS:
        score += 1
    for neg in rules.get("negative", []):
        if neg.lower() in sub:
            score -= 5
    return max(score, 0), hits


def is_excluded(from_email: str, subject: str, rules: dict) -> bool:
    addr = (from_email or "").lower()
    sub = (subject or "").lower()
    for token in rules.get("exclude_senders", []):
        if token.lower() in addr:
            return True
    for own in rules.get("own_domains", []):
        if own.lower() in addr:
            return True
    for neg in rules.get("negative", []):
        if neg.lower() in sub:
            return True
    return False


def extract_fields(subject: str, body: str, from_name: str, from_email: str,
                   folder_name: str = "", rules: dict | None = None) -> dict:
    rules = rules or DEFAULT_CONFIG["rules"]
    text = (body or "")[:12000]
    low = text.lower()
    email_addr = (from_email or "").strip()
    dom = domain_of(email_addr)

    # 国家：优先用邮箱大师的自定义文件夹名，其次文本匹配
    country = ""
    fn = (folder_name or "").strip()
    known_countries = set(COUNTRY_WORDS.values())
    if fn and fn.lower() not in SYSTEM_FOLDERS:
        if any("\u4e00" <= ch <= "\u9fff" for ch in fn):
            # 自建文件夹里既有国家名，也有项目名（如 "OGC-2ND LINE钢结构"），
            # 只有明确是国家名的才写进 country，项目名保留在 folder 字段。
            if fn in known_countries:
                country = fn
        else:
            country = COUNTRY_WORDS.get(fn.lower(), "")
    if not country:
        for en, zh in COUNTRY_WORDS.items():
            # 自己是中国供应商，邮件里的 China/中国 通常是描述货源，不是客户所在国
            if zh == "中国":
                continue
            if re.search(r"\b" + re.escape(en) + r"\b", low) or (zh in text[:3000]):
                country = zh
                break
    if not country and dom:
        tld = dom.rsplit(".", 1)[-1]
        country = {"cn": "中国", "jp": "日本", "de": "德国", "fr": "法国",
                   "it": "意大利", "in": "印度", "tr": "土耳其", "au": "澳大利亚",
                   "br": "巴西", "ru": "俄罗斯", "kr": "韩国", "sg": "新加坡",
                   "ae": "阿联酋", "sa": "沙特", "za": "南非", "ca": "加拿大",
                   "uk": "英国", "co.uk": "英国", "us": "美国"}.get(tld, "")

    # 公司名：签名标签 -> 企业邮箱域名 -> 正文公司实体（过滤通用词）
    company = ""
    m = re.search(r"(?i)(?:company\s*name|company|organization|firm|"
                  r"公司名称|公司)\s*[:：]\s*([^\r\n]{2,110})", text)
    if m:
        raw = re.split(r"\s{2,}|\s+(?:Tel|Phone|Email|E-mail|Address|Website|"
                       r"Fax|Mobile|WhatsApp)\s*[:：]", m.group(1), flags=re.I)[0]
        company = _clean_company(raw)
    if not company and dom and dom not in FREE_DOMAINS:
        parts = [p for p in dom.split(".") if p]
        generic = {"co", "com", "net", "org", "gov", "edu", "ac", "mil", "int",
                   "info", "biz", "name"}
        main = parts[0]
        if len(parts) >= 3:
            # twc.sa.com / abc.co.uk -> 主体是第一段；pms.jgc.com -> 主体是倒数第二段
            if len(parts[-2]) > 2 and parts[-2] not in generic:
                main = parts[-2]
        company = _clean_company(main.replace("-", " ").title()) or main.title()
    if not company:
        m = COMPANY_HINT.search(text)
        if m:
            company = _clean_company(m.group(0))

    # 电话
    phone = ""
    m = re.search(r"(?im)(?:tel|phone|mobile|whatsapp|cell|电话|手机|联系电话)"
                  r"\s*[:：]?\s*([+\d][\d\s\-().]{6,22}\d)", text)
    if m:
        phone = m.group(1).strip()[:40]
    if not phone:
        for cand in PHONE_RE.findall(low):
            digits = re.sub(r"\D", "", cand)
            if 7 <= len(digits) <= 16 and not re.match(r"^(19|20)\d{6}$", digits):
                phone = cand.strip()
                break

    # 产品关键词
    prod_terms = [
        "sandwich panel", "pu panel", "pir panel", "rockwool panel", "eps panel",
        "steel structure", "color coated", "ppgi", "ppgl", "roofing sheet",
        "roof sheet", "wall panel", "cladding", "cold room", "cold storage",
        "prefab house", "warehouse", "galvanized", "steel coil",
        "夹芯板", "彩钢板", "彩涂板", "钢结构", "屋面板", "墙面板", "冷库板",
    ]
    found = [p for p in prod_terms if p in (subject or "").lower() or p in low]
    kws = [k.strip() for k in rules.get("keywords", []) if k.strip()]
    products = list(dict.fromkeys(found + [k for k in kws if k.lower() in low]))[:12]

    return {
        "company": company,
        "country": country,
        "phone": phone,
        "products": ", ".join(products),
        "contact": (from_name or "").strip(),
        "website": ("https://" + dom) if dom and dom not in FREE_DOMAINS else "",
    }


def match_or_create_customer(c: sqlite3.Connection, info: dict, mail: dict) -> int | None:
    email_addr = (mail.get("from_email") or "").strip()
    company = (info.get("company") or "").strip()
    contact = (info.get("contact") or "").strip()
    received = mail.get("received_at") or now_str()

    active = "merged_into IS NULL OR merged_into=0"
    row = None
    if email_addr:
        row = c.execute("SELECT * FROM customers WHERE lower(email)=lower(?) "
                        "AND (" + active + ") LIMIT 1", (email_addr,)).fetchone()
    if not row and company:
        row = c.execute("SELECT * FROM customers WHERE lower(company_name)=lower(?) "
                        "AND (" + active + ") LIMIT 1", (company,)).fetchone()
    # 公司维度复用：规范化公司名 / 企业域名主体命中已有客户时直接复用，
    # 避免同一家公司因别名、个人邮箱或不同后缀再次建档（合并旧记录不参与匹配）。
    if not row and company:
        ck = company_key(company)
        if ck:
            for cand in c.execute("SELECT * FROM customers WHERE " + active):
                if company_key(cand["company_name"] or "") == ck:
                    row = cand
                    break
    if not row and email_addr:
        dk = company_domain_key(email_addr)
        if dk:
            for cand in c.execute("SELECT * FROM customers WHERE " + active +
                                  " AND email<>''"):
                if company_domain_key(cand["email"] or "") == dk:
                    row = cand
                    break
    if row:
        cid = row["id"]
        patch = []
        vals = []
        if info.get("country") and not row["country"]:
            patch.append("country=?"); vals.append(info["country"])
        if info.get("phone") and not row["phone"]:
            patch.append("phone=?"); vals.append(info["phone"])
        if info.get("website") and not row["website"]:
            patch.append("website=?"); vals.append(info["website"])
        if contact and not row["contact_person"]:
            patch.append("contact_person=?"); vals.append(contact)
        if company and not row["company_name"]:
            patch.append("company_name=?"); vals.append(company)
        c.execute("UPDATE customers SET last_inquiry_at=?, "
                  "inquiry_count=inquiry_count+1" +
                  ("," + ",".join(patch) if patch else "") + " WHERE id=?",
                  [received] + vals + [cid])
        return cid

    name = company or (contact + "（个人）" if contact else email_addr) or "未知客户"
    base_name, n = name, 1
    while c.execute("SELECT 1 FROM customers WHERE company_name=?", (name,)).fetchone():
        n += 1
        name = "%s (%d)" % (base_name, n)
    cur = c.execute(
        "INSERT OR IGNORE INTO customers(company_name,contact_person,email,phone,"
        "country,website,source,first_inquiry_at,last_inquiry_at,inquiry_count,"
        "status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (name, contact, email_addr, info.get("phone", ""), info.get("country", ""),
         info.get("website", ""), mail.get("source", "inquiry"), received,
         received, 1, "active", now_str()))
    if cur.lastrowid:
        return cur.lastrowid
    row = c.execute("SELECT id FROM customers WHERE company_name=?", (name,)).fetchone()
    return row["id"] if row else None


COMPANY_STOP = {
    "co", "ltd", "limited", "company", "corporation", "inc", "llc", "group",
    "glass", "development", "industries", "international", "trading",
    "holdings", "个人", "有限公司", "股份有限公司", "集团",
}


def company_key(name: str) -> str:
    """公司维度主键：去音标/标点/通用公司后缀，用于判断「同一家公司」。

    只用于产生去重候选与复用已有客户；不改动展示名称。刻意保留
    "partners" 等业务词，避免把「Huawei」与「Huawei Partners」误判成同一主体。
    """
    s = unicodedata.normalize("NFKD", name or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).lower()
    toks = re.findall(r"[a-z]+|[0-9]+|[\u4e00-\u9fff]+", s)
    return "".join(t for t in toks if t not in COMPANY_STOP) or re.sub(
        r"[^a-z0-9\u4e00-\u9fff]", "", s)


def company_domain_key(email: str) -> str:
    """公司域名主体（免费邮箱返回空串），作为公司维度的辅助强键。"""
    d = (email or "").rsplit("@", 1)[-1].lower().strip()
    if not d or "@" not in (email or "") or d in FREE_DOMAINS:
        return ""
    parts = [p for p in d.split(".") if p]
    if len(parts) >= 2 and parts[-2] in ("co", "com", "net", "org", "gov", "edu"):
        parts = parts[:-2]
    else:
        parts = parts[:-1]
    return parts[0] if parts else ""


# ---------------------------------------------------------------- 统一入库

def mail_dedup_key(mail: dict) -> str:
    """跨通道去重指纹：同一封邮件可能同时来自 IMAP 和邮箱大师缓存。"""
    addr = (mail.get("from_email") or "").strip().lower()
    subj = re.sub(r"\s+", " ", (mail.get("subject") or "")).strip().lower()
    when = (mail.get("received_at") or "")[:16]
    return hashlib.md5((addr + "|" + subj + "|" + when).encode("utf-8")).hexdigest()


def save_mail(mail: dict, cfg: dict | None = None) -> dict:
    """把一封标准化邮件（含附件）落库、落盘、抽取字段、自动建档。"""
    cfg = cfg or load_config()
    rules = cfg.get("rules", DEFAULT_CONFIG["rules"])
    mid = mail.get("message_id") or ""
    if not mid:
        return {"skipped": True, "reason": "no-id"}
    with DB_LOCK:
        c = connect()
        try:
            if c.execute("SELECT 1 FROM inquiries WHERE message_id=?", (mid,)).fetchone():
                return {"skipped": True, "reason": "duplicate"}
            dedup_key = mail_dedup_key(mail)
            if c.execute("SELECT 1 FROM inquiries WHERE dedup_key=?",
                         (dedup_key,)).fetchone():
                return {"skipped": True, "reason": "duplicate-cross-channel"}
            subject = mail.get("subject") or "(无主题)"
            body = mail.get("body_text") or ""
            from_email = mail.get("from_email") or ""
            if is_excluded(from_email, subject, rules):
                return {"skipped": True, "reason": "excluded"}
            atts = mail.get("attachments") or []
            score, hits = score_inquiry(subject, body, from_email, rules, bool(atts))
            threshold = int(rules.get("threshold", 3))
            is_inq = 1 if score >= threshold else 0
            info = extract_fields(subject, body, mail.get("from_name", ""),
                                  from_email, mail.get("folder_name", ""), rules)
            customer_id = match_or_create_customer(c, info, mail) if is_inq else None
            received = mail.get("received_at") or now_str()
            cur = c.execute(
                "INSERT INTO inquiries(message_id,dedup_key,source,folder,from_name,from_email,"
                "to_addr,subject,received_at,body_text,body_html,snippet,company,"
                "country,phone,products,score,hits,is_inquiry,status,customer_id,"
                "created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (mid, dedup_key, mail.get("source", ""), mail.get("folder", ""),
                 mail.get("from_name", ""), from_email, mail.get("to", ""),
                 subject, received, body, mail.get("body_html", ""),
                 re.sub(r"\s+", " ", body)[:220], info["company"], info["country"],
                 info["phone"], info["products"], score, ", ".join(hits), is_inq,
                 "new" if is_inq else "archived", customer_id, now_str()))
            iid = cur.lastrowid

            # 原文 .eml
            raw = mail.get("raw")
            if raw:
                month = re.sub(r"\D", "", received[:7])[:6] or datetime.now().strftime("%Y%m")
                folder = EML_DIR / month
                folder.mkdir(parents=True, exist_ok=True)
                safe_mid = hashlib.md5(mid.encode("utf-8")).hexdigest()[:16]
                p = folder / ("%s_%s.eml" % (iid, safe_mid))
                p.write_bytes(raw if isinstance(raw, bytes) else str(raw).encode("utf-8", "replace"))
                c.execute("UPDATE inquiries SET raw_path=? WHERE id=?", (str(p), iid))

            # 附件落盘
            saved = 0
            month = re.sub(r"\D", "", received[:7])[:6] or datetime.now().strftime("%Y%m")
            adir = ATT_DIR / month / str(iid)
            adir.mkdir(parents=True, exist_ok=True)
            for a in atts:
                name = safe_name(a.get("name", "attachment.bin"))
                dest = adir / name
                if dest.exists():
                    dest = adir / ("%s_%s" % (hashlib.md5(
                        (name + str(saved)).encode()).hexdigest()[:6], name))
                try:
                    if a.get("data") is not None:
                        dest.write_bytes(a["data"])
                    elif a.get("src_path"):
                        src = Path(a["src_path"])
                        if src.exists() and src.is_file():
                            shutil.copy2(src, dest)
                        else:
                            continue
                    else:
                        continue
                    c.execute("INSERT INTO attachments(inquiry_id,file_name,file_path,"
                              "size,content_type,created_at) VALUES(?,?,?,?,?,?)",
                              (iid, name, str(dest), dest.stat().st_size,
                               a.get("content_type", ""), now_str()))
                    saved += 1
                except Exception as e:
                    log("WARN", "附件保存失败 %s: %s" % (name, e))
            c.commit()
            return {"new": True, "id": iid, "is_inquiry": is_inq,
                    "score": score, "attachments": saved}
        finally:
            c.close()
