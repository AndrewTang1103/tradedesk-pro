# -*- coding: utf-8 -*-
"""附件预览：把「浏览器打不开的格式」在服务端转成能看的样子。

原则：**不引入重量级转换依赖**（LibreOffice / Office COM 都不要求），
只用 Python 标准库解 zip + XML，把 Office 文档的「文字骨架」还原出来：
  - docx → 段落 + 表格（保留粗体/标题层级）
  - xlsx → 每个 sheet 一张 HTML 表（限制行列，避免大表卡死）
  - pptx → 按页列出文字
  - eml  → 头信息 + 正文（自动挑 text/plain 或 text/html）
  - zip  → 文件清单（不解压）
  - pdf / 图片 / 音频 / 视频 → 交给浏览器原生能力
  - doc/xls 等老二进制格式 → 明确告知并给下载，不做假预览

返回统一结构：
  {"ok": True, "mode": "html|text|image|pdf|media|archive|none",
   "mime": "...", "html": "...", "text": "...", "entries": [...],
   "note": "...", "reason": "..."}
"""
from __future__ import annotations

import csv
import html
import io
import json
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P_NS = "{http://schemas.openxmlformats.org/presentationml/2006/main}"

IMG = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".svg", ".ico", ".avif"}
PDF = {".pdf"}
MEDIA = {".mp3", ".wav", ".m4a", ".ogg", ".aac", ".flac",
         ".mp4", ".webm", ".mov", ".m4v", ".ogv"}
TEXT = {".txt", ".md", ".markdown", ".csv", ".tsv", ".log", ".json", ".xml",
        ".ini", ".conf", ".yml", ".yaml", ".sql", ".py", ".js", ".css", ".html", ".htm"}
ARCHIVE = {".zip", ".jar", ".apk", ".docx.bak"}
OFFICE_HTML = {".docx", ".xlsx", ".xlsm", ".pptx"}
LEGACY = {".doc": "旧版 Word（.doc）是二进制格式，本机未安装转换器，无法预览",
          ".xls": "旧版 Excel（.xls）是二进制格式，本机未安装转换器，无法预览",
          ".ppt": "旧版 PowerPoint（.ppt）是二进制格式，本机未安装转换器，无法预览",
          ".rar": "RAR 需要专用解压库，暂不支持在线列表",
          ".7z": "7z 需要专用解压库，暂不支持在线列表"}

MAX_ROWS = 400
MAX_COLS = 26
MAX_TEXT = 400000

MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".gif": "image/gif", ".bmp": "image/bmp", ".webp": "image/webp",
        ".svg": "image/svg+xml", ".pdf": "application/pdf",
        ".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4",
        ".ogg": "audio/ogg", ".mp4": "video/mp4", ".webm": "video/webm",
        ".mov": "video/quicktime"}


def _esc(s) -> str:
    return html.escape(str(s if s is not None else ""), quote=False)


