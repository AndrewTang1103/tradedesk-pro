# -*- coding: utf-8 -*-
"""邮件来源通道：IMAP 实时同步 + 网易邮箱大师本地缓存回溯。

两个通道产出的邮件都会被规范化成同一个 dict，再交给 core.save_mail() 统一入库。
"""
from __future__ import annotations

import email
import imaplib
import json
import re
import sqlite3
import threading
import time
import zlib
from datetime import datetime, timedelta
from email import policy
from email.utils import parsedate_to_datetime
from pathlib import Path

from core import (ATT_DIR, DB_LOCK, DEFAULT_CONFIG, connect, decode_mime,
                  domain_of, get_password, get_state, has_password, html_to_text,
                  load_config, log, now_str, parse_people, safe_name, save_mail,
                  set_state, ts_to_str)

SYNC_LOCK = threading.Lock()
_STATUS = {
    "running": False,
    "kind": "",
    "started_at": "",
    "last_run": "",
    "last_result": "",
    "progress": "",
    "imap": {"processed": 0, "new": 0, "inquiries": 0, "error": ""},
    "local": {"processed": 0, "new": 0, "inquiries": 0, "error": ""},
}


def get_status() -> dict:
    return json.loads(json.dumps(_STATUS))


# ---------------------------------------------------------------- 邮件解析

def _decode_bytes(payload: bytes, charset: str = "") -> str:
    for enc in [charset, "utf-8", "gb18030", "big5", "latin-1"]:
        if not enc:
            continue
        try:
            return payload.decode(enc, errors="strict")
        except Exception:
            continue
    return payload.decode("utf-8", errors="replace")


def _date_to_str(msg) -> str:
    try:
        dt = parsedate_to_datetime(str(msg.get("Date", "")))
        if dt is not None:
            if dt.tzinfo is not None:
                dt = dt.astimezone()
            return dt.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        pass
    return now_str()


def parse_raw(raw: bytes, uid: str, source: str, folder: str,
              skip_inline: bool = True) -> dict:
    msg = email.message_from_bytes(raw, policy=policy.default)
    subject = decode_mime(str(msg.get("Subject", ""))) or "(无主题)"
    from_hdr = decode_mime(str(msg.get("From", "")))
    people = parse_people(from_hdr)
    from_name, from_email = people[0] if people else ("", "")
    to_hdr = decode_mime(str(msg.get("To", "")))
    to_list = ["%s <%s>" % (n, a) if n else a for n, a in parse_people(to_hdr)]
    mid = str(msg.get("Message-ID", "")).strip() or ("%s:%s" % (source, uid))
    mid = "%s:%s" % (source, mid.strip("<>"))

    text, html_body, attachments = "", "", []
    if msg.is_multipart():
        for part in msg.walk():
            if part.is_multipart():
                continue
            ctype = part.get_content_type()
            disp = str(part.get_content_disposition() or "")
            fname = part.get_filename()
            payload = part.get_payload(decode=True) or b""
            if fname:
                if (skip_inline and disp == "inline" and ctype.startswith("image/")
                        and len(payload) < 40000):
                    continue
                attachments.append({
                    "name": decode_mime(str(fname)),
                    "data": payload,
                    "content_type": ctype,
                    "size": len(payload),
                })
            elif disp != "attachment":
                decoded = _decode_bytes(payload, part.get_content_charset() or "")
                if ctype == "text/plain" and len(decoded) > len(text):
                    text = decoded
                elif ctype == "text/html" and len(decoded) > len(html_body):
                    html_body = decoded
    else:
        payload = msg.get_payload(decode=True) or b""
        decoded = _decode_bytes(payload, msg.get_content_charset() or "")
        if msg.get_content_type() == "text/html":
            html_body = decoded
        else:
            text = decoded
    if not text and html_body:
        text = html_to_text(html_body)

    return {
        "message_id": mid,
        "source": source,
        "folder": folder,
        "folder_name": folder,
        "from_name": from_name,
        "from_email": from_email,
        "to": ", ".join(to_list[:6]),
        "subject": subject,
        "received_at": _date_to_str(msg),
        "body_text": text,
        "body_html": html_body,
        "attachments": attachments,
        "raw": raw,
    }


# ---------------------------------------------------------------- IMAP 通道

def _imap_id(conn) -> None:
    """网易/QQ 系邮箱要求客户端上报 ID，否则可能报 unsafe login。"""
    try:
        args = '("name" "InquiryCRM" "version" "1.0" "vendor" "WorkBuddy" "contact" "local")'
        typ, dat = conn._simple_command("ID", args)
        conn._untagged_response(typ, dat, "ID")
    except Exception:
        pass


