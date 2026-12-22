# -*- coding: utf-8 -*-
"""AI 收款识别：上传单据 → 结构化收款记录 → 人工核对待确认。

管线分三层，任一层失败都给出**可执行的原因**，不做"猜一个结果"：
  1) 文本层：按扩展名选解析器，抽出二维表（保留列位置）与纯文本
     xlsx/xlsm → 单元格坐标还原（不用简单拼接，避免空单元格导致列错位）
     csv/tsv  → 分隔符嗅探 + 编码回退
     docx     → w:tbl 按行列还原；段落另行保留
     pdf      → pdftotext 或原始流；无文本层则为扫描件
     txt/md   → 按多空格 / 制表符 / 竖线切列
  2) 结构层：在前若干行里找表头，用同义词做列语义对齐（日期/金额/币种/流水号/
     付款方/款项性质…）；找不到表头时按数据分布反推列（日期列、金额列）
  3) 记录层：逐行解析金额与日期，判定款项类型，算置信度，标问题，做去重

设计原则
  - 默认**完全本地**运行：银行流水不离开本机（外贸财务数据不外发）
  - 「AI 增强」为可选项：在系统内配置兼容 OpenAI 协议的模型，仅在本地识别
    置信度不足或用户主动点「AI 深度识别」时调用；密钥用 Windows DPAPI 加密
  - 只产出「待确认记录」，绝不静默入库：用户核对修正后确认才写 pay_receipts
  - 每条记录带 source_line（原文行号）与 issues，能回溯到原文来自证
"""
from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree as ET

from core import (DATA, DB_LOCK, LOG_DIR, connect, dpapi_protect_bytes,
                  dpapi_unprotect_bytes, load_config, now_str, save_config)

try:                                    # 图像预处理用；缺失时静默降级为原图
    from PIL import Image, ImageFilter, ImageOps
except Exception:                       # pragma: no cover
    Image = None
    ImageFilter = None
    ImageOps = None

try:                                    # 倾斜校正 / 二值化用；缺失时跳过对应变体
    import numpy as np
except Exception:                       # pragma: no cover
    np = None

IMPORT_ROOT = DATA / "payment_imports"
IMPORT_ROOT.mkdir(parents=True, exist_ok=True)

MAX_FILE_MB = 20
MAX_ROWS = 800            # 单次最多返回的候选记录
MAX_SKIP_NOTE = 40        # 最多回传的跳过行说明
MAX_TEXT_CHARS = 300000
OCR_TIME_BUDGET = 14      # 单张图片试遍所有预处理变体的总时间上限（秒）

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PKG = "{http://schemas.openxmlformats.org/package/2006/relationships}"

RECEIPT_TYPES = ["Advance", "Supplemental", "B/L payment", "Retention", "Other"]
TYPE_LABEL = {"Advance": "预付款", "Supplemental": "补充协议",
              "B/L payment": "提单款", "Retention": "尾款", "Other": "其他"}

# 支持的格式：kind 决定走哪条文本层通道
FORMATS = [
    {"ext": "xlsx", "label": "Excel 工作簿", "kind": "table"},
    {"ext": "xlsm", "label": "Excel 工作簿（含宏）", "kind": "table"},
    {"ext": "csv", "label": "CSV 表格", "kind": "table"},
    {"ext": "tsv", "label": "TSV 表格", "kind": "table"},
    {"ext": "docx", "label": "Word 文档", "kind": "table"},
    {"ext": "pdf", "label": "PDF（需含文字层）", "kind": "table"},
    {"ext": "txt", "label": "纯文本 / 导出流水", "kind": "text"},
    {"ext": "md", "label": "Markdown", "kind": "text"},
    {"ext": "log", "label": "日志 / 文本流水", "kind": "text"},
    {"ext": "eml", "label": "邮件（.eml）", "kind": "text"},
    {"ext": "png", "label": "图片 / 截图（OCR）", "kind": "image"},
    {"ext": "jpg", "label": "图片 / 拍照（OCR）", "kind": "image"},
    {"ext": "jpeg", "label": "图片 / 拍照（OCR）", "kind": "image"},
    {"ext": "bmp", "label": "图片（OCR）", "kind": "image"},
    {"ext": "webp", "label": "图片（OCR）", "kind": "image"},
    {"ext": "tif", "label": "扫描件（OCR）", "kind": "image"},
    {"ext": "tiff", "label": "扫描件（OCR）", "kind": "image"},
]
FORMAT_MAP = {f["ext"]: f for f in FORMATS}
IMAGE_EXT = {"png", "jpg", "jpeg", "bmp", "gif", "webp", "tif", "tiff"}
LEGACY_EXT = {"xls": "旧版 .xls 二进制格式无法直接读取，请在 Excel 中另存为 .xlsx 后上传",
              "doc": "旧版 .doc 二进制格式无法直接读取，请另存为 .docx 或 PDF 后上传"}


# ------------------------------------------------------------------ 基础工具

def _decode_bytes(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030", "big5", "utf-16", "latin-1"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", "replace")


def _safe_name(name: str, limit: int = 120) -> str:
    s = re.sub(r"[\\/:*?\"<>|\r\n\t\x00-\x1f]", "_", str(name or "")).strip(" .")
    return s[:limit] or "未命名"


def _col_index(ref: str) -> int:
    """A1 → 0，AA1 → 26。空引用返回 -1。"""
    m = re.match(r"([A-Za-z]+)", ref or "")
    if not m:
        return -1
    n = 0
    for ch in m.group(1).upper():
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _excel_serial_to_iso(v: float) -> str:
    try:
        base = datetime(1899, 12, 30)
        return (base + timedelta(days=float(v))).strftime("%Y-%m-%d")
    except Exception:
        return ""


def _cell_text(cell) -> str:
    """取一个 <c> 的显示值。兼容 s/inlineStr/str/b/d/公式结果。"""
    t = cell.get("t") or "n"
    if t == "inlineStr":
        return "".join((x.text or "") for x in cell.iter(S + "t")).strip()
    v = cell.find(S + "v")
    val = (v.text or "") if v is not None else ""
    if t == "b":
        return "TRUE" if val.strip() == "1" else "FALSE"
    return val.strip()


# ------------------------------------------------------------------ 文本层

def _read_xlsx(path: Path) -> dict:
    """按单元格坐标还原二维表，保留真实列位置（这是识别准确率的地基）。"""
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        shared = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall(S + "si"):
                shared.append("".join((x.text or "") for x in si.iter(S + "t")))
        # 工作表名（尽力而为，取不到就用 sheetN）
        sheet_names = {}
        try:
            wb = ET.fromstring(z.read("xl/workbook.xml"))
            rels = {}
            if "xl/_rels/workbook.xml.rels" in names:
                rr = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
                for rel in rr.findall(PKG + "Relationship"):
                    rels[rel.get("Id")] = rel.get("Target", "")
            for i, sh in enumerate(wb.iter(S + "sheet")):
                rid = sh.get(R + "id")
                tgt = str(rels.get(rid, "")).replace("\\", "/").lstrip("/")
                if tgt and not tgt.startswith("xl/"):
                    tgt = "xl/" + tgt
                sheet_names[tgt or ("xl/worksheets/sheet%d.xml" % (i + 1))] = \
                    sh.get("name") or ("工作表%d" % (i + 1))
        except Exception:
            pass

        sheets = []
        sheet_files = sorted([n for n in names
                              if re.match(r"xl/worksheets/sheet\d+\.xml$", n)],
                             key=lambda n: int(re.findall(r"(\d+)", n)[-1]))
        for sf in sheet_files[:6]:
            root = ET.fromstring(z.read(sf))
            grid = {}
            max_col = 0
            for row in root.iter(S + "row"):
                r_idx = int(row.get("r") or (len(grid) + 1))
                cells = {}
                seq = 0
                for cell in row.findall(S + "c"):
                    idx = _col_index(cell.get("r"))
                    if idx < 0:
                        idx = seq
                    seq = idx + 1
                    val = _cell_text(cell)
                    if val == "":
                        continue
                    if cell.get("t") == "s" and val.isdigit():
                        k = int(val)
                        val = shared[k] if k < len(shared) else val
                    elif cell.get("t") == "d":
                        val = val[:10]
                    cells[idx] = val
                    max_col = max(max_col, idx)
                if cells:
                    grid[r_idx] = cells
            if not grid:
                continue
            max_row = max(grid)
            rows = []
            for r in range(1, max_row + 1):
                cells = grid.get(r) or {}
                rows.append([cells.get(ci, "") for ci in range(max_col + 1)])
            # 去掉整行为空的尾部
            while rows and not any(str(x).strip() for x in rows[-1]):
                rows.pop()
            if rows:
                sheets.append({"name": sheet_names.get(sf, "工作表"), "rows": rows})
    if not sheets:
        return {"ok": False, "code": "no_table",
                "message": "工作簿里没有读到任何有内容的单元格", "hint": "请确认文件不是空表或受密码保护。"}
    return {"ok": True, "sheets": sheets, "method": "ooxml"}


def _read_csv(path: Path) -> dict:
    text = _decode_bytes(path.read_bytes())
    sample = "\n".join(text.splitlines()[:20])
    best, best_score = ",", -1
    for d in (",", ";", "\t", "|"):
        score = sum(line.count(d) for line in sample.splitlines()[:10])
        if score > best_score:
            best, best_score = d, score
    try:
        rows = [[str(c).strip() for c in r] for r in
                csv.reader(io.StringIO(text), delimiter=best)]
    except Exception as e:
        return {"ok": False, "code": "parse_error",
                "message": "CSV 解析失败：%s" % str(e)[:120],
                "hint": "请用 Excel 打开后另存为 .xlsx 再上传。"}
    rows = [r for r in rows if any(x.strip() for x in r)]
    if not rows:
        return {"ok": False, "code": "no_table", "message": "CSV 没有数据行",
                "hint": "请确认文件内容非空。"}
    return {"ok": True, "sheets": [{"name": path.stem, "rows": rows}],
            "method": "csv:%s" % ("tab" if best == "\t" else best)}


def _read_docx(path: Path) -> dict:
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml")
    root = ET.fromstring(xml)
    body = root.find(W + "body")
    sheets, paragraphs = [], []
    if body is None:
        return {"ok": False, "code": "no_table", "message": "Word 文档结构异常",
                "hint": "请另存为 .docx 或复制表格内容到 Excel 后上传。"}

    def table_rows(tbl):
        out = []
        for tr in tbl.findall(W + "tr"):
            cells = []
            for tc in tr.findall(W + "tc"):
                cells.append("".join((t.text or "") for t in tc.iter(W + "t")).strip())
            if any(cells):
                out.append(cells)
        return out

    idx = 0
    for el in list(body):
        tag = el.tag
        if tag == W + "tbl":
            rows = table_rows(el)
            if len(rows) >= 1:
                idx += 1
                sheets.append({"name": "表格%d" % idx, "rows": rows})
        elif tag == W + "p":
            t = "".join((x.text or "") for x in el.iter(W + "t")).strip()
            if t:
                paragraphs.append(t)
        elif tag == W + "sdt":
            for tbl in el.iter(W + "tbl"):
                rows = table_rows(tbl)
                if rows:
                    idx += 1
                    sheets.append({"name": "表格%d" % idx, "rows": rows})
    if paragraphs:
        # 段落作为补充表：一行一条，供 key: value 或整行流水解析
        sheets.append({"name": "正文段落", "rows": [[p] for p in paragraphs],
                       "loose": True})
    if not sheets:
        return {"ok": False, "code": "no_table",
                "message": "Word 文档里没有表格，也没有可读正文",
                "hint": "请把收款明细整理成表格后上传，或改用 Excel / CSV。"}
    return {"ok": True, "sheets": sheets, "method": "ooxml"}


def _split_line(line: str) -> list:
    line = line.rstrip()
    if "\t" in line:
        return [c.strip() for c in line.split("\t")]
    if line.count("|") >= 2:
        return [c.strip() for c in line.strip().strip("|").split("|")]
    parts = re.split(r"\s{2,}", line.strip())
    if len(parts) >= 2:
        return [p.strip() for p in parts]
    return [line.strip()]


