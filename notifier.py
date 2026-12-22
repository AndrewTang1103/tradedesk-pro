# -*- coding: utf-8 -*-
"""后台常驻与实时弹窗提醒引擎：新邮件/询盘检测、待办新建与到期提醒、跨平台系统弹窗。

支持：
1. 首次启动自动锚定当前历史邮件与待办游标，避免旧数据刷屏；
2. 后台周期轮询 + 事件立即唤醒（邮件同步完成、新增待办后 1 秒内触发）；
3. 原生系统桌面弹窗：Windows 优先走系统托盘气泡，独立/后台模式下无黑框走 WinRT Toast / NotifyIcon；macOS 走 osascript 原生通知；
4. 免打扰时段与同日待办去重，单批多封自动汇总推送。
"""
from __future__ import annotations

import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime
from typing import Callable

import commercial
import core

_TRAY_CALLBACK: Callable[[str, str], None] | None = None
_TRAY_LOCK = threading.Lock()
_WAKE_EVENT = threading.Event()
_MOCK_LOG: list[dict] = []

_VALID_TIME_RE = re.compile(r"^\d{2}:\d{2}$")


def ensure(c: sqlite3.Connection) -> None:
    """确保 notifications 表与索引已创建。"""
    c.execute(
        "CREATE TABLE IF NOT EXISTS notifications ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT,"
        "dedup_key TEXT UNIQUE,"
        "kind TEXT DEFAULT 'system',"
        "level TEXT DEFAULT 'info',"
        "title TEXT DEFAULT '',"
        "body TEXT DEFAULT '',"
        "ref_type TEXT DEFAULT '',"
        "ref_id INTEGER DEFAULT 0,"
        "read INTEGER DEFAULT 0,"
        "desktop_sent INTEGER DEFAULT 0,"
        "created_at TEXT)"
    )
    c.execute("CREATE INDEX IF NOT EXISTS idx_notif_created ON notifications(id DESC)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_notif_read ON notifications(read, id DESC)")


def register_tray_notifier(fn: Callable[[str, str], None] | None) -> None:
    """由 launcher 在系统托盘图标就绪后注册原生托盘通知回调 fn(body, title)。"""
    global _TRAY_CALLBACK
    with _TRAY_LOCK:
        _TRAY_CALLBACK = fn


def trigger_scan_soon() -> None:
    """唤醒后台通知扫描线程（在邮件同步完成或新增待办后调用）。"""
    _WAKE_EVENT.set()


def get_settings(cfg: dict | None = None) -> dict:
    """读取并规范化提醒配置。"""
    cfg = cfg if cfg is not None else core.load_config()
    defaults = dict(core.DEFAULT_CONFIG.get("notifications") or {})
    raw = cfg.get("notifications") or {}
    out = dict(defaults)
    for k in defaults:
        if k in raw and raw[k] is not None:
            out[k] = raw[k]
    for bk in (
        "enabled",
        "desktop_popup",
        "browser_popup",
        "notify_email",
        "email_inquiries_only",
        "notify_todo_new",
        "notify_todo_due",
        "sound",
    ):
        out[bk] = bool(out.get(bk, True))
    try:
        ps = int(out.get("poll_seconds", 20))
    except Exception:
        ps = 20
    out["poll_seconds"] = max(10, min(300, ps))
    for tk in ("quiet_start", "quiet_end"):
        val = str(out.get(tk) or "").strip()
        out[tk] = val if _VALID_TIME_RE.match(val) else ""
    return out


def save_settings(payload: dict) -> dict:
    """持久化通知配置，可选同步切换开机后台自启。"""
    cfg = core.load_config()
    cur = get_settings(cfg)
    for bk in (
        "enabled",
        "desktop_popup",
        "browser_popup",
        "notify_email",
        "email_inquiries_only",
        "notify_todo_new",
        "notify_todo_due",
        "sound",
    ):
        if bk in payload:
            cur[bk] = bool(payload[bk])
    if "poll_seconds" in payload:
        try:
            cur["poll_seconds"] = max(10, min(300, int(payload["poll_seconds"])))
        except Exception:
            pass
    for tk in ("quiet_start", "quiet_end"):
        if tk in payload:
            val = str(payload.get(tk) or "").strip()
            cur[tk] = val if _VALID_TIME_RE.match(val) else ""
    cfg["notifications"] = cur
    core.save_config(cfg)

    res = {
        "ok": True,
        "settings": cur,
        "autostart_enabled": commercial._autostart_status(),
        "message": "后台提醒设置已保存",
    }
    if "autostart" in payload:
        ar = commercial.toggle_autostart(bool(payload["autostart"]))
        res["autostart"] = ar
        res["autostart_enabled"] = commercial._autostart_status()
        if not ar.get("ok"):
            res["message"] = "提醒设置已保存（自启提示：%s）" % ar.get("message", "")
        else:
            res["message"] = "后台与提醒设置已保存（%s）" % ar.get("message", "")
    trigger_scan_soon()
    return res


