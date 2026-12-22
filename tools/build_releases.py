# -*- coding: utf-8 -*-
"""外贸工作台 Pro v7.0.0 · 双平台发行包构建脚本（Windows x64 + MacBook M系列 Apple Silicon）。

用法：
  python tools/build_releases.py                  # 重新编译 Windows exe + 生成双平台发行包
  python tools/build_releases.py --skip-pyinstaller  # 跳过 PyInstaller，使用现有 exe 组装发行包
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RELEASES_DIR = ROOT / "dist" / "releases"
VERSION_FILE = ROOT / "VERSION.json"


def _load_version_meta() -> dict:
    if VERSION_FILE.exists():
        return json.loads(VERSION_FILE.read_text(encoding="utf-8"))
    return {"version": "7.1.0", "channel": "stable", "build_date": datetime.now().strftime("%Y-%m-%d"), "notes": []}


def _bump_version(kind: str) -> dict:
    meta = _load_version_meta()
    cur = str(meta.get("version") or "7.1.0").strip().lstrip("vV")
    nums = [int(m.group(0)) for m in (re.match(r"^\d+", p) for p in cur.split(".")) if m]
    while len(nums) < 3:
        nums.append(0)
    maj, mn, pat = nums[:3]
    if kind == "major":
        maj, mn, pat = maj + 1, 0, 0
    elif kind == "minor":
        mn, pat = mn + 1, 0
    else:
        pat += 1
    meta["version"] = f"{maj}.{mn}.{pat}"
    meta["build_date"] = datetime.now().strftime("%Y-%m-%d")
    VERSION_FILE.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return meta


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().lower()


VERSION_META = _load_version_meta()
VERSION = str(VERSION_META.get("version") or "7.1.0")
WIN_NAME = f"外贸工作台-Pro-v{VERSION}-Windows-x64"
MAC_NAME = f"外贸工作台-Pro-v{VERSION}-macOS-AppleSilicon"
PATCH_NAME = f"外贸工作台-Pro-v{VERSION}-UpdatePatch"


def _write_crlf(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")
    path.write_bytes(normalized.encode("utf-8"))


def _write_lf(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    path.write_bytes(normalized.encode("utf-8"))


def _copy_filtered_tree(src: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(
        src,
        dst,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", ".DS_Store", "Thumbs.db"),
    )


def _zip_windows_dir(src_dir: Path, zip_path: Path) -> None:
    if zip_path.exists():
        zip_path.unlink()
    base_parent = src_dir.parent
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in sorted(src_dir.rglob("*")):
            if p.is_file():
                arc = p.relative_to(base_parent).as_posix()
                zf.write(p, arc)


def _zip_macos_dir(src_dir: Path, zip_path: Path) -> None:
    """打包 macOS 分发目录：显式写入 UNIX creator 与 0755 可执行权限位。"""
    if zip_path.exists():
        zip_path.unlink()
    base_parent = src_dir.parent
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in sorted(src_dir.rglob("*")):
            if p.is_dir():
                continue
            arc = p.relative_to(base_parent).as_posix()
            raw = p.read_bytes()
            is_exec = p.suffix in (".command", ".sh")
            if is_exec:
                raw = raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
            zi = zipfile.ZipInfo.from_file(p, arc)
            zi.create_system = 3  # UNIX，确保 macOS 归档实用工具保留 POSIX 权限
            mode = 0o100755 if is_exec else 0o100644
            zi.external_attr = (mode & 0xFFFF) << 16
            zf.writestr(zi, raw, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)


def _build_windows_exe() -> Path:
    print("==> [1/5] 使用 PyInstaller (InquiryCRM.spec) 编译 Windows x64 免解压高速版 (--onedir)...")
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "InquiryCRM.spec"]
    subprocess.run(cmd, cwd=str(ROOT), check=True)
    app_dir = ROOT / "dist" / "外贸工作台Pro"
    exe_file = app_dir / "外贸工作台.exe"
    if not exe_file.exists() or not (app_dir / "_internal").is_dir():
        raise FileNotFoundError(f"PyInstaller 未生成完整目录版：{app_dir}")
    # 移除旧版 --onefile 遗留大文件避免误双击慢启动版本
    stale_root_exe = ROOT / "外贸工作台.exe"
    if stale_root_exe.exists():
        try:
            stale_root_exe.unlink()
        except Exception:
            pass
    total_mb = sum(p.stat().st_size for p in app_dir.rglob("*") if p.is_file()) / 1024 / 1024
    print(f"    已生成高速目录版：{app_dir} ({total_mb:.2f} MB)")
    return app_dir


def _stop_running_release_exe(rel_dir: Path) -> None:
    """温和关闭占用 dist/releases Windows 目录的旧实例（仅针对 8765 默认实例，绝不触碰 18767 预览服务）。"""
    import time
    import urllib.request

    target_exe = str((rel_dir / "外贸工作台.exe").resolve()).lower()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        req = urllib.request.Request(
            "http://127.0.0.1:8765/api/shutdown",
            data=b"",
            headers={"X-TradeDesk-Launcher": "1"},
            method="POST",
        )
        opener.open(req, timeout=2).read()
        time.sleep(1.0)
    except Exception:
        pass
    if os.name == "nt":
        ps = (
            "$t = '" + target_exe.replace("'", "''") + "'; "
            "Get-CimInstance Win32_Process -Filter \"Name='外贸工作台.exe'\" | "
            "Where-Object { $_.ExecutablePath -and $_.ExecutablePath.ToLower() -eq $t } | "
            "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
        )
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(0.5)


def _commercial_default_config() -> dict:
    """生成不含任何个人邮箱/本机路径的商业发行版默认配置。"""
    return {
        "imap": {"enabled": False, "host": "", "port": 993, "user": "", "folder": "INBOX", "days_back": 365},
        "local": {"enabled": False, "data_dir": "", "months_back": 12},
        "smtp": {"enabled": False, "host": "", "port": 465, "user": "", "ssl": True},
        "poll_minutes": 5,
        "auto_sync_on_start": True,
        "map": {"amap_key": "", "amap_security": ""},
        "backup": {
            "enabled": True, "interval_hours": 24, "full_every_days": 7, "keep": 7,
            "keep_full": 4, "dest_dir": "", "mirror_dir": "", "encrypt": False, "include_secrets": True,
        },
        "ai": {"enabled": False, "endpoint": "https://api.openai.com/v1/chat/completions", "model": "gpt-4o-mini", "api_key_enc": "", "timeout": 60, "max_chars": 12000},
        "todo": {
            "enabled": True, "daily_time": "08:30", "lookback_days": 30, "max_items": 40,
            "include_all_mail": False, "reply_detection": "loose", "webhook": "",
            "auto_tree": True, "tree_use_ai": False, "catch_up_on_start": True,
        },
        "network": {"bind": "127.0.0.1", "port": 8765, "access_key_hash": "", "http_mode": "system"},
        "auth": {"require_local_login": True, "remember_days": 30},
        "brand": {
            "app_name": "外贸工作台 Pro",
            "app_sub": "智能外贸 B2B 客户与订单工作台",
            "company_cn": "",
            "company_en": "",
            "company_addr": "",
            "company_contact": "",
            "contact_person": "",
            "brand_color": "#0071e3",
            "logo_file": "",
            "logo_rev": 0,
        },
        "plugins": {},
        "news": {"enabled": True, "refresh_minutes": 15, "daily_time": "08:00", "auto_fetch_on_start": True},
        "voice": {"enabled": True, "language": "auto", "use_itn": True},
        "update": {
            "channel": "stable",
            "manifest_url": "https://github.com/AndrewTang1103/tradedesk-pro-releases/releases/latest/download/release-manifest.json",
            "auto_check": True,
            "last_checked_at": "",
            "last_remote_version": "",
        },
        "legacy_imported": True,
    }


def _assemble_windows_release(app_src: Path) -> Path:
    print(f"==> [2/5] 组装 Windows x64 商业发行包 ({WIN_NAME})...")
    out_dir = RELEASES_DIR / WIN_NAME
    _stop_running_release_exe(out_dir)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if app_src.is_dir():
        shutil.copy2(app_src / "外贸工作台.exe", out_dir / "外贸工作台.exe")
        _copy_filtered_tree(app_src / "_internal", out_dir / "_internal")
    else:
        shutil.copy2(app_src, out_dir / "外贸工作台.exe")
    if (ROOT / "logo.ico").exists():
        shutil.copy2(ROOT / "logo.ico", out_dir / "logo.ico")
    if (ROOT / "tradedesk_app.ico").exists():
        shutil.copy2(ROOT / "tradedesk_app.ico", out_dir / "tradedesk_app.ico")
    if VERSION_FILE.exists():
        shutil.copy2(VERSION_FILE, out_dir / "VERSION.json")
    for doc_name in ("CHANGELOG.md", "DEVELOPMENT.md"):
        if (ROOT / doc_name).exists():
            shutil.copy2(ROOT / doc_name, out_dir / doc_name)
    (out_dir / "config.json").write_text(
        json.dumps(_commercial_default_config(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    install_bat = r"""@echo off
