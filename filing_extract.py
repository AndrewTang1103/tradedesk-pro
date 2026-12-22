# -*- coding: utf-8 -*-
"""v5.5 文档中心：留档 · 预览 · 信息提取。

- 后台逐个读客户文件夹里的 PDF / Word / Excel / PPT / 文本，取出文字存进 file_text，
  建全文索引（SQLite FTS5 trigram，中英文都能按片段搜），以后找文件不用记文件名。
- 从文字里按规则提取外贸单据要素：合同号、PO 号、PI/CI 号、提单号、柜号、金额、贸易术语、
  付款方式、日期——在预览旁边列出来，可以一键复制。
- 需要更深的「这份文件讲了什么」，可以让 DeepSeek 读一份（只发这一份的文字，结果存下来）。
- 读文件和调模型都不占数据库锁：每个文件读完再短暂加锁写一次。
"""
from __future__ import annotations

import json
import re
import threading
import time
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from core import now_str
import filing

TEXT_EXT = {"pdf", "docx", "xlsx", "xlsm", "pptx", "txt", "csv", "md", "eml", "html", "htm", "json", "xml"}
MAX_BYTES = 40 * 1024 * 1024
MAX_CHARS = 200000

SCHEMA = """
CREATE TABLE IF NOT EXISTS file_text (
    file_id INTEGER PRIMARY KEY,
    method TEXT DEFAULT '', chars INTEGER DEFAULT 0, status TEXT DEFAULT '',  -- ok / empty / too_big / error
    fields TEXT DEFAULT '{}', ai TEXT DEFAULT '', ai_at TEXT DEFAULT '',
    size INTEGER DEFAULT 0, mtime REAL DEFAULT 0, extracted_at TEXT
);
"""
FTS = "CREATE VIRTUAL TABLE IF NOT EXISTS file_fts USING fts5(name, body, tokenize='trigram')"


def ensure(c) -> None:
    filing.ensure(c)
    c.executescript(SCHEMA)
    try:
        c.execute(FTS)
    except Exception:          # 极老的 SQLite 不支持 trigram：退回普通分词，英文照样能搜
        c.execute("CREATE VIRTUAL TABLE IF NOT EXISTS file_fts USING fts5(name, body)")


# ---------------------------------------------------------------- 取文字
P = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


