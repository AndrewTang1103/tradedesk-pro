# -*- coding: utf-8 -*-
"""邮件整编：分组分层数据、单封全文、Excel / Markdown / HTML 报告导出。

数据来自 rebuild_maildigest.py 生成的 data/mail_digest.json；
广告邮件只出现在统计数字里，不进入任何分组或导出条目。
"""
from __future__ import annotations

import html
import json
import re
from pathlib import Path

from core import BASE, DB_LOCK, connect, now_str
from xlsx import build_xlsx as _make_xlsx

DIGEST_PATH = BASE / "data" / "mail_digest.json"

CAT_ORDER = ["inquiry", "transactional", "other"]
CAT_LABEL = {"inquiry": "真正询盘", "transactional": "事务性工作邮件",
             "other": "其他往来", "ad": "广告/系统（忽略）"}
CAT_COLOR = {"inquiry": "#c0392b", "transactional": "#0b3fa4", "other": "#6b7280"}

# 逐封复核后的最终分组归一：同一项目 / 同一公司只保留一个分组
GROUP_CANON = {
    "OGC 2nd Line · 檩条": "OGC 2nd Line · 钢结构",
    "OGC 2nd Line · 钢结构": "OGC 2nd Line · 钢结构",
    "Akkakappaghana": "GH-2026-DMA 加纳项目（Akkakappaghana）",
    "GH-2026-DMA 加纳项目": "GH-2026-DMA 加纳项目（Akkakappaghana）",
    "Ekkanoo": "Ekkanoo 车棚扩建",
    "BF Teams": "BF Teams 图纸往来",
    "OBEIKAN 玻璃厂": "OBEIKAN 玻璃厂（Obeikan）",
    "Obeikan": "OBEIKAN 玻璃厂（Obeikan）",
}


def canonical(name: str) -> str:
    n = (name or "").strip()
    return GROUP_CANON.get(n, n) or "未分组"


def load_digest() -> dict:
    if not DIGEST_PATH.exists():
        return {"ok": False, "generated_at": "", "total_mails": 0, "kept": 0,
                "ignored_ads": 0, "counts": {}, "labels": CAT_LABEL,
                "overrides": 0, "groups": [],
                "message": "还没有整编过邮件，点「现在整编」开始"}
    d = json.loads(DIGEST_PATH.read_text(encoding="utf-8"))
    # 分组归一（合并同主体），并同步修正每条记录的 group 字段
    merged: dict[str, dict] = {}
    for g in d.get("groups", []):
        name = canonical(g["name"])
        if name not in merged:
            merged[name] = {"name": name, "type": g.get("type", "company"),
                            "counts": {}, "total": 0,
                            "sections": {k: [] for k in CAT_ORDER}}
        m = merged[name]
        if g.get("type") == "project":
            m["type"] = "project"
        for cat, items in (g.get("sections") or {}).items():
            if cat not in CAT_ORDER:
                continue
            for it in items:
                it["group"] = name
                m["sections"][cat].append(it)
                m["counts"][cat] = m["counts"].get(cat, 0) + 1
                m["total"] += 1
    groups = []
    for g in merged.values():
        for sec in g["sections"].values():
            sec.sort(key=lambda x: (x.get("date") or ""), reverse=True)
        groups.append(g)
    groups.sort(key=lambda x: (-x["counts"].get("inquiry", 0), -x["total"], x["name"]))
    d["groups"] = groups
    d["labels"] = CAT_LABEL
    d["cat_order"] = CAT_ORDER
    d["ok"] = True
    return d


def detail(mail_id: int) -> dict:
    with DB_LOCK, connect() as c:
        c.row_factory = __import__("sqlite3").Row
        r = c.execute("SELECT id,subject,from_name,from_email,to_addr,received_at,"
                      "folder,body_text,raw_path,mail_category,mail_group,"
                      "mail_reason,mail_confidence FROM inquiries WHERE id=?",
                      (mail_id,)).fetchone()
        if not r:
            return {"ok": False, "message": "邮件不存在"}
        atts = [dict(x) for x in c.execute(
            "SELECT id,file_name,size FROM attachments WHERE inquiry_id=? ORDER BY id",
            (mail_id,))]
    d = dict(r)
    d["ok"] = True
    d["attachments"] = atts
    d["category_label"] = CAT_LABEL.get(d.get("mail_category"), d.get("mail_category"))
    d["body_text"] = d.get("body_text") or ""
    return d


