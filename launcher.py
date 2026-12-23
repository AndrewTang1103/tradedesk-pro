# -*- coding: utf-8 -*-
"""InquiryCRM Windows 本地软件启动器（PyInstaller 打包入口）。

双击 exe 后的默认行为（v4.4）：
  1. 在本机后台启动服务，只监听 127.0.0.1，数据全部落在程序目录 data/ 下；
  2. **只显示本地控制面板**，不跳转任何浏览器；
  3. 点「打开系统界面」时，用 Edge/Chrome 的 --app 模式打开一个
     无地址栏、无标签栏的独立应用窗口（外观等同本地软件窗口）。

兼容开关：
  --browser  恢复旧行为（启动时用默认浏览器标签打开界面）
  --lan      局域网模式
  控制面板可勾选「启动时自动打开系统界面」，偏好保存在 %APPDATA%/InquiryCRM/。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import traceback
import urllib.request
import webbrowser
from pathlib import Path

import app  # noqa: F401  —— 让打包器静态收集全部后端模块
import commercial
import core
import notifier

FROZEN = bool(getattr(sys, "frozen", False))
BASE = core.BASE
RES = core.RES_DIR
LAN = "--lan" in sys.argv
BROWSER_MODE = "--browser" in sys.argv
NO_UI = "--no-ui" in sys.argv          # 只起服务，不开界面（服务器/自动化测试用）
BACKGROUND = any(a in sys.argv for a in ("--background", "--silent", "--minimized"))

if sys.platform == "win32":
    PREFS_PATH = Path(os.environ.get("APPDATA", str(BASE))) / "InquiryCRM" / "ui_prefs.json"
    _BROWSER_PROFILE_DIR = Path(os.environ.get("LOCALAPPDATA", str(BASE))) / "InquiryCRM" / "browser-profile"
elif sys.platform == "darwin":
    _APP_SUP = Path.home() / "Library" / "Application Support" / "TradeDeskCRM"
    PREFS_PATH = _APP_SUP / "ui_prefs.json"
    _BROWSER_PROFILE_DIR = _APP_SUP / "browser-profile"
else:
    _CFG_DIR = Path.home() / ".config" / "TradeDeskCRM"
    PREFS_PATH = _CFG_DIR / "ui_prefs.json"
    _BROWSER_PROFILE_DIR = _CFG_DIR / "browser-profile"


# --windowed 模式下 stdout/stderr 可能为 None，重定向到日志，避免 print 报错
class _SafeStream:
    def __init__(self, path: Path):
        self.path = path
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass

    def write(self, s):
        try:
            with open(self.path, "a", encoding="utf-8", errors="replace") as f:
                f.write(s)
        except Exception:
            pass

    def flush(self):
        pass

    def isatty(self):
        return False


_logfile = core.LOG_DIR / "launcher.log"
if sys.stdout is None or getattr(sys.stdout, "__class__", None).__name__ == "NullWriter":
    sys.stdout = _SafeStream(_logfile)
if sys.stderr is None:
    sys.stderr = _SafeStream(_logfile)


def _parse_port_arg() -> int | None:
    args = sys.argv[1:]
    for i, a in enumerate(args):
        if a.startswith("--port="):
            v = a.split("=", 1)[1].strip()
            if v.isdigit():
                return int(v)
        elif a == "--port" and i + 1 < len(args) and args[i + 1].isdigit():
            return int(args[i + 1])
        elif a.isdigit():
            return int(a)
    return None


def _port() -> int:
    cli_port = _parse_port_arg()
    if cli_port is not None:
        return cli_port
    for cfg_path in (BASE / "config.json", RES / "config.json"):
        try:
            if cfg_path.exists():
                cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
                return int(cfg.get("network", {}).get("port", 8765))
        except Exception:
            pass
    return 8765


def _open_folder(path: Path):
    try:
        path.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(path))
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:
        print("打开目录失败：%s" % e, file=sys.stderr)


PORT = _port()
URL = "http://127.0.0.1:%d/" % PORT


# 本机请求不走系统代理（代理软件没开时，连 127.0.0.1 也会失败）
_LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _api(path: str, timeout=1.2):
    try:
        with _LOCAL.open(URL + path.lstrip("/"), timeout=timeout) as r:
            return json.loads(r.read())
    except Exception:
        return None


def _running_info():
    """端口上已经有工作台在跑时，优先探测免登录本机健康接口 /api/health，兼容旧版 /api/settings。"""
    h = _api("/api/health", 0.6)
    if h and h.get("ok") and h.get("version"):
        return {"_version": h.get("version"), "_base": h.get("base", ""), "_port": h.get("port", PORT)}
    d = _api("/api/settings", 0.6)
    return d if (d and d.get("_version")) else None


def _same_program(d) -> bool:
    """正在运行的就是这一份程序（同一个文件夹、同一个版本）。"""
    try:
        from core import APP_VERSION
    except Exception:
        APP_VERSION = ""
    try:
        same_dir = Path(d.get("_base", "")).resolve() == BASE.resolve()
    except Exception:
        same_dir = False
    return same_dir and d.get("_version") == APP_VERSION


def _try_show_running_window() -> bool:
    """通知已运行的原生桌面客户端把主窗口唤起到前台。"""
    try:
        req = urllib.request.Request(
            URL + "api/window/show",
            data=b"",
            method="POST",
            headers={"X-TradeDesk-Launcher": "1"},
        )
        with _LOCAL.open(req, timeout=1.2) as r:
            d = json.loads(r.read())
            return bool(d and d.get("shown"))
    except Exception:
        return False


def _ask_old_to_quit(wait=6.0) -> bool:
    """请别的版本让出端口。旧版本（v5.7.1 及以前）不认这个请求，会返回 False。"""
    import time
    try:
        req = urllib.request.Request(URL + "api/shutdown", data=b"", method="POST",
                                     headers={"X-TradeDesk-Launcher": "1"})
        _LOCAL.open(req, timeout=1.5).read()
    except Exception:
        pass
    end = time.time() + wait
    while time.time() < end:
        if not _running_info():
            time.sleep(0.5)                 # 等端口真正释放
            return True
        time.sleep(0.3)
    return False


def _tell_old_running(d) -> bool:
    """旧版本关不掉时告诉用户怎么办。返回 True 表示用户仍想打开那个旧的。"""
    where = d.get("_base") or "另一个文件夹（旧版本没有报告位置）"
    msg = ("另一份外贸工作台正在运行，占着端口 %d，所以这一份（v%s）启动不了。\n\n"
           "正在运行的：v%s\n位置：%s\n这一份：%s\n\n"
           "请先关掉旧的：右键屏幕右下角托盘里的工作台图标，点「退出并停止服务」；"
           "找不到图标就在任务管理器里结束「外贸工作台.exe」或「InquiryCRM.exe」。"
           "然后再双击这一份。\n\n要不要先打开正在运行的那一份？") % (
        PORT, _own_version(), d.get("_version", "?"), where, BASE)
    try:
        import tkinter as tk
        from tkinter import messagebox
        r = tk.Tk(); r.withdraw()
        ok = messagebox.askyesno("外贸工作台", msg)
        r.destroy()
        return ok
    except Exception:
        print(msg, file=sys.stderr)
        return False


def _own_version() -> str:
    try:
        from core import APP_VERSION
        return APP_VERSION
    except Exception:
        return "?"


def _api_post(path: str, data: dict | None = None, timeout=2.0):
    try:
        raw = json.dumps(data or {}).encode("utf-8")
        req = urllib.request.Request(
            URL + path.lstrip("/"),
            data=raw,
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with _LOCAL.open(req, timeout=timeout) as r:
            return json.loads(r.read())
    except Exception:
        return None


def _resolve_running() -> bool:
    """处理「端口上已经有工作台」的情况。返回 True 表示已处理完、本进程该结束。"""
    d = _running_info()
    if not d:
        return False
    if _same_program(d):
        if not BACKGROUND:
            if not _try_show_running_window():
                open_ui()
        return True
    if _ask_old_to_quit():                   # 别的版本或别的文件夹：请它让位
        return False
    if not BACKGROUND and _tell_old_running(d):
        if not _try_show_running_window():
            open_ui()
    return True


def _prefs() -> dict:
    try:
        return json.loads(PREFS_PATH.read_text(encoding="utf-8")) or {}
    except Exception:
        return {}


def _set_prefs(**kw):
    try:
        p = _prefs()
        p.update(kw)
        PREFS_PATH.parent.mkdir(parents=True, exist_ok=True)
        PREFS_PATH.write_text(json.dumps(p), encoding="utf-8")
    except Exception:
        pass


def _auto_open_pref() -> bool:
    return bool(_prefs().get("auto_open", sys.platform == "darwin"))


def _save_pref(value: bool):
    _set_prefs(auto_open=bool(value))


def _browser_exe() -> Path | None:
    """寻找可用于应用窗口模式的 Edge / Chrome（兼容 Windows 与 macOS Apple Silicon / Intel）。"""
    if sys.platform == "darwin":
        cands = [
            Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
            Path("/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"),
            Path("/Applications/Chromium.app/Contents/MacOS/Chromium"),
        ]
    else:
        cands = [
            Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
            Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
            Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
            Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
            Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        ]
    for p in cands:
        try:
            if p.is_file():
                return p
        except Exception:
            pass
    return None


def open_ui():
    """打开界面：默认是独立应用窗口（无地址栏），--browser 时为浏览器标签。"""
    if BROWSER_MODE:
        try:
            webbrowser.open(URL)
        except Exception:
            pass
        return
    exe = _browser_exe()
    if exe:
        profile = _BROWSER_PROFILE_DIR
        try:
            profile.parent.mkdir(parents=True, exist_ok=True)
            args = [str(exe), "--app=" + URL, "--user-data-dir=" + str(profile),
                    "--no-first-run", "--no-default-browser-check"]
            if not _prefs().get("window_sized"):
                # 只有第一次指定窗口大小；之后不再指定，让窗口沿用你上次拖动、最大化后的样子
                args.insert(3, "--window-size=1440,900")
                _set_prefs(window_sized=True)
            subprocess.Popen(
                args,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                close_fds=True)
            return
        except Exception as e:
            print("应用窗口启动失败，回退默认浏览器：%s" % e)
    try:
        webbrowser.open(URL)
    except Exception:
        pass


# ---------------- 系统托盘（v5.2.3）----------------
# 用 pystray 在右下角通知区域放一个图标。没装 pystray 时，关闭控制台改为最小化到任务栏。
def _tray_image():
    """生成稳定的 64x64 RGBA 托盘图标；多帧 .ico 规范化为单帧避免 win32 图标句柄失败。"""
    try:
        from PIL import Image, ImageDraw
        resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS", Image.BICUBIC)
        for p in (RES / "tradedesk_app.ico", BASE / "tradedesk_app.ico", RES / "logo.ico", BASE / "logo.ico", RES / "web" / "logo.png", BASE / "web" / "logo.png"):
            if p.exists():
                with Image.open(str(p)) as im:
                    return im.convert("RGBA").resize((64, 64), resample)
        # 兜底绘制品牌蓝圆角图标，确保托盘永不因缺失图片文件而创建失败
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((4, 4, 60, 60), radius=14, fill=(8, 72, 168, 255))
        d.ellipse((18, 18, 46, 46), outline=(255, 255, 255, 235), width=4)
        return img
    except Exception:
        return None


def _confirm_quit_dialog() -> bool:
    """Windows 原生置顶退出确认框：返回 True 才允许彻底退出进程。"""
    if sys.platform != "win32":
        return True
    try:
        import ctypes
        MB_YESNO = 0x00000004
        MB_ICONQUESTION = 0x00000020
        MB_TOPMOST = 0x00040000
        IDYES = 6
        res = ctypes.windll.user32.MessageBoxW(
            0,
            "确定要彻底退出「外贸工作台 Pro」吗？\n\n退出后将停止本地服务、邮件同步与待办弹窗提醒。\n如只需暂时关闭界面，请点「否」保持右下角托盘后台运行。",
            "退出确认 · 外贸工作台 Pro",
            MB_YESNO | MB_ICONQUESTION | MB_TOPMOST,
        )
        return res == IDYES
    except Exception:
        return False


def _bring_window_front(title: str = "外贸工作台 Pro"):
    if sys.platform != "win32":
        return
    try:
        import ctypes
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, title)
        if hwnd:
            SW_RESTORE = 9
            user32.ShowWindow(hwnd, SW_RESTORE)
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
    except Exception:
        pass


def make_tray(on_open, on_show_panel, on_quit, on_sync=None, on_test_notify=None, second_label="显示控制台"):
    """返回 (icon, None)；做不出托盘时返回 (None, 原因)。"""
    if sys.platform == "darwin":
        return None, "macOS 使用程序坞与原生通知中心"
    try:
        import pystray
    except Exception as e:
        return None, "没有安装 pystray（%s）" % e
    img = _tray_image()
    if img is None:
        return None, "找不到图标文件或没有安装 Pillow"
    items = [pystray.MenuItem("打开外贸工作台 Pro", lambda *_: on_open(), default=True)]
    if on_show_panel:
        items.append(pystray.MenuItem(second_label, lambda *_: on_show_panel()))
    if on_sync:
        items.append(pystray.MenuItem("立即同步邮箱", lambda *_: on_sync()))
    if on_test_notify:
        items.append(pystray.MenuItem("发送测试提醒弹窗", lambda *_: on_test_notify()))
    items += [pystray.Menu.SEPARATOR, pystray.MenuItem("退出外贸工作台 Pro", lambda *_: on_quit())]
    try:
        ready = threading.Event()
        err_box = {"err": None}
        icon = pystray.Icon("tradedesk", img, "外贸工作台 Pro（后台运行与提醒中）", pystray.Menu(*items))

        def _setup(ic):
            try:
                ic.visible = True
            except Exception:
                pass
            ready.set()

        def _runner():
            try:
                icon.run(setup=_setup)
            except Exception as e:
                err_box["err"] = str(e)
                try:
                    with open(_logfile, "a", encoding="utf-8", errors="replace") as f:
                        f.write("tray.run 失败: %s\n" % traceback.format_exc())
                except Exception:
                    pass
                ready.set()

        threading.Thread(target=_runner, daemon=True, name="td-tray").start()
        ready.wait(timeout=2.5)
        if err_box["err"]:
            return None, "托盘运行失败（%s）" % err_box["err"]
        try:
            notifier.register_tray_notifier(lambda body, title: icon.notify(body, title))
        except Exception:
            pass
        return icon, None
    except Exception as e:
        return None, "托盘图标创建失败（%s）" % e


def _tray_sync_bg():
    threading.Thread(target=lambda: _api_post("/api/sync", {"kind": "all"}), daemon=True).start()


def _tray_test_bg():
    threading.Thread(target=lambda: _api_post("/api/notifications/test", {}), daemon=True).start()


def start_server():
    try:
        sys.argv = [sys.executable, str(PORT)] + (["--lan"] if LAN else [])
        # 由控制面板决定是否打开界面，服务本身不再自动弹浏览器
        app.main(open_browser=False)
    except Exception:
        msg = traceback.format_exc()
        print(msg)
        try:
            with open(_logfile, "a", encoding="utf-8", errors="replace") as f:
                f.write(msg)
        except Exception:
            pass


def run_headless(reason=""):
    """没有 tkinter 时的降级启动：起服务 + 直接开应用窗口。

    为什么需要：打包机的 Python 不一定带 tkinter（本次构建环境就没有），
    `--windowed` 下 ImportError 会让用户「双击后什么都没发生」。
    这时至少要让服务起来、界面能打开——控制面板只是便利，不是必需品。
    """
    import time
    print("tkinter 不可用（%s），改用「后台服务 + 应用窗口」模式" % (reason or "未安装"),
          file=sys.stderr)

    def _open_later():
        end = time.time() + 20.0
        while time.time() < end:
            if _api("/api/health", 0.3):
                break
            time.sleep(0.1)
        try:
            open_ui()
        except Exception as e:
            print("打开界面失败：%s" % e, file=sys.stderr)

    if not NO_UI:
        if not BACKGROUND:
            threading.Thread(target=_open_later, daemon=True).start()
        make_tray(open_ui, None, lambda: os._exit(0), on_sync=_tray_sync_bg, on_test_notify=_tray_test_bg)
    # 关键：服务跑在**主线程**。跑在子线程里时，一旦主线程结束（例如开窗口失败），
    # 守护线程会被一并带走，表现成「双击后什么都没发生」。
    print("正在启动本地服务…", file=sys.stderr)
    try:
        sys.argv = [sys.executable, str(PORT)] + (["--lan"] if LAN else [])
        app.main(open_browser=False)
    except BaseException:
        print(traceback.format_exc(), file=sys.stderr)
        raise
    print("服务已退出（这是异常情况，请查看上面的错误信息）", file=sys.stderr)


def panel_ui_ok() -> bool:
    try:
        import panel_ui
        return panel_ui.available() and os.environ.get("TD_PLAIN_PANEL") != "1"
    except Exception:
        return False


def _fancy_panel(root, tk, act):
    """v5.8 控制台：和网页界面同一套字体、圆角、投影和按钮动效。返回 (status, stats)。"""
    import panel_ui as P
    fam = P.load_private_fonts(P.font_dirs(RES, BASE))
    motion = P.motion_pref(_prefs())
    s = max(1.0, root.winfo_fpixels("1i") / 96.0)
    W = int(460 * s)
    root.title("外贸工作台 · 本地服务控制台")
    root.configure(bg=P.BG)
    root.resizable(False, False)
    try:
        ico = RES / "logo.ico"
        if not ico.exists():
            ico = BASE / "logo.ico"
        if sys.platform == "win32" and ico.exists():
            root.iconbitmap(str(ico))
        for png in (RES / "web" / "logo.png", BASE / "web" / "logo.png"):
            if png.exists():
                ph = tk.PhotoImage(file=str(png))
                root.iconphoto(True, ph)
                root._icon_ref = ph
                break
    except Exception:
        pass
    F = lambda size, weight="normal": (fam, size, weight)
    P.fade_in(root, motion=motion)

    wrap = tk.Frame(root, bg=P.BG, padx=int(14 * s), pady=int(16 * s))
    wrap.pack(fill="both", expand=True)

    # 头部：图标 + 名称 + 版本
    head = tk.Frame(wrap, bg=P.BG, padx=int(10 * s))
    head.pack(fill="x")
    logo_img = None
    try:
        from PIL import Image, ImageTk, ImageDraw
        for p in (RES / "web" / "logo.png", BASE / "web" / "logo.png"):
            if p.exists():
                im = Image.open(str(p)).convert("RGBA")
                n = int(44 * s)
                im = im.resize((n, n), Image.LANCZOS)
                m = Image.new("L", (n * 3, n * 3), 0)
                ImageDraw.Draw(m).rounded_rectangle((0, 0, n * 3 - 1, n * 3 - 1), radius=n * 3 // 4, fill=255)
                bgim = Image.new("RGBA", (n, n), (245, 245, 247, 255))
                bgim.paste(im, (0, 0), m.resize((n, n), Image.LANCZOS))
                logo_img = ImageTk.PhotoImage(bgim)
                break
    except Exception:
        logo_img = None
    if logo_img:
        lg = tk.Label(head, image=logo_img, bg=P.BG, bd=0)
        lg.image = logo_img
        lg.pack(side="left", padx=(0, int(12 * s)))
    t = tk.Frame(head, bg=P.BG)
    t.pack(side="left")
    tk.Label(t, text="外贸工作台", bg=P.BG, fg=P.INK, font=F(17, "bold")).pack(anchor="w")
    tk.Label(t, text="本地运行 · 数据存在本机 · v" + _own_version(), bg=P.BG, fg=P.MUTED,
             font=F(9)).pack(anchor="w")

    # 状态卡片
    card = P.Card(wrap, scale=s, radius=18, padding=14).pack(fill="x", pady=(int(10 * s), 0))
    b = card.body
    status = tk.Label(b, text="● 正在启动本地服务…", bg=P.CARD, fg=P.ORANGE, font=F(10, "bold"),
                      anchor="w", justify="left")
    status.pack(fill="x")
    tk.Frame(b, bg=P.LINE, height=1).pack(fill="x", pady=(int(10 * s), int(10 * s)))
    stats = tk.Label(b, text="读取数据中…", bg=P.CARD, fg=P.INK, font=F(10), anchor="w", justify="left")
    stats.pack(fill="x")

    # 主按钮
    P.PillButton(wrap, "打开外贸工作台", act["open"], kind="primary", width=(W / s) - 28 - 20,
                 height=44, scale=s, font=F(12, "bold"), motion=motion).pack(pady=(int(6 * s), 0))
    row = tk.Frame(wrap, bg=P.BG)
    row.pack(fill="x")
    bw = ((W / s) - 28 - 60) / 3          # 每个按钮左右各留 10 的投影空间
    for i, (txt, key, kind) in enumerate((("打开数据目录", "data", "secondary"),
                                           ("复制访问地址", "copy", "secondary"),
                                           ("退出并停止", "quit", "danger"))):
        P.PillButton(row, txt, act[key], kind=kind, width=bw, height=36, scale=s,
                     font=F(10, "bold"), motion=motion).grid(row=0, column=i)

    # 开关卡片
    card2 = P.Card(wrap, scale=s, radius=18, padding=12).pack(fill="x", pady=(int(4 * s), 0))
    r2 = tk.Frame(card2.body, bg=P.CARD)
    r2.pack(fill="x")
    lab = tk.Frame(r2, bg=P.CARD)
    lab.pack(side="left", fill="x", expand=True)
    tk.Label(lab, text="启动时自动打开工作台", bg=P.CARD, fg=P.INK, font=F(10, "bold")).pack(anchor="w")
    tk.Label(lab, text="双击程序后直接弹出工作台窗口", bg=P.CARD, fg=P.MUTED, font=F(9)).pack(anchor="w")
    P.Toggle(r2, _auto_open_pref(), act["auto"], scale=s, motion=motion).pack(side="right")

    tk.Frame(card2.body, bg=P.LINE, height=1).pack(fill="x", pady=(int(8 * s), int(8 * s)))
    r3 = tk.Frame(card2.body, bg=P.CARD)
    r3.pack(fill="x")
    lab2 = tk.Frame(r3, bg=P.CARD)
    lab2.pack(side="left", fill="x", expand=True)
    tk.Label(lab2, text="开机静默后台运行", bg=P.CARD, fg=P.INK, font=F(10, "bold")).pack(anchor="w")
    tk.Label(lab2, text="开机自动常驻托盘，持续提醒新邮件与待办", bg=P.CARD, fg=P.MUTED, font=F(9)).pack(anchor="w")
    P.Toggle(r3, commercial._autostart_status(), act.get("autostart", lambda *_: None), scale=s, motion=motion).pack(side="right")

    foot = tk.Frame(wrap, bg=P.BG, padx=int(10 * s))
    foot.pack(fill="x", pady=(int(10 * s), 0))
    tk.Label(foot, text="关闭窗口将缩至右下角托盘继续后台运行，新邮件与待办会自动弹窗提醒。数据存在本机（%s）。" % (BASE / "data"),
             bg=P.BG, fg=P.MUTED, font=F(8), wraplength=W - int(48 * s), justify="left").pack(anchor="w")
    link = tk.Label(foot, text="用默认浏览器打开", bg=P.BG, fg=P.BRAND, font=F(9), cursor="hand2")
    link.pack(anchor="w", pady=(int(6 * s), 0))
    link.bind("<Button-1>", lambda e: act["browser"]())

    root.update_idletasks()
    root.geometry("%dx%d" % (W, wrap.winfo_reqheight()))
    try:
        root.eval("tk::PlaceWindow %s center" % root.winfo_pathname(root.winfo_id()))
    except Exception:
        pass
    return status, stats


def _plain_panel(root, tk, ttk, act):
    """v5.7 及以前的普通控制台（没有 Pillow 时用）。返回 (status, stats)。"""
    root.title("外贸工作台 · 本地服务控制台")
    root.geometry("480x470")
    root.resizable(False, False)
    try:
        ico = RES / "logo.ico"
        if not ico.exists():
            ico = BASE / "logo.ico"
        if sys.platform == "win32" and ico.exists():
            root.iconbitmap(str(ico))
        for png in (RES / "web" / "logo.png", BASE / "web" / "logo.png"):
            if png.exists():
                ph = tk.PhotoImage(file=str(png))
                root.iconphoto(True, ph)
                root._icon_ref = ph
                break
    except Exception:
        pass
    try:
        root.eval("tk::PlaceWindow %s center" % root.winfo_pathname(root.winfo_id()))
    except Exception:
        pass

    head = tk.Frame(root, bg="#10222c", height=92)
    head.pack(fill="x")
    head.pack_propagate(False)
    logo_img = None
    try:
        for p in (RES / "web" / "logo.png", BASE / "web" / "logo.png"):
            if p.exists():
                logo_img = tk.PhotoImage(file=str(p)).subsample(4, 4)
                break
    except Exception:
        logo_img = None
    inner = tk.Frame(head, bg="#10222c")
    inner.place(relx=0.5, rely=0.5, anchor="center")
    if logo_img:
        lbl_logo = tk.Label(inner, image=logo_img, bg="#ffffff", bd=0)
        lbl_logo.image = logo_img
        lbl_logo.pack(side="left", padx=(0, 12))
    txt = tk.Frame(inner, bg="#10222c")
    txt.pack(side="left")
    tk.Label(txt, text="外贸工作台", fg="#ffffff", bg="#10222c",
             font=("Segoe UI", 17, "bold")).pack(anchor="w")
    tk.Label(txt, text="本地运行 · 数据存在本机  |  v" + _own_version(),
             fg="#c9dbff", bg="#10222c", font=("Microsoft YaHei", 9)).pack(anchor="w")

    body = tk.Frame(root, padx=22, pady=14)
    body.pack(fill="both", expand=True)

    tk.Label(body, text="服务状态", font=("Microsoft YaHei", 10, "bold")).pack(anchor="w")
    status = tk.Label(body, text="正在启动本地服务…", fg="#6b7689",
                      font=("Microsoft YaHei", 10), anchor="w", justify="left")
    status.pack(fill="x", pady=(4, 8))
    stat_box = tk.LabelFrame(body, text=" 当前数据 ", font=("Microsoft YaHei", 9))
    stat_box.pack(fill="x")
    stats = tk.Label(stat_box, text="读取中…", font=("Microsoft YaHei", 10),
                     justify="left", anchor="w", padx=10, pady=8)
    stats.pack(fill="x")

    ttk.Separator(body).pack(fill="x", pady=10)
    tk.Button(body, text="打开系统界面（独立窗口）", height=2, bg="#2f5fe0",
              fg="#ffffff", relief="flat", command=act["open"]).pack(fill="x", pady=2)
    row = tk.Frame(body)
    row.pack(fill="x", pady=(7, 0))
    tk.Button(row, text="打开数据目录", command=lambda: _open_folder(BASE / "data")).pack(side="left", expand=True, fill="x", padx=(0, 4))
    tk.Button(row, text="复制访问地址", command=act["copy"]).pack(
        side="left", expand=True, fill="x", padx=4)
    tk.Button(row, text="退出并停止", command=act["quit"]).pack(
        side="left", expand=True, fill="x", padx=(4, 0))
    tk.Button(body, text="用默认浏览器打开（兼容旧方式）",
              command=act["browser"]).pack(fill="x", pady=(6, 0))

    auto_var = tk.BooleanVar(value=_auto_open_pref())
    tk.Checkbutton(body, text="启动时自动打开系统界面（独立窗口）",
                   variable=auto_var,
                   command=lambda: act["auto"](auto_var.get())).pack(anchor="w", pady=(7, 0))
    bg_var = tk.BooleanVar(value=commercial._autostart_status())
    tk.Checkbutton(body, text="开机静默后台运行（自动常驻托盘，新邮件与待办弹窗提醒）",
                   variable=bg_var,
                   command=lambda: act.get("autostart", lambda *_: None)(bg_var.get())).pack(anchor="w", pady=(3, 0))
    tk.Label(body,
             text="本程序在本机运行，仅监听 127.0.0.1；邮件、客户与附件全部保存在本程序目录的 data\\ 下，不上传任何服务器。\n"
                  "点击上方按钮以独立窗口打开界面。关闭本控制台会缩到右下角托盘，服务继续运行；要停止请点「退出并停止」。",
             fg="#98a2b3", font=("Microsoft YaHei", 8), wraplength=430,
             justify="left").pack(anchor="w", pady=(9, 0))

    return status, stats

def _build_splash_html(port: int, version: str) -> str:
    """商业级原生桌面启动闪屏（零跨域 JS fetch，由 Python 后台探测 /api/health 就绪后直接 load_url）。"""
    import base64
    logo_uri = ""
    for p in (RES / "web" / "logo.png", BASE / "web" / "logo.png"):
        try:
            if p.exists():
                b64 = base64.b64encode(p.read_bytes()).decode("ascii")
                logo_uri = f"data:image/png;base64,{b64}"
                break
        except Exception:
            pass
    logo_tag = f'<img class="sp-logo" src="{logo_uri}" alt="TradeDesk Pro">' if logo_uri else ""
    _ = port
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>外贸工作台 Pro</title>
<style>
  *{{box-sizing:border-box;margin:0;padding:0}}
  html,body{{width:100%;height:100%;overflow:hidden;background:#081a38;color:#f4f7fc;
    font-family:"Microsoft YaHei UI","PingFang SC","Segoe UI",system-ui,sans-serif;
    display:flex;align-items:center;justify-content:center;user-select:none}}
  .sp-wrap{{display:flex;flex-direction:column;align-items:center;text-align:center;padding:40px 28px;max-width:440px}}
  .sp-logo{{width:92px;height:92px;margin-bottom:22px;display:block;filter:drop-shadow(0 14px 28px rgba(0,0,0,.42));
    animation:spFloat 2.4s ease-in-out infinite}}
  h1{{font-size:26px;font-weight:700;letter-spacing:-.02em;color:#ffffff;margin-bottom:8px}}
  .sp-sub{{font-size:13px;color:rgba(203,218,242,.82);letter-spacing:.02em;margin-bottom:28px}}
  .sp-bar{{width:210px;height:4px;border-radius:999px;background:rgba(255,255,255,.14);overflow:hidden;margin-bottom:14px}}
  .sp-bar i{{display:block;width:42%;height:100%;border-radius:999px;background:#38bdf8;
    animation:spSlide 1.25s cubic-bezier(.4,0,.2,1) infinite}}
  .sp-tip{{font-size:12px;color:rgba(165,188,224,.78);min-height:18px}}
  @keyframes spSlide{{0%{{transform:translateX(-110%)}}100%{{transform:translateX(260%)}}}}
  @keyframes spFloat{{0%,100%{{transform:translateY(0)}}50%{{transform:translateY(-4px)}}}}
</style>
</head>
<body>
  <div class="sp-wrap">
    {logo_tag}
    <h1>外贸工作台 Pro</h1>
    <div class="sp-sub">v{version} · 本地私有商业工作台</div>
    <div class="sp-bar"><i></i></div>
    <div class="sp-tip" id="spTip">正在启动工作台…</div>
  </div>
</body>
</html>"""


