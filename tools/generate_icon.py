# -*- coding: utf-8 -*-
"""生成外贸工作台 Pro（TradeDesk Pro）商业级标准桌面应用图标。

输出规范：
  - assets/app_icon_1024.png : 1024x1024 RGBA（Apple HIG：居中 824x824 超椭圆圆角 + 柔影 + 透明外角）
  - web/logo.png             : 512x512 RGBA（~92% 饱满超椭圆圆角 + 透明外角，侧栏/登录/Favicon 通用）
  - logo.ico                 : 含 16/24/32/48/64/128/256 七档 32-bit RGBA PNG 压缩 ICO
  - assets/app_icon.svg      : 匹配的矢量 SVG 母版
"""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent


def _squircle_mask(size: int, box_size: int, exponent: float = 4.6) -> Image.Image:
    """用超椭圆公式 |x/a|^n + |y/b|^n <= 1 生成平滑连续圆角（Squircle）抗锯齿遮罩。"""
    # 在 2x 分辨率计算后缩放以获得极平滑边缘
    hi = size
    cx = (hi - 1) / 2.0
    cy = (hi - 1) / 2.0
    half = box_size / 2.0
    mask = Image.new("L", (hi, hi), 0)
    px = mask.load()

    y_min = max(0, int(math.floor(cy - half - 2)))
    y_max = min(hi - 1, int(math.ceil(cy + half + 2)))
    x_min = max(0, int(math.floor(cx - half - 2)))
    x_max = min(hi - 1, int(math.ceil(cx + half + 2)))

    # 边缘平滑带宽（像素）
    aa = 1.6 / max(half, 1.0)
    inv_half = 1.0 / half
    for y in range(y_min, y_max + 1):
        dy = abs((y - cy) * inv_half)
        if dy > 1.0 + aa:
            continue
        dy_p = dy ** exponent
        for x in range(x_min, x_max + 1):
            dx = abs((x - cx) * inv_half)
            if dx > 1.0 + aa:
                continue
            r = (dx ** exponent + dy_p) ** (1.0 / exponent)
            if r <= 1.0 - aa:
                px[x, y] = 255
            elif r < 1.0 + aa:
                t = (1.0 + aa - r) / (2.0 * aa)
                px[x, y] = max(0, min(255, int(round(t * 255))))
    return mask


def _vertical_gradient(size: int, top: tuple[int, int, int], mid: tuple[int, int, int], bot: tuple[int, int, int]) -> Image.Image:
    """生成深海蓝到苹果蓝的平滑竖向渐变背景（支持微妙的右上微光）。"""
    strip = Image.new("RGB", (1, size))
    spx = strip.load()
    for y in range(size):
        t = y / max(size - 1, 1)
        if t < 0.55:
            u = t / 0.55
            r = int(round(top[0] + (mid[0] - top[0]) * u))
            g = int(round(top[1] + (mid[1] - top[1]) * u))
            b = int(round(top[2] + (mid[2] - top[2]) * u))
        else:
            u = (t - 0.55) / 0.45
            r = int(round(mid[0] + (bot[0] - mid[0]) * u))
            g = int(round(mid[1] + (bot[1] - mid[1]) * u))
            b = int(round(mid[2] + (bot[2] - mid[2]) * u))
        spx[0, y] = (r, g, b)
    base = strip.resize((size, size), Image.Resampling.BILINEAR).convert("RGBA")

    # 右上角极淡天青氛围高光（增加立体质感而不显得杂乱）
    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    cx, cy = int(size * 0.72), int(size * 0.22)
    rad = int(size * 0.56)
    gd.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=(56, 189, 248, 52))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=size * 0.14))
    return Image.alpha_composite(base, glow)