def _flat_rows(digest: dict) -> list[list]:
    rows = []
    for g in digest["groups"]:
        for cat in CAT_ORDER:
            for it in g["sections"].get(cat, []):
                rows.append([
                    g["name"], "项目" if g["type"] == "project" else "公司",
                    CAT_LABEL.get(cat, cat), it.get("date", ""), it.get("subject", ""),
                    it.get("from_name", ""), it.get("from_email", ""),
                    "%d 个：%s" % (len(it.get("attachments") or []),
                                 "、".join(a.get("name", "") for a in
                                           (it.get("attachments") or [])[:6])),
                    it.get("excerpt", ""), it.get("reason", ""),
                    "是" if it.get("reviewed") else "", it.get("id", ""),
                ])
    return rows


def build_xlsx(digest: dict) -> bytes:
    cols = [("分组", 30), ("分组类型", 11), ("类别", 18), ("收件时间", 20),
            ("主题", 52), ("发件人", 20), ("发件邮箱", 30), ("附件", 44),
            ("内容简述", 70), ("判定依据", 60), ("人工复核", 11), ("邮件ID", 10)]
    overview = [["InquiryCRM 邮件整编报告"], ["生成时间", digest.get("generated_at", "")],
                ["邮件总数", digest.get("total_mails", 0)],
                ["保留（进入分组）", digest.get("kept", 0)],
                ["忽略广告/系统", digest.get("ignored_ads", 0)],
                ["真正询盘", digest.get("counts", {}).get("inquiry", 0)],
                ["事务性工作邮件", digest.get("counts", {}).get("transactional", 0)],
                ["其他往来", digest.get("counts", {}).get("other", 0)],
                ["分组数", len(digest["groups"])],
                ["逐封人工覆写", digest.get("overrides", 0)], [],
                ["说明", "广告邮件不纳入整理结果；每组按类别分节；判定依据可追溯。"]]
    sheets = [{"name": "总览", "columns": [("项目", 24), ("数值", 56)],
               "rows": overview},
              {"name": "全部保留邮件", "columns": cols, "rows": _flat_rows(digest)}]
    used = {"总览", "全部保留邮件"}
    for g in digest["groups"]:
        name = re.sub(r"[\\/*?:\[\]]", "-", g["name"])[:27].strip() or "分组"
        base, i = name, 2
        while name in used:
            name = "%s(%d)" % (base[:24], i)
            i += 1
        used.add(name)
        rows = []
        for cat in CAT_ORDER:
            for it in g["sections"].get(cat, []):
                rows.append([CAT_LABEL.get(cat, cat), it.get("date", ""),
                             it.get("subject", ""), it.get("from_name", ""),
                             it.get("from_email", ""),
                             "、".join(a.get("name", "") for a in
                                       (it.get("attachments") or [])[:8]),
                             it.get("excerpt", ""), it.get("reason", ""),
                             "是" if it.get("reviewed") else "", it.get("id", "")])
        sheets.append({"name": name,
                       "columns": [("类别", 18), ("收件时间", 20), ("主题", 52),
                                   ("发件人", 20), ("发件邮箱", 30), ("附件", 44),
                                   ("内容简述", 70), ("判定依据", 60),
                                   ("人工复核", 11), ("邮件ID", 10)],
                       "rows": rows})
    return _make_xlsx(sheets)


