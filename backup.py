# -*- coding: utf-8 -*-
"""数据备份与恢复：防遗失 + 防盗。

设计目标（对应需求「不希望有任何文件遗失或者被盗窃」）：
  1) 防遗失：定时自动备份 + 手动一键备份 + 保留多份 + 可镜像到第二位置（如 OneDrive / 移动硬盘）
            + 每次备份后立即校验 + 提供校验与恢复入口。
  2) 防盗：备份包可选「分块 DPAPI 加密」，只能在本机当前 Windows 用户下解密，
          文件被拷到 U 盘或云盘也无法读取；同时 UI 明确提示增强建议（BitLocker / 强密码）。

一致性：数据库用 sqlite3 backup API 取快照（WAL 下也一致），不直接复制文件。
完整性：每个包附 sidecar manifest（sha256 / 文件数 / 字节数 / 表行数），可随时校验。
恢复：解压到新目录（不覆盖正在使用的数据），校验通过后由用户决定何时切换。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import struct
import tempfile
import threading
import time
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

from core import (BASE, CONFIG_PATH, DATA, DB_PATH, SECRET_PATH, connect,
                  dpapi_protect_bytes, dpapi_unprotect_bytes, get_state,
                  load_config, now_str, set_state)

BACKUP_DIR = DATA / "backups"
BACKUP_DIR.mkdir(parents=True, exist_ok=True)

NAME_PREFIX = "InquiryCRM-backup-"
MAGIC = b"ICRMBK1\x00"
CHUNK_SIZE = 32 * 1024 * 1024          # 32MB 一块，控制加密内存峰值
# 需要纳入备份的数据目录（排除 backups 自身与临时目录）
DATA_DIRS = ["attachments", "eml", "documents", "project_docs"]
COUNT_TABLES = ["inquiries", "customers", "todos", "documents", "attachments",
                "contracts", "finance", "follow_ups", "activities", "projects",
                "project_nodes", "sent_mails"]
_LOCK = threading.RLock()


# ------------------------------------------------------------------ 工具

def _audit(msg: str) -> None:
    """备份写在 DB 事务之外，这里直接落文件日志，避免 WAL 写锁互等。"""
    try:
        from core import LOG_DIR
        with open(LOG_DIR / ("app-%s.log" % datetime.now().strftime("%Y%m")),
                  "a", encoding="utf-8") as f:
            f.write("%s [INFO] %s\n" % (now_str(), msg))
    except Exception:
        pass


def _sha256_file(p: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def _db_snapshot(dest: Path) -> None:
    """用 sqlite3 在线备份 API 取一致性快照（含 WAL 中已提交事务）。"""
    src = sqlite3.connect(str(DB_PATH), timeout=30)
    try:
        dst = sqlite3.connect(str(dest))
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()


def _table_counts(db: Path) -> dict:
    out = {}
    try:
        c = sqlite3.connect("file:%s?mode=ro" % db.as_posix(), uri=True)
        try:
            for t in COUNT_TABLES:
                try:
                    out[t] = c.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
                except Exception:
                    pass
        finally:
            c.close()
    except Exception:
        pass
    return out


def _cfg() -> dict:
    b = load_config().get("backup") or {}
    return {
        "enabled": bool(b.get("enabled", True)),
        "interval_hours": max(1, int(b.get("interval_hours", 24) or 24)),
        "full_every_days": max(1, int(b.get("full_every_days", 7) or 7)),
        "keep": max(1, min(200, int(b.get("keep", 7) or 7))),
        "keep_full": max(1, min(60, int(b.get("keep_full", 4) or 4))),
        "dest_dir": str(b.get("dest_dir") or "").strip(),
        "mirror_dir": str(b.get("mirror_dir") or "").strip(),
        "encrypt": bool(b.get("encrypt", False)),
        "include_secrets": bool(b.get("include_secrets", True)),
    }


def _dest() -> Path:
    d = _cfg()["dest_dir"]
    p = Path(d).expanduser() if d else BACKUP_DIR
    p.mkdir(parents=True, exist_ok=True)
    return p


# ------------------------------------------------------------------ 加密容器

def _encrypt_file(src: Path, dst: Path, header_extra: dict) -> dict:
    """把 zip 分块 DPAPI 加密成 .icrmbak；返回 header（供 sidecar 使用）。"""
    size = src.stat().st_size
    chunks = (size + CHUNK_SIZE - 1) // CHUNK_SIZE
    header = dict(header_extra)
    header.update({"format": "ICRMBK1", "chunk_size": CHUNK_SIZE,
                   "chunks": chunks, "size": size, "encrypted": True,
                   "note": "DPAPI 加密：只能在本机当前 Windows 用户下解密"})
    hb = json.dumps(header, ensure_ascii=False).encode("utf-8")
    with open(src, "rb") as fin, open(dst, "wb") as fout:
        fout.write(MAGIC)
        fout.write(struct.pack("!I", len(hb)))
        fout.write(hb)
        for _ in range(chunks):
            raw = fin.read(CHUNK_SIZE)
            if not raw:
                break
            blob = dpapi_protect_bytes(raw)
            fout.write(struct.pack("!I", len(blob)))
            fout.write(blob)
    return header


def _decrypt_to(src: Path, dst: Path) -> dict:
    """解密 .icrmbak 到临时 zip；返回 header。"""
    try:
        with open(src, "rb") as f:
            if f.read(8) != MAGIC:
                raise RuntimeError("不是本程序的加密备份文件")
            (hlen,) = struct.unpack("!I", f.read(4))
            if hlen <= 0 or hlen > 1024 * 1024:
                raise RuntimeError("备份文件头已损坏")
            header = json.loads(f.read(hlen).decode("utf-8"))
            with open(dst, "wb") as out:
                for _ in range(int(header.get("chunks", 0))):
                    (blen,) = struct.unpack("!I", f.read(4))
                    blob = f.read(blen)
                    if len(blob) != blen:
                        raise RuntimeError("备份文件不完整（可能复制中断或被截断）")
                    out.write(dpapi_unprotect_bytes(blob))
        return header
    except RuntimeError:
        raise
    except Exception as e:
        raise RuntimeError("备份文件已损坏或格式不正确：%s" % str(e)[:80])


# ------------------------------------------------------------------ 备份

def _collect_files(root: Path, rel_base: str, records: list, skipped: list) -> None:
    if not root.exists():
        return
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = rel_base + "/" + p.relative_to(root).as_posix()
        if "/backups/" in ("/" + rel) or rel.startswith("data/backups"):
            continue
        try:
            records.append((rel, p))
        except Exception as e:
            skipped.append("%s（%s）" % (rel, e))


def run_backup(trigger: str = "manual", note: str = "", mode: str = "auto") -> dict:
    """执行一次备份。

    mode:
      full  = 完整备份（数据库 + 全部附件/邮件/文档），周级或手动
      db    = 轻量备份（仅数据库 + 配置 + 凭据），日级，秒级完成
      auto  = 按 full_every_days 自动决定
    """
    with _LOCK:
        t0 = time.time()
        cfg = _cfg()
        if mode == "auto":
            last_full = get_state("last_full_backup_at")
            need_full = True
            if last_full:
                try:
                    dt = datetime.strptime(last_full, "%Y-%m-%d %H:%M:%S")
                    need_full = datetime.now() - dt >= timedelta(days=cfg["full_every_days"])
                except Exception:
                    need_full = True
            mode = "full" if need_full else "db"
        mode = "full" if mode == "full" else "db"
        dest = _dest()
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        base = "%s%s-%s" % (NAME_PREFIX, stamp, mode)
        tmpdir = Path(tempfile.mkdtemp(prefix="icrm-bk-"))
        try:
            snap_db = tmpdir / "inquiries.db"
            _db_snapshot(snap_db)
            records: list = []
            skipped: list = []
            if mode == "full":
                for d in DATA_DIRS:
                    _collect_files(DATA / d, "data/" + d, records, skipped)
            extras: list = []
            if CONFIG_PATH.exists():
                extras.append(("config.json", CONFIG_PATH))
            if cfg["include_secrets"] and SECRET_PATH.exists():
                extras.append(("secrets.bin", SECRET_PATH))

            manifest = {
                "app": "InquiryCRM",
                "created_at": now_str(),
                "trigger": trigger,
                "mode": mode,
                "note": note,
                "db_file": "data/inquiries.db",
                "counts": _table_counts(snap_db),
                "data_files": len(records),
                "data_bytes": sum(p.stat().st_size for _, p in records),
                "include_secrets": cfg["include_secrets"],
                "skipped": skipped[:50],
            }

            zip_path = tmpdir / (base + ".zip")
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED,
                                 compresslevel=6) as z:
                z.write(snap_db, "data/inquiries.db")
                for rel, p in records:
                    try:
                        z.write(p, rel)
                    except Exception as e:
                        skipped.append("%s（%s）" % (rel, e))
                for rel, p in extras:
                    try:
                        z.write(p, rel)
                    except Exception as e:
                        skipped.append("%s（%s）" % (rel, e))
                manifest["skipped"] = skipped[:50]
                z.writestr("manifest.json",
                           json.dumps(manifest, ensure_ascii=False, indent=2))
            sha = _sha256_file(zip_path)
            size = zip_path.stat().st_size

            # 加密或原样落盘
            if cfg["encrypt"]:
                final = dest / (base + ".icrmbak")
                part = final.with_suffix(final.suffix + ".part")
                header = _encrypt_file(zip_path, part,
                                       {"created_at": manifest["created_at"],
                                        "trigger": trigger, "mode": mode,
                                        "sha256": sha, "zip_size": size,
                                        "counts": manifest["counts"],
                                        "data_files": manifest["data_files"]})
                part.replace(final)
                header["sha256"] = sha
                side = header
            else:
                final = dest / (base + ".zip")
                shutil.move(str(zip_path), str(final))
                side = {"format": "ZIP", "created_at": manifest["created_at"],
                        "trigger": trigger, "mode": mode, "sha256": sha,
                        "size": size, "encrypted": False,
                        "counts": manifest["counts"],
                        "data_files": manifest["data_files"],
                        "include_secrets": manifest["include_secrets"]}
            side.update({"file": final.name, "bytes": final.stat().st_size,
                         "skipped": len(skipped)})
            (dest / (base + ".json")).write_text(
                json.dumps(side, ensure_ascii=False, indent=2), encoding="utf-8")

            # 立即校验（备份了但恢复不了 = 没备份）
            verified = False
            verify_msg = ""
            try:
                v = verify_backup(final.name)
                verified = bool(v.get("ok"))
                verify_msg = v.get("message", "")
            except Exception as e:
                verify_msg = "校验异常：%s" % e

            # 镜像副本
            mirror = ""
            if cfg["mirror_dir"]:
                try:
                    md = Path(cfg["mirror_dir"]).expanduser()
                    md.mkdir(parents=True, exist_ok=True)
                    for f in (final, dest / (base + ".json")):
                        shutil.copy2(f, md / f.name)
                    mirror = str(md)
                except Exception as e:
                    _audit("镜像副本写入失败：%s" % e)

            pruned = _prune(dest, cfg["keep"], cfg["keep_full"])
            set_state("last_backup_at", now_str())
            set_state("last_backup_file", final.name)
            set_state("last_backup_mode", mode)
            set_state("last_backup_ok", "1" if verified else "0")
            set_state("last_backup_note", verify_msg[:300])
            if mode == "full":
                set_state("last_full_backup_at", now_str())
            _audit("备份完成 %s（%s/%s，%.1f MB，%d 个数据文件，加密=%s，校验=%s，耗时 %.1fs）" %
                   (final.name, trigger, mode, final.stat().st_size / 1048576,
                    len(records), "是" if cfg["encrypt"] else "否",
                    "通过" if verified else "未通过", time.time() - t0))
            return {"ok": True, "file": final.name, "path": str(final),
                    "size": final.stat().st_size, "files": len(records),
                    "mode": mode,
                    "sha256": sha, "encrypted": cfg["encrypt"],
                    "verified": verified, "verify_message": verify_msg,
                    "mirror": mirror, "pruned": pruned,
                    "skipped": skipped[:20], "seconds": round(time.time() - t0, 1),
                    "message": "备份完成（%s，%.1f MB，%s）" % (
                        final.name, final.stat().st_size / 1048576,
                        "已校验通过" if verified else "校验未通过，请查看日志")}
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)


def _prune(dest: Path, keep_db: int, keep_full: int = 4) -> int:
    """按类型分组保留：轻量备份留 keep_db 份、完整备份留 keep_full 份。

    只清理本程序命名模式的文件，且同时删除对应 sidecar。
    """
    groups = {"db": [], "full": []}
    for p in dest.iterdir() if dest.exists() else []:
        if not p.is_file() or not p.name.startswith(NAME_PREFIX):
            continue
        if p.suffix not in (".zip", ".icrmbak"):
            continue
        key = "full" if "-full." in p.name else "db"
        groups[key].append(p)
    removed = 0
    for key, limit in (("db", keep_db), ("full", keep_full)):
        items = sorted(groups[key], key=lambda p: p.stat().st_mtime, reverse=True)
        for p in items[limit:]:
            try:
                p.unlink()
                side = p.with_suffix(".json")
                if side.exists():
                    side.unlink()
                removed += 1
            except Exception:
                pass
    return removed


# ------------------------------------------------------------------ 校验 / 列表 / 恢复

def _sidecar(f: Path) -> dict:
    p = f.with_suffix(".json")
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def list_backups() -> dict:
    cfg = _cfg()
    dest = _dest()
    items = []
    for p in sorted(dest.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True) \
            if dest.exists() else []:
        if not p.is_file() or not p.name.startswith(NAME_PREFIX):
            continue
        if p.suffix not in (".zip", ".icrmbak"):
            continue
        side = _sidecar(p)
        items.append({
            "file": p.name, "size": p.stat().st_size,
            "mtime": datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
            "encrypted": p.suffix == ".icrmbak",
            "mode": "full" if "-full." in p.name else "db",
            "sha256": side.get("sha256", ""),
            "counts": side.get("counts", {}),
            "data_files": side.get("data_files"),
            "trigger": side.get("trigger", ""),
        })
    last = get_state("last_backup_at")
    overdue = True
    hours = None
    if last:
        try:
            dt = datetime.strptime(last, "%Y-%m-%d %H:%M:%S")
            hours = round((datetime.now() - dt).total_seconds() / 3600, 1)
            overdue = hours > cfg["interval_hours"] * 1.5
        except Exception:
            pass
    return {"ok": True, "items": items, "total": len(items),
            "total_size": sum(x["size"] for x in items),
            "db_count": sum(1 for x in items if x["mode"] == "db"),
            "full_count": sum(1 for x in items if x["mode"] == "full"),
            "dir": str(dest), "mirror_dir": cfg["mirror_dir"],
            "last_at": last, "last_hours": hours, "overdue": overdue,
            "last_full_at": get_state("last_full_backup_at"),
            "last_mode": get_state("last_backup_mode"),
            "last_ok": get_state("last_backup_ok") == "1",
            "last_note": get_state("last_backup_note"),
            "config": cfg}


def verify_backup(name: str) -> dict:
    """完整校验：容器/zip 完整性 + sha256 + manifest + 数据库可读性。"""
    dest = _dest()
    f = dest / Path(name).name
    if not f.exists():
        return {"ok": False, "message": "备份文件不存在"}
    side = _sidecar(f)
    tmpdir = Path(tempfile.mkdtemp(prefix="icrm-vf-"))
    try:
        if f.suffix == ".icrmbak":
            zip_path = tmpdir / "restore.zip"
            header = _decrypt_to(f, zip_path)
        else:
            zip_path = f
            header = side
        expect = header.get("sha256") or side.get("sha256")
        sha = _sha256_file(zip_path)
        if expect and sha != expect:
            return {"ok": False, "message": "sha256 不匹配，文件可能已损坏",
                    "expect": expect, "actual": sha}
        with zipfile.ZipFile(zip_path) as z:
            bad = z.testzip()
            if bad:
                return {"ok": False, "message": "压缩包内含损坏条目：%s" % bad}
            names = set(z.namelist())
            if "manifest.json" not in names or "data/inquiries.db" not in names:
                return {"ok": False, "message": "备份结构不完整（缺少数据库或清单）"}
            manifest = json.loads(z.read("manifest.json").decode("utf-8"))
            db_tmp = tmpdir / "check.db"
            with z.open("data/inquiries.db") as src, open(db_tmp, "wb") as out:
                shutil.copyfileobj(src, out)
            c = sqlite3.connect("file:%s?mode=ro" % db_tmp.as_posix(), uri=True)
            try:
                integrity = c.execute("PRAGMA integrity_check").fetchone()[0]
                counts = {}
                for t in COUNT_TABLES:
                    try:
                        counts[t] = c.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
                    except Exception:
                        pass
            finally:
                c.close()
        if integrity != "ok":
            return {"ok": False, "message": "数据库完整性检查未通过：%s" % integrity}
        data_files = len([n for n in names if n.startswith("data/")
                          and not n.endswith("/")]) - 1
        return {"ok": True, "message": "校验通过（数据库完整，%d 个数据文件，%d 条询盘）" %
                (max(0, data_files), counts.get("inquiries", 0)),
                "sha256": sha, "counts": counts, "manifest": manifest,
                "encrypted": f.suffix == ".icrmbak"}
    except RuntimeError as e:
        return {"ok": False, "message": str(e)}
    except Exception as e:
        return {"ok": False, "message": "校验失败：%s" % e}
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def _safe_extract(z: zipfile.ZipFile, target: Path) -> int:
    base = target.resolve()
    n = 0
    for info in z.infolist():
        if info.is_dir():
            continue
        dest = (target / info.filename).resolve()
        if base not in dest.parents and dest != base:
            raise RuntimeError("备份包含非法路径：%s" % info.filename)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with z.open(info) as src, open(dest, "wb") as out:
            shutil.copyfileobj(src, out)
        n += 1
    return n


def restore_backup(name: str) -> dict:
    """把备份解压到新目录，不覆盖正在使用的数据。

    恢复后需要手动切换（文档与界面均会给出明确步骤），避免运行中替换数据库。
    """
    dest = _dest()
    f = dest / Path(name).name
    if not f.exists():
        return {"ok": False, "message": "备份文件不存在"}
    v = verify_backup(name)
    if not v.get("ok"):
        return {"ok": False, "message": "恢复前校验未通过：%s" % v.get("message")}
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = DATA / ("restore-%s" % stamp)
    target.mkdir(parents=True, exist_ok=True)
    tmpdir = Path(tempfile.mkdtemp(prefix="icrm-rs-"))
    try:
        if f.suffix == ".icrmbak":
            zip_path = tmpdir / "restore.zip"
            _decrypt_to(f, zip_path)
        else:
            zip_path = f
        with zipfile.ZipFile(zip_path) as z:
            count = _safe_extract(z, target)
        db = target / "data" / "inquiries.db"
        ok_db = False
        if db.exists():
            c = sqlite3.connect("file:%s?mode=ro" % db.as_posix(), uri=True)
            try:
                ok_db = c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            finally:
                c.close()
        _audit("从备份 %s 恢复到 %s（%d 个文件，数据库=%s）" %
               (f.name, target, count, "正常" if ok_db else "异常"))
        return {"ok": True, "target": str(target), "files": count,
                "db_ok": ok_db,
                "message": "已恢复到 %s（%d 个文件）。关闭程序后，用它替换 data 目录即可完成切换。"
                           % (target.name, count)}
    except Exception as e:
        return {"ok": False, "message": "恢复失败：%s" % e}
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def delete_backup(name: str) -> dict:
    dest = _dest()
    f = dest / Path(name).name
    if not f.exists() or not f.name.startswith(NAME_PREFIX):
        return {"ok": False, "message": "备份不存在或不允许删除"}
    try:
        f.unlink()
        side = f.with_suffix(".json")
        if side.exists():
            side.unlink()
        _audit("删除备份 %s" % f.name)
        return {"ok": True, "message": "已删除 %s" % f.name}
    except Exception as e:
        return {"ok": False, "message": "删除失败：%s" % e}


# ------------------------------------------------------------------ 调度

def backup_scheduler(stop_event: threading.Event) -> None:
    """启动后检查一次，之后每 30 分钟判断是否到期；到期才备份，避免频繁占用 IO。"""
    stop_event.wait(45)
    while not stop_event.is_set():
        try:
            cfg = _cfg()
            if cfg["enabled"]:
                last = get_state("last_backup_at")
                due = True
                if last:
                    try:
                        dt = datetime.strptime(last, "%Y-%m-%d %H:%M:%S")
                        due = datetime.now() - dt >= timedelta(hours=cfg["interval_hours"])
                    except Exception:
                        due = True
                if due:
                    run_backup(trigger="auto")
        except Exception as e:
            _audit("自动备份失败：%s" % e)
        stop_event.wait(1800)


def status() -> dict:
    b = list_backups()
    b["scheduler"] = "运行中"
    return b
