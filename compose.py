# -*- coding: utf-8 -*-
"""一键回复闭环：上下文草稿组装、可选 SMTP 发送、发送后自动回写。

设计原则：
- 只依赖 Python 标准库；SMTP 默认关闭，关闭时提供 mailto 与复制降级路径。
- 回复界面在系统内打开，自动带齐客户上下文、往来时间线、附件、历史报价、
  常用话术与未完成待办，用户不必再到邮箱或其他系统查找。
- 绝不自动发送；发送或人工确认成功后才回写询盘状态、待办与客户时间线。
- 授权码复用 core 的 Windows DPAPI 加密凭据（与 IMAP 客户端授权密码相同）。
"""
from __future__ import annotations

import json
import mimetypes
import re
import smtplib
import ssl
import sys
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path
from urllib.parse import quote

from core import (ATT_DIR, BASE, DB_LOCK, connect, get_password, load_config,
                  log, now_str)

TEMPLATES_PATH = BASE / "reply_templates.json"

FALLBACK_TEMPLATES = {
    "schemaVersion": 1,
    "default_greeting": "Dear {name},",
    "default_opening": "Thank you very much for your email. Please find our reply below.",
    "default_closing": "Best regards,\nInquiryCRM Sales Team",
    "templates": [
        {"id": "ack", "label": "收到并确认",
         "text": "Dear {name},\n\nThank you for your email. We have received your inquiry and will revert shortly.\n\nBest regards,\nInquiryCRM Sales Team"},
        {"id": "quote", "label": "报价跟进",
         "text": "Dear {name},\n\nThank you for your inquiry. Please find attached our quotation.\n\nBest regards,\nInquiryCRM Sales Team"},
    ],
}

QUOTE_WORDS = ("quotation", "quote", "offer", "报价", "报价单", "price", "proforma")


def load_templates() -> dict:
    paths = [TEMPLATES_PATH]
    if getattr(sys, "frozen", False):
        paths.append(Path(getattr(sys, "_MEIPASS", "")) / "reply_templates.json")
    for p in paths:
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d.get("templates"), list) and d["templates"]:
                return d
        except Exception:
            pass
    return dict(FALLBACK_TEMPLATES)


def norm_subject(subject: str) -> str:
    s = subject or ""
    for _ in range(4):
        s2 = re.sub(r"(?i)^\s*(re|fw|fwd|答复|回复|转发)\s*[:：]\s*", "", s).strip()
        if s2 == s:
            break
        s = s2
    return re.sub(r"\s+", " ", s).lower()


def strip_reply_prefix(subject: str) -> str:
    s = subject or "(无主题)"
    for _ in range(4):
        s2 = re.sub(r"(?i)^\s*(re|fw|fwd|答复|回复|转发)\s*[:：]\s*", "", s).strip()
        if s2 == s:
            break
        s = s2
    return s or "(无主题)"


def smtp_from_user(cfg: dict) -> str:
    """发件账号优先用 SMTP 配置，未填时复用 IMAP 账号（企业邮同一账号）。"""
    return ((cfg.get("smtp", {}).get("user") or "").strip() or
            (cfg.get("imap", {}).get("user") or "").strip())


def smtp_ready() -> bool:
    cfg = load_config()
    s = cfg.get("smtp", {})
    return bool(s.get("enabled") and smtp_from_user(cfg) and get_password())


def mailto_link(to_addr: str, subject: str, body: str) -> str:
    return "mailto:%s?subject=%s&body=%s" % (
        quote(to_addr or ""), quote(subject or ""), quote((body or "")[:1800]))


