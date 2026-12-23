# -*- coding: utf-8 -*-
"""v7.2.6 回归测试：
1. entity.merge_customers 无损保留双方多联系人 + 全表迁移（含 deals/visits/quotations/ship_tracks）+ log_id + undo_merge 回滚
2. cust_clean.delete_customers 软删除 + impact 扩展 + reassign_to 覆盖新表与联系人防重
3. launcher 托盘图标规范化、退出确认逻辑与关闭隐藏契约
4. web/earth.js 高清防堆叠契约 + web/crm_cards.js 合并/删除/多联系人 UI 契约
"""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = ""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {name}")
    else:
        FAIL += 1
        print(f"  [FAIL] {name}" + (f" -> {detail}" if detail else ""))


def make_test_db(path: Path):
    c = sqlite3.connect(str(path))
    c.row_factory = sqlite3.Row
    c.executescript("""
    CREATE TABLE customers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        company_name TEXT DEFAULT '',
        contact_person TEXT DEFAULT '',
        email TEXT DEFAULT '',
        phone TEXT DEFAULT '',
        mobile TEXT DEFAULT '',
        position TEXT DEFAULT '',
        website TEXT DEFAULT '',
        country TEXT DEFAULT '',
        notes TEXT DEFAULT '',
        status TEXT DEFAULT 'active',
        merged_into INTEGER,
        merged_names TEXT DEFAULT '',
        entity_type TEXT DEFAULT 'buyer',
        inquiry_count INTEGER DEFAULT 0,
        created_at TEXT DEFAULT '2026-12-01 10:00:00',
        deleted_at TEXT DEFAULT '',
        deleted_reason TEXT DEFAULT ''
    );
    CREATE TABLE customer_profiles (
        customer_id INTEGER PRIMARY KEY,
        website TEXT DEFAULT '', industry TEXT DEFAULT '', company_size TEXT DEFAULT '',
        business_type TEXT DEFAULT '', purchase_pattern TEXT DEFAULT '', source_channel TEXT DEFAULT '',
        credit_note TEXT DEFAULT '', risk_level TEXT DEFAULT 'normal', background TEXT DEFAULT '',
        verify_summary TEXT DEFAULT '', updated_at TEXT DEFAULT ''
    );
    CREATE TABLE entity_aliases (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        entity_type TEXT, entity_id INTEGER, alias TEXT, alias_norm TEXT,
        source TEXT, confidence REAL, created_at TEXT,
        UNIQUE(entity_type, entity_id, alias_norm)
    );
    CREATE TABLE entity_merge_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        winner_id INTEGER, loser_id INTEGER, decision TEXT,
        evidence_json TEXT, loser_snapshot TEXT, operator TEXT,
        created_at TEXT, undone INTEGER DEFAULT 0, undo_at TEXT DEFAULT ''
    );
    CREATE TABLE activities (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        customer_id INTEGER, ts TEXT, kind TEXT DEFAULT 'note',
        ref_type TEXT DEFAULT '', ref_id INTEGER,
        title TEXT DEFAULT '', summary TEXT DEFAULT '', actor TEXT DEFAULT '',
        created_at TEXT
    );
    CREATE TABLE inquiries (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER, subject TEXT DEFAULT '');
    CREATE TABLE follow_ups (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER, content TEXT DEFAULT '');
    CREATE TABLE todos (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER, status TEXT DEFAULT 'open', title TEXT DEFAULT '');
    CREATE TABLE contracts (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER, title TEXT DEFAULT '');
    CREATE TABLE pay_contracts (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER, deleted_at TEXT DEFAULT '');
    CREATE TABLE finance (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER, amount REAL DEFAULT 0);
    CREATE TABLE projects (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER, name TEXT DEFAULT '');
    CREATE TABLE documents (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER, deleted_at TEXT DEFAULT '');
    CREATE TABLE quotations (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER, deleted_at TEXT DEFAULT '');
    CREATE TABLE ship_tracks (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER, bl_no TEXT DEFAULT '');
    CREATE TABLE ship_uploads (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER, file_name TEXT DEFAULT '');
    CREATE TABLE customer_visits (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER, deleted_at TEXT DEFAULT '');
    CREATE TABLE deals (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER, deleted_at TEXT DEFAULT '');
    CREATE TABLE samples (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER, title TEXT DEFAULT '');
    CREATE TABLE file_index (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER, path TEXT DEFAULT '');
    CREATE TABLE ws_notes (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER, body TEXT DEFAULT '');
    CREATE TABLE pool_logs (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER, action TEXT DEFAULT '');
    """)
    c.commit()
    return c


