# -*- coding: utf-8 -*-
"""零依赖正式可编辑 Excel (.xlsx) 报价单导出器 —— 与官方三页式 PDF 版式 1:1 对齐。

特性：
1. 纯 Python 标准库 (zipfile + xml) 生成标准 OOXML .xlsx（可选借助 Pillow 将 WebP 渲染图转为 PNG 内嵌至附页）。
2. Sheet 1（正式报价单 · A4 竖版无网格线）：
   - 顶部 A1:B4 等比嵌入官方 DUOWEI 高清 PNG Logo（oneCellAnchor，不变形），C1:H4 中英文企业抬头 + 完整地址 + 联系方式 + #163A70 粗底线；
   - 大标题（岩棉夹芯板报价单 / 金属围护系统报价单 / PROJECT QUOTATION）与副标题；
   - 3 行 2 列元数据表（客户名称/日期、报价方式/报价编号、项目内容/联系人）；
   - 8 列主表（序号 | 项目名称 | 规格、型号 | 镀层/涂层 | 单位 | 数量 | 单价 | 金额），夹芯板使用 4 行结构化规格，数量/单价蓝字可编辑并由 ROUND/SUM 自动联动；
   - 分项顺排不跳号（一、屋面板、二、墙面板…），支持按 40HQ 混装方案自动计入钢托盘包装行（与 PDF 合计一分不差）；
   - 全宽 #163A70 深蓝白字总计横幅 + 完整 7 条编号报价备注。
3. Sheet 2（附页1-板型图 · A4 竖版无网格线）：去重展示所有板型 3D 渲染图（PNG 内嵌）与技术参数（含镀层/涂层）。
4. Sheet 3（附页2-40HQ装柜方案 · A4 横版无网格线）：1:1 对齐 PDF 第 3 页装柜清单、5 条说明、重量核载表与工程图框签字栏。
5. Sheet 4（成本与毛利核算 · 内部可编辑表）：完整保留成本、涂层加价、汇率、对外单价与实时毛利率公式。
"""
from __future__ import annotations

import io
import math
import re
import struct
import zipfile
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

from core import BASE, RES_DIR

try:
    import rebar_truss_data as _truss_data
except Exception:
    _truss_data = None

_ILLEGAL_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_ROOF_BUNDLE_MAP = {50: 34, 60: 30, 75: 24, 100: 20, 120: 16, 150: 14, 200: 10}
_EMU_PER_PX = 9525


def _clean(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "是" if v else "否"
    return _ILLEGAL_XML.sub("", str(v))


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def _col(n: int) -> str:
    s = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _fmt_money(v: float) -> str:
    return f"{float(v or 0):,.2f}"


def _png_size(raw: bytes) -> tuple[int, int]:
    """从 PNG IHDR 读取真实像素宽高。"""
    if len(raw) >= 24 and raw[:8] == b"\x89PNG\r\n\x1a\n" and raw[12:16] == b"IHDR":
        try:
            w, h = struct.unpack(">II", raw[16:24])
            if w > 0 and h > 0:
                return int(w), int(h)
        except Exception:
            pass
    return 320, 100


def _fit_emu(px_w: int, px_h: int, max_w_px: int, max_h_px: int) -> tuple[int, int]:
    scale = min(max_w_px / max(1, px_w), max_h_px / max(1, px_h))
    return int(round(px_w * scale * _EMU_PER_PX)), int(round(px_h * scale * _EMU_PER_PX))


def _resolve_logo_bytes() -> bytes:
    try:
        import commercial
        p, _ = commercial.get_logo_path()
        if p and p.exists() and p.name != "logo.png":
            return p.read_bytes()
    except Exception:
        pass
    for cand in (
        BASE / "assets" / "duowei_logo.png",
        RES_DIR / "assets" / "duowei_logo.png",
        BASE / "web" / "duowei_logo.png",
        RES_DIR / "web" / "duowei_logo.png",
    ):
        if cand.exists():
            return cand.read_bytes()
    return b""


def _renders_dir() -> Path:
    for r in (BASE / "assets" / "renders", RES_DIR / "assets" / "renders", Path(__file__).resolve().parent / "assets" / "renders"):
        if r.exists():
            return r
    return RES_DIR / "assets" / "renders"


def _load_render_png(filename: str, max_w: int = 420) -> tuple[bytes, int, int] | None:
    if not filename:
        return None
    p = _renders_dir() / Path(filename).name
    if not p.exists():
        return None
    raw = p.read_bytes()
    if p.suffix.lower() == ".png":
        w, h = _png_size(raw)
        return raw, w, h
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(raw)).convert("RGBA")
        if im.width > max_w:
            nh = max(1, int(round(im.height * max_w / im.width)))
            im = im.resize((max_w, nh), Image.LANCZOS)
        # 合成到浅白底，避免 WPS/Excel 透明渲染发黑
        bg = Image.new("RGBA", im.size, (248, 250, 252, 255))
        bg.alpha_composite(im)
        out = io.BytesIO()
        bg.convert("RGB").save(out, format="PNG")
        return out.getvalue(), bg.width, bg.height
    except Exception:
        return None


# ==================== 与 web/quote_template.js 1:1 对齐的样式表 ====================
# numFmts: 164=#,##0.00  165=0.0%  166="$"#,##0.00  167="¥"#,##0.00  168="€"#,##0.00
# cellXfs 索引：
#  0: 常规正文有细边框（左对齐换行）
#  1: 深蓝表头 (#163A70) 白字居中加粗
#  2: 无边框企业中文大字 (14.5pt 深黑加粗居中)
#  3: 分组条 (#EEF2F7 深黑加粗左对齐)
#  4: 金额右对齐 (#,##0.00 有边框)
#  5: 可编辑蓝字数字 (#1D4ED8 加粗右对齐)
#  6: 合计深蓝白字 (#163A70 USD "$")
#  7: 居中常规有边框 (换行)
#  8: 百分比右对齐 (0.0%)
#  9: 无边框灰字小注 (9pt #475569)
# 10: 元数据标签 (#F1F5F9 #1E293B 加粗居中)
# 11: 无边框公司英文名 (11pt 加粗居中)
# 12: 无边框公司地址/联系 (8.5pt 居中 #4B5563)
# 13: 无边框抬头粗底线 (#163A70 medium bottom)
# 14: 无边框文档主标题 (19pt 深蓝加粗居中)
# 15: 无边框文档副标题 (9.5pt #64748B 居中)
# 16: 分项小计行标签 (#FAFBFC 加粗右对齐)
# 17: 分项小计金额 (#FAFBFC 加粗右对齐 #,##0.00)
# 18: 合计深蓝白字标签 (#163A70 右对齐加粗 11.5pt)
# 19: 合计深蓝白字 (#163A70 CNY "¥")
# 20: 合计深蓝白字 (#163A70 EUR "€")
# 21: 无边框深蓝备注标题 (10pt 加粗 #163A70)
# 22: 无边框备注正文 (9pt #1E293B)
# 23: 常规有边框左上对齐（4 行规格说明专用）
# 24: 内部核算汇总黄底 (#FEF3C7 加粗右对齐 #,##0.00)
# 25: 图框签字栏粗框 (#0F172A thin)
# 26: 图框签字栏粗框居中加粗
# 27: 附页标题栏 (#163A70 白字左对齐加粗 12pt)
# 28: 无边框附页副标题 (9.5pt #64748B)
# 29: 无边框常规 (10pt #0F172A)
# 30: 无边框抬头 Logo 底线 (#163A70 medium bottom)
_STYLES_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<numFmts count="5">
 <numFmt numFmtId="164" formatCode="#,##0.00"/>
 <numFmt numFmtId="165" formatCode="0.0%"/>
 <numFmt numFmtId="166" formatCode="&quot;$&quot;#,##0.00"/>
 <numFmt numFmtId="167" formatCode="&quot;¥&quot;#,##0.00"/>
 <numFmt numFmtId="168" formatCode="&quot;€&quot;#,##0.00"/>
</numFmts>
<fonts count="14">
 <font><sz val="9.5"/><color rgb="FF0F172A"/><name val="Microsoft YaHei"/></font>
 <font><b/><sz val="9.5"/><color rgb="FFFFFFFF"/><name val="Microsoft YaHei"/></font>
 <font><b/><sz val="14.5"/><color rgb="FF111827"/><name val="Microsoft YaHei"/></font>
 <font><b/><sz val="9.5"/><color rgb="FF0F172A"/><name val="Microsoft YaHei"/></font>
 <font><b/><sz val="9.5"/><color rgb="FF1D4ED8"/><name val="Microsoft YaHei"/></font>
 <font><sz val="8.5"/><color rgb="FF475569"/><name val="Microsoft YaHei"/></font>
 <font><b/><sz val="11.5"/><color rgb="FFFFFFFF"/><name val="Microsoft YaHei"/></font>
 <font><b/><sz val="10.5"/><color rgb="FF1F2937"/><name val="Microsoft YaHei"/></font>
 <font><sz val="8.5"/><color rgb="FF4B5563"/><name val="Microsoft YaHei"/></font>
 <font><b/><sz val="19"/><color rgb="FF163A70"/><name val="Microsoft YaHei"/></font>
 <font><sz val="9.5"/><color rgb="FF64748B"/><name val="Microsoft YaHei"/></font>
 <font><b/><sz val="10"/><color rgb="FF163A70"/><name val="Microsoft YaHei"/></font>
 <font><sz val="9"/><color rgb="FF1E293B"/><name val="Microsoft YaHei"/></font>
 <font><b/><sz val="12"/><color rgb="FFFFFFFF"/><name val="Microsoft YaHei"/></font>