def build_draft(c, inquiry_id: int) -> dict:
    """组装回复界面所需的全部上下文。"""
    r = c.execute(
        "SELECT i.*,cu.company_name AS customer_name,cu.importance AS level,"
        "cu.entity_type,cu.stage,cu.background,cu.contact_person,cu.country AS cust_country "
        "FROM inquiries i LEFT JOIN customers cu ON cu.id=i.customer_id WHERE i.id=?",
        (inquiry_id,)).fetchone()
    if not r:
        return {"ok": False, "message": "邮件不存在"}
    d = dict(r)
    to_addr = (d.get("from_email") or "").strip()
    from_name = (d.get("from_name") or "").strip() or (to_addr.split("@")[0] if to_addr else "")
    subject = "Re: " + strip_reply_prefix(d.get("subject") or "")
    cid = d.get("customer_id")

    tpl = load_templates()
    name = from_name or "Sir/Madam"
    greeting = (tpl.get("default_greeting") or "Dear {name},").replace("{name}", name)
    opening = tpl.get("default_opening") or ""
    closing = tpl.get("default_closing") or ""
    raw_body = (d.get("body_text") or "").strip()
    quote_block = ("\n\n----- 原始邮件 / Original Message -----\n"
                   "发件人: %s <%s>\n日期: %s\n主题: %s\n\n%s" %
                   (from_name, to_addr, d.get("received_at") or "",
                    d.get("subject") or "", raw_body[:3500]))
    default_body = "%s\n\n%s\n%s" % (greeting, opening, closing)
    full_body = default_body + quote_block

    timeline, quotes, cust_atts, todos = [], [], [], []
    if cid:
        timeline = [dict(x) for x in c.execute(
            "SELECT id,subject,received_at,from_name,replied FROM inquiries "
            "WHERE customer_id=? AND id<>? ORDER BY received_at DESC LIMIT 8",
            (cid, inquiry_id))]
        quotes = [dict(x) for x in c.execute(
            "SELECT id,subject,received_at,products FROM inquiries "
            "WHERE customer_id=? AND (lower(subject) LIKE '%quot%' "
            "OR lower(subject) LIKE '%offer%' OR lower(subject) LIKE '%price%' "
            "OR subject LIKE '%报价%') ORDER BY received_at DESC LIMIT 5", (cid,))]
        cust_atts = [dict(x) for x in c.execute(
            "SELECT a.id,a.file_name,a.size,a.inquiry_id FROM attachments a "
            "JOIN inquiries i ON i.id=a.inquiry_id WHERE i.customer_id=? "
            "ORDER BY a.id DESC LIMIT 12", (cid,))]
        todos = [dict(x) for x in c.execute(
            "SELECT id,title,priority,due_date,status FROM todos "
            "WHERE customer_id=? AND status='open' ORDER BY due_date,id LIMIT 8", (cid,))]

    atts = [dict(x) for x in c.execute(
        "SELECT id,file_name,size,inquiry_id FROM attachments WHERE inquiry_id=? ORDER BY id",
        (inquiry_id,))]
    seen = {a["id"] for a in atts}
    atts += [a for a in cust_atts if a["id"] not in seen]

    return {
        "ok": True,
        "inquiry_id": inquiry_id,
        "to": to_addr,
        "cc": "",
        "subject": subject,
        "in_reply_to": d.get("message_id") or "",
        "body": full_body,
        "quote_block": quote_block,
        "include_quote": True,
        "customer": {
            "id": cid,
            "name": d.get("customer_name") or d.get("company") or "未关联客户",
            "contact": d.get("contact_person") or from_name,
            "country": d.get("cust_country") or d.get("country") or "",
            "level": d.get("level") or "B",
            "entity_type": d.get("entity_type") or "unknown",
            "stage": d.get("stage") or "lead",
            "background": d.get("background") or "",
        },
        "source": {"subject": d.get("subject") or "", "from": "%s <%s>" % (from_name, to_addr),
                   "date": d.get("received_at") or "", "folder": d.get("folder") or "",
                   "products": d.get("products") or "", "replied": bool(d.get("replied"))},
        "timeline": timeline,
        "quotes": quotes,
        "attachments": atts,
        "todos": todos,
        "templates": tpl.get("templates", []),
        "smtp_ready": smtp_ready(),
        "smtp": {"host": load_config().get("smtp", {}).get("host", ""),
                 "user": smtp_from_user(load_config())},
        "mailto": mailto_link(to_addr, subject, full_body),
    }


def _attachments(c, ids: list) -> list[tuple[str, bytes, str]]:
    out = []
    for fid in ids[:20]:
        try:
            row = c.execute("SELECT file_name,file_path FROM attachments WHERE id=?",
                            (int(fid),)).fetchone()
        except Exception:
            continue
        if not row or not row["file_path"]:
            continue
        p = Path(row["file_path"]).resolve()
        if ATT_DIR.resolve() not in p.parents or not p.is_file():
            continue
        if p.stat().st_size > 20 * 1024 * 1024:
            continue
        ctype, _ = mimetypes.guess_type(row["file_name"] or "")
        out.append((row["file_name"] or p.name, p.read_bytes(),
                    ctype or "application/octet-stream"))
    return out