chcp 65001 >nul
title 外贸工作台 Pro v__VERSION__ · 一键安装向导
cd /d "%~dp0"
set "INST=%LOCALAPPDATA%\TradeDeskCRM"

echo.
echo   ======================================================
echo     外贸工作台 Pro v__VERSION__ - Windows 一键安装到本机
echo   ======================================================
echo.
echo   安装目录: %INST%
echo   数据目录: %INST%\data (独立保存，升级不丢失)
echo.

if not exist "%INST%" mkdir "%INST%"
if not exist "%INST%\data" mkdir "%INST%\data"

echo   [1/3] 正在复制主程序与高速运行库（免解压秒开）...
copy /y "外贸工作台.exe" "%INST%\外贸工作台.exe" >nul
if errorlevel 1 (
  echo   [错误] 无法写入 %INST%\外贸工作台.exe，请先关闭正在运行的外贸工作台再重试。
  pause
  exit /b 1
)
if exist "_internal" (
  robocopy "_internal" "%INST%\_internal" /MIR /NFL /NDL /NJH /NJS /NC /NS /NP >nul
  if errorlevel 8 (
    echo   [错误] 复制运行库 _internal 失败，请关闭正在运行的程序后重试。
    pause
    exit /b 1
  )
)
if exist "logo.ico" copy /y "logo.ico" "%INST%\logo.ico" >nul
if exist "tradedesk_app.ico" copy /y "tradedesk_app.ico" "%INST%\tradedesk_app.ico" >nul
if exist "VERSION.json" copy /y "VERSION.json" "%INST%\VERSION.json" >nul
if not exist "%INST%\config.json" if exist "config.json" copy /y "config.json" "%INST%\config.json" >nul

