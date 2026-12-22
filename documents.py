# -*- coding: utf-8 -*-
"""统一文档中心：上传、归档、检索、打开、删除、解析。

设计参考（来自用户提供的 v3.3.2 参考软件，PYZ 内 modules.finance /
modules.contract / modules.invoice_system / core.database）：
  - InvoiceUploadDialog：拖放框 + 多文件 + 文件计数 + 按客户文件夹归档
  - ContractDetailDialog._upload_attachment / _load_attachments /
    _open_attachment / _delete_attachment：上传附件 + 附件列表 + 打开 / 删除
  - contract_attachments 表：file_name / file_path / file_size / upload_time
  - 目录分类：合同原件 / 扫描件、付款凭证、对账单、识别结果、统计报表

与参考软件的关键差异：上传**不要求先建项目**，可只归档、可关联客户/项目/询盘/合同，
原件只读保留，扫描件如实标记 need_ocr，不假装已识别。
"""
from __future__ import annotations

import base64
import hashlib
import os
import json
import re
import shutil
from datetime import datetime
from pathlib import Path

from core import DATA, DB_LOCK, LOG_DIR, connect, now_str
import entity
import parser as doc_parser


def audit(msg: str) -> None:
    """只写文件日志，不碰数据库。

    关键：上传处于写事务中，若此时调用 core.log()（会另开连接写 logs 表），
    SQLite WAL 只允许一个写事务，第二个连接会一直等到 busy_timeout(30s) 超时，
    表现为上传卡住 30 秒，客户端断开后事务回滚、留下孤儿文件。
    """
    try:
        with open(LOG_DIR / ("app-%s.log" % datetime.now().strftime("%Y%m")),
                  "a", encoding="utf-8") as f:
            f.write("%s [INFO] %s\n" % (now_str(), msg))
    except Exception:
        pass


DOC_ROOT = DATA / "documents"
TRASH_DIR = DOC_ROOT / "_trash"
DOC_ROOT.mkdir(parents=True, exist_ok=True)
TRASH_DIR.mkdir(parents=True, exist_ok=True)

MAX_UPLOAD_MB = 20

# 分类沿用参考软件的 4P1O 归档思路，并补齐收付款场景
CATEGORIES = [
    ("contract_original", "合同原件 / 扫描件"),
    ("payment_voucher", "付款凭证 / 水单"),
    ("statement", "对账单 / 银行流水"),
    ("invoice", "发票 / 票据"),
    ("quotation", "报价单 / 规格书"),
    ("drawing", "图纸 / 技术资料"),
    ("ocr_result", "识别结果"),
    ("report", "统计报表"),
    ("other", "其他资料"),
]
CATEGORY_LABEL = dict(CATEGORIES)

# 允许上传的扩展名（比解析能力更宽：扫描件、图片、压缩包都能归档）
PARSEABLE_EXT = {"txt", "md", "markdown", "csv", "json", "log", "eml",
                 "docx", "xlsx", "pdf"}
IMAGE_EXT = {"png", "jpg", "jpeg", "bmp", "tif", "tiff", "webp", "gif"}
OTHER_EXT = {"doc", "xls", "ppt", "pptx", "xlsm", "zip", "rar", "7z",
             "msg", "rtf", "xml", "html", "htm"}
ALLOWED_EXT = PARSEABLE_EXT | IMAGE_EXT | OTHER_EXT

PARSE_STATUS_LABEL = {
    "parsed": "已解析", "need_ocr": "需 OCR（扫描件）", "stored": "仅归档",
    "failed": "解析失败", "pending": "待处理",
}


def _safe(s: str, limit: int = 60) -> str:
    s = re.sub(r"[\\/:*?\"<>|\r\n\t\x00-\x1f]", "_", str(s or "")).strip(" .")
    return (s[:limit] or "未命名")


