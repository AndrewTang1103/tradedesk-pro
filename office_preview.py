# -*- coding: utf-8 -*-
"""v5.5：Word / Excel / PowerPoint 在浏览器里直接预览（不装 Office，纯 Python 标准库）。

只求「看得清内容」：段落、标题、粗体、表格、图片（Word / PPT 里嵌的图）、每个工作表的前几百行。
排版细节（页眉页脚、分栏、图表、公式结果以外的样式）不还原；要原样看或改，用 OnlyOffice 或本机 Office 打开。
"""
from __future__ import annotations

import base64
import html
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
PR = "{http://schemas.openxmlformats.org/package/2006/relationships}"
MAX_IMG = 2 * 1024 * 1024
MAX_IMGS = 40
IMG_MIME = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif", "bmp": "image/bmp",
            "webp": "image/webp"}


def _esc(s: str) -> str:
    return html.escape(s or "", quote=False)


def _rels(z: zipfile.ZipFile, part: str) -> dict:
    d, n = part.rsplit("/", 1)
    rp = "%s/_rels/%s.rels" % (d, n)
    if rp not in z.namelist():
        return {}
    out = {}
    for r in ET.fromstring(z.read(rp)).iter(PR + "Relationship"):
        tgt = r.get("Target") or ""
        if r.get("TargetMode") == "External":
            continue
        full = tgt.lstrip("/") if tgt.startswith("/") else _norm(d + "/" + tgt)
        out[r.get("Id")] = full
    return out


def _norm(p: str) -> str:
    parts = []
    for x in p.split("/"):
        if x == "..":
            if parts:
                parts.pop()
        elif x and x != ".":
            parts.append(x)
    return "/".join(parts)


class _Imgs:
    def __init__(self, z):
        self.z, self.n = z, 0

    def tag(self, part: str) -> str:
        ext = part.rsplit(".", 1)[-1].lower()
        if ext not in IMG_MIME or self.n >= MAX_IMGS or part not in self.z.namelist():
            return ""
        raw = self.z.read(part)
        if len(raw) > MAX_IMG:
            return '<div class="pv-ph">[图片较大，未内嵌]</div>'
        self.n += 1
        return '<img src="data:%s;base64,%s" alt="">' % (IMG_MIME[ext], base64.b64encode(raw).decode())


# ---------------------------------------------------------------- Word
def docx_html(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("word/document.xml"))
        rels = _rels(z, "word/document.xml")
        imgs = _Imgs(z)
        body = root.find(W + "body")
        out = []

        def run_html(r):
            t = "".join((x.text or "") for x in r.iter(W + "t"))
            pics = ""
            for bl in r.iter(A + "blip"):
                rid = bl.get(R + "embed")
                if rid and rid in rels:
                    pics += imgs.tag(rels[rid])
            if not t and not pics:
                return ""
            rpr = r.find(W + "rPr")
            t = _esc(t)
            if rpr is not None:
                if rpr.find(W + "b") is not None and rpr.find(W + "b").get(W + "val") not in ("0", "false"):
                    t = "<b>%s</b>" % t
                if rpr.find(W + "i") is not None and rpr.find(W + "i").get(W + "val") not in ("0", "false"):
                    t = "<i>%s</i>" % t
                if rpr.find(W + "u") is not None and rpr.find(W + "u").get(W + "val") not in ("none", None):
                    t = "<u>%s</u>" % t
            return t + pics

        def para(p):
            ppr = p.find(W + "pPr")
            style, align = "", ""
            if ppr is not None:
                ps = ppr.find(W + "pStyle")
                style = (ps.get(W + "val") or "").lower() if ps is not None else ""
                jc = ppr.find(W + "jc")
                align = (jc.get(W + "val") or "") if jc is not None else ""
            inner = "".join(run_html(r) for r in p.iter(W + "r"))
            if not inner.strip():
                return "<p>&nbsp;</p>" if out and not out[-1].startswith("<p>&nbsp;") else ""
            m = re.match(r"heading\s*(\d)", style) or re.match(r"(\d)$", style)
            st = ' style="text-align:%s"' % ("center" if align == "center" else "right") if align in ("center", "right") else ""
            if m:
                lv = min(int(m.group(1)) + 1, 6)
                return "<h%d%s>%s</h%d>" % (lv, st, inner, lv)
            if "title" in style:
                return "<h1%s>%s</h1>" % (st, inner)
            return "<p%s>%s</p>" % (st, inner)

        def table(tb):
            rows = []
            for tr in tb.findall(W + "tr"):
                cells = []
                for tc in tr.findall(W + "tc"):
                    span = tc.find(W + "tcPr/" + W + "gridSpan")
                    cs = ' colspan="%s"' % span.get(W + "val") if span is not None else ""
                    cells.append("<td%s>%s</td>" % (cs, "".join(para(p) for p in tc.findall(W + "p"))))
                rows.append("<tr>%s</tr>" % "".join(cells))
            return '<table class="pv-t">%s</table>' % "".join(rows)

        for el in list(body) if body is not None else []:
            if el.tag == W + "p":
                out.append(para(el))
            elif el.tag == W + "tbl":
                out.append(table(el))
        return '<div class="pv-doc">%s</div>' % "".join(x for x in out if x)