echo   [2/3] 正在生成桌面与开始菜单快捷方式（刷新系统图标缓存）...
powershell -NoProfile -Command "$ws=New-Object -ComObject WScript.Shell; $ico='%INST%\tradedesk_app.ico'; if(-not (Test-Path $ico)){$ico='%INST%\logo.ico'}; $desk=[Environment]::GetFolderPath('Desktop'); $s=$ws.CreateShortcut((Join-Path $desk '外贸工作台 Pro.lnk')); $s.TargetPath='%INST%\外贸工作台.exe'; $s.WorkingDirectory='%INST%'; if(Test-Path $ico){$s.IconLocation=$ico+',0'}; $s.Save(); $sm=Join-Path ([Environment]::GetFolderPath('Programs')) '外贸工作台 Pro.lnk'; $s2=$ws.CreateShortcut($sm); $s2.TargetPath='%INST%\外贸工作台.exe'; $s2.WorkingDirectory='%INST%'; if(Test-Path $ico){$s2.IconLocation=$ico+',0'}; $s2.Save(); Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; public class ShNotify { [DllImport(\"shell32.dll\")] public static extern void SHChangeNotify(int wEventId, uint uFlags, IntPtr dwItem1, IntPtr dwItem2); }' -ErrorAction SilentlyContinue; [ShNotify]::SHChangeNotify(0x08000000, 0, [IntPtr]::Zero, [IntPtr]::Zero)" >nul 2>nul
ie4uinit.exe -show >nul 2>nul

(
  echo @echo off
  echo chcp 65001 ^>nul
  echo echo 正在移除桌面与开始菜单快捷方式（保留 data 用户数据目录）...
  echo del /f /q "%%USERPROFILE%%\Desktop\外贸工作台 Pro.lnk" 2^>nul
  echo del /f /q "%%APPDATA%%\Microsoft\Windows\Start Menu\Programs\外贸工作台 Pro.lnk" 2^>nul
  echo del /f /q "%%~dp0外贸工作台.exe" 2^>nul
  echo if exist "%%~dp0_internal" rmdir /s /q "%%~dp0_internal" 2^>nul
  echo echo 卸载完成。如需彻底删除数据，请手动删除 "%%~dp0data" 文件夹。
  echo pause
) > "%INST%\卸载-外贸工作台Pro.bat"

echo   [3/3] 安装完成！正在为您启动「外贸工作台 Pro」...
start "" "%INST%\外贸工作台.exe"
echo.
echo   以后请直接双击桌面图标「外贸工作台 Pro」启动。
timeout /t 3 >nul
""".replace("__VERSION__", VERSION)
    _write_crlf(out_dir / "一键安装到本机.bat", install_bat)

    lan_bat = r"""@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist "%LOCALAPPDATA%\TradeDeskCRM\外贸工作台.exe" (
  start "" "%LOCALAPPDATA%\TradeDeskCRM\外贸工作台.exe" --lan
) else (
  start "" "%~dp0外贸工作台.exe" --lan
)
"""
    _write_crlf(out_dir / "启动-局域网团队版.bat", lan_bat)

    readme_win = f"""外贸工作台 Pro v{VERSION} · Windows (x64) 安装与使用说明