def _slug(c, kind: str, ref_id: int) -> str:
    """归档作用域目录名：客户_<id>_<名称> / 项目_<id>_<名称> / 询盘_<id>。"""
    try:
        if kind == "customer" and ref_id:
            row = c.execute("SELECT company_name FROM customers WHERE id=?",
                            (ref_id,)).fetchone()
            return "客户_%s_%s" % (ref_id, _safe(row["company_name"], 40) if row else "")
        if kind == "project" and ref_id:
            row = c.execute("SELECT name FROM projects WHERE id=?", (ref_id,)).fetchone()
            return "项目_%s_%s" % (ref_id, _safe(row["name"], 40) if row else "")
        if kind == "inquiry" and ref_id:
            return "询盘_%s" % ref_id
        if kind == "contract" and ref_id:
            return "合同_%s" % ref_id
    except Exception:
        pass
    return "未关联"


def _folder(c, payload: dict) -> Path:
    """按「年月 / 客户或项目 / 分类」归档，复刻参考软件的按客户文件夹保存。"""
    month = datetime.now().strftime("%Y%m")
    scope_kind, scope_id = "", 0
    for k in ("customer_id", "project_id", "inquiry_id", "contract_id"):
        v = int(payload.get(k) or 0)
        if v:
            scope_kind = k.replace("_id", "")
            scope_id = v
            break
    scope = _slug(c, scope_kind, scope_id) if scope_kind else "未关联"
    cat = payload.get("category") or "other"
    folder = DOC_ROOT / month / _safe(scope, 70) / _safe(CATEGORY_LABEL.get(cat, cat), 40)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def upload_one(c, payload: dict) -> dict:
    """上传单个文件。返回记录 + 可选节点草案；不写 project_nodes。"""
    name = Path(str(payload.get("file_name") or "upload.bin")).name
    name = _safe(name, 180)
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in ALLOWED_EXT:
        return {"ok": False, "message": "不支持的文件类型 .%s（支持 PDF / Word / Excel / 图片 / 文本 / 压缩包）" % ext}
    try:
        raw = base64.b64decode(str(payload.get("data_base64") or ""), validate=True)
    except Exception:
        return {"ok": False, "message": "文件数据不是合法的 base64"}
    if not raw:
        return {"ok": False, "message": "文件为空"}
    if len(raw) > MAX_UPLOAD_MB * 1024 * 1024:
        return {"ok": False, "message": "文件超过 %d MB 限制" % MAX_UPLOAD_MB}

    digest = hashlib.md5(raw).hexdigest()
    dup = c.execute("SELECT id,file_name FROM documents WHERE md5=? "
                        "AND COALESCE(deleted_at,'')='' LIMIT 1",
                    (digest,)).fetchone()
    if dup:
        return {"ok": False, "duplicate": True,
                "message": "已存在相同文件「%s」（#%d），未重复归档" %
                           (dup["file_name"], dup["id"])}

    folder = _folder(c, payload)
    dest = folder / ("%s_%s" % (digest[:10], name))
    # 原子落盘：先写 .part 再 rename。放到网络盘/云挂载盘上时，
    # 中途断线不会留下「一半的坏文件」——要么完整，要么不存在。
    tmp = dest.with_name(dest.name + ".part")
    tmp.write_bytes(raw)
    os.replace(tmp, dest)

    # 只对可解析类型抽文本；图片/扫描件如实标记 need_ocr，其余仅归档
    text_path, parse_status, parse_summary, capability, text = "", "stored", "", "", ""
    if ext in PARSEABLE_EXT:
        cap = doc_parser.route(name)
        capability = cap.get("id", "")
        parsed = doc_parser.parse_file(dest, cap)
        if parsed.get("ok"):
            text_path = str(folder / (dest.stem + ".txt"))
            Path(text_path).write_text(parsed["text"], encoding="utf-8")
            parse_status, parse_summary = "parsed", parsed.get("message", "")
            text = parsed.get("text", "")[:200000]
        else:
            parse_status = "need_ocr" if ext in ("pdf",) else "failed"
            parse_summary = parsed.get("message", "")
    elif ext in IMAGE_EXT:
        parse_status, parse_summary = "need_ocr", "图片/扫描件已归档，需 OCR 才能抽取文字"
    else:
        parse_status, parse_summary = "stored", "已归档原件（该格式不自动抽取文本）"

    cur = c.execute(
        "INSERT INTO documents(file_name,file_path,size,ext,md5,category,"
        "customer_id,project_id,inquiry_id,contract_id,parse_status,"
        "parse_summary,text_path,capability,note,batch_id,uploaded_at,created_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (name, str(dest), len(raw), ext, digest,
         payload.get("category") or "other",
         int(payload.get("customer_id") or 0) or None,
         int(payload.get("project_id") or 0) or None,
         int(payload.get("inquiry_id") or 0) or None,
         int(payload.get("contract_id") or 0) or None,
         parse_status, parse_summary, text_path, capability,
         str(payload.get("note") or "")[:500],
         str(payload.get("batch_id") or ""), now_str(), now_str()))
    doc_id = cur.lastrowid

    # 审计 / 客户时间线：复刻参考软件"上传到对应客户文件夹"的联动
    cid = int(payload.get("customer_id") or 0)
    if cid:
        try:
            entity.add_activity(c, cid, "doc", "documents", doc_id,
                                "上传文档：%s" % CATEGORY_LABEL.get(
                                    payload.get("category"), "其他资料"),
                                name)
        except Exception:
            pass
    audit("上传文档 #%d %s（%d B，%s，%s）" %
          (doc_id, name, len(raw), parse_status,
           CATEGORY_LABEL.get(payload.get("category"), "其他资料")))

    out = {"ok": True, "id": doc_id, "file_name": name, "size": len(raw),
           "ext": ext, "parse_status": parse_status,
           "parse_summary": parse_summary, "category": payload.get("category") or "other",
           "message": "已归档：%s" % name}
    # 解析出的文本一律返回节点草案（只预览，不入库）；是否生成节点由用户在界面决定
    if text:
        outline = doc_parser.extract_outline(text)
        out["outline"] = outline
        out["text_chars"] = len(text)
    return out


