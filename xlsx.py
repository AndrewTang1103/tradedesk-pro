# -*- coding: utf-8 -*-
"""零依赖 XLSX 生成器：只用 Python 标准库 zipfile 写 OOXML。

导出结果为真正的 .xlsx（Excel / WPS / LibreOffice 均可直接打开），
不依赖 openpyxl / pandas，方便软件包在任意 Windows + Python 3.8+ 上运行。
"""
from __future__ import annotations

import io
import re
import zipfile
from datetime import datetime
from xml.sax.saxutils import escape

_ILLEGAL_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _clean(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "是" if v else "否"
    return _ILLEGAL_XML.sub("", str(v))


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _col_letter(n: int) -> str:
    s = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _sheet_xml(columns, rows) -> str:
    widths = []
    for i, col in enumerate(columns, 1):
        title, width = (col if isinstance(col, (tuple, list)) else (col, 18))
        widths.append('<col min="%d" max="%d" width="%s" customWidth="1"/>'
                      % (i, i, width))
    last_col = _col_letter(max(1, len(columns)))
    last_row = len(rows) + 1
    out = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">',
        '<sheetViews><sheetView workbookViewId="0">',
        '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>',
        '</sheetView></sheetViews>',
        '<sheetFormatPr defaultRowHeight="16"/>',
        '<cols>%s</cols>' % "".join(widths),
        '<sheetData>',
    ]

    def cell(ref, value, style):
        if _is_number(value):
            return '<c r="%s" s="%d"><v>%s</v></c>' % (ref, style, value)
        text = escape(_clean(value))
        if not text:
            return '<c r="%s" s="%d"/>' % (ref, style)
        return ('<c r="%s" s="%d" t="inlineStr"><is><t xml:space="preserve">%s</t></is></c>'
                % (ref, style, text))

    head = [c[0] if isinstance(c, (tuple, list)) else c for c in columns]
    out.append('<row r="1" ht="24" customHeight="1">%s</row>' %
               "".join(cell("%s1" % _col_letter(i), v, 1)
                       for i, v in enumerate(head, 1)))
    for ri, row in enumerate(rows, 2):
        cells = []
        for ci, val in enumerate(row[:len(columns)], 1):
            cells.append(cell("%s%d" % (_col_letter(ci), ri), val, 0))
        out.append('<row r="%d">%s</row>' % (ri, "".join(cells)))
    out.append('</sheetData>')
    out.append('<autoFilter ref="A1:%s%d"/>' % (last_col, last_row))
    out.append('<pageMargins left="0.4" right="0.4" top="0.6" bottom="0.6" '
               'header="0.3" footer="0.3"/>')
    out.append('</worksheet>')
    return "".join(out)


STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<fonts count="2">
 <font><sz val="11"/><color theme="1"/><name val="Microsoft YaHei"/></font>
 <font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Microsoft YaHei"/></font>
</fonts>
<fills count="3">
 <fill><patternFill patternType="none"/></fill>
 <fill><patternFill patternType="gray125"/></fill>
 <fill><patternFill patternType="solid"><fgColor rgb="FF2F5FE0"/><bgColor indexed="64"/></patternFill></fill>
</fills>
<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="2">
 <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1">
   <alignment vertical="top" wrapText="1"/></xf>
 <xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1">
   <alignment vertical="center" horizontal="left"/></xf>
</cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>"""


def build_xlsx(sheets: list[dict]) -> bytes:
    """sheets: [{'name': '客户信息', 'columns': [('公司', 30), ...], 'rows': [[...]]}]"""
    sheets = [s for s in sheets if s and s.get("columns")]
    if not sheets:
        sheets = [{"name": "导出", "columns": [("提示", 30)],
                   "rows": [["没有可导出的数据"]]}]
    buf = io.BytesIO()
    names, seen = [], set()
    for i, s in enumerate(sheets, 1):
        # Excel 工作表名限制：31 字符，且不能含 []:*?/\
        name = re.sub(r"[\[\]:*?/\\]", "_", str(s.get("name") or "Sheet%d" % i))[:31]
        base, n = name, 1
        while name.lower() in seen:
            n += 1
            name = ("%s_%d" % (base[:28], n))
        seen.add(name.lower())
        names.append(name)

    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                   '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
                   + "".join('<Override PartName="/xl/worksheets/sheet%d.xml" '
                             'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' % i
                             for i in range(1, len(sheets) + 1))
                   + '</Types>')
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                   '<Relationship Id="rIdCore" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
                   '</Relationships>')
        z.writestr("xl/workbook.xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                   '<sheets>'
                   + "".join('<sheet name="%s" sheetId="%d" r:id="rId%d"/>'
                             % (escape(n), i, i) for i, n in enumerate(names, 1))
                   + '</sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   + "".join('<Relationship Id="rId%d" '
                             'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
                             'Target="worksheets/sheet%d.xml"/>' % (i, i)
                             for i in range(1, len(sheets) + 1))
                   + '<Relationship Id="rId%d" '
                     'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
                     'Target="styles.xml"/>' % (len(sheets) + 1)
                   + '</Relationships>')
        z.writestr("xl/styles.xml", STYLES)
        for i, s in enumerate(sheets, 1):
            z.writestr("xl/worksheets/sheet%d.xml" % i,
                       _sheet_xml(s.get("columns", []), s.get("rows", [])))
        z.writestr("docProps/core.xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
                   'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
                   'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
                   '<dc:creator>InquiryCRM</dc:creator><dc:title>客户资料导出</dc:title>'
                   '<dcterms:created xsi:type="dcterms:W3CDTF">%s</dcterms:created>'
                   '</cp:coreProperties>' % datetime.now().strftime("%Y-%m-%dT%H:%M:%SZ"))
    return buf.getvalue()