======================================================

【方式一：标准本机安装（推荐）】
1. 解压本压缩包到任意文件夹；
2. 双击运行「一键安装到本机.bat」（无需管理员权限，也不需安装 Python）；
3. 程序将自动安装至 %LOCALAPPDATA%\\TradeDeskCRM 并生成桌面与开始菜单快捷方式；
4. 后续直接双击桌面「外贸工作台 Pro」图标即可使用。

【方式二：免安装绿色便携版】
- 直接把「外贸工作台.exe」拷贝到任意文件夹或 U 盘双击即可运行；
- 所有数据库、附件、配置均保存在程序同级 data\\ 文件夹内，不写系统注册表。

【联网与团队共享】
- 支持配置企业邮箱 IMAP/SMTP 同步、在线网页登录；
- 团队主机可双击「启动-局域网团队版.bat」开启局域网访问（同事通过浏览器输入局域网 IP:8765 与账号登录）。

【卸载】
- 运行 %LOCALAPPDATA%\\TradeDeskCRM\\卸载-外贸工作台Pro.bat（默认保留 data 客户数据防止误删）。
"""
    _write_crlf(out_dir / "Windows安装与使用说明.txt", readme_win)

    zip_path = RELEASES_DIR / f"{WIN_NAME}.zip"
    _zip_windows_dir(out_dir, zip_path)
    print(f"    已生成：{zip_path} ({zip_path.stat().st_size / 1024 / 1024:.2f} MB)")
    return zip_path


def _assemble_macos_release() -> Path:
    print(f"==> [3/4] 组装 MacBook M系列 (Apple Silicon arm64) 发行包 ({MAC_NAME})...")
    out_dir = RELEASES_DIR / MAC_NAME
    if out_dir.exists():
        shutil.rmtree(out_dir)
    app_dir = out_dir / "app"
    app_dir.mkdir(parents=True, exist_ok=True)

    # 先确保工作区 build_mac.sh 为 LF 换行
    if (ROOT / "build_mac.sh").exists():
        _write_lf(ROOT / "build_mac.sh", (ROOT / "build_mac.sh").read_text(encoding="utf-8"))

    # 复制干净的 v7.0 后端源码与配置文件
    for py_file in sorted(ROOT.glob("*.py")):
        shutil.copy2(py_file, app_dir / py_file.name)

    for cfg_name in ("VERSION.json", "CHANGELOG.md", "DEVELOPMENT.md", "capabilities.json", "reply_templates.json", "requirements.txt", "logo.ico", "InquiryCRM.spec", "build_mac.sh"):
        src = ROOT / cfg_name
        if src.exists():
            if cfg_name == "build_mac.sh":
                _write_lf(app_dir / cfg_name, src.read_text(encoding="utf-8"))
            else:
                shutil.copy2(src, app_dir / cfg_name)

    (app_dir / "default_config.json").write_text(
        json.dumps(_commercial_default_config(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    _copy_filtered_tree(ROOT / "web", app_dir / "web")

    assets_dst = app_dir / "assets"
    assets_dst.mkdir(parents=True, exist_ok=True)
    for asset_name in ("26DWBXT-1.pdf", "duowei_logo.png", "app_icon_1024.png", "app_icon.svg"):
        src = ROOT / "assets" / asset_name
        if src.exists():
            shutil.copy2(src, assets_dst / asset_name)
    if (ROOT / "assets" / "renders").exists():
        _copy_filtered_tree(ROOT / "assets" / "renders", assets_dst / "renders")

    install_command = r"""#!/bin/bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
xattr -cr "$SCRIPT_DIR" >/dev/null 2>&1 || true
SRC_APP="${SCRIPT_DIR}/app"
ARCH="$(uname -m)"
SUPPORT_DIR="${HOME}/Library/Application Support/TradeDeskCRM"
VENV_DIR="${SUPPORT_DIR}/venv"

clear
echo "================================================================"
echo "  外贸工作台 Pro v7.0.0 · MacBook (${ARCH}) 一键安装程序"
echo "================================================================"
echo

# 1. 检测 Python 3.9+（优先 Homebrew Apple Silicon 原生 Python；避免触发未装 Xcode 的 /usr/bin/python3 弹窗）
PY=""
for c in /opt/homebrew/bin/python3 /Library/Frameworks/Python.framework/Versions/Current/bin/python3 /usr/local/bin/python3 /usr/bin/python3 python3; do
  if [ "$c" = "/usr/bin/python3" ] && ! xcode-select -p >/dev/null 2>&1; then
    continue
  fi
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' 2>/dev/null; then
    PY="$c"
    break
  fi
