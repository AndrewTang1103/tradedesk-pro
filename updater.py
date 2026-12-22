# -*- coding: utf-8 -*-
"""外贸工作台 Pro · 内置版本检查、离线补丁与无损升级引擎。

设计原则：
1. 单一版本源：统一读取 VERSION.json（core.VERSION_META / core.APP_VERSION）。
2. 用户数据零破坏：升级前自动使用 SQLite backup API 备份 inquiries.db；
   严格跳过 data/、config.json、secrets.bin、*.db* 等用户文件。
3. 安全校验：拒绝 zip-slip 路径穿越；远程更新强制校验 SHA-256（清单提供时）。
4. 双形态兼容：
   - Case A：冻结版 Windows 单文件含新 exe → 暂存并生成热替换脚本；
   - Case B：源码 / macOS .app 原地更新 → 写入程序目录；
   - Case C：冻结版 Windows 轻量补丁（web/ + VERSION.json）→ 写入 BASE 外部覆盖层。
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

import core

MAX_UPLOAD_BYTES = 220 * 1024 * 1024
ALLOWED_PATCH_ROOTS = ("web/", "assets/", "VERSION.json", "CHANGELOG.md", "DEVELOPMENT.md", "capabilities.json", "reply_templates.json")
PROTECTED_PREFIXES = ("data/", "logs/", "backups/", "updates/", ".git/", "__pycache__/")
PROTECTED_EXACT = {"config.json", "secrets.bin", "update_history.json", ".env", "访问口令.txt"}
PROTECTED_SUFFIXES = (".db", ".db-wal", ".db-shm", ".sqlite", ".sqlite3", ".log")


def effective_manifest_url(manifest_url: str | None = None) -> str:
    if manifest_url is not None and str(manifest_url).strip():
        return str(manifest_url).strip()
    cfg = core.load_config()
    u = cfg.get("update") or {}
    saved = str(u.get("manifest_url") or "").strip()
    if saved:
        return saved
    return str(getattr(core, "DEFAULT_UPDATE_MANIFEST_URL", "") or "").strip()


def parse_version(v: str) -> tuple[int, int, int]:
    """将 SemVer 字符串解析为 (major, minor, patch) 整数三元组。"""
    s = str(v or "").strip().lstrip("vV")
    s = s.split("-", 1)[0].split("+", 1)[0]
    parts = []
    for tok in s.split("."):
        m = re.match(r"^\d+", tok.strip())
        parts.append(int(m.group(0)) if m else 0)
    while len(parts) < 3:
        parts.append(0)
    return (parts[0], parts[1], parts[2])


def is_newer(remote: str, current: str | None = None) -> bool:
    cur = current if current is not None else core.APP_VERSION
    return parse_version(remote) > parse_version(cur)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().lower()


def _history_path() -> Path:
    return core.BASE / "data" / "update_history.json"


def _load_history() -> list[dict[str, Any]]:
    hp = _history_path()
    if not hp.exists():
        return []
    try:
        data = json.loads(hp.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _append_history(entry: dict[str, Any]) -> None:
    hp = _history_path()
    hp.parent.mkdir(parents=True, exist_ok=True)
    hist = _load_history()
    hist.insert(0, entry)
    hist = hist[:50]
    tmp = hp.with_suffix(".tmp")
    tmp.write_text(json.dumps(hist, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(hp)


def _is_safe_rel(name: str) -> tuple[bool, str]:
    """规范化压缩包内路径并拦截 Zip Slip / 绝对路径 / Windows 盘符。"""
    norm = name.replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    if not norm or norm.endswith("/"):
        return False, ""
    if norm.startswith("/") or re.match(r"^[A-Za-z]:", norm):
        return False, ""
    parts = [p for p in norm.split("/") if p]
    if any(p == ".." for p in parts):
        return False, ""
    return True, "/".join(parts)


def _is_protected(rel_path: str) -> bool:
    low = rel_path.lower()
    if any(low.startswith(pref.lower()) for pref in PROTECTED_PREFIXES):
        return True
    base = low.rsplit("/", 1)[-1]
    if base in {x.lower() for x in PROTECTED_EXACT}:
        return True
    if low.endswith(PROTECTED_SUFFIXES):
        return True
    return False


def _strip_single_top_dir(names: list[str]) -> str:
    """若压缩包所有条目都包裹在同一个顶层目录内（如 app/ 或 外贸工作台-Pro-v7.1.0/），返回该前缀。"""
    tops = set()
    for n in names:
        ok, clean = _is_safe_rel(n)
        if not ok:
            continue
        if "/" in clean:
            tops.add(clean.split("/", 1)[0])
        else:
            return ""
    if len(tops) == 1:
        top = next(iter(tops))
        if top not in ("web", "assets", "data", "tools", "tests"):
            return top + "/"
    return ""


def _pre_update_backup(old_ver: str, new_ver: str) -> str:
    """更新前自动使用 SQLite 在线备份 API 快照 inquiries.db。"""
    if not core.DB_PATH.exists():
        return ""
    bdir = core.BASE / "data" / "backups"
    bdir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_old = re.sub(r"[^0-9A-Za-z._-]", "_", old_ver or "unknown")
    safe_new = re.sub(r"[^0-9A-Za-z._-]", "_", new_ver or "unknown")
    dest = bdir / f"pre_update_{safe_old}_to_{safe_new}_{ts}.db"
    src_conn = sqlite3.connect(str(core.DB_PATH), timeout=15)
    dst_conn = sqlite3.connect(str(dest))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()
    return str(dest)


def get_update_status() -> dict[str, Any]:
    cfg = core.load_config()
    ucfg = cfg.get("update") or {}
    meta = core.load_version_meta()
    cur_ver = str(meta.get("version") or core.APP_VERSION)
    last_remote = str(ucfg.get("last_remote_version") or "")
    migrations = []
    try:
        with core.DB_LOCK:
            c = core.connect()
            try:
                if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'").fetchone():
                    migrations = [dict(r) for r in c.execute(
                        "SELECT version, applied_at, note FROM schema_migrations ORDER BY applied_at DESC LIMIT 20"
                    )]
            finally:
                c.close()
    except Exception:
        pass
    return {
        "ok": True,
        "version": cur_ver,
        "runtime_version": core.APP_VERSION,
        "channel": str(ucfg.get("channel") or meta.get("channel") or "stable"),
        "build_date": str(meta.get("build_date") or ""),
        "min_compatible_db": str(meta.get("min_compatible_db") or ""),
        "notes": meta.get("notes") if isinstance(meta.get("notes"), list) else [],
        "manifest_url": str(ucfg.get("manifest_url") or getattr(core, "DEFAULT_UPDATE_MANIFEST_URL", "")),
        "default_manifest_url": str(getattr(core, "DEFAULT_UPDATE_MANIFEST_URL", "")),
        "auto_check": bool(ucfg.get("auto_check", True)),
        "last_checked_at": str(ucfg.get("last_checked_at") or ""),
        "last_remote_version": last_remote,
        "has_update": bool(last_remote and is_newer(last_remote, cur_ver)),
        "is_frozen": bool(getattr(sys, "frozen", False)),
        "platform": sys.platform,
        "base_dir": str(core.BASE),
        "data_dir": str(core.DATA),
        "history": _load_history(),
        "migrations": migrations,
    }


def save_update_config(payload: dict[str, Any]) -> dict[str, Any]:
    cfg = core.load_config()
    u = cfg.setdefault("update", {})
    if "manifest_url" in payload:
        url = str(payload.get("manifest_url") or "").strip()
        if url and not re.match(r"^https?://", url, re.I):
            return {"ok": False, "message": "更新清单地址必须以 http:// 或 https:// 开头"}
        u["manifest_url"] = url
    if "channel" in payload:
        ch = str(payload.get("channel") or "stable").strip().lower()
        if ch not in ("stable", "beta"):
            ch = "stable"
        u["channel"] = ch
    if "auto_check" in payload:
        u["auto_check"] = bool(payload.get("auto_check"))
    core.save_config(cfg)
    return {"ok": True, "message": "更新源配置已保存", "config": u}


def _http_get_bytes(url: str, timeout: int = 20, max_bytes: int = MAX_UPLOAD_BYTES) -> bytes:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("仅支持 http/https 更新地址")
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": f"TradeDeskPro/{core.APP_VERSION}",
            "Accept": "application/octet-stream, application/json, */*",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        chunks = []
        total = 0
        while True:
            buf = resp.read(65536)
            if not buf:
                break
            total += len(buf)
            if total > max_bytes:
                raise ValueError("下载文件超过大小限制（160 MB）")
            chunks.append(buf)
        return b"".join(chunks)


def check_remote_update(manifest_url: str | None = None) -> dict[str, Any]:
    cfg = core.load_config()
    u = cfg.setdefault("update", {})
    url = effective_manifest_url(manifest_url)
    if not url:
        return {"ok": False, "message": "请先填写远程 release-manifest.json 地址，或直接使用下方「上传离线更新包 (.zip)」"}
    try:
        raw = _http_get_bytes(url, timeout=15, max_bytes=2 * 1024 * 1024)
        manifest = json.loads(raw.decode("utf-8"))
        if not isinstance(manifest, dict) or not manifest.get("version"):
            return {"ok": False, "message": "清单格式无效：缺少 version 字段"}
    except Exception as e:
        return {"ok": False, "message": f"检查更新失败：{e}"}

    cur_ver = str(core.load_version_meta().get("version") or core.APP_VERSION)
    rem_ver = str(manifest.get("version") or "")
    u["last_checked_at"] = core.now_str()
    u["last_remote_version"] = rem_ver
    core.save_config(cfg)

    assets = manifest.get("assets") if isinstance(manifest.get("assets"), dict) else {}
    return {
        "ok": True,
        "current_version": cur_ver,
        "remote_version": rem_ver,
        "has_update": is_newer(rem_ver, cur_ver),
        "channel": manifest.get("channel") or "stable",
        "build_date": manifest.get("build_date") or "",
        "notes": manifest.get("notes") if isinstance(manifest.get("notes"), list) else [],
        "assets": assets,
        "checked_at": u["last_checked_at"],
        "message": f"发现新版本 v{rem_ver}" if is_newer(rem_ver, cur_ver) else f"当前已是最新版本 (v{cur_ver})",
    }


def _record_migration(version: str, note: str) -> None:
    try:
        with core.DB_LOCK:
            c = core.connect()
            try:
                c.execute(
                    "CREATE TABLE IF NOT EXISTS schema_migrations ("
                    "version TEXT PRIMARY KEY, applied_at TEXT NOT NULL, note TEXT DEFAULT '')"
                )
                c.execute(
                    "INSERT INTO schema_migrations(version, applied_at, note) VALUES(?, ?, ?) "
                    "ON CONFLICT(version) DO UPDATE SET applied_at=excluded.applied_at, note=excluded.note",
                    (version, core.now_str(), note),
                )
                c.commit()
            finally:
                c.close()
    except Exception:
        pass


def apply_update_zip(
    zip_bytes: bytes,
    filename: str = "update.zip",
    expected_sha256: str = "",
    source: str = "offline_zip",
    target_root: Path | None = None,
    force_frozen: bool | None = None,
    launch_swap: bool = True,
) -> dict[str, Any]:
    """应用离线或远程下载的 .zip 更新包（全量或 UpdatePatch.zip）。"""
    if not zip_bytes:
        return {"ok": False, "message": "更新包内容为空"}
    if len(zip_bytes) > MAX_UPLOAD_BYTES:
        return {"ok": False, "message": "更新包超过 160 MB 限制"}

    actual_sha = sha256_bytes(zip_bytes)
    if expected_sha256 and actual_sha != expected_sha256.strip().lower():
        return {"ok": False, "message": f"SHA-256 校验失败（期望 {expected_sha256[:12]}…，实际 {actual_sha[:12]}…）"}

    try:
        zf = zipfile.ZipFile(io.BytesIO(zip_bytes), "r")
    except Exception as e:
        return {"ok": False, "message": f"无效的 ZIP 更新包：{e}"}

    with zf:
        bad = zf.testzip()
        if bad is not None:
            return {"ok": False, "message": f"ZIP 文件损坏：{bad}"}

        raw_names = [info.filename for info in zf.infolist() if not info.is_dir()]
        if not raw_names:
            return {"ok": False, "message": "更新包内没有任何文件"}

        # 严格路径安全检查（拒绝 Zip Slip）
        checked: list[tuple[zipfile.ZipInfo, str]] = []
        for info in zf.infolist():
            if info.is_dir():
                continue
            ok, clean = _is_safe_rel(info.filename)
            if not ok:
                return {"ok": False, "message": f"检测到不安全路径，已拒绝安装：{info.filename}"}
            checked.append((info, clean))

        strip_pref = _strip_single_top_dir([c for _, c in checked])
        normalized: list[tuple[zipfile.ZipInfo, str]] = []
        for info, clean in checked:
            rel = clean[len(strip_pref):] if (strip_pref and clean.startswith(strip_pref)) else clean
            if not rel:
                continue
            # 若包内含 app/ 子目录且同时无顶层 app.py（如 macOS 分发包），下钻 app/
            normalized.append((info, rel))

        has_top_app_py = any(r == "app.py" for _, r in normalized)
        has_sub_app_py = any(r == "app/app.py" for _, r in normalized)
        if not has_top_app_py and has_sub_app_py:
            normalized = [(i, r[4:]) for i, r in normalized if r.startswith("app/")]

        # 解析更新包内 VERSION.json
        old_ver = str(core.load_version_meta().get("version") or core.APP_VERSION)
        new_ver = old_ver
        for info, rel in normalized:
            if rel == "VERSION.json":
                try:
                    vmeta = json.loads(zf.read(info).decode("utf-8"))
                    if isinstance(vmeta, dict) and vmeta.get("version"):
                        new_ver = str(vmeta["version"])
                except Exception:
                    pass
                break

        # 更新前自动备份数据库
        backup_path = ""
        try:
            backup_path = _pre_update_backup(old_ver, new_ver)
        except Exception as e:
            core.log("WARN", f"更新前备份数据库警告：{e}")

        frozen = bool(getattr(sys, "frozen", False)) if force_frozen is None else bool(force_frozen)
        exe_entry = next(
            ((i, r) for i, r in normalized if r.lower().endswith((".exe",)) and r.rsplit("/", 1)[-1].lower() in ("外贸工作台.exe", "inquirycrm.exe")),
            None,
        )

        # Case A：冻结版 Windows 包含新可执行文件 → 完整暂存 (--onedir 支持 _internal/) 并生成热替换脚本
        if frozen and sys.platform == "win32" and exe_entry is not None:
            inst_dir = Path(target_root).resolve() if target_root is not None else Path(sys.executable).resolve().parent
            cur_exe = inst_dir / "外贸工作台.exe"
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            safe_new = re.sub(r"[^0-9A-Za-z._-]", "_", new_ver or "new")
            upd_dir = core.BASE / "data" / "updates"
            stage_dir = upd_dir / f"stage_{safe_new}_{ts}"
            stage_dir.mkdir(parents=True, exist_ok=True)

            staged_count = 0
            skipped_count = 0
            for info, rel in normalized:
                if _is_protected(rel):
                    skipped_count += 1
                    continue
                dst = (stage_dir / rel).resolve()
                try:
                    dst.relative_to(stage_dir.resolve())
                except ValueError:
                    return {"ok": False, "message": f"暂存路径越界，已终止：{rel}"}
                dst.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src_f, open(dst, "wb") as out_f:
                    shutil.copyfileobj(src_f, out_f)
                staged_count += 1

            swap_bat = upd_dir / "apply_update.bat"
            pid = os.getpid()
            copy_top_lines = []
            for top_name in ("外贸工作台.exe", "VERSION.json", "tradedesk_app.ico", "logo.ico", "CHANGELOG.md", "DEVELOPMENT.md"):
                if (stage_dir / top_name).exists():
                    copy_top_lines.append(f'copy /y "{stage_dir / top_name}" "{inst_dir / top_name}" >nul')
            has_internal = (stage_dir / "_internal").is_dir()
            internal_block = (
                f'if exist "{stage_dir / "_internal"}" (\r\n'
                f'  robocopy "{stage_dir / "_internal"}" "{inst_dir / "_internal"}" /MIR /R:5 /W:1 /NFL /NDL /NJH /NJS /NC /NS /NP >nul\r\n'
                ')\r\n'
                if has_internal
                else ""
            )
            bat_txt = (
                "@echo off\r\n"
                "chcp 65001 >nul\r\n"
                f'set "TARGET_PID={pid}"\r\n'
                "set /a TRIES=0\r\n"
                ":wait_exit\r\n"
                "set /a TRIES+=1\r\n"
                'tasklist /FI "PID eq %TARGET_PID%" 2>nul | find "%TARGET_PID%" >nul\r\n'
                "if errorlevel 1 goto do_swap\r\n"
                "if %TRIES% GEQ 6 (\r\n"
                '  taskkill /F /PID %TARGET_PID% >nul 2>nul\r\n'
                ")\r\n"
                "if %TRIES% GEQ 12 goto do_swap\r\n"
                "ping -n 2 127.0.0.1 >nul\r\n"
                "goto wait_exit\r\n"
                ":do_swap\r\n"
                "ping -n 2 127.0.0.1 >nul\r\n"
                + "\r\n".join(copy_top_lines)
                + "\r\n"
                + internal_block
                + f'rmdir /s /q "{stage_dir}" 2>nul\r\n'
                + f'start "" "{cur_exe}"\r\n'
                + 'del "%~f0"\r\n'
            )
            swap_bat.write_bytes(bat_txt.encode("utf-8"))

            auto_restart = bool(launch_swap and target_root is None)
            entry = {
                "timestamp": core.now_str(),
                "from_version": old_ver,
                "to_version": new_ver,
                "source": source,
                "mode": "frozen_onedir_swap",
                "filename": filename,
                "sha256": actual_sha,
                "files_updated": staged_count,
                "files_skipped": skipped_count,
                "backup_path": backup_path,
                "restart_required": True,
            }
            _append_history(entry)
            _record_migration(new_ver, f"update:{source}")
            if auto_restart:
                try:
                    subprocess.Popen(["cmd", "/c", str(swap_bat)], **core.win_no_window_kwargs())
                    threading.Timer(1.2, lambda: os._exit(0)).start()
                except Exception:
                    auto_restart = False
            return {
                "ok": True,
                "mode": "frozen_onedir_swap",
                "from_version": old_ver,
                "to_version": new_ver,
                "stage_dir": str(stage_dir),
                "swap_script": str(swap_bat),
                "files_updated": staged_count,
                "files_skipped": skipped_count,
                "backup_path": backup_path,
                "sha256": actual_sha,
                "restart_required": True,
                "auto_restarting": auto_restart,
                "message": (
                    f"新版主程序 (v{new_ver}) 已校验并暂存（{staged_count} 个文件，保护跳过 {skipped_count} 个用户文件），软件将在 2 秒后自动重启完成替换。"
                    if auto_restart
                    else f"新版主程序 (v{new_ver}) 已校验并暂存（{staged_count} 个文件），数据库已备份。"
                ),
            }

        # Case B（源码 / macOS .app 原地更新）或 Case C（冻结版 web/ + VERSION.json 外部覆盖补丁）
        if target_root is not None:
            dest_root = Path(target_root).resolve()
            mode = "target_override"
        elif frozen:
            dest_root = core.BASE.resolve()
            mode = "frozen_web_patch"
        else:
            dest_root = (core.RES_DIR if (core.RES_DIR / "app.py").exists() else core.BASE).resolve()
            mode = "source_inplace"

        updated = 0
        skipped = 0
        for info, rel in normalized:
            if _is_protected(rel):
                skipped += 1
                continue
            if mode == "frozen_web_patch":
                if not any(rel == a or rel.startswith(a) for a in ALLOWED_PATCH_ROOTS):
                    skipped += 1
                    continue
            dst = (dest_root / rel).resolve()
            try:
                dst.relative_to(dest_root)
            except ValueError:
                return {"ok": False, "message": f"目标路径越界，已终止：{rel}"}
            dst.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src_f, open(dst, "wb") as out_f:
                shutil.copyfileobj(src_f, out_f)
            if rel.endswith((".sh", ".command")) and os.name != "nt":
                try:
                    os.chmod(dst, 0o755)
                except Exception:
                    pass
            updated += 1

        if updated == 0:
            return {"ok": False, "message": "更新包内未包含可安装的程序文件（数据文件已按安全策略跳过）"}

        entry = {
            "timestamp": core.now_str(),
            "from_version": old_ver,
            "to_version": new_ver,
            "source": source,
            "mode": mode,
            "filename": filename,
            "sha256": actual_sha,
            "files_updated": updated,
            "files_skipped": skipped,
            "backup_path": backup_path,
            "restart_required": True,
        }
        _append_history(entry)
        _record_migration(new_ver, f"update:{source}")
        core.log("INFO", f"已应用更新包 {filename}：{old_ver} → {new_ver}（更新 {updated} 个文件，跳过 {skipped} 个保护文件）")
        return {
            "ok": True,
            "mode": mode,
            "from_version": old_ver,
            "to_version": new_ver,
            "files_updated": updated,
            "files_skipped": skipped,
            "backup_path": backup_path,
            "sha256": actual_sha,
            "restart_required": True,
            "message": f"已成功更新至 v{new_ver}（更新 {updated} 个文件，保护跳过 {skipped} 个用户文件）。请刷新或重启软件以加载最新功能。",
        }


def apply_remote_update(manifest_url: str | None = None, asset_key: str = "") -> dict[str, Any]:
    eff_url = effective_manifest_url(manifest_url)
    chk = check_remote_update(eff_url)
    if not chk.get("ok"):
        return chk
    if not chk.get("has_update"):
        return {"ok": True, "up_to_date": True, "message": chk.get("message") or "当前已是最新版本"}
    assets = chk.get("assets") or {}
    if not asset_key:
        if getattr(sys, "frozen", False) and sys.platform == "win32":
            prefs = ("windows", "patch")
        elif sys.platform == "darwin":
            prefs = ("patch", "macos")
        else:
            prefs = ("patch", "windows", "macos")
        for k in prefs:
            if k in assets:
                asset_key = k
                break
    info = assets.get(asset_key) if asset_key else None
    if not isinstance(info, dict) or not info.get("url"):
        return {"ok": False, "message": f"远程清单未提供适合当前平台的下载地址（key={asset_key or 'auto'}）"}
    dl_url = str(info["url"])
    if eff_url and not re.match(r"^https?://", dl_url, re.I):
        dl_url = urllib.parse.urljoin(eff_url, dl_url)
    try:
        raw = _http_get_bytes(dl_url, timeout=90, max_bytes=MAX_UPLOAD_BYTES)
    except Exception as e:
        return {"ok": False, "message": f"下载更新包失败：{e}"}
    return apply_update_zip(
        raw,
        filename=str(info.get("filename") or f"{asset_key}.zip"),
        expected_sha256=str(info.get("sha256") or ""),
        source=f"remote:{asset_key}",
    )
