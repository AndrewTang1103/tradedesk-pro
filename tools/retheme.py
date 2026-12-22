# -*- coding: utf-8 -*-
"""v5.1 一次性换肤：把 style.css 里散落的颜色、圆角、阴影收敛到一套令牌上。

  python tools/retheme.py      # 改写 web/style.css
  python tools/make_dark.py    # 之后重新生成深色主题

做四件事（都是机械替换，不动布局）：
  1. 颜色：偏蓝的浅灰底 → 中性冷灰；深灰蓝文字 → 墨色系；品牌蓝 → 港蓝（petrol）。
  2. 圆角：几十种写死的数值 → 4 档令牌（3 / 6 / 10 / 14），药丸形保留。
  3. 阴影：普通卡片不再有投影（靠 1px 描边分层）；只有浮层（抽屉、弹窗、菜单、提示）保留一档投影。
  4. 渐变：装饰性的渐变底改成纯色。
"""
import colorsys
import re
from pathlib import Path

CSS = Path(__file__).resolve().parent.parent / "web" / "style.css"
OVERLAY = re.compile(r"drawer|modal|picker|pop|menu|toast|tooltip|dropdown|gs-results|undo|bulk|palette|cmd|tour|ctx|sheet|dialog", re.I)
HEX = re.compile(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")
FIXED = {"2f5fe0": "0b5c6e", "244bc0": "084856", "5b86f5": "2f8496", "eaf1ff": "e3f0f2",
         "e2762c": "c8501a", "fff1e6": "fbeee6", "159a6b": "1f7a55", "e6f7f0": "e4f2ea",
         "d84b4b": "b83a35", "fdecec": "fae9e7", "182235": "14212b", "f4f6fb": "f3f5f4"}


def conv(m):
    h = m.group(1).lower()
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    if h in FIXED:
        return "#" + FIXED[h]
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    hue, l, s = colorsys.rgb_to_hls(r, g, b)
    deg = hue * 360
    if s < 0.02 or not (200 <= deg <= 240):
        return "#" + h if len(m.group(1)) == 6 else m.group(0)
    if l >= 0.80:                                   # 偏蓝的浅底 / 描边 → 中性冷灰
        nh, ns, nl = 170 / 360, min(s, 0.5) * 0.22, l
    elif s < 0.45:                                  # 灰蓝文字 → 墨色系
        nh, ns, nl = 204 / 360, s * 0.75, l * 0.97
    else:                                           # 各种品牌蓝 → 港蓝
        nh, ns, nl = 190 / 360, min(s, 0.82), min(l, 0.62) * 0.82
    r, g, b = colorsys.hls_to_rgb(nh, nl, ns)
    return "#%02x%02x%02x" % (round(r * 255), round(g * 255), round(b * 255))


def radius(m):
    v = m.group(1).strip()
    mm = re.fullmatch(r"(\d+(?:\.\d+)?)px", v)
    if not mm:
        return m.group(0)
    n = float(mm.group(1))
    if n <= 1:
        return m.group(0)
    tok = "var(--rad-1)" if n <= 4 else "var(--rad-2)" if n <= 8 else "var(--rad-3)" if n <= 13 else \
        "var(--rad-4)" if n <= 18 else "999px"
    return "border-radius:" + tok


def main():
    css = CSS.read_text(encoding="utf-8")
    css = re.sub(r"var\(--dk-[sbt]-[0-9a-f]{6},\s*(#[0-9a-fA-F]{3,6})\)", r"\1", css)     # 先拆掉深色兜底，最后重新生成
    css = HEX.sub(conv, css)
    for a, b in (("47,95,224", "11,92,110"), ("47, 95, 224", "11,92,110"), ("20,35,70", "20,33,43"),
                 ("226,118,44", "200,80,26"), ("21,154,107", "31,122,85"), ("216,75,75", "184,58,53")):
        css = css.replace("rgba(" + a, "rgba(" + b)
    css = re.sub(r"border-radius:\s*([^;}]+)", radius, css)

    def rule(m):
        sel, body = m.group(1), m.group(2)

        def shadow(sm):
            v = sm.group(1).strip()
            if v in ("none", "inherit") or "inset" in v or re.match(r"0 0 0 \d", v) or v.startswith("var(--ring"):
                return sm.group(0)
            return "box-shadow:" + ("var(--elev)" if OVERLAY.search(sel) else "none")
        body = re.sub(r"box-shadow:\s*([^;}]+)", shadow, body)
        body = re.sub(r"background(?:-image)?:\s*linear-gradient\([^;}]*?(#[0-9a-fA-F]{3,6}|var\(--[a-z0-9-]+\))[^;}]*\)\s*(?=[;}])",
                      lambda g: "background:" + g.group(1), body)
        return sel + "{" + body + "}"
    css = re.sub(r"([^{}]+)\{([^{}]*)\}", rule, css)
    CSS.write_text(css, encoding="utf-8")
    print("style.css 已换肤")


if __name__ == "__main__":
    main()
