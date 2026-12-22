# -*- coding: utf-8 -*-
"""v5.8 外观随程序打包：字体、动效开关、exe 控制台（圆角、投影、按钮动效）。"""
import os, re, subprocess, sys, time, urllib.request
from pathlib import Path
BASE = Path(__file__).resolve().parent.parent
PASS, FAIL = [], []
def check(name, ok, extra=None):
    (PASS if ok else FAIL).append(name)
    print(("  [OK]   " if ok else "  [FAIL] ") + name + ("" if ok else "  -> " + repr(extra)))

web = BASE / "web"
fonts = sorted(p.name for p in (web / "fonts").glob("*.otf"))
check("字体文件齐全（思源黑体 3 个字重 + Inter 4 个字重）",
      fonts == ['Inter-Bold.otf', 'Inter-Medium.otf', 'Inter-Regular.otf', 'Inter-SemiBold.otf',
                'NotoSansSC-Bold.otf', 'NotoSansSC-Medium.otf', 'NotoSansSC-Regular.otf'], fonts)
check("附带字体授权", (web / "fonts" / "字体授权-OFL.txt").exists())
css = (web / "fonts" / "fonts.css").read_text(encoding="utf-8")
for f in fonts:
    check("fonts.css 引用 " + f, f in css)
idx = (web / "index.html").read_text(encoding="utf-8")
check("首页先加载字体样式", idx.find("fonts/fonts.css") < idx.find("style.css"))
for name in ("apple.css", "polish.css"):
    s = (web / name).read_text(encoding="utf-8")
    check(name + " 的界面字体以打包字体打头", re.search(r'--ui:"TD Inter","TD Sans SC"', s) is not None)

# 常用字都在子集里
try:
    from fontTools.ttLib import TTFont
    cmap = TTFont(str(web / "fonts" / "NotoSansSC-Regular.otf")).getBestCmap()
    sample = "外贸工作台询盘客户合同收款沙特阿拉伯奥贝坎玻璃钢结构报价单提单发票装箱单信用证"
    miss = [c for c in sample if ord(c) not in cmap]
    check("常用业务字都在字体子集里", not miss, miss)
    used = set()
    for f in list(web.glob("*.js")) + [web / "index.html"]:
        used |= {c for c in f.read_text(encoding="utf-8") if 0x4E00 <= ord(c) <= 0x9FFF}
    miss = sorted(c for c in used if ord(c) not in cmap)
    check("界面上出现的每个汉字都在字体里", not miss, "".join(miss[:30]))
except ImportError:
    print("  （没装 fontTools，跳过字形检查）")

# 动效：不再跟着系统设置走，由工作台自己的开关决定
allcss = "".join((web / n).read_text(encoding="utf-8") for n in ("style.css", "polish.css", "apple.css", "dark.css"))
check("样式里不再用 prefers-reduced-motion 媒体查询", "@media (prefers-reduced-motion" not in allcss and "@media(prefers-reduced-motion" not in allcss)
check("减少动效改成 data-motion 开关", 'html[data-motion="reduce"]' in allcss)
theme = (web / "theme.js").read_text(encoding="utf-8")
check("默认打开动效，可选跟随系统", "td_motion" in theme and "'on'" in theme and "system" in theme)
check("设置页有「界面动效」选项", 'id="sMotion"' in idx and "跟随 Windows" in idx)

# 字体能被正确送出（类型、缓存）
port = "8793"
srv = subprocess.Popen([sys.executable, str(BASE / "app.py"), "--port", port], cwd=str(BASE),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(40):
        try:
            urllib.request.urlopen("http://127.0.0.1:%s/api/settings" % port, timeout=0.5); break
        except Exception:
            time.sleep(0.25)
    r = urllib.request.urlopen("http://127.0.0.1:%s/static/fonts/NotoSansSC-Regular.otf" % port, timeout=5)
    check("字体按 font/otf 送出", r.headers.get("Content-Type") == "font/otf", r.headers.get("Content-Type"))
    check("字体允许缓存", "max-age" in (r.headers.get("Cache-Control") or ""), r.headers.get("Cache-Control"))
    check("字体完整送出", len(r.read()) > 1_000_000)
    r = urllib.request.urlopen("http://127.0.0.1:%s/static/app.js" % port, timeout=5)
    check("脚本仍然不缓存（升级后立刻生效）", r.headers.get("Cache-Control") == "no-store")
finally:
    srv.terminate()

# exe 控制台：用假的 tkinter 把新旧两种界面都走一遍
code = r'''
import sys; sys.argv=["x"]
import tkinter, tkinter.ttk as ttk, panel_ui
class T:
    @staticmethod
    def PhotoImage(img): return img
panel_ui.ImageTk = T
import launcher
assert launcher.panel_ui_ok()
act = {k: (lambda *a: None) for k in ("open", "data", "copy", "quit", "browser", "auto")}
launcher._fancy_panel(tkinter.Tk(), tkinter, act)
launcher._plain_panel(tkinter.Tk(), tkinter, ttk, act)
b = panel_ui.PillButton(tkinter.Frame(), "x", lambda: None, scale=1.5, font=("x", 10))
assert len(b.frames) == 6 and b.pressed is not None
b._go(5); assert b.level == 1 and b.target == 5
b._press(); assert b._down; b._release(False); assert not b._down
t = panel_ui.Toggle(tkinter.Frame(), False, lambda v: None, scale=1.5); t.flip(); assert t.value and t.pos == 1
c = panel_ui.Card(tkinter.Frame(), scale=1.5).pack(fill="x"); c._redraw(); assert c._size
print("PANEL_OK")
'''
env = dict(os.environ, PYTHONPATH=str(BASE / "tests" / "_stub_tk") + os.pathsep + str(BASE))
out = subprocess.run([sys.executable, "-c", code], cwd=str(BASE), env=env, capture_output=True, text=True)
check("控制台新界面和退路界面都能建出来", "PANEL_OK" in out.stdout, (out.stdout + out.stderr)[-600:])

# 按钮图片：圆角处是背景色、正中是按钮色、下方有投影
sys.path.insert(0, str(BASE))
import panel_ui as P
im = P.shape(120, 36, 18, "#2b8cf0", "#0071e3", bg="#f5f5f7", shadow=(0, 113, 227, 150), sh_y=3, sh_blur=5, pad=10)
check("圆角：左上角是背景色", im.getpixel((10, 10)) == (245, 245, 247), im.getpixel((10, 10)))
mid = im.getpixel((70, 28))
check("按钮正中是蓝色", mid[2] > 200 and mid[0] < 80, mid)
below = im.getpixel((70, 10 + 36 + 4))
check("按钮下方有投影", below != (245, 245, 247) and below[2] >= below[0], below)
pr = P.shape(120, 36, 18, "#2b8cf0", "#0071e3", bg="#f5f5f7", shadow=(0, 113, 227, 150), sh_y=3, sh_blur=5, pad=10, pressed=True)
check("按下时没有外投影（像按进去）", pr.getpixel((70, 10 + 36 + 4)) == (245, 245, 247), pr.getpixel((70, 50)))

print("通过 %d 项，失败 %d 项" % (len(PASS), len(FAIL)))
sys.exit(1 if FAIL else 0)