def test_merge_and_undo():
    print("== 1. entity.merge_customers 多联系人保留与全表迁移 ==")
    import entity
    import cust_intake

    with tempfile.TemporaryDirectory() as td:
        c = make_test_db(Path(td) / "test.db")
        try:
            cust_intake.ensure(c)
            c.execute(
                "INSERT INTO customers(id,company_name,contact_person,email,phone,country,notes) "
                "VALUES(1,'Obeikan','Abdul Haq Mohammed','abdul.haq@obeikan.com.sa','+966501111111','沙特','主档案备注')"
            )
            c.execute(
                "INSERT INTO customers(id,company_name,contact_person,email,phone,country,notes) "
                "VALUES(9,'Ogc','Mirza Arif','m.arif@ogc.com.sa','+966502222222','沙特','子公司采购对接')"
            )
            c.execute("INSERT INTO inquiries(customer_id,subject) VALUES(9,'RFQ sandwich panel')")
            c.execute("INSERT INTO todos(customer_id,title) VALUES(9,'Follow up Mirza')")
            c.execute("INSERT INTO quotations(customer_id) VALUES(9)")
            c.execute("INSERT INTO ship_tracks(customer_id,bl_no) VALUES(9,'800610346587')")
            c.execute("INSERT INTO customer_visits(customer_id) VALUES(9)")
            c.execute("INSERT INTO deals(customer_id) VALUES(9)")
            c.commit()

            prev = entity.merge_preview(c, 1, 9)
            check("merge_preview 成功", prev.get("ok") is True)
            check(
                "merge_preview 标记联系人 preserve_contact",
                any(x.get("field") == "联系人" and x.get("preserve_contact") for x in prev.get("conflicts", [])),
                str(prev.get("conflicts")),
            )
            moved_labels = {x["table"] for x in prev.get("moves", [])}
            check(
                "merge_preview 统计到 v7 新表",
                {"quotations", "ship_tracks", "customer_visits", "deals"}.issubset(moved_labels),
                str(moved_labels),
            )

            res = entity.merge_customers(c, 1, 9, force_winner=1, reason="同一集团两家对接人")
            c.commit()
            check("merge_customers 返回 ok 与 log_id", res.get("ok") is True and bool(res.get("log_id")), str(res))

            contacts = [dict(r) for r in c.execute("SELECT name,email,source FROM customer_contacts WHERE customer_id=1 ORDER BY id")]
            names = {x["name"] for x in contacts}
            emails = {x["email"] for x in contacts}
            check(
                "合并后两位联系人均保留",
                {"Abdul Haq Mohammed", "Mirza Arif"}.issubset(names) and {"abdul.haq@obeikan.com.sa", "m.arif@ogc.com.sa"}.issubset(emails),
                str(contacts),
            )
            for tbl in ("inquiries", "todos", "quotations", "ship_tracks", "customer_visits", "deals"):
                cnt = c.execute(f"SELECT COUNT(*) FROM {tbl} WHERE customer_id=1").fetchone()[0]
                check(f"{tbl} 记录完整迁至主客户", cnt == 1, f"got {cnt}")

            w_notes = c.execute("SELECT notes FROM customers WHERE id=1").fetchone()[0]
            check("备注合并保留双方内容", "主档案备注" in w_notes and "子公司采购对接" in w_notes, repr(w_notes))

            undo_res = entity.undo_merge(c, int(res["log_id"]))
            c.commit()
            check("undo_merge 成功回滚", undo_res.get("ok") is True, str(undo_res))
            check(
                "回滚后 Ogc 恢复 active 且 ship_tracks 回到 #9",
                c.execute("SELECT status FROM customers WHERE id=9").fetchone()[0] == "active"
                and c.execute("SELECT customer_id FROM ship_tracks WHERE bl_no='800610346587'").fetchone()[0] == 9,
            )
            check(
                "回滚后临时 merged_contact 已清理",
                c.execute("SELECT COUNT(*) FROM customer_contacts WHERE customer_id=1 AND email='m.arif@ogc.com.sa'").fetchone()[0] == 0,
            )
        finally:
            c.close()


