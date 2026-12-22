# -*- coding: utf-8 -*-
"""待办引擎：邮件简述、回复检测、每日定时整理、客户重要级别建议、ICS 输出。

设计原则：全部本地规则计算，不调用任何外部大模型或云服务；
对外连接通过标准 .ics / CSV / REST / Webhook 完成。
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

from core import (DB_LOCK, IMPORTANCE, connect, decode_mime, html_to_text,
                  load_config, log, now_str, ts_to_str)

TODO_LOCK = threading.Lock()

PRIORITY_LABEL = {"urgent": "紧急", "high": "高", "normal": "普通", "low": "低"}
TODO_STATUS_LABEL = {"open": "待办", "done": "已完成", "ignored": "已忽略"}

# ---------------------------------------------------------------- 文本清洗 / 摘要

QUOTE_BLOCK = re.compile(
    r"(?im)^\s*(?:on\s+.{0,220}?wrote\s*:|"
    r"-{2,}\s*original message\s*-{2,}|"
    r"_{3,}|"
    r"发件人\s*[:：]\s*.{0,160}|"
    r"from\s*:\s*.{0,220}?\bsent\s*:)", re.S)

QUOTE_START = re.compile(
    r"(?im)^\s*(?:on\s+.{0,160}?\s+wrote\s*:|"
    r"-{2,}\s*original message\s*-{2,}|"
    r"_{3,}|"
    r"发件人\s*[:：]\s*.{0,120}|"
    r"from\s*:\s*.{0,160}\s*(?:sent|to)\s*:)")

SIGNATURE_START = re.compile(
    r"(?im)^\s*(?:--\s*|__\s*|best\s+regards\b|kind\s+regards\b|"
    r"regards\s*[,:]?\s*$|thanks\s*(?:and\s+regards)?\s*[,:]?\s*$|"
    r"此致|顺颂商祺|谢谢\s*[,，]?\s*$)")

ACTION_WORDS = re.compile(
    r"(?i)(please|could you|kindly|would you|we need|we want|we require|"
    r"request|send us|provide|quote|quotation|offer|confirm|advise|"
    r"请|麻烦|需要|希望|报价|提供|确认|回复|告知)")

INFO_WORDS = re.compile(
    r"(?i)(price|quotation|quote|rfq|inquiry|enquiry|qty|quantity|sqm|"
    r"specification|drawing|thickness|density|delivery|lead time|shipment|"
    r"payment|cif|fob|exw|moq|sample|certificate|project|tender|"
    r"询价|报价|采购|规格|图纸|数量|交期|付款|样品|认证|项目|招标)")

QTY_RE = re.compile(
    r"(?i)\b\d[\d,.]*\s*(?:sqm|sq\.?\s?m|m2|m²|square meters?|tons?|tonnes?|mt|"
    r"kg|pcs|pieces?|sets?|units?|containers?|meters?|mm|feet|ft)\b|"
    r"\d[\d,.]*\s*(?:平方米|平米|吨|公斤|件|套|台|米)")
MONEY_RE = re.compile(r"(?i)\b(?:USD|EUR|GBP|RMB|CNY|AED|SAR|\$|€|£|¥)\s?\d[\d,.]*")
TERMS_RE = re.compile(r"(?i)\b(FOB|CIF|CFR|EXW|DDP|DDU|FCA|L/C|T/T|MOQ|OEM)\b")
DELIVERY_RE = re.compile(r"(?i)(delivery|lead\s*time|shipment|ship\s+within|"
                         r"deliver|交期|交货|发货|船期)")
PRODUCT_HINT = re.compile(
    r"(?i)(panel|steel|roof|cladding|sheet|coil|ppgi|ppgl|rockwool|eps|pir|"
    r"\bpu\b|cold|prefab|warehouse|galvanized|sandwich|structure|purlin|"
    r"夹芯|彩钢|钢结构|屋面|墙面|冷库|镀锌|檩条)")


def clean_body(text: str) -> str:
    if not text:
        return ""
    if "<html" in text[:2000].lower() or "<div" in text[:2000].lower():
        text = html_to_text(text)
    # 引用块起点可能跨行（"On ... <addr>\nwrote:"），先整段截断
    m = QUOTE_BLOCK.search(text[:6000])
    if m:
        text = text[:m.start()]
    lines = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if QUOTE_START.match(line):
            break
        if line.lstrip().startswith(">"):
            continue
        lines.append(line)
    text = "\n".join(lines)
    # 签名之后的内容截断（仅在靠近文末时）
    tail = "\n".join(text.split("\n")[-40:])
    m = SIGNATURE_START.search(tail)
    if m:
        text = text[:len(text) - len(tail) + m.start()]
    text = re.sub(r"(?i)\bhttps?://\S{20,}", " ", text)
    text = re.sub(r"(?i)\[cid:[^\]]+\]", " ", text)
    text = re.sub(r"(?im)^\s*(confidentiality|disclaimer|this e-?mail).{0,200}$", " ", text)
    text = re.sub(r"[ \t\xa0]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def split_sentences(text: str) -> list[str]:
    text = clean_body(text)
    parts = re.split(r"(?<=[。！？!?；;])\s*|\n+", text)
    out = []
    for p in parts:
        p = re.sub(r"\s+", " ", (p or "").strip(" -—_|."))
        if not (6 <= len(p) <= 320):
            continue
        if len(re.findall(r"[\u4e00-\u9fffA-Za-z]", p)) < 4:
            continue
        if re.fullmatch(r"[\W\d_]+", p):
            continue
        out.append(p)
    return out[:60]


def make_points(subject: str, body: str, products: str, att_count: int) -> list[str]:
    text = clean_body(body)
    points = []
    if products:
        pl = list(dict.fromkeys(
            [p.strip() for p in re.split(r"[,，;；]", products) if p.strip()]))
        real = [p for p in pl if PRODUCT_HINT.search(p)]
        other = [p for p in pl if not PRODUCT_HINT.search(p)]
        if real:
            points.append("产品 / 规格：" + "、".join(real[:7]))
        if other:
            points.append("命中关键词：" + "、".join(other[:6]))
    qty = QTY_RE.findall(text)
    if qty:
        vals = [q if isinstance(q, str) else "".join(q) for q in qty]
        points.append("数量 / 规格：" + "、".join(list(dict.fromkeys(vals))[:6]))
    money = MONEY_RE.findall(text)
    if money:
        points.append("涉及金额：" + "、".join(list(dict.fromkeys(money))[:4]))
    terms = TERMS_RE.findall(text)
    if terms:
        points.append("贸易 / 付款条款：" + "、".join(
            list(dict.fromkeys([t.upper() for t in terms]))[:6]))
    dm = DELIVERY_RE.search(text)
    if dm:
        segs = [s.strip() for s in re.split(r"[.!?;。！？；\n]", text)
                if DELIVERY_RE.search(s)]
        seg = min(segs, key=len) if segs else text[max(0, dm.start() - 30):dm.start() + 90]
        points.append("交期相关：" + re.sub(r"\s+", " ", seg).strip()[:80])
    if att_count:
        points.append("附件 %d 个（建议查看图纸 / 规格 / 清单）" % att_count)
    if re.search(r"(?i)(please\s+(?:quote|send|provide|confirm)|请报价|请提供|请确认)", text):
        points.append("客户明确要求：提供报价或资料")
    return points[:7]


def summarize(subject: str, body: str, products: str = "",
              att_count: int = 0) -> dict:
    """返回 {'summary': 一两句简述, 'points': [要点...]}。"""
    sentences = split_sentences(body)
    scored = []
    for idx, s in enumerate(sentences):
        low = s.lower()
        score = 0
        score += 3 * len(ACTION_WORDS.findall(low))
        score += 2 * len(INFO_WORDS.findall(low))
        if QTY_RE.search(s) or MONEY_RE.search(s):
            score += 3
        if DELIVERY_RE.search(s):
            score += 2
        if re.search(r"(?i)(dear|hello|hi\b|您好|你好|thank you|thanks|谢谢)", low):
            score -= 4
        if re.search(r"(?i)(attached|enclosed|attachment|附件)", low):
            score += 1
        score -= min(idx, 10) * 0.12          # 靠前的句子略优先
        score -= max(0, len(s) - 160) * 0.01  # 超长句降权
        scored.append((score, idx, s))
    scored.sort(key=lambda x: (-x[0], x[1]))
    picked = sorted([x for x in scored if x[0] > 0][:3], key=lambda x: x[1])
    buf, summary = 0, []
    for _, _, s in picked:
        if buf + len(s) > 230:
            continue
        summary.append(s)
        buf += len(s)
    text = " ".join(summary).strip()
    if not text:
        tail = ("；涉及 " + products) if products else ""
        text = "客户来信《%s》%s。正文为简短确认或无有效正文，请结合附件与原文判断是否需要回复。" % (
            subject or "（无主题）", tail)
    points = make_points(subject, body, products, att_count)
    if not points and products:
        points.append("产品关键词：" + products[:80])
    return {"summary": text[:300], "points": points}


def norm_subject(subject: str) -> str:
    s = decode_mime(subject or "").lower()
    for _ in range(4):
        s2 = re.sub(r"^\s*(?:re|fw|fwd|答复|回复|转发)\s*(?:\[\d+\])?\s*[:：]\s*", "", s)
        if s2 == s:
            break
        s = s2
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", s)[:100]


# ---------------------------------------------------------------- 已发送邮件（回复检测）

def sync_sent_local(cfg: dict | None = None) -> int:
    """从邮箱大师缓存的「已发送」文件夹重建已发送索引，用于判断是否已回复。"""
    cfg = cfg or load_config()
    lc = cfg.get("local", {})
    db = Path(lc.get("data_dir", "")) / "mail.db"
    if not db.exists():
        return 0
    rows = []
    try:
        mdb = sqlite3.connect("file:%s?mode=ro" % db.as_posix(), uri=True)
        try:
            for tos, subj, recv, orig in mdb.execute(
                    "SELECT Tos,Subject,ReceivedDate,OrigDate FROM MailMeta "
                    "WHERE Mailbox=3 AND COALESCE(Deleted,0)=0"):
                from core import parse_people
                people = parse_people(tos or "")
                addrs = [a.lower() for _, a in people if a]
                if not addrs:
                    continue
                rows.append((addrs[0], decode_mime(subj or ""),
                             norm_subject(subj or ""), ts_to_str(recv or orig), "local"))
        finally:
            mdb.close()
    except Exception as e:
        log("WARN", "读取本地已发送邮件失败：%s" % e)
        return 0
    with DB_LOCK, connect() as c:
        c.execute("DELETE FROM sent_mails WHERE source='local'")
        c.executemany("INSERT INTO sent_mails(to_email,subject,norm_subject,sent_at,source) "
                      "VALUES(?,?,?,?,?)", rows)
    return len(rows)


def sync_sent_imap(cfg: dict | None = None) -> int:
    """IMAP 通道：只读抓取已发送文件夹的信头，建立回复索引。"""
    import imaplib
    from sources import _imap_id
    from core import get_password, parse_people
    cfg = cfg or load_config()
    ic = cfg.get("imap", {})
    if not ic.get("enabled") or not get_password():
        return 0
    folder = ic.get("sent_folder") or "Sent"
    conn = None
    rows = []
    try:
        conn = imaplib.IMAP4_SSL(ic.get("host", ""), int(ic.get("port", 993)), timeout=30)
        _imap_id(conn)
        conn.login(ic.get("user", ""), get_password())
        typ, _ = conn.select(folder, readonly=True)
        if typ != "OK":
            raise RuntimeError("无法打开已发送文件夹 %s" % folder)
        since = (datetime.now() - timedelta(days=int(ic.get("days_back", 365)))).strftime("%d-%b-%Y")
        typ, data = conn.uid("SEARCH", None, "SINCE", since)
        uids = [u.decode() for u in (data[0].split() if data and data[0] else [])][-600:]
        for uid in uids:
            typ, d = conn.uid("FETCH", uid, "(BODY.PEEK[HEADER.FIELDS (TO SUBJECT DATE)])")
            raw = b""
            for item in (d or []):
                if isinstance(item, tuple) and isinstance(item[1], bytes):
                    raw += item[1]
            if not raw:
                continue
            import email
            from email import policy
            msg = email.message_from_bytes(raw, policy=policy.default)
            people = parse_people(decode_mime(str(msg.get("To", ""))))
            addrs = [a.lower() for _, a in people if a]
            if not addrs:
                continue
            subj = decode_mime(str(msg.get("Subject", "")))
            rows.append((addrs[0], subj, norm_subject(subj),
                         _header_date(msg), "imap"))
        conn.close()
        conn.logout()
    except Exception as e:
        log("INFO", "IMAP 已发送文件夹未同步（不影响主功能）：%s" % e)
        try:
            if conn:
                conn.logout()
        except Exception:
            pass
        return 0
    with DB_LOCK, connect() as c:
        c.execute("DELETE FROM sent_mails WHERE source='imap'")
        c.executemany("INSERT INTO sent_mails(to_email,subject,norm_subject,sent_at,source) "
                      "VALUES(?,?,?,?,?)", rows)
    return len(rows)


def _header_date(msg) -> str:
    from sources import _date_to_str
    try:
        return _date_to_str(msg)
    except Exception:
        return now_str()


def has_reply(c: sqlite3.Connection, row, mode: str) -> bool:
    if not mode or mode == "off":
        return False
    addr = (row["from_email"] or "").strip().lower()
    if not addr:
        return False
    received = row["received_at"] or ""
    if mode == "strict":
        ns = norm_subject(row["subject"])
        if not ns:
            return False
        return bool(c.execute(
            "SELECT 1 FROM sent_mails WHERE to_email=? AND norm_subject=? "
            "AND sent_at>=? LIMIT 1", (addr, ns, received)).fetchone())
    # 宽松：同收件人有过回信，或之后发过同主题邮件（回信常抄送给其他地址）
    if c.execute("SELECT 1 FROM sent_mails WHERE to_email=? AND sent_at>=? LIMIT 1",
                 (addr, received)).fetchone():
        return True
    ns = norm_subject(row["subject"])
    if len(ns) >= 12:
        return bool(c.execute(
            "SELECT 1 FROM sent_mails WHERE norm_subject=? AND sent_at>=? LIMIT 1",
            (ns, received)).fetchone())
    return False


# ---------------------------------------------------------------- 客户重要级别

def suggest_importance(c: sqlite3.Connection, cid: int) -> str:
    """单客户绝对评分（不依赖排名）；批量刷新会用 refresh_suggestions 的相对排名。"""
    def one(sql, args=()):
        r = c.execute(sql, args).fetchone()
        return r[0] if r and r[0] is not None else 0
    n = one("SELECT COUNT(*) FROM inquiries WHERE customer_id=? AND is_inquiry=1", (cid,))
    d90 = (datetime.now() - timedelta(days=90)).strftime("%Y-%m-%d")
    n90 = one("SELECT COUNT(*) FROM inquiries WHERE customer_id=? "
              "AND is_inquiry=1 AND received_at>=?", (cid, d90))
    att = one("SELECT COUNT(*) FROM attachments a JOIN inquiries i ON i.id=a.inquiry_id "
              "WHERE i.customer_id=?", (cid,))
    amount = one("SELECT COALESCE(SUM(amount),0) FROM finance WHERE customer_id=?", (cid,))
    contracts = one("SELECT COUNT(*) FROM contracts WHERE customer_id=?", (cid,))
    score = n + 2 * n90 + 0.25 * att + float(amount or 0) / 50000 + 10 * contracts
    if contracts or float(amount or 0) >= 100000 or score >= 30:
        return "A"
    if score >= 8:
        return "B"
    return "C"


def refresh_suggestions(apply_auto: bool = False) -> dict:
    """结合绝对条件与客户活跃度排名，给出 A / B / C 建议。"""
    d90 = (datetime.now() - timedelta(days=90)).strftime("%Y-%m-%d")
    with DB_LOCK, connect() as c:
        rows = c.execute(
            "SELECT cu.id,cu.importance_set_at,"
            "(SELECT COUNT(*) FROM inquiries i WHERE i.customer_id=cu.id AND i.is_inquiry=1),"
            "(SELECT COUNT(*) FROM inquiries i WHERE i.customer_id=cu.id "
            " AND i.received_at>=?),"
            "(SELECT COUNT(*) FROM attachments a JOIN inquiries i ON i.id=a.inquiry_id "
            " WHERE i.customer_id=cu.id),"
            "(SELECT COALESCE(SUM(amount),0) FROM finance f WHERE f.customer_id=cu.id),"
            "(SELECT COUNT(*) FROM contracts ct WHERE ct.customer_id=cu.id) "
            "FROM customers cu WHERE cu.merged_into IS NULL OR cu.merged_into=0", (d90,)).fetchall()
        scored = []
        for cid, set_at, n, n90, att, amount, contracts in rows:
            score = (n or 0) + 2 * (n90 or 0) + 0.25 * (att or 0) + \
                    float(amount or 0) / 50000 + 10 * (contracts or 0)
            scored.append((cid, score, bool(contracts) or float(amount or 0) >= 100000,
                           bool(set_at)))
        scored.sort(key=lambda x: -x[1])
        total = len(scored)
        a_line = max(1, round(total * 0.15))
        b_line = max(a_line + 1, round(total * 0.55))
        for idx, (cid, score, forced, manual) in enumerate(scored):
            if forced or idx < a_line or score >= 30:
                level = "A"
            elif idx < b_line or score >= 8:
                level = "B"
            else:
                level = "C"
            if apply_auto and not manual:
                c.execute("UPDATE customers SET importance_suggested=?,importance=? "
                          "WHERE id=?", (level, level, cid))
            else:
                c.execute("UPDATE customers SET importance_suggested=? WHERE id=?",
                          (level, cid))
    return {"ok": True, "count": total,
            "message": "已为 %d 个客户重新计算重要级别建议%s" %
                       (total, "并应用到未手动标记的客户" if apply_auto else "")}


# ---------------------------------------------------------------- 每日整理

def find_reply_candidates(c: sqlite3.Connection, cfg: dict) -> list[dict]:
    t = cfg.get("todo", {})
    days = max(1, int(t.get("lookback_days", 30)))
    cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    include_all = bool(t.get("include_all_mail", False))
    cond = ("(i.is_inquiry=1 OR i.status IN ('new','processing'))"
            if include_all else "i.is_inquiry=1")
    rows = c.execute(
        "SELECT i.id,i.subject,i.from_name,i.from_email,i.received_at,i.body_text,"
        "i.products,i.company,i.country,i.score,i.status,i.customer_id,"
        "COALESCE(i.replied,0) AS replied,c.company_name AS customer,"
        "COALESCE(c.importance,'B') AS importance,"
        "(SELECT COUNT(*) FROM attachments a WHERE a.inquiry_id=i.id) AS att_count "
        "FROM inquiries i LEFT JOIN customers c ON c.id=i.customer_id "
        "WHERE " + cond + " AND i.status IN ('new','processing') "
        "AND COALESCE(i.replied,0)=0 AND i.received_at>=? "
        "AND COALESCE(c.entity_type,'unknown')<>'logistics' "
        "AND COALESCE(c.merged_into,0)=0 "
        "AND NOT EXISTS (SELECT 1 FROM todos t WHERE t.inquiry_id=i.id "
        "AND t.status IN ('open','done','ignored')) "
        "ORDER BY i.received_at DESC LIMIT 600", (cutoff,)).fetchall()
    mode = t.get("reply_detection", "loose")
    out = []
    for r in rows:
        d = dict(r)
        if has_reply(c, d, mode):
            c.execute("UPDATE inquiries SET replied=1 WHERE id=?", (d["id"],))
            continue
        out.append(d)
    return out


def _priority(item: dict) -> str:
    score = item.get("score") or 0
    imp = item.get("importance")
    att = item.get("att_count") or 0
    recent = (item.get("received_at") or "")[:10] >= \
        (datetime.now() - timedelta(days=3)).strftime("%Y-%m-%d")
    if imp == "A" and (recent or att >= 8 or score >= 13):
        return "urgent"
    if imp == "A" or score >= 9 or att >= 5:
        return "high"
    if imp == "C" and score < 6:
        return "low"
    return "normal"


def _sort_key(item: dict):
    imp = {"A": 100, "B": 50, "C": 10}.get(item.get("importance"), 30)
    pri = {"urgent": 30, "high": 20, "normal": 10, "low": 0}.get(_priority(item), 10)
    return (-(imp + pri + (item.get("score") or 0) + (item.get("att_count") or 0)),
            item.get("received_at") or "")


def group_threads(items: list[dict], done_threads: set | None = None) -> list[dict]:
    """同一客户 + 同一主题（去 Re:/Fwd:）的往来邮件合并成一条待办。"""
    done_threads = done_threads or set()
    groups: dict[str, list[dict]] = {}
    for it in items:
        ns = norm_subject(it.get("subject") or "") or \
            re.sub(r"\W+", "", (it.get("subject") or "").lower())[:80]
        key = "%s|%s" % (it.get("customer_id") or
                         (it.get("from_email") or "").lower(), ns[:100])
        groups.setdefault(key, []).append(it)
    out = []
    for key, lst in groups.items():
        if key in done_threads:
            continue
        lst.sort(key=lambda x: x.get("received_at") or "", reverse=True)
        newest = dict(lst[0])
        best = max(lst, key=lambda x: (len(split_sentences(x.get("body_text") or "")),
                                       x.get("score") or 0))
        newest["body_text"] = best.get("body_text", "")
        newest["products"] = best.get("products") or newest.get("products", "")
        newest["thread_key"] = key
        newest["thread_count"] = len(lst)
        newest["thread_ids"] = [x["id"] for x in lst]
        newest["att_count"] = sum(x.get("att_count") or 0 for x in lst)
        out.append(newest)
    return out


def _digest_text(day: str, items: list[dict], generated: int,
                 total: int, cfg: dict, mail_total: int = 0) -> str:
    base = cfg.get("network", {}) or {}
    host = base.get("lan_url") or "http://127.0.0.1:%s/" % base.get("port", 8765)
    a = sum(1 for x in items if x.get("importance") == "A")
    lines = [
        "# 每日邮件待办简报 · %s" % day,
        "",
        "近 %s 天内尚未回复的客户邮件 %d 封，按「客户 + 主题」合并为 %d 条；本次生成 %d 条待办，其中来自 A 类重点客户 %d 条。" %
        (cfg.get("todo", {}).get("lookback_days", 30),
         mail_total or total, total, generated, a),
        "已自动排除在「已发送」里能找到回信的邮件；同一主题的往来邮件只生成一条待办。"
        "",
    ]
    for i, it in enumerate(items, 1):
        brief = summarize(it["subject"], it["body_text"], it.get("products", ""),
                          it.get("att_count", 0))
        lines += [
            "## %d. [%s] %s" % (
                i, IMPORTANCE.get(it.get("importance"), "B 常规客户"),
                "回复 %s：%s" % (it.get("customer") or it.get("company") or
                               it.get("from_name") or it.get("from_email"), it["subject"])),
            "发件人：%s <%s>　收件时间：%s　重要级别：%s　优先级：%s" % (
                it.get("from_name") or "—", it.get("from_email") or "—",
                it.get("received_at") or "—",
                IMPORTANCE.get(it.get("importance"), "B 常规客户"),
                PRIORITY_LABEL.get(_priority(it), "普通")),
            "简述：%s" % brief["summary"],
        ]
        if brief["points"]:
            lines.append("要点：" + "；".join(brief["points"]))
        if it.get("thread_count", 1) > 1:
            lines.append("同一主题另有 %d 封往来邮件（询盘 #%s），已合并为一条待办" %
                         (it["thread_count"] - 1,
                          "、#".join(str(x) for x in it.get("thread_ids", [])[1:])))
        lines += ["原文：%s（询盘 #%s，可在本系统「询盘收件箱」搜索）" %
                  (host, it["id"]), ""]
    if not items:
        lines.append("今天没有需要回复的客户邮件，保持跟进节奏即可。")
    return "\n".join(lines)


def push_webhook(url: str, content: str, day: str, stats: dict,
                 timeout: int = 12) -> tuple[bool, str]:
    """推送简报。返回 (是否成功, 详情)。

    注意：企业微信 / 钉钉这类机器人**即使 token 无效也返回 HTTP 200**，
    失败信息藏在响应体的 errcode / code 里。只看 HTTP 状态会把失败当成功，
    所以这里必须解析返回体，并把原始片段回传给调用方便于排查。
    """
    if not url:
        return False, "未配置 Webhook 地址（到「系统设置 → 每日整理」里填写）"
    if not url.startswith(("http://", "https://")):
        return False, "Webhook 地址必须以 http:// 或 https:// 开头"
    try:
        if "qyapi.weixin.qq.com" in url or "oapi.dingtalk.com" in url:
            payload = {"msgtype": "text", "text": {"content": content[:1900]}}
        else:
            payload = {"title": "InquiryCRM 每日邮件待办简报 %s" % day,
                       "content": content, "day": day, "stats": stats}
        req = urllib.request.Request(
            url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST")
        with __import__("netfix").urlopen(req, timeout=timeout) as r:
            code = r.status
            body = r.read(1200).decode("utf-8", "replace")
        if code >= 400:
            return False, "HTTP %d：%s" % (code, body[:180] or "无返回内容")
        try:
            j = json.loads(body)
        except Exception:
            return True, (body[:180] or "已推送（返回非 JSON，按成功处理）")
        if isinstance(j, dict):
            for k in ("errcode", "code", "status", "StatusCode"):
                if k in j:
                    try:
                        v = int(j.get(k))
                    except Exception:
                        continue
                    if v != 0:
                        reason = (j.get("errmsg") or j.get("message") or
                                  j.get("msg") or body[:160])
                        return False, "机器人返回错误 %s=%s：%s" % (k, v, str(reason)[:180])
            if j.get("ok") is False:
                return False, str(j.get("message") or j.get("msg") or body[:160])
            if j.get("success") is False:
                return False, str(j.get("message") or j.get("msg") or body[:160])
        return True, body[:180]
    except urllib.error.HTTPError as e:
        try:
            detail = e.read(300).decode("utf-8", "replace")
        except Exception:
            detail = ""
        return False, "HTTP %s：%s" % (e.code, detail[:180] or e.reason)
    except Exception as e:
        return False, "%s（检查地址是否可访问、是否需要代理）" % str(e)[:180]


def build_daily(force: bool = False, day: str | None = None,
                sync_sources: bool = True) -> dict:
    without_lock = TODO_LOCK.acquire(blocking=False)
    if not without_lock:
        return {"ok": False, "message": "已有整理任务在运行"}
    try:
        day = day or datetime.now().strftime("%Y-%m-%d")
        cfg = load_config()
        t = cfg.get("todo", {})
        if not force and not t.get("enabled", True):
            return {"ok": False, "message": "每日整理未启用"}
        if sync_sources:
            try:
                n1 = sync_sent_local(cfg)
                n2 = sync_sent_imap(cfg) if cfg.get("imap", {}).get("enabled") else 0
                log("INFO", "已发送邮件索引刷新：本地 %d 封、IMAP %d 封" % (n1, n2))
            except Exception as e:
                log("WARN", "已发送邮件索引刷新失败：%s" % e)
        refresh_suggestions(apply_auto=True)
        try:                                   # v5.0：逾期应收自动建催款待办
            import receivable
            with DB_LOCK, connect() as c:
                receivable.make_dunning_todos(c)
        except Exception as e:
            log("WARN", "催款待办生成失败：%s" % e)
        with DB_LOCK, connect() as c:
            existing = c.execute("SELECT id,content FROM digests WHERE day=?",
                                 (day,)).fetchone()
            if existing and not force:
                return {"ok": True, "skipped": True, "day": day,
                        "message": "今日简报已生成，无需重复整理",
                        "todo_count": c.execute(
                            "SELECT COUNT(*) FROM todos WHERE batch_date=?",
                            (day,)).fetchone()[0]}
            candidates = find_reply_candidates(c, cfg)
            done_threads = {r[0] for r in c.execute(
                "SELECT thread_key FROM todos WHERE thread_key<>'' "
                "AND status IN ('open','done','ignored')")}
            grouped = group_threads(candidates, done_threads)
            grouped.sort(key=_sort_key)
            limit = max(1, min(200, int(t.get("max_items", 40))))
            picked = grouped[:limit]
            created = 0
            for it in picked:
                brief = summarize(it["subject"], it["body_text"],
                                  it.get("products", ""), it.get("att_count", 0))
                who = it.get("customer") or it.get("company") or \
                      it.get("from_name") or it.get("from_email") or "客户"
                title = "回复 %s：%s" % (who, it["subject"])
                extra = ""
                if it.get("thread_count", 1) > 1:
                    extra = "\n同主题往来邮件：%d 封（%s），已合并为一条待办" % (
                        it["thread_count"],
                        "、".join("#%s" % x for x in it.get("thread_ids", [])))
                detail = ("收件时间：%s\n发件人：%s <%s>\n客户：%s / %s / %s\n"
                          "简述：%s\n要点：%s\n附件：%d 个\n原文：系统内询盘 #%s%s" % (
                              it.get("received_at", ""), it.get("from_name", ""),
                              it.get("from_email", ""), who,
                              it.get("country", ""),
                              IMPORTANCE.get(it.get("importance"), "B 常规客户"),
                              brief["summary"], "；".join(brief["points"]),
                              it.get("att_count", 0), it["id"], extra))
                c.execute(
                    "INSERT INTO todos(title,kind,priority,status,due_date,summary,"
                    "detail,points,inquiry_id,customer_id,from_email,subject,att_count,"
                    "importance,auto,batch_date,thread_key,created_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (title, "reply", _priority(it), "open", day, brief["summary"],
                     detail, json.dumps(brief["points"], ensure_ascii=False),
                     it["id"], it.get("customer_id"), it.get("from_email", ""),
                     it["subject"], it.get("att_count", 0), it.get("importance", "B"),
                     1, day, it.get("thread_key", ""), now_str()))
                created += 1
            if existing and created == 0:
                # 重复点「立即整理」时保留原简报，避免把内容覆盖成空
                msg = "已重新扫描：需回复邮件 %d 封均已生成待办，无新增任务" % len(candidates)
                log("INFO", msg)
                return {"ok": True, "day": day, "need_reply": len(candidates),
                        "threads": len(grouped), "created": 0, "skipped": True,
                        "message": msg}
            fresh = _digest_text(day, picked, created, len(grouped), cfg,
                                 len(candidates))
            if existing:
                cut = fresh.find("## 1.")
                content = (existing["content"].rstrip() +
                           "\n\n---\n\n补充整理 %s：新增 %d 条待办\n\n%s" %
                           (now_str(), created,
                            fresh[cut:] if cut >= 0 else fresh))
            else:
                content = fresh
            stats = {"need_reply": len(candidates), "threads": len(grouped),
                     "created": created,
                     "key_customers": sum(1 for x in picked if x.get("importance") == "A")}
            todo_total = c.execute(
                "SELECT COUNT(*) FROM todos WHERE batch_date=? AND auto=1",
                (day,)).fetchone()[0]
            if existing:
                c.execute("UPDATE digests SET generated_at=?,mail_count=?,todo_count=?,"
                          "content=?,pushed=0 WHERE id=?",
                          (now_str(), len(candidates), todo_total, content,
                           existing["id"]))
            else:
                c.execute("INSERT INTO digests(day,generated_at,mail_count,todo_count,"
                          "content,pushed) VALUES(?,?,?,?,?,0)",
                          (day, now_str(), len(candidates), todo_total, content))
        webhook = (t.get("webhook") or "").strip()
        pushed, note = (False, "")
        if webhook:
            pushed, note = push_webhook(webhook, content, day, stats)
            with DB_LOCK, connect() as c:
                c.execute("UPDATE digests SET pushed=? WHERE day=?",
                          (1 if pushed else 0, day))
            log("INFO" if pushed else "WARN",
                "每日简报推送 %s：%s" % ("成功" if pushed else "失败", note[:120]))
        msg = "已整理 %s 的邮件：需回复 %d 封，按主题合并为 %d 条，生成 %d 条待办" % (
            day, len(candidates), len(grouped), created)
        log("INFO", msg)
        return {"ok": True, "day": day, "need_reply": len(candidates),
                "threads": len(grouped), "created": created, "pushed": pushed, "push_note": note,
                "message": msg}
    finally:
        TODO_LOCK.release()


def daily_scheduler(stop_event: threading.Event) -> None:
    """每分钟检查一次，到点且当天尚未生成时自动整理；启动时可补跑当天。"""
    last_checked_day = ""
    first = True
    while not stop_event.is_set():
        try:
            cfg = load_config()
            t = cfg.get("todo", {})
            now = datetime.now()
            day = now.strftime("%Y-%m-%d")
            if t.get("enabled", True):
                if first and not t.get("catch_up_on_start", True):
                    last_checked_day = day   # 启动时不补跑当天
                elif (now.strftime("%H:%M") >= str(t.get("daily_time", "08:30"))
                      and day != last_checked_day):
                    last_checked_day = day
                    with DB_LOCK, connect() as c:
                        done = c.execute("SELECT 1 FROM digests WHERE day=?",
                                         (day,)).fetchone()
                    if not done:
                        build_daily(day=day)
            first = False
        except Exception as e:
            log("ERROR", "每日整理调度出错：%s" % e)
        stop_event.wait(60)


def get_digest(day: str | None = None) -> dict:
    day = day or datetime.now().strftime("%Y-%m-%d")
    with DB_LOCK, connect() as c:
        row = c.execute("SELECT * FROM digests WHERE day=?", (day,)).fetchone()
        if not row:
            prev = c.execute("SELECT * FROM digests ORDER BY day DESC LIMIT 1").fetchone()
            return {"ok": True, "day": day, "exists": False,
                    "content": "", "last_day": prev["day"] if prev else ""}
        d = dict(row)
    d["ok"] = True
    d["exists"] = True
    return d


# ---------------------------------------------------------------- ICS 输出

def _ics_escape(s: str) -> str:
    return (str(s or "").replace("\\", "\\\\").replace(";", "\\;")
            .replace(",", "\\,").replace("\r\n", "\\n")
            .replace("\n", "\\n").replace("\r", "\\n"))


def _fold(line: str) -> str:
    out, cur, size = [], "", 0
    for ch in line:
        n = len(ch.encode("utf-8"))
        if size + n > 72:
            out.append(cur)
            cur, size = " ", 1
        cur += ch
        size += n
    out.append(cur)
    return "\r\n".join(out)


def build_ics(rows: list[dict], kind: str = "todo", base_url: str = "") -> str:
    stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0",
             "PRODID:-//InquiryCRM//Daily Reply Tasks//ZH",
             "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
             "X-WR-CALNAME:InquiryCRM 客户邮件待办"]
    pri_map = {"urgent": 1, "high": 3, "normal": 5, "low": 8}
    for r in rows:
        day = (r.get("due_date") or datetime.now().strftime("%Y-%m-%d")).replace("-", "")
        uid = "inquirycrm-todo-%s@inquirycrm.local" % r.get("id", "0")
        desc = (r.get("detail") or r.get("summary") or "")
        if base_url:
            desc += "\n打开系统：" + base_url
        if kind == "event":
            lines += ["BEGIN:VEVENT", "UID:" + uid,
                      "DTSTAMP:" + stamp, "DTSTART;VALUE=DATE:" + day,
                      "DTEND;VALUE=DATE:" + day,
                      "SUMMARY:" + _ics_escape(r.get("title", "")),
                      "DESCRIPTION:" + _ics_escape(desc),
                      "CATEGORIES:" + _ics_escape("客户邮件,待回复"),
                      "TRANSP:TRANSPARENT", "END:VEVENT"]
        else:
            lines += ["BEGIN:VTODO", "UID:" + uid, "DTSTAMP:" + stamp,
                      "DTSTART;VALUE=DATE:" + day, "DUE;VALUE=DATE:" + day,
                      "SUMMARY:" + _ics_escape(r.get("title", "")),
                      "DESCRIPTION:" + _ics_escape(desc),
                      "PRIORITY:%d" % pri_map.get(r.get("priority"), 5),
                      "CATEGORIES:" + _ics_escape(
                          "客户邮件," + IMPORTANCE.get(r.get("importance"), "B 常规客户")),
                      "STATUS:" + ("COMPLETED" if r.get("status") == "done"
                                   else "NEEDS-ACTION"),
                      "END:VTODO"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(x) if not x.startswith(("BEGIN:", "END:")) else x
                       for x in lines) + "\r\n"


def short_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