def in_quiet_hours(cfg: dict | None = None, now_dt: datetime | None = None) -> bool:
    """判断当前是否处于用户设置的免打扰时段，支持跨午夜区间如 22:00 - 08:00。"""
    s = get_settings(cfg)
    qs = s.get("quiet_start") or ""
    qe = s.get("quiet_end") or ""
    if not (_VALID_TIME_RE.match(qs) and _VALID_TIME_RE.match(qe)) or qs == qe:
        return False
    cur = (now_dt or datetime.now()).strftime("%H:%M")
    if qs < qe:
        return qs <= cur < qe
    return cur >= qs or cur < qe


def _clip(text: str, limit: int) -> str:
    txt = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(txt) <= limit:
        return txt
    return txt[: max(1, limit - 1)] + "…"


def _run_win_popup(title: str, body: str, sound: bool) -> None:
    ps_script = (
        "$t = [string]$env:TD_N_TITLE\n"
        "$b = [string]$env:TD_N_BODY\n"
        "$snd = ($env:TD_N_SOUND -eq '1')\n"
        "try {\n"
        "  [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null\n"
        "  [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null\n"
        "  $et = [System.Security.SecurityElement]::Escape($t)\n"
        "  $eb = [System.Security.SecurityElement]::Escape($b)\n"
        "  $audio = if ($snd) { '' } else { '<audio silent=\"true\"/>' }\n"
        "  $xmlStr = \"<toast><visual><binding template='ToastGeneric'><text>$et</text><text>$eb</text></binding></visual>$audio</toast>\"\n"
        "  $xml = New-Object Windows.Data.Xml.Dom.XmlDocument\n"
        "  $xml.LoadXml($xmlStr)\n"
        "  $toast = New-Object Windows.UI.Notifications.ToastNotification $xml\n"
        "  $appId = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe'\n"
        "  [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId).Show($toast)\n"
        "} catch {\n"
        "  try {\n"
        "    Add-Type -AssemblyName System.Windows.Forms\n"
        "    Add-Type -AssemblyName System.Drawing\n"
        "    $ni = New-Object System.Windows.Forms.NotifyIcon\n"
        "    $ni.Icon = [System.Drawing.SystemIcons]::Information\n"
        "    $ni.BalloonTipTitle = $t\n"
        "    $ni.BalloonTipText = $b\n"
        "    $ni.Visible = $true\n"
        "    $ni.ShowBalloonTip(4500)\n"
        "    Start-Sleep -Milliseconds 4800\n"
        "    $ni.Dispose()\n"
        "  } catch {}\n"
        "}\n"
    )
    env = os.environ.copy()
    env["TD_N_TITLE"] = title
    env["TD_N_BODY"] = body
    env["TD_N_SOUND"] = "1" if sound else "0"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", ps_script],
        env=env,
        creationflags=flags,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=15,
    )


def _run_mac_popup(title: str, body: str, sound: bool) -> None:
    lines = ["on run argv", "set t to item 1 of argv", "set b to item 2 of argv"]
    if sound:
        lines.append('display notification b with title t sound name "Glass"')
    else:
        lines.append("display notification b with title t")
    lines.append("end run")
    cmd = ["osascript"]
    for ln in lines:
        cmd.extend(["-e", ln])
    cmd.extend([title, body])
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)