def _draw_emblem(canvas: Image.Image, box_size: int) -> None:
    """在居中正方形 box_size 内绘制旗舰级极简全球贸易 / 航运徽标（像素级裁切、16x16 清晰锐利）。"""
    s = canvas.width
    cx, cy = s / 2.0, s / 2.0
    u = box_size

    # 1. 干净裁切的风格化地球（所有经纬线严格裁剪在地球外圈内部，绝无外露断头）
    g_r = u * 0.285
    g_cx = cx - u * 0.015
    g_cy = cy + u * 0.025
    sw_outer = max(2, int(round(u * 0.048)))
    sw_inner = max(2, int(round(u * 0.036)))

    globe_mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(globe_mask).ellipse((g_cx - g_r, g_cy - g_r, g_cx + g_r, g_cy + g_r), fill=255)

    globe_layer = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    gd = ImageDraw.Draw(globe_layer, "RGBA")
    # 地球半透明浅蓝底面
    gd.ellipse((g_cx - g_r, g_cy - g_r, g_cx + g_r, g_cy + g_r), fill=(125, 211, 252, 34))
    # 经线（居中优雅椭圆弧，严格在圆内）
    gd.ellipse(
        (g_cx - g_r * 0.48, g_cy - g_r * 1.02, g_cx + g_r * 0.48, g_cy + g_r * 1.02),
        outline=(125, 211, 252, 200),
        width=sw_inner,
    )
    # 纬线（赤道微弧 + 上下辅助纬线）
    gd.ellipse(
        (g_cx - g_r * 1.08, g_cy - g_r * 0.30, g_cx + g_r * 1.08, g_cy + g_r * 0.56),
        outline=(125, 211, 252, 200),
        width=sw_inner,
    )
    gd.ellipse(
        (g_cx - g_r * 1.08, g_cy - g_r * 0.92, g_cx + g_r * 1.08, g_cy - g_r * 0.16),
        outline=(125, 211, 252, 130),
        width=max(2, int(round(u * 0.028))),
    )

    globe_clipped = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    globe_clipped.paste(globe_layer, (0, 0), globe_mask)
    # 地球主外环（叠加在经纬线之上，接缝 100% 干净利落）
    ImageDraw.Draw(globe_clipped, "RGBA").ellipse(
        (g_cx - g_r, g_cy - g_r, g_cx + g_r, g_cy + g_r),
        outline=(96, 205, 255, 240),
        width=sw_outer,
    )
    canvas.alpha_composite(globe_clipped)

    # 2. 数学平滑的全球航线上升箭头（二次贝塞尔曲线生成无折角光滑箭身 + 锋利对称箭头）
    def _qbez(p0, p1, p2, t):
        mt = 1.0 - t
        return (mt * mt * p0[0] + 2 * mt * t * p1[0] + t * t * p2[0],
                mt * mt * p0[1] + 2 * mt * t * p1[1] + t * t * p2[1])

    def _qbez_tan(p0, p1, p2, t):
        dx = 2 * (1 - t) * (p1[0] - p0[0]) + 2 * t * (p2[0] - p1[0])
        dy = 2 * (1 - t) * (p1[1] - p0[1]) + 2 * t * (p2[1] - p1[1])
        ln = math.hypot(dx, dy) or 1.0
        return (dx / ln, dy / ln)

    p0 = (cx - u * 0.30, cy + u * 0.25)
    p1 = (cx - u * 0.02, cy + u * 0.14)
    p2 = (cx + u * 0.155, cy - u * 0.145)

    steps = 48
    left_edge = []
    right_edge = []
    for i in range(steps + 1):
        t = i / steps
        px_c, py_c = _qbez(p0, p1, p2, t)
        tx, ty = _qbez_tan(p0, p1, p2, t)
        nx, ny = -ty, tx
        # 从细尾自然渐宽到饱满箭颈
        half_w = u * (0.018 + 0.036 * (t ** 0.85))
        left_edge.append((px_c + nx * half_w, py_c + ny * half_w))
        right_edge.append((px_c - nx * half_w, py_c - ny * half_w))

    shaft_poly = left_edge + list(reversed(right_edge))

    # 箭头三角形沿切线方向精准对齐，留出清晰距离指向金色航标圆点
    tx_e, ty_e = _qbez_tan(p0, p1, p2, 1.0)
    nx_e, ny_e = -ty_e, tx_e
    head_base = (p2[0] - tx_e * u * 0.022, p2[1] - ty_e * u * 0.022)
    head_tip = (p2[0] + tx_e * u * 0.165, p2[1] + ty_e * u * 0.165)
    head_w = u * 0.125
    head_poly = [
        head_tip,
        (head_base[0] + nx_e * head_w, head_base[1] + ny_e * head_w),
        (head_base[0] - nx_e * head_w, head_base[1] - ny_e * head_w),
    ]

    # 柔和暗影增强白色航线的前后立体空间感
    sh_layer = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    shd = ImageDraw.Draw(sh_layer, "RGBA")
    sy = u * 0.022
    shd.polygon([(x, y + sy) for x, y in shaft_poly], fill=(4, 18, 44, 130))
    shd.polygon([(x, y + sy) for x, y in head_poly], fill=(4, 18, 44, 130))
    sh_layer = sh_layer.filter(ImageFilter.GaussianBlur(radius=u * 0.022))
    canvas.alpha_composite(sh_layer)

    # 先以深海蓝粗描边切割地球经纬线形成干净负空间间隙，再绘制纯白航线
    route_layer = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    rd = ImageDraw.Draw(route_layer, "RGBA")
    rd.polygon(shaft_poly, fill=(255, 255, 255, 255))
    rd.polygon(head_poly, fill=(255, 255, 255, 255))
    canvas.alpha_composite(route_layer)

    # 3. 暖金目的港航标（与箭头尖端保留呼吸间距，外圈柔光环，绝无裁切）
    bx = head_tip[0] + tx_e * u * 0.072
    by = head_tip[1] + ty_e * u * 0.072
    glow_b = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    gbd = ImageDraw.Draw(glow_b, "RGBA")
    gr_b = u * 0.095
    gbd.ellipse((bx - gr_b, by - gr_b, bx + gr_b, by + gr_b), fill=(251, 191, 36, 95))
    glow_b = glow_b.filter(ImageFilter.GaussianBlur(radius=u * 0.028))
    canvas.alpha_composite(glow_b)

    bd = ImageDraw.Draw(canvas, "RGBA")
    br = u * 0.048
    bd.ellipse((bx - br, by - br, bx + br, by + br), fill=(251, 191, 36, 255))

    # 4. 起点锚点（左下呼应金色航标，视觉完美平衡）
    sx_p, sy_p = p0[0], p0[1]
    sr = u * 0.036
    bd.ellipse((sx_p - sr, sy_p - sr, sx_p + sr, sy_p + sr), fill=(255, 255, 255, 255))