def list_documents(q: dict) -> dict:
    kw = "%" + str(q.get("q") or "").strip() + "%"
    cat = str(q.get("category") or "").strip()
    cid = int(q.get("customer_id") or 0)
    scope = str(q.get("scope") or "").strip()
    where, args = ["1=1"], []
    if q.get("q"):
        where.append("(d.file_name LIKE ? OR d.note LIKE ? OR d.parse_summary LIKE ?)")
        args += [kw, kw, kw]
    if cat:
        where.append("d.category=?"); args.append(cat)
    if cid:
        where.append("d.customer_id=?"); args.append(cid)
    if scope == "linked":
        where.append("(d.customer_id IS NOT NULL OR d.project_id IS NOT NULL "
                     "OR d.inquiry_id IS NOT NULL OR d.contract_id IS NOT NULL)")
    elif scope == "unlinked":
        where.append("d.customer_id IS NULL AND d.project_id IS NULL "
                     "AND d.inquiry_id IS NULL AND d.contract_id IS NULL")
    where.append("COALESCE(d.deleted_at,'')=''")
    with DB_LOCK, connect() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT d.*,cu.company_name AS customer_name,pj.name AS project_name "
            "FROM documents d LEFT JOIN customers cu ON cu.id=d.customer_id "
            "LEFT JOIN projects pj ON pj.id=d.project_id "
            "WHERE " + " AND ".join(where) +
            " ORDER BY d.uploaded_at DESC,d.id DESC LIMIT 500", args)]
        all_rows = [dict(r) for r in c.execute(
            "SELECT category,size,parse_status FROM documents "
            "WHERE COALESCE(deleted_at,'')=''")]
        by_cat = [dict(r) for r in c.execute(
            "SELECT category,COUNT(*) n FROM documents "
            "WHERE COALESCE(deleted_at,'')='' GROUP BY category")]
    for r in rows:
        r["category_label"] = CATEGORY_LABEL.get(r["category"], r["category"])
        r["parse_label"] = PARSE_STATUS_LABEL.get(r["parse_status"], r["parse_status"])
        r["exists"] = bool(r["file_path"] and Path(r["file_path"]).exists())
    return {"ok": True, "items": rows, "total": len(rows),
            "total_all": len(all_rows),
            "total_size": sum(x["size"] or 0 for x in all_rows),
            "by_category": [{"category": x["category"],
                             "label": CATEGORY_LABEL.get(x["category"], x["category"]),
                             "n": x["n"]} for x in by_cat],
            "categories": [{"value": k, "label": v} for k, v in CATEGORIES],
            "status_labels": PARSE_STATUS_LABEL}