</fonts>
<fills count="8">
 <fill><patternFill patternType="none"/></fill>
 <fill><patternFill patternType="gray125"/></fill>
 <fill><patternFill patternType="solid"><fgColor rgb="FF163A70"/><bgColor indexed="64"/></patternFill></fill>
 <fill><patternFill patternType="solid"><fgColor rgb="FFEEF2F7"/><bgColor indexed="64"/></patternFill></fill>
 <fill><patternFill patternType="solid"><fgColor rgb="FFF1F5F9"/><bgColor indexed="64"/></patternFill></fill>
 <fill><patternFill patternType="solid"><fgColor rgb="FFFAFBFC"/><bgColor indexed="64"/></patternFill></fill>
 <fill><patternFill patternType="solid"><fgColor rgb="FFFEF3C7"/><bgColor indexed="64"/></patternFill></fill>
 <fill><patternFill patternType="solid"><fgColor rgb="FFFFFFFF"/><bgColor indexed="64"/></patternFill></fill>
</fills>
<borders count="4">
 <border><left/><right/><top/><bottom/><diagonal/></border>
 <border>
  <left style="thin"><color rgb="FFCBD5E1"/></left>
  <right style="thin"><color rgb="FFCBD5E1"/></right>
  <top style="thin"><color rgb="FFCBD5E1"/></top>
  <bottom style="thin"><color rgb="FFCBD5E1"/></bottom>
  <diagonal/>
 </border>
 <border>
  <left/><right/><top/>
  <bottom style="medium"><color rgb="FF163A70"/></bottom>
  <diagonal/>
 </border>
 <border>
  <left style="thin"><color rgb="FF0F172A"/></left>
  <right style="thin"><color rgb="FF0F172A"/></right>
  <top style="thin"><color rgb="FF0F172A"/></top>
  <bottom style="thin"><color rgb="FF0F172A"/></bottom>
  <diagonal/>
 </border>
</borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="31">
 <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf>
 <xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="center" wrapText="1"/></xf>
 <xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment vertical="center" horizontal="center"/></xf>
 <xf numFmtId="0" fontId="3" fillId="3" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="left" indent="1"/></xf>
 <xf numFmtId="164" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
 <xf numFmtId="164" fontId="4" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
 <xf numFmtId="166" fontId="6" fillId="2" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
 <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="center" wrapText="1"/></xf>
 <xf numFmtId="165" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
 <xf numFmtId="0" fontId="5" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf>
 <xf numFmtId="0" fontId="3" fillId="4" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="center"/></xf>
 <xf numFmtId="0" fontId="7" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment vertical="center" horizontal="center"/></xf>
 <xf numFmtId="0" fontId="8" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment vertical="center" horizontal="center" wrapText="1"/></xf>
 <xf numFmtId="0" fontId="8" fillId="0" borderId="2" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="center" wrapText="1"/></xf>
 <xf numFmtId="0" fontId="9" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment vertical="center" horizontal="center"/></xf>
 <xf numFmtId="0" fontId="10" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment vertical="center" horizontal="center"/></xf>
 <xf numFmtId="0" fontId="3" fillId="5" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
 <xf numFmtId="164" fontId="3" fillId="5" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
 <xf numFmtId="0" fontId="6" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
 <xf numFmtId="167" fontId="6" fillId="2" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
 <xf numFmtId="168" fontId="6" fillId="2" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
 <xf numFmtId="0" fontId="11" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment vertical="center" horizontal="left"/></xf>
 <xf numFmtId="0" fontId="12" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment vertical="center" horizontal="left" wrapText="1"/></xf>
 <xf numFmtId="0" fontId="12" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="left" wrapText="1"/></xf>
 <xf numFmtId="164" fontId="3" fillId="6" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
 <xf numFmtId="0" fontId="12" fillId="0" borderId="3" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="left" wrapText="1"/></xf>
 <xf numFmtId="0" fontId="3" fillId="4" borderId="3" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="center" wrapText="1"/></xf>
 <xf numFmtId="0" fontId="13" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="left" indent="1"/></xf>
 <xf numFmtId="0" fontId="10" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment vertical="center" horizontal="left"/></xf>
 <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment vertical="center" horizontal="left" wrapText="1"/></xf>
 <xf numFmtId="0" fontId="0" fillId="0" borderId="2" xfId="0" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="center"/></xf>
</cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>"""


class _SheetBuilder:
    def __init__(self, col_widths: list[float]):
        self.col_widths = col_widths
        self.rows_xml: list[str] = []
        self.merges: list[str] = []
        self.cur_row = 0

    def next_row(self, cells: list[tuple[int, object, int, str | None]], height: float = 20.0) -> int:
        self.cur_row += 1
        r = self.cur_row
        parts = []
        for ci, val, style, formula in cells:
            ref = f"{_col(ci)}{r}"
            if formula:
                cached = f"<v>{val}</v>" if _is_number(val) else ""
                parts.append(f'<c r="{ref}" s="{style}"><f>{escape(formula)}</f>{cached}</c>')
            elif _is_number(val):
                parts.append(f'<c r="{ref}" s="{style}"><v>{val}</v></c>')
            else:
                txt = escape(_clean(val))
                if txt:
                    parts.append(f'<c r="{ref}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{txt}</t></is></c>')
                else:
                    parts.append(f'<c r="{ref}" s="{style}"/>')
        self.rows_xml.append(f'<row r="{r}" ht="{height}" customHeight="1">{"".join(parts)}</row>')
        return r

    def empty_row(self, height: float = 10.0) -> int:
        self.cur_row += 1
        self.rows_xml.append(f'<row r="{self.cur_row}" ht="{height}" customHeight="1"/>')
        return self.cur_row

    def merge(self, c1: int, r1: int, c2: int, r2: int) -> None:
        self.merges.append(f"{_col(c1)}{r1}:{_col(c2)}{r2}")

    def to_xml(
        self,
        has_drawing: bool = False,
        orientation: str = "portrait",
        show_gridlines: bool = False,
        fit_height: int = 0,
    ) -> str:
        cols_xml = "".join(
            f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>'
            for i, w in enumerate(self.col_widths, 1)
        )
        merge_xml = (
            f'<mergeCells count="{len(self.merges)}">'
            + "".join(f'<mergeCell ref="{m}"/>' for m in self.merges)
            + "</mergeCells>"
            if self.merges else ""
        )
        draw_xml = '<drawing r:id="rId1"/>' if has_drawing else ""
        gl_attr = "1" if show_gridlines else "0"
        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheetPr><pageSetUpPr fitToPage="1"/></sheetPr>'
            f'<sheetViews><sheetView showGridLines="{gl_attr}" workbookViewId="0"/></sheetViews>'
            '<sheetFormatPr defaultRowHeight="19"/>'
            f'<cols>{cols_xml}</cols>'
            f'<sheetData>{"".join(self.rows_xml)}</sheetData>'
            f'{merge_xml}'
            '<pageMargins left="0.35" right="0.35" top="0.4" bottom="0.4" header="0.18" footer="0.18"/>'
            f'<pageSetup paperSize="9" orientation="{orientation}" fitToWidth="1" fitToHeight="{fit_height}"/>'
            f'{draw_xml}'
            '</worksheet>'
        )


def _is_roof_item(it: dict) -> bool:
    s = f"{it.get('profile_name') or ''} {it.get('spec_summary') or ''} {it.get('pack_rule_code') or ''}".lower()
    return "屋面" in s or "roof" in s


def _is_wall_item(it: dict) -> bool:
    s = f"{it.get('profile_name') or ''} {it.get('spec_summary') or ''} {it.get('pack_rule_code') or ''}".lower()
    return "墙面" in s or "wall" in s or "纯平" in s or "暗钉" in s or "隐钉" in s


def _classify_item(it: dict) -> str:
    code = str(it.get("profile_code") or "")
    if code == "SMALL-ORDER-FEE" or code.startswith("OPEN-"):
        return "fee"
    if _is_roof_item(it):
        return "roof"
    if _is_wall_item(it):
        return "wall"
    if it.get("panel_kind") == "single" or code.startswith("SS-"):
        return "single"
    return "other"


def _en_panel_label(it: dict, is_long: bool = True) -> str:
    s = f"{it.get('profile_name') or ''} {it.get('spec_summary') or ''}".lower()
    core = "PIR" if "pir" in s else ("PU" if ("pu" in s or "聚氨酯" in s) else ("Glasswool" if "玻璃" in s else "Rockwool"))
    if _is_roof_item(it):
        if it.get("panel_kind") == "sandwich" or float(it.get("core_thickness_mm") or 0) >= 40:
            return f"{core} Roof Sandwich Panel" if is_long else "Roof Panel"
        return "Corrugated Roof Sheet"
    if _is_wall_item(it):
        if it.get("panel_kind") == "sandwich" or float(it.get("core_thickness_mm") or 0) >= 40:
            return f"{core} Wall Sandwich Panel{' (Flat)' if '纯平' in s else ''}" if is_long else "Wall Panel"
        return "Wall Cladding Sheet"
    if it.get("panel_kind") == "truss":
        return f"Rebar Truss Deck ({it.get('profile_code') or 'TD'})"
    return str(it.get("profile_code") or it.get("profile_name") or "Metal Cladding Panel")


def _en_core_word(lbl: str) -> str:
    if "玻璃" in lbl:
        return "Glasswool"
    if "PIR" in lbl:
        return "PIR Foam"
    if "PU" in lbl:
        return "PU Foam"
    return "Rockwool"


def _item_coating(it: dict, default_coating: str) -> tuple[str, float]:
    pr = it.get("params") if isinstance(it.get("params"), dict) else {}
    spec = str(it.get("coating_spec") or pr.get("coating_spec") or "").strip()
    raw_sur = it.get("coating_surcharge_ton")
    if raw_sur is None:
        raw_sur = pr.get("coating_surcharge_ton")
    sur = float(raw_sur or 0.0)
    if not spec:
        spec = default_coating
    return spec, sur


def _parse_item_specs(it: dict, prefs: dict) -> dict:
    pr = it.get("params") if isinstance(it.get("params"), dict) else {}
    outer_t = pr.get("outer_t") or pr.get("thickness") or it.get("thickness_mm") or 0.5
    inner_t = pr.get("inner_t") or outer_t
    core_t = pr.get("core_t") or it.get("core_thickness_mm") or (
        (it.get("thickness_mm") or 100) if it.get("panel_kind") == "sandwich" else 0
    )
    core_dens = pr.get("core_density") or 100
    name_txt = str(it.get("profile_name") or "")
    core_label = (
        "玻璃丝棉" if "玻璃丝棉" in name_txt
        else ("PIR 硬泡" if "PIR" in name_txt else ("PU 聚氨酯" if "PU" in name_txt else "岩棉"))
    )
    return {
        "outer_t": outer_t,
        "inner_t": inner_t,
        "core_t": float(core_t or 0),
        "core_dens": core_dens,
        "core_label": core_label,
        "mat_name": "彩涂钢板",
        "color_line": str(prefs.get("color") or "暂按 RAL 9010（纯白色）"),
    }


def _bundle_capacity_per_40hq(it: dict) -> dict:
    t = max(10.0, float(it.get("core_thickness_mm") or it.get("thickness_mm") or 100))
    eff_w = max(0.25, float(it.get("width_mm") or 1000) / 1000.0)
    len_m = max(1.0, float(it.get("length_m") or 11.9))
    area_per_pc = eff_w * len_m
    len_bays = max(1, int(math.floor((12032.0 - 80.0 + 60.0) / (len_m * 1000.0 + 60.0))))
    cols = max(1, int(math.floor((2352.0 - 40.0 + 10.0) / max(eff_w * 1000.0 + 10.0, 200.0))))
    roof = _is_roof_item(it)
    pkind = str(it.get("panel_kind") or "")
    prule = str(it.get("pack_rule_code") or "")
    if pkind == "single" or prule.startswith("single"):
        cap_sqm = float(it.get("pack_cap_sqm") or (20000.0 / max(1.0, float(it.get("weight_kg_m2") or 5))))
        pcs_cap = max(20, int(math.floor(cap_sqm / area_per_pc)))
        return {
            "roof": False,
            "area_per_pc": area_per_pc,
            "pcs_per_40hq": pcs_cap,
            "pcs_per_col": math.ceil(pcs_cap / max(1, cols * len_bays)),
            "len_bays": len_bays,
            "cols": cols,
        }
    if roof:
        pcs_per_col = _ROOF_BUNDLE_MAP.get(int(round(t))) or max(6, int(math.floor((2400.0 + 42.0) / (t * 2.0 + 42.0))) * 2)
    else:
        pcs_per_col = max(6, int(math.floor(2400.0 / t)))
    pcs_vol = pcs_per_col * cols * len_bays
    unit_w = float(it.get("weight_kg_m2") or 0.0)
    pcs_wt = max(1, int(math.floor((26500.0 / unit_w) / area_per_pc))) if unit_w > 0 else pcs_vol
    return {
        "roof": roof,
        "area_per_pc": area_per_pc,
        "pcs_per_40hq": min(pcs_vol, pcs_wt),
        "pcs_per_col": pcs_per_col,
        "len_bays": len_bays,
        "cols": cols,
    }


def _compute_loading_plan(items: list[dict], is_en: bool) -> dict:
    panel_items = [x for x in (items or []) if x.get("profile_code") != "SMALL-ORDER-FEE" and float(x.get("qty_sqm") or 0) > 0]
    if not panel_items:
        return {"containers": [], "total_containers": 0, "total_sqm": 0.0, "roof_sqm": 0.0, "wall_sqm": 0.0, "len_m": 11.9, "eff_w": 1.0, "tail_mixed": None}
    containers: list[dict] = []
    leftovers: list[dict] = []
    roof_sqm = 0.0
    wall_sqm = 0.0

    for it in panel_items:
        cap = _bundle_capacity_per_40hq(it)
        qty = float(it.get("qty_sqm") or 0)
        label = (
            ("Roof Panel" if _is_roof_item(it) else ("Wall Panel" if _is_wall_item(it) else _en_panel_label(it, False)))
            if is_en else
            ("屋面板" if _is_roof_item(it) else ("墙面板" if _is_wall_item(it) else str(it.get("profile_name") or "")))
        )
        if _is_roof_item(it):
            roof_sqm += qty
        else:
            wall_sqm += qty

        full_sqm = cap["pcs_per_40hq"] * cap["area_per_pc"]
        full_count = int(math.floor((qty + 1e-6) / full_sqm))
        for _ in range(full_count):
            containers.append({
                "idx": len(containers) + 1,
                "label": label,
                "pcs_text": str(cap["pcs_per_40hq"]),
                "area_sqm": full_sqm,
                "area_text": _fmt_money(full_sqm),
                "parts": [{"label": label, "pcs": cap["pcs_per_40hq"], "area_sqm": full_sqm}],
            })
        rem_sqm = qty - full_count * full_sqm
        if rem_sqm > 0.5:
            leftovers.append({
                "label": label,
                "pcs": rem_sqm / cap["area_per_pc"],
                "area_sqm": rem_sqm,
                "full_sqm": full_sqm,
            })

    tail_mixed = None
    if leftovers:
        cur_bucket: list[dict] = []
        used_ratio = 0.0

        def _flush():
            nonlocal cur_bucket, used_ratio, tail_mixed
            if not cur_bucket:
                return
            area_sum = sum(x["area_sqm"] for x in cur_bucket)
            mixed = len(cur_bucket) > 1
            lbl = " + ".join(x["label"] for x in cur_bucket)
            prefix = "~ " if is_en else "约 "
            pcs_txt = prefix + " + ".join(str(max(1, int(round(x["pcs"])))) for x in cur_bucket)
            area_txt = (" + ".join(_fmt_money(x["area_sqm"]) for x in cur_bucket) + " = " + _fmt_money(area_sum)) if mixed else _fmt_money(area_sum)
            cont = {"idx": len(containers) + 1, "label": lbl, "pcs_text": pcs_txt, "area_sqm": area_sum, "area_text": area_txt, "parts": list(cur_bucket)}
            containers.append(cont)
            tail_mixed = cont
            cur_bucket = []
            used_ratio = 0.0

        for lf in leftovers:
            r = lf["area_sqm"] / max(1.0, lf["full_sqm"])
            if used_ratio > 0 and used_ratio + r > 1.03:
                _flush()
            cur_bucket.append(lf)
            used_ratio += r
        _flush()

    total_sqm = sum(float(x.get("qty_sqm") or 0) for x in panel_items)
    ref_it = panel_items[0]
    return {
        "containers": containers,
        "total_containers": len(containers),
        "total_sqm": total_sqm,
        "roof_sqm": roof_sqm,
        "wall_sqm": wall_sqm,
        "len_m": float(ref_it.get("length_m") or 11.9),
        "eff_w": float(ref_it.get("width_mm") or 1000) / 1000.0,
        "tail_mixed": tail_mixed or (containers[-1] if containers else None),
    }


def _build_drawing_xml(entries: list[dict]) -> str:
    """entries: [{id, name, rid, col, col_off, row, row_off, cx, cy}]"""
    anchors = []
    for e in entries:
        anchors.append(
            "<xdr:oneCellAnchor>"
            f'<xdr:from><xdr:col>{e["col"]}</xdr:col><xdr:colOff>{e["col_off"]}</xdr:colOff>'
            f'<xdr:row>{e["row"]}</xdr:row><xdr:rowOff>{e["row_off"]}</xdr:rowOff></xdr:from>'
            f'<xdr:ext cx="{e["cx"]}" cy="{e["cy"]}"/>'
            "<xdr:pic>"
            f'<xdr:nvPicPr><xdr:cNvPr id="{e["id"]}" name="{escape(e["name"])}"/><xdr:cNvPicPr><a:picLocks noChangeAspect="1"/></xdr:cNvPicPr></xdr:nvPicPr>'
            f'<xdr:blipFill><a:blip xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:embed="{e["rid"]}"/><a:stretch><a:fillRect/></a:stretch></xdr:blipFill>'
            '<xdr:spPr><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></xdr:spPr>'
            "</xdr:pic>"
            "<xdr:clientData/>"
            "</xdr:oneCellAnchor>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<xdr:wsDr xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" '
        'xmlns:a="http://schemas.openxmlformats.org/main">'
        '<!--placeholder-->'
        "</xdr:wsDr>"
    ).replace(
        'xmlns:a="http://schemas.openxmlformats.org/main"><!--placeholder-->',
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">' + "".join(anchors),
    )


def build_formal_quote_xlsx(quote_head: dict, items: list[dict], prefs: dict | None = None, lang: str = "zh") -> tuple[str, bytes]:
    """构建与官方三页式 PDF 1:1 对齐的 4-Sheet 可编辑正式报价单 (.xlsx)。"""
    q = quote_head or {}
    prefs = prefs or {}
    is_en = str(lang).lower() == "en"
    cur = str(q.get("currency") or "USD").upper()
    fx = max(0.01, float(q.get("fx_rate") or 7.1))
    qdate = datetime.now().strftime("%Y-%m-%d")
    qno = str(q.get("quote_no") or datetime.now().strftime("DW-%Y%m%d"))
    default_coating = str(prefs.get("coating") or "AZ100，涂层：PE")
    default_color = str(prefs.get("color") or "暂按 RAL 9010（纯白色）")
    contact = str(prefs.get("contact") or "Andrew Tang")
    raw_im_top = q.get("install_meta")
    if isinstance(raw_im_top, dict):
        im_top = raw_im_top
    else:
        try:
            im_top = json.loads(raw_im_top or q.get("install_meta_json") or "{}")
            if not isinstance(im_top, dict):
                im_top = {}
        except Exception:
            im_top = {}
    if prefs.get("packFeeCny") not in (None, ""):
        pack_fee_cny = float(prefs.get("packFeeCny"))
    elif q.get("pallet_per_box") not in (None, ""):
        pack_fee_cny = float(q.get("pallet_per_box"))
    elif im_top.get("pallet_per_box") not in (None, ""):
        pack_fee_cny = float(im_top.get("pallet_per_box"))
    else:
        pack_fee_cny = 4500.0
    include_packing_row = bool(prefs.get("includePackingRow", True))
    show_drawings = bool(prefs.get("showDrawings", True))
    show_loading = bool(prefs.get("showLoading", True))
    tot_style = 19 if cur == "CNY" else (20 if cur == "EUR" else 6)

    co_cn = "北京多维艾斯特国际工程技术有限公司"
    co_en = "Beijing Duowei EISPT International Project Technology Co., Ltd"
    co_addr = "Building No. 4, Block 8, 188 West Road, South 4th Ring Road, Fengtai District, Beijing, P.R. China"
    co_contact = "Tel: 0086-10-56305105  |  Fax: 0086-10-56305078  |  Mobile: +86 13706129109  |  Email: tangshizhang@duowei.net.cn"
    try:
        import commercial
        b = commercial.get_brand()
        co_cn = b.get("company_cn") or co_cn
        co_en = b.get("company_en") or co_en
        co_addr = b.get("company_addr") or co_addr
        co_contact = b.get("company_contact") or co_contact
    except Exception:
        pass

    logo_bytes = _resolve_logo_bytes()
    has_logo = bool(logo_bytes)
    load_plan = _compute_loading_plan(items or [], is_en)

    buckets: dict[str, list[dict]] = {"roof": [], "wall": [], "single": [], "other": [], "fee": []}
    for it in (items or []):
        buckets[_classify_item(it)].append(it)

    # ==================== Sheet 1: 正式报价单（镜像 PDF 第 1 页）====================
    s1 = _SheetBuilder([7, 20, 34, 18, 9, 12, 13, 15])

    # 抬头：A1:B4 等比放置 DUOWEI Logo，C1:H4 中英文抬头 + 地址 + 联系方式，底边粗深蓝线
    if is_en:
        r1 = s1.next_row([(1, "", 0, None), (2, "", 0, None), (3, co_en, 2, None)] + [(ci, "", 0, None) for ci in range(4, 9)], height=22)
        r2 = s1.next_row([(1, "", 0, None), (2, "", 0, None), (3, co_addr, 12, None)] + [(ci, "", 0, None) for ci in range(4, 9)], height=16)
        r3 = s1.next_row([(1, "", 0, None), (2, "", 0, None), (3, co_contact, 12, None)] + [(ci, "", 0, None) for ci in range(4, 9)], height=16)
        r4 = s1.next_row([(1, "", 30, None), (2, "", 30, None)] + [(ci, "", 13, None) for ci in range(3, 9)], height=8)
    else:
        r1 = s1.next_row([(1, "", 0, None), (2, "", 0, None), (3, co_cn, 2, None)] + [(ci, "", 0, None) for ci in range(4, 9)], height=22)
        r2 = s1.next_row([(1, "", 0, None), (2, "", 0, None), (3, co_en, 11, None)] + [(ci, "", 0, None) for ci in range(4, 9)], height=17)
        r3 = s1.next_row([(1, "", 0, None), (2, "", 0, None), (3, co_addr, 12, None)] + [(ci, "", 0, None) for ci in range(4, 9)], height=15)
        r4 = s1.next_row([(1, "", 30, None), (2, "", 30, None), (3, co_contact, 13, None)] + [(ci, "", 13, None) for ci in range(4, 9)], height=16)
    s1.merge(1, r1, 2, r4)
    for rr in (r1, r2, r3, r4):
        s1.merge(3, rr, 8, rr)
    s1.empty_row(8)

    default_zh_title = str(prefs.get("docTitle") or (
        "岩棉夹芯板报价单" if (load_plan["roof_sqm"] + load_plan["wall_sqm"] > 0 and not buckets["single"]) else "金属围护系统报价单"
    ))
    rt = s1.next_row([(1, "PROJECT QUOTATION" if is_en else default_zh_title, 14, None)] + [(ci, "", 14, None) for ci in range(2, 9)], height=30)
    s1.merge(1, rt, 8, rt)
    rsub = s1.next_row([(1, "COMMERCIAL OFFER SHEET" if is_en else "QUOTATION", 15, None)] + [(ci, "", 15, None) for ci in range(2, 9)], height=16)
    s1.merge(1, rsub, 8, rsub)
    s1.empty_row(8)

    trade_label = (
        f"{q.get('incoterm') or 'EXW'} {q.get('port') or 'Factory / Tianjin'} ({cur})"
        if is_en else
        (f"{q.get('incoterm') or 'EXW'}（工厂交货），人民币含税价" if cur == "CNY" else f"{q.get('incoterm') or 'FOB'} {q.get('port') or 'Tianjin'} ({cur})")
    )
    en_proj_sum = (
        f"Insulated Sandwich Panels ({'Roof' if load_plan['roof_sqm'] > 0 else ''}{' + ' if (load_plan['roof_sqm'] > 0 and load_plan['wall_sqm'] > 0) else ''}{'Wall' if load_plan['wall_sqm'] > 0 else ''})"
        if (load_plan["roof_sqm"] > 0 or load_plan["wall_sqm"] > 0) else "Metal Building Cladding System"
    )
    first_pname = str((items[0].get("profile_name") if items else "") or "金属围护板材")
    proj_summary = en_proj_sum if is_en else (str(q.get("title") or "").strip() or (first_pname + (f" 等 {len(items)} 项" if len(items) > 1 else "")))

    rm1 = s1.next_row([
        (1, "Customer" if is_en else "客户名称", 10, None), (2, "", 10, None),
        (3, q.get("customer_name") or ("Valued Client" if is_en else "待填客户"), 0, None), (4, "", 0, None),
        (5, "Date" if is_en else "报价日期", 10, None),
        (6, qdate, 0, None), (7, "", 0, None), (8, "", 0, None),
    ], height=22)
    s1.merge(1, rm1, 2, rm1); s1.merge(3, rm1, 4, rm1); s1.merge(6, rm1, 8, rm1)
    rm2 = s1.next_row([
        (1, "Trade Term" if is_en else "报价方式", 10, None), (2, "", 10, None),
        (3, trade_label, 0, None), (4, "", 0, None),
        (5, "Quote No." if is_en else "报价编号", 10, None),
        (6, qno, 0, None), (7, "", 0, None), (8, "", 0, None),
    ], height=22)
    s1.merge(1, rm2, 2, rm2); s1.merge(3, rm2, 4, rm2); s1.merge(6, rm2, 8, rm2)
    rm3 = s1.next_row([
        (1, "Project" if is_en else "项目内容", 10, None), (2, "", 10, None),
        (3, proj_summary, 0, None), (4, "", 0, None),
        (5, "Contact" if is_en else "报价联系人", 10, None),
        (6, contact, 0, None), (7, "", 0, None), (8, "", 0, None),
    ], height=22)
    s1.merge(1, rm3, 2, rm3); s1.merge(3, rm3, 4, rm3); s1.merge(6, rm3, 8, rm3)
    s1.empty_row(8)

    price_hdr = f"Unit Price\n({cur})" if is_en else ("含税单价\n(元)" if cur == "CNY" else f"报价单价\n({cur})")
    amt_hdr = f"Amount\n({cur})" if is_en else ("含税金额\n(元)" if cur == "CNY" else f"报价金额\n({cur})")
    hdr_s1 = (
        ["No.", "Item", "Specification", "Coating", "Unit", "Qty", price_hdr, amt_hdr]
        if is_en else
        ["序号", "项目名称", "规格、型号", "镀层 / 涂层", "单位", "数量", price_hdr, amt_hdr]
    )
    s1.next_row([(i, h, 1, None) for i, h in enumerate(hdr_s1, 1)], height=30)

    group_defs = [
        ("roof", "屋面板", "Roof Panels"),
        ("wall", "墙面板", "Wall Panels"),
        ("single", "单层压型板与楼承板", "Single Corrugated & Decking Panels"),
        ("other", "夹芯及幕墙板材", "Cladding & Curtain Panels"),
    ]
    cn_nums = ["一", "二", "三", "四", "五"]
    grp_seq = 0
    sub_refs: list[str] = []
    grand_total_val = 0.0

    for gk, zh_t, en_t in group_defs:
        arr = buckets[gk]
        if not arr:
            continue
        gtitle = f"Section {grp_seq + 1}: {en_t}" if is_en else f"{cn_nums[grp_seq]}、{zh_t}"
        grp_seq += 1
        rg = s1.next_row([(1, gtitle, 3, None)] + [(ci, "", 3, None) for ci in range(2, 9)], height=22)
        s1.merge(1, rg, 8, rg)
        start_r = s1.cur_row + 1
        g_sum = 0.0
        for idx, it in enumerate(arr, 1):
            qty = round(float(it.get("qty_sqm") or 0), 2)
            up = round(float(it.get("unit_price_fx") or 0), 2)
            amt = round(qty * up, 2)
            g_sum += amt
            coat_spec, _ = _item_coating(it, default_coating)
            sp = _parse_item_specs(it, prefs)
            item_title = _en_panel_label(it, True) if is_en else str(it.get("profile_name") or it.get("profile_code") or "")
            is_sw = (it.get("panel_kind") == "sandwich" or sp["core_t"] >= 40)
            if is_sw:
                if is_en:
                    clean_color_en = re.sub(r"^暂按\s*|（.*?）", "", sp["color_line"])
                    spec_text = (
                        f"Outer: {sp['outer_t']} mm color-coated steel\n"
                        f"Color: {clean_color_en}\n"
                        f"Inner: {sp['inner_t']} mm steel\n"
                        f"Core: {_en_core_word(sp['core_label'])} {sp['core_dens']} kg/m³"
                    )
                else:
                    spec_text = (
                        f"外板：{sp['outer_t']} mm {sp['mat_name']}\n"
                        f"外板颜色：{sp['color_line']}\n"
                        f"内板：{sp['inner_t']} mm 钢板\n"
                        f"芯材：{sp['core_label']} {sp['core_dens']} kg/m³（暂定）"
                    )
                row_h = 62.0
            else:
                spec_text = str(it.get("spec_summary") or f"{it.get('thickness_mm') or ''}mm")
                row_h = 28.0 if len(spec_text) > 28 else 22.0
            pr_obj = it.get("params") if isinstance(it.get("params"), dict) else {}
            unit_lbl = str(pr_obj.get("unit") or ("sqm" if is_en else "㎡"))
            rn = s1.cur_row + 1
            s1.next_row([
                (1, idx, 7, None),
                (2, item_title, 0, None),
                (3, spec_text, 23, None),
                (4, coat_spec, 7, None),
                (5, unit_lbl, 7, None),
                (6, qty, 5, None),
                (7, up, 5, None),
                (8, amt, 4, f"ROUND(F{rn}*G{rn},2)"),
            ], height=row_h)
        end_r = s1.cur_row
        rs = s1.next_row(
            [(1, "Subtotal" if is_en else "小计", 16, None)] + [(ci, "", 16, None) for ci in range(2, 8)] +
            [(8, round(g_sum, 2), 17, f"SUM(H{start_r}:H{end_r})")],
            height=21,
        )
        s1.merge(1, rs, 7, rs)
        sub_refs.append(f"H{rs}")
        grand_total_val += round(g_sum, 2)

    # 包装与交付组（与 PDF 第 1 页保持 1:1 计费口径）
    extras: list[tuple[str, str, str, str, float, float]] = []
    auto_pack_cnt = load_plan["total_containers"]
    pallet_cny = float(q.get("pallet_fee_total") or 0)
    raw_im = q.get("install_meta")
    if isinstance(raw_im, dict):
        im = raw_im
    else:
        try:
            im = json.loads(raw_im or q.get("install_meta_json") or "{}")
            if not isinstance(im, dict):
                im = {}
        except Exception:
            im = {}
    freight_per_box = float(q.get("freight_per_box") or im.get("freight_per_box") or 0)
    freight_cnt = int(round(float(q.get("freight_containers") or im.get("freight_containers") or auto_pack_cnt or 0)))
    pack_cnt = int(round(float(q.get("freight_containers") or im.get("pallet_containers") or im.get("freight_containers") or auto_pack_cnt or 0)))
    freight_val = float(q.get("freight_total") or (freight_per_box * freight_cnt if freight_per_box > 0 else 0) or 0)
    install_usd = float(q.get("install_fee_usd") or 0)
    if include_packing_row and pack_cnt > 0 and pack_fee_cny > 0:
        p_up = round(pack_fee_cny if cur == "CNY" else (pack_fee_cny / fx), 2)
        extras.append((
            "Steel Pallet Packing" if is_en else "钢托盘包装",
            f"Charged by 40HQ mixed loading plan ({pack_cnt} x 40HQ)" if is_en else "按 40HQ 混装方案计费",
            "-",
            "CNTR" if is_en else "柜",
            float(pack_cnt),
            p_up,
        ))
    elif pallet_cny > 0:
        m_up = round(pallet_cny if cur == "CNY" else (pallet_cny / fx), 2)
        extras.append((
            "Steel Pallet Packing" if is_en else "钢托盘包装",
            "Export steel pallet packing" if is_en else "出口钢托盘包装",
            "-",
            "Lot" if is_en else "项",
            1.0,
            m_up,
        ))
    for f_it in buckets["fee"]:
        pr_obj = f_it.get("params") if isinstance(f_it.get("params"), dict) else {}
        extras.append((
            str(f_it.get("profile_name") or ""),
            str(f_it.get("spec_summary") or ""),
            "-",
            str(pr_obj.get("unit") or ("Lot" if is_en else "项")),
            round(float(f_it.get("qty_sqm") or 1), 2),
            round(float(f_it.get("unit_price_fx") or 0), 2),
        ))
    if freight_per_box > 0 and freight_cnt > 0:
        extras.append((
            "Ocean Freight (40HQ)" if is_en else "国际海运费 (40HQ)",
            (f"{q.get('incoterm') or 'CIF'} {q.get('port') or ''} · Per 40HQ container" if is_en
             else f"{q.get('incoterm') or 'CIF'} {q.get('port') or ''} · 按 40HQ 集装箱计费"),
            "-",
            "40HQ" if is_en else "箱(40HQ)",
            float(freight_cnt),
            round(freight_per_box, 2),
        ))
    elif freight_val > 0:
        extras.append((
            "Ocean Freight" if is_en else "国际海运费",
            f"{q.get('incoterm') or 'CIF'} {q.get('port') or ''}",
            "-",
            "Lot" if is_en else "票",
            1.0,
            round(freight_val, 2),
        ))
    if install_usd > 0:
        i_up = round(install_usd * fx if cur == "CNY" else install_usd, 2)
        extras.append((
            "Installation Supervision" if is_en else "海外安装指导费",
            "Technical supervision package" if is_en else "工程师现场安装指导服务",
            "-",
            "Lot" if is_en else "项",
            1.0,
            i_up,
        ))

    if extras:
        gtitle = f"Section {grp_seq + 1}: Packing & Logistics" if is_en else f"{cn_nums[min(4, grp_seq)]}、包装与交付"
        rg = s1.next_row([(1, gtitle, 3, None)] + [(ci, "", 3, None) for ci in range(2, 9)], height=22)
        s1.merge(1, rg, 8, rg)
        es = s1.cur_row + 1
        e_sum = 0.0
        for idx, (nm, sp_txt, ct, un, qt, up) in enumerate(extras, 1):
            rn = s1.cur_row + 1
            amt = round(qt * up, 2)
            e_sum += amt
            s1.next_row([
                (1, idx, 7, None), (2, nm, 0, None), (3, sp_txt, 23, None), (4, ct, 7, None), (5, un, 7, None),
                (6, qt, 5, None), (7, up, 5, None), (8, amt, 4, f"ROUND(F{rn}*G{rn},2)"),
            ], height=22)
        ee = s1.cur_row
        rs = s1.next_row(
            [(1, "Subtotal" if is_en else "小计", 16, None)] + [(ci, "", 16, None) for ci in range(2, 8)] +
            [(8, round(e_sum, 2), 17, f"SUM(H{es}:H{ee})")],
            height=21,
        )
        s1.merge(1, rs, 7, rs)
        sub_refs.append(f"H{rs}")
        grand_total_val += round(e_sum, 2)

    tot_lbl = f"Grand Total ({cur})" if is_en else ("含税总价（人民币 CNY）" if cur == "CNY" else f"报价总计（{cur}）")
    tot_formula = "+".join(sub_refs) if sub_refs else "0"
    r_tot = s1.next_row(
        [(1, tot_lbl, 18, None)] + [(ci, "", 18, None) for ci in range(2, 8)] +
        [(8, round(grand_total_val, 2), tot_style, tot_formula)],
        height=28,
    )
    s1.merge(1, r_tot, 7, r_tot)
    s1.empty_row(10)

    # 完整 7 条报价备注（与 PDF 第 1 页逐条对齐）
    clean_coat_en = default_coating.replace("，涂层：", ", Coating: ")
    clean_color_en = re.sub(r"^暂按\s*", "", default_color).replace("（纯白色）", " (Pure White)")
    notes = (
        [
            f"1. Scope of supply covers the cladding panels and export steel pallet packing listed above. Total panel area: {_fmt_money(load_plan['total_sqm'])} sqm.",
            f"2. Coating & color per specification ({clean_coat_en}, {clean_color_en}), subject to final confirmed color sample.",
            f"3. Reference panel length {load_plan['len_m']} m, effective width {load_plan['eff_w']:.1f} m. Final invoicing subject to shop drawing take-off.",
            f"4. Price basis: {q.get('incoterm') or 'FOB'} {q.get('port') or ''} in {cur}. Validity: {q.get('valid_days') or 15} days.",
            "5. Delivery schedule and payment terms to be mutually confirmed in formal sales contract.",
            (f"6. Container packing calculated for {auto_pack_cnt} x 40HQ containers; see Sheet 3 Loading Blueprint." if (show_loading and auto_pack_cnt) else "6. Packing & loading schedule subject to final shipping arrangement."),
            ("7. Profile cross-section renderings and specs attached in Sheet 2 Appendix." if show_drawings else "7. Profile drawings available upon request."),
        ]
        if is_en else
        [
            f"1. 供货范围为上述板材及钢托盘包装。板材面积合计 {_fmt_money(load_plan['total_sqm'])} ㎡。",
            f"2. 外板均按 {default_coating}，颜色 {default_color}，以双方确认色板为准。",
            f"3. 板长 {load_plan['len_m']} m，有效宽度 {load_plan['eff_w']:.1f} m。最终排板及结算面积以确认清单为准。",
            (f"4. 本报价为人民币 {q.get('incoterm') or 'EXW'} 含税价（含 13% 增值税），运费另议。" if cur == "CNY" else f"4. 本报价按 {q.get('incoterm') or 'FOB'} {q.get('port') or ''} 计价（币种 {cur}，有效期 {q.get('valid_days') or 15} 天）。"),
            "5. 提货地点、交期及付款条件由双方在正式合同中另行确认。",
            (f"6. 包装按 {auto_pack_cnt} × 40HQ 计价" + (f"，第 {load_plan['tail_mixed']['idx']} 柜混装多种板材" if (load_plan["tail_mixed"] and len(load_plan["tail_mixed"]["parts"]) > 1) else "") + "。装柜清单详见「附页2-40HQ装柜方案」。" if (show_loading and auto_pack_cnt) else "6. 装柜明细与包装方案以实际发运安排为准。"),
            ("7. 板材 3D 渲染图与详细技术参数见「附页1-板型图」。" if show_drawings else "7. 板材详细板型断面图可随时从工作台板型库导出。"),
        ]
    )
    rh = s1.next_row([(1, "Remarks" if is_en else "报价备注", 21, None)] + [(ci, "", 21, None) for ci in range(2, 9)], height=20)
    s1.merge(1, rh, 8, rh)
    for ln in notes:
        rr = s1.next_row([(1, ln, 22, None)] + [(ci, "", 22, None) for ci in range(2, 9)], height=17)
        s1.merge(1, rr, 8, rr)

    # ==================== Sheet 2: 附页1-板型图（镜像 PDF 第 2 页）====================
    s2 = _SheetBuilder([14, 16, 16, 16, 18, 18])
    s2_title = "Appendix 1: Profile Drawings & Specifications" if is_en else "附页 1：板型图与技术规格明细"
    r2t = s2.next_row([(1, s2_title, 27, None)] + [(ci, "", 27, None) for ci in range(2, 7)], height=28)
    s2.merge(1, r2t, 6, r2t)
    r2s = s2.next_row([(1, f"{qno} · {q.get('customer_name') or ''} · {qdate}", 28, None)] + [(ci, "", 28, None) for ci in range(2, 7)], height=18)
    s2.merge(1, r2s, 6, r2s)
    s2.empty_row(8)

    s2_media: list[tuple[str, bytes]] = []
    s2_anchors: list[dict] = []
    seen_prof: set[str] = set()
    fig_idx = 0
    for it in (items or []):
        pcode = str(it.get("profile_code") or "")
        if pcode == "SMALL-ORDER-FEE" or re.match(r"^(STEEL|CLAD|OPEN)-", pcode):
            continue
        shape_hint = (
            "sandwich_roof" if (_is_roof_item(it) and (it.get("panel_kind") == "sandwich" or float(it.get("core_thickness_mm") or 0) >= 40))
            else ("sandwich_wall_flat" if (_is_wall_item(it) and (it.get("panel_kind") == "sandwich" or float(it.get("core_thickness_mm") or 0) >= 40)) else "")
        )
        dedup_k = f"{pcode}_{shape_hint}"
        if dedup_k in seen_prof:
            continue
        seen_prof.add(dedup_k)
        fig_idx += 1

        caption = (
            ("Roof Sandwich Panel — Type I Profile" if shape_hint == "sandwich_roof" else ("Wall Sandwich Panel — Concealed Flat Type I" if shape_hint == "sandwich_wall_flat" else f"{_en_panel_label(it, True)} Cross-Section"))
            if is_en else
            ("屋面夹芯板 I 型板型图" if shape_hint == "sandwich_roof" else ("墙面夹芯板暗钉 I 型板型图（纯平）" if shape_hint == "sandwich_wall_flat" else str(it.get("profile_name") or "板型断面图")))
        )
        rh2 = s2.next_row([(1, (f"Fig. {fig_idx}  {caption}" if is_en else f"附图 {fig_idx}  {caption}"), 3, None)] + [(ci, "", 3, None) for ci in range(2, 7)], height=22)
        s2.merge(1, rh2, 6, rh2)

        sp = _parse_item_specs(it, prefs)
        coat_spec, _ = _item_coating(it, default_coating)
        # 尝试查找官方渲染图并转为 PNG 内嵌
        img_file = ""
        if shape_hint == "sandwich_roof":
            img_file = "sw_roof_1.webp"
        elif _truss_data and pcode in _truss_data.PROFILE_RENDER_ASSETS:
            img_file = str(_truss_data.PROFILE_RENDER_ASSETS[pcode].get("primary") or "")
        elif shape_hint == "sandwich_wall_flat":
            img_file = "sw_pu_2side.webp"
        png_info = _load_render_png(img_file)

        row_spec_start = s2.cur_row + 1
        spec_pairs = [
            ("Profile Code" if is_en else "版型编码", pcode or "-"),
            ("Effective Width / Length" if is_en else "有效宽 / 板长", f"{it.get('width_mm') or 1000} mm / {it.get('length_m') or 6.0} m"),
            ("Thickness / Core" if is_en else "板厚 / 芯材", f"外板 {sp['outer_t']}mm · 内板 {sp['inner_t']}mm · 芯材 {sp['core_t']:g}mm" if sp["core_t"] >= 40 else f"{it.get('thickness_mm') or 0.5} mm"),
            ("Substrate & Coating" if is_en else "镀层 / 涂层", coat_spec),
            ("Unit Weight" if is_en else "单重 / 数量", f"{float(it.get('weight_kg_m2') or 0):.2f} kg/㎡  ·  {_fmt_money(it.get('qty_sqm') or 0)} ㎡"),
        ]
        for k_lbl, v_txt in spec_pairs:
            rr = s2.next_row([
                (1, "", 0, None), (2, "", 0, None), (3, "", 0, None),
                (4, k_lbl, 10, None), (5, v_txt, 0, None), (6, "", 0, None),
            ], height=24)
            s2.merge(5, rr, 6, rr)
        row_spec_end = s2.cur_row
        s2.merge(1, row_spec_start, 3, row_spec_end)

        if png_info:
            pbytes, pw, ph = png_info
            m_idx = len(s2_media) + 2  # image1.png 留给 Sheet 1 Logo
            fname_img = f"image{m_idx}.png"
            s2_media.append((fname_img, pbytes))
            cx, cy = _fit_emu(pw, ph, 310, 145)
            s2_anchors.append({
                "id": 10 + m_idx,
                "name": f"Profile {fig_idx}",
                "rid": f"rId{len(s2_media)}",
                "col": 0,
                "col_off": 95250,
                "row": row_spec_start - 1,
                "row_off": 65000,
                "cx": cx,
                "cy": cy,
            })
        s2.empty_row(12)

    if fig_idx == 0:
        r_empty = s2.next_row([(1, "当前报价单暂无板型断面图条目。", 9, None)] + [(ci, "", 9, None) for ci in range(2, 7)], height=24)
        s2.merge(1, r_empty, 6, r_empty)

    # ==================== Sheet 3: 附页2-40HQ装柜方案（A4 横版，镜像 PDF 第 3 页）====================
    s3 = _SheetBuilder([12, 30, 16, 18, 18, 22])
    bp_title = "40HQ Container Loading Blueprint & Schedule" if is_en else "40HQ 装柜示意图与配载清单"
    r3t = s3.next_row([(1, bp_title, 27, None)] + [(ci, "", 27, None) for ci in range(2, 7)], height=28)
    s3.merge(1, r3t, 6, r3t)
    bp_sub = (
        f"{q.get('customer_name') or 'Project'} · Panel L {load_plan['len_m']:.2f} m · Total {load_plan['total_containers']} x 40HQ"
        if is_en else
        f"{q.get('customer_name') or '客户项目'} · 板长 {load_plan['len_m']:.2f} m · 共 {load_plan['total_containers']} × 40HQ"
    )
    r3s = s3.next_row([(1, bp_sub, 28, None)] + [(ci, "", 28, None) for ci in range(2, 7)], height=18)
    s3.merge(1, r3s, 6, r3s)
    s3.empty_row(8)

    r3g1 = s3.next_row([(1, "1. Container Loading Schedule" if is_en else "一、装柜清单", 3, None)] + [(ci, "", 3, None) for ci in range(2, 7)], height=22)
    s3.merge(1, r3g1, 6, r3g1)
    s3.next_row([
        (1, "No." if is_en else "柜号", 1, None),
        (2, "Cargo" if is_en else "装载内容", 1, None),
        (3, "", 1, None),
        (4, "Pcs" if is_en else "张数", 1, None),
        (5, "Area (sqm)" if is_en else "面积（㎡）", 1, None),
        (6, "", 1, None),
    ], height=23)
    s3.merge(2, s3.cur_row, 3, s3.cur_row)
    s3.merge(5, s3.cur_row, 6, s3.cur_row)
    if load_plan["containers"]:
        for ct in load_plan["containers"]:
            rr = s3.next_row([
                (1, ct["idx"], 7, None),
                (2, ct["label"], 0, None),
                (3, "", 0, None),
                (4, ct["pcs_text"], 7, None),
                (5, ct["area_text"], 4, None),
                (6, "", 4, None),
            ], height=20)
            s3.merge(2, rr, 3, rr)
            s3.merge(5, rr, 6, rr)
        bp_tot_sum = (
            (f"Roof {_fmt_money(load_plan['roof_sqm'])} sqm / Wall {_fmt_money(load_plan['wall_sqm'])} sqm" if (load_plan["roof_sqm"] > 0 and load_plan["wall_sqm"] > 0) else proj_summary)
            if is_en else
            (f"屋面板 {_fmt_money(load_plan['roof_sqm'])} ㎡ / 墙面板 {_fmt_money(load_plan['wall_sqm'])} ㎡" if (load_plan["roof_sqm"] > 0 and load_plan["wall_sqm"] > 0) else proj_summary)
        )
        rt3 = s3.next_row([
            (1, "Total" if is_en else "合计", 16, None),
            (2, bp_tot_sum, 16, None), (3, "", 16, None),
            (4, "—", 7, None),
            (5, round(load_plan["total_sqm"], 2), 17, None), (6, "", 17, None),
        ], height=22)
        s3.merge(2, rt3, 3, rt3)
        s3.merge(5, rt3, 6, rt3)
    s3.empty_row(8)

    r3g2 = s3.next_row([(1, "2. Loading Notes" if is_en else "二、装柜与尺寸说明", 3, None)] + [(ci, "", 3, None) for ci in range(2, 7)], height=22)
    s3.merge(1, r3g2, 6, r3g2)
    tail_idx = load_plan["tail_mixed"]["idx"] if load_plan["tail_mixed"] else load_plan["total_containers"]
    exp_notes = (
        [
            f"1. Panel length {load_plan['len_m']:.2f} m, effective width {load_plan['eff_w']:.1f} m; each panel equals {load_plan['len_m'] * load_plan['eff_w']:.2f} sqm.",
            (f"2. Containers 1–{load_plan['total_containers'] - 1} are dedicated by panel type; Container #{tail_idx} is loaded in dual parallel columns." if load_plan["total_containers"] > 1 else "2. All cargo loaded into 1 x 40HQ in dual parallel columns."),
            "3. Sheet counts in the mixed tail container are area-converted and subject to final factory cutting list.",
            "4. Inner 40HQ dimensions referenced at 12032 x 2340 x 2597 mm; verify against actual container prior to stuffing.",
            "5. Stack heights are estimated values including steel pallets and corner protectors; verify stacking & lashing on site.",
        ]
        if is_en else
        [
            f"1. 板长 {load_plan['len_m']:.2f} m，有效宽度 {load_plan['eff_w']:.1f} m，每张折合 {load_plan['len_m'] * load_plan['eff_w']:.2f} ㎡。",
            (f"2. 第 1–{load_plan['total_containers'] - 1} 柜按板型整柜分装；第 {tail_idx} 柜两列并排配载。" if load_plan["total_containers"] > 1 else "2. 全部货物共装入 1 × 40HQ，两列并排配载。"),
            "3. 尾柜张数按面积折算，最终以工厂实际下料清单为准。",
            "4. 柜内尺寸按 40HQ 常用参考值（12032×2340×2597 mm）取用，装柜前按实际柜型复核。",
            "5. 堆高为估算值；包件含钢托盘及护角，装柜前由工厂实测确认，并确认叠放顺序、支承及加固方式。",
        ]
    )
    for ln in exp_notes:
        rr = s3.next_row([(1, ln, 22, None)] + [(ci, "", 22, None) for ci in range(2, 7)], height=17)
        s3.merge(1, rr, 6, rr)
    s3.empty_row(8)

    r3g3 = s3.next_row([(1, "3. Weight & Payload Check" if is_en else "三、产品重量与核载复核（可编辑）", 3, None)] + [(ci, "", 3, None) for ci in range(2, 7)], height=22)
    s3.merge(1, r3g3, 6, r3g3)
    s3.next_row([(i, h, 1, None) for i, h in enumerate(
        ["Code", "Item", "Qty (sqm)", "Weight (kg/m²)", "Total (kg)", "Est. 40HQ (by 20t)"]
        if is_en else
        ["版型编码", "产品名称", "数量(㎡)", "单重(kg/㎡)", "总重(kg)", "按 20t 折算柜数"],
        1,
    )], height=23)
    w_start = s3.cur_row + 1
    for it in (items or []):
        qty = round(float(it.get("qty_sqm") or 0), 2)
        wt = round(float(it.get("weight_kg_m2") or 0), 2)
        rn = s3.cur_row + 1
        s3.next_row([
            (1, it.get("profile_code") or "", 0, None),
            (2, it.get("profile_name") or "", 0, None),
            (3, qty, 5, None),
            (4, wt, 4, None),
            (5, round(qty * wt, 1), 4, f"ROUND(C{rn}*D{rn},1)"),
            (6, round(qty * wt / 20000.0, 2), 4, f"ROUND(E{rn}/20000,2)"),
        ], height=20)
    w_end = max(w_start, s3.cur_row)
    s3.next_row([
        (1, "Total" if is_en else "合计", 16, None), (2, "", 16, None),
        (3, 0, 17, f"SUM(C{w_start}:C{w_end})"), (4, "", 17, None),
        (5, 0, 17, f"SUM(E{w_start}:E{w_end})"),
        (6, 0, 17, f"ROUNDUP(SUM(F{w_start}:F{w_end}),0)"),
    ], height=22)
    s3.empty_row(10)

    # 工程图框签字栏（对齐 PDF 第 3 页 .qt-tb）
    len_mm = int(round(load_plan["len_m"] * 1000))
    tb1 = s3.next_row([
        (1, (co_en if is_en else f"{co_cn}\n{co_en}"), 26, None), (2, "", 26, None),
        (3, "Project" if is_en else "工程名称", 26, None),
        (4, f"{q.get('customer_name') or ''} {proj_summary}".strip(), 25, None), (5, "", 25, None), (6, "", 25, None),
    ], height=20)
    s3.merge(4, tb1, 6, tb1)
    tb2 = s3.next_row([
        (1, "", 26, None), (2, "", 26, None),
        (3, "Drawing" if is_en else "图 名", 26, None),
        (4, "40HQ Loading Blueprint" if is_en else "40HQ 装柜示意图", 25, None), (5, "", 25, None), (6, "", 25, None),
    ], height=20)
    s3.merge(4, tb2, 6, tb2)
    tb3 = s3.next_row([
        (1, "", 26, None), (2, "", 26, None),
        (3, "Dwg No." if is_en else "图 号", 26, None),
        (4, f"{qno}-ZG-01", 25, None), (5, "", 25, None), (6, "", 25, None),
    ], height=19)
    s3.merge(4, tb3, 6, tb3)
    tb4 = s3.next_row([
        (1, "", 26, None), (2, "", 26, None),
        (3, "Scale" if is_en else "比 例", 26, None),
        (4, f"Schematic (L={len_mm}mm)" if is_en else f"示意 (L={len_mm}mm)", 25, None), (5, "", 25, None), (6, "", 25, None),
    ], height=19)
    s3.merge(4, tb4, 6, tb4)
    tb5 = s3.next_row([
        (1, "", 26, None), (2, "", 26, None),
        (3, "Date / By" if is_en else "日期/编制", 26, None),
        (4, f"{qdate} · {contact}", 25, None), (5, "", 25, None), (6, "", 25, None),
    ], height=19)
    s3.merge(4, tb5, 6, tb5)
    s3.merge(1, tb1, 2, tb5)

    # ==================== Sheet 4: 成本、退税与双口径毛利核算（内部可编辑表，绝不外泄至 Sheet 1）====================
    import quotation as _qt_mod
    im_meta = q.get("install_meta") if isinstance(q.get("install_meta"), dict) else {}
    tax_cfg = q.get("tax_rebate") if isinstance(q.get("tax_rebate"), dict) else (
        im_meta.get("tax_rebate") if isinstance(im_meta.get("tax_rebate"), dict) else {}
    )
    tax_res = _qt_mod.calc_quote_tax_rebate(items or [], cur, fx, tax_cfg)
    tax_lines = tax_res.get("lines") or []
    vat_rate = float(tax_res.get("vat_rate") or 0.13)
    sur_rate = float(tax_res.get("surcharge_rate") or 0.12)
    is_factory = tax_res.get("enterprise_type") == "factory"
    tax_on = bool(tax_res.get("enabled"))

    s4 = _SheetBuilder([16, 24, 20, 12, 10, 13, 13, 8, 14, 14, 14, 10, 10, 14, 14, 12])
    s4_hdr = [
        "版型编码", "项目名称", "镀层与涂层", "涂层加价(¥/t)", "数量", "含税成本(CNY)",
        f"对外单价({cur})", "汇率", "折合含税售价(CNY)", "成本合计(CNY)", "报价合计(CNY)",
        "不含退税毛利", "退税率", "预计退税(CNY)", "不退税税负(CNY)", "含退税毛利率",
    ]
    s4.next_row([(i, h, 1, None) for i, h in enumerate(s4_hdr, 1)], height=28)
    s4_start = s4.cur_row + 1
    for idx_i, it in enumerate(items or []):
        qty = round(float(it.get("qty_sqm") or 0), 2)
        cny_cost = round(float(it.get("unit_cost_cny") or 0), 2)
        up_fx = round(float(it.get("unit_price_fx") or 0), 2)
        coat_spec, coat_sur = _item_coating(it, default_coating)
        tln = tax_lines[idx_i] if idx_i < len(tax_lines) else {}
        r_rate = float(tln.get("rebate_rate") or 0.0)
        reb_val = float(tln.get("rebate_cny") or 0.0)
        vat_sur_val = round(float(tln.get("vat_cny") or 0.0) + float(tln.get("surcharge_cny") or 0.0), 2)
        rn = s4.cur_row + 1
        sale_cny = round(up_fx * fx, 2)
        cost_sum = round(qty * cny_cost, 2)
        sale_sum = round(qty * sale_cny, 2)
        m_no_val = round((sale_sum - cost_sum - vat_sur_val) / sale_sum, 4) if sale_sum > 0 else 0.0
        m_with_val = round((sale_sum - cost_sum - vat_sur_val + reb_val) / sale_sum, 4) if sale_sum > 0 else 0.0
        if tax_on:
            reb_formula = (
                f"IF(M{rn}>0,ROUND(K{rn}*M{rn},2),0)"
                if is_factory
                else f"IF(M{rn}>0,ROUND(J{rn}/(1+{vat_rate:.4f})*M{rn},2),0)"
            )
            vat_formula = f"IF(M{rn}>0,0,ROUND(MAX(0,(K{rn}-J{rn})/(1+{vat_rate:.4f})*{vat_rate:.4f})*(1+{sur_rate:.4f}),2))"
        else:
            reb_formula = "0"
            vat_formula = "0"
        s4.next_row([
            (1, it.get("profile_code") or "", 0, None),
            (2, it.get("profile_name") or "", 0, None),
            (3, coat_spec, 0, None),
            (4, round(coat_sur, 1), 4, None),
            (5, qty, 5, None),
            (6, cny_cost, 5, None),
            (7, up_fx, 5, None),
            (8, fx, 4, None),
            (9, sale_cny, 4, f"ROUND(G{rn}*H{rn},2)"),
            (10, cost_sum, 4, f"ROUND(E{rn}*F{rn},2)"),
            (11, sale_sum, 4, f"ROUND(E{rn}*I{rn},2)"),
            (12, m_no_val, 8, f"IF(K{rn}>0,(K{rn}-J{rn}-O{rn})/K{rn},0)"),
            (13, r_rate, 8, None),
            (14, reb_val, 4, reb_formula),
            (15, vat_sur_val, 4, vat_formula),
            (16, m_with_val, 8, f"IF(K{rn}>0,(K{rn}-J{rn}-O{rn}+N{rn})/K{rn},0)"),
        ], height=21)
    s4_end = max(s4_start, s4.cur_row)
    tr4 = s4.cur_row + 1
    s4.next_row([
        (1, "合计", 24, None), (2, "", 24, None), (3, "", 24, None), (4, "", 24, None),
        (5, 0, 24, f"SUM(E{s4_start}:E{s4_end})"),
        (6, "", 24, None), (7, "", 24, None), (8, "", 24, None), (9, "", 24, None),
        (10, 0, 24, f"SUM(J{s4_start}:J{s4_end})"),
        (11, 0, 24, f"SUM(K{s4_start}:K{s4_end})"),
        (12, 0, 8, f"IF(K{tr4}>0,(K{tr4}-J{tr4}-O{tr4})/K{tr4},0)"),
        (13, "", 24, None),
        (14, 0, 24, f"SUM(N{s4_start}:N{s4_end})"),
        (15, 0, 24, f"SUM(O{s4_start}:O{s4_end})"),
        (16, 0, 8, f"IF(K{tr4}>0,(K{tr4}-J{tr4}-O{tr4}+N{tr4})/K{tr4},0)"),
    ], height=22)

    s4.next_row([(1, "", 0, None)], height=10)
    mode_lbl = "内销含税（不计退税）" if not tax_on else ("生产企业免抵退" if is_factory else "外贸企业免退税")
    sum_rows = [
        ("出口退税核算口径", mode_lbl, f"增值税率 {vat_rate*100:.0f}% · 附加税 {sur_rate*100:.0f}%", None),
        ("直接含税成本合计 (CNY)", tax_res["items_cost_inc_cny"], "", f"J{tr4}"),
        ("对外货值折合 (CNY)", tax_res["items_sale_cny"], "", f"K{tr4}"),
        ("预计出口退税合计 (CNY)", tax_res["rebate_total_cny"], f"占货值 {tax_res['rebate_pct']:.2f}%", f"N{tr4}"),
        ("不退税增值税及附加 (CNY)", tax_res["vat_and_surcharge_cny"], "不退税品目视同内销测算", f"O{tr4}"),
        ("不含退税直接净利 (CNY)", tax_res["profit_no_rebate_cny"], f"不含退税毛利率 {tax_res['margin_no_rebate_pct']:.2f}%", f"K{tr4}-J{tr4}-O{tr4}"),
        ("含退税财务总毛利 (CNY)", tax_res["profit_with_rebate_cny"], f"综合毛利率 {tax_res['margin_with_rebate_pct']:.2f}%", f"K{tr4}-J{tr4}-O{tr4}+N{tr4}"),
    ]
    for idx_s, (lbl, val, note, fml) in enumerate(sum_rows):
        is_hl = idx_s in (3, 6)
        style_k = 26 if not is_hl else 24
        style_v = 25 if fml is None else (4 if not is_hl else 24)
        rn_s = s4.cur_row + 1
        s4.next_row([
            (1, lbl, style_k, None), (2, "", style_k, None),
            (3, val, style_v, fml), (4, "", style_v, None),
            (5, note, 0, None), (6, "", 0, None), (7, "", 0, None),
        ], height=20)
        s4.merge(1, rn_s, 2, rn_s)
        s4.merge(3, rn_s, 4, rn_s)
        s4.merge(5, rn_s, 7, rn_s)

    # ==================== 组装 OOXML ZIP（支持多图多表）====================
    has_s2_draw = bool(s2_anchors)
    sheets = [
        ("Quotation" if is_en else "正式报价单", s1.to_xml(has_drawing=has_logo, orientation="portrait", show_gridlines=False, fit_height=1)),
        ("Profile Drawings" if is_en else "附页1-板型图", s2.to_xml(has_drawing=has_s2_draw, orientation="portrait", show_gridlines=False, fit_height=0)),
        ("40HQ Loading Plan" if is_en else "附页2-40HQ装柜方案", s3.to_xml(has_drawing=False, orientation="landscape", show_gridlines=False, fit_height=1)),
        ("Cost & Margin" if is_en else "成本与毛利核算", s4.to_xml(has_drawing=False, orientation="landscape", show_gridlines=True, fit_height=0)),
    ]

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        overrides = [
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
            '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>',
        ]
        for i in range(1, len(sheets) + 1):
            overrides.append(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>')
        if has_logo:
            overrides.append('<Override PartName="/xl/drawings/drawing1.xml" ContentType="application/vnd.openxmlformats-officedocument.drawing+xml"/>')
        if has_s2_draw:
            overrides.append('<Override PartName="/xl/drawings/drawing2.xml" ContentType="application/vnd.openxmlformats-officedocument.drawing+xml"/>')
        png_def = '<Default Extension="png" ContentType="image/png"/>' if (has_logo or has_s2_draw) else ""

        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-officedocument.package-relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            + png_def + "".join(overrides) + "</Types>",
        )
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )
        wb_sheets = "".join(f'<sheet name="{escape(nm)}" sheetId="{i}" r:id="rId{i}"/>' for i, (nm, _) in enumerate(sheets, 1))
        wb_rels = "".join(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in range(1, len(sheets) + 1))
        wb_rels += f'<Relationship Id="rId{len(sheets) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        zf.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f'<sheets>{wb_sheets}</sheets></workbook>',
        )
        zf.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'{wb_rels}</Relationships>',
        )
        zf.writestr("xl/styles.xml", _STYLES_XML)
        for i, (_, xml_str) in enumerate(sheets, 1):
            zf.writestr(f"xl/worksheets/sheet{i}.xml", xml_str)

        # Sheet 1 Drawing: 等比官方 Logo
        if has_logo:
            lw, lh = _png_size(logo_bytes)
            lcx, lcy = _fit_emu(lw, lh, 155, 48)
            d1_xml = _build_drawing_xml([{
                "id": 2,
                "name": "DUOWEI Logo",
                "rid": "rId1",
                "col": 0,
                "col_off": 50000,
                "row": 0,
                "row_off": 140000,
                "cx": lcx,
                "cy": lcy,
            }])
            zf.writestr(
                "xl/worksheets/_rels/sheet1.xml.rels",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing" Target="../drawings/drawing1.xml"/>'
                "</Relationships>",
            )
            zf.writestr("xl/drawings/drawing1.xml", d1_xml)
            zf.writestr(
                "xl/drawings/_rels/drawing1.xml.rels",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/image1.png"/>'
                "</Relationships>",
            )
            zf.writestr("xl/media/image1.png", logo_bytes)

        # Sheet 2 Drawing: 产品 3D 渲染图
        if has_s2_draw:
            d2_xml = _build_drawing_xml(s2_anchors)
            zf.writestr(
                "xl/worksheets/_rels/sheet2.xml.rels",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing" Target="../drawings/drawing2.xml"/>'
                "</Relationships>",
            )
            zf.writestr("xl/drawings/drawing2.xml", d2_xml)
            d2_rels = "".join(
                f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/{escape(fn)}"/>'
                for i, (fn, _) in enumerate(s2_media, 1)
            )
            zf.writestr(
                "xl/drawings/_rels/drawing2.xml.rels",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f'{d2_rels}</Relationships>',
            )
            for fn, pbytes in s2_media:
                zf.writestr(f"xl/media/{fn}", pbytes)

    fname = f"{qno}_正式报价单.xlsx"
    return fname, buf.getvalue()
