# -*- coding: utf-8 -*-
"""数据维护工具：清理 IMAP 与本地缓存双通道重复归档的邮件。

用法：
    python cleanup_duplicates.py            # 只扫描并报告，不改动任何数据
    python cleanup_duplicates.py --apply    # 实际删除重复项并重建索引

保留每组中最早入库的一封（通常是本地缓存通道），删除后来的重复邮件、
其附件记录与落盘文件、关联的自动生成待办，然后回填去重指纹并刷新客户统计。
"""
from __future__ import annotations

import hashlib
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from core import ATT_DIR, EML_DIR, connect, init_db  # noqa: E402

APPLY = "--apply" in sys.argv


def main() -> None:
    init_db()
    c = connect()
    c.row_factory = None
    rows = c.execute(
        "SELECT id,source,from_email,subject,received_at,raw_path FROM inquiries "
        "ORDER BY id").fetchall()
    groups: dict[str, list[int]] = {}
    info: dict[int, tuple] = {}
    for iid, source, from_email, subject, received, raw in rows:
        key = hashlib.md5((
            (from_email or "").strip().lower() + "|" +
            re.sub(r"\s+", " ", (subject or "")).strip().lower() + "|" +
            (received or "")[:16]).encode("utf-8")).hexdigest()
        groups.setdefault(key, []).append(iid)
        info[iid] = (source, subject, received, raw)

    dup_ids = [i for ids in groups.values() if len(ids) > 1 for i in ids[1:]]
    print("邮件总数：%d，去重指纹 %d 组，重复 %d 封" %
          (len(rows), len(groups), len(dup_ids)))
    for ids in [v for v in groups.values() if len(v) > 1][:5]:
        print("  保留 #%s (%s)，删除 %s" %
              (ids[0], info[ids[0]][0], ", ".join("#%s" % i for i in ids[1:])))
        print("    主题：%s" % str(info[ids[0]][1])[:70])
    if not APPLY:
        print("\n[预览模式] 未修改数据。确认无误后运行：python cleanup_duplicates.py --apply")
        c.close()
        return
    if not dup_ids:
        print("没有重复邮件，无需清理。")
    else:
        removed_files = 0
        with c:
            for iid in dup_ids:
                raw = info[iid][3]
                atts = [r[0] for r in c.execute(
                    "SELECT file_path FROM attachments WHERE inquiry_id=?", (iid,))]
                c.execute("DELETE FROM todos WHERE inquiry_id=? AND auto=1", (iid,))
                c.execute("DELETE FROM attachments WHERE inquiry_id=?", (iid,))
                c.execute("DELETE FROM inquiries WHERE id=?", (iid,))
                for p in atts:
                    try:
                        f = Path(p)
                        if f.is_file():
                            f.unlink()
                            removed_files += 1
                    except Exception:
                        pass
                try:
                    adir = ATT_DIR / re.sub(r"\D", "", (info[iid][2] or "")[:7])[:6] / str(iid)
                    if adir.is_dir():
                        shutil.rmtree(adir)
                except Exception:
                    pass
                if raw:
                    try:
                        f = Path(raw)
                        if f.is_file():
                            f.unlink()
                            removed_files += 1
                    except Exception:
                        pass
        print("已删除重复邮件 %d 封、附件/原文文件 %d 个" % (len(dup_ids), removed_files))

    with c:
        # 所有邮件（含未重复组）回填指纹
        for iid in list(info.keys()):
            if not c.execute("SELECT 1 FROM inquiries WHERE id=?", (iid,)).fetchone():
                continue
            sig = mail_fingerprint(c, iid)
            c.execute("UPDATE inquiries SET dedup_key=? WHERE id=?", (sig, iid))
        c.execute("DELETE FROM digests")       # 让每日整理按新数据重新生成
        c.execute("DELETE FROM todos WHERE auto=1 AND inquiry_id NOT IN "
                  "(SELECT id FROM inquiries)")
        # 客户统计按清理后的数据重算
        c.execute("UPDATE customers SET "
                  "inquiry_count=(SELECT COUNT(*) FROM inquiries i WHERE i.customer_id=customers.id),"
                  "first_inquiry_at=(SELECT MIN(received_at) FROM inquiries i WHERE i.customer_id=customers.id),"
                  "last_inquiry_at=(SELECT MAX(received_at) FROM inquiries i WHERE i.customer_id=customers.id)")
    try:
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_inq_dedup "
                  "ON inquiries(dedup_key) WHERE dedup_key<>''")
        c.commit()
        print("去重索引已建立。")
    except Exception as e:
        print("索引建立跳过：%s" % e)
    total = c.execute("SELECT COUNT(*) FROM inquiries").fetchone()[0]
    print("清理完成：现存邮件 %d 封；下次启动或点「立即整理今日邮件」会重建简报与待办。" % total)
    c.close()


def mail_fingerprint(c, iid: int) -> str:
    row = c.execute("SELECT from_email,subject,received_at FROM inquiries WHERE id=?",
                    (iid,)).fetchone()
    if not row:
        return ""
    return hashlib.md5((
        (row[0] or "").strip().lower() + "|" +
        re.sub(r"\s+", " ", (row[1] or "")).strip().lower() + "|" +
        (row[2] or "")[:16]).encode("utf-8")).hexdigest()


if __name__ == "__main__":
    main()