def build_markdown(digest: dict) -> str:
    L = ["# InquiryCRM 邮件整编报告", "",
         "> 生成时间：%s ｜ 邮件总数 **%d** ｜ 保留 **%d** ｜ 广告/系统已忽略 **%d**" %
         (digest.get("generated_at", ""), digest.get("total_mails", 0),
          digest.get("kept", 0), digest.get("ignored_ads", 0)), "",
         "| 类别 | 数量 |", "|---|---:|"]
    for cat in CAT_ORDER:
        L.append("| %s | %d |" % (CAT_LABEL[cat],
                                  digest.get("counts", {}).get(cat, 0)))
    L += ["| 广告/系统（忽略，不纳入结果） | %d |" % digest.get("ignored_ads", 0),
          "", "共 **%d** 个分组；逐封人工复核覆写 %d 封。" %
          (len(digest["groups"]), digest.get("overrides", 0)), "", "## 目录", ""]
    for g in digest["groups"]:
        L.append("- **%s**（%s，%d 封：%s）" %
                 (g["name"], "项目" if g["type"] == "project" else "公司",
                  g["total"], "、".join("%s %d" % (CAT_LABEL[c], g["counts"].get(c, 0))
                                       for c in CAT_ORDER if g["counts"].get(c))))
    L += ["", "---", ""]
    for g in digest["groups"]:
        L += ["## %s" % g["name"], "",
              "*分组类型：%s ｜ 共 %d 封*" %
              ("项目" if g["type"] == "project" else "公司", g["total"]), ""]
        for cat in CAT_ORDER:
            items = g["sections"].get(cat, [])
            if not items:
                continue
            L += ["### %s（%d）" % (CAT_LABEL[cat], len(items)), ""]
            for it in items:
                L += ["#### [%s] %s" % (CAT_LABEL[cat], it.get("subject", "")), "",
                      "- 日期：%s ｜ 发件人：%s <%s> ｜ 原文件夹：%s" %
                      (it.get("date", "")[:19], it.get("from_name", ""),
                       it.get("from_email", ""), it.get("folder", "")),
                      "- 类别：**%s**%s ｜ 置信度：%s" %
                      (CAT_LABEL[cat], "（人工复核）" if it.get("reviewed") else "",
                       it.get("confidence", "")),
                      "- 附件：%s" % ("、".join(a.get("name", "") for a in
                                        (it.get("attachments") or [])) or "无"),
                      "- 内容简述：%s" % (it.get("excerpt", "") or "—"),
                      "- 判定依据：%s" % it.get("reason", ""),
                      "- 邮件 ID：%s" % it.get("id", ""), ""]
        L += ["---", ""]
    L += ["*广告 / 营销 / 系统通知邮件按需求直接忽略，未出现在以上任何分组。*", ""]
    return "\n".join(L)


CSS = """
:root{--blue:#0b3fa4;--gold:#ffc60a;--ink:#1b2436;--muted:#6b7280;--line:#e3e8f0}
*{box-sizing:border-box}body{margin:0;background:#f5f7fb;color:var(--ink);
font:14px/1.65 -apple-system,'Segoe UI','Microsoft YaHei',sans-serif}
.wrap{max-width:1120px;margin:0 auto;padding:32px 24px 80px}
header{background:linear-gradient(120deg,var(--blue),#1557d6);color:#fff;border-radius:16px;
padding:28px 32px;position:relative;overflow:hidden}
header:after{content:'';position:absolute;right:-60px;top:-90px;width:260px;height:260px;
background:var(--gold);border-radius:50%;opacity:.92}
header h1{margin:0;font-size:26px;position:relative;z-index:1}
header p{margin:8px 0 0;opacity:.9;position:relative;z-index:1}
.cards{display:grid;grid-template-columns:repeat(6,1fr);gap:12px;margin:20px 0 26px}
.card{background:#fff;border:1px solid var(--line);border-radius:12px;padding:14px 16px}
.card b{display:block;font-size:22px;color:var(--blue)}.card span{color:var(--muted);font-size:12px}
.toc{background:#fff;border:1px solid var(--line);border-radius:12px;padding:18px 22px;margin-bottom:26px;
columns:2;column-gap:36px}.toc a{color:var(--blue);text-decoration:none;display:block;padding:3px 0}
.group{background:#fff;border:1px solid var(--line);border-radius:14px;margin-bottom:18px;overflow:hidden;
break-inside:avoid}
.gh{padding:16px 22px;border-left:5px solid var(--blue);display:flex;align-items:center;gap:12px;
background:#fafcff;border-bottom:1px solid var(--line)}
.gh h2{margin:0;font-size:17px;flex:1}.pill{font-size:12px;padding:3px 10px;border-radius:20px;
background:#eaf0ff;color:var(--blue)}.pill.gold{background:#fff5d6;color:#9a7100}
.gb{padding:6px 22px 18px}.sec{margin-top:16px}.sect{font-size:13px;font-weight:700;letter-spacing:.4px;
padding:7px 12px;border-radius:8px;display:inline-block;margin-bottom:8px;color:#fff}
.item{border:1px solid var(--line);border-radius:10px;padding:12px 14px;margin-bottom:9px}
.item .top{display:flex;gap:10px;align-items:baseline;flex-wrap:wrap}
.item .sub{font-weight:600;font-size:14px;flex:1;min-width:220px}
.item .dt{color:var(--muted);font-size:12px}.item .ex{color:#475069;margin:6px 0;font-size:13px}
.item .meta{color:var(--muted);font-size:12px;display:flex;gap:14px;flex-wrap:wrap}
.tagx{font-size:11px;padding:2px 8px;border-radius:5px;background:#eef2f8;color:#42506b}
footer{text-align:center;color:var(--muted);font-size:12px;margin-top:26px}
@media print{body{background:#fff}.group{box-shadow:none}.cards{grid-template-columns:repeat(3,1fr)}}
"""


