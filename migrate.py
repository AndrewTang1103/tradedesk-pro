# -*- coding: utf-8 -*-
"""从原 CustomerManager 系统只读导入核心 CRM 数据（客户 / 跟进 / 合同 / 附件 / 财务）。

源数据库以只读方式打开，绝不写回；导入采用 INSERT OR IGNORE，可重复执行。
"""
from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

from core import (ATT_DIR, DB_LOCK, connect, load_config, log, now_str,
                  safe_name, save_config)


def _rows(conn: sqlite3.Connection, table: str) -> list[dict]:
    try:
        cur = conn.execute("SELECT * FROM %s" % table)
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    except Exception:
        return []


def _pick(row: dict, *names, default=""):
    for n in names:
        v = row.get(n)
        if v not in (None, ""):
            return v
    return default


def import_legacy(path: str = "", force: bool = False) -> dict:
    cfg = load_config()
    if cfg.get("legacy_imported") and not force:
        return {"skipped": True, "message": "已从原系统导入过，如需重跑请点“重新导入”"}
    src = Path(path or cfg.get("legacy_db", ""))
    if not src.exists():
        return {"ok": False, "message": "找不到原系统数据库：%s" % src}
    result = {"ok": True, "customers": 0, "follow_ups": 0, "contracts": 0,
              "contract_files": 0, "finance": 0, "message": ""}
    try:
        old = sqlite3.connect("file:%s?mode=ro" % src.as_posix(), uri=True)
    except Exception as e:
        return {"ok": False, "message": "打开原系统数据库失败：%s" % e}

    legacy_dir = ATT_DIR / "legacy"
    legacy_dir.mkdir(parents=True, exist_ok=True)
    try:
        with DB_LOCK, connect() as c:
            if force:
                # 台账类数据只由导入产生，重导时先清空，避免重复行；
                # 客户的 INSERT OR IGNORE 本身可重复执行。
                for t in ("contracts", "contract_files", "finance"):
                    c.execute("DELETE FROM %s" % t)
                c.execute("DELETE FROM follow_ups WHERE customer_id IN "
                          "(SELECT id FROM customers WHERE source='legacy')")
            # 客户
            idmap = {}
            for r in _rows(old, "customers"):
                name = str(_pick(r, "company_name", "name", default="")).strip()
                if not name:
                    continue
                email_addr = str(_pick(r, "email", default=""))
                phone = str(_pick(r, "phone", "mobile", default=""))
                cur = c.execute(
                    "INSERT OR IGNORE INTO customers(company_name,contact_person,email,"
                    "phone,mobile,address,position,country,status,source,notes,"
                    "created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (name, str(_pick(r, "contact_person", default="")), email_addr,
                     phone, str(_pick(r, "mobile", default="")),
                     str(_pick(r, "address", default="")),
                     str(_pick(r, "position", default="")),
                     str(_pick(r, "country", default="")),
                     str(_pick(r, "status", default="active")), "legacy",
                     str(_pick(r, "notes", default="")),
                     str(_pick(r, "created_at", default=now_str()))))
                if cur.rowcount:
                    result["customers"] += 1
                row = c.execute("SELECT id FROM customers WHERE company_name=?",
                                (name,)).fetchone()
                if row:
                    idmap[r.get("id")] = row[0]

            # 跟进记录
            for r in _rows(old, "customer_follow_ups"):
                cid = idmap.get(r.get("customer_id"))
                if not cid:
                    continue
                c.execute("INSERT INTO follow_ups(customer_id,follow_up_time,method,"
                          "content,next_follow_up_time,created_at) VALUES(?,?,?,?,?,?)",
                          (cid, str(_pick(r, "follow_up_time", default=now_str())),
                           str(_pick(r, "method", default="")),
                           str(_pick(r, "content", default="")),
                           str(_pick(r, "next_follow_up_time", default="")),
                           str(_pick(r, "created_at", default=now_str()))))
                result["follow_ups"] += 1

            # 合同 + 合同附件
            cid_map_contract = {}
            for r in _rows(old, "contracts"):
                title = str(_pick(r, "title", "contract_name", default="合同"))
                party = str(_pick(r, "party_b", "party_a", "company_name", default=""))
                cust = c.execute("SELECT id FROM customers WHERE company_name=?",
                                 (party,)).fetchone() if party else None
                cur = c.execute(
                    "INSERT INTO contracts(customer_id,contract_number,title,amount,"
                    "signing_date,remarks,created_at) VALUES(?,?,?,?,?,?,?)",
                    (cust[0] if cust else None,
                     str(_pick(r, "contract_number", default="")), title,
                     float(_pick(r, "amount", "total_amount", default=0) or 0),
                     str(_pick(r, "signing_date", default="")),
                     str(_pick(r, "remarks", "notes", default="")), now_str()))
                result["contracts"] += 1
                cid_map_contract[r.get("id")] = cur.lastrowid

            for r in _rows(old, "contract_attachments"):
                src_file = Path(str(_pick(r, "file_path", default="")))
                name = safe_name(str(_pick(r, "file_name", default=src_file.name)))
                if not src_file.is_absolute():
                    src_file = src.parent / src_file
                if not src_file.exists():
                    continue
                dest = legacy_dir / ("%s_%s" % (r.get("id") or "", name))
                try:
                    shutil.copy2(src_file, dest)
                except Exception as e:
                    log("WARN", "历史合同附件复制失败 %s: %s" % (name, e))
                    continue
                c.execute("INSERT INTO contract_files(contract_id,file_name,file_path,"
                          "size,created_at) VALUES(?,?,?,?,?)",
                          (cid_map_contract.get(r.get("contract_id")), name,
                           str(dest), dest.stat().st_size, now_str()))
                result["contract_files"] += 1

            # 财务记录
            for r in _rows(old, "finance"):
                comp = str(_pick(r, "company_name", default=""))
                cust = c.execute("SELECT id FROM customers WHERE company_name=?",
                                 (comp,)).fetchone() if comp else None
                c.execute("INSERT INTO finance(customer_id,company_name,amount,cost,"
                          "profit,date,description,created_at) VALUES(?,?,?,?,?,?,?,?)",
                          (cust[0] if cust else None, comp,
                           float(_pick(r, "amount", default=0) or 0),
                           float(_pick(r, "cost", default=0) or 0),
                           float(_pick(r, "profit", default=0) or 0),
                           str(_pick(r, "transaction_date", "date", "due_date",
                                     default="")),
                           str(_pick(r, "description", "notes", default="")),
                           now_str()))
                result["finance"] += 1
    except Exception as e:
        result["ok"] = False
        result["message"] = "导入失败：%s" % e
        log("ERROR", "原 CRM 数据导入失败：%s" % e)
        return result
    finally:
        old.close()

    cfg["legacy_imported"] = True
    save_config(cfg)
    result["message"] = ("已从原系统导入：客户 %d、跟进 %d、合同 %d、合同附件 %d、财务 %d"
                         % (result["customers"], result["follow_ups"],
                            result["contracts"], result["contract_files"],
                            result["finance"]))
    log("INFO", result["message"])
    return result