def _webview_storage_dir() -> Path:
    if sys.platform == "win32" and FROZEN:
        d = Path(os.environ.get("LOCALAPPDATA", str(BASE))) / "TradeDeskCRM" / "webview_data"
    else:
        d = BASE / "data" / "webview"
    try:
        d.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    return d


def run_desktop_app():
    """真正原生桌面应用模式（Windows Edge WebView2 / macOS WKWebView，无浏览器外壳与调试控制台）。"""
    try:
        import webview
    except Exception as e:
        print("pywebview 不可用（%s），回退到后台服务 + 独立窗口模式" % e, file=sys.stderr)
        return run_headless("pywebview 不可用: %s" % e)

    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Duowei.TradeDeskPro.CRM")
        except Exception:
            pass

    threading.Thread(target=start_server, daemon=True).start()

    try:
        webview.settings["ALLOW_DOWNLOADS"] = True
    except Exception:
        pass

    wv_storage = _webview_storage_dir()
    state = {"quitting": False, "confirming": False, "tray": None, "told": False, "win": None}

    splash_html = _build_splash_html(PORT, _own_version())
    win = webview.create_window(
        "外贸工作台 Pro",
        html=splash_html,
        width=1400,
        height=880,
        min_size=(1040, 680),
        background_color="#081a38",
        hidden=BACKGROUND,
    )
    state["win"] = win

    def show_main_window():
        w = state.get("win")
        if w is None:
            return
        try:
            w.show()
            w.restore()
            _bring_window_front("外贸工作台 Pro")
        except Exception:
            pass

    def quit_all(confirm: bool = True):
        if state.get("quitting"):
            return
        if confirm:
            if state.get("confirming"):
                return
            state["confirming"] = True
            try:
                ok = _confirm_quit_dialog()
            finally:
                state["confirming"] = False
            if not ok:
                return
        state["quitting"] = True
        try:
            if state["tray"]:
                state["tray"].stop()
        except Exception:
            pass
        try:
            if state["win"] is not None:
                state["win"].destroy()
        except Exception:
            pass
        os._exit(0)

    def _ensure_tray():
        if state["tray"] is not None or sys.platform == "darwin":
            return state["tray"]
        ic, why = make_tray(
            show_main_window,
            lambda: _open_folder(BASE / "data"),
            lambda: threading.Thread(target=lambda: quit_all(confirm=True), daemon=True).start(),
            on_sync=_tray_sync_bg,
            on_test_notify=_tray_test_bg,
            second_label="打开数据目录",
        )
        state["tray"] = ic
        if why:
            print("托盘不可用：%s" % why, file=sys.stderr)
        return ic

    def _hide_to_tray():
        if state["quitting"]:
            return
        w = state.get("win")
        if w is None:
            return
        try:
            w.hide()
        except Exception:
            try:
                w.minimize()
            except Exception:
                pass
        if state["tray"] is not None and not state["told"]:
            state["told"] = True
            try:
                state["tray"].notify(
                    "外贸工作台 Pro 已最小化到右下角托盘继续后台运行；右键托盘图标可打开或退出。",
                    "后台守护中",
                )
            except Exception:
                pass

    def _on_closing():
        if state["quitting"]:
            return True
        if sys.platform != "darwin":
            _ensure_tray()
        # 延迟 20ms 在 FormClosing 返回 False（取消关闭）之后再安全隐藏窗口，避免 WinForms 竞态
        threading.Timer(0.02, _hide_to_tray).start()
        return False

    def _mark_desktop_mode():
        try:
            win.evaluate_js(
                "window.__TD_DESKTOP__=true;document.documentElement.classList.add('td-desktop-app');"
                "if(typeof window.tdApplyDesktopChrome==='function')window.tdApplyDesktopChrome();"
            )
        except Exception:
            pass

    try:
        win.events.closing += _on_closing
        win.events.loaded += _mark_desktop_mode
    except Exception:
        pass

    app.register_window_show(show_main_window)

    _ensure_tray()

    def _wait_and_navigate():
        import time
        end = time.time() + 30.0
        while time.time() < end and not state["quitting"]:
            d = _api("/api/health", 0.35)
            if d and d.get("ok"):
                try:
                    win.load_url(URL)
                except Exception:
                    pass
                return
            time.sleep(0.05)
        try:
            win.evaluate_js("var el=document.getElementById('spTip');if(el)el.textContent='启动超时，请查看 data/logs/launcher.log';")
        except Exception:
            pass

    gui_backend = "edgechromium" if sys.platform == "win32" else None
    ico_arg = None
    for cand in (RES / "tradedesk_app.ico", BASE / "tradedesk_app.ico", RES / "logo.ico", BASE / "logo.ico"):
        if cand.exists():
            ico_arg = str(cand)
            break
    try:
        start_kw = {
            "func": _wait_and_navigate,
            "gui": gui_backend,
            "private_mode": False,
            "storage_path": str(wv_storage),
        }
        if ico_arg and sys.platform != "darwin":
            start_kw["icon"] = ico_arg
        webview.start(**start_kw)
    except TypeError:
        webview.start(func=_wait_and_navigate, gui=gui_backend, private_mode=False, storage_path=str(wv_storage))
    except Exception as e:
        print("原生窗口启动失败（%s），回退到后台服务 + 独立窗口模式" % e, file=sys.stderr)
        try:
            with open(_logfile, "a", encoding="utf-8", errors="replace") as f:
                f.write("webview.start 失败:\n" + traceback.format_exc() + "\n")
        except Exception:
            pass
        return run_headless("webview.start 失败: %s" % e)


