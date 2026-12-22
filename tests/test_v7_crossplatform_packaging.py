# -*- coding: utf-8 -*-
"""外贸工作台 Pro v7.0.0 · 跨平台打包与独立单文件 EXE 端到端冒烟测试。"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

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


def test_runtime_paths_and_fallbacks() -> None:
    print("1. 跨平台路径与 RES_DIR 资产回退测试")
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ)
        env["CRM_DATA_DIR"] = tmp
        code = (
            "import json, core; "
            "print(json.dumps({'base': str(core.BASE), 'web': str(core.WEB_DIR), "
            "'res': str(core.RES_DIR), 'idx': (core.WEB_DIR / 'index.html').exists()}))"
        )
        out = subprocess.check_output([sys.executable, "-c", code], cwd=str(ROOT), env=env, text=True)
        info = json.loads(out.strip().splitlines()[-1])
        check(Path(info["base"]).resolve() == Path(tmp).resolve(), "CRM_DATA_DIR 生效且覆盖 core.BASE")
        check(info["idx"] is True, "WEB_DIR 通过 RES_DIR 回退定位到 index.html")

        import core
        import quotation
        import quote_xlsx

        orig_q_base = quotation.BASE
        orig_x_base = quote_xlsx.BASE
        empty_base = Path(tmp) / "empty_base"
        empty_base.mkdir(parents=True, exist_ok=True)
        try:
            quotation.BASE = empty_base
            quote_xlsx.BASE = empty_base
            rdir = quotation._renders_dir()
            mpdf = quotation._manual_pdf_path()
            logo_bytes = quote_xlsx._resolve_logo_bytes()
            check((rdir / "dw19.webp").exists(), "BASE 为空时 _renders_dir() 仍命中官图")
            check(mpdf.exists() and mpdf.name == "26DWBXT-1.pdf", "BASE 为空时 _manual_pdf_path() 仍命中 26DWBXT-1.pdf")
            check(logo_bytes.startswith(b"\x89PNG"), "BASE 为空时 _resolve_logo_bytes() 仍返回有效 PNG Logo")
        finally:
            quotation.BASE = orig_q_base
            quote_xlsx.BASE = orig_x_base

        # 模拟 macOS .app 路径解析：确保数据目录落在 Library/Application Support/TradeDeskCRM
        orig_plat = core.sys.platform
        orig_frozen = getattr(core.sys, "frozen", False)
        orig_env = os.environ.pop("CRM_DATA_DIR", None)
        orig_env2 = os.environ.pop("TRADEDESK_DATA_DIR", None)
        try:
            core.sys.platform = "darwin"
            core.sys.frozen = True
            # monkeypatch Path.mkdir 避免在 Windows 上真创建多余目录影响逻辑外只读检查
            base_mac, _, _ = core._runtime_paths()
            check(
                "Application Support" in str(base_mac) and base_mac.name == "TradeDeskCRM",
                f"macOS .app 数据目录指向 Application Support/TradeDeskCRM ({base_mac})",
            )
            # 清理测试在 Windows USERPROFILE 下顺带创建的 Library 临时空目录
            lib_dir = Path.home() / "Library"
            if lib_dir.exists() and orig_plat == "win32":
                shutil.rmtree(lib_dir, ignore_errors=True)
        finally:
            core.sys.platform = orig_plat
            core.sys.frozen = orig_frozen
            if orig_env is not None:
                os.environ["CRM_DATA_DIR"] = orig_env
            if orig_env2 is not None:
                os.environ["TRADEDESK_DATA_DIR"] = orig_env2


def test_release_archives() -> None:
    print("2. 双平台发行包结构、权限位与资产纯洁性校验")
    import hashlib
    rel_dir = ROOT / "dist" / "releases"
    version = str(json.loads((ROOT / "VERSION.json").read_text(encoding="utf-8"))["version"])
    win_zip = rel_dir / f"外贸工作台-Pro-v{version}-Windows-x64.zip"
    mac_zip = rel_dir / f"外贸工作台-Pro-v{version}-macOS-AppleSilicon.zip"
    patch_zip = rel_dir / f"外贸工作台-Pro-v{version}-UpdatePatch.zip"
    manifest_file = rel_dir / "release-manifest.json"
    check(win_zip.exists() and win_zip.stat().st_size > 20 * 1024 * 1024, f"Windows 发行包存在 ({win_zip.name})")
    check(mac_zip.exists() and mac_zip.stat().st_size > 5 * 1024 * 1024, f"MacBook M系列发行包存在 ({mac_zip.name})")
    check(patch_zip.exists() and patch_zip.stat().st_size > 1 * 1024 * 1024, f"离线更新补丁包存在 ({patch_zip.name})")
    check(manifest_file.exists(), "release-manifest.json 清单存在")
    if manifest_file.exists():
        mf = json.loads(manifest_file.read_text(encoding="utf-8"))
        check(mf.get("version") == version, f"release-manifest.json 版本号匹配 v{version}")
        for key, zp in (("windows", win_zip), ("macos", mac_zip), ("patch", patch_zip)):
            expected = ((mf.get("assets") or {}).get(key) or {}).get("sha256", "")
            actual = hashlib.sha256(zp.read_bytes()).hexdigest().lower() if zp.exists() else ""
            check(bool(expected) and expected == actual, f"manifest SHA-256 校验通过：{key}")

    with zipfile.ZipFile(win_zip, "r") as zf:
        check(zf.testzip() is None, "Windows zip 校验无损坏")
        names = zf.namelist()
        check(any(n.endswith("/外贸工作台.exe") for n in names), "Windows zip 含 外贸工作台.exe")
        check(any(n.endswith("/tradedesk_app.ico") for n in names), "Windows zip 含独立新图标 tradedesk_app.ico")
        check(any("/_internal/" in n for n in names), "Windows zip 含高速免解压运行库 _internal/")
        check(any(n.endswith("/一键安装到本机.bat") for n in names), "Windows zip 含 一键安装到本机.bat")
        check(not any("25DWBXT-1.pdf" in n for n in names), "Windows zip 已排除旧版 25DWBXT-1.pdf")
        cfg_entries = [n for n in names if n.endswith("/config.json")]
        cfg_ok = False
        if cfg_entries:
            cfg_txt = zf.read(cfg_entries[0]).decode("utf-8", errors="replace")
            cfg_obj = json.loads(cfg_txt)
            cfg_ok = (
                "MailMasterData" not in cfg_txt
                and "tangshizhang@" not in cfg_txt
                and bool((cfg_obj.get("auth") or {}).get("require_local_login"))
            )
        check(cfg_ok, "Windows zip 内 config.json 为干净商业配置且启用本机登录保护")

    with zipfile.ZipFile(mac_zip, "r") as zf:
        check(zf.testzip() is None, "macOS zip 校验无损坏")
        infos = zf.infolist()
        names = [i.filename for i in infos]
        for needle in (
            "双击安装-外贸工作台Pro.command",
            "打包成独立DMG分发版.command",
            "卸载-外贸工作台Pro.command",
            "app/build_mac.sh",
            "app/assets/26DWBXT-1.pdf",
            "app/assets/duowei_logo.png",
            "app/assets/app_icon_1024.png",
            "app/assets/renders/dw19.webp",
            "app/steel_estimate.py",
            "app/quote_xlsx.py",
            "app/updater.py",
            "app/VERSION.json",
            "app/default_config.json",
        ):
            check(any(n.endswith(needle) for n in names), f"macOS zip 含 {needle}")
        mac_cfg_entries = [n for n in names if n.endswith("app/default_config.json")]
        mac_cfg_ok = False
        if mac_cfg_entries:
            mcfg = json.loads(zf.read(mac_cfg_entries[0]).decode("utf-8"))
            mac_cfg_ok = bool((mcfg.get("auth") or {}).get("require_local_login"))
        check(mac_cfg_ok, "macOS zip 内 default_config.json 默认启用本机安全登录")
        check(not any("25DWBXT-1.pdf" in n or "__pycache__" in n or "/data/" in n or n.endswith(".exe") for n in names),
              "macOS zip 不含废弃 PDF / 缓存 / 本地数据 / exe")

        exec_bad = []
        crlf_bad = []
        for zi in infos:
            if zi.filename.endswith((".command", ".sh")):
                perm = (zi.external_attr >> 16) & 0o777
                if zi.create_system != 3 or (perm & 0o111) != 0o111:
                    exec_bad.append((zi.filename, zi.create_system, oct(perm)))
                if b"\r\n" in zf.read(zi.filename):
                    crlf_bad.append(zi.filename)
        check(not exec_bad, f"macOS 脚本具备 UNIX 0755 可执行权限 ({exec_bad or '全部正常'})")
        check(not crlf_bad, f"macOS 脚本全部采用 LF 换行 ({crlf_bad or '全部 LF'})")


def test_frozen_exe_smoke() -> None:
    print("3. 独立高速版 外贸工作台.exe (--onedir) 孤立目录冷启动测速与 HTTP 冒烟验证")
    version = str(json.loads((ROOT / "VERSION.json").read_text(encoding="utf-8"))["version"])
    rel_app = ROOT / "dist" / "releases" / f"外贸工作台-Pro-v{version}-Windows-x64"
    if not (rel_app / "外贸工作台.exe").exists():
        check(False, f"未找到 {rel_app / '外贸工作台.exe'}")
        return

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work_tmp, \
            tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as data_tmp:
        iso_dir = Path(work_tmp) / "app"
        shutil.copytree(
            rel_app,
            iso_dir,
            ignore=shutil.ignore_patterns("data", "logs", "*.log"),
        )
        iso_exe = iso_dir / "外贸工作台.exe"
        env = dict(os.environ)
        env["CRM_DATA_DIR"] = data_tmp
        port = 18799
        t_start = time.perf_counter()
        proc = subprocess.Popen(
            [str(iso_exe), "--no-ui", "--port", str(port)],
            cwd=str(iso_dir),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        base_url = f"http://127.0.0.1:{port}"
        try:
            ready = None
            health_ms = None
            cors_hdr = ""
            deadline = time.time() + 20.0
            while time.time() < deadline:
                if proc.poll() is not None:
                    break
                try:
                    with opener.open(f"{base_url}/api/health", timeout=1.0) as hr:
                        if hr.status == 200:
                            health_ms = (time.perf_counter() - t_start) * 1000.0
                            cors_hdr = hr.headers.get("Access-Control-Allow-Origin", "")
                            break
                except Exception:
                    time.sleep(0.05)
            check(health_ms is not None and health_ms < 4000.0,
                  f"免解压冷启动 /api/health 就绪耗时 {health_ms:.0f} ms (< 4000 ms)" if health_ms is not None else "冷启动 /api/health 超时")
            check(cors_hdr == "*", f"GET /api/health 包含 CORS 允许头 ({cors_hdr})")
            with opener.open(f"{base_url}/api/settings", timeout=2.0) as r:
                ready = json.loads(r.read().decode("utf-8"))
            expected_ver = version
            check(ready is not None and ready.get("_version") == expected_ver, f"独立 EXE 成功启动并响应 /api/settings (v{expected_ver})")
            with opener.open(f"{base_url}/api/health", timeout=3) as hr:
                hd = json.loads(hr.read().decode("utf-8"))
                check(hr.status == 200 and hd.get("ok") is True and hd.get("version") == expected_ver,
                      f"GET /api/health 免登录健康检查返回 200 (v{expected_ver})")
            if not ready:
                return

            with opener.open(f"{base_url}/", timeout=5) as r:
                html_txt = r.read().decode("utf-8", errors="replace")
                check(r.status == 200 and "外贸工作台" in html_txt, "GET / 返回完整工作台主页")

            from urllib.parse import urlencode
            login_req = urllib.request.Request(
                f"{base_url}/api/login-form",
                data=urlencode({"username": "admin", "password": "wrong"}).encode("utf-8"),
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                method="POST",
            )
            with opener.open(login_req, timeout=5) as r:
                login_html = r.read().decode("utf-8", errors="replace")
                check(
                    r.status == 200
                    and "企业安全登录" in login_html
                    and "首次企业初始化" in login_html
                    and "局域网安全验证" not in login_html
                    and "访问口令.txt" not in login_html,
                    "空库提交 POST /api/login-form 不回退旧版访问口令页，而是引导首次企业初始化",
                )

            with opener.open(f"{base_url}/api/quote/manual/catalog", timeout=5) as r:
                cat = json.loads(r.read().decode("utf-8"))
                check(r.status == 200 and cat.get("total_pages") == 100 and cat.get("available"),
                      "GET /api/quote/manual/catalog 命中内嵌 26DWBXT-1 (100页)")

            with opener.open(f"{base_url}/api/quote/manual/page?page=1", timeout=10) as r:
                png = r.read()
                check(r.status == 200 and png.startswith(b"\x89PNG"), "GET /api/quote/manual/page?page=1 矢量渲染 PNG 成功 (含 pdfium.dll)")

            with opener.open(f"{base_url}/api/quote/render?file=dw19.webp", timeout=5) as r:
                webp = r.read()
                check(r.status == 200 and webp[:4] == b"RIFF" and webp[8:12] == b"WEBP",
                      "GET /api/quote/render?file=dw19.webp 读取内嵌高清渲染成功")

            def post_json(path: str, payload: dict):
                req = urllib.request.Request(
                    base_url + path,
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with opener.open(req, timeout=10) as r:
                    return r.status, r.read()

            st_x, raw_x = post_json("/api/quote/export_formal.xlsx", {
                "quote_no": "QT-EXE-SMOKE",
                "customer_name": "DUOWEI Smoke Test",
                "currency": "USD",
                "fx_rate": 7.1,
                "items": [{
                    "profile_code": "DW-19",
                    "profile_name": "墙面板 DW-19",
                    "spec_summary": "0.5mm / 1000mm",
                    "coating_spec": "AZ100 · PVDF (25μm)",
                    "coating_surcharge_ton": 1350,
                    "qty_sqm": 500,
                    "unit_cost_cny": 60,
                    "unit_price_fx": 10.5,
                    "actual_margin": 0.19,
                    "weight_kg_m2": 4.5,
                    "total_weight_kg": 2250,
                    "subtotal_fx": 5250,
                }],
            })
            xlsx_ok = False
            if st_x == 200 and raw_x[:2] == b"PK":
                import io
                with zipfile.ZipFile(io.BytesIO(raw_x)) as xz:
                    xlsx_ok = "xl/media/image1.png" in xz.namelist()
            check(xlsx_ok, "POST /api/quote/export_formal.xlsx 生成含官方 Logo 与公式的有效 xlsx")

            st_p, raw_p = post_json("/api/packing/calculate", {
                "container_code": "40HQ",
                "items": [{
                    "profile_code": "PU-WALL-75",
                    "name": "75mm 聚氨酯侧封岩棉板",
                    "kind": "sandwich_wall",
                    "thickness_mm": 75,
                    "width_mm": 1000,
                    "length_m": 6.0,
                    "qty_sqm": 600,
                    "weight_kg_m2": 13.4,
                }],
            })
            pk = json.loads(raw_p.decode("utf-8"))
            c0 = (pk.get("containers") or [{}])[0]
            check(st_p == 200 and pk.get("ok") and isinstance(c0.get("placements"), list) and len(c0.get("placements")) > 0 and "cog" in c0,
                  "POST /api/packing/calculate 返回 3D 集装箱坐标与重心数据")

            st_s, raw_s = post_json("/api/quote/steel/calc", {
                "preset": "portal_heavy",
                "length_m": 60,
                "span_m": 24,
                "eave_h": 8,
            })
            sc = json.loads(raw_s.decode("utf-8"))
            check(st_s == 200 and sc.get("ok"), "POST /api/quote/steel/calc 返回钢结构概算结果")

            with opener.open(f"{base_url}/api/news/feed", timeout=5) as r:
                nf = json.loads(r.read().decode("utf-8"))
                cats = nf.get("categories") or {}
                meta = nf.get("meta") or {}
                check(
                    r.status == 200 and all(k in cats for k in ("podcast", "video", "x_hot")) and meta.get("daily_time") == "08:00",
                    "GET /api/news/feed 包含国外播客/热点视频/X热点频道与每日定时元数据",
                )

            with opener.open(f"{base_url}/api/news/schedule", timeout=5) as r:
                ns = json.loads(r.read().decode("utf-8"))
                check(r.status == 200 and ns.get("ok") and ns.get("daily_time") == "08:00",
                      "GET /api/news/schedule 返回每日 08:00 定时抓取配置")
        finally:
            try:
                req = urllib.request.Request(
                    f"{base_url}/api/shutdown",
                    data=b"",
                    headers={"X-TradeDesk-Launcher": "1"},
                    method="POST",
                )
                opener.open(req, timeout=2).read()
            except Exception:
                pass
            try:
                proc.wait(timeout=8)
            except Exception:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                else:
                    proc.kill()


def test_icon_standards() -> None:
    print("4. 标准桌面图标透明外角、多分辨率与 pywebview 原生壳校验")
    import webview
    import launcher
    splash = launcher._build_splash_html(8765, "7.2.1")
    check("fetch(" not in splash, "启动闪屏已移除跨域 JS fetch，改由 Python 直接 load_url")
    check(webview is not None, "pywebview 原生桌面窗口依赖已就绪")
    from PIL import Image
    for rel in ("logo.ico", "tradedesk_app.ico", "web/logo.png", "assets/app_icon_1024.png"):
        fp = ROOT / rel
        check(fp.exists(), f"图标文件存在 ({rel})")
        if not fp.exists():
            continue
        im = Image.open(fp)
        rgba = im.convert("RGBA")
        corners = [
            rgba.getpixel((0, 0))[3],
            rgba.getpixel((im.width - 1, 0))[3],
            rgba.getpixel((0, im.height - 1))[3],
            rgba.getpixel((im.width - 1, im.height - 1))[3],
        ]
        check(all(a == 0 for a in corners), f"{rel} 四角完全透明 (alpha={corners})")
        if rel == "logo.ico":
            sizes = set(im.info.get("sizes") or set())
            needed = {(16, 16), (32, 32), (48, 48), (256, 256)}
            check(needed.issubset(sizes), f"logo.ico 含多分辨率位图 ({sorted(sizes)})")


def main() -> int:
    test_runtime_paths_and_fallbacks()
    test_release_archives()
    test_frozen_exe_smoke()
    test_icon_standards()
    print(f"\n总计：通过 {PASS} 项，失败 {FAIL} 项")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