done

if [ -z "$PY" ]; then
  echo "[提示] 当前 MacBook 尚未安装 Python 3.9+ 运行时。"
  if command -v brew >/dev/null 2>&1; then
    echo "检测到 Homebrew，正在为您安装 python@3.12 ..."
    brew install python@3.12 python-tk@3.12 || true
    PY="$(command -v python3 || echo /opt/homebrew/bin/python3)"
  else
    echo "请先安装 Python 3.12 for macOS（支持 Apple Silicon M1/M2/M3/M4）："
    echo "  官方安装包: https://www.python.org/downloads/macos/"
    echo "安装完成后重新双击本文件即可。"
    open "https://www.python.org/downloads/macos/" 2>/dev/null || true
    read -r -p "按回车键关闭…" _
    exit 1
  fi
fi

PY_VER="$("$PY" -c 'import platform,sys; print(f"{sys.version.split()[0]} ({platform.machine()})")')"
echo "==> [1/5] 已检测到 Python: ${PY} [${PY_VER}]"

# 2. 选择可写应用程序目录（优先 /Applications，若无权限则 ~/Applications）
if [ -w "/Applications" ]; then
  APP_BUNDLE="/Applications/外贸工作台 Pro.app"
else
  mkdir -p "${HOME}/Applications"
  APP_BUNDLE="${HOME}/Applications/外贸工作台 Pro.app"
fi
echo "==> [2/5] 安装应用包至: ${APP_BUNDLE}"

rm -rf "$APP_BUNDLE"
mkdir -p "${APP_BUNDLE}/Contents/MacOS" "${APP_BUNDLE}/Contents/Resources"
cp -R "$SRC_APP" "${APP_BUNDLE}/Contents/Resources/app"

# 3. 初始化独立虚拟环境与核心依赖（含 26DWBXT-1 矢量预览、Excel 导出、图像处理）
echo "==> [3/5] 初始化 Apple Silicon 运行环境与离线依赖包..."
mkdir -p "$SUPPORT_DIR"
if [ ! -f "${SUPPORT_DIR}/config.json" ] && [ -f "${APP_BUNDLE}/Contents/Resources/app/default_config.json" ]; then
  cp "${APP_BUNDLE}/Contents/Resources/app/default_config.json" "${SUPPORT_DIR}/config.json"
fi
if [ ! -x "${VENV_DIR}/bin/python" ]; then
  "$PY" -m venv "$VENV_DIR"
fi
VENV_PY="${VENV_DIR}/bin/python"
"$VENV_PY" -m pip install --upgrade pip -q >/dev/null 2>&1 || true
"$VENV_PY" -m pip install -r "${APP_BUNDLE}/Contents/Resources/app/requirements.txt" -q || \
  "$VENV_PY" -m pip install -r "${APP_BUNDLE}/Contents/Resources/app/requirements.txt" -i https://pypi.tuna.tsinghua.edu.cn/simple -q

# 4. 生成 macOS 高清应用图标 (AppIcon.icns) 与 Info.plist
echo "==> [4/5] 配置 macOS .app 图标与启动器..."
ICON_PNG="${APP_BUNDLE}/Contents/Resources/app/assets/app_icon_1024.png"
if [ ! -f "$ICON_PNG" ]; then
  ICON_PNG="${APP_BUNDLE}/Contents/Resources/app/web/logo.png"
fi
if [ -f "$ICON_PNG" ] && command -v sips >/dev/null 2>&1 && command -v iconutil >/dev/null 2>&1; then
  TMP_ICONSET="$(mktemp -d)/AppIcon.iconset"
  mkdir -p "$TMP_ICONSET"
  sips -z 16 16     "$ICON_PNG" --out "${TMP_ICONSET}/icon_16x16.png"      >/dev/null 2>&1 || true
  sips -z 32 32     "$ICON_PNG" --out "${TMP_ICONSET}/icon_16x16@2x.png"   >/dev/null 2>&1 || true
  sips -z 32 32     "$ICON_PNG" --out "${TMP_ICONSET}/icon_32x32.png"      >/dev/null 2>&1 || true
  sips -z 64 64     "$ICON_PNG" --out "${TMP_ICONSET}/icon_32x32@2x.png"   >/dev/null 2>&1 || true
  sips -z 128 128   "$ICON_PNG" --out "${TMP_ICONSET}/icon_128x128.png"    >/dev/null 2>&1 || true
  sips -z 256 256   "$ICON_PNG" --out "${TMP_ICONSET}/icon_128x128@2x.png" >/dev/null 2>&1 || true
  sips -z 256 256   "$ICON_PNG" --out "${TMP_ICONSET}/icon_256x256.png"    >/dev/null 2>&1 || true
  sips -z 512 512   "$ICON_PNG" --out "${TMP_ICONSET}/icon_256x256@2x.png" >/dev/null 2>&1 || true
  sips -z 512 512   "$ICON_PNG" --out "${TMP_ICONSET}/icon_512x512.png"    >/dev/null 2>&1 || true
  sips -z 1024 1024 "$ICON_PNG" --out "${TMP_ICONSET}/icon_512x512@2x.png" >/dev/null 2>&1 || true
  iconutil -c icns "$TMP_ICONSET" -o "${APP_BUNDLE}/Contents/Resources/AppIcon.icns" >/dev/null 2>&1 || true
  rm -rf "$(dirname "$TMP_ICONSET")"
