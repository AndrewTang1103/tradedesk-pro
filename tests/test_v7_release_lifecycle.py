# -*- coding: utf-8 -*-
"""外贸工作台 Pro v7.1 · 标准软件生命周期、版本迁移、内置更新引擎与启动链路测试。"""
from __future__ import annotations

import io
import json
import sqlite3
import sys
import tempfile
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PASS = 0
FAIL = 0


def check(cond: bool, msg: str) -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [OK]   {msg}")
    else:
        FAIL += 1
        print(f"  [FAIL] {msg}")


def test_version_and_docs() -> None:
    print("1. 单一版本源与标准工程文档")
    vf = ROOT / "VERSION.json"
    check(vf.exists(), "VERSION.json 存在")
    meta = json.loads(vf.read_text(encoding="utf-8"))
    import core
    check(core.APP_VERSION == meta["version"], f"core.APP_VERSION ({core.APP_VERSION}) 与 VERSION.json 一致")
    check((ROOT / "CHANGELOG.md").exists(), "CHANGELOG.md 存在")
    check((ROOT / "DEVELOPMENT.md").exists(), "DEVELOPMENT.md 存在")
    check((ROOT / ".github" / "workflows" / "release.yml").exists(), "GitHub Actions release.yml 存在")
    check("update" in core.DEFAULT_CONFIG, "DEFAULT_CONFIG 包含 update 配置段")


def test_semver_and_migrations() -> None:
    print("2. SemVer 比较与 schema_migrations 台账")
    import core
    import updater

    check(updater.parse_version("v7.1.0") == (7, 1, 0), "parse_version('v7.1.0') == (7, 1, 0)")
    check(updater.is_newer("7.2.0", "7.1.0") is True, "7.2.0 > 7.1.0")
    check(updater.is_newer("7.1.0", "7.1.0") is False, "7.1.0 == 7.1.0")
    check(updater.is_newer("7.0.9", "7.1.0") is False, "7.0.9 < 7.1.0")

    core.init_db()
    c = core.connect()
    try:
        row = c.execute("SELECT version, applied_at FROM schema_migrations WHERE version=?", (core.APP_VERSION,)).fetchone()
    finally:
        c.close()
    check(row is not None and row[0] == core.APP_VERSION, f"schema_migrations 已记录当前版本 v{core.APP_VERSION}")