def run():
    # 已有实例在跑：优先唤醒原生主窗口；旧版本或别的文件夹的，先请它退出
    if _resolve_running():
        return

    # 显式指定 --console 时保留旧版控制台窗口用于排查
    if "--console" not in sys.argv:
        if NO_UI or BROWSER_MODE:
            return run_headless("CLI 模式")
        return run_desktop_app()

    use_fancy = panel_ui_ok()
    try:
        import tkinter as tk
        from tkinter import ttk
        if use_fancy:
            import panel_ui
            panel_ui.dpi_aware()                # 必须在创建 Tk 之前
        root = tk.Tk()
    except Exception as _e:                  # 打包环境或 macOS 缺 Tk 时优雅回退到无窗服务模式
        return run_headless(str(_e))

    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Duowei.TradeDeskPro.CRM")
        except Exception:
            pass

    threading.Thread(target=start_server, daemon=True).start()
    status_ref = {"lbl": None}

    def _toggle_autostart(val: bool):
        r = commercial.toggle_autostart(bool(val))
        lbl = status_ref.get("lbl")
        if lbl is not None:
            try:
                lbl.configure(
                    text=r.get("message") or ("已开启开机后台运行" if val else "已关闭开机后台运行"),
                    fg="#159a6b" if r.get("ok") else "#d84b4b",
                )
            except Exception:
                pass

    act = {
        "open": open_ui,
        "data": lambda: _open_folder(BASE / "data"),
        "copy": lambda: _copy(root),
        "quit": lambda: quit_all(),
        "browser": lambda: webbrowser.open(URL),
        "auto": _save_pref,
        "autostart": _toggle_autostart,
    }
    status = stats = None
    if use_fancy:
        try:
            status, stats = _fancy_panel(root, tk, act)
        except Exception:
            print("新版控制台画不出来，改用普通样式：\n" + traceback.format_exc(), file=sys.stderr)
            for w in root.winfo_children():
                w.destroy()
            status = None
    if status is None:
        status, stats = _plain_panel(root, tk, ttk, act)
    status_ref["lbl"] = status

    def _copy(r):
        s = _api("/api/settings", 1.0) or {}
        addr = s.get("_lan_url") if LAN else URL
        r.clipboard_clear()
        r.clipboard_append(addr or URL)
        status.configure(text="访问地址已复制：" + (addr or URL), fg="#159a6b")

    state = {"tries": 0}

    def poll():
        d = _api("/api/stats", 1.0)
        if d:
            status.configure(text="● 服务运行中   " + URL +
                             ("（局域网模式，其他设备需访问口令）" if LAN else ""),
                             fg="#1a7f4b")
            stats.configure(text=("询盘 %s 封   ·   客户 %s 家   ·   未完成待办 %s 条\n"
                                  "项目 %s 个   ·   知识节点 %s 个   ·   附件 %s 个") %
                            (d.get("total", 0), d.get("customers", 0),
                             d.get("todo_open", 0), d.get("projects", 0),
                             d.get("nodes", 0), d.get("attachments", 0)))
        else:
            state["tries"] += 1
            if state["tries"] < 30:
                status.configure(text="正在启动本地服务…（%d）" % state["tries"],
                                 fg="#e2762c")
            else:
                status.configure(text="服务未就绪，请查看 data\\logs\\launcher.log",
                                 fg="#d84b4b")
        root.after(2500, poll)

    # ---- 关闭控制台 = 缩到托盘，服务继续运行 ----
    tray = {"icon": None, "told": False}

    def quit_all():
        try:
            if tray["icon"]:
                tray["icon"].stop()
        except Exception:
            pass
        root.after(0, root.destroy)

    def show_panel():
        root.after(0, lambda: (root.deiconify(), root.lift(), root.focus_force()))

    icon, why = make_tray(
        lambda: root.after(0, open_ui),
        show_panel,
        quit_all,
        on_sync=_tray_sync_bg,
        on_test_notify=_tray_test_bg,
    )
    tray["icon"] = icon

    def on_close():
        if tray["icon"]:
            root.withdraw()
            if not tray["told"]:
                tray["told"] = True
                try:
                    tray["icon"].notify("外贸工作台还在后台运行，新邮件与待办将弹窗提醒。右键托盘图标可打开或退出。", "已缩到托盘")
                except Exception:
                    pass
            return
        from tkinter import messagebox
        if messagebox.askyesno("外贸工作台", "关闭控制台会停止服务，已打开的工作台窗口也将无法使用。\n\n"
                               "选「是」退出；选「否」最小化到任务栏，服务继续运行。"):
            quit_all()
        else:
            root.iconify()

    root.protocol("WM_DELETE_WINDOW", on_close)
    if why:
        print("托盘不可用：%s" % why, file=sys.stderr)

    root.after(600, poll)
    if BACKGROUND:
        if tray["icon"]:
            root.withdraw()
        else:
            root.iconify()
    elif not NO_UI and (BROWSER_MODE or _auto_open_pref()):
        root.after(1000, open_ui)
    root.mainloop()


if __name__ == "__main__":
    run()