def _pptx_text(path: Path) -> str:
    out = []
    with zipfile.ZipFile(path) as z:
        slides = sorted((n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                        key=lambda n: int(re.findall(r"\d+", n)[-1]))
        for i, n in enumerate(slides, 1):
            root = ET.fromstring(z.read(n))
            paras = []
            for p in root.iter(P + "p"):
                t = "".join((x.text or "") for x in p.iter(P + "t")).strip()
                if t:
                    paras.append(t)
            out.append("## 第 %d 页\n%s" % (i, "\n".join(paras)))
    return "\n\n".join(out)


def read_text(path: Path, ext: str) -> tuple[str, str]:
    import parser as dp
    ext = ext.lower()
    if ext == "pdf":
        return dp._parse_pdf(path)
    if ext == "docx":
        return dp._parse_docx(path)
    if ext in ("xlsx", "xlsm"):
        return dp._parse_xlsx(path)
    if ext == "pptx":
        return _pptx_text(path), "pptx"
    raw = path.read_bytes()
    text = dp._decode(raw)
    if ext in ("html", "htm"):
        text = re.sub(r"<[^>]+>", " ", text)
    return text, "plain"


# ---------------------------------------------------------------- 提取要素
AMT_RE = re.compile(r"(?<![A-Z])(USD|US\$|EUR|CNY|RMB|SAR|AED|GBP|€|\$|￥|¥)\s?([0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]{1,2})?|[0-9]{3,}(?:\.[0-9]{1,2})?)", re.I)
CUR_MAP = {"US$": "USD", "$": "USD", "€": "EUR", "￥": "CNY", "¥": "CNY", "RMB": "CNY"}
PATTERNS = [
    ("合同号", re.compile(r"\b(DW-T-\d{6,8}(?:-\d{1,4})?(?:-[A-Z0-9]{1,4})?|DW-T-\d{2,4})\b")),
    ("合同号", re.compile(r"(?:Contract|S/C|Sales Contract)\s*(?:No\.?|Number|#)\s*[:：]?\s*([A-Z0-9][A-Z0-9\-/]{4,30})", re.I)),
    ("PO 号", re.compile(r"\b(?:P\.?O\.?|Purchase Order)\s*(?:No\.?|Number|#)?\s*[:：]?\s*(\d{6,12})\b", re.I)),
    ("PI 号", re.compile(r"\b(PI[-_ ]?\d{6,8}(?:-\d{1,3})?)\b")),
    ("发票号", re.compile(r"(?:Invoice|Inv\.)\s*(?:No\.?|Number|#)\s*[:：]?\s*([A-Z0-9][A-Z0-9\-/]{4,30})", re.I)),
    ("提单号", re.compile(r"(?:B/L|Bill of Lading|BL)\s*(?:No\.?|Number|#)\s*[:：]?\s*([A-Z0-9]{8,20})", re.I)),
    ("柜号", re.compile(r"\b([A-Z]{3}U\s?\d{7})\b")),
    ("贸易术语", re.compile(r"\b((?:EXW|FOB|FCA|CFR|CIF|CPT|CIP|DAP|DPU|DDP)(?:[ \t]+(?!Date\b|Port\b|Price\b|Term)[A-Z][A-Za-z]+(?:[ \t](?!Date\b|Port\b)[A-Z][a-z]+)?)?)\b")),
    ("付款方式", re.compile(r"((?:\d{1,3}\s?%\s*(?:T/T|TT|advance|deposit|down payment|balance)[^\n.;]{0,40})|(?:L/C at sight|L/C \d+ days)|(?:T/T in advance))", re.I)),
    ("HS 编码", re.compile(r"\b(?:HS\s*(?:Code)?\s*[:：]?\s*)(\d{4}\.?\d{2}(?:\.?\d{2,4})?)\b", re.I)),
    ("邮箱", re.compile(r"\b([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")),
]
DATE_RE = re.compile(r"\b(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})\b|\b(\d{1,2})[-/. ](Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[-/. ,]+(20\d{2})\b", re.I)
MON = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
TOTAL_RE = re.compile(r"(?:grand\s+total|total\s+(?:amount|contract\s+value|value|price)|合同总(?:价|额|金额)|总金额|total)\s*(?:\(\s*(?:USD|EUR|CNY|SAR)\s*\))?\s*[:：]?\s*(USD|US\$|EUR|CNY|RMB|SAR|\$|€)?\s?([0-9][0-9,]*\.?[0-9]{0,2})", re.I)


def extract_fields(text: str) -> dict:
    out: dict = {}
    t = text[:MAX_CHARS]
    for label, rx in PATTERNS:
        vals = []
        for m in rx.finditer(t):
            v = re.sub(r"\s+", " ", m.group(1)).strip(" .,:;")
            if label == "柜号":
                v = v.replace(" ", "")
            if v and v not in vals and v not in out.get(label, []):
                vals.append(v)
            if len(vals) >= 6:
                break
        if vals:
            out.setdefault(label, []).extend(vals)
    amts = []
    for m in AMT_RE.finditer(t):
        raw = m.group(1)
        cur = CUR_MAP.get(raw, CUR_MAP.get(raw.upper(), raw.upper()))
        try:
            v = float(m.group(2).replace(",", ""))
        except ValueError:
            continue
        if v < 10:
            continue
        amts.append((v, cur))
    if amts:
        seen, top = set(), []
        for v, cur in sorted(amts, key=lambda x: -x[0]):
            k = (round(v, 2), cur)
            if k in seen:
                continue
            seen.add(k)
            top.append("%s %s" % (cur, format(v, ",.2f")))
            if len(top) >= 5:
                break
        out["金额"] = top
    tot = TOTAL_RE.search(t)
    if tot:
        try:
            v = float(tot.group(2).replace(",", ""))
            if v >= 10:
                raw = tot.group(1) or ""
                cur = CUR_MAP.get(raw, CUR_MAP.get(raw.upper(), raw.upper()))
                out["合计"] = [("%s %s" % (cur, format(v, ",.2f"))).strip()]
        except ValueError:
            pass
    ds = []
    for m in DATE_RE.finditer(t):
        try:
            if m.group(1):
                y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            else:
                y, mo, d = int(m.group(6)), MON[m.group(5)[:3].lower()], int(m.group(4))
            if 1 <= mo <= 12 and 1 <= d <= 31:
                s = "%04d-%02d-%02d" % (y, mo, d)
                if s not in ds:
                    ds.append(s)
        except (ValueError, KeyError):
            continue
        if len(ds) >= 8:
            break
    if ds:
        out["日期"] = ds
    return out


# ---------------------------------------------------------------- 后台提取
_worker = {"thread": None, "running": False, "done": 0, "todo": 0, "current": "", "started": 0.0}
_lock = threading.Lock()


def pending(c, customer_id: int | None = None, limit: int = 400) -> list:
    ensure(c)
    where = ["f.missing=0", "f.dup_of IS NULL", "f.ext IN (%s)" % ",".join("'%s'" % e for e in TEXT_EXT),
             "(t.file_id IS NULL OR t.size<>f.size OR ABS(t.mtime-f.mtime)>1)"]
    args = []
    if customer_id:
        where.append("f.customer_id=?")
        args.append(customer_id)
    return [dict(r) for r in c.execute(
        "SELECT f.id, f.rel_path, f.name, f.ext, f.size, f.mtime FROM file_index f LEFT JOIN file_text t ON t.file_id=f.id "
        "WHERE " + " AND ".join(where) + " ORDER BY f.doc_date DESC LIMIT ?", args + [limit])]


def extract_one(locked_db, f: dict) -> str:
    p = filing.abs_path(f["rel_path"])
    status, method, text = "error", "", ""
    if not p or not p.is_file():
        status = "missing"
    elif f["size"] > MAX_BYTES:
        status = "too_big"
    else:
        try:
            text, method = read_text(p, f["ext"])
            text = (text or "")[:MAX_CHARS]
            status = "ok" if len(text.strip()) > 20 else "empty"
        except Exception as e:  # 坏文件、加密文件
            status, method = "error", str(e)[:80]
    fields = extract_fields(text) if status == "ok" else {}
    with locked_db() as c:
        c.execute("INSERT OR REPLACE INTO file_text(file_id, method, chars, status, fields, size, mtime, extracted_at, ai, ai_at) "
                  "VALUES(?,?,?,?,?,?,?,?, COALESCE((SELECT ai FROM file_text WHERE file_id=?),''), "
                  "COALESCE((SELECT ai_at FROM file_text WHERE file_id=?),''))",
                  (f["id"], method, len(text), status, json.dumps(fields, ensure_ascii=False), f["size"], f["mtime"],
                   now_str(), f["id"], f["id"]))
        c.execute("DELETE FROM file_fts WHERE rowid=?", (f["id"],))
        c.execute("INSERT INTO file_fts(rowid, name, body) VALUES(?,?,?)", (f["id"], f["name"], text if status == "ok" else ""))
        c.commit()
    return status


def start(locked_db, customer_id: int | None = None) -> dict:
    """开一个后台线程把还没读过的文件读一遍。已经在跑就只返回进度。"""
    with _lock:
        if _worker["running"]:
            return status()
        with locked_db() as c:
            todo = pending(c, customer_id, limit=5000)
        _worker.update(running=True, done=0, todo=len(todo), current="", started=time.time())

    def run():
        try:
            for f in todo:
                _worker["current"] = f["name"]
                try:
                    extract_one(locked_db, f)
                except Exception:
                    pass
                _worker["done"] += 1
        finally:
            _worker.update(running=False, current="")

    th = threading.Thread(target=run, name="filing-extract", daemon=True)
    _worker["thread"] = th
    th.start()
    return status()


def status() -> dict:
    return {"ok": True, "running": _worker["running"], "done": _worker["done"], "todo": _worker["todo"],
            "current": _worker["current"]}


# ---------------------------------------------------------------- 查询
def info(c, fid: int) -> dict:
    ensure(c)
    f = c.execute("SELECT f.*, p.project_no, p.name AS project_name, cu.company_name FROM file_index f "
                  "LEFT JOIN projects p ON p.id=f.project_id LEFT JOIN customers cu ON cu.id=f.customer_id WHERE f.id=?",
                  (fid,)).fetchone()
    if not f:
        return {"ok": False, "message": "文件不存在"}
    d = dict(f)
    t = c.execute("SELECT * FROM file_text WHERE file_id=?", (fid,)).fetchone()
    d["text_status"] = t["status"] if t else ("unsupported" if f["ext"] not in TEXT_EXT else "pending")
    d["fields"] = json.loads(t["fields"] or "{}") if t else {}
    d["ai"] = json.loads(t["ai"]) if t and t["ai"] else None
    d["chars"] = t["chars"] if t else 0
    d["type_cn"] = filing.TYPE.get(f["doc_type"], filing.TYPE["OTH"])["cn"]
    d["dup_path"] = ""
    if f["dup_of"]:
        o = c.execute("SELECT rel_path FROM file_index WHERE id=?", (f["dup_of"],)).fetchone()
        d["dup_path"] = o["rel_path"] if o else ""
    d["preview"] = preview_kind(f["ext"])
    return {"ok": True, "file": d}


def preview_kind(ext: str) -> str:
    ext = (ext or "").lower()
    if ext == "pdf":
        return "pdf"
    if ext in ("jpg", "jpeg", "png", "gif", "webp", "bmp", "svg"):
        return "image"
    if ext in ("mp4", "mov", "webm", "m4v"):
        return "video"
    if ext in ("mp3", "wav", "m4a"):
        return "audio"
    if ext in ("docx", "xlsx", "xlsm", "pptx"):
        return "office"
    if ext in ("txt", "csv", "md", "json", "xml", "log", "eml"):
        return "text"
    if ext in ("doc", "xls", "ppt", "rtf", "odt", "ods", "odp"):
        return "office_legacy"
    return "none"


def text_of(c, fid: int, limit: int = 60000) -> str:
    r = c.execute("SELECT body FROM file_fts WHERE rowid=?", (fid,)).fetchone()
    return (r["body"] if r else "")[:limit]


def search(c, q: dict) -> dict:
    """搜文件名和文件内容。≥3 个字用全文索引，更短的退回 LIKE。"""
    ensure(c)
    s = str(q.get("q") or "").strip()
    cid = int(q.get("customer_id") or 0)
    if not s:
        return {"ok": True, "items": [], "total": 0}
    args: list = []
    if len(s) >= 3:
        term = '"' + s.replace('"', '""') + '"'
        sql = ("SELECT f.id, snippet(file_fts, 1, '[[', ']]', ' … ', 12) AS snip FROM file_fts "
               "JOIN file_index f ON f.id=file_fts.rowid WHERE file_fts MATCH ? AND f.missing=0")
        args.append(term)
    else:
        sql = ("SELECT f.id, substr(x.body, max(1, instr(x.body, ?)-30), 80) AS snip FROM file_index f "
               "JOIN file_fts x ON x.rowid=f.id WHERE f.missing=0 AND (x.body LIKE ? OR f.name LIKE ?)")
        args += [s, "%" + s + "%", "%" + s + "%"]
    if cid:
        sql += " AND f.customer_id=?"
        args.append(cid)
    sql += " LIMIT 300"
    hits = {r["id"]: r["snip"] for r in c.execute(sql, args)}
    # 文件名命中（还没读过文字的也能搜到）
    for r in c.execute("SELECT id FROM file_index WHERE missing=0 AND name LIKE ?" + (" AND customer_id=?" if cid else "") + " LIMIT 200",
                       ["%" + s + "%"] + ([cid] if cid else [])):
        hits.setdefault(r["id"], "")
    if not hits:
        return {"ok": True, "items": [], "total": 0}
    rows = c.execute("SELECT f.*, p.project_no FROM file_index f LEFT JOIN projects p ON p.id=f.project_id "
                     "WHERE f.id IN (%s) ORDER BY f.doc_date DESC" % ",".join("?" * len(hits)), list(hits)).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d["type_cn"] = filing.TYPE.get(d["doc_type"], filing.TYPE["OTH"])["cn"]
        d["folder"] = d["rel_path"].rsplit("/", 1)[0] if "/" in d["rel_path"] else ""
        sn = (hits.get(d["id"]) or "").replace("\n", " ")
        d["snippet"] = re.sub(r"\s{2,}", " ", sn)[:220]
        items.append(d)
    return {"ok": True, "items": items, "total": len(items)}


AI_PROMPT = ("你是外贸业务员的文件助手。读下面这份文件的文字，只输出 JSON，用中文：\n"
             '{"summary":"一两句话说清这是什么文件、关键结论（60 字内）",'
             '"doc_kind":"合同/形式发票/商业发票/提单/装箱单/报价单/图纸/会议纪要/付款凭证/其他",'
             '"parties":"买方、卖方或相关方","amount":"合同或单据金额，带币种，没有就空",'
             '"dates":"关键日期（签订、交货、到期），没有就空","numbers":"合同号/发票号/提单号等编号",'
             '"todo":"业务员需要跟进的事，没有就空"}')


def ai_read(locked_db, p: dict) -> dict:
    import payment_ai
    fid = int(p.get("id") or 0)
    with locked_db() as c:
        ensure(c)
        f = c.execute("SELECT name FROM file_index WHERE id=?", (fid,)).fetchone()
        if not f:
            return {"ok": False, "message": "文件不存在"}
        text = text_of(c, fid, 12000)
    if len(text.strip()) < 20:
        return {"ok": False, "message": "这份文件没有可读的文字（可能是扫描件或图片），没法让 AI 读"}
    r = payment_ai.ai_json(AI_PROMPT, "文件名：%s\n\n%s" % (f["name"], text), timeout=60)
    if not r.get("ok"):
        return r
    with locked_db() as c:
        c.execute("UPDATE file_text SET ai=?, ai_at=? WHERE file_id=?", (json.dumps(r["data"], ensure_ascii=False), now_str(), fid))
        c.commit()
        return info(c, fid)