IMAP_ALT = {"imap.qiye.163.com": ["imaphz.qiye.163.com"], "imap.163.com": ["imap.ym.163.com"]}


def imap_connect(host: str, port: int, timeout: int = 45):
    """连 IMAP：域名解析失败或超时会隔几秒再试一次，网易企业邮箱再试备用服务器。"""
    import socket as _s
    last = None
    for h in [host] + IMAP_ALT.get(host, []):
        for attempt in range(2):
            try:
                return imaplib.IMAP4_SSL(h, port, timeout=timeout)
            except (_s.gaierror, _s.timeout, TimeoutError, ConnectionError, OSError) as e:
                last = e
                time.sleep(3 if attempt == 0 else 0)
    try:
        import netfix
        raise ConnectionError("连不上收信服务器 %s：%s" % (host, netfix.explain(last)))
    except ImportError:
        raise last


def test_imap(cfg: dict, password: str = "") -> dict:
    ic = cfg.get("imap", {})
    host = ic.get("host", "")
    port = int(ic.get("port", 993))
    user = ic.get("user", "")
    pwd = password or get_password()
    if not (host and user and pwd):
        return {"ok": False, "message": "服务器 / 账号 / 授权码未填完整"}
    conn = None
    try:
        conn = imap_connect(host, port, timeout=20)
        _imap_id(conn)
        conn.login(user, pwd)
        typ, data = conn.select(ic.get("folder") or "INBOX", readonly=True)
        if typ != "OK":
            return {"ok": False, "message": "无法打开文件夹：%s" % data}
        count = data[0].decode() if isinstance(data[0], bytes) else str(data[0])
        conn.close()
        conn.logout()
        return {"ok": True, "message": "连接成功，%s 共 %s 封邮件" % (
            ic.get("folder") or "INBOX", count)}
    except Exception as e:
        try:
            if conn:
                conn.logout()
        except Exception:
            pass
        return {"ok": False, "message": "连接失败：%s" % e}


def sync_imap(cfg: dict) -> dict:
    ic = cfg.get("imap", {})
    out = {"processed": 0, "new": 0, "inquiries": 0, "error": ""}
    if not ic.get("enabled"):
        out["error"] = "未启用（在设置页填写授权码后启用）"
        return out
    pwd = get_password()
    if not pwd:
        out["error"] = "未配置授权码"
        return out
    folder = ic.get("folder") or "INBOX"
    uid_key = "imap_last_uid:%s" % folder
    conn = None
    try:
        conn = imap_connect(ic.get("host", "imap.qiye.163.com"), int(ic.get("port", 993)), timeout=45)
        _imap_id(conn)
        conn.login(ic.get("user", ""), pwd)
        typ, _ = conn.select(folder, readonly=True)
        if typ != "OK":
            raise RuntimeError("无法选择文件夹 %s" % folder)
        since = (datetime.now() - timedelta(days=int(ic.get("days_back", 365)))).strftime("%d-%b-%Y")
        typ, data = conn.uid("SEARCH", None, "SINCE", since)
        if typ != "OK":
            raise RuntimeError("搜索邮件失败")
        uids = [u.decode() for u in (data[0].split() if data and data[0] else [])]
        last_uid = int(get_state(uid_key, "0") or 0)
        todo = [u for u in uids if int(u) > last_uid]
        _STATUS["progress"] = "IMAP：待检查 %d 封" % len(todo)
        rules = cfg.get("rules", DEFAULT_CONFIG["rules"])
        for idx, uid in enumerate(todo, 1):
            try:
                typ, d = conn.uid("FETCH", uid, "(BODY.PEEK[])")
                raw = None
                for item in (d or []):
                    if isinstance(item, tuple) and len(item) >= 2 and isinstance(item[1], bytes):
                        raw = item[1]
                        break
                if raw is None:
                    continue
                mail = parse_raw(raw, uid, "imap", folder,
                                 bool(rules.get("skip_inline_images", True)))
                res = save_mail(mail, cfg)
                out["processed"] += 1
                if res.get("new"):
                    out["new"] += 1
                    out["inquiries"] += int(res.get("is_inquiry", 0))
                try:
                    set_state(uid_key, str(max(last_uid, int(uid))))
                    last_uid = max(last_uid, int(uid))
                except Exception:
                    pass
            except Exception as e:
                log("WARN", "IMAP 邮件 %s 处理失败：%s" % (uid, e))
            if idx % 25 == 0:
                _STATUS["progress"] = "IMAP：%d/%d" % (idx, len(todo))
        conn.close()
        conn.logout()
        log("INFO", "IMAP 同步完成：检查 %d 封，新增 %d 封（询盘 %d）" % (
            out["processed"], out["new"], out["inquiries"]))
    except Exception as e:
        try:
            import netfix
            msg = str(e) if str(e).startswith("连不上") else netfix.explain(e)
        except Exception:
            msg = str(e)
        out["error"] = msg
        log("ERROR", "IMAP 同步失败：%s" % e)
        try:
            if conn:
                conn.logout()
        except Exception:
            pass
    return out


