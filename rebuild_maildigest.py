# -*- coding: utf-8 -*-
"""重建邮件整编结果：逐封分类 → 合并人工覆写 → 回填数据库 → 生成分组数据。

用法：python rebuild_maildigest.py
广告邮件只统计数量、不写入任何分组条目。
"""
from __future__ import annotations

import collections
import json
import re
import sqlite3
from pathlib import Path

import mail_classifier as mc
from core import BASE, DB_LOCK, connect, init_db, now_str

DIGEST_PATH = BASE / "data" / "mail_digest.json"

SECRET_RE = re.compile(
    r"(?i)(password|passwd|pwd|密码|授权码|token)\s*[:：=]\s*[^\s,;，；\n]{3,40}")


def scrub(text: str) -> str:
    return SECRET_RE.sub(lambda m: m.group(1) + "：***（已脱敏）", text or "")


def build() -> dict:
    init_db()
    overrides = mc.load_overrides()
    c = connect()
    c.row_factory = sqlite3.Row
    rows = [dict(r) for r in c.execute("SELECT * FROM inquiries ORDER BY received_at DESC, id DESC")]
    atts = collections.defaultdict(list)
    for a in c.execute("SELECT inquiry_id,id,file_name,size FROM attachments"):
        atts[a["inquiry_id"]].append(
            {"id": a["id"], "name": a["file_name"], "size": a["size"] or 0})
    cust = {r["id"]: r["company_name"]
            for r in c.execute("SELECT id,company_name FROM customers")}

    classified = []
    with DB_LOCK:
        for r in rows:
            d = mc.classify_mail(r, atts.get(r["id"], []),
                                 cust.get(r["customer_id"], "") or "")
            d = mc.apply_overrides(d, overrides)
            cat = d["category"]
            c.execute(
                "UPDATE inquiries SET mail_category=?,mail_group=?,group_type=?,"
                "mail_reason=?,mail_confidence=?,legacy_is_inquiry=COALESCE("
                "legacy_is_inquiry,is_inquiry),is_inquiry=? WHERE id=?",
                (cat, d["group"], d["group_type"], d["reason"],
                 d["confidence"], 1 if cat == "inquiry" else 0, r["id"]))
            if cat == "ad":
                continue
            classified.append({
                "id": r["id"], "category": cat,
                "label": mc.CATEGORY_LABEL.get(cat, cat),
                "group": d["group"], "group_type": d["group_type"],
                "reason": scrub(d["reason"]), "confidence": d["confidence"],
                "reviewed": bool(d.get("reviewed")),
                "subject": scrub(r["subject"] or ""),
                "from_name": r["from_name"] or "", "from_email": r["from_email"] or "",
                "date": r["received_at"] or "", "folder": r["folder"] or "",
                "excerpt": scrub(re.sub(r"\s+", " ", d.get("body_excerpt", ""))),
                "attachments": atts.get(r["id"], []),
                "raw_path": r["raw_path"] or "",
            })
        c.commit()

    groups = collections.OrderedDict()
    for item in sorted(classified,
                       key=lambda x: (x["group_type"] != "project", x["group"],
                                     x["date"]), reverse=False):
        g = item["group"]
        if g not in groups:
            groups[g] = {"name": g, "type": item["group_type"],
                         "counts": collections.Counter(), "sections": {
                             "inquiry": [], "transactional": [], "other": []}}
        grp = groups[g]
        grp["counts"][item["category"]] += 1
        grp["sections"].setdefault(item["category"], []).append(item)

    out_groups = []
    for g in groups.values():
        for sec in g["sections"].values():
            sec.sort(key=lambda x: (x["date"] or ""), reverse=True)
        out_groups.append({
            "name": g["name"], "type": g["type"],
            "counts": dict(g["counts"]), "total": sum(g["counts"].values()),
            "sections": g["sections"]})
    out_groups.sort(key=lambda x: (-x["counts"].get("inquiry", 0), -x["total"], x["name"]))

    counts = collections.Counter(x["category"] for x in classified)
    ad_count = len(rows) - len(classified)
    result = {
        "generated_at": now_str(), "total_mails": len(rows),
        "kept": len(classified), "ignored_ads": ad_count,
        "counts": {"inquiry": counts.get("inquiry", 0),
                   "transactional": counts.get("transactional", 0),
                   "other": counts.get("other", 0)},
        "labels": mc.CATEGORY_LABEL,
        "overrides": len([k for k in overrides if not k.startswith("_")]),
        "groups": out_groups,
    }
    DIGEST_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=1),
                           encoding="utf-8")
    c.close()
    return result


if __name__ == "__main__":
    r = build()
    print("邮件整编完成：共 %d 封，保留 %d 封，忽略广告 %d 封" %
          (r["total_mails"], r["kept"], r["ignored_ads"]))
    print("分类：真正询盘 %d / 事务性 %d / 其他往来 %d" %
          (r["counts"]["inquiry"], r["counts"]["transactional"], r["counts"]["other"]))
    print("分组 %d 个，人工逐封覆写 %d 封" % (len(r["groups"]), r["overrides"]))
    for g in r["groups"][:12]:
        print("  %-32s 共 %2d（询盘 %d / 事务 %d）" %
              (g["name"][:32], g["total"], g["counts"].get("inquiry", 0),
               g["counts"].get("transactional", 0)))
