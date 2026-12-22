# -*- coding: utf-8 -*-
"""存储位置：把附件/文档/回单原件放到极空间（或任意共享盘）。

分工原则（重要，别改）
----------------------
- **数据库永远在本机**：SQLite + WAL 在网络盘上的锁语义不可靠，
  多台电脑同时写会直接坏库。业务数据（客户/询盘/收款）仍在本地 SQLite。
- **文件放共享盘**：邮件原文、附件、资料库文档、收款回单原件，
  这些是「大块、只增不改」的内容，放极空间正合适，也方便其它设备调阅。
- **掉线可回退**：共享盘不可写时启动流程自动回落到本地 data/（见 core._storage_root），
  不会因为 NAS 没开就起不来。

极空间怎么接
------------
方式一（推荐，Windows/macOS 通用）：极空间「文件服务」里开启 SMB，
  Windows 映射网络驱动器（Z:）、macOS 访达「连接服务器」smb://x.x.x.x；
  然后把这里的路径填成 Z:\\InquiryCRM 或 /Volumes/极空间/InquiryCRM。
方式二：极空间开启 WebDAV 后挂载成本地磁盘，同样填挂载后的路径。
本程序不直连厂商私有 API —— 挂载盘就是最稳、最少依赖的做法。
"""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

import core
from core import (ATT_DIR, BASE, CONFIG_PATH, DATA, DB_PATH, EML_DIR, LOG_DIR,
                  load_config, save_config)

# 需要跟随存储位置走的目录（数据库不在其中，见文件头说明）
FILE_DIRS = ("attachments", "eml", "documents", "payment_imports", "project_docs")


def _cfg_root() -> str:
    try:
        cfg = load_config()
        return str(((cfg.get("storage") or {}).get("root")) or "").strip()
    except Exception:
        return ""


def _dir_size(p: Path, limit=20000) -> tuple:
    n, total, t0 = 0, 0, time.time()
    try:
        for f in p.rglob("*"):
            if f.is_file():
                n += 1
                try:
                    total += f.stat().st_size
                except Exception:
                    pass
            if n >= limit or time.time() - t0 > 3:
                break
    except Exception:
        pass
    return n, total


def info() -> dict:
    root = Path(str(DATA)).resolve()
    local = (BASE / "data").resolve()
    out = {
        "ok": True,
        "root": str(root),
        "local": str(local),
        "configured": _cfg_root(),
        "is_external": root != local,
        "db_path": str(DB_PATH),
        "dirs": {},
        "writable": False,
        "free_gb": None,
        "note": "",
    }
    try:
        probe = root / ".crm_write_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        out["writable"] = True
    except Exception as e:
        out["note"] = "当前存储不可写：%s" % str(e)[:120]
    try:
        du = shutil.disk_usage(str(root))
        out["free_gb"] = round(du.free / 1073741824.0, 1)
        out["total_gb"] = round(du.total / 1073741824.0, 1)
    except Exception:
        pass
    for name in FILE_DIRS:
        d = root / name
        n, sz = _dir_size(d)
        out["dirs"][name] = {"exists": d.exists(), "files": n,
                             "size_mb": round(sz / 1048576.0, 1)}
    if out["is_external"]:
        out["note"] = out["note"] or "文件已存放在外部存储；数据库仍保留在本机 data 目录"
    else:
        out["note"] = "文件存放在程序目录下的 data/；填一个共享盘路径即可迁到极空间"
    return out