def test_cust_clean():
    print("== 2. cust_clean 影响面与软删除/转移 ==")
    import core
    import cust_clean
    import cust_intake

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        dbp = Path(td) / "clean.db"
        c = make_test_db(dbp)
        cust_intake.ensure(c)
        c.execute("INSERT INTO customers(id,company_name,email) VALUES(1,'Keep Co','a@co.com')")
        c.execute("INSERT INTO customers(id,company_name,email) VALUES(2,'Del Co','b@co.com')")
        c.execute("INSERT INTO quotations(customer_id) VALUES(2)")
        c.execute("INSERT INTO deals(customer_id) VALUES(2)")
        c.execute("INSERT INTO customer_visits(customer_id) VALUES(2)")
        c.execute("INSERT INTO ship_tracks(customer_id,bl_no) VALUES(2,'BL123')")
        c.execute("INSERT INTO customer_contacts(customer_id,name,email,source,created_at) VALUES(2,'Bob','b@co.com','mail','2026-12-01')")
        c.commit()
        imp = cust_clean.impact(c, 2)
        c.close()
        check("impact 含 quotations/deals/visits/ship_tracks", imp["quotations"] == 1 and imp["deals"] == 1 and imp["visits"] == 1 and imp["ship_tracks"] == 1, str(imp))

        orig_db = core.DB_PATH
        try:
            core.DB_PATH = dbp
            r = cust_clean.delete_customers({"ids": [2], "reassign_to": 1, "confirm": True, "reason": "duplicate"})
            check("delete_customers 软删除并转移成功", r.get("ok") is True and r.get("moved", 0) >= 5, str(r))
            cc = sqlite3.connect(str(dbp))
            check("被删客户已标 deleted_at", bool(cc.execute("SELECT deleted_at FROM customers WHERE id=2").fetchone()[0]))
            check("联系人已安全迁至 #1", cc.execute("SELECT customer_id FROM customer_contacts WHERE email='b@co.com'").fetchone()[0] == 1)
            cc.close()
        finally:
            core.DB_PATH = orig_db


def test_launcher_and_ui_contracts():
    print("== 3. launcher 托盘规范与前端契约 ==")
    import launcher

    im = launcher._tray_image()
    check("_tray_image 返回 64x64 RGBA", im is not None and im.size == (64, 64) and im.mode == "RGBA", repr(im))

    lsrc = (ROOT / "launcher.py").read_text(encoding="utf-8")
    check("launcher 包含 _confirm_quit_dialog", "def _confirm_quit_dialog(" in lsrc and "MB_TOPMOST" in lsrc)
    check("launcher _on_closing 延迟隐藏且返回 False", "threading.Timer(0.02, _hide_to_tray).start()" in lsrc and "return False" in lsrc)
    check("launcher 托盘退出经过 confirm=True", "quit_all(confirm=True)" in lsrc)

    spec_src = (ROOT / "InquiryCRM.spec").read_text(encoding="utf-8")
    check("InquiryCRM.spec 显式包含 pystray._win32", "'pystray._win32'" in spec_src)

    esrc = (ROOT / "web" / "earth.js").read_text(encoding="utf-8")
    for tok in ("useBrowserRecommendedResolution: false", "v.resolutionScale", "fxaa.enabled = true",
                "_bindLayerFallback", "VerticalOrigin.TOP", "ship_cluster", "customer_cluster", "shortShipLabel"):
        check(f"earth.js 包含 {tok}", tok in esrc)

    csrc = (ROOT / "web" / "crm_cards.js").read_text(encoding="utf-8")
    for tok in ("data-cc-merge", "data-cc-del", "c360BtnMerge", "c360BtnDel", "v7-c360-contacts-wrap", "contact_count"):
        check(f"crm_cards.js 包含 {tok}", tok in csrc)


if __name__ == "__main__":
    test_merge_and_undo()
    test_cust_clean()
    test_launcher_and_ui_contracts()
    print(f"\n结果：{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)