def _render_icon(final_size: int, box_ratio: float, with_shadow: bool) -> Image.Image:
    """使用 2048 级超采样生成任意尺寸的高精度透明外角 Squircle 应用图标。"""
    work = 2048
    box = int(round(work * box_ratio))
    mask = _squircle_mask(work, box, exponent=4.6)

    bg = _vertical_gradient(
        work,
        top=(8, 37, 82),      # #082552 深海蓝
        mid=(13, 77, 168),    # #0d4da8 商务皇家蓝
        bot=(0, 113, 227),    # #0071e3 苹果蓝
    )

    # 内部高光描边（沿 Squircle 边缘 1.5px 白色微光，提升深色壁纸上的识别度）
    inner_mask = _squircle_mask(work, box - 14, exponent=4.6)
    rim = Image.new("RGBA", (work, work), (255, 255, 255, 0))
    rim_alpha = Image.new("L", (work, work), 0)
    m_px, im_px, ra_px = mask.load(), inner_mask.load(), rim_alpha.load()
    for y in range(work):
        for x in range(work):
            d = m_px[x, y] - im_px[x, y]
            if d > 0:
                # 上半边更亮、下半边柔和
                fade = max(0.22, 1.0 - (y / work) * 0.82)
                ra_px[x, y] = int(round(d * 0.28 * fade))
    rim.putalpha(rim_alpha)
    bg = Image.alpha_composite(bg, rim)

    # 裁切成透明外角 Squircle
    card = Image.new("RGBA", (work, work), (0, 0, 0, 0))
    card.paste(bg, (0, 0), mask)

    # 在卡片内部绘制图标主体（再按卡片遮罩裁剪防溢出）
    emblem = Image.new("RGBA", (work, work), (0, 0, 0, 0))
    _draw_emblem(emblem, box)
    emblem_clipped = Image.new("RGBA", (work, work), (0, 0, 0, 0))
    emblem_clipped.paste(emblem, (0, 0), mask)
    card = Image.alpha_composite(card, emblem_clipped)

    out = Image.new("RGBA", (work, work), (0, 0, 0, 0))
    if with_shadow:
        sh = Image.new("RGBA", (work, work), (0, 0, 0, 0))
        sh_alpha = mask.point(lambda a: int(a * 0.34))
        sh.paste((2, 10, 28, 255), (0, int(work * 0.022)), sh_alpha)
        sh = sh.filter(ImageFilter.GaussianBlur(radius=work * 0.024))
        # 确保最外圈像素完全透明
        out = Image.alpha_composite(out, sh)
    out = Image.alpha_composite(out, card)

    # 强制清空 4 角极小区域（防高斯模糊溢入最外角像素导致 Alpha != 0）
    out_small = out.resize((final_size, final_size), Image.Resampling.LANCZOS)
    opx = out_small.load()
    for cx_p, cy_p in ((0, 0), (final_size - 1, 0), (0, final_size - 1), (final_size - 1, final_size - 1)):
        opx[cx_p, cy_p] = (0, 0, 0, 0)
    return out_small