def _dec(raw: bytes) -> str:
    for enc in ("utf-8", "utf-8-sig", "gb18030", "latin-1"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", "replace")


# ------------------------------------------------------------------ docx
def _docx_html(path: Path) -> str:
    out = []
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        if "word/document.xml" not in names:
            return "<p class='pv-note'>这个 .docx 里没有正文（可能是模板或已损坏）。</p>"
        root = ET.fromstring(z.read("word/document.xml"))
    body = root.find(W + "body")
    if body is None:
        return ""
    for el in body:
        tag = el.tag
        if tag == W + "p":
            txt = "".join(t.text or "" for t in el.iter(W + "t")).strip()
            if not txt:
                continue
            style = el.find(W + "pPr/" + W + "pStyle")
            sid = (style.get(W + "val") if style is not None else "") or ""
            if re.search(r"(?:^| )(?:Heading|Title|标题)", sid, re.I):
                lvl = 2 if re.search(r"(?:2|3)", sid) else 1
                out.append("<h%d>%s</h%d>" % (lvl, _esc(txt), lvl))
            else:
                out.append("<p>%s</p>" % _esc(txt))
        elif tag == W + "tbl":
            rows = []
            for tr in el.findall(W + "tr")[:MAX_ROWS]:
                cells = []
                for tc in tr.findall(W + "tc")[:MAX_COLS]:
                    t = "".join(x.text or "" for x in tc.iter(W + "t")).strip()
                    cells.append("<td>%s</td>" % _esc(t))
                rows.append("<tr>%s</tr>" % "".join(cells))
            if rows:
                out.append("<table class='pv-tbl'>%s</table>" % "".join(rows))
    return "".join(out) or "<p class='pv-note'>正文没有可提取的文字（可能整页是图片）。</p>"


# ------------------------------------------------------------------ xlsx
def _col_idx(ref: str) -> int:
    n = 0
    for ch in re.match(r"([A-Z]+)", ref or "A").group(1):
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _xlsx_html(path: Path) -> str:
    out = []
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        shared = []
        if "xl/sharedStrings.xml" in names:
            sr = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in sr.findall(S + "si"):
                shared.append("".join(t.text or "" for t in si.iter(S + "t")))
        sheets = sorted(n for n in names if re.match(r"xl/worksheets/sheet\d+\.xml$", n))
        wb = None
        if "xl/workbook.xml" in names:
            try:
                wb = ET.fromstring(z.read("xl/workbook.xml"))
            except Exception:
                wb = None
        titles = []
        if wb is not None:
            for sh in wb.iter(S + "sheet"):
                titles.append(sh.get("name") or "")
        for i, sn in enumerate(sheets[:8]):
            rows = []
            root = ET.fromstring(z.read(sn))
            for row in root.iter(S + "row"):
                if len(rows) >= MAX_ROWS:
                    break
                cells = {}
                for c in row.findall(S + "c"):
                    ref = c.get("r") or "A1"
                    t = c.get("t") or ""
                    v = c.find(S + "v")
                    if t == "s" and v is not None:
                        try:
                            txt = shared[int(v.text)]
                        except Exception:
                            txt = ""
                    elif t == "inlineStr":
                        txt = "".join(x.text or "" for x in c.iter(S + "t"))
                    else:
                        txt = v.text if v is not None else ""
                    cells[_col_idx(ref)] = txt or ""
                if not cells:
                    continue
                width = min(MAX_COLS, max(cells) + 1)
                rows.append("<tr>%s</tr>" % "".join(
                    "<td>%s</td>" % _esc(cells.get(k, "")) for k in range(width)))
            title = titles[i] if i < len(titles) else ("Sheet%d" % (i + 1))
            out.append("<div class='pv-sheet-t'>%s</div><table class='pv-tbl'>%s</table>"
                       % (_esc(title), "".join(rows) or "<tr><td class='pv-note'>空表</td></tr>"))
    return "".join(out) or "<p class='pv-note'>没有读到工作表内容。</p>"


# ------------------------------------------------------------------ pptx
def _pptx_html(path: Path) -> str:
    out = []
    with zipfile.ZipFile(path) as z:
        slides = sorted((n for n in z.namelist()
                         if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                        key=lambda s: int(re.search(r"(\d+)", s).group(1)))
        for i, sn in enumerate(slides, 1):
            try:
                root = ET.fromstring(z.read(sn))
            except Exception:
                continue
            txts = ["".join(t.text or "" for t in sp.iter(A + "t")).strip()
                    for sp in root.iter(A + "p")]
            txts = [t for t in txts if t]
            out.append("<div class='pv-sheet-t'>第 %d 页</div><div class='pv-slide'>%s</div>"
                       % (i, "".join("<p>%s</p>" % _esc(t) for t in txts) or
                          "<p class='pv-note'>本页无文字</p>"))
    return "".join(out) or "<p class='pv-note'>没有读到幻灯片内容。</p>"


# ------------------------------------------------------------------ eml
def _eml(path: Path) -> dict:
    import email
    from email import policy
    raw = path.read_bytes()
    try:
        msg = email.message_from_bytes(raw, policy=policy.default)
    except Exception:
        return {"html": "<p class='pv-note'>邮件解析失败。</p>", "text": "",
                "note": ""}
    head = [("发件人", msg.get("From")), ("收件人", msg.get("To")),
            ("抄送", msg.get("Cc")), ("主题", msg.get("Subject")),
            ("时间", msg.get("Date"))]
    body, atts = "", []
    for part in msg.walk():
        if part.get_content_maintype() == "multipart":
            continue
        fn = part.get_filename()
        if fn:
            atts.append(fn)
            continue
        if part.get_content_type() == "text/plain" and not body:
            try:
                body = part.get_content()
            except Exception:
                body = ""
        elif part.get_content_type() == "text/html" and not body:
            try:
                body = re.sub(r"<[^>]+>", "", part.get_content())
            except Exception:
                body = ""
    rows = "".join("<tr><th>%s</th><td>%s</td></tr>" % (_esc(k), _esc(v))
                   for k, v in head if v)
    note = ("含 %d 个附件：%s" % (len(atts), "、".join(atts[:8]))) if atts else ""
    return {"html": "<table class='pv-tbl pv-meta'>%s</table><pre class='pv-text2'>%s</pre>"
                    % (rows, _esc((body or "")[:MAX_TEXT])),
            "text": body or "", "note": note}


# ------------------------------------------------------------------ 主入口
def build(path, name: str = "") -> dict:
    p = Path(path)
    nm = name or p.name
    ext = ("." + nm.rsplit(".", 1)[-1].lower()) if "." in nm else ""
    if not p.exists():
        return {"ok": False, "mode": "none", "reason": "文件不存在（可能已被移动或删除）"}

    if ext in IMG:
        return {"ok": True, "mode": "image", "mime": MIME.get(ext, "application/octet-stream")}
    if ext in PDF:
        return {"ok": True, "mode": "pdf", "mime": "application/pdf"}
    if ext in MEDIA:
        return {"ok": True, "mode": "media", "mime": MIME.get(ext, "application/octet-stream"),
                "media_kind": "video" if ext in {".mp4", ".webm", ".mov", ".m4v", ".ogv"}
                else "audio"}
    if ext in LEGACY:
        return {"ok": False, "mode": "none", "reason": LEGACY[ext]}
    if ext in OFFICE_HTML:
        try:
            if ext == ".docx":
                return {"ok": True, "mode": "html", "html": _docx_html(p),
                        "note": "本地解析，未上传到任何外部服务"}
            if ext in (".xlsx", ".xlsm"):
                return {"ok": True, "mode": "html", "html": _xlsx_html(p),
                        "note": "最多显示前 %d 行 / %d 列" % (MAX_ROWS, MAX_COLS)}
            return {"ok": True, "mode": "html", "html": _pptx_html(p),
                    "note": "按页提取文字，不含版式与图片"}
        except zipfile.BadZipFile:
            return {"ok": False, "mode": "none", "reason": "文件损坏或不是有效的 Office 文档"}
        except Exception as e:
            return {"ok": False, "mode": "none", "reason": "解析失败：%s" % str(e)[:100]}
    if ext == ".eml":
        d = _eml(p)
        d.update({"ok": True, "mode": "html"})
        return d
    if ext in (".zip", ".jar"):
        try:
            with zipfile.ZipFile(p) as z:
                items = []
                for info in z.infolist()[:300]:
                    items.append({"name": info.filename,
                                  "size": info.file_size,
                                  "dir": info.is_dir()})
                total = len(z.infolist())
            return {"ok": True, "mode": "archive", "entries": items,
                    "note": "共 %d 项%s" % (total, "，仅列出前 300 项" if total > 300 else "")}
        except Exception as e:
            return {"ok": False, "mode": "none", "reason": "压缩包无法读取：%s" % str(e)[:80]}
    if ext in TEXT:
        try:
            raw = p.read_bytes()[:MAX_TEXT]
            txt = _dec(raw)
            if ext in (".csv", ".tsv"):
                delim = "\t" if ext == ".tsv" else ","
                try:
                    rows = list(csv.reader(io.StringIO(txt)))[:MAX_ROWS]
                    body = "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % _esc(c)
                                                          for c in r[:MAX_COLS])
                                   for r in rows)
                    return {"ok": True, "mode": "html",
                            "html": "<table class='pv-tbl'>%s</table>" % body,
                            "note": "表格预览：最多 %d 行" % MAX_ROWS}
                except Exception:
                    pass
            if ext in (".json",):
                try:
                    txt = json.dumps(json.loads(txt), ensure_ascii=False, indent=2)
                except Exception:
                    pass
            return {"ok": True, "mode": "text", "text": txt,
                    "note": "文本预览"}
        except Exception as e:
            return {"ok": False, "mode": "none", "reason": "读取失败：%s" % str(e)[:100]}
    return {"ok": False, "mode": "none", "reason": "该格式暂不支持在线预览",
            "ext": ext}