def test_remote_check_and_offline_patch() -> None:
    print("3. 远程清单检测、离线补丁无损应用、安全防护与更新前备份")
    import core
    import updater

    fake_manifest = json.dumps({
        "version": "9.9.9",
        "channel": "stable",
        "build_date": "2026-12-30",
        "notes": ["模拟新版本说明"],
        "assets": {"patch": {"filename": "patch.zip", "url": "patch.zip", "sha256": ""}},
    }).encode("utf-8")
    with mock.patch.object(updater, "_http_get_bytes", return_value=fake_manifest), \
            mock.patch.object(core, "save_config"):
        chk = updater.check_remote_update("https://example.com/release-manifest.json")
    check(chk.get("ok") and chk.get("has_update") and chk.get("remote_version") == "9.9.9", "远程 manifest 检测正确识别新版本 v9.9.9")

    # Zip-slip 拒绝
    bad_buf = io.BytesIO()
    with zipfile.ZipFile(bad_buf, "w") as zf:
        zf.writestr("../../evil.txt", "boom")
    res_bad = updater.apply_update_zip(bad_buf.getvalue(), filename="bad.zip")
    check(not res_bad.get("ok") and "不安全路径" in res_bad.get("message", ""), "拒绝包含 ../ 的恶意 Zip Slip 包")

    # SHA-256 校验失败拒绝
    ok_buf = io.BytesIO()
    with zipfile.ZipFile(ok_buf, "w") as zf:
        zf.writestr("VERSION.json", json.dumps({"version": "7.1.1"}))
        zf.writestr("web/patch_probe.txt", "hello-patch")
        zf.writestr("data/inquiries.db", "SHOULD_NOT_OVERWRITE")
        zf.writestr("config.json", '{"hacked": true}')
    patch_bytes = ok_buf.getvalue()
    res_sha = updater.apply_update_zip(patch_bytes, filename="patch.zip", expected_sha256="0" * 64)
    check(not res_sha.get("ok") and "SHA-256" in res_sha.get("message", ""), "SHA-256 不匹配时拒绝安装")

    # 隔离目录应用补丁 + 数据保护 + 自动备份
    with tempfile.TemporaryDirectory() as tmp:
        troot = Path(tmp)
        (troot / "data").mkdir(parents=True, exist_ok=True)
        (troot / "config.json").write_text('{"keep": true}', encoding="utf-8")
        db_file = troot / "data" / "inquiries.db"
        conn = sqlite3.connect(str(db_file))
        conn.execute("CREATE TABLE probe (id INTEGER PRIMARY KEY)")
        conn.execute("INSERT INTO probe VALUES (42)")
        conn.commit()
        conn.close()

        orig_base = core.BASE
        orig_db = core.DB_PATH
        try:
            core.BASE = troot
            core.DB_PATH = db_file
            res_ok = updater.apply_update_zip(
                patch_bytes,
                filename="UpdatePatch.zip",
                expected_sha256=updater.sha256_bytes(patch_bytes),
                source="offline_zip",
                target_root=troot,
                force_frozen=False,
            )
            check(res_ok.get("ok") is True, "有效离线补丁成功应用")
            check((troot / "web" / "patch_probe.txt").read_text(encoding="utf-8") == "hello-patch", "补丁文件成功写入 web/")
            check(json.loads((troot / "config.json").read_text(encoding="utf-8")).get("keep") is True, "保护跳过 config.json 未被覆盖")
            c2 = sqlite3.connect(str(db_file))
            val = c2.execute("SELECT id FROM probe").fetchone()[0]
            c2.close()
            check(val == 42, "保护跳过 data/inquiries.db 未被覆盖")
            bkp = res_ok.get("backup_path") or ""
            check(bool(bkp) and Path(bkp).exists(), "更新前自动生成 SQLite 备份文件")
            hist = json.loads((troot / "data" / "update_history.json").read_text(encoding="utf-8"))
            check(len(hist) == 1 and hist[0]["to_version"] == "7.1.1", "update_history.json 正确写入审计记录")
        finally:
            core.BASE = orig_base
            core.DB_PATH = orig_db


def test_standard_entry_flow() -> None:
    print("4. 登录页 → 主页 → 新手引导标准链路检查")
    v53 = (ROOT / "web" / "v53.js").read_text(encoding="utf-8")
    ws = (ROOT / "web" / "workspace.js").read_text(encoding="utf-8")
    lg = (ROOT / "web" / "login.js").read_text(encoding="utf-8")
    gd = (ROOT / "web" / "guide.js").read_text(encoding="utf-8")
    com = (ROOT / "web" / "commercial.js").read_text(encoding="utf-8")
    sh = (ROOT / "web" / "ui_shell.js").read_text(encoding="utf-8")

    check("cover('B')" not in v53.split("window.showCover")[-1], "v53.js 已禁用自动弹出旧版门面页")
    check("setTimeout(() => { if (!store.get('td_tour_done')" not in ws, "workspace.js 已移除旧版自动聚光灯弹窗")
    check("td_onboarding_pending" in lg and "/?welcome=1" in lg, "login.js 首次初始化后标记新手引导并跳转 /?welcome=1")
    check("gdDontAuto" in gd and "td_guide_completed" in gd and "isWelcome" in gd, "guide.js 接管首次自动新手引导并提供不再提示开关")
    check("data-com-sub=\"update\"" in com and "/api/system/update/upload" in com, "commercial.js 集成「版本与在线更新」页签")
    check("/api/system/version" in sh and "v7-ver-link" in sh, "ui_shell.js 侧栏底部挂载可点击版本与检查更新入口")


