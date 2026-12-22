# -*- coding: utf-8 -*-
"""由 web/style.css 生成深色主题 web/dark.css。

style.css 里有大量直接写死的浅色（#fff、#f7f9fd…）。这个脚本把其中的浅色底、深色字、
浅色边框改写成带原色兜底的变量，并换算出深色主题下的对应颜色写进 dark.css，
只在 <html data-theme="dark"> 时生效。往 style.css 里加了新颜色之后重新运行一次即可：

    python tools/make_dark.py
"""
import colorsys
import re
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"
PRE = 'html[data-theme="dark"]'

# 设计变量：手工指定（品牌色稍微提亮，保证深底上看得清）
VARS = """
  color-scheme:dark;
  --shadow:none; --shadow-1:none;
  --n-0:#141f26; --n-25:#16222a; --n-50:#18252d; --n-100:#1d2c34; --n-200:#263740;
  --n-300:#33464f; --n-400:#6b7c86; --n-500:#93a2ab; --n-600:#b1bdc4; --n-700:#cdd6db; --n-900:#e4eaed;
"""

HEX = re.compile(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")
SURFACE = ("background", "background-color", "background-image")
BORDER = ("border", "border-color", "border-top", "border-right", "border-bottom", "border-left",
          "border-top-color", "border-right-color", "border-bottom-color", "border-left-color",
          "outline", "outline-color", "box-shadow", "stroke")
TEXT = ("color", "fill", "caret-color")


def _hls(h):
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return colorsys.rgb_to_hls(r, g, b)


def _hex(h, l, s):
    r, g, b = colorsys.hls_to_rgb(h, max(0, min(1, l)), max(0, min(1, s)))
    return "#%02x%02x%02x" % (round(r * 255), round(g * 255), round(b * 255))


def surface(c):
    h, l, s = _hls(c)
    if l >= 0.985:
        return "#141f26"                                   # 白底 = 面板色
    if l >= 0.90:                                          # 浅灰蓝/浅色提示底：比面板略亮，保留一点色相
        return _hex(h, 0.165 + (0.985 - l) * 0.6, min(s, 0.32))
    if l >= 0.78:                                          # 进度条轨道一类
        return _hex(h, 0.27, min(s, 0.25))
    return None


def border(c):
    h, l, s = _hls(c)
    if l >= 0.78:
        return _hex(h, 0.26 if l >= 0.88 else 0.33, min(s, 0.45))
    return None


def text(c):
    h, l, s = _hls(c)
    if l >= 0.62:
        return None                                        # 白字、浅灰字不动
    if s < 0.42:
        return _hex(h, 0.90 - l * 0.75, min(s, 0.25))      # 深灰蓝文字 → 浅色
    return _hex(h, 0.68, min(s, 0.85))                     # 深色的彩色文字 → 提亮


def convert(prop, value):
    prop = prop.strip().lower()
    fn = surface if prop in SURFACE else border if prop in BORDER else text if prop in TEXT else None
    if not fn or prop.startswith("--"):
        return None
    changed = False

    def rep(m):
        nonlocal changed
        new = fn(m.group(0))
        if new:
            changed = True
            return new
        return m.group(0)
    out = HEX.sub(rep, value)
    return out if changed else None


PROPS = re.compile(
    r"(?<![-\w])(background(?:-color|-image)?|border(?:-(?:top|right|bottom|left))?(?:-color)?|"
    r"outline(?:-color)?|color|fill|stroke|caret-color)(\s*:\s*)([^;{}]+)")
TOKEN = re.compile(r"var\(--dk-[sbt]-[0-9a-f]{6},\s*#[0-9a-fA-F]{3,6}\)|#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")


def kind_of(prop):
    prop = prop.lower()
    return "s" if prop in SURFACE else "b" if prop in BORDER else "t" if prop in TEXT else ""


def build():
    """把 style.css 里写死的颜色改写成 var(--dk-x-rrggbb, 原色)。
    浅色模式下变量不存在，浏览器用回原色，外观一点不变；深色模式下由 dark.css 给这些变量赋值。
    这样不改变任何规则的先后和优先级。可以重复运行。"""
    path = WEB / "style.css"
    css = path.read_text(encoding="utf-8")
    fns = {"s": surface, "b": border, "t": text}
    table = {}

    def decl(m):
        k = kind_of(m.group(1))
        if not k:
            return m.group(0)

        def tok(t):
            raw = t.group(0)
            if raw.startswith("var("):                       # 以前已经改写过的：只登记，不再套一层
                name, lit = re.match(r"var\((--dk-[sbt]-[0-9a-f]{6}),\s*(#[0-9a-fA-F]{3,6})\)", raw).groups()
                new = fns[name[5]](lit)
                if new:
                    table[name] = new
                return raw
            new = fns[k](raw)
            if not new:
                return raw
            h = raw[1:].lower()
            h = "".join(ch * 2 for ch in h) if len(h) == 3 else h
            name = "--dk-%s-%s" % (k, h)
            table[name] = new
            return "var(%s,%s)" % (name, raw)
        return m.group(1) + m.group(2) + TOKEN.sub(tok, m.group(3))

    out = PROPS.sub(decl, css)
    if out != css:
        path.write_text(out, encoding="utf-8")
    lines = ["/* 自动生成，请勿手改：python tools/make_dark.py（来源 style.css） */",
             PRE + "{" + " ".join(VARS.split()) + "\n" +
             "\n".join("%s:%s;" % kv for kv in sorted(table.items())) + "}",
             PRE + " ::placeholder{color:#6f7b90}",
             # 半透明白底：脚本不换算，这里手工补
             PRE + " body{background-image:none}",
             PRE + " .topbar{background:#141f26}"]
    (WEB / "dark.css").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(table)


if __name__ == "__main__":
    print("已生成 web/dark.css，共 %d 个颜色变量" % build())
