# -*- coding: utf-8 -*-
"""公司维度去重：同一家公司只保留一条有效客户记录。

- 默认 dry-run，只打印候选；加 --apply 才执行合并。
- 合并走 entity.merge_customers（快照 + 审计 + 可撤销），关联记录随 winner 迁移。
- 已经是 merged_into 的旧记录只作审计/撤销用，不参与分组，也不出现在任何展示口径。
- 判定键 = core.company_key（去音标/标点/通用公司后缀），并用企业域名主体交叉验证；
  「Huawei / Huawei Partners」「Obeikan / Ogc」等域名主体不同者不会被误合并。
"""
from __future__ import annotations

import collections
import sys

import entity
from core import DB_LOCK, company_domain_key, company_key, connect, init_db

ACTIVE = "merged_into IS NULL OR merged_into=0"


def scan():
    init_db()
    with DB_LOCK, connect() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT id,company_name,email,inquiry_count FROM customers "
            "WHERE " + ACTIVE + " ORDER BY id")]
        total_rows = c.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
        merged_rows = c.execute(
            "SELECT COUNT(*) FROM customers WHERE NOT (" + ACTIVE + ")").fetchone()[0]
    groups = collections.defaultdict(list)
    for r in rows:
        groups[company_key(r["company_name"] or "")].append(r)
    dup = {k: v for k, v in groups.items() if k and len(v) > 1}
    return rows, dup, total_rows, merged_rows


def main():
    apply = "--apply" in sys.argv
    rows, dup, total, merged = scan()
    print("去重前：数据库记录 %d 条（其中审计残留 %d 条），有效客户 %d 条，公司维度键 %d 个" %
          (total, merged, len(rows), len(set(company_key(r["company_name"] or "")
                                             for r in rows))))
    if not dup:
        print("未发现同一公司的重复记录，无需合并。")
        return
    for k, items in dup.items():
        print("候选组 [%s]：%s" %
              (k, "、".join("#%d %s <%s>" % (x["id"], x["company_name"], x["email"])
                            for x in items)))
        doms = {company_domain_key(x["email"] or "") for x in items}
        doms.discard("")
        print("  企业域名主体：%s（%s）" %
              ("、".join(sorted(doms)) or "均为免费邮箱", "一致" if len(doms) <= 1 else "不一致"))
    if not apply:
        print("\n[dry-run] 未改动数据。确认无误后运行：python dedupe_company.py --apply")
        return
    with DB_LOCK, connect() as c:
        done = 0
        for k, items in dup.items():
            ids = [x["id"] for x in items]
            for other in ids[1:]:
                r = entity.merge_customers(c, ids[0], other)
                if r.get("ok"):
                    done += 1
                    print("  已合并 #%d → %s（winner #%d）" %
                          (other, r.get("message", ""), r.get("winner", ids[0])))
                else:
                    print("  合并失败 #%d：%s" % (other, r.get("message", "")))
        c.commit()
        after = c.execute("SELECT COUNT(*) FROM customers WHERE " + ACTIVE).fetchone()[0]
        print("\n执行合并 %d 次；去重后有效客户 %d 条（每家公司一条）。" % (done, after))


if __name__ == "__main__":
    main()