# ---------------------------------------------------------------- 邮箱大师本地缓存

def _local_body(cdb: sqlite3.Connection, local_id: int) -> tuple[str, str]:
    rows = cdb.execute(
        "SELECT ContentType,CompressType,CAST(OrigBody AS BLOB) FROM MailContent "
        "WHERE CAST(MailId AS TEXT)=?", (str(local_id),)).fetchall()
    plain, html_part = "", ""
    for ctype, comp, blob in rows:
        try:
            raw = zlib.decompress(blob) if comp == 1 and blob else (blob or b"")
            text = _decode_bytes(raw)
        except Exception:
            continue
        if ctype == 0 and len(text) > len(plain):
            plain = text
        elif ctype == 1 and len(text) > len(html_part):
            html_part = text
    if not plain and html_part:
        plain = html_to_text(html_part)
    return plain, html_part


def sync_local(cfg: dict) -> dict:
    """邮箱大师正在写它自己的数据库时会锁库（database is locked）：先等着读，还锁着就换只读快照方式再读一次。"""
    out = _sync_local(cfg, immutable=False)
    if "locked" in (out.get("error") or "").lower() or "busy" in (out.get("error") or "").lower():
        log("WARN", "邮箱大师数据库被锁，改用只读快照方式再读一次")
        out = _sync_local(cfg, immutable=True)
        if out.get("error"):
            out["error"] = "邮箱大师正在写数据库，这次没读到（下次自动再试；关掉邮箱大师能避免）：" + out["error"][:80]
    return out


def _sync_local(cfg: dict, immutable: bool = False) -> dict:
    lc = cfg.get("local", {})
    out = {"processed": 0, "new": 0, "inquiries": 0, "error": ""}
    if not lc.get("enabled"):
        out["error"] = "未启用"
        return out
    base = Path(lc.get("data_dir", ""))
    maildb, contentdb, parts = base / "mail.db", base / "content.db", base / "parts"
    for p in (maildb, contentdb):
        if not p.exists():
            out["error"] = "找不到邮箱大师数据：%s" % p
            return out
    months = int(lc.get("months_back", 12))
    cutoff = int((datetime.now() - timedelta(days=30 * months)).timestamp() * 1000)
    rules = cfg.get("rules", DEFAULT_CONFIG["rules"])
    skip_inline = bool(rules.get("skip_inline_images", True))
    mdb = cdb = None
    try:
        q = "?immutable=1" if immutable else "?mode=ro"
        mdb = sqlite3.connect("file:%s%s" % (maildb.as_posix(), q), uri=True, timeout=20)
        cdb = sqlite3.connect("file:%s%s" % (contentdb.as_posix(), q), uri=True, timeout=20)
        boxes, country_folders = {}, {}
        for bid, name, btype in mdb.execute(
                "SELECT Id,DisplayName,Type FROM Mailbox WHERE Type IN (1,20)"):
            boxes[str(bid)] = name
            if int(btype or 0) == 20:      # 用户自建的国家/项目分类文件夹
                country_folders[str(bid)] = name
        if not boxes:
            boxes = {"1": "收件箱"}
        placeholders = ",".join("?" for _ in boxes)
        rows = mdb.execute(
            "SELECT LocalId,Subject,Summary,Froms,Tos,OrigDate,ReceivedDate,Mailbox,"
            "MessageId,HasAttachments FROM MailMeta "
            "WHERE COALESCE(ReceivedDate,OrigDate,0)>=? "
            "AND COALESCE(Deleted,0)=0 AND Mailbox IN (%s) "
            "ORDER BY ReceivedDate" % placeholders,
            [cutoff] + list(boxes.keys())).fetchall()
        with DB_LOCK, connect() as own:
            existing = set(r[0] for r in own.execute(
                "SELECT message_id FROM inquiries WHERE source='local'"))
        todo = [r for r in rows if ("local:%s" % r[0]) not in existing]
        _STATUS["progress"] = "本地缓存：待检查 %d 封（近 %d 个月）" % (len(todo), months)
        for idx, r in enumerate(todo, 1):
            (lid, subject, summary, froms, tos, orig, recv, box, msgid, hasatt) = r
            try:
                people = parse_people(froms or "")
                from_name, from_email = people[0] if people else ("", "")
                to_list = ["%s <%s>" % (n, a) if n else a for n, a in parse_people(tos or "")]
                folder = boxes.get(str(box), str(box))
                body, html_part = _local_body(cdb, lid)
                if not body:
                    body = summary or ""
                attachments = []
                for aname, apath, asize, actype in mdb.execute(
                        "SELECT Name,LocalPath,Size,ContentType FROM MailAttachment "
                        "WHERE CAST(MailId AS TEXT)=?", (str(lid),)):
                    if skip_inline and (actype or "").startswith("image/") and (
                            asize or 0) < 40000 and re.match(r"(?i)^image\d*\.", aname or ""):
                        continue
                    rel = (apath or "").strip("\\/").replace("\\", "/")
                    src = parts / rel
                    attachments.append({
                        "name": aname or "attachment.bin",
                        "src_path": str(src),
                        "size": asize or 0,
                        "content_type": actype or "",
                    })
                subj = decode_mime(subject or "") or "(无主题)"
                raw = (
                    "From: %s <%s>\r\nTo: %s\r\nSubject: %s\r\nDate: %s\r\n"
                    "Message-ID: <%s>\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n%s"
                    % (from_name, from_email, ", ".join(to_list[:6]), subj,
                       ts_to_str(recv), msgid or lid, body)
                ).encode("utf-8", "replace")
                mail = {
                    "message_id": "local:%s" % lid,
                    "source": "local",
                    "folder": folder,
                    "folder_name": country_folders.get(str(box), ""),
                    "from_name": from_name,
                    "from_email": from_email,
                    "to": ", ".join(to_list[:6]),
                    "subject": subj,
                    "received_at": ts_to_str(recv or orig),
                    "body_text": body,
                    "body_html": html_part,
                    "attachments": attachments,
                    "raw": raw,
                }
                res = save_mail(mail, cfg)
                out["processed"] += 1
                if res.get("new"):
                    out["new"] += 1
                    out["inquiries"] += int(res.get("is_inquiry", 0))
            except Exception as e:
                log("WARN", "本地邮件 %s 处理失败：%s" % (lid, e))
            if idx % 100 == 0:
                _STATUS["progress"] = "本地缓存：%d/%d" % (idx, len(todo))
        log("INFO", "本地缓存同步完成：检查 %d 封，新增 %d 封（询盘 %d）" % (
            out["processed"], out["new"], out["inquiries"]))
    except Exception as e:
        out["error"] = str(e)
        log("ERROR", "本地缓存同步失败：%s" % e)
    finally:
        for conn in (mdb, cdb):
            try:
                if conn:
                    conn.close()
            except Exception:
                pass
    return out