def send_reply(payload: dict) -> dict:
    """可选：通过配置的 SMTP 发送回复。未启用或缺少凭据时返回降级信息。"""
    iid = int(payload.get("id") or payload.get("inquiry_id") or 0)
    to_addr = (payload.get("to") or "").strip()
    subject = (payload.get("subject") or "").strip()
    body = payload.get("body") or ""
    if not to_addr or not subject or not body.strip():
        return {"ok": False, "message": "收件人、主题与正文不能为空"}
    cfg = load_config()
    s = cfg.get("smtp", {})
    if not s.get("enabled"):
        return {"ok": False, "reason": "smtp_disabled",
                "message": "系统内发送未启用。请用「打开邮件客户端」或「复制内容」完成发送，再点「已发送，标记回复」。",
                "mailto": mailto_link(to_addr, subject, body)}
    user = smtp_from_user(cfg)
    pwd = get_password()
    if not user or not pwd:
        return {"ok": False, "reason": "no_credential",
                "message": "缺少发件账号或客户端授权码。请在「系统设置 → 邮件发送」保存 IMAP/客户端授权码。",
                "mailto": mailto_link(to_addr, subject, body)}
    host = (s.get("host") or "smtp.qiye.163.com").strip()
    port = int(s.get("port") or 465)
    use_ssl = bool(s.get("ssl", True))

    msg = EmailMessage()
    msg["From"] = user
    msg["To"] = to_addr
    if (payload.get("cc") or "").strip():
        msg["Cc"] = payload["cc"].strip()
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=user.rsplit("@", 1)[-1] or "localhost")
    if (payload.get("in_reply_to") or "").startswith("<"):
        msg["In-Reply-To"] = payload["in_reply_to"]
        msg["References"] = payload["in_reply_to"]
    msg.set_content(body, charset="utf-8")
    with DB_LOCK, connect() as c:
        files = _attachments(c, payload.get("attachment_ids") or [])
    for name, data, ctype in files:
        maintype, subtype = (ctype.split("/", 1) + ["octet-stream"])[:2]
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=name)

    try:
        ctx = ssl.create_default_context()
        if use_ssl:
            server = smtplib.SMTP_SSL(host, port, timeout=25, context=ctx)
        else:
            server = smtplib.SMTP(host, port, timeout=25)
        with server as srv:
            if not use_ssl:
                srv.ehlo()
                srv.starttls(context=ctx)
                srv.ehlo()
            srv.login(user, pwd)
            srv.send_message(msg)
    except Exception as e:
        log("ERROR", "SMTP 发送失败：%s" % e)
        return {"ok": False, "reason": "send_failed",
                "message": "发送失败：%s。正文已保留，可使用「打开邮件客户端」或「复制内容」。" % e,
                "mailto": mailto_link(to_addr, subject, body)}

    with DB_LOCK, connect() as c:
        changed = mark_replied(c, iid, to_addr, subject, body, "smtp")
        c.commit()
    log("INFO", "一键回复已发送：询盘 #%s → %s" % (iid, to_addr))
    return {"ok": True, "message": "邮件已发送，询盘状态与待办已自动同步",
            "changed": changed, "message_id": msg["Message-ID"]}


def test_smtp(payload: dict) -> dict:
    cfg = load_config()
    s = dict(cfg.get("smtp", {}))
    for k in ("enabled", "host", "port", "user", "ssl"):
        if k in payload:
            s[k] = payload[k]
    user = (s.get("user") or "").strip() or smtp_from_user(cfg)
    pwd = get_password()
    if not user or not pwd:
        return {"ok": False, "message": "请先填写发件账号并保存客户端授权码"}
    host = (s.get("host") or "smtp.qiye.163.com").strip()
    port = int(s.get("port") or 465)
    try:
        ctx = ssl.create_default_context()
        if bool(s.get("ssl", True)):
            server = smtplib.SMTP_SSL(host, port, timeout=15, context=ctx)
        else:
            server = smtplib.SMTP(host, port, timeout=15)
        with server as srv:
            if not bool(s.get("ssl", True)):
                srv.ehlo()
                srv.starttls(context=ctx)
                srv.ehlo()
            srv.login(user, pwd)
        return {"ok": True, "message": "SMTP 连接与登录成功（未发送任何邮件）"}
    except Exception as e:
        return {"ok": False, "message": "SMTP 连接失败：%s" % e}