def send_desktop_popup(title: str, body: str, sound: bool = True, async_run: bool = True) -> dict:
    """触发一次原生桌面系统弹窗（Windows 托盘/Toast，macOS 通知中心，Linux notify-send）。"""
    t = _clip(title or "外贸工作台提醒", 64)
    b = _clip(body or "您有一条新动态，请查看外贸工作台。", 180)
    if os.environ.get("TD_DISABLE_OS_POPUP") == "1":
        _MOCK_LOG.append({"title": t, "body": b, "sound": bool(sound), "ts": core.now_str()})
        return {"ok": True, "channel": "mock"}

    with _TRAY_LOCK:
        cb = _TRAY_CALLBACK

    if cb is not None:
        def _fire_tray():
            try:
                cb(b, t)
            except Exception as e:
                core.log("WARN", "托盘弹窗回调失败：%s" % e)
        if async_run:
            threading.Thread(target=_fire_tray, daemon=True).start()
        else:
            _fire_tray()
        return {"ok": True, "channel": "tray"}

    if sys.platform == "win32":
        def _w():
            try:
                _run_win_popup(t, b, sound)
            except Exception as e:
                core.log("WARN", "Windows 桌面弹窗失败：%s" % e)
        if async_run:
            threading.Thread(target=_w, daemon=True).start()
        else:
            _w()
        return {"ok": True, "channel": "win_powershell"}

    if sys.platform == "darwin":
        def _m():
            try:
                _run_mac_popup(t, b, sound)
            except Exception as e:
                core.log("WARN", "macOS 桌面弹窗失败：%s" % e)
        if async_run:
            threading.Thread(target=_m, daemon=True).start()
        else:
            _m()
        return {"ok": True, "channel": "macos_osascript"}

    ns = shutil.which("notify-send")
    if ns:
        def _l():
            try:
                subprocess.run([ns, t, b], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
            except Exception:
                pass
        if async_run:
            threading.Thread(target=_l, daemon=True).start()
        else:
            _l()
        return {"ok": True, "channel": "notify-send"}

    return {"ok": False, "channel": "none", "message": "当前系统未找到原生桌面通知通道"}


def _get_setting_int(c: sqlite3.Connection, key: str) -> int | None:
    row = c.execute("SELECT v FROM settings WHERE k=?", (key,)).fetchone()
    if row is None or row[0] is None:
        return None
    try:
        return int(row[0])
    except Exception:
        return None


def _set_setting(c: sqlite3.Connection, key: str, value: str) -> None:
    c.execute(
        "INSERT INTO settings(k, v) VALUES(?, ?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
        (key, str(value)),
    )


def _insert_notif(
    c: sqlite3.Connection,
    dedup_key: str,
    kind: str,
    level: str,
    title: str,
    body: str,
    ref_type: str = "",
    ref_id: int = 0,
    desktop_sent: int = 0,
) -> dict | None:
    title_c = _clip(title, 80)
    body_c = _clip(body, 220)
    ts = core.now_str()
    cur = c.execute(
        "INSERT OR IGNORE INTO notifications"
        "(dedup_key, kind, level, title, body, ref_type, ref_id, read, desktop_sent, created_at) "
        "VALUES(?, ?, ?, ?, ?, ?, ?, 0, ?, ?)",
        (dedup_key, kind, level, title_c, body_c, ref_type, int(ref_id or 0), int(desktop_sent), ts),
    )
    if cur.rowcount <= 0:
        return None
    nid = cur.lastrowid
    return {
        "id": nid,
        "dedup_key": dedup_key,
        "kind": kind,
        "level": level,
        "title": title_c,
        "body": body_c,
        "ref_type": ref_type,
        "ref_id": int(ref_id or 0),
        "read": 0,
        "desktop_sent": int(desktop_sent),
        "created_at": ts,
    }


def _bootstrap_cursors(c: sqlite3.Connection) -> bool:
    """首次运行锚定历史邮件与待办游标，确保不向用户补发历史旧提醒。返回是否有任意游标首次初始化。"""
    seeded = False
    if _get_setting_int(c, "notif_cursor_inq_id") is None:
        max_inq = int(c.execute("SELECT COALESCE(MAX(id), 0) FROM inquiries").fetchone()[0])
        _set_setting(c, "notif_cursor_inq_id", str(max_inq))
        seeded = True
    if _get_setting_int(c, "notif_cursor_todo_id") is None:
        max_todo = int(c.execute("SELECT COALESCE(MAX(id), 0) FROM todos").fetchone()[0])
        _set_setting(c, "notif_cursor_todo_id", str(max_todo))
        seeded = True
    return seeded


def scan_once(
    c: sqlite3.Connection,
    cfg: dict | None = None,
    send_desktop: bool = True,
    now_dt: datetime | None = None,
) -> list[dict]:
    """扫描新邮件/询盘、新增待办及当日到期待办，写入通知表并按规则触发原生桌面弹窗。"""
    ensure(c)
    _bootstrap_cursors(c)
    ncfg = get_settings(cfg)
    if not ncfg.get("enabled", True):
        return []

    now_d = now_dt or datetime.now()
    today = now_d.strftime("%Y-%m-%d")
    created_items: list[dict] = []
    desktop_queue: list[tuple[str, str]] = []

    # 1. 检测新收到的邮件 / 客户询盘
    last_inq_id = _get_setting_int(c, "notif_cursor_inq_id") or 0
    if ncfg.get("notify_email", True):
        where_extra = " AND is_inquiry=1" if ncfg.get("email_inquiries_only", False) else ""
        rows = c.execute(
            "SELECT id, from_name, from_email, company, subject, is_inquiry "
            "FROM inquiries WHERE id>?%s ORDER BY id ASC LIMIT 50" % where_extra,
            (last_inq_id,),
        ).fetchall()
        # 无论是否仅提醒询盘，游标始终推进到最新 id，避免开启/关闭过滤时补发历史邮件
        max_seen_inq = c.execute("SELECT COALESCE(MAX(id), 0) FROM inquiries").fetchone()[0]
        if max_seen_inq > last_inq_id:
            _set_setting(c, "notif_cursor_inq_id", str(max_seen_inq))

        if rows:
            recent_rows = rows[-10:]
            emitted_emails: list[dict] = []
            for r in recent_rows:
                who = (r["company"] or r["from_name"] or r["from_email"] or "客户").strip()
                is_inq = bool(r["is_inquiry"])
                title = ("新客户询盘 · %s" if is_inq else "新邮件 · %s") % _clip(who, 28)
                body = r["subject"] or "（无主题）"
                it = _insert_notif(
                    c,
                    dedup_key="email:%d" % r["id"],
                    kind="email",
                    level="urgent" if is_inq else "info",
                    title=title,
                    body=body,
                    ref_type="inquiry",
                    ref_id=r["id"],
                )
                if it:
                    emitted_emails.append(it)
                    created_items.append(it)
            if emitted_emails:
                if len(rows) <= 2:
                    for it in emitted_emails:
                        desktop_queue.append((it["title"], it["body"]))
                else:
                    inq_cnt = sum(1 for r in rows if r["is_inquiry"])
                    latest = emitted_emails[-1]
                    summary_title = (
                        "收到 %d 封新邮件（含 %d 封询盘）" % (len(rows), inq_cnt)
                        if inq_cnt
                        else "收到 %d 封新邮件" % len(rows)
                    )
                    desktop_queue.append((summary_title, "最新：%s" % latest["body"]))
    else:
        max_seen_inq = c.execute("SELECT COALESCE(MAX(id), 0) FROM inquiries").fetchone()[0]
        if max_seen_inq > last_inq_id:
            _set_setting(c, "notif_cursor_inq_id", str(max_seen_inq))

    # 2. 检测新增待办事项
    last_todo_id = _get_setting_int(c, "notif_cursor_todo_id") or 0
    new_todo_ids: set[int] = set()
    max_seen_todo = c.execute("SELECT COALESCE(MAX(id), 0) FROM todos").fetchone()[0]
    if ncfg.get("notify_todo_new", True):
        trows = c.execute(
            "SELECT id, title, priority, due_date, status FROM todos "
            "WHERE id>? AND status='open' ORDER BY id ASC LIMIT 50",
            (last_todo_id,),
        ).fetchall()
        if max_seen_todo > last_todo_id:
            _set_setting(c, "notif_cursor_todo_id", str(max_seen_todo))
        if trows:
            emitted_todos: list[dict] = []
            for r in trows[-10:]:
                new_todo_ids.add(int(r["id"]))
                due = str(r["due_date"] or "").strip()
                prio = str(r["priority"] or "normal").lower()
                body = r["title"] + (" · 截止 %s" % due if due else "")
                it = _insert_notif(
                    c,
                    dedup_key="todo_new:%d" % r["id"],
                    kind="todo_new",
                    level="urgent" if prio in ("urgent", "high") else "info",
                    title="新待办事项",
                    body=body,
                    ref_type="todo",
                    ref_id=r["id"],
                )
                if it:
                    emitted_todos.append(it)
                    created_items.append(it)
            if emitted_todos:
                if len(trows) <= 2:
                    for it in emitted_todos:
                        desktop_queue.append((it["title"], it["body"]))
                else:
                    desktop_queue.append(
                        ("新增 %d 条待办事项" % len(trows), "最新：%s" % emitted_todos[-1]["body"])
                    )
    else:
        if max_seen_todo > last_todo_id:
            _set_setting(c, "notif_cursor_todo_id", str(max_seen_todo))

    # 3. 检测今日到期与逾期待办（每日每条只提醒一次，超过 2 条自动合并）
    if ncfg.get("notify_todo_due", True):
        sum_key = "todo_due_summary:%s" % today
        has_summary = c.execute("SELECT 1 FROM notifications WHERE dedup_key=?", (sum_key,)).fetchone()
        if not has_summary:
            due_rows = c.execute(
                "SELECT id, title, due_date, priority FROM todos "
                "WHERE status='open' AND due_date IS NOT NULL AND TRIM(due_date)<>'' "
                "AND due_date<=? ORDER BY due_date ASC, id ASC LIMIT 20",
                (today,),
            ).fetchall()
            pending_due = []
            for r in due_rows:
                tid = int(r["id"])
                if tid in new_todo_ids:
                    continue
                new_today = c.execute(
                    "SELECT 1 FROM notifications WHERE dedup_key=? AND substr(created_at, 1, 10)=?",
                    ("todo_new:%d" % tid, today),
                ).fetchone()
                if new_today:
                    continue
                dkey = "todo_due:%d:%s" % (tid, today)
                exists = c.execute("SELECT 1 FROM notifications WHERE dedup_key=?", (dkey,)).fetchone()
                if not exists:
                    pending_due.append(r)
            if 1 <= len(pending_due) <= 2:
                for r in pending_due:
                    tid = int(r["id"])
                    due = str(r["due_date"] or "")
                    overdue = bool(due and due < today)
                    it = _insert_notif(
                        c,
                        dedup_key="todo_due:%d:%s" % (tid, today),
                        kind="todo_due",
                        level="urgent" if overdue else "warn",
                        title="待办已逾期（%s）" % due if overdue else "今日到期待办",
                        body=r["title"],
                        ref_type="todo",
                        ref_id=tid,
                    )
                    if it:
                        created_items.append(it)
                        desktop_queue.append((it["title"], it["body"]))
            elif len(pending_due) >= 3:
                preview_titles = " / ".join(_clip(r["title"], 26) for r in pending_due[:3])
                it = _insert_notif(
                    c,
                    dedup_key=sum_key,
                    kind="todo_due",
                    level="urgent",
                    title="今日有 %d 项到期/逾期待办" % len(pending_due),
                    body=preview_titles,
                    ref_type="todo",
                    ref_id=int(pending_due[0]["id"]),
                )
                if it:
                    created_items.append(it)
                    desktop_queue.append((it["title"], it["body"]))

    # 控制通知表体积不超过最近 200 条
    c.execute(
        "DELETE FROM notifications WHERE id NOT IN ("
        "SELECT id FROM notifications ORDER BY id DESC LIMIT 200)"
    )

    if send_desktop and desktop_queue and ncfg.get("desktop_popup", True) and not in_quiet_hours(cfg, now_d):
        ids = [it["id"] for it in created_items]
        if ids:
            marks = ",".join("?" for _ in ids)
            c.execute("UPDATE notifications SET desktop_sent=1 WHERE id IN (%s)" % marks, ids)
        snd = bool(ncfg.get("sound", True))
        for pt, pb in desktop_queue[:2]:
            send_desktop_popup(pt, pb, sound=snd, async_run=True)

    return created_items


def feed(c: sqlite3.Connection, since_id: int = 0, limit: int = 30) -> dict:
    """获取前端实时提醒流与设置摘要。仅在游标未初始化时做安全锚定，避免和后台线程抢发系统弹窗。"""
    ensure(c)
    _bootstrap_cursors(c)
    limit = max(1, min(100, int(limit or 30)))
    rows = [
        dict(r)
        for r in c.execute(
            "SELECT id, dedup_key, kind, level, title, body, ref_type, ref_id, read, desktop_sent, created_at "
            "FROM notifications ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    ]
    unread_count = int(c.execute("SELECT COUNT(*) FROM notifications WHERE read=0").fetchone()[0])
    max_id = int(c.execute("SELECT COALESCE(MAX(id), 0) FROM notifications").fetchone()[0])
    new_items = []
    if since_id > 0:
        new_items = [
            dict(r)
            for r in c.execute(
                "SELECT id, dedup_key, kind, level, title, body, ref_type, ref_id, read, desktop_sent, created_at "
                "FROM notifications WHERE id>? AND read=0 ORDER BY id ASC LIMIT 20",
                (int(since_id),),
            ).fetchall()
        ]
    return {
        "ok": True,
        "items": rows,
        "new_items": new_items,
        "unread_count": unread_count,
        "max_id": max_id,
        "settings": get_settings(),
        "autostart_enabled": commercial._autostart_status(),
        "platform": sys.platform,
    }


def mark_read(c: sqlite3.Connection, nid: int = 0, mark_all: bool = False) -> dict:
    """将单条或全部提醒标为已读。"""
    ensure(c)
    if mark_all:
        c.execute("UPDATE notifications SET read=1 WHERE read=0")
    elif nid > 0:
        c.execute("UPDATE notifications SET read=1 WHERE id=?", (int(nid),))
    unread_count = int(c.execute("SELECT COUNT(*) FROM notifications WHERE read=0").fetchone()[0])
    return {"ok": True, "unread_count": unread_count}


def send_test(c: sqlite3.Connection) -> dict:
    """立即生成一条测试提醒并同时触发原生桌面弹窗（不受免打扰时段限制）。"""
    ensure(c)
    now_t = core.now_str()
    dkey = "test:%d" % int(time.time() * 1000)
    it = _insert_notif(
        c,
        dedup_key=dkey,
        kind="system",
        level="info",
        title="外贸工作台 · 测试提醒弹窗",
        body="后台保活与弹窗通道正常，收到新邮件或待办时将第一时间提醒您（%s）" % now_t[11:19],
        ref_type="",
        ref_id=0,
        desktop_sent=1,
    )
    ncfg = get_settings()
    desktop_res = send_desktop_popup(
        "外贸工作台 · 测试提醒",
        "系统弹窗正常！关闭工作台界面窗口后，仍将在后台为您推送新邮件与待办提醒。",
        sound=bool(ncfg.get("sound", True)),
        async_run=True,
    )
    unread_count = int(c.execute("SELECT COUNT(*) FROM notifications WHERE read=0").fetchone()[0])
    return {
        "ok": True,
        "item": it,
        "desktop": desktop_res,
        "unread_count": unread_count,
        "message": "已发送测试弹窗（系统桌面弹窗 + 页面浮动提醒卡片）",
    }


def scheduler(stop_event: threading.Event, locked_db) -> None:
    """后台提醒监控守护线程：周期检查并响应事件即时唤醒。"""
    try:
        with locked_db() as c:
            ensure(c)
            _bootstrap_cursors(c)
    except Exception as e:
        core.log("WARN", "提醒引擎初始化异常：%s" % e)

    # 启动后短暂等待让服务端与托盘图标注册先就绪，再检查当日到期/新增项
    stop_event.wait(2.5)
    while not stop_event.is_set():
        try:
            cfg = core.load_config()
            with locked_db() as c:
                scan_once(c, cfg=cfg, send_desktop=True)
            wait_sec = get_settings(cfg).get("poll_seconds", 20)
        except Exception as e:
            core.log("WARN", "提醒后台扫描异常：%s" % e)
            wait_sec = 20

        end_ts = time.monotonic() + max(10, int(wait_sec))
        while not stop_event.is_set() and time.monotonic() < end_ts:
            if _WAKE_EVENT.wait(timeout=1.0):
                _WAKE_EVENT.clear()
                time.sleep(0.25)
                break