# ---------------------------------------------------------------- 调度

def _do_sync(kind: str) -> dict:
    cfg = load_config()
    if kind in ("all", "imap"):
        _STATUS["progress"] = "正在连接邮箱服务器…"
        _STATUS["imap"] = sync_imap(cfg)
    if kind in ("all", "local"):
        _STATUS["progress"] = "正在读取本地邮件缓存…"
        _STATUS["local"] = sync_local(cfg)
    result = "新增 %d 封，其中询盘 %d 封" % (
        _STATUS["imap"]["new"] + _STATUS["local"]["new"],
        _STATUS["imap"]["inquiries"] + _STATUS["local"]["inquiries"])
    errs = [x for x in (_STATUS["imap"]["error"], _STATUS["local"]["error"]) if x]
    _STATUS["last_result"] = result + ("；提示：" + " / ".join(errs) if errs else "")
    _STATUS["last_run"] = now_str()
    _STATUS["progress"] = ""
    if (_STATUS["imap"]["new"] + _STATUS["local"]["new"]) > 0:
        try:
            import notifier
            notifier.trigger_scan_soon()
        except Exception:
            pass
    return get_status()


def run_sync(kind: str = "all", background: bool = True) -> dict:
    if not SYNC_LOCK.acquire(blocking=False):
        return {"started": False, "message": "已有同步任务在运行", **get_status()}
    _STATUS["running"] = True
    _STATUS["kind"] = kind
    _STATUS["started_at"] = now_str()

    def worker():
        try:
            _do_sync(kind)
        finally:
            _STATUS["running"] = False
            SYNC_LOCK.release()

    if background:
        threading.Thread(target=worker, daemon=True).start()
        return {"started": True, "message": "同步已开始", **get_status()}
    try:
        return {"started": True, **_do_sync(kind)}
    finally:
        _STATUS["running"] = False
        SYNC_LOCK.release()


def scheduler(stop_event: threading.Event) -> None:
    cfg = load_config()
    if cfg.get("auto_sync_on_start", True):
        run_sync("all", background=False)
    while not stop_event.is_set():
        minutes = max(1, int(load_config().get("poll_minutes", 5)))
        stop_event.wait(minutes * 60)
        if stop_event.is_set():
            break
        run_sync("all", background=False)
