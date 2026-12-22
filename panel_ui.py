# -*- coding: utf-8 -*-
"""exe 控制台的界面零件（v5.8）：圆角、投影、按压和悬停动效、随程序打包的字体。

tkinter 自己画不出抗锯齿的圆角和柔和投影，这里用 Pillow 先把按钮、卡片、开关画成图片，
再放进 Canvas；悬停时在两张图之间逐帧过渡，按下时换成内凹的样子并下沉 1 像素。
样式跟网页界面的 --sk-* 令牌一致（apple.css 的「轻拟物」按钮）。

没有 Pillow 时 available() 返回 False，启动器退回原来的普通按钮，程序照常能用。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFilter
    _PIL = True
except Exception:                                  # 打包机没装 Pillow
    _PIL = False
try:
    from PIL import ImageTk                        # 需要 tkinter
except Exception:
    ImageTk = None

BG = "#f5f5f7"
CARD = "#ffffff"
INK = "#1d1d1f"
MUTED = "#6e6e73"
LINE = "#e8e8ed"
BRAND = "#0071e3"
GREEN = "#1a7f4b"
ORANGE = "#b3470d"
RED = "#c4271b"

FAMILY = "Noto Sans CJK SC"                       # 随程序打包的思源黑体（子集）
FALLBACK = "Microsoft YaHei UI"
SS = 3                                             # 超采样倍数，边缘抗锯齿

# 按钮配色：(上渐变, 下渐变, 悬停上, 悬停下, 文字色, 边框, 底部描边, 投影色)
KINDS = {
    "primary": ("#2b8cf0", "#0071e3", "#3d98f4", "#0a79ea", "#ffffff", None, "#0058b0", (0, 113, 227, 150)),
    "secondary": ("#ffffff", "#f0f0f3", "#ffffff", "#f6f6f8", INK, "#dcdce1", None, (0, 0, 0, 46)),
    "danger": ("#ffffff", "#f0f0f3", "#fff7f6", "#fbecea", RED, "#e7c9c5", None, (0, 0, 0, 46)),
}


def available() -> bool:
    return _PIL and ImageTk is not None


# ---------------------------------------------------------------- 字体
def load_private_fonts(dirs) -> str:
    """把 web/fonts 里的字体只给本进程注册（不装进系统），返回可用的字体名。"""
    if sys.platform != "win32":
        return FAMILY
    try:
        import ctypes
        FR_PRIVATE = 0x10
        n = 0
        for d in dirs:
            d = Path(d)
            if not d.is_dir():
                continue
            for f in sorted(d.glob("*.otf")) + sorted(d.glob("*.ttf")):
                n += ctypes.windll.gdi32.AddFontResourceExW(str(f), FR_PRIVATE, 0) > 0
            if n:
                break
        return FAMILY if n else FALLBACK
    except Exception:
        return FALLBACK


def dpi_aware():
    """让 Windows 按真实分辨率画窗口，高分屏上不发虚。要在创建 Tk 之前调用。"""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


# ---------------------------------------------------------------- 画图
def _hex(c, a=255):
    c = c.lstrip("#")
    return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), a)


def _vgrad(w, h, top, bottom):
    t, b = _hex(top), _hex(bottom)
    col = Image.new("RGBA", (1, h))
    for y in range(h):
        k = y / max(1, h - 1)
        col.putpixel((0, y), tuple(int(t[i] + (b[i] - t[i]) * k) for i in range(4)))
    return col.resize((w, h))


def _mask(w, h, r):
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, w - 1, h - 1), radius=r, fill=255)
    return m


def shape(w, h, r, top, bottom, *, bg, border=None, under=None, shadow=None,
          sh_y=4, sh_blur=8, inset_hl=True, pressed=False, pad=None):
    """一块带投影的圆角面（按钮或卡片）。返回 RGB 图片，尺寸含投影留白 pad。"""
    pad = pad if pad is not None else sh_blur * 2
    W, H = (w + pad * 2) * SS, (h + pad * 2) * SS
    img = Image.new("RGBA", (W, H), _hex(bg))
    x0, y0 = pad * SS, pad * SS
    iw, ih, ir = w * SS, h * SS, r * SS
    if shadow and not pressed:
        sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(sh).rounded_rectangle((x0, y0 + sh_y * SS, x0 + iw, y0 + ih + sh_y * SS - SS),
                                             radius=ir, fill=shadow)
        sh = sh.filter(ImageFilter.GaussianBlur(sh_blur * SS / 2))
        img = Image.alpha_composite(img, sh)
    d = ImageDraw.Draw(img)
    if under and not pressed:                    # 底边一道深色，像按钮的厚度
        d.rounded_rectangle((x0, y0 + SS, x0 + iw - 1, y0 + ih - 1 + SS), radius=ir, fill=_hex(under))
    if border:
        d.rounded_rectangle((x0 - SS, y0 - SS, x0 + iw, y0 + ih), radius=ir + SS, fill=_hex(border))
    face = _vgrad(iw, ih, bottom if pressed else top, top if pressed else bottom)
    img.paste(face, (x0, y0), _mask(iw, ih, ir))
    if inset_hl and not pressed:                 # 顶部一道高光
        hl = Image.new("RGBA", (iw, ih), (0, 0, 0, 0))
        ImageDraw.Draw(hl).rounded_rectangle((0, 0, iw - 1, ih - 1), radius=ir, outline=(255, 255, 255, 90), width=SS)
        cut = Image.new("L", (iw, ih), 0)
        ImageDraw.Draw(cut).rectangle((0, 0, iw, ih // 2), fill=255)
        hl.putalpha(Image.composite(hl.getchannel("A"), Image.new("L", (iw, ih), 0), cut))
        img.alpha_composite(hl, (x0, y0))
    if pressed:                                  # 按下：顶部内阴影
        ins = Image.new("RGBA", (iw, ih), (0, 0, 0, 0))
        ImageDraw.Draw(ins).rounded_rectangle((0, -ih // 3, iw - 1, ih // 4), radius=ir, fill=(0, 0, 0, 55))
        ins = ins.filter(ImageFilter.GaussianBlur(3 * SS))
        m = _mask(iw, ih, ir)
        img.paste(Image.alpha_composite(img.crop((x0, y0, x0 + iw, y0 + ih)), ins), (x0, y0), m)
    img = img.convert("RGB")
    return img.resize((w + pad * 2, h + pad * 2), Image.LANCZOS)


# ---------------------------------------------------------------- 零件
class PillButton:
    """轻拟物药丸按钮：悬停渐变过渡、按下内凹下沉、键盘可用（Tab 聚焦、空格/回车触发）。"""

    FRAMES = 6

    def __init__(self, parent, text, command, *, kind="secondary", width=120, height=36,
                 scale=1.0, bg=BG, font=None, motion=True):
        import tkinter as tk
        self.cmd, self.motion = command, motion
        s = scale
        self.w, self.h = int(width * s), int(height * s)
        self.pad = int(10 * s)
        top, bot, htop, hbot, fg, border, under, shc = KINDS[kind]
        r = self.h // 2
        mk = lambda t, b, pressed=False: shape(self.w, self.h, r, t, b, bg=bg, border=border, under=under,
                                                shadow=shc, sh_y=int(3 * s), sh_blur=int(5 * s),
                                                pressed=pressed, pad=self.pad)
        normal, hover = mk(top, bot), mk(htop, hbot)
        self.frames = [ImageTk.PhotoImage(Image.blend(normal, hover, i / (self.FRAMES - 1)))
                       for i in range(self.FRAMES)]
        self.pressed = ImageTk.PhotoImage(mk(top, bot, True))
        W, H = self.w + self.pad * 2, self.h + self.pad * 2
        self.c = tk.Canvas(parent, width=W, height=H, bg=bg, highlightthickness=0, bd=0,
                           cursor="hand2", takefocus=1)
        self.img = self.c.create_image(0, 0, anchor="nw", image=self.frames[0])
        self.cx, self.cy = W // 2, H // 2
        self.txt = self.c.create_text(self.cx, self.cy, text=text, fill=fg, font=font)
        self.ring = self.c.create_rectangle(0, 0, 0, 0, outline="", width=0)
        self.level, self.target, self._job, self._down = 0, 0, None, False
        b = self.c.bind
        b("<Enter>", lambda e: self._go(self.FRAMES - 1))
        b("<Leave>", lambda e: (self._release(False), self._go(0)))
        b("<ButtonPress-1>", lambda e: self._press())
        b("<ButtonRelease-1>", lambda e: self._release(True))
        b("<KeyPress-space>", lambda e: self._press())
        b("<KeyRelease-space>", lambda e: self._release(True))
        b("<Return>", lambda e: self.cmd())
        b("<FocusIn>", lambda e: self.c.itemconfigure(self.ring, outline=BRAND, width=max(1, int(2 * s))) or
          self.c.coords(self.ring, self.pad - 3, self.pad - 3, W - self.pad + 2, H - self.pad + 2))
        b("<FocusOut>", lambda e: self.c.itemconfigure(self.ring, outline="", width=0))

    def pack(self, **kw):
        self.c.pack(**kw)
        return self

    def grid(self, **kw):
        self.c.grid(**kw)
        return self

    def _go(self, target):
        self.target = target
        if not self.motion:
            self.level = target
            self._show()
            return
        if not self._job:
            self._step()

    def _step(self):
        self._job = None
        if self.level == self.target:
            return
        self.level += 1 if self.target > self.level else -1
        self._show()
        self._job = self.c.after(16, self._step)

    def _show(self):
        if not self._down:
            self.c.itemconfigure(self.img, image=self.frames[self.level])

    def _press(self):
        self._down = True
        self.c.itemconfigure(self.img, image=self.pressed)
        self.c.coords(self.txt, self.cx, self.cy + 1)
        self.c.focus_set()

    def _release(self, fire):
        if not self._down:
            return
        self._down = False
        self.c.coords(self.txt, self.cx, self.cy)
        self._show()
        if fire:
            self.c.after(1, self.cmd)


class Toggle:
    """iOS 式开关：滑块带投影，点一下滑过去、底色渐变成品牌蓝。"""

    FRAMES = 8

    def __init__(self, parent, value, command, *, scale=1.0, bg=CARD, motion=True):
        import tkinter as tk
        s = scale
        self.w, self.h = int(42 * s), int(26 * s)
        self.pad = int(4 * s)
        self.value, self.cmd, self.motion = bool(value), command, motion
        W, H = self.w + self.pad * 2, self.h + self.pad * 2
        self.c = tk.Canvas(parent, width=W, height=H, bg=bg, highlightthickness=0, bd=0, cursor="hand2", takefocus=1)
        self.frames = [ImageTk.PhotoImage(self._render(i / (self.FRAMES - 1), bg)) for i in range(self.FRAMES)]
        self.pos = self.FRAMES - 1 if self.value else 0
        self.img = self.c.create_image(0, 0, anchor="nw", image=self.frames[self.pos])
        self._job = None
        self.c.bind("<Button-1>", lambda e: self.flip())
        self.c.bind("<KeyPress-space>", lambda e: self.flip())

    def _render(self, t, bg):
        w, h, p = self.w, self.h, self.pad
        W, H = (w + p * 2) * SS, (h + p * 2) * SS
        img = Image.new("RGBA", (W, H), _hex(bg))
        off, on = _hex("#e3e3e8"), _hex(BRAND)
        track = tuple(int(off[i] + (on[i] - off[i]) * t) for i in range(4))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((p * SS, p * SS, (p + w) * SS - 1, (p + h) * SS - 1), radius=h * SS // 2, fill=track)
        k = h - 4
        kx = p + 2 + (w - 4 - k) * t
        ky = p + 2
        sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(sh).ellipse((kx * SS, (ky + 1.5) * SS, (kx + k) * SS, (ky + k + 1.5) * SS), fill=(0, 0, 0, 70))
        img = Image.alpha_composite(img, sh.filter(ImageFilter.GaussianBlur(2 * SS)))
        ImageDraw.Draw(img).ellipse((kx * SS, ky * SS, (kx + k) * SS, (ky + k) * SS), fill=(255, 255, 255, 255))
        return img.convert("RGB").resize((w + p * 2, h + p * 2), Image.LANCZOS)

    def pack(self, **kw):
        self.c.pack(**kw)
        return self

    def flip(self):
        self.value = not self.value
        target = self.FRAMES - 1 if self.value else 0
        if not self.motion:
            self.pos = target
            self.c.itemconfigure(self.img, image=self.frames[self.pos])
        elif not self._job:
            self._anim(target)
        self.cmd(self.value)

    def _anim(self, target):
        self._job = None
        if self.pos == target:
            return
        self.pos += 1 if target > self.pos else -1
        self.c.itemconfigure(self.img, image=self.frames[self.pos])
        self._job = self.c.after(18, lambda: self._anim(self.FRAMES - 1 if self.value else 0))


class Card:
    """白色圆角卡片 + 柔和投影。内容放进 .body（普通 Frame），尺寸变化时重画底图。"""

    def __init__(self, parent, *, scale=1.0, bg=BG, radius=18, padding=16):
        import tkinter as tk
        s = scale
        self.s, self.bg, self.r = s, bg, int(radius * s)
        self.pad = int(10 * s)                    # 投影留白，和按钮一样，左右边缘才对齐
        self.inner = int(padding * s)
        self.c = tk.Canvas(parent, bg=bg, highlightthickness=0, bd=0)
        self.body = tk.Frame(self.c, bg=CARD)
        self.win = self.c.create_window(self.pad + self.inner, self.pad + self.inner, anchor="nw", window=self.body)
        self.img = self.c.create_image(0, 0, anchor="nw")
        self.c.tag_lower(self.img)
        self._size = None
        self.body.bind("<Configure>", lambda e: self._redraw())

    def pack(self, **kw):
        self.c.pack(**kw)
        self.c.bind("<Configure>", lambda e: self._redraw())
        return self

    def _redraw(self):
        bw = max(1, self.c.winfo_width() - self.pad * 2)
        bh = self.body.winfo_reqheight() + self.inner * 2
        self.c.itemconfigure(self.win, width=max(1, bw - self.inner * 2))
        if self._size == (bw, bh):
            return
        self._size = (bw, bh)
        im = shape(bw, bh, self.r, CARD, CARD, bg=self.bg, border=LINE, shadow=(0, 0, 0, 30),
                   sh_y=int(3 * self.s), sh_blur=int(5 * self.s), inset_hl=False, pad=self.pad)
        self._photo = ImageTk.PhotoImage(im)
        self.c.itemconfigure(self.img, image=self._photo)
        self.c.configure(height=bh + self.pad * 2)


def fade_in(root, ms=220, motion=True):
    """窗口出现时淡入（Windows 支持窗口透明度；不支持的平台直接显示）。"""
    if not motion:
        return
    try:
        root.attributes("-alpha", 0.0)
    except Exception:
        return
    steps = 11

    def step(i=1):
        try:
            root.attributes("-alpha", min(1.0, i / steps))
        except Exception:
            return
        if i < steps:
            root.after(ms // steps, lambda: step(i + 1))
    root.after(30, step)


def motion_pref(prefs: dict) -> bool:
    """控制台的动效跟网页那边的「界面动效」设置一致，默认打开。"""
    return prefs.get("motion", "on") != "off"


def font_dirs(res: Path, base: Path):
    return [res / "web" / "fonts", base / "web" / "fonts"]


if __name__ == "__main__":                       # 本地预览：python panel_ui.py
    os.environ.setdefault("TD_PANEL_PREVIEW", "1")