def mark_replied(c, inquiry_id: int, to_addr: str, subject: str,
                 body: str, via: str) -> dict:
    """发送成功或人工确认后统一回写：询盘状态、回复待办、已发送索引、客户时间线。"""
    now = now_str()
    row = c.execute("SELECT customer_id,status FROM inquiries WHERE id=?",
                    (inquiry_id,)).fetchone()
    if not row:
        return {"inquiry": 0, "todos": 0}
    status = "processing" if (row["status"] or "") == "new" else row["status"]
    c.execute("UPDATE inquiries SET replied=1,status=? WHERE id=?", (status, inquiry_id))
    cur = c.execute(
        "UPDATE todos SET status='done',completed_at=? WHERE inquiry_id=? "
        "AND status='open' AND kind='reply'", (now, inquiry_id))
    todo_n = cur.rowcount
    c.execute("INSERT INTO sent_mails(to_email,subject,norm_subject,sent_at,source) "
              "VALUES(?,?,?,?,?)", (to_addr, subject, norm_subject(subject), now, via))
    if row["customer_id"]:
        c.execute(
            "INSERT INTO activities(customer_id,ts,kind,ref_type,ref_id,title,summary,"
            "actor,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (row["customer_id"], now, "reply", "inquiries", inquiry_id,
             "已回复：%s" % subject, (body or "")[:220].replace("\n", " "),
             "compose:" + via, now))
    return {"inquiry": 1, "todos": todo_n}


def mark_replied_manual(payload: dict) -> dict:
    """mailto / 外部客户端发送完成后，由用户确认并回写状态（不伪造发送）。"""
    iid = int(payload.get("id") or payload.get("inquiry_id") or 0)
    with DB_LOCK, connect() as c:
        row = c.execute("SELECT from_email,subject FROM inquiries WHERE id=?", (iid,)).fetchone()
        if not row:
            return {"ok": False, "message": "邮件不存在"}
        changed = mark_replied(c, iid, row["from_email"] or (payload.get("to") or ""),
                               (payload.get("subject") or row["subject"] or ""),
                               payload.get("body") or "", "manual")
        c.commit()
    return {"ok": True, "message": "已标记为已回复，相关待办已同步完成", "changed": changed}


def global_search(c, kw: str, limit: int = 8) -> dict:
    """一次检索邮件 / 客户 / 待办 / 附件 / 项目，结果可直接打开。"""
    kw = (kw or "").strip()
    if not kw:
        return {"ok": True, "keyword": "", "groups": [], "total": 0}
    like = "%" + kw + "%"
    groups = []
    spec = [
        ("mail", "邮件", "SELECT id,subject AS title,from_email AS sub,received_at AS extra "
                          "FROM inquiries WHERE subject LIKE ? OR from_email LIKE ? OR company LIKE ? "
                          "OR body_text LIKE ? ORDER BY received_at DESC LIMIT ?",
         (like, like, like, like, limit)),
        ("customer", "客户", "SELECT id,company_name AS title,email AS sub,country AS extra "
                             "FROM customers WHERE (merged_into IS NULL OR merged_into=0) "
                             "AND (company_name LIKE ? OR email LIKE ? OR contact_person LIKE ?) "
                             "ORDER BY last_inquiry_at DESC LIMIT ?",
         (like, like, like, limit)),
        ("todo", "待办", "SELECT id,title,due_date AS sub,status AS extra FROM todos "
                         "WHERE title LIKE ? OR subject LIKE ? ORDER BY id DESC LIMIT ?",
         (like, like, limit)),
        ("attachment", "附件", "SELECT a.id,a.file_name AS title,a.inquiry_id AS sub,"
                               "'' AS extra FROM attachments a WHERE a.file_name LIKE ? "
                               "ORDER BY a.id DESC LIMIT ?", (like, limit)),
        ("project", "项目", "SELECT id,name AS title,code AS sub,'' AS extra FROM projects "
                            "WHERE name LIKE ? OR code LIKE ? ORDER BY id DESC LIMIT ?",
         (like, like, limit)),
    ]
    for kind, label, sql, args in spec:
        try:
            items = [dict(x) for x in c.execute(sql, args)]
        except Exception:
            items = []
        if items:
            groups.append({"kind": kind, "label": label, "items": items})
    return {"ok": True, "keyword": kw, "groups": groups,
            "total": sum(len(g["items"]) for g in groups)}