def _read_text_like(path: Path) -> dict:
    text = _decode_bytes(path.read_bytes())
    lines = [ln for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    rows = []
    for ln in lines:
        if not ln.strip():
            continue
        rows.append(_split_line(ln))
    if not rows:
        return {"ok": False, "code": "no_table", "message": "文件没有可读文本",
                "hint": "请确认文件内容非空。"}
    # 单列行占比很高时，说明是自然语言/流式文本，仍按行解析但标记 loose
    single = sum(1 for r in rows if len(r) == 1)
    return {"ok": True, "sheets": [{"name": path.stem, "rows": rows,
                                    "loose": single > len(rows) * 0.8}],
            "method": "text"}


DATE_START_RE = re.compile(
    r"(?=(?:20\d{2}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]20\d{2}))")


def _reflow_flat_text(text: str) -> str:
    """有些 PDF 抽取器会把整页文本压成一行。以日期为锚点重新断行。"""
    if not text or text.count("\n") >= 3:
        return text
    parts = [p.strip() for p in DATE_START_RE.split(text) if p.strip()]
    if len(parts) < 2:
        return text
    return "\n".join(parts)


def _read_pdf(path: Path) -> dict:
    import parser as doc_parser
    parsed = doc_parser.parse_file(path, {"parser": "pdftext", "id": "pdftext"})
    if not parsed.get("ok"):
        return {"ok": False, "code": "no_text_layer",
                "message": "PDF 没有可提取的文字层（多为扫描件或图片导出）",
                "hint": "请把扫描件改用 OCR 转文字后上传 txt，或上传银行导出的 Excel/CSV 流水。"}
    text = _reflow_flat_text(parsed.get("text") or "")
    rows = [_split_line(ln) for ln in text.split("\n") if ln.strip()]
    if not rows:
        return {"ok": False, "code": "no_table", "message": "PDF 文本层为空",
                "hint": "请改用 Excel/CSV 流水。"}
    single = sum(1 for r in rows if len(r) == 1)
    # 列数参差不齐（如 pdftotext 把列间距压成单个空格，表头只剩一格）时，
    # 按表格切列会错位，改按行宽松识别
    widths = {len(r) for r in rows if len(r) > 1}
    ragged = len(widths) > 1 or (rows and len(rows[0]) == 1 and widths)
    return {"ok": True, "sheets": [{"name": path.stem, "rows": rows,
                                    "loose": bool(ragged) or single > len(rows) * 0.7}],
            "method": parsed.get("method", "pdftext")}


# ------------------------------------------------------------------ 图片 OCR 层
# 图片没有文字层，必须先 OCR。OCR 返回的是「文字块 + 坐标」，不是表格：
# 若直接把每个块当成一行，同一条流水会被拆成「日期」「金额」「流水号」三行，
# 所以这里要把同一水平带上的块按 x 重新拼成一行，再用间隙还原列。

def _has_module(name: str) -> bool:
    try:
        import importlib.util
        return importlib.util.find_spec(name) is not None
    except Exception:
        return False


_OCR_ENGINE = None
_OCR_ENGINE_ERR = ""


def _rapid_engine():
    global _OCR_ENGINE, _OCR_ENGINE_ERR
    if _OCR_ENGINE is not None:
        return _OCR_ENGINE
    try:
        try:
            from rapidocr import RapidOCR
        except Exception:
            from rapidocr_onnxruntime import RapidOCR
        _OCR_ENGINE = RapidOCR()
    except Exception as e:                      # 模型缺失 / 依赖不全
        _OCR_ENGINE_ERR = str(e)[:200]
        _OCR_ENGINE = False
    return _OCR_ENGINE


def ocr_providers() -> list:
    """当前可用的 OCR 能力，按「离线性 → 精度」排序。"""
    out = []
    if _has_module("rapidocr") or _has_module("rapidocr_onnxruntime"):
        out.append("rapidocr")
    if sys.platform == "win32":
        out.append("windows")
    try:
        if ai_status().get("ready") and not ai_text_only():
            out.append("vision")
    except Exception:
        pass
    return out


def _rapid_boxes(path: Path) -> list:
    """调 RapidOCR，统一成 [(x0,y0,x1,y1,text)]，兼容 1.x / 3.x 返回结构。"""
    eng = _rapid_engine()
    if not eng:
        raise RuntimeError(_OCR_ENGINE_ERR or "OCR 引擎未就绪")
    out = eng(str(path))
    items = []
    if hasattr(out, "txts"):                     # rapidocr 3.x
        txts = list(getattr(out, "txts") or [])
        boxes = getattr(out, "boxes", None)
        if boxes is not None:
            for i, b in enumerate(boxes):
                try:
                    xs = [float(p[0]) for p in b]
                    ys = [float(p[1]) for p in b]
                except Exception:
                    continue
                items.append([min(xs), min(ys), max(xs), max(ys),
                              str(txts[i]) if i < len(txts) else ""])
    elif isinstance(out, (tuple, list)) and out and isinstance(out[0], list):
        for item in out[0]:                      # rapidocr 1.x
            if not item or len(item) < 2:
                continue
            quad, txt = item[0], item[1]
            try:
                xs = [float(p[0]) for p in quad]
                ys = [float(p[1]) for p in quad]
            except Exception:
                continue
            items.append([min(xs), min(ys), max(xs), max(ys), str(txt)])
    return [b for b in items if b[4].strip()]


# Windows 自带 OCR（Windows.Media.Ocr）：无需安装，但需要 PowerShell 5.1。
# 输出每行「x0,y0,x1,y1<TAB>文字」，行序与坐标由 Python 侧再排。
_WIN_OCR_PS = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$m = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
  $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' }
$asTask = $m[0]
function Await($t, $ty) {
  $at = $asTask.MakeGenericMethod($ty); $nt = $at.Invoke($null, @($t))
  $nt.Wait(-1) | Out-Null; $nt.Result }
[void][Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime]
[void][Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$f = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($args[0])) ([Windows.Storage.StorageFile])
$s = Await ($f.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$dec = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($s)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bmp = Await ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $eng) { Write-Output 'NO_ENGINE'; exit 0 }
$res = Await ($eng.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
$sb = New-Object System.Text.StringBuilder
foreach ($line in $res.Lines) {
  foreach ($w in $line.Words) {
    $r = $w.BoundingRect
    [void]$sb.AppendLine([string]$r.X + ',' + [string]$r.Y + ',' +
                         [string]($r.X + $r.Width) + ',' + [string]($r.Y + $r.Height) + "`t" + $w.Text)
  }
}
# 关键：必须写成 UTF-8 文件。直接写 stdout 会按控制台代码页（中文 Windows 为 GBK）编码，
# 中文与全角逗号会被解码成乱码，进而把 2,180,272.00 读成 272。
[System.IO.File]::WriteAllText($args[1], $sb.ToString(), [System.Text.UTF8Encoding]::new($false))
"""


def _windows_boxes(path: Path) -> list:
    if sys.platform != "win32":
        raise RuntimeError("Windows OCR 仅在 Windows 上可用")
    exe = shutil.which("powershell") or shutil.which("pwsh")
    if not exe:
        raise RuntimeError("未找到 PowerShell，无法调用系统 OCR")
    tag = hashlib.md5(("%s|%s" % (path, os.getpid())).encode("utf-8")).hexdigest()[:8]
    tmp = Path(tempfile.gettempdir()) / ("crm_ocr_%s.ps1" % tag)
    out_f = Path(tempfile.gettempdir()) / ("crm_ocr_%s.txt" % tag)
    tmp.write_text(_WIN_OCR_PS, encoding="utf-8-sig")
    try:
        from core import win_no_window_kwargs
        r = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden",
                            "-ExecutionPolicy", "Bypass", "-File", str(tmp),
                            str(path), str(out_f)],
                           capture_output=True, timeout=120,
                           **win_no_window_kwargs())
        if out_f.exists():
            out = out_f.read_text(encoding="utf-8", errors="replace")
        else:
            out = (r.stdout or b"").decode("utf-8", "replace")
    finally:
        for f in (tmp, out_f):
            try:
                f.unlink()
            except Exception:
                pass
    if "NO_ENGINE" in out:
        raise RuntimeError("系统未安装 OCR 语言包")
    if r.returncode != 0 and not out.strip():
        err = (r.stderr or b"").decode("utf-8", "replace").strip()[:160]
        raise RuntimeError("系统 OCR 调用失败：%s" % (err or "无输出"))
    items = []
    for ln in out.splitlines():
        if "\t" not in ln:
            continue
        coord, text = ln.split("\t", 1)
        try:
            x0, y0, x1, y1 = [float(v) for v in coord.split(",")[:4]]
        except Exception:
            continue
        if text.strip():
            items.append([x0, y0, x1, y1, text])
    return items


FULLWIDTH_NUM = str.maketrans("０１２３４５６７８９，．、／－（）", "0123456789,./,-()")


def _repair_ocr_numbers(text: str) -> str:
    """修复 OCR 对数字的常见误读，只动「数字与数字之间」的位置。

    实测样例（Windows OCR 中文引擎）：2,180,272.00 → 「2 ح 180 ح 272 ح 00」，
    若不修复会解析成 272。规则：
      1) 数字之间的非标准符号（含全角逗号、阿拉伯字母等）→ 逗号
      2) 数字之间的空格，且右侧正好 3 位 → 逗号
      3) 「1,234,56」末段 1~2 位 → 小数点
    """
    if not text:
        return text
    s = str(text).translate(FULLWIDTH_NUM)
    # 0a) 汉字之间的空格：Windows OCR 按「词」切块，会把「收 到 货 款」拆开，
    #     导致「收到 / 收款」这类语义匹配失效，必须先把 CJK 之间的空格去掉
    s = re.sub(r"(?<=[\u4e00-\u9fff])[ \t]+(?=[\u4e00-\u9fff])", "", s)
    # 0b) 数字与 , . 之间的空格：Windows OCR 会输出「2 , 180 , 272 . 00」
    s = re.sub(r"(?<=\d)[ \t]*([.,])[ \t]*(?=\d)", r"\1", s)
    s = re.sub(r"(?<=\d)[ \t]*[^\dA-Za-z\s.,:/\-]{1,3}[ \t]*(?=\d)", ",", s)
    s = re.sub(r"(?<=\d)[ \t]+(?=\d{3}(?!\d))", ",", s)
    s = re.sub(r"(?<=\d),(?=\d{1,2}(?!\d))", ".", s)
    return s


def _ocr_looks_weak(text: str) -> bool:
    """OCR 文本质量粗判：替换符过多、或数字区出现大量非数字符号。"""
    t = str(text or "")
    if not t:
        return True
    bad = t.count("\ufffd") + t.count("??")
    return bad > max(2, len(t) // 200)


DATE_LIKE = re.compile(r"(?:20\d{2}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]20\d{2})")
MONEY_LIKE = re.compile(r"\d[\d,]*\.\d{2}")


def _ocr_score(lines: list) -> int:
    """给 OCR 结果打分：读到日期 / 金额 / 成词的中文 各计分，垃圾行扣分。

    比「看图片清晰度」可靠——同一张图不同预处理得出的文本，好坏用它裁决。
    """
    sc = 0
    for ln in lines or []:
        t = str(ln)
        if DATE_LIKE.search(t):
            sc += 3
        if MONEY_LIKE.search(t):
            sc += 3
        if re.search(r"[\u4e00-\u9fff]{2,}", t):
            sc += 1
        body = re.sub(r"\s", "", t)
        if body:
            good = sum(1 for ch in body if ch.isalnum() or ch in ".,:/-%$¥")
            if good / float(len(body)) < 0.6:
                sc -= 2
    return sc


def _otsu_threshold(gray) -> int:
    """Otsu 全局阈值：反光/低对比度扫描件二值化用，比固定阈值稳。"""
    hist = gray.histogram()[:256]
    total = sum(hist)
    if not total:
        return 128
    sum_all = sum(i * h for i, h in enumerate(hist))
    sum_b = w_b = 0
    best_t, best_v = 128, -1.0
    for t in range(256):
        w_b += hist[t]
        if not w_b:
            continue
        w_f = total - w_b
        if not w_f:
            break
        sum_b += t * hist[t]
        m_b = sum_b / w_b
        m_f = (sum_all - sum_b) / w_f
        v = w_b * w_f * (m_b - m_f) ** 2
        if v > best_v:
            best_v, best_t = v, t
    return best_t


def _deskew_angle(gray) -> float:
    """用水平投影方差找倾斜角（拍照/扫描件常见 ±6°）。

    文字行越水平，行投影的峰谷越分明（方差越大）。在小角度范围内粗扫，
    不需要霍夫变换，代价低且对整页单据足够准。
    """
    if np is None:
        return 0.0
    w, h = gray.size
    k = 900.0 / max(w, h)
    g = gray.resize((max(1, int(w * k)), max(1, int(h * k))), Image.BILINEAR) \
        if k < 1 else gray
    best_ang, best_score = 0.0, -1.0
    for ang in (-6.0, -4.5, -3.0, -1.5, 0.0, 1.5, 3.0, 4.5, 6.0):
        rot = g.rotate(ang, resample=Image.BILINEAR, fillcolor=255)
        arr = 255.0 - np.asarray(rot, dtype=np.float32)
        score = float(arr.sum(axis=1).var())
        if score > best_score:
            best_score, best_ang = score, ang
    if abs(best_ang) < 0.6:              # 已经够正，不做无意义的插值
        return 0.0
    return best_ang


def _remove_glare(im):
    """压掉拍照高光/反光：只在「接近纯白」的高亮区域用中值替换。

    手机拍回单常见一块镜面反光，字符被冲成白片；整图滤波会糊掉正文，
    所以用亮度掩膜限定修复范围——只补高光斑，不动其他地方。
    """
    if np is None or ImageFilter is None:
        return im
    try:
        g = im.convert("L")
        arr = np.asarray(g)
        mask = arr >= 242
        if mask.mean() < 0.002:          # 几乎没有高光，不做处理
            return im
        med = g.filter(ImageFilter.MedianFilter(5))
        out = np.asarray(med).copy()
        out[mask] = np.asarray(med)[mask]
        # 高光边缘做一次轻量膨胀，避免留下硬边
        soft = np.asarray(g.filter(ImageFilter.MaxFilter(3))) >= 242
        out[soft & ~mask] = np.asarray(med)[soft & ~mask]
        return Image.fromarray(out.astype("uint8"), "L")
    except Exception:
        return im


def _ocr_variants(path: Path) -> dict:
    """按场景生成预处理变体：清晰度不同，最优前处理不同。

    - up    ：短边放大到 1400 + 自动对比度（低分辨率截图，最常用）
    - deskew：先纠倾角再放大（拍照/扫描歪斜）
    - bin   ：去反光 + Otsu 二值化（手机拍、带高光、灰底）
    每个变体都只在「上一遍结果不够好」时才会被使用，见 _ocr_run。
    """
    out = {}
    if Image is None:
        return out
    try:
        im0 = Image.open(str(path))
    except Exception:
        return out
    try:
        base = im0.convert("L")
        w, h = base.size
        short = min(w, h)
        k = min(3.0, 1400.0 / max(1, short)) if short < 1200 else 1.0

        def _save(name, img):
            f = Path(tempfile.gettempdir()) / ("crm_ocrp_%s_%s.png" % (
                hashlib.md5(("%s|%s" % (path, os.getpid())).encode("utf-8")).hexdigest()[:8],
                name))
            img.save(str(f), "PNG", optimize=True)
            out[name] = f

        if k > 1.0:
            up = base.resize((int(w * k), int(h * k)), Image.LANCZOS)
        else:
            up = base
        _save("up", ImageOps.autocontrast(up, cutoff=1))

        ang = _deskew_angle(base)
        if ang:
            rot = base.rotate(ang, resample=Image.BICUBIC, expand=True, fillcolor=255)
            rw, rh = rot.size
            rk = min(3.0, 1400.0 / max(1, min(rw, rh))) if min(rw, rh) < 1200 else 1.0
            if rk > 1.0:
                rot = rot.resize((int(rw * rk), int(rh * rk)), Image.LANCZOS)
            _save("deskew", ImageOps.autocontrast(rot, cutoff=1))

        clean = _remove_glare(base)
        t = _otsu_threshold(clean)
        bw = clean.point(lambda v, _t=t: 255 if v > _t else 0)
        if k > 1.0:
            bw = bw.resize((int(w * k), int(h * k)), Image.LANCZOS)
        _save("bin", bw)
    except Exception:
        pass
    return out


def _ocr_prepare(path: Path) -> Path:
    """兼容旧调用：返回 up 变体（放大 + 灰度 + 自动对比度）。"""
    v = _ocr_variants(path)
    return v.get("up") or path


def _stitch_amount_tokens(line: str) -> str:
    """把被 OCR 拆开的金额拼回去（只在含金额语义的行上做，避免误伤日期）。

    例：`金额 988 000 00` → `金额 988,000.00`；`￥988, 000.00` 已由通用规则处理。
    """
    if not re.search(r"(金额|合计|元|￥|¥|\$|€|£|amount|total)", line, re.I):
        return line
    s = line

    def _join(m):
        head, tail = m.group(1), m.group(2)
        if len(tail) == 3 and re.fullmatch(r"\d{1,3}", head):
            return head + "," + tail
        if len(tail) == 2 and re.fullmatch(r"\d{1,3}(?:,\d{3})*", head):
            return head + "." + tail
        return m.group(0)

    s = re.sub(r"(?<!\d)(\d{1,3})\s+(\d{3})(?!\d)", _join, s)
    s = re.sub(r"(?<!\d)(\d{1,3}(?:,\d{3})+)\s+(\d{2})(?!\d)", _join, s)
    # 「. 00」被空格拆开：只在分隔符两侧确实有空格时才拼，且**保留原分隔符**。
    # 早前写成把 [.,] 一律换成 "."，会把正确的 988,000.00 改成 988.000.00，
    # 于是千分位被当成小数点，金额只剩 988 —— 这类「修复比不修更糟」的规则必须收紧。
    s = re.sub(r"(?<=\d)\s+([.,])\s*(?=\d)", r"\1", s)
    return s



def _boxes_to_rows(items: list) -> list:
    """文字块 → 二维行：同水平带聚成一行，行内按 x 排序，间隙 ≥8px 视为列分隔。"""
    if not items:
        return []
    items = sorted(items, key=lambda b: (b[1], b[0]))
    groups, cur = [], [items[0]]
    for b in items[1:]:
        h = max(1.0, cur[-1][3] - cur[-1][1])
        cy = (cur[-1][1] + cur[-1][3]) / 2.0
        if abs((b[1] + b[3]) / 2.0 - cy) <= h * 0.55:
            cur.append(b)
        else:
            groups.append(cur)
            cur = [b]
    groups.append(cur)

    rows = []
    for g in groups:
        g.sort(key=lambda b: b[0])
        parts, prev, prev_txt = [], None, ""
        for b in g:
            txt = b[4].strip()
            if prev is not None:
                gap = b[0] - prev
                sep = "  " if gap > 8 else " "
                # 数字被切成多个块时（Windows OCR 会把 215,483.69 拆成
                # 「21」+「5,483」+「69」，还可能丢掉小数点），按位数还原分隔符：
                # 右侧正好 3 位 → 千分位；正好 2 位 → 小数；否则直接拼。
                if gap <= 20 and re.fullmatch(r"[\d.,]+", txt or "") and \
                        re.fullmatch(r"[\d.,]+", prev_txt or ""):
                    if re.fullmatch(r"\d{3}", txt) and prev_txt.endswith(tuple("0123456789")):
                        sep = ","
                    elif re.fullmatch(r"\d{2}", txt) and prev_txt.endswith(tuple("0123456789")):
                        sep = "."
                    else:
                        sep = ""
                parts.append(sep)
            parts.append(txt)
            prev, prev_txt = b[2], txt
        line = "".join(parts).strip()
        if line:
            rows.append(line)
    return rows


def _read_image(path: Path, fast: bool = False) -> dict:
    provs = ocr_providers()
    if not provs:
        return {"ok": False, "code": "need_ocr",
                "message": "本机没有可用的 OCR 引擎，图片无法转成文字",
                "hint": "任选一种：① 执行 pip install rapidocr onnxruntime 后重启程序（推荐，离线可用）；"
                        "② 在「识别引擎设置」里配置兼容 OpenAI 的多模态模型，用视觉模型识别；"
                        "③ 先用手机/扫描软件的「提取文字」功能导出 txt 再上传。"}
    errs = []
    preps = {} if fast else _ocr_variants(path)          # 收款回单多遍择优；提单 fast 模式优先原图直出
    try:
        return _ocr_run(path, preps, provs, errs, fast=fast)
    finally:
        for f in (preps or {}).values():
            try:
                f.unlink()
            except Exception:
                pass


def _ocr_pass(provider: str, img: Path) -> tuple:
    """跑一次 OCR，返回 (lines, 错误说明)。"""
    try:
        if provider == "rapidocr":
            items = _rapid_boxes(img)
        else:
            items = _windows_boxes(img)
    except Exception as e:
        return None, str(e)[:120]
    if not items:
        return None, "未识别到文字（图片可能过小、过糊或空白）"
    lines = [_repair_ocr_numbers(x) for x in _boxes_to_rows(items)]
    if not lines:
        return None, "识别结果为空"
    return lines, ""


def _ocr_usable(lines: list) -> bool:
    """OCR 文本是否已经「能成一条收款」：有金额 + 有日期，或至少两者都在。"""
    if not lines:
        return False
    txt = "\n".join(lines)
    has_amt = bool(MONEY_LIKE.search(txt)) or bool(re.search(r"[￥¥]\s*\d[\d,]{3,}", txt))
    has_date = bool(DATE_LIKE.search(txt))
    return has_amt and has_date


def _ocr_rank(lines: list) -> tuple:
    """给一遍 OCR 结果打分：通用文字质量 + 「能否拼出可信的收款」。

    只看 _ocr_score 会被「行数多但金额读错」的结果骗到（实测倾斜图把流水号
    读成金额，行分反而更高），所以必须把单据级解析的置信度并入评分。
    """
    if not lines:
        return -1, 0.0
    sc = _ocr_score(lines)
    try:
        d = _records_from_document("\n".join(lines), [], "")
    except Exception:
        d = {"rows": []}
    conf = float(d["rows"][0]["confidence"]) if d.get("rows") else 0.0
    if d.get("rows"):
        sc += 14 + int(conf * 10)
    elif d.get("kind") == "receipt":
        sc += 4                      # 认得出是回单、但缺字段：聊胜于无
    return sc, conf


def _ocr_run(path: Path, preps: dict, provs: list, errs: list, fast: bool = False) -> dict:
    """按「原图 → 预处理变体」多遍识别，用质量分裁决，取最优结果。

    单一预处理并不总更好：干净截图放大后反而会怪，拍照件不纠倾却必然错行。
    所以这里不预设谁更优，而是同一张图跑多遍，用 _ocr_rank 选赢家；
    一旦某遍已经拼出高置信度的收款记录（或 fast 模式下原图已读出充足文本）就立即收工。
    """
    for p in provs:
        if p == "vision":
            return _vision_read_image(path)
        best = None                      # (rank, conf, lines, variant)
        lines, err = _ocr_pass(p, path)
        if lines:
            rk, cf = _ocr_rank(lines)
            best = (rk, cf, lines, "原图")
        fast_enough = False
        if fast and best:
            joined_nospace = re.sub(r"\s+", "", "\n".join(best[2]))
            if len(joined_nospace) >= 40 or len(best[2]) >= 3:
                fast_enough = True
        # fast 模式下若原图结果太少，仅懒生成并尝试 1 个放大增强变体
        extra_preps = preps
        lazy_tmp = {}
        if fast and not fast_enough and not extra_preps:
            try:
                lazy_tmp = _ocr_variants(path)
                extra_preps = lazy_tmp
            except Exception:
                extra_preps = {}
        try:
            # 早停：已拼出高置信度收款，或 fast 模式下原图文字已充足，没必要再试变体
            if not fast_enough and not (best and best[1] >= 0.8):
                tried = 0
                max_tries = 1 if fast else 3
                deadline = time.time() + OCR_TIME_BUDGET
                for name, img in (extra_preps or {}).items():
                    if img == path or tried >= max_tries:
                        continue
                    if time.time() > deadline:
                        audit("OCR 变体 %s：超出 %ds 预算，停止尝试" % (path.name, OCR_TIME_BUDGET))
                        break
                    tried += 1
                    l2, e2 = _ocr_pass(p, img)
                    if not l2:
                        if e2:
                            errs.append("%s(%s): %s" % (p, name, e2))
                        continue
                    rk2, cf2 = _ocr_rank(l2)
                    tag = {"up": "放大增强", "deskew": "纠倾角", "bin": "去反光二值"}.get(name, name)
                    audit("OCR 变体 %s：%s 排名 %s（当前最优 %s）" %
                          (path.name, tag, rk2, best[0] if best else "-"))
                    if not best or rk2 > best[0]:
                        best = (rk2, cf2, l2, tag)
                    if best[1] >= 0.8:
                        break
        finally:
            for f in lazy_tmp.values():
                try:
                    f.unlink()
                except Exception:
                    pass
        if not best:
            errs.append("%s: %s" % (p, err))
            continue
        _rk, _cf, lines, variant = best
        rows = [_split_line(_stitch_amount_tokens(ln)) for ln in lines]
        multi = sum(1 for r in rows if len(r) >= 2)
        text = "\n".join(lines)
        quality = max(0.0, min(1.0, _ocr_score(lines) / 18.0))
        audit("图片 OCR 完成：%s 用 %s/%s，%d 行文字（多列 %d 行，质量 %.0f%%）" %
              (path.name, p, variant, len(rows), multi, quality * 100))
        return {"ok": True, "method": "ocr:%s" % p, "text": text,
                "ocr_variant": variant,
                "ocr_quality": round(quality, 2),
                "sheets": [{"name": path.stem, "rows": rows,
                            "loose": multi < max(1, len(rows) * 0.5)}]}
    return {"ok": False, "code": "ocr_failed",
            "message": "图片已读取，但没能识别出可用文字",
            "hint": "可能原因：图片分辨率太低 / 倾斜 / 反光 / 只有图形没有文字。"
                    "可换一张更清晰的正面截图，或直接上传银行导出的 Excel、CSV 流水。"
                    "（尝试过：%s）" % "；".join(errs[:3])}


def _vision_read_image(path: Path) -> dict:
    """兜底：把图片直接交给已配置的多模态模型读（需要接口支持 image_url）。"""
    st = ai_status()
    if not st.get("ready"):
        return {"ok": False, "code": "need_ocr", "message": "视觉模型未配置",
                "hint": "请在「识别引擎设置」里填写支持多模态的接口与密钥。"}
    s = ai_settings()
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    ext = path.suffix.lstrip(".").lower()
    mime = {"jpg": "jpeg", "jpeg": "jpeg", "png": "png", "bmp": "bmp",
            "webp": "webp", "gif": "gif", "tif": "tiff", "tiff": "tiff"}.get(ext, "png")
    body = {
        "model": s.get("model") or "gpt-4o-mini",
        "temperature": 0,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": "逐行转写这张图片里的全部文字，保留原有的行与列顺序，"
                                     "表格用两个以上空格分隔列。只输出文字，不要解释。"},
            {"type": "image_url",
             "image_url": {"url": "data:image/%s;base64,%s" % (mime, b64)}},
        ]}],
    }
    try:
        data = _post_json(s.get("endpoint"), body,
                          {"Authorization": "Bearer " + ai_key()},
                          int(s.get("timeout") or 60))
        text = data["choices"][0]["message"]["content"]
    except Exception as e:
        return {"ok": False, "code": "vision_failed",
                "message": "视觉模型识别失败：%s" % str(e)[:140],
                "hint": "请检查接口地址、模型是否支持图片输入，或改用本地 OCR。"}
    lines = [_repair_ocr_numbers(ln.strip()) for ln in str(text or "").splitlines()
             if ln.strip()]
    if not lines:
        return {"ok": False, "code": "ocr_failed", "message": "视觉模型没有返回文字",
                "hint": "换一张更清晰的图片，或改用本地 OCR。"}
    rows = [_split_line(ln) for ln in lines]
    return {"ok": True, "method": "ocr:vision", "text": "\n".join(lines),
            "sheets": [{"name": path.stem, "rows": rows, "loose": True}]}


# --------------------------------------------------------------- 合同金额提取
# 目标：从合同（docx/pdf/图片/文本）里找出「合同总金额」，供用户一键填入合同。
# 只给候选 + 原文证据，不自动写入——金额填错会连带影响全部付款进度。

CONTRACT_HINTS = [
    ("total", 0.90, r"(合同总金额|合同总额|合同总价|合同价款|合同金额|合同总价额|总合同额)"),
    ("total", 0.88, r"(?i)\b(total\s+contract\s+(?:value|amount|price)|contract\s+value|"
                    r"contract\s+amount|contract\s+price|total\s+contract\s+sum)\b"),
    ("sub", 0.80, r"(增补|补充协议|supplemental\s+agreement|amendment)"),
    ("weak", 0.65, r"(总金额|总价|合计金额|价税合计|货款合计|订单金额)"),
    ("weak", 0.50, r"(?i)\b(grand\s+total|total\s+amount|total\s+price|order\s+value|total)\b"),
]
CONTRACT_BAD = re.compile(
    r"(余额|已收|已付|未收|未付|欠款|应收|应付|定金|预付|尾款|税额|不含税|单价|"
    r"balance|outstanding|paid|unpaid|due|deposit|retention|down\s*payment)", re.I)


def _clean_evidence(line: str, limit: int = 120) -> str:
    s = re.sub(r"\s+", " ", str(line or "")).strip()
    return s[:limit]


def guess_contract_value(text: str, prefer_currency: str = "",
                         ocr: bool = False, ocr_quality: float = 0.0) -> dict:
    """在文本里找合同总金额。返回 {found, candidates, best}，全部带原文证据。

    ocr=True 表示文本来自图片识别：数字分隔符与字形都可能被误读，
    因此统一压低置信度并附核对提示——宁可让人多看一眼，也不能静默算错钱。
    """
    cands = []
    seen = set()
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line or len(line) > 400:
            continue
        for kind, weight, pat in CONTRACT_HINTS:
            m = re.search(pat, line, re.I)
            if not m:
                continue
            bad = CONTRACT_BAD.search(line)
            # 「合同总金额（不含税）」这类说明是合法的，只有整行在讲余额/已付才排除
            if bad and kind != "total" and not re.search(r"(合同总金额|合同总额|合同总价)", line):
                break
            tail = line[m.end():] if m.end() < len(line) else line
            head = line[:m.start()]
            scan = tail if re.search(r"\d", tail) else line
            amts = []
            for am in AMOUNT_RE.finditer(scan):
                val, cur, _iss = parse_amount(am.group(0))
                if val and val > 0:
                    amts.append((val, cur or "", am.group(0)))
            if not amts:
                continue
            val, cur, raw_amt = max(amts, key=lambda x: x[0])
            if val < 100 or val > 1e10:
                continue
            if not cur:
                cm = CUR_TOKEN_RE.search(line)
                if cm:
                    cur = CURRENCY_SIGN.get((cm.group(1) or cm.group(2) or
                                             cm.group(3) or "").strip(), "")
            conf = weight
            if cur:
                conf += 0.03
            if val >= 1000:
                conf += 0.02
            if prefer_currency and cur and cur.upper() == prefer_currency.upper():
                conf += 0.05
            if re.search(r"(大写|in\s+words|says?)", line, re.I):
                conf -= 0.05
            if kind == "weak" and len(head) > 40:
                conf -= 0.1
            key = (round(val, 2), cur.upper())
            if key in seen:
                continue
            seen.add(key)
            cands.append({"field": "supplemental_value" if kind == "sub" else "original_value",
                          "value": round(val, 2), "currency": cur.upper()[:3],
                          "confidence": round(max(0.2, min(0.99, conf)), 2),
                          "evidence": _clean_evidence(line),
                          "matched": m.group(0)[:40], "raw": raw_amt.strip()[:40]})
            break
    weak = _ocr_looks_weak(text) if ocr else False
    if ocr:
        # 上限随 OCR 质量走：识别得干净就允许到 0.90，糊图仍压到 0.5
        q = max(0.0, min(1.0, float(ocr_quality or 0)))
        cap = 0.50 if weak else round(0.72 + 0.18 * q, 2)
        for c in cands:
            c["confidence"] = round(min(c["confidence"], cap), 2)
            c.setdefault("issues", []).append(
                "来自图片 OCR：数字分隔符与字形可能被误读，请对照原件核对")
    cands.sort(key=lambda x: (-x["confidence"], -x["value"]))
    return {"found": bool(cands), "candidates": cands[:3],
            "best": cands[0] if cands else None,
            "from_ocr": bool(ocr), "weak": bool(weak)}


def read_document(path: Path, ext: str) -> dict:
    """统一入口：返回 {ok, sheets:[{name, rows, loose}], method} 或失败原因。"""
    try:
        if ext in ("xlsx", "xlsm"):
            return _read_xlsx(path)
        if ext in ("csv", "tsv"):
            return _read_csv(path)
        if ext == "docx":
            return _read_docx(path)
        if ext == "pdf":
            return _read_pdf(path)
        if ext in ("txt", "md", "log", "eml"):
            return _read_text_like(path)
        if ext in IMAGE_EXT:
            return _read_image(path)
    except zipfile.BadZipFile:
        return {"ok": False, "code": "parse_error",
                "message": "文件已损坏或实际格式与扩展名不符（压缩包结构损坏）",
                "hint": "请用 Excel/Word 打开后另存一份再上传。"}
    except Exception as e:
        return {"ok": False, "code": "parse_error",
                "message": "解析失败：%s" % str(e)[:160],
                "hint": "请确认文件能正常打开；也可另存为 .xlsx 或 .csv 后重试。"}
    return {"ok": False, "code": "unsupported_ext",
            "message": "暂不支持 .%s 格式" % ext,
            "hint": "支持 Excel / CSV / Word / PDF / 文本。"}


# ------------------------------------------------------------------ 数值与日期

CURRENCY_SIGN = {"USD": "USD", "US$": "USD", "美元": "USD", "美金": "USD", "$": "USD",
                 "CNY": "CNY", "RMB": "CNY", "人民币": "CNY", "￥": "CNY", "¥": "CNY",
                 "EUR": "EUR", "欧元": "EUR", "€": "EUR",
                 "GBP": "GBP", "英镑": "GBP", "£": "GBP",
                 "JPY": "JPY", "日元": "JPY"}
CUR_TOKEN_RE = re.compile(r"(?i)\b(USD|US\$|CNY|RMB|EUR|GBP|JPY|AED|SAR)\b|([$¥￥€£])|(美元|美金|人民币|欧元|英镑|日元)")
AMOUNT_RE = re.compile(
    r"(?:(?P<cur>USD|EUR|CNY|RMB|GBP|JPY|AED|SAR|US\$)\s?)?(?P<sym>[$¥￥€£])?\s?"
    # 三个分支按「长的优先」排列：欧陆 1.234,56 → 英美 1,234.56 → 无分隔 3200.00
    # 注意：不能写成 \d{1,3}([,\s]\d{3})*，否则 3200.00 会被截成 320
    r"(?P<num>\(?\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?\)?"
    r"|\(?\d{1,3}(?:[,\s\u00a0]\d{3})+(?:\.\d{1,2})?\)?"
    r"|\(?\d+(?:[.,]\d{1,2})?\)?)"
    r"\s?(?P<tail>CR|DR|贷|借)?", re.I)


def parse_amount(s) -> tuple:
    """金额字符串 → (数值, 币种, 问题列表)。识别失败返回 (None, None, [...])。"""
    issues = []
    if s is None:
        return None, None, issues
    raw = str(s).strip()
    if not raw or raw in ("-", "—", "/", "N/A", "n/a"):
        return None, None, issues

    cur = None
    m = CUR_TOKEN_RE.search(raw)
    if m:
        token = (m.group(1) or m.group(2) or m.group(3) or "").strip()
        cur = CURRENCY_SIGN.get(token.upper()) or CURRENCY_SIGN.get(token)
    body = raw
    body = re.sub(r"(?i)\b(USD|US\$|CNY|RMB|EUR|GBP|JPY|AED|SAR)\b", "", body)
    body = body.replace("美元", "").replace("美金", "").replace("人民币", "")
    body = body.replace("欧元", "").replace("英镑", "").replace("日元", "")
    for sym in ("$", "¥", "￥", "€", "£"):
        body = body.replace(sym, "")
    body = body.replace("\u00a0", " ").strip()

    # 反例保护：整句自然语言里既有日期又有金额时，不能把日期数字拼进金额
    if re.search(r"(?:19|20)\d{2}[-/.]\d{1,2}[-/.]\d{1,2}", raw):
        return None, cur, issues + ["含日期，不按金额解析"]
    if len(re.sub(r"[^\d]", "", body)) > 14:
        return None, cur, issues + ["数字位数过多，不像金额"]

    neg = False
    if body.startswith("(") and body.endswith(")"):
        neg, body = True, body[1:-1]
        issues.append("金额带括号，按正数处理")
    if re.search(r"(?i)\bDR\b|借$", body):
        neg = True
        issues.append("标记为借方/DR")
    body = re.sub(r"(?i)\b(CR|DR)\b", "", body)
    body = body.replace("贷", "").replace("借", "")
    if "-" in body:
        neg = True
    body = body.replace("-", "").strip()

    mult = 1.0
    if body.endswith("万"):
        mult, body = 10000.0, body[:-1]
        issues.append("按「万」换算")
    elif body.endswith("亿"):
        mult, body = 100000000.0, body[:-1]
        issues.append("按「亿」换算")
    elif body.endswith("千"):
        mult, body = 1000.0, body[:-1]
        issues.append("按「千」换算")

    body = re.sub(r"[^\d.,]", "", body)
    if not body or not re.search(r"\d", body):
        return None, cur, issues + ["没有数字"]

    has_comma, has_dot = "," in body, "." in body
    if has_comma and has_dot:
        if body.rfind(",") > body.rfind("."):        # 欧陆写法 1.234,56
            body = body.replace(".", "").replace(",", ".")
        else:
            body = body.replace(",", "")
    elif has_comma:
        if re.fullmatch(r"\d{1,3}(,\d{3})+", body):
            body = body.replace(",", "")
        elif body.count(",") == 1 and re.fullmatch(r"\d+,\d{1,2}", body):
            body = body.replace(",", ".")
        else:
            body = body.replace(",", "")
    elif has_dot:
        if re.fullmatch(r"\d{1,3}(\.\d{3}){2,}", body):
            body = body.replace(".", "")
        elif body.count(".") > 1:
            body = body.replace(".", "", body.count(".") - 1)
    try:
        val = float(body) * mult
    except Exception:
        return None, cur, issues + ["金额格式无法解析"]
    if abs(val) > 1e12:
        return None, cur, issues + ["金额超出合理范围"]
    return (round(-val if neg else val, 2)), cur, issues


MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}


def parse_date(s) -> tuple:
    """日期字符串 → (YYYY-MM-DD, 置信度, 问题)。失败返回 ("", 0, [...])。"""
    issues = []
    raw = str(s or "").strip()
    if not raw:
        return "", 0.0, issues
    txt = raw.replace("年", "-").replace("月", "-").replace("日", "")
    txt = re.sub(r"[T\s]+\d{1,2}:\d{2}(:\d{2})?.*$", "", txt)
    txt = txt.strip()

    m = re.search(r"(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})", txt)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return "%04d-%02d-%02d" % (y, mo, d), 1.0, issues
    m = re.fullmatch(r"(20\d{2})(\d{2})(\d{2})", txt)
    if m:
        return "%s-%s-%s" % (m.group(1), m.group(2), m.group(3)), 0.95, issues

    m = re.search(r"(\d{1,2})[-/.](\d{1,2})[-/.](20\d{2})", txt)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if a > 12 >= b:
            return "%04d-%02d-%02d" % (y, b, a), 0.9, ["按「月/日/年」解析"]
        if b > 12 >= a:
            return "%04d-%02d-%02d" % (y, a, b), 0.9, ["按「日/月/年」解析"]
        return "%04d-%02d-%02d" % (y, b, a), 0.75, ["日/月顺序不明确，按「月/日」解析"]

    m = re.search(r"(\d{1,2})[\s\-.]+([A-Za-z]{3,9})[\s,\-.]+(20\d{2})", txt)
    if m and m.group(2)[:3].lower() in MONTHS:
        return "%s-%02d-%02d" % (m.group(3), MONTHS[m.group(2)[:3].lower()],
                                 int(m.group(1))), 0.9, []
    m = re.search(r"([A-Za-z]{3,9})[\s\-.]+(\d{1,2})[\s,\-.]+(20\d{2})", txt)
    if m and m.group(1)[:3].lower() in MONTHS:
        return "%s-%02d-%02d" % (m.group(3), MONTHS[m.group(1)[:3].lower()],
                                 int(m.group(2))), 0.9, []

    # Excel 日期序列号（仅在日期列出现时才会走到这里）
    if re.fullmatch(r"\d{5}(\.\d+)?", txt):
        v = float(txt)
        if 20000 <= v <= 80000:
            iso = _excel_serial_to_iso(v)
            if iso:
                return iso, 0.85, ["日期为 Excel 序列号，已换算"]
    return "", 0.0, issues


def classify_type(*texts) -> str:
    t = " ".join([str(x or "") for x in texts]).lower()
    if not t.strip():
        return ""
    if re.search(r"预付|定金|首付|头款|advance|deposit|down ?payment|预收", t):
        return "Advance"
    if re.search(r"尾款|质保|retention|warranty|final payment|余额款", t):
        return "Retention"
    if re.search(r"补充|增补|补款|supplement|additional|variation", t):
        return "Supplemental"
    if re.search(r"提单|见提单|bl payment|b/l|against documents|shipping doc|提货", t):
        return "B/L payment"
    return ""


# ------------------------------------------------------------------ 结构层

ROLE_SYNONYMS = {
    "date": ["交易日期", "记账日期", "入账日期", "到账日期", "收款日期", "付款日期",
             "发生日期", "业务日期", "日期", "date", "txndate", "transactiondate",
             "valuedate", "postingdate", "bookingdate", "time"],
    "amount": ["收款金额", "到账金额", "入账金额", "实收金额", "贷方金额", "贷方发生额",
               "交易金额", "发生额", "金额", "amount", "creditamount", "credited",
               "receivedamount", "paidamount", "depositamount", "credit"],
    "debit": ["借方金额", "借方发生额", "支出金额", "付款金额", "debitamount",
              "debit", "withdrawal", "paidout"],
    "currency": ["币种", "币别", "货币", "结算币种", "currency", "ccy", "curr"],
    "ref": ["交易流水号", "银行流水号", "流水号", "交易编号", "交易号", "凭证号",
            "回单号", "水单号", "业务编号", "参考号", "transactionid", "txnid",
            "reference", "refno", "referenceno", "voucher", "serial", "docno"],
    "payer": ["付款方名称", "付款单位", "付款人", "汇款人", "汇款单位", "客户名称",
              "对方户名", "交易对手", "付款方", "客户", "payer", "remitter",
              "counterparty", "applicant", "sender", "from"],
    "type": ["款项性质", "费用类型", "交易类型", "业务类型", "摘要", "用途", "附言",
             "type", "purpose", "narrative", "description", "details", "particulars"],
    "batch": ["批次", "批号", "batch"],
    "remark": ["备注", "说明", "附注", "remark", "note", "memo"],
}

SUMMARY_RE = re.compile(
    r"(?i)(合计|总计|小计|累计|汇总|总额|期初|期末|上期|本期余额|当前余额|可用余额|"
    r"余额|total|subtotal|grandtotal|balance|opening|closing|carriedforward|broughtforward)")
HEADER_STOP_RE = re.compile(r"(?i)^(页|page|单位|account|账号|户名|币种[:：]|日期[:：])")


def _norm_cell(s) -> str:
    return re.sub(r"[\s\u3000:：()（）\[\]【】/\\_\-\.]+", "", str(s or "")).lower()


def _match_role(cell_norm: str) -> tuple:
    """返回 (role, quality)。quality: 3 精确 / 2 前后缀 / 1 包含。"""
    best = ("", 0)
    if not cell_norm or len(cell_norm) > 24:
        return best
    for role, syns in ROLE_SYNONYMS.items():
        for syn in syns:
            s = _norm_cell(syn)
            if not s:
                continue
            if cell_norm == s:
                q = 3
            elif cell_norm.startswith(s) or cell_norm.endswith(s):
                q = 2 if len(s) >= 2 else 0
            elif len(s) >= 2 and s in cell_norm:
                q = 1
            else:
                continue
            if q > best[1]:
                best = (role, q)
    return best


def detect_header(rows: list) -> dict:
    """在前 20 行找表头并做列语义对齐。"""
    best = None
    for ri, row in enumerate(rows[:20]):
        if not row:
            continue
        cand = {}
        for ci, cell in enumerate(row):
            role, q = _match_role(_norm_cell(cell))
            if role and q:
                if role not in cand or q > cand[role][1]:
                    cand[role] = (ci, q, str(cell).strip())
        # 数据行不像表头：有日期/金额角色但整格是纯数字
        roles = set(cand)
        if not {"date", "amount"} <= roles:
            continue
        score = sum(q for _, q, _ in cand.values()) + 2 * len(roles - {"remark"})
        if "ref" in roles:
            score += 1
        if best is None or score > best["score"]:
            best = {"index": ri, "cols": {r: v[0] for r, v in cand.items()},
                    "quality": {r: v[1] for r, v in cand.items()},
                    "labels": {r: v[2] for r, v in cand.items()},
                    "score": score}
    return best or {}


def profile_columns(rows: list) -> dict:
    """没有表头时的兜底：按列的日期率/金额率反推日期列与金额列。"""
    if len(rows) < 3:
        return {}
    ncol = max(len(r) for r in rows[:80])
    best_date, best_amt = (None, 0.0), (None, 0.0)
    BALANCE_RE = re.compile(r"(?i)余额|结余|结存|balance|可用|累计|账面|库存")
    for ci in range(ncol):
        vals = [str(r[ci]).strip() for r in rows[:80] if ci < len(r) and str(r[ci]).strip()]
        if len(vals) < 2:
            continue
        # 表头写的是「余额」，即使数字形态像金额也不能当收款
        head_txt = " ".join(str(rows[i][ci]) for i in range(min(2, len(rows)))
                            if ci < len(rows[i]))
        if BALANCE_RE.search(head_txt):
            continue
        dhit = sum(1 for v in vals if parse_date(v)[0])
        ahit = sum(1 for v in vals if (parse_amount(v)[0] or 0) > 0 and not parse_date(v)[0])
        dr, ar = dhit / len(vals), ahit / len(vals)
        if dr > best_date[1]:
            best_date = (ci, dr)
        if ar > best_amt[1]:
            best_amt = (ci, ar)
    if best_date[0] is None or best_amt[0] is None:
        return {}
    if best_date[1] < 0.5 or best_amt[1] < 0.5 or best_date[0] == best_amt[0]:
        return {}
    return {"index": -1, "cols": {"date": best_date[0], "amount": best_amt[0]},
            "quality": {"date": 1, "amount": 1},
            "labels": {"date": "推断的日期列", "amount": "推断的金额列"},
            "score": 1, "profiled": True}


# ------------------------------------------------------------------ 记录层

def _row_text(row: list) -> str:
    return " ".join(str(x).strip() for x in row if str(x).strip())


def _pick(row: list, idx) -> str:
    if idx is None or idx < 0 or idx >= len(row):
        return ""
    return str(row[idx] if row[idx] is not None else "").strip()


def _confidence(date_conf: float, mapped_amount: bool, ref: str, payer: str,
                rectype: str, header_quality: float) -> float:
    c = 0.5
    c += 0.14 * (date_conf or 0)
    c += 0.16 if mapped_amount else 0.04
    c += 0.07 if ref else 0
    c += 0.05 if payer else 0
    c += 0.05 if rectype else 0
    c += 0.05 if header_quality >= 0.75 else 0
    return round(max(0.35, min(0.97, c)), 2)


def _conf_label(c: float) -> str:
    return "high" if c >= 0.85 else ("medium" if c >= 0.65 else "low")


def extract_records(sheets: list, existing: list) -> dict:
    """把二维表转成候选收款记录。"""
    rows_out, skipped, warnings = [], [], []
    seen_in_doc = {}
    dup_inside = 0
    existing_keys = {_receipt_key(x) for x in existing}
    dup_existing = 0
    tables_used = 0
    merged_sheets = []

    for si, sheet in enumerate(sheets):
        rows = sheet.get("rows") or []
        if not rows:
            continue
        head = detect_header(rows)
        if not head:
            head = profile_columns(rows)
        if not head:
            continue
        tables_used += 1
        merged_sheets.append(sheet.get("name") or ("表%d" % (si + 1)))
        cols, quals = head["cols"], head.get("quality", {})
        hq = sum(quals.values()) / max(1, len(quals)) / 3.0
        start = (head["index"] + 1) if head["index"] >= 0 else 0

        for ri in range(start, len(rows)):
            row = rows[ri]
            if not row or not any(str(x).strip() for x in row):
                continue
            line_no = ri + 1
            text = _row_text(row)
            if not text:
                continue
            if len(text) < 4:
                continue

            # 合计 / 余额行：明确跳过，不当成收款
            if SUMMARY_RE.search(text) and not parse_date(_pick(row, cols.get("date")))[0]:
                skipped.append({"line": line_no, "reason": "合计/余额类行，已跳过",
                                "text": text[:160]})
                continue

            amt_raw = _pick(row, cols.get("amount"))
            debit_raw = _pick(row, cols.get("debit"))
            amt, amt_cur, amt_issues = parse_amount(amt_raw)
            mapped_amount = amt is not None

            if amt is None and debit_raw:
                dv, _, _ = parse_amount(debit_raw)
                if dv:
                    skipped.append({"line": line_no, "reason": "支出/借方金额，非收款",
                                    "text": text[:160]})
                    continue
            if amt is None:
                # 兜底：在整行里找最像金额的数
                cands = []
                for m in AMOUNT_RE.finditer(text):
                    if m.group("num") and (m.group("cur") or m.group("sym")):
                        v, c, _ = parse_amount(m.group(0))
                        if v:
                            cands.append((abs(v), v, c))
                if not cands:
                    if re.search(r"\d", text):
                        skipped.append({"line": line_no,
                                        "reason": "未找到可解析的金额", "text": text[:160]})
                    continue
                cands.sort(key=lambda x: -x[0])
                amt = cands[0][1]
                amt_cur = amt_cur or cands[0][2]
                amt_issues = amt_issues + ["金额取自整行文本，列位置为推断"]

            if amt is None or abs(amt) < 0.005:
                skipped.append({"line": line_no, "reason": "金额为 0 或缺失",
                                "text": text[:160]})
                continue
            if amt < 0:
                # 负数多为退款/冲销，不能当作收款计入进度
                skipped.append({"line": line_no,
                                "reason": "负数金额（退款/冲销），请手动确认",
                                "text": text[:160]})
                continue

            date_raw = _pick(row, cols.get("date"))
            date, dconf, dissues = parse_date(date_raw)
            if not date:
                # 兜底：行内任意日期
                m = re.search(r"20\d{2}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]20\d{2}",
                              text)
                if m:
                    date, dconf, dissues = parse_date(m.group(0))
                    if date:
                        dissues = dissues + ["日期取自整行文本"]
            if not date:
                skipped.append({"line": line_no, "reason": "缺少可识别日期（请手动补录）",
                                "text": text[:160]})
                continue

            ref = _pick(row, cols.get("ref"))
            payer = _pick(row, cols.get("payer"))
            tcell = _pick(row, cols.get("type"))
            remark = _pick(row, cols.get("remark"))
            batch_raw = _pick(row, cols.get("batch"))

            rectype = classify_type(tcell, remark, text)
            issues = amt_issues + dissues
            if not rectype:
                rectype = "Other"
                issues.append("款项类型待确认，请选择预付款/提单款/尾款")

            cur = amt_cur or None
            cur_cell = _pick(row, cols.get("currency"))
            if not cur and cur_cell:
                cur = CURRENCY_SIGN.get(cur_cell.upper().strip())
            if not cur:
                m = CUR_TOKEN_RE.search(text)
                if m:
                    cur = CURRENCY_SIGN.get((m.group(1) or m.group(2) or
                                             m.group(3) or "").strip())
            if not cur:
                cur = ""
                issues.append("未识别到币种，按合同币种处理")

            key = (date, round(float(amt), 2),
                   (ref or "").strip().upper())
            if key in seen_in_doc:
                dup_inside += 1
                skipped.append({"line": line_no,
                                "reason": "与第 %d 行重复" % seen_in_doc[key],
                                "text": text[:160]})
                continue
            seen_in_doc[key] = line_no

            is_dup = key in existing_keys
            if is_dup:
                dup_existing += 1

            conf = _confidence(dconf, mapped_amount, ref, payer, rectype, hq)
            if is_dup:
                conf = max(0.35, conf - 0.1)
                issues.append("合同下已存在同日期同金额同流水号的收款")

            batch_no = None
            mb = re.search(r"\d+", batch_raw)
            if mb:
                batch_no = int(mb.group(0))

            rows_out.append({
                "rid": "%d-%d" % (si + 1, ri + 1),
                "line": line_no, "sheet": sheet.get("name") or "",
                "date": date, "amount": round(float(amt), 2),
                "currency": cur, "type": rectype, "type_label": TYPE_LABEL[rectype],
                "batch_no": batch_no, "bank_ref": ref[:120],
                "payer": payer[:120], "remark": (remark or text)[:200],
                "confidence": conf, "conf_label": _conf_label(conf),
                "issues": issues, "duplicate": is_dup,
                "selected": not is_dup,
                "engine": "local",
            })
            if len(rows_out) >= MAX_ROWS:
                warnings.append("记录超过 %d 条，仅返回前 %d 条，请拆分文件后重试"
                                % (MAX_ROWS, MAX_ROWS))
                break
        if len(rows_out) >= MAX_ROWS:
            break

    return {"rows": rows_out, "skipped": skipped[:MAX_SKIP_NOTE],
            "skipped_total": len(skipped), "dup_inside": dup_inside,
            "dup_existing": dup_existing, "tables_used": tables_used,
            "sheets_used": merged_sheets, "warnings": warnings}


def _records_from_lines(text: str, existing: list, strict: bool = False) -> dict:
    """列结构丢失时（OCR / 粘贴的叙述式文本）按行提取：一行同时含日期与金额才算一条。

    这类结果没有列位置可依赖，所以一律低置信度 + 明确提示逐行核对；
    宁可多给候选让人删，也不因为列对不齐而整份放弃。
    返回 {rows, skipped}：跳过的行带原因，让用户知道「为什么这行没进来」。
    """
    rows_out, skipped, seen = [], [], set()
    existing_keys = {(str(r.get("date") or "")[:10],
                      round(float(r.get("amount") or 0), 2),
                      str(r.get("bank_ref") or "").strip().upper()) for r in existing}
    date_pats = (r"20\d{2}[-/.]\d{1,2}[-/.]\d{1,2}", r"\d{1,2}[-/.]\d{1,2}[-/.]20\d{2}",
                 r"20\d{2}年\d{1,2}月\d{1,2}日", r"\d{1,2}\s+[A-Za-z]{3,9}\s*,?\s*20\d{2}")
    OUT = re.compile(r"(支出|付出|已付|付款|付款给|汇款给|转出|扣款|借方|"
                     r"payment\s+sent|paid\s+out|withdraw|debit)", re.I)
    IN = re.compile(r"(收款|到账|入账|汇入|收到|进账|贷方|"
                    r"received|payment\s+received|credited|deposit)", re.I)
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line or len(line) < 8 or len(line) > 320 or line.startswith("## "):
            continue
        if re.search(r"(未收|未付|欠款|应收|应付|余额|结余|期初|期末|"
                     r"balance|outstanding|due\b)", line, re.I):
            skipped.append({"line": len(rows_out) + len(skipped) + 1,
                            "reason": "余额/未收类行，不计入收款", "text": line[:120]})
            continue
        if re.search(r"(合计|总计|小计|汇总|subtotal)", line, re.I) and not IN.search(line):
            skipped.append({"line": len(rows_out) + len(skipped) + 1,
                            "reason": "合计/小计行，不计入收款", "text": line[:120]})
            continue
        if OUT.search(line) and not IN.search(line):
            skipped.append({"line": len(rows_out) + len(skipped) + 1,
                            "reason": "疑似支出/付款行，不计入收款", "text": line[:120]})
            continue
        # strict（图片 OCR）：合同/发票里的「日期 + 大金额」很容易被当成收款，
        # 所以要求这一行必须出现收付款语义，或带一串可当流水号的混合串。
        if strict and not IN.search(line):
            ref_like = any(sum(ch.isdigit() for ch in m.group(1)) >= 3
                           for m in re.finditer(r"\b([A-Za-z]{2,}[A-Za-z0-9]{6,})\b", line))
            if not ref_like:
                skipped.append({"line": len(rows_out) + len(skipped) + 1,
                                "reason": "未出现收款语义或流水号，按合同/说明文字跳过",
                                "text": line[:120]})
                continue
        date, _dconf, _d = parse_date(line)
        if not date:
            continue
        rest = line
        for pat in date_pats:
            rest = re.sub(pat, " ", rest, flags=re.I)
        amts = []
        for am in AMOUNT_RE.finditer(rest):
            txt = am.group(0).strip()
            v, cur, _i = parse_amount(txt)
            if not v or v <= 0 or v > 1e9:
                continue
            if re.fullmatch(r"\d{4}", txt):        # 年份/批次号，不是金额
                continue
            amts.append((v, cur or "", txt))
        if not amts:
            continue
        # 优先取「带小数」的候选：回单/流水里的金额几乎都带两位小数，
        # 而流水号、账号是纯整数。只按最大值取会把 10384359 当金额。
        dec = [a for a in amts if "." in a[2].replace(" ", "")]
        pool = dec or amts
        pool.sort(key=lambda x: -x[0])
        val, cur, raw_amt = pool[0]
        ref = ""
        # 流水号：要求字母+数字混合且足够长，避免把公司名（纯字母）当成流水号
        for m in re.finditer(r"\b([A-Z]{2,}[A-Z0-9]{6,})\b", line):
            if sum(ch.isdigit() for ch in m.group(1)) >= 2:
                ref = m.group(1)
                break
        rectype = classify_type(line)
        issues = ["按行提取（原文表格列未对齐），金额取本行最大值，请核对"]
        if not rectype:
            rectype = "Other"
            issues.append("款项类型待确认，请选择预付款/提单款/尾款")
        if not cur:
            mm = CUR_TOKEN_RE.search(line)
            if mm:
                cur = CURRENCY_SIGN.get((mm.group(1) or mm.group(2) or
                                         mm.group(3) or "").strip(), "")
        if not cur:
            issues.append("未识别到币种，按合同币种处理")
        key = (date, round(val, 2), ref.upper())
        if key in seen:
            skipped.append({"line": len(rows_out) + len(skipped) + 1,
                            "reason": "与前面某行重复", "text": line[:120]})
            continue
        seen.add(key)
        is_dup = key in existing_keys
        conf = 0.38 if is_dup else 0.45
        if ref:
            conf += 0.05
        if is_dup:
            issues.append("合同下已存在同日期同金额的收款")
        rows_out.append({
            "rid": "L%d" % (len(rows_out) + 1), "line": 0, "sheet": "文本行",
            "date": date, "amount": round(val, 2), "currency": cur,
            "type": rectype, "type_label": TYPE_LABEL[rectype],
            "batch_no": None, "bank_ref": ref[:120], "payer": "",
            "remark": line[:200], "confidence": round(min(0.7, conf), 2),
            "conf_label": _conf_label(min(0.7, conf)),
            "issues": issues, "duplicate": is_dup, "selected": not is_dup,
            "engine": "local",
        })
        if len(rows_out) >= MAX_ROWS:
            break
    return {"rows": rows_out, "skipped": skipped[:MAX_SKIP_NOTE]}


# ------------------------------------------------- 单据级：单笔银行回单 / 水单
#
# 银行电子回单不是「一行一条」的流水表，而是「标签-值」版式：
#     金额 | ￥988,000.00元金额(大写) | 人民币玖拾捌万捌仟元整
#     交易流水号 | 10384359,2025-12-31-10.25.21.241957
# 日期和金额天然分处两行，因此 `_records_from_lines`（要求同一行同时出现
# 日期+金额）在回单上必然 0 命中 —— 这是 no_records 的根因。
# 这类单据必须按「整份文档只有一笔」来聚合：跨行找金额、跨行找日期，
# 再用中文大写金额做交叉校验，才能既识别出来、又不会错得离谱。

CN_DIGITS = {"零": 0, "〇": 0, "壹": 1, "贰": 2, "叁": 3, "肆": 4, "伍": 5,
             "陆": 6, "柒": 7, "捌": 8, "玖": 9,
             "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
             "六": 6, "七": 7, "八": 8, "九": 9}
CN_UNITS = {"拾": 10, "十": 10, "佰": 100, "百": 100, "仟": 1000, "千": 1000}
# 注意：万/亿 不是「单位倍率」而是「节权位」，要单独处理，但必须出现在字符类里，
# 否则 [CN_CHARS]{3,} 会在「捌万」处断掉（大写金额永远匹配不到）
CN_CHARS = "".join(CN_DIGITS) + "".join(CN_UNITS) + "万亿"


def parse_cn_amount(s):
    """中文大写金额 → 数值。人民币玖拾捌万捌仟元整 → 988000.0

    回单里小写金额被 OCR 读坏时，大写金额往往还在（字形更规整、字距更大），
    是本地唯一可靠的交叉校验源，所以单独实现，不做模糊匹配。
    """
    t = str(s or "")
    t = re.sub(r"[人民币RMB￥¥\s:：,，、]", "", t, flags=re.I)
    t = re.sub(r"(整|正)$", "", t)
    if not t or not re.search("[%s]" % CN_CHARS, t):
        return None
    # 角/分单独取，避免「元」之后的小数被当成整数部分
    jiao = fen = 0
    m = re.search(r"([%s])\s*角" % "".join(CN_DIGITS), t)
    if m:
        jiao = CN_DIGITS.get(m.group(1), 0)
    m = re.search(r"([%s])\s*分" % "".join(CN_DIGITS), t)
    if m:
        fen = CN_DIGITS.get(m.group(1), 0)
    head = re.split(r"[角分]", t)[0]
    head = re.split(r"[元圆]", head)[0] if re.search(r"[元圆]", head) else head

    def _section(sec):
        if not sec:
            return 0          # 「壹亿」「贰万」这类节后为空，按 0 处理
        total, num, seen = 0, 0, False
        for ch in sec:
            if ch in CN_DIGITS:
                num, seen = CN_DIGITS[ch], True
            elif ch in CN_UNITS:
                total += (num if num else 1) * CN_UNITS[ch]
                num, seen = 0, True
            else:
                return None
        return (total + num) if seen else None

    total = 0.0
    for unit, mult in (("亿", 100000000.0), ("万", 10000.0)):
        if unit in head:
            part, head = head.split(unit, 1)
            v = _section(part)
            if v is None:
                return None
            total += v * mult
    v = _section(head)
    if v is None:
        return None
    total += v
    val = round(total + jiao / 10.0 + fen / 100.0, 2)
    return val if 0 < val <= 1e12 else None


# 出现 3 个以上即判定为「银行回单/水单」版式
RECEIPT_HINTS = ("电子回单", "回单号码", "回单号", "交易流水号", "付款账号", "收款账号",
                 "开户银行", "开户行", "水单", "贷记", "记账网点", "回单专用章",
                 "汇款", "swift", "iban", "beneficiary", "remitter")
# 「标签 → 值」：值紧跟在标签后（同一行 OCR 常把它们粘在一起）
# 数字部分的公共子模式：必须容忍 988.000.00（千分位被识别成点）、
# 988 000 00（被空格切开）等坏格式，交给 parse_amount 归一化。
# 若写成 \d[\d,]*(?:\.\d{1,2})?，遇到两个点就只截到 988.00 —— 少读三位。
AMT_NUM = r"(?:\(?\d[\d.,\u00a0]*\d\)?|\d)"
AMT_LABEL_RE = re.compile(
    r"(?:金额|小写|发生额|交易金额|汇款金额|入账金额|收款金额|付款金额|"
    r"价税合计|合计金额|总金额|amount)[^0-9￥¥$]{0,14}"
    r"([￥¥$]?\s*" + AMT_NUM + r")", re.I)
AMT_SYMBOL_RE = re.compile(r"[￥¥]\s*(" + AMT_NUM + r")\s*元?")
AMT_PLAIN_RE = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{3})+\.\d{2})(?![\d])")
UPPER_LABEL_RE = re.compile(
    r"(?:大写|金额大写|大写金额)[^%s]{0,14}((?:人民币|RMB)?[%s][%s元圆角分整正]{1,24})"
    % (CN_CHARS, CN_CHARS, CN_CHARS))
DATE_LABELS_IN = ("交易日期", "转账日期", "收款日期", "到账日期", "入账日期",
                  "委托日期", "业务日期", "记账日期", "交易时间", "打印日期")
REF_LABEL_RE = re.compile(
    r"(?:交易流水号|银行流水号|流水号|交易编号|凭证号|回单号码|回单号|业务编号)"
    r"[^A-Za-z0-9]{0,6}([A-Za-z0-9][A-Za-z0-9\-.,]{5,60})")
# 流水号按「唯一性」排序：回单号常被银行重用，交易流水号更可靠
REF_LABELS = ("交易流水号", "银行流水号", "流水号", "交易编号", "业务编号",
              "凭证号", "回单号码", "回单号")
# 户名后必须尽快出现公司后缀，且用非贪婪匹配 —— 否则会把
# 「南通四建集团有限公司户名多维联合集团股份有限公司」整串吃进来
COMPANY_RE = re.compile(
    r"(?:户名|付款人|收款人|付款方|收款方|账户名称|名称)[：:]?\s*"
    r"([\u4e00-\u9fff（）()A-Za-z0-9·]{2,40}?(?:有限责任公司|股份有限公司|有限公司|"
    r"公司|集团(?!有限|股份)|厂|LLC|Ltd\.?|Limited|Inc\.?|GmbH))")
OUT_TITLE_RE = re.compile(r"(付款回单|付款凭证|汇款凭证|转账凭证|借记|付款申请|付款通知)")
IN_TITLE_RE = re.compile(r"(收款回单|入账回单|到账通知|收款通知|贷记|跨行收报|"
                         r"收报|汇入|实收)", re.I)


def _doc_is_receipt(text: str) -> bool:
    low = str(text or "").lower()
    hits = sum(1 for h in RECEIPT_HINTS if h.lower() in low)
    return hits >= 3


def _amount_candidates(text: str) -> list:
    """收集所有金额候选（不急着定夺），带来源与位置。"""
    out, seen = [], set()
    for src, rx in (("label", AMT_LABEL_RE), ("symbol", AMT_SYMBOL_RE),
                    ("plain", AMT_PLAIN_RE)):
        for m in rx.finditer(text):
            raw = m.group(1).strip()
            v, cur, _ = parse_amount(raw)
            if not v or v <= 0 or v > 1e12:
                continue
            if re.fullmatch(r"\d{4}", raw):        # 年份
                continue
            digits = re.sub(r"\D", "", raw)
            if len(digits) < 2:
                continue
            key = (round(v, 2), src)
            if key in seen:
                continue
            seen.add(key)
            out.append({"value": v, "currency": cur or "", "raw": raw,
                        "source": src, "pos": m.start(), "digits": digits})
    return out


def _choose_amount(cands: list, upper, ref: str, text: str):
    """从候选里挑最可信的一个：大写一致 > 标签字段 > 符号 > 纯数字。

    关键的负向规则：出现在「交易流水号」里的数字、紧跟在「账号」后的长数字
    都不是金额——倾斜/粘连时它们经常被当成金额读走（实测把 10384359 记成
    收款额 1038 万），必须显式排除。
    """
    if not cands:
        return None, ""

    def score(c):
        s = 0.0
        s += {"label": 3.0, "symbol": 2.0, "plain": 0.0}[c["source"]]
        if upper and abs(c["value"] - upper) < 0.01:
            s += 10.0
        if ref and c["digits"] and c["digits"] in ref.replace(",", ""):
            s -= 8.0
        # 「金额」标签后紧跟的若是账号（16 位以上），不是金额
        if len(c["digits"]) >= 15:
            s -= 6.0
        # 金额一般带小数；整数且位数很多的多半是流水号/账号
        if "." not in c["raw"] and "." not in c["raw"].replace(",", "") \
                and len(c["digits"]) > 9:
            s -= 3.0
        if upper and c["value"] > upper * 3 and upper > 100:
            s -= 2.0
        return s

    best = max(cands, key=score)
    return best["value"], best["raw"]



def _amount_date_direction(text: str):
    """回单三要素：金额 / 日期 / 收付方向（失败项返回 None）。"""
    # 大写金额先算：它既是交叉校验源，也是「选哪个数字当金额」的裁判
    upper = None
    mu = UPPER_LABEL_RE.search(text)
    if mu:
        upper = parse_cn_amount(mu.group(1))
    if not upper:                      # 标签被 OCR 粘坏时，全文扫一遍大写串
        for cand in re.finditer("[%s]{3,}[元圆][%s]{0,4}(?:整|正)?"
                                % (CN_CHARS, "角分零" + CN_CHARS), text):
            upper = parse_cn_amount(cand.group(0))
            if upper:
                break

    # 日期：按标签优先级取，避免把「打印日期」当成交易日期
    date = ""
    for lb in DATE_LABELS_IN:
        for m in re.finditer(re.escape(lb) + r"[^0-9]{0,8}", text):
            d, _c, _i = parse_date(text[m.end():m.end() + 30])
            if d:
                date = d
                break
        if date:
            break
    if not date:
        d, _c, _i = parse_date(text)
        date = d

    ref = ""
    for lb in REF_LABELS:
        mr = re.search(re.escape(lb) + r"[^A-Za-z0-9]{0,8}([A-Za-z0-9][A-Za-z0-9\-.,]{5,60})",
                       text)
        if not mr:
            continue
        cand = mr.group(1).strip(" .,-")
        # 交易流水号常与时间粘连：10384359,2025-12-31-10.25.21.241957
        cand = re.sub(r"[,\s]*(?:19|20)\d{2}[-./]\d{1,2}[-./]\d{1,2}.*$", "", cand)
        cand = re.sub(r"[,，]\d{8,}$", "", cand).strip(" .,-")
        if len(cand) >= 5:
            ref = cand
            break
    if not ref:
        mr = REF_LABEL_RE.search(text)
        if mr:
            ref = mr.group(1)[:120]

    cands = _amount_candidates(text)
    amt, raw_amt = _choose_amount(cands, upper, ref, text)
    src = ""
    for c in cands:
        if amt and abs(c["value"] - amt) < 0.01:
            src = c["source"]
            break
    cur = next((c["currency"] for c in cands if amt and abs(c["value"] - amt) < 0.01
                and c["currency"]), "")
    if not cur and amt:
        mm = CUR_TOKEN_RE.search(text)
        if mm:
            cur = CURRENCY_SIGN.get((mm.group(1) or mm.group(2) or mm.group(3) or "").upper(),
                                    "") or CURRENCY_SIGN.get(
                (mm.group(1) or mm.group(2) or mm.group(3) or "").strip(), "")

    direction = "in"
    if OUT_TITLE_RE.search(text) and not IN_TITLE_RE.search(text):
        direction = "out"
    return {"amount": amt, "currency": cur or "", "raw_amount": raw_amt,
            "amount_source": src, "upper": upper, "date": date,
            "ref": ref[:120], "direction": direction,
            "candidates": [{"value": c["value"], "raw": c["raw"], "source": c["source"]}
                           for c in cands[:6]]}


def _records_from_document(text: str, existing: list, file_name: str = "") -> dict:
    """整份单据只产出一条收款候选（银行回单 / 水单 / 单笔汇款凭证）。

    返回 {rows, skipped, kind, note}。识别不出来时 skipped 里写明缺哪一项，
    前端据此给出「补录金额 / 补录日期」的定向提示，而不是一句笼统的失败。
    """
    empty = {"rows": [], "skipped": [], "kind": "", "note": ""}
    body = str(text or "")
    if len(body) < 20:
        return empty
    if not _doc_is_receipt(body):
        return empty

    facts = _amount_date_direction(body)
    if facts["direction"] == "out":
        return {"rows": [], "skipped": [{"line": 0, "reason": "该回单为对外付款方向，不计入收款",
                                         "text": body[:120]}],
                "kind": "receipt-out", "note": "这份回单是「付款」方向（转出），未计入收款"}

    amt, upper, date = facts["amount"], facts["upper"], facts["date"]
    issues, conf = [], 0.0
    if upper and amt and abs(upper - amt) < 0.01:
        conf += 0.30
        issues.append("小写与大写金额一致（%s），已交叉校验" % ("%.2f" % upper))
    elif upper and amt and abs(upper - amt) >= 0.01:
        issues.append("小写 %.2f 与大写 %.2f 不一致，请以银行为准核对" % (amt, upper))
        amt = amt or upper          # 小写被读坏时用大写兜底
        conf -= 0.05
    elif upper and not amt:
        amt = upper
        issues.append("只读到中文大写金额，已按大写换算")
        conf += 0.10

    missing = []
    if not amt:
        missing.append("金额")
    if not date:
        missing.append("日期")
    if missing:
        return {"rows": [], "skipped": [{"line": 0, "reason": "回单缺少%s，无法自动成条"
                                                  % "、".join(missing), "text": body[:120]}],
                "kind": "receipt", "note": "已认出银行回单，但缺少%s" % "、".join(missing),
                "missing": missing,
                # 已读到的部分结果回传给前端，手动补录时预填，少敲一半
                "facts": {"date": date or "", "amount": ("%.2f" % amt) if amt else "",
                          "currency": facts["currency"] or "", "ref": facts["ref"] or "",
                          "payer": ""}}

    conf += 0.35                                  # 单据级：金额来自标签字段
    if facts["amount_source"] == "label":
        conf += 0.05
    if date:
        conf += 0.15
    if facts["ref"]:
        conf += 0.05
    conf = max(0.30, min(0.88, conf))

    # 收款方/付款方：回单里户名会出现两次（付款方、收款方各一），取第一个
    names = [m.group(1).strip() for m in COMPANY_RE.finditer(body)]
    payer = names[0] if (names and facts["direction"] == "in") else ""

    rectype = classify_type(body, file_name)
    if not rectype:
        rectype = "Other"
        issues.append("款项类型待确认，请选择预付款/提单款/尾款")
    if facts["date"]:
        dlabel = ""
        for lb in DATE_LABELS_IN:
            if lb in body:
                dlabel = lb
                break
        if dlabel:
            issues.append("日期取自「%s」" % dlabel)
    if not facts["currency"]:
        issues.append("未识别到币种，按合同币种处理")
    issues.append("按「单笔银行回单」解析：金额与日期来自标签字段，请核对后导入")

    key = (date, round(float(amt), 2), facts["ref"].upper())
    is_dup = key in {(str(r.get("date") or "")[:10], round(float(r.get("amount") or 0), 2),
                      str(r.get("bank_ref") or "").strip().upper()) for r in existing}
    if is_dup:
        issues.append("合同下已存在同日期同金额的收款")

    row = {
        "rid": "D1", "line": 0, "sheet": "回单", "date": date,
        "amount": round(float(amt), 2), "currency": facts["currency"],
        "type": rectype, "type_label": TYPE_LABEL[rectype],
        "batch_no": None, "bank_ref": facts["ref"], "payer": payer,
        "remark": ("回单｜%s" % (file_name or ""))[:200],
        "confidence": round(conf, 2), "conf_label": _conf_label(conf),
        "issues": issues, "duplicate": is_dup, "selected": not is_dup,
        "engine": "local", "doc_level": True,
    }
    return {"rows": [row], "skipped": [], "kind": "receipt",
            "note": "按「单笔银行回单」解析出 1 条收款（金额 %s%s），请核对"
                    % ("%.2f" % amt, facts["currency"] or "")}


def _receipt_key(r: dict) -> tuple:
    return (str(r.get("date") or "")[:10],
            round(float(r.get("amount") or 0), 2),
            str(r.get("bank_ref") or "").strip().upper())


def summarize(rows: list, meta: dict) -> dict:
    by_cur, by_type, by_month = {}, {}, {}
    for r in rows:
        if not r.get("selected"):
            continue
        cur = r.get("currency") or "未标注"
        by_cur[cur] = round(by_cur.get(cur, 0) + float(r["amount"]), 2)
        t = r.get("type") or "Other"
        agg = by_type.setdefault(t, {"type": t, "label": TYPE_LABEL.get(t, t),
                                     "count": 0, "amount": 0.0})
        agg["count"] += 1
        agg["amount"] = round(agg["amount"] + float(r["amount"]), 2)
        mo = str(r.get("date") or "")[:7] or "未标注"
        by_month[mo] = round(by_month.get(mo, 0) + float(r["amount"]), 2)
    selected = [r for r in rows if r.get("selected")]
    conf = {"high": 0, "medium": 0, "low": 0}
    for r in selected:
        conf[r.get("conf_label") or "low"] = conf.get(r.get("conf_label") or "low", 0) + 1
    primary = ""
    if by_cur:
        primary = max(by_cur.items(), key=lambda kv: kv[1])[0]
    mixed = len([k for k in by_cur if k != "未标注"]) > 1
    return {
        "count": len(rows), "selected": len(selected),
        "total_by_currency": by_cur, "primary_currency": primary,
        "mixed_currency": mixed,
        "total": round(sum(float(r["amount"]) for r in selected), 2),
        "by_type": sorted(by_type.values(), key=lambda x: -x["amount"]),
        "by_month": [{"month": k, "amount": v} for k, v in sorted(by_month.items())],
        "confidence": conf,
        "duplicates": meta.get("dup_existing", 0),
        "skipped": meta.get("skipped_total", 0),
        "sheets": meta.get("sheets_used", []),
    }


# ------------------------------------------------------------------ AI 增强（可选）

AI_DEFAULTS = {
    "enabled": False,
    "endpoint": "https://api.deepseek.com/chat/completions",
    "model": "deepseek-v4-flash",
    "api_key_enc": "",
    "timeout": 60,
    "max_chars": 12000,
}

SYSTEM_PROMPT = (
    "你是外贸收付款单据的信息抽取器。只输出 JSON，不要解释，不要 Markdown 代码块。\n"
    "从文本中抽取所有「实际到账/收款」明细，忽略余额、期初、期末、合计、小计行。\n"
    '输出结构：{"records":[{"date":"YYYY-MM-DD","amount":1234.56,"currency":"USD",'
    '"type":"Advance|Supplemental|B/L payment|Retention|Other","bank_ref":"",'
    '"payer":"","remark":"","line":12}],"currency":"USD","notes":""}\n'
    "金额为正数，不带千分位与货币符号；日期不确定时给空字符串；无法确认款项类型给 Other。"
)


def ai_settings() -> dict:
    cfg = load_config().get("ai") or {}
    out = dict(AI_DEFAULTS)
    out.update({k: v for k, v in cfg.items() if k in AI_DEFAULTS})
    return out


def ai_key() -> str:
    enc = str(ai_settings().get("api_key_enc") or "")
    if not enc:
        return ""
    try:
        return dpapi_unprotect_bytes(base64.b64decode(enc.encode("ascii"))).decode("utf-8")
    except Exception:
        return ""


def ai_enabled() -> bool:
    """AI 只有一个总开关：收款识别、合同金额、询盘要点、技能中心、文档整理共用。
    老版本里技能中心有自己的开关，任意一个开着都算开。"""
    cfg = load_config()
    return bool((cfg.get("ai") or {}).get("enabled") or (cfg.get("skills") or {}).get("enabled"))


def ai_text_only(s: dict | None = None) -> bool:
    """DeepSeek 等纯文本模型不能直接看图片；图片要先在本机 OCR 成文字再交给它。"""
    s = s or ai_settings()
    blob = (str(s.get("endpoint") or "") + " " + str(s.get("model") or "")).lower()
    return "deepseek" in blob


def ai_provider_name(s: dict | None = None) -> str:
    s = s or ai_settings()
    blob = (str(s.get("endpoint") or "") + " " + str(s.get("model") or "")).lower()
    for k, v in (("deepseek", "DeepSeek"), ("openai", "OpenAI"), ("qwen", "通义千问"),
                 ("dashscope", "通义千问"), ("moonshot", "Kimi"), ("zhipu", "智谱"), ("bigmodel", "智谱")):
        if k in blob:
            return v
    return "AI 模型"


def ai_status() -> dict:
    s = ai_settings()
    key = ai_key()
    on = ai_enabled()
    return {"enabled": on, "model": s.get("model") or "",
            "endpoint": s.get("endpoint") or "", "key_set": bool(key),
            "ready": bool(on and key and s.get("endpoint")),
            "provider": ai_provider_name(s), "text_only": ai_text_only(s),
            "timeout": int(s.get("timeout") or 60)}


def ai_chat(messages: list, json_mode: bool = False, temperature: float = 0,
            timeout: int | None = None) -> dict:
    """统一的模型调用：返回 {ok, text} 或 {ok:False, message}。所有「文本识别」都走这里。"""
    st = ai_status()
    if not st["ready"]:
        return {"ok": False, "code": "ai_not_ready",
                "message": "AI 未开启或缺少密钥（在「技能中心 → 模型设置」或收款页「识别引擎设置」里填）"}
    s = ai_settings()
    body = {"model": s.get("model"), "temperature": temperature, "messages": messages}
    if json_mode and ai_text_only(s):
        body["response_format"] = {"type": "json_object"}
    try:
        data = _post_json(s.get("endpoint"), body, {"Authorization": "Bearer " + ai_key()},
                          int(timeout or s.get("timeout") or 60))
        text = data["choices"][0]["message"]["content"]
    except urllib.error.HTTPError as e:
        hint = {401: "密钥不对或已失效", 402: "账户余额不足", 403: "这个密钥没有权限用这个模型",
                404: "接口地址或模型名不对", 429: "调用太频繁或额度用完了"}.get(e.code, "")
        return {"ok": False, "code": "ai_http_%d" % e.code,
                "message": "模型接口返回 %d%s" % (e.code, "：" + hint if hint else "")}
    except Exception as e:
        return {"ok": False, "code": "ai_error", "message": "模型接口调用失败：%s" % str(e)[:140]}
    if isinstance(text, list):
        text = "".join(x.get("text", "") for x in text if isinstance(x, dict))
    return {"ok": True, "text": str(text or "").strip(), "model": s.get("model")}


def ai_json(system: str, user: str, timeout: int | None = None) -> dict:
    r = ai_chat([{"role": "system", "content": system}, {"role": "user", "content": user}],
                json_mode=True, timeout=timeout)
    if not r.get("ok"):
        return r
    obj = _extract_json_block(r["text"])
    if not isinstance(obj, dict) or not obj:
        return {"ok": False, "code": "ai_bad_json", "message": "模型返回的不是合法 JSON"}
    return {"ok": True, "data": obj, "model": r.get("model")}


def save_ai_settings(payload: dict) -> dict:
    cfg = load_config()
    cur = dict(AI_DEFAULTS)
    cur.update(cfg.get("ai") or {})
    for k in ("enabled", "endpoint", "model"):
        if k in payload:
            cur[k] = payload[k] if k != "enabled" else bool(payload[k])
    if "enabled" in payload:                     # 总开关：技能中心跟着一起开/关
        cfg.setdefault("skills", {})["enabled"] = bool(payload["enabled"])
    if "timeout" in payload:
        try:
            cur["timeout"] = max(10, min(300, int(payload["timeout"])))
        except Exception:
            pass
    if payload.get("api_key"):
        try:
            blob = dpapi_protect_bytes(str(payload["api_key"]).strip().encode("utf-8"))
            cur["api_key_enc"] = base64.b64encode(blob).decode("ascii")
        except Exception as e:
            return {"ok": False, "message": "密钥加密失败：%s" % str(e)[:80]}
    if payload.get("clear_key"):
        cur["api_key_enc"] = ""
    cfg["ai"] = cur
    save_config(cfg)
    return {"ok": True, "message": "AI 增强设置已保存", "ai": ai_status()}


def _post_json(url: str, payload: dict, headers: dict, timeout: int) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers}, method="POST")
    with __import__("netfix").urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _extract_json_block(text: str) -> dict:
    t = str(text or "").strip()
    t = re.sub(r"^```(?:json)?|```$", "", t, flags=re.M).strip()
    try:
        return json.loads(t)
    except Exception:
        pass
    start = t.find("{")
    if start < 0:
        return {}
    depth = 0
    for i in range(start, len(t)):
        if t[i] == "{":
            depth += 1
        elif t[i] == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(t[start:i + 1])
                except Exception:
                    return {}
    return {}


def llm_extract(text: str, force: bool = False) -> dict:
    """调用兼容 OpenAI 协议的模型做补充识别。未配置时返回明确的未启用原因。"""
    st = ai_status()
    if not st["ready"]:
        if not st["enabled"]:
            msg = "未启用 AI 增强，当前使用本地识别引擎"
        elif not st["key_set"]:
            msg = "AI 增强已开启但未填写 API Key"
        else:
            msg = "AI 增强配置不完整（缺少接口地址）"
        return {"ok": False, "code": "ai_not_ready", "message": msg, "records": []}
    s = ai_settings()
    body = {
        "model": s.get("model") or "gpt-4o-mini",
        "temperature": 0,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": "以下是收款单据文本：\n\n" +
                                       text[:int(s.get("max_chars") or 12000)]},
        ],
    }
    if ai_text_only(s):
        body["response_format"] = {"type": "json_object"}
    try:
        data = _post_json(s.get("endpoint"), body,
                          {"Authorization": "Bearer " + ai_key()},
                          int(s.get("timeout") or 60))
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", "replace")[:200]
        except Exception:
            pass
        return {"ok": False, "code": "ai_http_%d" % e.code,
                "message": "AI 接口返回 %d：%s" % (e.code, detail or e.reason),
                "records": []}
    except Exception as e:
        return {"ok": False, "code": "ai_error",
                "message": "AI 接口调用失败：%s" % str(e)[:160], "records": []}

    content = ""
    try:
        if isinstance(data.get("choices"), list):
            content = data["choices"][0]["message"]["content"]
        elif isinstance(data.get("content"), str):
            content = data["content"]
        elif isinstance(data.get("output_text"), str):
            content = data["output_text"]
    except Exception:
        content = ""
    if not content:
        return {"ok": False, "code": "ai_empty",
                "message": "AI 接口未返回内容", "records": []}
    obj = _extract_json_block(content) or {}
    raw_rows = obj.get("records") or obj.get("items") or []
    if not isinstance(raw_rows, list):
        return {"ok": False, "code": "ai_bad_json",
                "message": "AI 返回的结构不是记录数组", "records": []}

    out = []
    for i, r in enumerate(raw_rows[:MAX_ROWS]):
        if not isinstance(r, dict):
            continue
        date, dconf, dissues = parse_date(r.get("date"))
        amt, cur, aissues = parse_amount(r.get("amount"))
        if not amt or amt <= 0:
            continue
        if not date:
            dconf, dissues = 0.5, ["AI 未给出确定日期"]
        typ = str(r.get("type") or "").strip()
        if typ not in RECEIPT_TYPES:
            typ = classify_type(r.get("remark"), r.get("payer")) or "Other"
        conf = 0.72 + (0.1 if date and dconf >= 0.9 else 0) + (0.06 if r.get("bank_ref") else 0)
        out.append({
            "rid": "ai-%d" % (i + 1), "line": int(r.get("line") or 0),
            "sheet": "AI 模型", "date": date, "amount": round(abs(amt), 2),
            "currency": cur or str(r.get("currency") or ""),
            "type": typ, "type_label": TYPE_LABEL[typ],
            "batch_no": None, "bank_ref": str(r.get("bank_ref") or "")[:120],
            "payer": str(r.get("payer") or "")[:120],
            "remark": str(r.get("remark") or "")[:200],
            "confidence": round(min(0.93, conf), 2),
            "conf_label": _conf_label(round(min(0.93, conf), 2)),
            "issues": aissues + dissues + ["来自 AI 模型识别，请逐条核对"],
            "duplicate": False, "selected": True, "engine": "llm",
        })
    return {"ok": True, "records": out, "model": s.get("model"),
            "notes": str(obj.get("notes") or "")[:300]}


CONTRACT_PROMPT = (
    "你是外贸合同信息抽取器。只输出 JSON。从文本中找出合同总金额（合同总价/Total Contract Value/"
    "Total Amount），不要把已付款、余额、单价、某一批次金额当成总额。\n"
    '输出：{"found":true,"value":123456.78,"currency":"USD","evidence":"原文里写金额的那一行",'
    '"contract_no":"","buyer":""}；找不到就输出 {"found":false}。金额为数字，不带千分位。'
)


def ai_contract_value(text: str, prefer_currency: str = "") -> dict | None:
    """用模型读合同总金额。返回与 guess_contract_value 候选同格式的一条，或 None。"""
    if not ai_status().get("ready") or not str(text or "").strip():
        return None
    r = ai_json(CONTRACT_PROMPT, "以下是文档文本：\n\n" + str(text)[:int(ai_settings().get("max_chars") or 12000)])
    if not r.get("ok"):
        return None
    d = r["data"]
    if not d.get("found"):
        return None
    val, cur, _iss = parse_amount(d.get("value"))
    if not val or val < 100 or val > 1e10:
        return None
    cur = (str(d.get("currency") or cur or prefer_currency or "")).upper()[:3]
    ev = _clean_evidence(str(d.get("evidence") or ""))
    # 证据在原文里找得到才给较高置信度，找不到说明模型可能编了
    seen = bool(ev) and ev[:20] in re.sub(r"\s+", " ", str(text))
    conf = 0.82 if seen else 0.6
    return {"field": "original_value", "value": round(val, 2), "currency": cur,
            "confidence": conf, "evidence": ev or "（模型未给出原文）",
            "matched": "AI", "raw": str(d.get("value"))[:40], "engine": "llm",
            "issues": ["由 %s 读出，请对照合同原件核对" % ai_provider_name()]}


def test_ai() -> dict:
    st = ai_status()
    if not st["ready"]:
        return {"ok": False, "message": "请先开启 AI 增强并填写接口地址与 API Key"}
    s = ai_settings()
    body = {"model": s.get("model") or "gpt-4o-mini", "temperature": 0,
            "messages": [{"role": "user", "content": "回复 OK"}]}
    try:
        data = _post_json(s.get("endpoint"), body,
                          {"Authorization": "Bearer " + ai_key()}, 20)
        model = ""
        if isinstance(data.get("choices"), list):
            model = str(data["choices"][0].get("message", {}).get("content", ""))[:40]
        return {"ok": True, "message": "AI 接口连通正常%s" % ("：" + model if model else "")}
    except urllib.error.HTTPError as e:
        hint = {401: "密钥不对或已失效（DeepSeek 后台重新生成一个）", 402: "账户余额不足", 403: "这个密钥没有权限",
                404: "接口地址或模型名不对", 429: "调用太频繁或额度用完了"}.get(e.code, "")
        return {"ok": False, "message": "AI 接口返回 %d%s" % (e.code, "：" + hint if hint else "")}
    except urllib.error.URLError as e:
        return {"ok": False, "message": "连不上 AI 接口：%s。可以到「系统设置 → 网络与访问 → 网络诊断」查是哪一步不通" % str(e.reason)[:300]}
    except Exception as e:
        return {"ok": False, "message": "AI 接口不通：%s" % str(e)[:300]}


# ------------------------------------------------------------------ 导入记录

def _save_import(meta: dict) -> int:
    with DB_LOCK, connect() as c:
        cur = c.execute(
            "INSERT INTO pay_imports(contract_id,file_name,ext,size,md5,file_path,"
            "text_path,engine,method,rows_found,rows_selected,total_amount,currency,"
            "status,issues,rows_json,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (meta.get("contract_id"), meta.get("file_name", ""), meta.get("ext", ""),
             int(meta.get("size") or 0), meta.get("md5", ""), meta.get("file_path", ""),
             meta.get("text_path", ""), meta.get("engine", "local"),
             meta.get("method", ""), int(meta.get("rows_found") or 0),
             int(meta.get("rows_selected") or 0), float(meta.get("total_amount") or 0),
             meta.get("currency", ""), meta.get("status", "parsed"),
             json.dumps(meta.get("issues") or [], ensure_ascii=False)[:4000],
             json.dumps(meta.get("rows") or [], ensure_ascii=False)[:400000],
             now_str()))
        return int(cur.lastrowid)


def _finish_import(iid: int, **fields) -> None:
    if not iid:
        return
    allowed = ("status", "rows_found", "rows_selected", "total_amount", "currency",
               "engine", "method", "issues", "rows_json")
    sets, vals = [], []
    for k, v in fields.items():
        if k in allowed:
            sets.append(k + "=?")
            vals.append(json.dumps(v, ensure_ascii=False)[:400000]
                        if k in ("issues", "rows_json") else v)
    if not sets:
        return
    with DB_LOCK, connect() as c:
        c.execute("UPDATE pay_imports SET " + ",".join(sets) + " WHERE id=?",
                  vals + [iid])


def _existing_receipts(contract_id: int) -> list:
    if not contract_id:
        return []
    with DB_LOCK, connect() as c:
        return [dict(r) for r in c.execute(
            "SELECT date,amount,bank_ref,type FROM pay_receipts WHERE contract_id=? "
            "AND COALESCE(deleted_at,'')=''",
            (contract_id,))]


def history(limit: int = 8) -> dict:
    with DB_LOCK, connect() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT id,contract_id,file_name,ext,size,engine,method,rows_found,"
            "rows_selected,total_amount,currency,status,created_at FROM pay_imports "
            "ORDER BY id DESC LIMIT ?", (max(1, min(50, int(limit or 8))),))]
    for r in rows:
        r["status_label"] = {"parsed": "已识别·待确认", "committed": "已导入",
                             "failed": "识别失败", "empty": "无有效记录"}.get(
            r["status"], r["status"])
    return {"ok": True, "items": rows}


def import_detail(iid: int) -> dict:
    with DB_LOCK, connect() as c:
        row = c.execute("SELECT * FROM pay_imports WHERE id=?", (iid,)).fetchone()
    if not row:
        return {"ok": False, "message": "导入记录不存在"}
    d = dict(row)
    for k in ("issues", "rows_json"):
        try:
            d[k] = json.loads(d.get(k) or "[]")
        except Exception:
            d[k] = []
    return {"ok": True, "item": d}


def file_row(iid: int):
    with DB_LOCK, connect() as c:
        row = c.execute("SELECT file_name,file_path FROM pay_imports WHERE id=?",
                        (iid,)).fetchone()
    return (row["file_name"], row["file_path"]) if row else None


# ------------------------------------------------------------------ 主入口

def status() -> dict:
    with DB_LOCK, connect() as c:
        n = c.execute("SELECT COUNT(*) FROM pay_imports").fetchone()[0]
        last = c.execute("SELECT created_at,status FROM pay_imports "
                         "ORDER BY id DESC LIMIT 1").fetchone()
    provs = ocr_providers()
    return {"ok": True,
            "formats": [{"ext": f["ext"], "label": f["label"]} for f in FORMATS],
            "max_mb": MAX_FILE_MB,
            "engine": "本地语义解析引擎 + 可选 AI 模型增强",
            "ai": ai_status(),
            "ocr": {"providers": provs, "ready": bool(provs),
                    "label": {"rapidocr": "RapidOCR（离线）",
                              "windows": "Windows 系统 OCR",
                              "vision": "视觉模型"}},
            "imports": n,
            "last_import": (last["created_at"] if last else ""),
            "receipt_types": [{"value": t, "label": TYPE_LABEL[t]}
                              for t in RECEIPT_TYPES]}


def apply_contract(payload: dict) -> dict:
    """把识别到的合同金额写入合同（用户核对后手动触发，绝不自动写）。"""
    import payment as pay_mod
    cid = int(payload.get("contract_id") or 0)
    if not cid:
        return {"ok": False, "message": "请先选择合同"}
    field = str(payload.get("field") or "original_value")
    if field not in ("original_value", "supplemental_value"):
        return {"ok": False, "message": "只能写入合同原值或补充协议额"}
    try:
        value = round(float(payload.get("value") or 0), 2)
    except Exception:
        return {"ok": False, "message": "金额格式不正确"}
    if value <= 0:
        return {"ok": False, "message": "金额必须大于 0"}
    currency = str(payload.get("currency") or "").upper()[:3]
    with DB_LOCK, connect() as c:
        row = c.execute("SELECT * FROM pay_contracts WHERE id=?", (cid,)).fetchone()
        if not row:
            return {"ok": False, "message": "合同不存在或已被删除"}
        upd = {"id": cid, field: value}
        if currency and currency != str(row["currency"] or "").upper():
            upd["currency"] = currency
        r = pay_mod.save_contract(c, upd)
        if not r.get("ok"):
            return r
        c.commit()
        detail = pay_mod.detail(c, cid)
    label = "合同原值" if field == "original_value" else "补充协议额"
    audit("合同金额写入 #%d：%s = %s %s" % (cid, label, currency or "", value))
    return {"ok": True, "message": "已把%s更新为 %s %s，付款进度已按新金额重算" %
                                   (label, currency or "", "{:,.2f}".format(value)),
            "contract": detail,
            "applied": {"field": field, "value": value, "currency": currency}}


def extract(payload: dict) -> dict:
    """上传 → 识别。返回待确认记录；失败时给出 code/message/hint。"""
    contract_id = int(payload.get("contract_id") or 0)
    name = _safe_name(payload.get("file_name") or "upload.bin", 160)
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""

    if ext in LEGACY_EXT:
        return {"ok": False, "code": "legacy_format", "message": LEGACY_EXT[ext],
                "hint": "另存为新格式后重新上传即可。"}
    if ext in IMAGE_EXT and not ocr_providers():
        return {"ok": False, "code": "need_ocr",
                "message": "本机没有可用的 OCR 引擎，图片无法转成文字",
                "hint": "任选一种：① 执行 pip install rapidocr onnxruntime 后重启程序（推荐，离线可用）；"
                        "② 在「识别引擎设置」里配置兼容 OpenAI 的多模态模型；"
                        "③ 用扫描软件的「提取文字」导出 txt 再上传。"}
    if ext not in FORMAT_MAP:
        return {"ok": False, "code": "unsupported_ext",
                "message": "暂不支持 .%s 格式" % (ext or "未知"),
                "hint": "支持 Excel（xlsx/xlsm）、CSV/TSV、Word（docx）、PDF（含文字层）、文本、常见图片。"}
    try:
        raw = base64.b64decode(str(payload.get("data_base64") or ""), validate=True)
    except Exception:
        return {"ok": False, "code": "bad_base64",
                "message": "文件内容传输不完整（base64 解码失败）",
                "hint": "请重新选择文件上传。"}
    if not raw:
        return {"ok": False, "code": "empty_file", "message": "文件为空",
                "hint": "请确认选择的文件里有内容。"}
    if len(raw) > MAX_FILE_MB * 1024 * 1024:
        return {"ok": False, "code": "too_large",
                "message": "文件超过 %d MB" % MAX_FILE_MB,
                "hint": "请拆分后分批上传，或只导出需要的日期区间。"}

    md5 = hashlib.md5(raw).hexdigest()
    folder = IMPORT_ROOT / datetime.now().strftime("%Y%m")
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / ("%s_%s" % (md5[:10], name))
    if not dest.exists():
        tmp = dest.with_name(dest.name + ".part")
        tmp.write_bytes(raw)
        os.replace(tmp, dest)     # 原子写：网络盘上避免半截文件

    parsed = read_document(dest, ext)
    if not parsed.get("ok"):
        iid = _save_import({"contract_id": contract_id, "file_name": name, "ext": ext,
                            "size": len(raw), "md5": md5, "file_path": str(dest),
                            "engine": "local", "method": "",
                            "status": "failed",
                            "issues": [parsed.get("message", "")]})
        audit("收款识别失败 #%d %s：%s" % (iid, name, parsed.get("message", "")))
        return {"ok": False, "code": parsed.get("code", "parse_error"),
                "message": parsed.get("message", "识别失败"),
                "hint": parsed.get("hint", ""), "import_id": iid,
                "file_name": name}

    _oq = float(parsed.get("ocr_quality") or 0)   # 图片 OCR 的质量分（0~1），0 表示非图片
    existing = _existing_receipts(contract_id)
    res = extract_records(parsed.get("sheets") or [], existing)

    # 文本快照（便于事后核对与排查）
    text_path = ""
    preview = ""
    text_all = ""
    try:
        lines = []
        for sh in parsed.get("sheets") or []:
            lines.append("## " + (sh.get("name") or ""))
            for r in (sh.get("rows") or [])[:2000]:
                lines.append(" | ".join(str(x) for x in r))
        text_all = "\n".join(lines)[:MAX_TEXT_CHARS]
        preview = text_all[:1500]
        if text_all:
            tp = dest.parent / (dest.stem + ".txt")
            tp.write_text(text_all, encoding="utf-8")
            text_path = str(tp)
    except Exception:
        pass

    doc_kind, doc_missing, doc_note = "", [], ""
    doc_res = None
    # 先判断「是不是一张单笔回单」，是的话提前算好单据级结果（跨行聚合）
    if text_all and _doc_is_receipt(text_all):
        doc_res = _records_from_document(text_all, existing, name)
        doc_kind = doc_res.get("kind", "")
        doc_missing = doc_res.get("missing") or []
        doc_note = doc_res.get("note", "")

    # 叙述式/OCR 文本兜底（第一优先）：列结构丢失但仍是「一行一条」的流水
    if not res["rows"] and text_all:
        loose = bool((parsed.get("sheets") or [{}])[0].get("loose"))
        if str(parsed.get("method", "")).startswith("ocr:") or loose:
            _is_ocr = str(parsed.get("method", "")).startswith("ocr:")
            lr = _records_from_lines(text_all, existing, strict=_is_ocr)
            if lr["rows"]:
                res["rows"] = lr["rows"]
                res["skipped"] = (res["skipped"] + lr["skipped"])[:MAX_SKIP_NOTE]
                res["skipped_total"] = res["skipped_total"] + len(lr["skipped"])
                res["dup_existing"] += sum(1 for r in lr["rows"] if r["duplicate"])
                res["warnings"].append(
                    "原文没有对齐的表格列，已按「一行一条」提取（%d 条），请逐行核对金额与日期"
                    % len(lr["rows"]))

    # 单据级兜底（第二优先）：银行回单是「标签-值」版式，整份只有一笔，
    # 日期与金额分处两行，必须跨行聚合 —— 这条路径专门解决单笔回单的 no_records。
    # 若按行只拼出 1 条且置信度明显更低，用单据级结果覆盖（更准，还带上流水号与款项类型）。
    if doc_res is not None and doc_res["rows"]:
        cur_conf = float(res["rows"][0].get("confidence") or 0) if res["rows"] else 0.0
        if not res["rows"] or doc_res["rows"][0]["confidence"] > cur_conf + 0.05:
            res["rows"] = doc_res["rows"]
            res["dup_existing"] += sum(1 for r in doc_res["rows"] if r["duplicate"])
            res["warnings"].append(doc_note)
    elif doc_res is not None and doc_res["skipped"] and not res["rows"]:
        res["skipped"] = (res["skipped"] + doc_res["skipped"])[:MAX_SKIP_NOTE]
        res["skipped_total"] += len(doc_res["skipped"])

    rows = res["rows"]
    engine = "local"
    ai_note = ""

    # 图片 OCR 的质量决定「该有多信任」：干净文本抬到中/高，糊图仍标低
    if _oq > 0 and rows:
        for r in rows:
            r["confidence"] = round(min(0.92, float(r.get("confidence") or 0) + 0.40 * _oq), 2)
            r["conf_label"] = _conf_label(r["confidence"])

    # 合同总金额：每份单据都顺手看一眼，能对上就作为候选交给用户确认
    prefer_cur = ""
    if contract_id:
        try:
            with DB_LOCK, connect() as c:
                cr = c.execute("SELECT currency FROM pay_contracts WHERE id=?",
                               (contract_id,)).fetchone()
            prefer_cur = (cr["currency"] if cr else "") or ""
        except Exception:
            prefer_cur = ""
    contract = guess_contract_value(text_all or preview, prefer_cur,
                                   ocr=str(parsed.get("method", "")).startswith("ocr:"),
                                   ocr_quality=_oq)

    # AI（如 DeepSeek）开着时：合同金额本地没把握就让模型再读一遍
    st = ai_status()
    if st["ready"] and (text_all or preview) and (
            not contract.get("found") or float((contract.get("best") or {}).get("confidence") or 0) < 0.8):
        aic = ai_contract_value(text_all or preview, prefer_cur)
        if aic:
            cands = [aic] + [x for x in (contract.get("candidates") or [])
                             if abs(float(x.get("value") or 0) - aic["value"]) > 0.005]
            contract = dict(contract, found=True, candidates=cands[:3], best=aic, ai=True)

    # AI 增强：开着就参与识别。规整的 Excel/CSV 本地已有把握时不再外发
    low = sum(1 for r in rows if r["conf_label"] == "low")
    structured_ok = ext in ("xlsx", "xlsm", "csv", "tsv") and rows and low == 0
    want_ai = st["ready"] and (bool(payload.get("use_ai")) or not structured_ok)
    if want_ai and (text_all or preview):
        ai = llm_extract(text_all or preview, force=bool(payload.get("use_ai")))
        if ai.get("ok"):
            known = {_receipt_key(r) for r in rows}
            added = 0
            for r in ai["records"]:
                k = _receipt_key(r)
                if k in known:
                    continue
                if any(_receipt_key(x) == k for x in existing):
                    r["duplicate"] = True
                    r["selected"] = False
                    r["issues"] = r["issues"] + ["合同下已存在同日期同金额的收款"]
                known.add(k)
                rows.append(r)
                added += 1
            if added:
                engine = "local+ai"
                ai_note = "AI 模型补充识别 %d 条" % added
            else:
                ai_note = "AI 模型未补充到新记录"
        else:
            ai_note = ai.get("message", "AI 增强未生效")

    summary = summarize(rows, res)
    warnings = list(res["warnings"])
    if ai_note:
        warnings.append(ai_note)
    if summary["mixed_currency"]:
        warnings.append("识别到多种币种（%s），金额不做跨币种相加，请按币种分别核对"
                        % "、".join(k for k in summary["total_by_currency"]
                                   if k != "未标注"))
    if res["dup_existing"]:
        warnings.append("%d 条与合同现有收款重复，已默认不勾选" % res["dup_existing"])
    if not rows:
        if doc_kind == "receipt" and doc_missing:
            warnings.append("已认出银行回单，但缺少%s，请用手动补录补齐"
                            % "、".join(doc_missing))
        elif doc_kind == "receipt-out":
            warnings.append("该回单为付款（转出）方向，未计入收款")
        else:
            warnings.append("没有识别到收款记录：请确认文档包含「日期」与「金额」两列")

    status_v = "parsed" if rows else "empty"
    iid = _save_import({"contract_id": contract_id, "file_name": name, "ext": ext,
                        "size": len(raw), "md5": md5, "file_path": str(dest),
                        "text_path": text_path, "engine": engine,
                        "method": parsed.get("method", ""),
                        "rows_found": len(rows), "rows_selected": summary["selected"],
                        "total_amount": summary["total"],
                        "currency": summary["primary_currency"],
                        "status": status_v, "issues": warnings, "rows": rows})
    audit("收款识别 #%d %s：%d 条候选 / 合计 %s %s（%s）" %
          (iid, name, len(rows), summary["primary_currency"] or "-",
           summary["total"], engine))

    if not rows:
        # 没有收款明细，但认出了合同总金额：这是「合同识别」而不是失败
        if contract.get("found"):
            best = contract["best"]
            iid = _save_import({"contract_id": contract_id, "file_name": name, "ext": ext,
                                "size": len(raw), "md5": md5, "file_path": str(dest),
                                "text_path": text_path, "engine": engine,
                                "method": parsed.get("method", ""),
                                "rows_found": 0, "rows_selected": 0,
                                "total_amount": 0, "currency": best.get("currency") or "",
                                "status": "parsed",
                                "issues": ["识别到合同总金额，可一键填入合同"],
                                "rows": []})
            audit("合同金额识别 #%d %s：%s %s（置信度 %s）" %
                  (iid, name, best.get("currency") or "-", best.get("value"),
                   best.get("confidence")))
            return {"ok": True, "mode": "contract", "import_id": iid, "file_name": name,
                    "ext": ext, "engine": engine,
                    "method": parsed.get("method", ""),
                    "rows": [], "contract": contract,
                    "summary": {"total": 0, "selected": 0, "primary_currency": "",
                                "by_currency": {}, "mixed_currency": False},
                    "warnings": ["这份文件里没有收款流水，只识别到合同金额"],
                    "skipped": res["skipped"], "skipped_total": res["skipped_total"],
                    "tables": res["tables_used"], "sheets": res["sheets_used"],
                    "text_preview": preview,
                    "message": "识别到合同总金额 %s %s，请确认后填入合同" %
                               (best.get("currency") or "", best.get("value"))}
        iid = _save_import({"contract_id": contract_id, "file_name": name, "ext": ext,
                            "size": len(raw), "md5": md5, "file_path": str(dest),
                            "text_path": text_path, "engine": engine,
                            "method": parsed.get("method", ""),
                            "rows_found": 0, "rows_selected": 0,
                            "total_amount": 0, "currency": "",
                            "status": "empty", "issues": warnings, "rows": []})
        audit("收款识别失败 #%d %s：无可识别记录" % (iid, name))
        is_ocr_doc = str(parsed.get("method", "")).startswith("ocr:")
        weak = _ocr_looks_weak(text_all)
        if doc_kind == "receipt" and doc_missing:
            hint = ("已认出这是「银行回单/水单」，但没能读到%s。"
                    "可直接用下方「手动补录」：把回单上的金额和日期填进去即可入库，"
                    "无需重新拍照。（回单版式的金额与日期分处两行，已按跨行聚合解析）"
                    % "、".join(doc_missing))
            code = "receipt_partial"
        elif is_ocr_doc:
            hint = ("图片已 OCR 成文字，但没拼出可用的收款行。常见原因：分辨率偏低、"
                    "数字被拆成「21 5,483 69」这种样子、文字倾斜或反光。"
                    "建议：① 装离线 OCR 引擎（pip install rapidocr onnxruntime）后重传，"
                    "它对中英文数字的分行更准；② 重新截一张更清晰、正向的图；"
                    "③ 直接上传银行导出的 Excel / CSV 流水。"
                    "下方「查看已提取文本」可看实际读到了什么，也可在原文上直接改后重新解析。")
            if weak:
                hint = "OCR 文本质量较差（多处字符无法识别）。" + hint
            code = "no_records"
        else:
            hint = ("逐项检查：① 是否含「日期」「金额」列；② 是否只有合计/余额行；"
                    "③ 金额是否为文本格式。可在下方查看已提取文本核对，"
                    "或用「手动补录」直接填一条收款。")
            code = "no_records"
        return {"ok": False, "code": code,
                "message": ("单据已读取，但缺少%s" % "、".join(doc_missing)) if doc_missing
                           else "文档已读取，但没有识别到可用的收款记录",
                "hint": hint,
                "import_id": iid, "file_name": name,
                # 原文兜底：前端展示可编辑文本，改完可重新解析，不必重传图片
                "raw_text": text_all[:MAX_TEXT_CHARS], "text_preview": preview,
                "doc_kind": doc_kind, "missing": doc_missing,
                "facts": (doc_res or {}).get("facts") or {},
                "can_manual": True, "warnings": warnings,
                "sheets": res["sheets_used"],
                "contract": contract}

    return {"ok": True, "import_id": iid, "file_name": name, "ext": ext,
            "size": len(raw), "engine": engine,
            "method": parsed.get("method", ""),
            "rows": rows, "summary": summary, "warnings": warnings,
            "skipped": res["skipped"], "skipped_total": res["skipped_total"],
            "tables": res["tables_used"], "sheets": res["sheets_used"],
            "text_preview": preview, "raw_text": text_all[:MAX_TEXT_CHARS],
            "doc_kind": doc_kind, "contract": contract,
            "message": "识别到 %d 条收款记录，请核对后导入" % len(rows)}


def parse_text(payload: dict) -> dict:
    """原文兜底：把用户手工修正过的文本重新解析一次（不必重传图片）。

    场景：OCR 把「￥988,000.00」读成「￥988.000.00」或把某行粘在一起，
    用户在「查看已提取文本」里改两个字再点「重新解析」，比重新拍照快得多。
    这里不做文件读写，只跑记录层 + 单据层两条纯函数路径。
    """
    text = str(payload.get("text") or "").strip()
    if not text:
        return {"ok": False, "code": "empty_text", "message": "文本为空",
                "hint": "请把回单上的关键行（金额、日期、户名、流水号）粘贴进来。"}
    if len(text) > MAX_TEXT_CHARS:
        text = text[:MAX_TEXT_CHARS]
    contract_id = int(payload.get("contract_id") or 0)
    existing = _existing_receipts(contract_id)
    name = _safe_name(payload.get("file_name") or "手工文本", 160)

    warnings, rows = [], []
    if _doc_is_receipt(text):
        dr = _records_from_document(text, existing, name)
        rows = dr["rows"]
        if dr.get("note"):
            warnings.append(dr["note"])
        if not rows and dr.get("missing"):
            warnings.append("这段文本像银行回单，但缺少%s" % "、".join(dr["missing"]))
    if not rows:
        lr = _records_from_lines(text, existing, strict=False)
        rows = lr["rows"]
        if rows:
            warnings.append("按「一行一条」解析出 %d 条，请逐行核对" % len(rows))
    engine = "local"
    if not rows and ai_status().get("ready"):
        ai = llm_extract(text, force=True)
        if ai.get("ok") and ai["records"]:
            for r in ai["records"]:
                if any(_receipt_key(x) == _receipt_key(r) for x in existing):
                    r["duplicate"], r["selected"] = True, False
            rows, engine = ai["records"], "ai"
            warnings.append("本地没解析出来，由 %s 读出 %d 条，请逐条核对" % (ai_provider_name(), len(rows)))
        elif not ai.get("ok"):
            warnings.append(ai.get("message", ""))
    if not rows:
        return {"ok": False, "code": "no_records",
                "message": "这段文本里没解析出收款记录",
                "hint": "至少需要「日期」和「金额」两项。可以直接用下方「手动补录」逐项填。",
                "raw_text": text, "can_manual": True, "warnings": warnings}
    summary = summarize(rows, {"dup_existing": sum(1 for r in rows if r["duplicate"])})
    return {"ok": True, "rows": rows, "summary": summary, "warnings": warnings,
            "skipped": [], "skipped_total": 0, "text_preview": text[:1500],
            "raw_text": text, "engine": engine, "method": "text:manual",
            "file_name": name, "import_id": int(payload.get("import_id") or 0) or None,
            "message": "按修正后的原文解析出 %d 条收款，请核对" % len(rows)}


def commit(payload: dict) -> dict:
    """把用户核对后的记录写入 pay_receipts。只接受通过校验的行。"""
    contract_id = int(payload.get("contract_id") or 0)
    if not contract_id:
        return {"ok": False, "message": "请先选择合同"}
    rows = payload.get("rows") or []
    if not isinstance(rows, list) or not rows:
        return {"ok": False, "message": "没有勾选任何记录"}
    iid = int(payload.get("import_id") or 0)

    # 先做纯校验（不开事务），再一次性写入，避免逐条开连接
    plan, skipped = [], []
    for i, r in enumerate(rows):
        date = str(r.get("date") or "")[:10]
        amt, _, _ = parse_amount(r.get("amount"))
        typ = str(r.get("type") or "Other")
        ref = str(r.get("bank_ref") or "")[:120]
        if not date or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            skipped.append({"index": i + 1, "reason": "日期缺失或格式不是 YYYY-MM-DD",
                            "text": "%s %s" % (date, amt)})
            continue
        if not amt or amt <= 0:
            skipped.append({"index": i + 1, "reason": "金额必须为正数",
                            "text": str(r.get("amount"))})
            continue
        if typ not in RECEIPT_TYPES:
            typ = "Other"
        batch_no = r.get("batch_no")
        try:
            batch_no = int(batch_no) if batch_no not in (None, "") else None
        except Exception:
            batch_no = None
        plan.append({"date": date, "amount": round(amt, 2), "type": typ, "ref": ref,
                     "batch_no": batch_no,
                     "remark": str(r.get("remark") or "")[:500],
                     "confidence": float(r.get("confidence") or 0)})

    if not plan:
        return {"ok": False, "message": "没有可写入的记录（%s）" %
                (skipped[0]["reason"] if skipped else "全部校验未通过"),
                "skipped": skipped}

    inserted, total = 0, 0.0
    seen = set()
    with DB_LOCK, connect() as c:
        if not c.execute("SELECT 1 FROM pay_contracts WHERE id=?",
                         (contract_id,)).fetchone():
            return {"ok": False, "message": "合同不存在或已被删除，请刷新后重试"}
        existing = {_receipt_key(dict(x)) for x in c.execute(
            "SELECT date,amount,bank_ref FROM pay_receipts WHERE contract_id=?",
            (contract_id,))}
        for p in plan:
            key = (p["date"], p["amount"], p["ref"].strip().upper())
            if key in existing or key in seen:
                skipped.append({"index": 0, "reason": "与已有收款重复，已跳过",
                                "text": "%s %.2f %s" % (p["date"], p["amount"], p["ref"])})
                continue
            seen.add(key)
            c.execute("INSERT INTO pay_receipts(contract_id,batch_no,date,type,"
                      "bank_ref,amount,remark,created_at,source,import_id,confidence) "
                      "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                      (contract_id, p["batch_no"], p["date"], p["type"], p["ref"],
                       p["amount"], p["remark"], now_str(), "ai", iid or None,
                       p["confidence"]))
            inserted += 1
            total = round(total + p["amount"], 2)

    if iid:
        _finish_import(iid, status="committed" if inserted else "parsed",
                       rows_selected=inserted, total_amount=total)
    audit("AI 收款导入：合同 #%d 写入 %d 条，跳过 %d 条，合计 %.2f" %
          (contract_id, inserted, len(skipped), total))
    if not inserted:
        return {"ok": False, "message": "没有可写入的记录（%s）" %
                (skipped[0]["reason"] if skipped else "全部校验未通过"),
                "skipped": skipped}
    return {"ok": True, "inserted": inserted, "skipped": skipped, "total": total,
            "message": "已导入 %d 条收款，合计 %.2f%s" %
                       (inserted, total, ("，跳过 %d 条" % len(skipped)) if skipped else "")}


def audit(msg: str) -> None:
    """只写文件日志：commit/extract 可能处在写事务里，不碰数据库。"""
    try:
        with open(LOG_DIR / ("app-%s.log" % datetime.now().strftime("%Y%m")),
                  "a", encoding="utf-8") as f:
            f.write("%s [INFO] %s\n" % (now_str(), msg))
    except Exception:
        pass