def build_html(digest: dict) -> str:
    E = html.escape
    parts = ["<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>",
             "<meta name='viewport' content='width=device-width,initial-scale=1'>",
             "<title>InquiryCRM 邮件整编报告</title><style>%s</style></head><body>" % CSS,
             "<div class='wrap'><header><h1>InquiryCRM · 邮件整编报告</h1>",
             "<p>逐封通读完整正文后分类整编 ｜ 生成于 %s</p></header>" %
             E(digest.get("generated_at", "")), "<div class='cards'>"]
    cards = [("邮件总数", digest.get("total_mails", 0)),
             ("保留归档", digest.get("kept", 0)),
             ("忽略广告", digest.get("ignored_ads", 0)),
             ("真正询盘", digest.get("counts", {}).get("inquiry", 0)),
             ("事务性邮件", digest.get("counts", {}).get("transactional", 0)),
             ("分组数", len(digest["groups"]))]
    for k, v in cards:
        parts.append("<div class='card'><b>%s</b><span>%s</span></div>" % (v, E(k)))
    parts += ["</div><div class='toc'><b>分组目录</b>"]
    for i, g in enumerate(digest["groups"]):
        parts.append("<a href='#g%d'>%s · %d 封</a>" % (i, E(g["name"]), g["total"]))
    parts.append("</div>")
    for i, g in enumerate(digest["groups"]):
        parts += ["<div class='group' id='g%d'><div class='gh'>" % i,
                  "<span class='pill %s'>%s</span>" %
                  ("gold" if g["type"] == "project" else "",
                   "项目" if g["type"] == "project" else "公司"),
                  "<h2>%s</h2>" % E(g["name"]),
                  "<span class='pill'>共 %d 封</span>" % g["total"],
                  "<span class='pill'>询盘 %d</span>" % g["counts"].get("inquiry", 0),
                  "</div><div class='gb'>"]
        for cat in CAT_ORDER:
            items = g["sections"].get(cat, [])
            if not items:
                continue
            parts.append("<div class='sec'><div class='sect' style='background:%s'>%s · %d 封</div>" %
                         (CAT_COLOR[cat], CAT_LABEL[cat], len(items)))
            for it in items:
                atts = "、".join(a.get("name", "") for a in (it.get("attachments") or []))
                parts += ["<div class='item'><div class='top'>",
                          "<span class='tagx' style='background:%s22;color:%s'>%s</span>" %
                          (CAT_COLOR[cat], CAT_COLOR[cat], CAT_LABEL[cat]),
                          "<span class='sub'>%s</span>" % E(it.get("subject", "")),
                          "<span class='dt'>%s</span>" % E((it.get("date") or "")[:19]),
                          "</div><div class='ex'>%s</div>" % E(it.get("excerpt", "") or "—"),
                          "<div class='meta'><span>发件人：%s &lt;%s&gt;</span>" %
                          (E(it.get("from_name", "")), E(it.get("from_email", ""))),
                          "<span>附件：%s</span>" % (E(atts) if atts else "无"),
                          "<span>判定：%s</span>" % E(it.get("reason", "")),
                          "<span>ID %s%s</span></div></div>" %
                          (it.get("id", ""), " · 人工复核" if it.get("reviewed") else "")]
            parts.append("</div>")
        parts += ["</div></div>"]
    parts += ["<footer>广告 / 营销 / 系统通知邮件已按要求直接忽略，未纳入以上任何分组。"
              "所有保留邮件均标注类别与判定依据。</footer></div></body></html>"]
    return "".join(parts)
