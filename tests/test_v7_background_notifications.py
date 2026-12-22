# -*- coding: utf-8 -*-
"""外贸工作台 Pro v7.0 · 后台常驻运行、跨平台开机自启与实时弹窗提醒专项测试。"""
from __future__ import annotations

import json
import os
import socket
import sys
import tempfile
import threading
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_TMP_DIR = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["CRM_DATA_DIR"] = _TMP_DIR.name
os.environ["TD_DISABLE_OS_POPUP"] = "1"
sys.path.insert(0, str(ROOT))

import app  # noqa: E402
import commercial  # noqa: E402
import core  # noqa: E402
import notifier  # noqa: E402

PASS = 0
FAIL = 0


def check(cond: bool, msg: str) -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [OK]   {msg}")
    else:
        FAIL += 1
        print(f"  [FAIL] {msg}")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_notification_engine() -> None:
    print("1. 首次启动历史游标锚定与新邮件/待办防刷屏检测")
    core.init_db()
    with core.DB_LOCK, core.connect() as c:
        notifier.ensure(c)
        c.execute("DELETE FROM inquiries")
        c.execute("DELETE FROM todos")
        c.execute("DELETE FROM notifications")
        c.execute("DELETE FROM settings WHERE k LIKE 'notif_cursor_%'")
        # 历史数据：不应触发旧提醒
        c.execute(
            "INSERT INTO inquiries(message_id, from_name, from_email, company, subject, is_inquiry, received_at, created_at) "
            "VALUES('hist:1', 'Old Sender', 'old@example.com', 'Old Co', 'Historical Inquiry', 1, '2026-01-01 09:00:00', '2026-01-01 09:00:00')"
        )
        c.execute(
            "INSERT INTO todos(title, kind, priority, status, due_date, created_at) "
            "VALUES('Historical Future Todo', 'custom', 'normal', 'open', '2099-12-31', '2026-01-01 09:00:00')"
        )
        c.commit()

    notifier._MOCK_LOG.clear()
    with core.DB_LOCK, core.connect() as c:
        first_emitted = notifier.scan_once(c, send_desktop=True)
    check(len(first_emitted) == 0, "首次运行锚定历史游标，零历史消息轰炸")
    check(len(notifier._MOCK_LOG) == 0, "首次运行不会弹出历史桌面弹窗")

    print("2. 新邮件 / 新询盘触发系统弹窗与多封自动合并汇总")
    with core.DB_LOCK, core.connect() as c:
        c.execute(
            "INSERT INTO inquiries(message_id, from_name, from_email, company, subject, is_inquiry, received_at, created_at) "
            "VALUES('new:1', 'Ahmed', 'ahmed@ksa.example', 'KSA Steel Co', 'Need 3000sqm PIR Roof Panel Quote', 1, '2026-12-18 10:00:00', '2026-12-18 10:00:00')"
        )
        c.commit()
    with core.DB_LOCK, core.connect() as c:
        em1 = notifier.scan_once(c, send_desktop=True)
    check(len(em1) == 1 and em1[0]["kind"] == "email" and em1[0]["level"] == "urgent", "单封新询盘生成 1 条紧急 email 提醒")
    check(len(notifier._MOCK_LOG) == 1 and "KSA Steel Co" in notifier._MOCK_LOG[0]["title"], "单封新询盘触发 1 次桌面弹窗")

    notifier._MOCK_LOG.clear()
    with core.DB_LOCK, core.connect() as c:
        for idx in range(2, 6):
            c.execute(
                "INSERT INTO inquiries(message_id, from_name, from_email, company, subject, is_inquiry, received_at, created_at) "
                "VALUES(?, ?, ?, ?, ?, ?, '2026-12-18 10:05:00', '2026-12-18 10:05:00')",
                (f"new:{idx}", f"Buyer {idx}", f"b{idx}@example.com", f"Co {idx}", f"Batch Mail #{idx}", 1 if idx % 2 == 0 else 0),
            )
        c.commit()
    with core.DB_LOCK, core.connect() as c:
        em_batch = notifier.scan_once(c, send_desktop=True)
    check(len(em_batch) == 4, "批量到达 4 封邮件写入 4 条通知明细")
    check(len(notifier._MOCK_LOG) == 1 and "收到 4 封新邮件" in notifier._MOCK_LOG[0]["title"], "批量邮件合并为 1 条桌面汇总弹窗")

    print("3. 新建待办 & 当日到期/逾期待办同日去重")
    notifier._MOCK_LOG.clear()
    today_str = datetime.now().strftime("%Y-%m-%d")
    yest_str = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
    with core.DB_LOCK, core.connect() as c:
        c.execute(
            "INSERT INTO todos(title, kind, priority, status, due_date, created_at) "
            "VALUES('发送 Tanzania 钢结构正式报价单', 'custom', 'high', 'open', ?, ?)",
            (today_str, core.now_str()),
        )
        c.commit()
    with core.DB_LOCK, core.connect() as c:
        td_em1 = notifier.scan_once(c, send_desktop=True)
    check(len(td_em1) == 1 and td_em1[0]["kind"] == "todo_new", "新增高优待办触发 1 条 todo_new 提醒")
    check(len(notifier._MOCK_LOG) == 1 and "新待办" in notifier._MOCK_LOG[0]["title"], "新增待办触发桌面弹窗")

    # 新增 1 条今日未弹窗的到期旧待办（调整游标模拟次日到期的历史待办）
    notifier._MOCK_LOG.clear()
    with core.DB_LOCK, core.connect() as c:
        cur = c.execute(
            "INSERT INTO todos(title, kind, priority, status, due_date, created_at) "
            "VALUES('跟进肯尼亚冷库板样品确认', 'custom', 'normal', 'open', ?, ?)",
            (yest_str, core.now_str()),
        )
        due_tid = cur.lastrowid
        notifier._set_setting(c, "notif_cursor_todo_id", str(due_tid))
        c.commit()
    with core.DB_LOCK, core.connect() as c:
        due1 = notifier.scan_once(c, send_desktop=True)
        due2 = notifier.scan_once(c, send_desktop=True)
    check(len(due1) == 1 and due1[0]["kind"] == "todo_due" and due1[0]["level"] == "urgent", "逾期待办首次扫描触发 todo_due 紧急提醒")
    check(len(due2) == 0 and len(notifier._MOCK_LOG) == 1, "同日重复扫描不会再次弹窗轰炸")

    print("4. 免打扰时段判断（日间与跨午夜）")
    cfg_day = {"notifications": {"quiet_start": "12:00", "quiet_end": "14:00"}}
    check(notifier.in_quiet_hours(cfg_day, datetime(2026, 12, 18, 12, 30)) is True, "12:30 命中 12:00-14:00 免打扰")
    check(notifier.in_quiet_hours(cfg_day, datetime(2026, 12, 18, 15, 0)) is False, "15:00 不在 12:00-14:00 免打扰")
    cfg_night = {"notifications": {"quiet_start": "22:00", "quiet_end": "08:00"}}
    check(notifier.in_quiet_hours(cfg_night, datetime(2026, 12, 18, 23, 45)) is True, "23:45 命中 22:00-08:00 跨午夜免打扰")
    check(notifier.in_quiet_hours(cfg_night, datetime(2026, 12, 18, 7, 15)) is True, "07:15 命中 22:00-08:00 跨午夜免打扰")
    check(notifier.in_quiet_hours(cfg_night, datetime(2026, 12, 18, 9, 0)) is False, "09:00 不在 22:00-08:00 跨午夜免打扰")


