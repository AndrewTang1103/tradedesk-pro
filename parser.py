# -*- coding: utf-8 -*-
"""文档解析层：能力路由（capabilities.json 单一事实源）+ 零依赖格式解析 + 结构抽取。

解析结果始终保留：原文件、纯文本快照、逐行证据；只生成「节点草案」，不直接入库。
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree as ET

from core import BASE, now_str

CAP_PATH = BASE / "capabilities.json"
if not CAP_PATH.exists() and getattr(sys, "frozen", False):
    CAP_PATH = Path(getattr(sys, "_MEIPASS", ".")) / "capabilities.json"
DOC_DIR = BASE / "data" / "project_docs"
DOC_DIR.mkdir(parents=True, exist_ok=True)

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"

DATE_RE = re.compile(
    r"(20\d{2}[-/年]\d{1,2}[-/月]\d{1,2}日?|"
    r"\d{1,2}[-/]\d{1,2}[-/]20\d{2}|"
    r"\b(?:by|before|due|on)\s+\d{1,2}\s+[A-Za-z]{3,9}\s+20\d{2})", re.I)
OWNER_RE = re.compile(
    r"(?:负责人|联系人|对接人|owner|responsible|assigned|pic)\s*[:：]\s*"
    r"([^\s,;，；]{2,24})|@([A-Za-z][\w.\-]{2,24})|"
    r"\b([A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,})\b", re.I)
QTY_RE = re.compile(r"\b\d[\d,.]*\s*(?:sqm|m2|tons?|kg|pcs|sets?|mm|containers?)\b")
MONEY_RE = re.compile(r"(?i)\b(?:USD|EUR|RMB|CNY|\$|¥)\s?\d[\d,.]*")


def load_capabilities() -> dict:
    try:
        return json.loads(CAP_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {"schemaVersion": 1, "fallback": "plain", "routes": [],
                "maxUploadMB": 20, "extractors": {}}


def route(filename: str) -> dict:
    cap = load_capabilities()
    ext = (filename or "").rsplit(".", 1)[-1].lower()
    hits = [r for r in cap.get("routes", []) if ext in r.get("ext", [])]
    if hits:
        return max(hits, key=lambda r: r.get("priority", 0))
    return {"id": cap.get("fallback", "plain"), "parser": "plain", "ext": [ext],
            "label": "回退纯文本"}


def _decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030", "big5", "utf-16", "latin-1"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", "replace")


def _parse_docx(path: Path) -> tuple[str, str]:
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml")
    root = ET.fromstring(xml)
    lines = []
    for p in root.iter(W + "p"):
        style = ""
        ppr = p.find(W + "pPr")
        if ppr is not None:
            ps = ppr.find(W + "pStyle")
            if ps is not None:
                style = (ps.get(W + "val") or "").lower()
            ol = ppr.find(W + "outlineLvl")
            if ol is not None:
                style = "heading" + (ol.get(W + "val") or "1")
        text = "".join((t.text or "") for t in p.iter(W + "t")).strip()
        if not text:
            continue
        m = re.match(r"(?i)heading\s*(\d)|^(\d)$", style)
        if m:
            level = int(m.group(1) or m.group(2) or 1)
            lines.append("#" * min(level, 6) + " " + text)
        elif "title" in style:
            lines.append("# " + text)
        else:
            lines.append(text)
    return "\n".join(lines), "ooxml"


def _parse_xlsx(path: Path) -> tuple[str, str]:
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall(S + "si"):
                shared.append("".join((t.text or "") for t in si.iter(S + "t")))
        names = [n for n in z.namelist()
                 if re.match(r"xl/worksheets/sheet\d+\.xml$", n)]
        out = []
        for name in sorted(names)[:5]:
            out.append("## " + name.rsplit("/", 1)[-1])
            root = ET.fromstring(z.read(name))
            for row in root.iter(S + "row"):
                cells = []
                for cell in row.findall(S + "c"):
                    v = cell.find(S + "v")
                    val = (v.text or "") if v is not None else ""
                    if cell.get("t") == "s" and val.isdigit():
                        val = shared[int(val)] if int(val) < len(shared) else val
                    elif cell.get("t") == "inlineStr":
                        val = "".join((t.text or "") for t in cell.iter(S + "t"))
                    cells.append(val)
                if any(c.strip() for c in cells):
                    out.append(" | ".join(cells))
        return "\n".join(out), "sheet"


def _parse_pdf(path: Path) -> tuple[str, str]:
    # v5.5：Windows 上一般没有 pdftotext，优先用纯 Python 的 pypdf（打包.bat 会装）
    try:
        import pypdf  # noqa: F401
        from pypdf import PdfReader
        rd = PdfReader(str(path))
        pages = []
        for pg in rd.pages[:300]:
            try:
                pages.append(pg.extract_text() or "")
            except Exception:
                pages.append("")
        text = "\n".join(pages)
        if len(text.strip()) > 40:
            return text, "pdftext:pypdf"
    except Exception:
        pass
    exe = shutil.which("pdftotext")
    if exe:
        try:
            from core import win_no_window_kwargs
            r = subprocess.run([exe, "-layout", str(path), "-"],
                               capture_output=True, timeout=25,
                               **win_no_window_kwargs())
            text = _decode(r.stdout)
            if len(text.strip()) > 40:
                return text, "pdftext:pdftotext"
        except Exception:
            pass
    raw = path.read_bytes()
    chunks = re.findall(rb"stream\r?\n(.*?)endstream", raw, re.S)
    parts = []
    for ch in chunks[:400]:
        for m in re.findall(rb"\((?:\\.|[^\\()])*\)", ch):
            s = m[1:-1].decode("latin-1", "replace")
            if len(s) > 2:
                parts.append(s)
    text = " ".join(parts)
    if len(text.strip()) > 40:
        return text, "pdftext:raw"
    return "", "need_ocr"


def parse_file(path: Path, capability: dict) -> dict:
    parser = capability.get("parser", "plain")
    try:
        if parser == "ooxml":
            text, how = _parse_docx(path)
        elif parser == "sheet":
            text, how = _parse_xlsx(path)
        elif parser == "pdftext":
            text, how = _parse_pdf(path)
        else:
            text, how = _decode(path.read_bytes()), "plain"
    except Exception as e:
        return {"ok": False, "text": "", "method": parser,
                "message": "解析失败：%s" % str(e)[:160]}
    if not text.strip():
        return {"ok": False, "text": "", "method": how,
                "message": "未提取到文本层（扫描件需 OCR），原文件已保留"}
    return {"ok": True, "text": text[:600000], "method": how,
            "message": "解析成功：%d 字符，方式 %s" % (len(text), how)}


def save_upload(project_id: int, filename: str, data_b64: str) -> dict:
    cap = load_capabilities()
    limit = int(cap.get("maxUploadMB", 20)) * 1024 * 1024
    try:
        raw = base64.b64decode(data_b64, validate=True)
    except Exception:
        return {"ok": False, "message": "文件数据不是合法的 base64"}
    if not raw:
        return {"ok": False, "message": "文件为空"}
    if len(raw) > limit:
        return {"ok": False, "message": "文件超过 %d MB 限制" % cap.get("maxUploadMB", 20)}
    name = Path(filename or "upload.bin").name
    name = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "_", name)[:180] or "upload.bin"
    ext = name.rsplit(".", 1)[-1].lower()
    allowed = {e for r in cap.get("routes", []) for e in r.get("ext", [])}
    if ext not in allowed:
        return {"ok": False, "message": "不支持的扩展名 .%s（支持：%s）" %
                (ext, "、".join(sorted(allowed)))}
    r = route(name)
    folder = DOC_DIR / ("project_%s" % project_id)
    folder.mkdir(parents=True, exist_ok=True)
    digest = hashlib.md5(raw).hexdigest()[:10]
    dest = folder / ("%s_%s" % (digest, name))
    dest.write_bytes(raw)
    text_path = folder / (dest.stem + ".txt")
    parsed = parse_file(dest, r)
    if parsed["ok"]:
        text_path.write_text(parsed["text"], encoding="utf-8")
    return {"ok": True, "file_name": name, "file_path": str(dest),
            "text_path": str(text_path) if parsed["ok"] else "",
            "size": len(raw), "ext": ext, "capability": r["id"],
            "parse_status": "parsed" if parsed["ok"] else "need_ocr",
            "parse_summary": parsed["message"], "parse_method": parsed["method"],
            "text": parsed["text"][:200000] if parsed["ok"] else ""}


def extract_outline(text: str) -> dict:
    """把纯文本转成节点草案：只预览，不入库。"""
    cap = load_capabilities()
    ex = cap.get("extractors", {})
    kw = {k: [w.lower() for w in v] for k, v in ex.items()}
    lines = text.replace("\r\n", "\n").split("\n")
    stack = {}          # level -> last node index
    draft = []
    for ln, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line or len(line) > 300:
            continue
        level, title = 0, ""
        m = re.match(r"^(#{1,6})\s+(.+)$", line)
        if m:
            level, title = len(m.group(1)), m.group(2).strip()
        else:
            m = re.match(r"^(\d+(?:\.\d+)*)[\.、)\s]\s*(.+)$", line)
            if m:
                nums = m.group(1).split(".")
                level, title = min(len(nums), 6), m.group(2).strip()
            else:
                m = re.match(r"^([一二三四五六七八九十]+)[、.]\s*(.+)$", line)
                if m:
                    level, title = 1, m.group(2).strip()
                elif re.match(r"^[-*+]\s+", line):
                    level, title = 0, re.sub(r"^[-*+]\s+", "", line).strip()
                elif re.match(r"^[（(][一二三四五六七八九十\d]+[)）]\s*", line):
                    level, title = 0, re.sub(r"^[（(][一二三四五六七八九十\d]+[)）]\s*", "", line)
        if not title:
            low_line = line.lower()
            strong = any(w in low_line for w in
                         kw.get("risk", []) + kw.get("milestone", []) +
                         kw.get("decision", []))
            if strong and 6 <= len(line) <= 160:
                level, title = 0, line
        if not title:
            continue
        low = title.lower()
        if re.search(r"(?i)^(http|www\.|page\s+\d+|\d+\s*/\s*\d+)$", title):
            continue
        counts = {k: sum(1 for w in v if w in low) for k, v in kw.items()}
        if level >= 1 and (counts["stage"] or counts["milestone"]):
            ntype = "stage" if counts["stage"] else "milestone"
        elif counts["risk"]:
            ntype = "risk"
        elif counts["decision"]:
            ntype = "decision"
        elif counts["milestone"]:
            ntype = "milestone"
        elif level >= 1:
            ntype = "stage"
        else:
            ntype = "task"
        dates = DATE_RE.findall(line)
        owner = ""
        mo = OWNER_RE.search(line)
        if mo:
            owner = next((g for g in mo.groups() if g), "")[:40]
        parent_hint = None
        if level > 1:
            for lv in range(level - 1, 0, -1):
                if lv in stack:
                    parent_hint = stack[lv]
                    break
        elif level == 0:
            for lv in sorted(stack.keys(), reverse=True):
                parent_hint = stack[lv]
                break
        node = {
            "idx": len(draft), "title": title[:160], "node_type": ntype,
            "level": level, "parent_idx": parent_hint,
            "owner": owner, "dates": dates[:3],
            "qty": QTY_RE.findall(line)[:3],
            "money": MONEY_RE.findall(line)[:3],
            "source_line": ln,
            "confidence": round(min(0.98, 0.55 + 0.1 * level +
                                    0.08 * sum(counts.values())), 2),
        }
        draft.append(node)
        if level >= 1:
            stack = {k: v for k, v in stack.items() if k <= level}
            stack[level] = node["idx"]
    # 相对日期粗解析
    today = datetime.now()
    rel = {"本周五": (4 - today.weekday()) % 7, "下周": 7, "明天": 1,
           "下周内": 10, "月底": max(1, (today.replace(day=28) - today).days)}
    for n in draft:
        due = ""
        for d in n["dates"]:
            s = re.sub(r"[年月]", "-", str(d)).replace("日", "").replace("/", "-")
            m = re.search(r"20\d{2}-\d{1,2}-\d{1,2}", s)
            if m:
                due = m.group(0)
                break
        n["due_date"] = due
    return {"ok": True, "count": len(draft), "draft": draft[:400],
            "message": "抽取 %d 个节点草案，请预览确认后再入库" % len(draft)}