fi

cat > "${APP_BUNDLE}/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key><string>zh_CN</string>
  <key>CFBundleDisplayName</key><string>外贸工作台 Pro</string>
  <key>CFBundleExecutable</key><string>TradeDeskPro</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundleIdentifier</key><string>com.duowei.tradedesk.crm</string>
  <key>CFBundleInfoDictionaryVersion</key><string>6.0</string>
  <key>CFBundleName</key><string>外贸工作台 Pro</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>__VERSION__</string>
  <key>CFBundleVersion</key><string>__VERSION__</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSMicrophoneUsageDescription</key><string>用于外贸工作台 Pro 文本框语音转文字输入</string>
</dict>
</plist>
PLIST

cat > "${APP_BUNDLE}/Contents/MacOS/TradeDeskPro" <<'EXEC'
#!/bin/bash
set -e
export PATH="/opt/homebrew/bin:/usr/local/bin:/Library/Frameworks/Python.framework/Versions/Current/bin:$PATH"
APP_RES="$(cd "$(dirname "$0")/../Resources" && pwd)"
SUPPORT_DIR="${HOME}/Library/Application Support/TradeDeskCRM"
PY="${SUPPORT_DIR}/venv/bin/python"
if [ ! -x "$PY" ]; then
  PY="$(command -v python3 || echo /opt/homebrew/bin/python3)"
fi
export CRM_DATA_DIR="${SUPPORT_DIR}"
cd "${APP_RES}/app"
exec "$PY" -X utf8 "${APP_RES}/app/launcher.py" "$@"
EXEC
chmod +x "${APP_BUNDLE}/Contents/MacOS/TradeDeskPro"

echo "==> [5/5] 清理安全隔离属性并启动应用..."
xattr -cr "$APP_BUNDLE" >/dev/null 2>&1 || true
if command -v codesign >/dev/null 2>&1; then
  codesign --force --deep --sign - "$APP_BUNDLE" >/dev/null 2>&1 || true
fi

echo
echo "安装完成！客户资料与数据库保存在："
echo "  ${SUPPORT_DIR}/data"
echo "以后请直接从「访达 → 应用程序 → 外贸工作台 Pro」或聚焦搜索打开。"
open -a "$APP_BUNDLE" || true
"""
    _write_lf(out_dir / "双击安装-外贸工作台Pro.command", install_command.replace("__VERSION__", VERSION).replace("v7.0.0", f"v{VERSION}"))

    dmg_command = r"""#!/bin/bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "${SCRIPT_DIR}/app"