def test_autostart_plist_and_http() -> None:
    print("5. macOS LaunchAgent plist XML 生成校验")
    plist_xml = commercial.build_macos_launchagent_plist(
        ["/Applications/外贸工作台 Pro.app/Contents/MacOS/外贸工作台Pro", "--background"],
        "/Users/demo/Library/Application Support/TradeDeskCRM/logs/launchagent.log",
    )
    check(
        "<key>RunAtLoad</key>" in plist_xml
        and "<true/>" in plist_xml
        and "--background" in plist_xml
        and "com.duowei.tradedesk.crm" in plist_xml,
        "LaunchAgent plist 包含 RunAtLoad 与 --background 静默参数",
    )

    print("6. 实时提醒 HTTP 接口联调测试 (/api/notifications/*)")
    port = _free_port()
    srv = app._QuietHTTPServer(("127.0.0.1", port), app.Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    base_url = f"http://127.0.0.1:{port}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def get_j(path: str) -> dict:
        with opener.open(base_url + path, timeout=3) as r:
            return json.loads(r.read().decode("utf-8"))

    def post_j(path: str, payload: dict) -> dict:
        req = urllib.request.Request(
            base_url + path,
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with opener.open(req, timeout=3) as r:
            return json.loads(r.read().decode("utf-8"))

    try:
        fd0 = get_j("/api/notifications/feed?since_id=0&limit=20")
        check(fd0.get("ok") is True and fd0.get("max_id", 0) >= 1, f"GET /api/notifications/feed 返回历史条目 (max_id={fd0.get('max_id')})")
        cursor_before = int(fd0.get("max_id") or 0)

        notifier._MOCK_LOG.clear()
        tst = post_j("/api/notifications/test", {})
        check(tst.get("ok") is True and (tst.get("item") or {}).get("id", 0) > cursor_before, "POST /api/notifications/test 生成新通知卡片")
        check(len(notifier._MOCK_LOG) == 1, "POST /api/notifications/test 同步触发原生系统弹窗")

        fd1 = get_j(f"/api/notifications/feed?since_id={cursor_before}&limit=20")
        check(len(fd1.get("new_items") or []) >= 1, "增量 since_id 精准返回刚触发的测试弹窗条目")

        sv = post_j("/api/notifications/settings", {"poll_seconds": 15, "quiet_start": "23:00", "quiet_end": "07:30"})
        check(sv.get("ok") is True and (sv.get("settings") or {}).get("poll_seconds") == 15, "POST /api/notifications/settings 持久化轮询间隔与免打扰时段")

        rd = post_j("/api/notifications/read", {"all": True})
        check(rd.get("ok") is True and rd.get("unread_count") == 0, "POST /api/notifications/read all=True 清零未读计数")
    finally:
        srv.shutdown()
        srv.server_close()


def main() -> int:
    test_notification_engine()
    test_autostart_plist_and_http()
    print(f"\n汇总：PASS={PASS}, FAIL={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