def test_public_channel_and_onedir_swap() -> None:
    print("5. 默认公开更新源回退、相对路径拼接与平台资产选择")
    import core
    import updater

    check(core.DEFAULT_UPDATE_MANIFEST_URL.endswith("/tradedesk-pro-releases/releases/latest/download/release-manifest.json"),
          "core.DEFAULT_UPDATE_MANIFEST_URL 指向无源码公开 Releases 仓库")
    check(core.DEFAULT_CONFIG["update"]["auto_check"] is True, "DEFAULT_CONFIG 默认启用启动静默检查更新")

    # 相对 URL 拼接（即使调用 apply_remote_update(None) 也基于 effective_manifest_url 拼接）
    fake_base = "https://github.com/AndrewTang1103/tradedesk-pro-releases/releases/latest/download/release-manifest.json"
    fake_manifest = json.dumps({
        "version": "9.9.9",
        "notes": ["模拟远端更新"],
        "assets": {
            "windows": {"filename": "TradeDesk-Pro-v9.9.9-Windows-x64.zip", "url": "TradeDesk-Pro-v9.9.9-Windows-x64.zip", "sha256": ""},
            "patch": {"filename": "TradeDesk-Pro-v9.9.9-UpdatePatch.zip", "url": "TradeDesk-Pro-v9.9.9-UpdatePatch.zip", "sha256": ""},
        },
    }).encode("utf-8")
    seen_urls = []

    def fake_get(url, timeout=20, max_bytes=0):
        seen_urls.append(url)
        if url.endswith("release-manifest.json"):
            return fake_manifest
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("VERSION.json", json.dumps({"version": "9.9.9"}))
            zf.writestr("web/ok.txt", "ok")
        return buf.getvalue()

    with mock.patch.object(core, "load_config", return_value={"update": {"manifest_url": fake_base}}), \
            mock.patch.object(core, "save_config"), \
            mock.patch.object(updater, "_http_get_bytes", side_effect=fake_get), \
            mock.patch.object(updater, "apply_update_zip", return_value={"ok": True, "mode": "mocked"}) as mock_apply:
        res_src = updater.apply_remote_update(None)
    check(res_src.get("ok") and len(seen_urls) == 2
          and seen_urls[1] == "https://github.com/AndrewTang1103/tradedesk-pro-releases/releases/latest/download/TradeDesk-Pro-v9.9.9-UpdatePatch.zip"
          and mock_apply.called and mock_apply.call_args.kwargs.get("source") == "remote:patch",
          "源码/默认模式下 apply_remote_update(None) 正确拼接相对 URL 并选择 patch")

    seen_urls.clear()
    with mock.patch.object(core, "load_config", return_value={"update": {"manifest_url": fake_base}}), \
            mock.patch.object(core, "save_config"), \
            mock.patch.object(sys, "frozen", True, create=True), \
            mock.patch.object(sys, "platform", "win32"), \
            mock.patch.object(updater, "_http_get_bytes", side_effect=fake_get), \
            mock.patch.object(updater, "apply_update_zip", return_value={"ok": True, "mode": "mocked"}) as mock_apply:
        updater.apply_remote_update(None)
    check(len(seen_urls) == 2
          and seen_urls[1].endswith("TradeDesk-Pro-v9.9.9-Windows-x64.zip")
          and mock_apply.call_args.kwargs.get("source") == "remote:windows",
          "冻结 Windows 模式下 apply_remote_update(None) 优先选择完整 windows 包")

    print("6. Windows --onedir 全量热替换暂存与保护校验")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("TradeDesk-v7.2.4/外贸工作台.exe", b"MZ-FAKE-EXE")
        zf.writestr("TradeDesk-v7.2.4/_internal/packing.py", "# new packing")
        zf.writestr("TradeDesk-v7.2.4/VERSION.json", json.dumps({"version": "7.2.4"}))
        zf.writestr("TradeDesk-v7.2.4/config.json", '{"should_skip": true}')
        zf.writestr("TradeDesk-v7.2.4/data/inquiries.db", b"EVIL-DB")
    with tempfile.TemporaryDirectory() as tmp:
        troot = Path(tmp)
        (troot / "data").mkdir(parents=True, exist_ok=True)
        db_file = troot / "data" / "inquiries.db"
        conn = sqlite3.connect(str(db_file))
        conn.execute("CREATE TABLE keep (v TEXT)")
        conn.execute("INSERT INTO keep VALUES ('ok')")
        conn.commit()
        conn.close()
        orig_base, orig_db = core.BASE, core.DB_PATH
        try:
            core.BASE = troot
            core.DB_PATH = db_file
            with mock.patch.object(sys, "platform", "win32"):
                res_swap = updater.apply_update_zip(
                    buf.getvalue(),
                    filename="TradeDesk-Pro-v7.2.4-Windows-x64.zip",
                    source="remote:windows",
                    target_root=troot,
                    force_frozen=True,
                    launch_swap=False,
                )
            stage_dir = Path(res_swap.get("stage_dir") or "")
            bat_text = Path(res_swap.get("swap_script") or "").read_text(encoding="utf-8")
            check(res_swap.get("ok") and res_swap.get("mode") == "frozen_onedir_swap",
                  "Windows 冻结完整包进入 frozen_onedir_swap 模式")
            check((stage_dir / "外贸工作台.exe").exists() and (stage_dir / "_internal" / "packing.py").exists(),
                  "暂存目录同时包含 外贸工作台.exe 与 _internal/packing.py")
            check(not (stage_dir / "config.json").exists() and not (stage_dir / "data" / "inquiries.db").exists(),
                  "暂存阶段严格跳过 config.json 与 data/inquiries.db")
            check("robocopy" in bat_text and "ping -n" in bat_text and "timeout /t" not in bat_text,
                  "apply_update.bat 使用 ping 等待并用 robocopy 镜像替换 _internal/")
        finally:
            core.BASE, core.DB_PATH = orig_base, orig_db

    print("7. tools/publish_release.py 纯 ASCII 资产与公开 manifest 生成")
    sys.path.insert(0, str(ROOT / "tools"))
    import publish_release  # noqa: E402
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        rdir = td / "releases"
        pdir = td / "public"
        rdir.mkdir(parents=True, exist_ok=True)
        (rdir / "外贸工作台-Pro-v7.2.4-Windows-x64.zip").write_bytes(b"win-zip-bytes")
        (rdir / "外贸工作台-Pro-v7.2.4-macOS-AppleSilicon.zip").write_bytes(b"mac-zip-bytes")
        (rdir / "外贸工作台-Pro-v7.2.4-UpdatePatch.zip").write_bytes(b"patch-zip-bytes")
        mp, mf = publish_release.prepare_public_assets(
            "AndrewTang1103/tradedesk-pro-releases", "v7.2.4",
            version="7.2.4", releases_dir=rdir, out_dir=pdir,
        )
        check(mp.exists() and mf["version"] == "7.2.4" and len(mf["assets"]) == 3,
              "publish_release 成功生成公开版 release-manifest.json（含 3 端资产）")
        check(all(a["filename"].isascii() and a["url"].startswith("https://github.com/AndrewTang1103/tradedesk-pro-releases/releases/download/v7.2.4/")
                  for a in mf["assets"].values()),
              "所有公开资产使用纯 ASCII 文件名与完整绝对公网 URL")
        check(mf["assets"]["windows"]["sha256"] == updater.sha256_bytes(b"win-zip-bytes"),
              "公开 manifest SHA-256 与实际文件完全一致")


def main() -> int:
    test_version_and_docs()
    test_semver_and_migrations()
    test_remote_check_and_offline_patch()
    test_standard_entry_flow()
    test_public_channel_and_onedir_swap()
    print(f"\n总计：通过 {PASS} 项，失败 {FAIL} 项")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