def test(payload: dict) -> dict:
    """写一个探针文件，验证「能不能真的写进去」，顺带测一下速度。"""
    p = str(payload.get("root") or "").strip()
    if not p:
        return {"ok": False, "message": "请填写路径，例如 Z:\\InquiryCRM"}
    root = Path(p).expanduser()
    try:
        root.mkdir(parents=True, exist_ok=True)
    except Exception as e:
        return {"ok": False, "message": "路径不可用：%s" % str(e)[:140],
                "hint": "确认网络驱动器已连接（Windows 资源管理器里能看到盘符）。"}
    try:
        probe = root / (".crm_probe_%d" % int(time.time()))
        blob = b"x" * (512 * 1024)
        t0 = time.time()
        probe.write_bytes(blob)
        back = probe.read_bytes()
        el = max(0.001, time.time() - t0)
        probe.unlink()
        if len(back) != len(blob):
            return {"ok": False, "message": "写入后读回不一致，存储可能不稳定"}
        free = None
        try:
            free = round(shutil.disk_usage(str(root)).free / 1073741824.0, 1)
        except Exception:
            pass
        return {"ok": True, "root": str(root),
                "speed_mbps": round(0.5 / el, 1), "free_gb": free,
                "message": "写入正常（0.5 MB 往返 %.0f ms，剩余 %s GB）" %
                           (el * 1000, free if free is not None else "?")}
    except Exception as e:
        return {"ok": False, "message": "写入失败：%s" % str(e)[:140],
                "hint": "极空间共享目录需要「可写」权限；映射时记得勾选「重新连接时重新连接」。"}


def save(payload: dict) -> dict:
    """保存存储根目录。空字符串 = 回到本地 data/。"""
    root = str(payload.get("root") or "").strip()
    cfg = load_config()
    st = dict(cfg.get("storage") or {})
    if root:
        chk = test({"root": root})
        if not chk.get("ok"):
            return {"ok": False, "message": chk.get("message"), "hint": chk.get("hint", "")}
        st["root"] = str(Path(root).expanduser())
    else:
        st["root"] = ""
    st["updated_at"] = core.now_str()
    cfg["storage"] = st
    save_config(cfg)
    return {"ok": True,
            "message": "已保存。重启程序后生效（当前进程仍用原路径，避免写到一半切盘）。",
            "root": st["root"], "need_restart": True}


def migrate(payload: dict = None) -> dict:
    """把本地 data/ 下的文件复制到当前存储根目录（只补缺，不覆盖）。

    **默认只复制、不删除原件**。原因写在血泪里：这个函数一动就是几百 MB、
    几百个文件，任何「复制完顺手删掉原件」的默认行为，在路径判断出错时
    都会变成一次不可逆的数据丢失。删除原件必须显式传 move=true，
    并且只删「目标已存在且大小一致」的文件。
    """
    payload = payload or {}
    if not payload.get("confirm"):
        return {"ok": False, "message": "请先确认迁移（会复制文件，不影响原件）"}
    src_root = (BASE / "data").resolve()
    dst_root = Path(str(DATA)).resolve()
    if src_root == dst_root:
        return {"ok": False, "message": "当前就是本地存储，无需迁移"}
    if not src_root.exists():
        return {"ok": False, "message": "本地 data 目录不存在：%s" % src_root}
    do_move = bool(payload.get("move"))
    copied = kept = skipped = failed = 0
    total_bytes = 0
    details = []
    for name in FILE_DIRS:
        src = src_root / name
        if not src.exists():
            continue
        dst = dst_root / name
        dst.mkdir(parents=True, exist_ok=True)
        for f in src.rglob("*"):
            if not f.is_file():
                continue
            rel = f.relative_to(src)
            target = dst / rel
            if target.exists() and target.stat().st_size == f.stat().st_size:
                skipped += 1
                if do_move:              # 目标已有同尺寸副本，move 模式下可以安全删原件
                    try:
                        f.unlink()
                        kept += 1
                    except Exception:
                        pass
                continue
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, target)
                total_bytes += f.stat().st_size
                copied += 1
                if do_move and target.stat().st_size == f.stat().st_size:
                    f.unlink()          # 只在显式 move 且校验大小一致后才删
                    kept += 1
            except Exception as e:
                failed += 1
                if len(details) < 5:
                    details.append("%s：%s" % (rel, str(e)[:60]))
    msg = "迁移完成：复制 %d 个（%.1f MB），跳过已存在 %d 个" % (
        copied, total_bytes / 1048576.0, skipped)
    if kept:
        msg += "，删除原文件 %d 个" % kept
    if failed:
        msg += "，失败 %d 个" % failed
    return {"ok": True, "copied": copied, "moved": kept, "skipped": skipped,
            "failed": failed, "bytes": total_bytes, "details": details,
            "message": msg,
            "note": "原文件%s。数据库仍在本机，未参与迁移。"
                    % ("已删除（move=true）" if do_move else "保留在原处")}