# ---------------------------------------------------------------- Excel
def _col_idx(ref: str) -> int:
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group(0):
        n = n * 26 + ord(ch) - 64
    return n - 1


def xlsx_html(path: Path, max_rows: int = 400, max_cols: int = 40) -> str:
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall(S + "si"):
                shared.append("".join((t.text or "") for t in si.iter(S + "t")))
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels = _rels(z, "xl/workbook.xml")
        sheets = []
        for sh in wb.iter(S + "sheet"):
            rid = sh.get(R + "id")
            part = rels.get(rid)
            if part and part in z.namelist() and sh.get("state") != "hidden":
                sheets.append((sh.get("name") or "Sheet", part))
        tabs, panes = [], []
        for i, (name, part) in enumerate(sheets[:12]):
            root = ET.fromstring(z.read(part))
            grid, width = [], 0
            for row in root.iter(S + "row"):
                if len(grid) >= max_rows:
                    break
                cells = {}
                for cel in row.findall(S + "c"):
                    ref = cel.get("r") or ""
                    if not re.match(r"[A-Z]+\d+", ref):
                        continue
                    ci = _col_idx(ref)
                    if ci >= max_cols:
                        continue
                    v = cel.find(S + "v")
                    val = (v.text or "") if v is not None else ""
                    t = cel.get("t")
                    if t == "s" and val.isdigit():
                        val = shared[int(val)] if int(val) < len(shared) else val
                    elif t == "inlineStr":
                        val = "".join((x.text or "") for x in cel.iter(S + "t"))
                    elif t is None and val:
                        try:
                            f = float(val)
                            val = ("%d" % f) if f.is_integer() and abs(f) < 1e15 else ("%.4f" % f).rstrip("0").rstrip(".")
                        except ValueError:
                            pass
                    cells[ci] = val
                if cells:
                    width = max(width, max(cells) + 1)
                rnum = row.get("r") or str(len(grid) + 1)
                grid.append((rnum, cells))
            while grid and not grid[-1][1]:
                grid.pop()
            head = "<tr><th></th>%s</tr>" % "".join("<th>%s</th>" % _col_name(c) for c in range(width))
            body = "".join("<tr><th>%s</th>%s</tr>" % (rn, "".join(
                '<td%s>%s</td>' % (' class="n"' if re.fullmatch(r"-?[\d,.]+%?", cells.get(c, "") or "x") else "",
                                   _esc(cells.get(c, ""))) for c in range(width))) for rn, cells in grid)
            tabs.append('<button class="pv-tab%s" data-pvs="%d">%s</button>' % (" on" if i == 0 else "", i, _esc(name)))
            more = '<div class="pv-ph">只显示前 %d 行、前 %d 列</div>' % (max_rows, max_cols) if len(grid) >= max_rows else ""
            panes.append('<div class="pv-sheet" data-pvp="%d"%s><table class="pv-x">%s%s</table>%s</div>'
                         % (i, "" if i == 0 else " hidden", head, body, more))
        return '<div class="pv-xl"><div class="pv-tabs">%s</div>%s</div>' % ("".join(tabs), "".join(panes))


def _col_name(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


# ---------------------------------------------------------------- PowerPoint
def pptx_html(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        imgs = _Imgs(z)
        slides = sorted((n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                        key=lambda n: int(re.findall(r"\d+", n)[-1]))
        out = []
        for i, n in enumerate(slides, 1):
            root = ET.fromstring(z.read(n))
            rels = _rels(z, n)
            paras = []
            for p in root.iter(A + "p"):
                t = "".join((x.text or "") for x in p.iter(A + "t")).strip()
                if t:
                    paras.append("<p>%s</p>" % _esc(t))
            pics = ""
            for bl in root.iter(A + "blip"):
                rid = bl.get(R + "embed")
                if rid and rid in rels:
                    pics += imgs.tag(rels[rid])
            title = paras[0] if paras else ""
            out.append('<section class="pv-slide"><div class="pv-sn">%d</div>%s%s<div class="pv-pics">%s</div></section>'
                       % (i, title.replace("<p>", "<h3>").replace("</p>", "</h3>"), "".join(paras[1:]), pics))
        return '<div class="pv-ppt">%s</div>' % "".join(out)


def render(path: Path, ext: str) -> dict:
    ext = ext.lower()
    try:
        if ext == "docx":
            body = docx_html(path)
        elif ext in ("xlsx", "xlsm"):
            body = xlsx_html(path)
        elif ext == "pptx":
            body = pptx_html(path)
        else:
            return {"ok": False, "message": "这种格式不能在这里预览"}
    except (zipfile.BadZipFile, KeyError, ET.ParseError):
        return {"ok": False, "message": "文件读不出来（可能是加密或损坏的文件），用本机程序打开试试"}
    return {"ok": True, "html": body}