def _write_svg(path: Path) -> None:
    svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024" width="1024" height="1024">
  <defs>
    <linearGradient id="tdBg" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#082552"/>
      <stop offset="55%" stop-color="#0d4da8"/>
      <stop offset="100%" stop-color="#0071e3"/>
    </linearGradient>
    <radialGradient id="tdGlow" cx="72%" cy="22%" r="55%">
      <stop offset="0%" stop-color="#38bdf8" stop-opacity="0.24"/>
      <stop offset="100%" stop-color="#38bdf8" stop-opacity="0"/>
    </radialGradient>
    <clipPath id="tdClip">
      <rect x="100" y="100" width="824" height="824" rx="186" ry="186"/>
    </clipPath>
    <clipPath id="tdGlobeClip">
      <circle cx="500" cy="533" r="235"/>
    </clipPath>
  </defs>
  <g clip-path="url(#tdClip)">
    <rect x="100" y="100" width="824" height="824" fill="url(#tdBg)"/>
    <rect x="100" y="100" width="824" height="824" fill="url(#tdGlow)"/>
    <rect x="103" y="103" width="818" height="818" rx="183" ry="183" fill="none" stroke="#ffffff" stroke-opacity="0.2" stroke-width="6"/>
    <g clip-path="url(#tdGlobeClip)">
      <circle cx="500" cy="533" r="235" fill="#7dd3fc" fill-opacity="0.13"/>
      <ellipse cx="500" cy="533" rx="113" ry="240" fill="none" stroke="#7dd3fc" stroke-opacity="0.78" stroke-width="30"/>
      <ellipse cx="500" cy="563" rx="254" ry="101" fill="none" stroke="#7dd3fc" stroke-opacity="0.78" stroke-width="30"/>
      <ellipse cx="500" cy="406" rx="254" ry="89" fill="none" stroke="#7dd3fc" stroke-opacity="0.52" stroke-width="23"/>
    </g>
    <circle cx="500" cy="533" r="235" fill="none" stroke="#60cdff" stroke-opacity="0.94" stroke-width="40"/>
    <path d="M 265 718 Q 495 628 640 393" fill="none" stroke="#ffffff" stroke-width="58" stroke-linecap="round"/>
    <polygon points="712,276 530,362 695,465" fill="#ffffff"/>
    <circle cx="752" cy="212" r="40" fill="#fbbf24"/>
    <circle cx="265" cy="718" r="30" fill="#ffffff"/>
  </g>
</svg>
"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(svg, encoding="utf-8")


def main() -> int:
    (ROOT / "assets").mkdir(parents=True, exist_ok=True)
    (ROOT / "web").mkdir(parents=True, exist_ok=True)

    # 1. macOS 规范母版（Apple HIG: 824/1024 ≈ 0.805 安全边距 + 柔影）
    mac_1024 = _render_icon(1024, box_ratio=0.805, with_shadow=True)
    mac_path = ROOT / "assets" / "app_icon_1024.png"
    mac_1024.save(mac_path, format="PNG", optimize=True)

    # 2. Web / Sidebar / Favicon 高清图标（饱满 ~0.92 + 透明外角）
    web_512 = _render_icon(512, box_ratio=0.92, with_shadow=False)
    web_path = ROOT / "web" / "logo.png"
    web_512.save(web_path, format="PNG", optimize=True)

    # 3. Windows 标准 7 档多分辨率透明外角 ICO
    ico_sizes = [16, 24, 32, 48, 64, 128, 256]
    # 从 512 饱满母版缩放到 256（小尺寸独立锐利抗锯齿）
    ico_master = web_512.resize((256, 256), Image.Resampling.LANCZOS)
    ico_path = ROOT / "logo.ico"
    ico_master.save(
        ico_path,
        format="ICO",
        sizes=[(sz, sz) for sz in ico_sizes],
    )
    app_ico_path = ROOT / "tradedesk_app.ico"
    ico_master.save(
        app_ico_path,
        format="ICO",
        sizes=[(sz, sz) for sz in ico_sizes],
    )

    # 4. 配套矢量 SVG 母版
    svg_path = ROOT / "assets" / "app_icon.svg"
    _write_svg(svg_path)

    # 验证输出四角 Alpha 与 ICO 分辨率
    for fp in (mac_path, web_path, ico_path, app_ico_path):
        im = Image.open(fp)
        rgba = im.convert("RGBA")
        corners = [rgba.getpixel((0, 0))[3], rgba.getpixel((im.width - 1, 0))[3], rgba.getpixel((0, im.height - 1))[3], rgba.getpixel((im.width - 1, im.height - 1))[3]]
        sizes = getattr(im, "info", {}).get("sizes")
        print(f"OK {fp.relative_to(ROOT)}: size={im.size}, mode={im.mode}, corner_alpha={corners}, ico_sizes={sizes}")
        assert all(a == 0 for a in corners), f"Corner not transparent in {fp}: {corners}"
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