chmod +x build_mac.sh
./build_mac.sh "$(uname -m)"
cp -f dist/*.dmg "${SCRIPT_DIR}/" 2>/dev/null || true
cp -f dist/*.zip "${SCRIPT_DIR}/" 2>/dev/null || true
echo
echo "独立 DMG 安装包已输出到：${SCRIPT_DIR}"
open "${SCRIPT_DIR}" || true
"""
    _write_lf(out_dir / "打包成独立DMG分发版.command", dmg_command)

    uninstall_command = r"""#!/bin/bash
set -euo pipefail
rm -rf "/Applications/外贸工作台 Pro.app" "${HOME}/Applications/外贸工作台 Pro.app"
echo "已卸载「外贸工作台 Pro.app」。"
echo "为防止误删客户资料，数据目录已保留在：${HOME}/Library/Application Support/TradeDeskCRM"
read -r -p "按回车键关闭…" _
"""
    _write_lf(out_dir / "卸载-外贸工作台Pro.command", uninstall_command)

    readme_mac = f"""外贸工作台 Pro v{VERSION} · MacBook M系列芯片 (Apple Silicon) 安装说明
====================================================================

【重要提示：macOS 提示“Apple 无法验证……是否包含恶意软件”怎么办？】
这是 macOS 15 (Sequoia) 及更新系统对从微信/浏览器/Windows 拷贝过来的未签名脚本的正常拦截，
不是软件中毒。请用以下任一方法 2 步放行：

■ 方法一（图形界面，最简单）：
  1. 在弹窗上点「完成」（注意：千万不要点「移到废纸篓」）；
  2. 打开「系统设置」→ 左侧「隐私与安全性」→ 拉到最下方「安全性」栏，
     找到“已阻止‘双击安装-外贸工作台Pro.command’”，点击右侧「仍要打开」并输入开机密码/指纹。

■ 方法二（终端一行命令，零弹窗最稳妥）：
  1. 按 Command + 空格 打开聚焦搜索，输入「终端」回车；
  2. 在终端输入：bash （注意 bash 后面有一个空格！）；
  3. 把文件夹里的「双击安装-外贸工作台Pro.command」直接拖进终端窗口，然后按回车即可自动安装。
  （或若解压在桌面，直接粘贴运行：
   xattr -cr ~/Desktop/外贸工作台-Pro-v{VERSION}-macOS-AppleSilicon && bash ~/Desktop/外贸工作台-Pro-v{VERSION}-macOS-AppleSilicon/双击安装-外贸工作台Pro.command）

【一、日常直接安装使用（推荐，1 分钟完成）】
1. 在 MacBook 上双击解压「外贸工作台-Pro-v{VERSION}-macOS-AppleSilicon.zip」；
2. 按上面方法一或方法二运行「双击安装-外贸工作台Pro.command」；
   - 脚本会自动检测或引导安装 Python 3.12（Apple Silicon 原生 arm64）；
   - 自动在「应用程序」生成带高清图标的「外贸工作台 Pro.app」并配置独立依赖环境；
   - 客户、邮件、报价单数据库保存在 ~/Library/Application Support/TradeDeskCRM/data，
     后续覆盖升级不会丢失任何数据。

【二、需要给同事发免 Python 的独立 .dmg 拖拽安装包？】
- 由于 Apple 芯片原生二进制不能在 Windows 上交叉编译，本包已内置一键打包脚本；
- 在任意一台 M1/M2/M3/M4 MacBook 上运行「打包成独立DMG分发版.command」，
  约 1~2 分钟即可在本目录直接生成完全免装 Python 的「外贸工作台-Pro-v{VERSION}-macOS-AppleSilicon-arm64.dmg」。

【三、卸载】
- 运行「卸载-外贸工作台Pro.command」即可移除程序（默认保留客户数据目录）。
"""
    _write_lf(out_dir / "MacBook-M系列安装说明.txt", readme_mac)

    quick_help = f"""Mac 提示「未打开 / Apple 无法验证是否包含恶意软件」？2 步立即解决！
==================================================================

原因：macOS 15 (Sequoia) 对未购买苹果开发者年费签名的本地脚本默认拦截（软件本身完全安全）。

【方法 1 · 系统设置放行（推荐）】
1. 弹窗点「完成」（不要点「移到废纸篓」）；
2. 打开「系统设置」→「隐私与安全性」→ 拉到下方「安全性」栏，
   点击「仍要打开」，输入密码/指纹确认即可安装。

【方法 2 · 终端拖入运行（最快，零弹窗）】
1. 按 Command + 空格，输入「终端」打开；
2. 输入：bash （bash 后面留一个空格）；
3. 把「双击安装-外贸工作台Pro.command」拖进终端窗口，按回车即可自动安装并启动。

如果解压在桌面，也可以直接复制下面整行粘贴到终端后回车：
xattr -cr ~/Desktop/外贸工作台-Pro-v{VERSION}-macOS-AppleSilicon && bash ~/Desktop/外贸工作台-Pro-v{VERSION}-macOS-AppleSilicon/双击安装-外贸工作台Pro.command
"""
    _write_lf(out_dir / "Mac提示无法验证-点我看2步解决.txt", quick_help)

    zip_path = RELEASES_DIR / f"{MAC_NAME}.zip"
    _zip_macos_dir(out_dir, zip_path)
    print(f"    已生成：{zip_path} ({zip_path.stat().st_size / 1024 / 1024:.2f} MB)")
    return zip_path


def _build_update_patch_zip() -> Path:
    """生成跨平台轻量离线热更新补丁包（仅含代码、web 前端、VERSION.json 与静态资产，不含 data/config）。"""
    print(f"==> [4/5] 生成离线更新补丁包 ({PATCH_NAME}.zip)...")
    zip_path = RELEASES_DIR / f"{PATCH_NAME}.zip"
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for name in ("VERSION.json", "CHANGELOG.md", "DEVELOPMENT.md", "capabilities.json", "reply_templates.json"):
            p = ROOT / name
            if p.exists():
                zf.write(p, name)
        for py_file in sorted(ROOT.glob("*.py")):
            zf.write(py_file, py_file.name)
        for p in sorted((ROOT / "web").rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts and p.suffix not in (".pyc", ".pyo"):
                zf.write(p, p.relative_to(ROOT).as_posix())
        for asset_name in ("26DWBXT-1.pdf", "duowei_logo.png", "app_icon_1024.png", "app_icon.svg"):
            p = ROOT / "assets" / asset_name
            if p.exists():
                zf.write(p, p.relative_to(ROOT).as_posix())
        rdir = ROOT / "assets" / "renders"
        if rdir.exists():
            for p in sorted(rdir.rglob("*")):
                if p.is_file() and p.name not in (".DS_Store", "Thumbs.db"):
                    zf.write(p, p.relative_to(ROOT).as_posix())
    print(f"    已生成：{zip_path} ({zip_path.stat().st_size / 1024 / 1024:.2f} MB)")
    return zip_path


def _write_release_manifest(win_zip: Path, mac_zip: Path, patch_zip: Path) -> Path:
    """输出标准 release-manifest.json（含各产物 SHA-256 与大小，供客户端在线更新检查使用）。"""
    meta = _load_version_meta()
    manifest = {
        "version": VERSION,
        "channel": str(meta.get("channel") or "stable"),
        "build_date": datetime.now().strftime("%Y-%m-%d"),
        "min_compatible_db": str(meta.get("min_compatible_db") or "7.0.0"),
        "notes": meta.get("notes") if isinstance(meta.get("notes"), list) else [],
        "assets": {
            "windows": {
                "filename": win_zip.name,
                "url": win_zip.name,
                "size": win_zip.stat().st_size,
                "sha256": _sha256_file(win_zip),
            },
            "macos": {
                "filename": mac_zip.name,
                "url": mac_zip.name,
                "size": mac_zip.stat().st_size,
                "sha256": _sha256_file(mac_zip),
            },
            "patch": {
                "filename": patch_zip.name,
                "url": patch_zip.name,
                "size": patch_zip.stat().st_size,
                "sha256": _sha256_file(patch_zip),
            },
        },
    }
    mp = RELEASES_DIR / "release-manifest.json"
    mp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"    已生成：{mp}")
    return mp


def main() -> int:
    global VERSION_META, VERSION, WIN_NAME, MAC_NAME, PATCH_NAME
    ap = argparse.ArgumentParser(description="构建 Windows x64、MacBook M系列发行包与离线更新补丁")
    ap.add_argument("--skip-pyinstaller", action="store_true", help="跳过 PyInstaller 编译，复用根目录外贸工作台.exe")
    ap.add_argument("--bump", choices=("patch", "minor", "major"), help="先递增 VERSION.json 版本号再构建")
    args = ap.parse_args()

    if args.bump:
        VERSION_META = _bump_version(args.bump)
        VERSION = str(VERSION_META["version"])
        WIN_NAME = f"外贸工作台-Pro-v{VERSION}-Windows-x64"
        MAC_NAME = f"外贸工作台-Pro-v{VERSION}-macOS-AppleSilicon"
        PATCH_NAME = f"外贸工作台-Pro-v{VERSION}-UpdatePatch"
        print(f"==> 版本号已递增至 v{VERSION}")

    RELEASES_DIR.mkdir(parents=True, exist_ok=True)
    if args.skip_pyinstaller:
        exe_path = ROOT / "dist" / "外贸工作台Pro"
        if not (exe_path / "外贸工作台.exe").exists():
            exe_path = ROOT / "外贸工作台.exe"
        if not exe_path.exists():
            raise FileNotFoundError("未找到现有 dist/外贸工作台Pro 或外贸工作台.exe，请去掉 --skip-pyinstaller 重新编译")
    else:
        exe_path = _build_windows_exe()

    win_zip = _assemble_windows_release(exe_path)
    mac_zip = _assemble_macos_release()
    patch_zip = _build_update_patch_zip()
    manifest_path = _write_release_manifest(win_zip, mac_zip, patch_zip)
    print("==> [5/5] 发行包与更新清单构建完成：")
    print(f"    Windows x64          : {win_zip}")
    print(f"    MacBook AppleSilicon : {mac_zip}")
    print(f"    UpdatePatch          : {patch_zip}")
    print(f"    Release Manifest     : {manifest_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