def options() -> dict:
    with DB_LOCK, connect() as c:
        customers = [dict(r) for r in c.execute(
            "SELECT id,company_name FROM customers WHERE " +
            "merged_into IS NULL OR merged_into=0 ORDER BY company_name LIMIT 500")]
        projects = [dict(r) for r in c.execute(
            "SELECT id,name FROM projects ORDER BY id DESC LIMIT 300")]
    return {"ok": True, "customers": customers, "projects": projects,
            "categories": [{"value": k, "label": v} for k, v in CATEGORIES],
            "max_mb": MAX_UPLOAD_MB}


def update_doc(payload: dict) -> dict:
    doc_id = int(payload.get("id") or 0)
    allowed = ("category", "customer_id", "project_id", "inquiry_id",
               "contract_id", "note")
    fields, vals = [], []
    for k in allowed:
        if k in payload:
            v = payload[k]
            if k.endswith("_id"):
                v = int(v or 0) or None
            fields.append(k + "=?"); vals.append(v)
    if not fields or not doc_id:
        return {"ok": False, "message": "没有可更新的字段"}
    with DB_LOCK, connect() as c:
        c.execute("UPDATE documents SET " + ",".join(fields) + " WHERE id=?",
                  vals + [doc_id])
        audit("更新文档 #%d 归档信息：%s" % (doc_id, ",".join(allowed)))
    return {"ok": True, "message": "归档信息已更新"}


def delete_doc(payload: dict) -> dict:
    """软删除：只打 deleted_at 标记，原件留在原位，回收站可原样恢复。

    以前是把文件搬到 _trash 再物理删行，恢复要反查目录、还容易丢关联
    （客户时间线、知识树节点都挂着 document id）。现在文件不动，只标记。
    """
    doc_id = int(payload.get("id") or 0)
    ts = now_str()
    with DB_LOCK, connect() as c:
        row = c.execute("SELECT * FROM documents WHERE id=? AND COALESCE(deleted_at,'')=''",
                        (doc_id,)).fetchone()
        if not row:
            return {"ok": False, "message": "文档不存在或已删除"}
        c.execute("UPDATE documents SET deleted_at=? WHERE id=?", (ts, doc_id))
        audit("删除文档 #%d %s（软删除，可在回收站恢复）" % (doc_id, row["file_name"]))
    return {"ok": True, "deleted_at": ts,
            "message": "已移入回收站，可在「资料库 → 回收站」恢复"}


def file_row(doc_id: int):
    """供下载接口取记录；调用方负责路径安全校验。"""
    with DB_LOCK, connect() as c:
        row = c.execute("SELECT file_name,file_path FROM documents WHERE id=?",
                        (doc_id,)).fetchone()
    return (row["file_name"], row["file_path"]) if row else None


def reparse(payload: dict) -> dict:
    """对已归档文档重新抽取文本并生成节点草案（不入库）。"""
    doc_id = int(payload.get("id") or 0)
    with DB_LOCK, connect() as c:
        row = c.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
        if not row:
            return {"ok": False, "message": "文档不存在"}
    p = Path(row["file_path"])
    if not p.exists():
        return {"ok": False, "message": "原件已丢失"}
    if row["ext"] not in PARSEABLE_EXT:
        return {"ok": False,
                "message": "该格式（.%s）为扫描件/仅归档类型，需要 OCR 才能抽取文字" % row["ext"]}
    cap = doc_parser.route(row["file_name"])
    parsed = doc_parser.parse_file(p, cap)
    if not parsed.get("ok"):
        return {"ok": False, "message": parsed.get("message", "未提取到文本")}
    text = parsed["text"]
    tp = p.parent / (p.stem + ".txt")
    tp.write_text(text, encoding="utf-8")
    with DB_LOCK, connect() as c:
        c.execute("UPDATE documents SET parse_status='parsed',parse_summary=?,"
                  "text_path=?,capability=? WHERE id=?",
                  (parsed.get("message", ""), str(tp), cap.get("id", ""), doc_id))
    outline = doc_parser.extract_outline(text)
    return {"ok": True, "message": "重新解析成功，生成 %d 个节点草案" % outline.get("count", 0),
            "outline": outline, "text_chars": len(text)}
