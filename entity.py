# -*- coding: utf-8 -*-
"""实体情报层：公司名规范化、客户/物流分类、交叉检索去重、客户 360 画像。

设计约束（见 架构设计.md）：
- 扫描只产生候选，绝不自动合并；
- 强键命中还需上下文验证，冲突字段必须展示；
- 合并在显式确认后执行，保留 loser 快照并支持撤销；
- 联网核验默认关闭，只访问单个域名首页，不外发业务数据。
"""
from __future__ import annotations

import difflib
import html as html_lib
import json
import re
import unicodedata
import urllib.request
from datetime import datetime
from pathlib import Path

from core import (ENTITY_LABEL, FREE_DOMAINS, now_str)

LOGISTICS_IDENTITY = [
    "freight forwarder", "forwarding company", "forwarding agent",
    "logistics company", "logistics provider", "logistics services",
    "shipping agent", "shipping agency", "nvocc", "customs broker",
    "clearing agent", "liner agent", "container line", "3pl provider",
    "货代公司", "货运代理", "国际货运代理", "船务代理", "物流公司",
    "报关行", "清关代理", "承运公司",
]
LOGISTICS_CONTEXT = [
    "bill of lading", "b/l", "customs clearance", "delivery", "shipment",
    "freight charge", "container", "提单", "清关", "发货", "订舱", "运费",
]
LOGISTICS_BRANDS = [
    "maersk", "msc", "cma cgm", "cosco", "hapag-lloyd", "evergreen",
    "dhl", "fedex", "kuehne", "nagel", "db schenker", "dsv",
    "expeditors", "sinotrans", "中外运", "中远海运",
]
SELF_INTRO = re.compile(
    r"(?i)(we are|we act as|we provide|our company is|as a|specializ\w+ in|"
    r"我们是|我司是|作为一家|专业从事|主营)")
BUYER_TERMS = {
    "en": ["project", "construction", "contractor", "developer", "owner",
           "factory", "manufacturer", "importer", "distributor", "building",
           "engineering", "procurement", "purchasing", "tender", "epc",
           "quotation", "rfq", "sandwich panel", "steel structure"],
    "zh": ["项目", "工程", "业主", "总包", "承包商", "工厂", "采购", "进口商",
           "经销商", "建设", "招标", "钢结构工程", "询价", "夹芯板"],
}
SUPPLIER_TERMS = ["we are a supplier", "raw material supplier", "steel mill",
                  "原材料供应商", "钢厂供货"]

LEGAL_SUFFIX = re.compile(
    r"(?i)\b(?:co\.?\s*,?\s*ltd\.?|co\.?\s*,?\s*limited|company\s+limited|"
    r"limited|ltd\.?|llc|l\.l\.c|inc\.?|incorporated|corporation|corp\.?|"
    r"gmbh|s\.?a\.?r\.?l|s\.?a\.?|b\.?v\.?|n\.?v\.?|p\.?l\.?c|pte\.?\s*ltd|"
    r"sdn\.?\s*bhd|pty\.?\s*ltd|plc|est\.?|group\s+co)\b|"
    r"(?:有限公司|股份有限公司|有限责任公司|集团有限公司|公司)")
NOISE_WORDS = {"the", "and", "of", "for", "international", "global", "group",
               "trading", "import", "export", "general", "new", "co", "ltd",
               "inc", "llc", "company", "industries", "industrial"}


def normalize_company(name: str) -> str:
    """可逆规范化：仅用于比对键，不覆盖显示原名。"""
    s = unicodedata.normalize("NFKC", (name or "")).lower()
    s = re.sub(r"(?i)\bhttps?://|www\.", " ", s)
    s = LEGAL_SUFFIX.sub(" ", s)
    s = s.replace("&", " and ")
    s = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", " ", s)
    words = [w for w in s.split() if w and w not in NOISE_WORDS]
    return " ".join(words).strip()


def domain_main(domain: str) -> str:
    parts = [p for p in (domain or "").lower().split(".") if p]
    generic = {"co", "com", "net", "org", "gov", "edu", "ac", "mil", "info", "biz"}
    if len(parts) >= 3 and parts[-2] not in generic and len(parts[-2]) > 2:
        return parts[-2]
    return parts[0] if parts else ""


def is_free_domain(domain: str) -> bool:
    d = (domain or "").lower()
    return d in FREE_DOMAINS or any(d.endswith("." + f) for f in FREE_DOMAINS)


def _evidence_hits(text: str) -> dict:
    low = (text or "").lower()
    ev = {"identity": [], "context": [], "brands": [],
          "buyer": [], "supplier": []}
    for w in LOGISTICS_IDENTITY:
        if w in low:
            ev["identity"].append(w)
    for w in LOGISTICS_CONTEXT:
        if w in low:
            ev["context"].append(w)
    for w in LOGISTICS_BRANDS:
        if w in low:
            ev["brands"].append(w)
    for w in BUYER_TERMS["en"] + BUYER_TERMS["zh"]:
        if w in low:
            ev["buyer"].append(w)
    for w in SUPPLIER_TERMS:
        if w in low:
            ev["supplier"].append(w)
    for k in ("identity", "context", "brands", "buyer", "supplier"):
        ev[k] = list(dict.fromkeys(ev[k]))[:8]
    ev["self_intro"] = bool(SELF_INTRO.search(text or ""))
    ev["logistics"] = ev["identity"] + ev["context"] + ev["brands"]
    return ev


def classify_customer(c, cid: int, overwrite: bool = False) -> dict:
    """基于公司名/域名/自我介绍/邮件正文判断 buyer / logistics / supplier。

    业务上下文词（提单、清关、发货）在普通外贸邮件里普遍出现，只作弱证据；
    只有公司身份词或自我介绍式表述才能判定为物流公司，避免误伤终端客户。
    """
    row = c.execute("SELECT * FROM customers WHERE id=?", (cid,)).fetchone()
    if not row:
        return {"ok": False, "message": "客户不存在"}
    if row["entity_type"] not in ("unknown", "") and not overwrite:
        return {"ok": True, "id": cid, "entity_type": row["entity_type"],
                "skipped": True, "message": "已人工或先前判定，跳过"}
    bodies = [r[0] for r in c.execute(
        "SELECT body_text FROM inquiries WHERE customer_id=? "
        "ORDER BY received_at DESC LIMIT 6", (cid,))]
    signature = "\n".join((b or "")[-900:] for b in bodies)
    name_part = " ".join([row["company_name"] or "", row["email"] or "",
                          row["website"] or "", row["notes"] or ""])
    body_text = signature + "\n" + " ".join((b or "")[:800] for b in bodies)
    ev_name = _evidence_hits(name_part)
    ev_body = _evidence_hits(body_text)
    # 自我介绍式身份声明：要求「we are / 我司是」与物流身份词出现在同一小段窗口内，
    # 避免引用邮件里别人的自我介绍被误当成当前客户的身份。
    intro_hits = []
    for m in SELF_INTRO.finditer(body_text):
        window = body_text[m.start():m.start() + 140].lower()
        intro_hits = [w for w in LOGISTICS_IDENTITY + LOGISTICS_BRANDS if w in window]
        if intro_hits:
            break
    identity_name = ev_name["identity"] + ev_name["brands"]
    identity_body = ev_body["identity"] + ev_body["brands"]
    buyer_hits = list(dict.fromkeys(ev_name["buyer"] + ev_body["buyer"]))
    supplier_hits = ev_body["supplier"]
    domain = (row["email"] or "").rsplit("@", 1)[-1].lower()

    review_hint = ""
    if identity_name:
        etype, conf = "logistics", 0.9
    elif intro_hits and len(buyer_hits) < 3:
        etype, conf = "logistics", 0.85
    elif intro_hits:
        # 自我介绍像货代，但业务内容明显是终端客户 → 证据矛盾，交人工判定
        etype, conf = "unknown", 0.4
        review_hint = "邮件中出现货代自我介绍，但同时有大量采购/项目内容，疑似引用邮件，请人工确认"
    elif len(identity_body) >= 2 and not buyer_hits:
        etype, conf = "logistics", 0.7
    elif identity_body and len(buyer_hits) >= 3:
        etype, conf = "unknown", 0.4
        review_hint = "邮件中同时出现物流身份词与终端客户业务词，可能来自引用或转发内容，请人工确认"
    elif buyer_hits:
        etype, conf = "buyer", min(0.9, 0.55 + 0.06 * len(buyer_hits))
    elif supplier_hits:
        etype, conf = "supplier", 0.6
    elif identity_body:
        etype, conf = "unknown", 0.35
    else:
        etype, conf = "unknown", 0.2
    if domain and etype == "logistics":
        identity_name.append("domain:" + domain)
    evidence = {"sources": {"name": ev_name, "body": ev_body},
                "logistics": list(dict.fromkeys(identity_name + identity_body))[:10],
                "buyer": buyer_hits[:10],
                "context_terms": ev_body["context"][:8],
                "domain": domain, "confidence": round(conf, 2),
                "review_hint": review_hint,
                "rule": "公司身份词/自我介绍优先；业务上下文词不作为身份证据"}
    c.execute("UPDATE customers SET entity_type=?,type_confidence=?,type_evidence=?,"
              "canonical_key=COALESCE(NULLIF(canonical_key,''),?) WHERE id=?",
              (etype, conf, json.dumps(evidence, ensure_ascii=False),
               normalize_company(row["company_name"]), cid))
    c.execute("UPDATE inquiries SET entity_type=? WHERE customer_id=? AND "
              "(entity_type IS NULL OR entity_type='')", (etype, cid))
    return {"ok": True, "id": cid, "entity_type": etype,
            "label": ENTITY_LABEL.get(etype, etype), "confidence": conf,
            "evidence": evidence}


def classify_all(c, overwrite: bool = False) -> dict:
    ids = [r[0] for r in c.execute(
        "SELECT id FROM customers WHERE merged_into IS NULL OR merged_into=0")]
    counts = {}
    for cid in ids:
        r = classify_customer(c, cid, overwrite)
        counts[r.get("entity_type", "unknown")] = counts.get(
            r.get("entity_type", "unknown"), 0) + 1
    return {"ok": True, "count": len(ids), "counts": counts,
            "message": "已判定 %d 个客户：%s" % (
                len(ids), "、".join("%s %d" % (ENTITY_LABEL.get(k, k), v)
                                  for k, v in counts.items()))}


def rebuild_aliases(c, cid: int) -> int:
    row = c.execute("SELECT * FROM customers WHERE id=?", (cid,)).fetchone()
    if not row:
        return 0
    prof = c.execute("SELECT * FROM customer_profiles WHERE customer_id=?",
                     (cid,)).fetchone()
    vals = [(row["company_name"], "company_name", 1.0)]
    if prof:
        for k in ("legal_name", "brand_name", "english_name", "local_name",
                  "group_name"):
            if prof[k]:
                vals.append((prof[k], "profile." + k, 0.9))
    if row["email"] and "@" in row["email"]:
        d = row["email"].rsplit("@", 1)[-1].lower()
        if not is_free_domain(d):
            vals.append((d, "email_domain", 1.0))
            vals.append((domain_main(d), "domain_main", 0.8))
    if row["website"]:
        vals.append((row["website"], "website", 0.8))
    c.execute("DELETE FROM entity_aliases WHERE entity_type='customer' AND entity_id=?",
              (cid,))
    n = 0
    for raw, src, conf in vals:
        norm = normalize_company(raw) if src != "email_domain" else (raw or "").lower()
        if not norm:
            continue
        c.execute("INSERT OR IGNORE INTO entity_aliases(entity_type,entity_id,alias,"
                  "alias_norm,source,confidence,created_at) VALUES('customer',?,?,?,?,?,?)",
                  (cid, str(raw)[:200], norm[:200], src, conf, now_str()))
        n += 1
    return n


def _pair_evidence(c, a, b, common_phones=None) -> dict:
    common_phones = common_phones or set()
    keys, conflicts = [], []
    ad = (a["email"] or "").rsplit("@", 1)[-1].lower()
    bd = (b["email"] or "").rsplit("@", 1)[-1].lower()
    an, bn = normalize_company(a["company_name"]), normalize_company(b["company_name"])
    if ad and ad == bd and not is_free_domain(ad):
        keys.append({"key": "企业邮箱域名", "value": ad})
    if an and an == bn:
        keys.append({"key": "规范化公司名", "value": an})
    if a["phone"] and b["phone"]:
        pa = re.sub(r"\D", "", a["phone"])[-9:]
        pb = re.sub(r"\D", "", b["phone"])[-9:]
        if len(pa) >= 7 and pa == pb and pa not in common_phones:
            keys.append({"key": "电话后 9 位", "value": pa})
    sim = difflib.SequenceMatcher(None, an, bn).ratio() if an and bn else 0
    if sim >= 0.72:
        keys.append({"key": "名称相似度", "value": "%.2f" % sim})
    ac, bc = (a["country"] or "").strip(), (b["country"] or "").strip()
    if ac and bc and ac != bc:
        conflicts.append({"field": "国家/地区", "a": ac, "b": bc})
    if (a["entity_type"] == "logistics") != (b["entity_type"] == "logistics"):
        conflicts.append({"field": "实体类型", "a": a["entity_type"],
                          "b": b["entity_type"]})
    if ad and bd and ad != bd and not is_free_domain(ad) and not is_free_domain(bd) \
            and domain_main(ad) != domain_main(bd):
        conflicts.append({"field": "企业域名", "a": ad, "b": bd})
    return {"keys": keys, "conflicts": conflicts, "similarity": round(sim, 3)}


def scan_candidates(c) -> dict:
    """只读业务数据 + 写候选表；不修改任何客户记录。"""
    rows = [dict(r) for r in c.execute(
        "SELECT * FROM customers WHERE merged_into IS NULL OR merged_into=0 "
        "ORDER BY id")]
    c.execute("DELETE FROM dedupe_candidates WHERE status='pending'")
    tails = {}
    for r in rows:
        t = re.sub(r"\D", "", (r.get("phone") or ""))[-9:]
        if len(t) >= 7:
            tails[t] = tails.get(t, 0) + 1
    # 出现在 3 个以上客户上的号码通常是本公司签名电话或公共号码，不作强键
    common_phones = {t for t, n in tails.items() if n >= 3}
    created = 0
    for i, a in enumerate(rows):
        for b in rows[i + 1:]:
            ev = _pair_evidence(c, a, b, common_phones)
            if not ev["keys"]:
                continue
            strong = any(k["key"] in ("企业邮箱域名", "规范化公司名", "电话后 9 位")
                         for k in ev["keys"])
            if not strong and ev["similarity"] < 0.86:
                continue
            score = 0.0
            for k in ev["keys"]:
                score += {"企业邮箱域名": 45, "规范化公司名": 40,
                          "电话后 9 位": 25}.get(k["key"], 0)
            score += ev["similarity"] * 20
            score -= 18 * len(ev["conflicts"])
            if strong and not ev["conflicts"]:
                tier = "high"
            elif strong:
                tier = "medium"
            else:
                tier = "low"
            if score < 25:
                continue
            c.execute("INSERT INTO dedupe_candidates(a_id,b_id,tier,score,keys_json,"
                      "conflicts_json,status,created_at) VALUES(?,?,?,?,?,?,'pending',?)",
                      (a["id"], b["id"], tier, round(score, 1),
                       json.dumps(ev["keys"], ensure_ascii=False),
                       json.dumps(ev["conflicts"], ensure_ascii=False), now_str()))
            created += 1
    return {"ok": True, "count": created,
            "message": "扫描 %d 个客户，生成 %d 组待复核候选（未改动任何客户数据）" %
                       (len(rows), created)}


def _survivorship(c, a_id: int, b_id: int) -> tuple[int, int]:
    def rank(cid):
        n_inq = c.execute("SELECT COUNT(*) FROM inquiries WHERE customer_id=?",
                          (cid,)).fetchone()[0]
        n_fu = c.execute("SELECT COUNT(*) FROM follow_ups WHERE customer_id=?",
                         (cid,)).fetchone()[0]
        row = c.execute("SELECT * FROM customers WHERE id=?", (cid,)).fetchone()
        filled = sum(1 for k in ("email", "phone", "country", "website", "notes",
                                 "contact_person") if (row[k] or "").strip())
        created = row["created_at"] or ""
        return (n_inq, n_fu, filled, -int(row["id"]), created)
    ra, rb = rank(a_id), rank(b_id)
    return (a_id, b_id) if ra >= rb else (b_id, a_id)


def merge_customers(c, a_id: int, b_id: int, decision: str = "confirmed",
                    force_winner: int | None = None, reason: str = "") -> dict:
    """确认门之后执行：关联转移 + 保留别名 + 审计 + 可撤销（不物理删除）。

    force_winner：用户手动指定保留哪一条。不指定时按「询盘数 > 跟进数 >
    字段完整度 > 最早创建」自动裁决；指定时以用户选择为准，并把 decision
    记为 manual，便于日后审计区分「机器推荐」与「人工决定」。
    """
    a = c.execute("SELECT * FROM customers WHERE id=?", (a_id,)).fetchone()
    b = c.execute("SELECT * FROM customers WHERE id=?", (b_id,)).fetchone()
    if not a or not b or a_id == b_id:
        return {"ok": False, "message": "客户不存在或不能与自身合并"}
    for r in (a, b):
        if r["merged_into"]:
            return {"ok": False,
                    "message": "「%s」已被合并到其他档案，请刷新后重试" % r["company_name"]}
    if force_winner in (a_id, b_id):
        winner = int(force_winner)
        loser = b_id if winner == a_id else a_id
        decision = "manual"
    else:
        winner, loser = _survivorship(c, a_id, b_id)
    winner_row = dict(c.execute("SELECT * FROM customers WHERE id=?", (winner,)).fetchone())
    loser_row = dict(c.execute("SELECT * FROM customers WHERE id=?", (loser,)).fetchone())
    # 先按保留方现有字段重建别名（rebuild_aliases 会清空后重建），
    # 再把被并入方的别名补进来——顺序反了会把刚写入的别名一起删掉。
    rebuild_aliases(c, winner)
    for alias in c.execute("SELECT alias,alias_norm,source,confidence FROM "
                           "entity_aliases WHERE entity_type='customer' AND entity_id=?",
                           (loser,)).fetchall():
        c.execute("INSERT OR IGNORE INTO entity_aliases(entity_type,entity_id,alias,"
                  "alias_norm,source,confidence,created_at) VALUES('customer',?,?,?,?,?,?)",
                  (winner, alias["alias"], alias["alias_norm"], alias["source"] + "+merged",
                   alias["confidence"], now_str()))
    c.execute("INSERT OR IGNORE INTO entity_aliases(entity_type,entity_id,alias,"
              "alias_norm,source,confidence,created_at) VALUES('customer',?,?,?,?,?,?)",
              (winner, loser_row["company_name"],
               normalize_company(loser_row["company_name"]), "merged_company", 1.0,
               now_str()))
    # 曾用名单独留档：别名表按「规范化名称」去重，同名的两种写法会互相覆盖，
    # 但审计与人工核对仍需要看到原始写法。
    try:
        cur = c.execute("SELECT COALESCE(merged_names,'') FROM customers WHERE id=?",
                        (winner,)).fetchone()[0]
        names = [x for x in (cur or "").split("\n") if x.strip()]
        if loser_row["company_name"] not in names:
            names.append(loser_row["company_name"])
        c.execute("UPDATE customers SET merged_names=? WHERE id=?",
                  ("\n".join(names[-20:]), winner))
    except Exception:
        pass
    tables = tuple(t for t, _ in MERGE_TABLES)
    moved = {}
    for table in tables:
        try:
            moved[table] = [r[0] for r in c.execute(
                "SELECT id FROM %s WHERE customer_id=?" % table, (loser,))]
        except Exception:
            moved[table] = []
    for table in tables:
        try:
            if moved.get(table):
                c.execute("UPDATE %s SET customer_id=? WHERE customer_id=?" % table,
                          (winner, loser))
        except Exception:
            pass
    # 多联系人无损保留：把主/次档案联系人及已有 customer_contacts 合并至保留方
    moved_contacts, created_contacts = [], []
    try:
        import cust_intake
        cust_intake.ensure(c)

        def _upsert_contact(cid, name, email, phone, position, source):
            nm = (name or "").strip()
            em = (email or "").strip().lower()
            ph = (phone or "").strip()
            pos = (position or "").strip()
            if not nm and not em:
                return None
            ex = None
            if em:
                ex = c.execute(
                    "SELECT id,name,phone,position FROM customer_contacts WHERE customer_id=? AND lower(email)=?",
                    (cid, em),
                ).fetchone()
            elif nm:
                ex = c.execute(
                    "SELECT id,name,phone,position FROM customer_contacts WHERE customer_id=? AND email='' AND lower(name)=?",
                    (cid, nm.lower()),
                ).fetchone()
            if ex:
                if nm and not (ex["name"] or "").strip():
                    c.execute("UPDATE customer_contacts SET name=? WHERE id=?", (nm, ex["id"]))
                if ph and not (ex["phone"] or "").strip():
                    c.execute("UPDATE customer_contacts SET phone=? WHERE id=?", (ph, ex["id"]))
                if pos and not (ex["position"] or "").strip():
                    c.execute("UPDATE customer_contacts SET position=? WHERE id=?", (pos, ex["id"]))
                return None
            cur_cc = c.execute(
                "INSERT INTO customer_contacts(customer_id,name,email,phone,position,source,created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (cid, nm, em, ph, pos, source, now_str()),
            )
            return cur_cc.lastrowid

        w_cc = _upsert_contact(
            winner, winner_row.get("contact_person"), winner_row.get("email"),
            winner_row.get("phone") or winner_row.get("mobile"),
            winner_row.get("position"), "primary",
        )
        if w_cc:
            created_contacts.append(w_cc)
        l_cc = _upsert_contact(
            winner, loser_row.get("contact_person"), loser_row.get("email"),
            loser_row.get("phone") or loser_row.get("mobile"),
            loser_row.get("position"), "merged_contact",
        )
        if l_cc:
            created_contacts.append(l_cc)

        for lc in c.execute("SELECT * FROM customer_contacts WHERE customer_id=?", (loser,)).fetchall():
            em = (lc["email"] or "").strip().lower()
            ex = c.execute(
                "SELECT id,name,phone,position,mails_in,mails_out FROM customer_contacts "
                "WHERE customer_id=? AND lower(email)=?",
                (winner, em),
            ).fetchone() if em else None
            if ex:
                c.execute(
                    "UPDATE customer_contacts SET mails_in=?,mails_out=?,name=COALESCE(NULLIF(name,''),?),"
                    "phone=COALESCE(NULLIF(phone,''),?),position=COALESCE(NULLIF(position,''),?) WHERE id=?",
                    ((ex["mails_in"] or 0) + (lc["mails_in"] or 0),
                     (ex["mails_out"] or 0) + (lc["mails_out"] or 0),
                     lc["name"] or "", lc["phone"] or "", lc["position"] or "", ex["id"]),
                )
            else:
                c.execute("UPDATE customer_contacts SET customer_id=? WHERE id=?", (winner, lc["id"]))
                moved_contacts.append(lc["id"])
    except Exception:
        pass

    for k in ("email", "phone", "website", "country", "contact_person", "mobile", "position"):
        if not (winner_row.get(k) or "").strip() and (loser_row.get(k) or "").strip():
            c.execute("UPDATE customers SET %s=? WHERE id=?" % k,
                      (loser_row[k], winner))
    w_notes = (winner_row.get("notes") or "").strip()
    l_notes = (loser_row.get("notes") or "").strip()
    if l_notes and l_notes not in w_notes:
        merged_notes = ("%s\n[合并自 %s] %s" % (w_notes, loser_row["company_name"], l_notes)).strip()
        c.execute("UPDATE customers SET notes=? WHERE id=?", (merged_notes, winner))
    elif not w_notes and l_notes:
        c.execute("UPDATE customers SET notes=? WHERE id=?", (l_notes, winner))
    c.execute("UPDATE customers SET status='merged',merged_into=? WHERE id=?",
              (winner, loser))
    c.execute("UPDATE customers SET inquiry_count=(SELECT COUNT(*) FROM inquiries "
              "WHERE customer_id=?) WHERE id=?", (winner, winner))
    evidence = {"winner": winner, "loser": loser, "decision": decision,
                "survivorship": ("人工指定保留 #%d" % winner) if decision == "manual"
                else "询盘数>跟进数>字段完整度>最早创建",
                "reason": reason[:200], "moved": moved,
                "moved_contacts": moved_contacts, "created_contacts": created_contacts}
    log_cur = c.execute("INSERT INTO entity_merge_log(winner_id,loser_id,decision,"
              "evidence_json,loser_snapshot,operator,created_at) VALUES(?,?,?,?,?,?,?)",
              (winner, loser, decision, json.dumps(evidence, ensure_ascii=False),
               json.dumps(loser_row, ensure_ascii=False, default=str), "user", now_str()))
    log_id = log_cur.lastrowid
    try:                                   # v5.0：分类与自定义字段跟着带过去
        import workspace
        workspace.copy_customer_values(c, loser, winner)
    except Exception:
        pass
    add_activity(c, winner, "merge", "customer", loser,
                 "合并客户档案", "已将「%s」并入本档案，别名、联系人与关联记录已保留" %
                 loser_row["company_name"])
    return {"ok": True, "winner": winner, "loser": loser, "log_id": log_id,
            "message": "已合并：保留 #%d，#%d 标记为 merged（双方联系人已保留，可在合并记录中撤销）" %
                       (winner, loser)}


MERGE_TABLES = (("inquiries", "询盘"), ("follow_ups", "跟进记录"),
                ("todos", "待办"), ("contracts", "合同"), ("pay_contracts", "收款合同"),
                ("finance", "财务记录"), ("activities", "时间线"), ("projects", "项目"),
                ("documents", "文档"), ("quotations", "报价单"), ("ship_tracks", "海运船期"),
                ("ship_uploads", "提单原件"), ("customer_visits", "拜访记录"),
                ("deals", "商机项目"), ("samples", "寄样记录"), ("file_index", "归档文件"),
                ("ws_notes", "工作台备注"), ("pool_logs", "公海流转"))


def merge_preview(c, keep_id: int, merge_id: int) -> dict:
    """合并前把「会转移什么、会冲突什么」摆出来，避免合并完才发现丢字段。"""
    keep = c.execute("SELECT * FROM customers WHERE id=?", (keep_id,)).fetchone()
    merge = c.execute("SELECT * FROM customers WHERE id=?", (merge_id,)).fetchone()
    if not keep or not merge:
        return {"ok": False, "message": "客户不存在"}
    if keep_id == merge_id:
        return {"ok": False, "message": "不能与自身合并"}
    moves = []
    for table, label in MERGE_TABLES:
        try:
            n = c.execute("SELECT COUNT(*) FROM %s WHERE customer_id=?" % table,
                          (merge_id,)).fetchone()[0]
        except Exception:
            n = 0
        if n:
            moves.append({"table": table, "label": label, "count": n})
    conflicts = []
    for k, label in (("email", "邮箱"), ("phone", "电话"), ("mobile", "手机"),
                     ("website", "网站"), ("country", "国家/地区"),
                     ("contact_person", "联系人"), ("entity_type", "客户类型")):
        kv = (keep[k] or "").strip() if keep[k] is not None else ""
        mv = (merge[k] or "").strip() if merge[k] is not None else ""
        if mv and kv and kv != mv:
            item = {"field": label, "keep": kv, "merge": mv}
            if k in ("contact_person", "email", "phone", "mobile"):
                item["preserve_contact"] = True
            conflicts.append(item)
        elif mv and not kv:
            conflicts.append({"field": label, "keep": "", "merge": mv, "fill": True})
    return {"ok": True, "keep": {"id": keep_id, "name": keep["company_name"]},
            "merge": {"id": merge_id, "name": merge["company_name"]},
            "moves": moves, "conflicts": conflicts,
            "total_moves": sum(x["count"] for x in moves)}


def duplicates_for(c, cid: int, limit: int = 6) -> dict:
    """某客户档案里「疑似重复」的其它记录（复用去重候选的同一套证据）。"""
    me = c.execute("SELECT * FROM customers WHERE id=? AND "
                   "(merged_into IS NULL OR merged_into=0)", (cid,)).fetchone()
    if not me:
        return {"ok": False, "message": "客户不存在或已合并"}
    rows = [dict(r) for r in c.execute(
        "SELECT * FROM customers WHERE id<>? AND (merged_into IS NULL OR merged_into=0)",
        (cid,))]
    tails = {}
    for r in rows + [dict(me)]:
        t = re.sub(r"\D", "", (r.get("phone") or ""))[-9:]
        if len(t) >= 7:
            tails[t] = tails.get(t, 0) + 1
    common_phones = {t for t, n2 in tails.items() if n2 >= 3}
    out = []
    for r in rows:
        ev = _pair_evidence(c, dict(me), r, common_phones)
        if not ev["keys"]:
            continue
        strong = any(k["key"] in ("企业邮箱域名", "规范化公司名", "电话后 9 位")
                     for k in ev["keys"])
        if not strong and ev["similarity"] < 0.86:
            continue
        out.append({"id": r["id"], "name": r["company_name"],
                    "email": r.get("email") or "", "country": r.get("country") or "",
                    "entity_type": r.get("entity_type") or "unknown",
                    "type_label": ENTITY_LABEL.get(r.get("entity_type"), "待判定"),
                    "keys": ev["keys"], "conflicts": ev["conflicts"],
                    "similarity": ev["similarity"],
                    "inquiries": c.execute("SELECT COUNT(*) FROM inquiries "
                                           "WHERE customer_id=?", (r["id"],)).fetchone()[0]})
    out.sort(key=lambda x: (-len(x["keys"]), -x["similarity"]))
    return {"ok": True, "items": out[:limit], "total": len(out)}


def email_options(c, cid: int) -> dict:
    """客户档案邮箱字段的快捷选项：当前值 + 该客户历史来信/收信地址（按频次）。"""
    row = c.execute("SELECT email FROM customers WHERE id=?", (cid,)).fetchone()
    if not row:
        return {"ok": False, "message": "客户不存在"}
    stat = {}

    def push(addr, source, at=""):
        a = (addr or "").strip().strip("<>").lower()
        if not a or "@" not in a or len(a) > 120:
            return
        s2 = stat.setdefault(a, {"email": a, "count": 0, "sources": set(), "last_at": ""})
        s2["count"] += 1
        s2["sources"].add(source)
        if at and str(at) > str(s2["last_at"]):
            s2["last_at"] = str(at)

    if row["email"]:
        push(row["email"], "档案当前值")
    # 只取「对方发来的地址」：to_addr 是我们自己的收件箱，放进客户邮箱候选会误导
    for r in c.execute("SELECT from_email,received_at FROM inquiries "
                       "WHERE customer_id=? ORDER BY received_at DESC LIMIT 300", (cid,)):
        push(r["from_email"], "来信", r["received_at"])
    # 同企业域名的其它地址（换过用户名但仍是同一家公司）
    base = (row["email"] or "").rsplit("@", 1)[-1].lower()
    if base and not is_free_domain(base):
        for r in c.execute("SELECT email FROM customers WHERE id<>? AND email LIKE ? "
                           "AND (merged_into IS NULL OR merged_into=0)",
                           (cid, "%@" + base)).fetchall():
            push(r["email"], "同域名客户")
    items = sorted(stat.values(), key=lambda x: (-x["count"], x["email"]))
    for it in items:
        it["sources"] = sorted(it["sources"])
        it["is_current"] = bool(row["email"]) and it["email"] == row["email"].strip().lower()
    return {"ok": True, "items": items[:24],
            "primary": items[0]["email"] if items else ""}


def undo_merge(c, log_id: int) -> dict:
    row = c.execute("SELECT * FROM entity_merge_log WHERE id=?", (log_id,)).fetchone()
    if not row or row["undone"]:
        return {"ok": False, "message": "合并记录不存在或已撤销"}
    loser, winner = row["loser_id"], row["winner_id"]
    try:
        ev = json.loads(row["evidence_json"] or "{}")
    except Exception:
        ev = {}
    moved = ev.get("moved", {})
    restored = 0
    for table, ids in moved.items():
        if not ids or not re.fullmatch(r"[a-z_]+", str(table)):
            continue
        marks = ",".join("?" for _ in ids)
        try:
            c.execute("UPDATE %s SET customer_id=? WHERE id IN (%s)" %
                      (table, marks), [loser] + list(ids))
            restored += len(ids)
        except Exception:
            pass
    # 回迁联系人并清理合并产生的临时联系人记录
    for cc_id in (ev.get("moved_contacts") or []):
        try:
            c.execute("UPDATE customer_contacts SET customer_id=? WHERE id=?", (loser, int(cc_id)))
            restored += 1
        except Exception:
            pass
    for cc_id in (ev.get("created_contacts") or []):
        try:
            c.execute("DELETE FROM customer_contacts WHERE id=? AND source='merged_contact'", (int(cc_id),))
        except Exception:
            pass
    c.execute("DELETE FROM entity_aliases WHERE entity_type='customer' "
              "AND entity_id=? AND (source LIKE '%+merged' OR source='merged_company')",
              (winner,))
    try:
        cur = c.execute("SELECT COALESCE(merged_names,'') FROM customers WHERE id=?",
                        (winner,)).fetchone()[0]
        lname = c.execute("SELECT company_name FROM customers WHERE id=?",
                          (loser,)).fetchone()
        if lname:
            kept = [x for x in (cur or "").split("\n") if x.strip() and x != lname[0]]
            c.execute("UPDATE customers SET merged_names=? WHERE id=?",
                      ("\n".join(kept), winner))
    except Exception:
        pass
    c.execute("UPDATE customers SET status='active',merged_into=NULL WHERE id=?", (loser,))
    c.execute("UPDATE customers SET inquiry_count=(SELECT COUNT(*) FROM inquiries "
              "WHERE customer_id=?) WHERE id=?", (winner, winner))
    c.execute("UPDATE entity_merge_log SET undone=1,undo_at=? WHERE id=?",
              (now_str(), log_id))
    add_activity(c, loser, "merge", "customer", winner,
                 "撤销合并", "已回迁 %d 条关联记录到原档案" % restored)
    return {"ok": True, "restored": restored,
            "message": "已撤销合并并回迁 %d 条关联记录；建议核对双方档案字段" % restored}


def verify_domain(domain: str) -> dict:
    """可选联网核验：只抓该域名首页的 title / meta description。"""
    domain = re.sub(r"[^a-z0-9.\-]", "", (domain or "").lower())
    if not domain or "." not in domain or is_free_domain(domain):
        return {"ok": False, "message": "域名无效或为免费邮箱，已跳过"}
    url = "https://" + domain + "/"
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (compatible; InquiryCRM/3.0; local-verify)"})
        with __import__("netfix").urlopen(req, timeout=6) as r:
            raw = r.read(65536)
            final_url = r.geturl()
        enc = "utf-8"
        m = re.search(rb'charset=["\']?([\w\-]+)', raw[:2048], re.I)
        if m:
            enc = m.group(1).decode("ascii", "replace")
        text = raw.decode(enc, "replace")
        title = re.search(r"(?is)<title[^>]*>(.*?)</title>", text)
        desc = re.search(
            r'(?is)<meta[^>]+name=["\']description["\'][^>]+content=["\'](.*?)["\']', text)
        if not desc:
            desc = re.search(
                r'(?is)<meta[^>]+content=["\'](.*?)["\'][^>]+name=["\']description["\']',
                text)
        clean = lambda s: re.sub(r"\s+", " ", html_lib.unescape(
            re.sub(r"<[^>]+>", "", s or ""))).strip()[:300]
        t, d = clean(title.group(1) if title else ""), clean(desc.group(1) if desc else "")
        hits = _evidence_hits(t + " " + d)
        return {"ok": True, "domain": domain, "url": final_url,
                "title": t, "description": d, "hits": hits,
                "guess": "logistics" if (hits["identity"] or
                                         (hits["self_intro"] and hits["brands"]))
                         else ("buyer" if hits["buyer"] else "unknown"),
                "message": "已获取公开首页信息（未上传任何业务数据）"}
    except Exception as e:
        return {"ok": False, "domain": domain,
                "message": "未获取到公开首页信息：%s" % str(e)[:120]}


def backfill_activities(c) -> int:
    """把历史邮件/跟进/待办/合同回填成客户时间线（幂等，按 kind+ref 判重）。"""
    sources = [
        ("email", "inquiries",
         "SELECT id,customer_id,COALESCE(received_at,created_at) AS ts,"
         "'收到邮件：' || COALESCE(subject,'') AS title,"
         "COALESCE(from_name,'') || ' <' || COALESCE(from_email,'') || '>' AS summary "
         "FROM inquiries WHERE customer_id IS NOT NULL"),
        ("followup", "follow_ups",
         "SELECT id,customer_id,COALESCE(follow_up_time,created_at) AS ts,"
         "'跟进记录' AS title,COALESCE(content,'') AS summary "
         "FROM follow_ups WHERE customer_id IS NOT NULL"),
        ("todo", "todos",
         "SELECT id,customer_id,COALESCE(created_at,due_date) AS ts,"
         "'待办：' || COALESCE(title,'') AS title,COALESCE(summary,'') AS summary "
         "FROM todos WHERE customer_id IS NOT NULL"),
        ("note", "contracts",
         "SELECT id,customer_id,COALESCE(signing_date,created_at) AS ts,"
         "'合同：' || COALESCE(title,'') AS title,"
         "COALESCE(contract_number,'') AS summary "
         "FROM contracts WHERE customer_id IS NOT NULL"),
    ]
    added = 0
    for kind, ref, sql in sources:
        for r in c.execute(sql).fetchall():
            if c.execute("SELECT 1 FROM activities WHERE kind=? AND ref_type=? "
                         "AND ref_id=?", (kind, ref, r["id"])).fetchone():
                continue
            c.execute(
                "INSERT INTO activities(customer_id,ts,kind,ref_type,ref_id,title,"
                "summary,actor,created_at) VALUES(?,?,?,?,?,?,?,'system',?)",
                (r["customer_id"], r["ts"] or now_str(), kind, ref, r["id"],
                 r["title"], r["summary"][:400], now_str()))
            added += 1
    return added


def infer_stages(c) -> int:
    """按已有业务数据推断销售阶段初值；手动改过的阶段不被覆盖。"""
    cur = c.execute(
        "UPDATE customers SET stage=CASE "
        "WHEN EXISTS(SELECT 1 FROM contracts ct WHERE ct.customer_id=customers.id) "
        "  THEN 'contract' "
        "WHEN EXISTS(SELECT 1 FROM inquiries i WHERE i.customer_id=customers.id "
        "            AND i.status='quoted') THEN 'quoted' "
        "WHEN (SELECT COUNT(*) FROM inquiries i WHERE i.customer_id=customers.id)>=8 "
        "  AND EXISTS(SELECT 1 FROM attachments a JOIN inquiries i2 ON i2.id=a.inquiry_id "
        "             WHERE i2.customer_id=customers.id) THEN 'sample' "
        "WHEN EXISTS(SELECT 1 FROM inquiries i WHERE i.customer_id=customers.id) "
        "  THEN 'contacted' ELSE 'lead' END "
        "WHERE stage IS NULL OR stage='lead' OR stage=''")
    return cur.rowcount


def add_activity(c, customer_id, kind, ref_type="", ref_id=None,
                 title="", summary="", actor="system") -> None:
    if not customer_id:
        return
    c.execute("INSERT INTO activities(customer_id,ts,kind,ref_type,ref_id,title,"
              "summary,actor,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
              (customer_id, now_str(), kind, ref_type, ref_id, title, summary,
               actor, now_str()))


def customer_360(c, cid: int) -> dict:
    row = c.execute("SELECT * FROM customers WHERE id=?", (cid,)).fetchone()
    if not row:
        return {"ok": False, "message": "客户不存在"}
    prof = c.execute("SELECT * FROM customer_profiles WHERE customer_id=?",
                     (cid,)).fetchone()
    d = dict(row)
    d["profile"] = dict(prof) if prof else {}
    d["level_label"] = {"A": "A 重点客户", "B": "B 常规客户",
                        "C": "C 观察客户"}.get(d.get("importance"), "B 常规客户")
    d["type_label"] = ENTITY_LABEL.get(d.get("entity_type"), "待判定")
    try:
        d["type_evidence_parsed"] = json.loads(d.get("type_evidence") or "{}")
    except Exception:
        d["type_evidence_parsed"] = {}
    d["merged_names_list"] = [x for x in str(d.get("merged_names") or "").split("\n")
                              if x.strip()]
    d["timeline"] = [dict(r) for r in c.execute(
        "SELECT * FROM activities WHERE customer_id=? ORDER BY ts DESC,id DESC "
        "LIMIT 80", (cid,))]
    d["follow_ups"] = [dict(r) for r in c.execute(
        "SELECT * FROM follow_ups WHERE customer_id=? ORDER BY follow_up_time DESC "
        "LIMIT 40", (cid,))]
    d["inquiries"] = [dict(r) for r in c.execute(
        "SELECT id,subject,received_at,status,score,entity_type FROM inquiries "
        "WHERE customer_id=? ORDER BY received_at DESC LIMIT 30", (cid,))]
    d["todos"] = [dict(r) for r in c.execute(
        "SELECT id,title,status,priority,due_date FROM todos WHERE customer_id=? "
        "ORDER BY id DESC LIMIT 30", (cid,))]
    d["projects"] = [dict(r) for r in c.execute(
        "SELECT id,code,name,status,stage,due_date FROM projects WHERE customer_id=? "
        "ORDER BY id DESC", (cid,))]
    d["aliases"] = [dict(r) for r in c.execute(
        "SELECT * FROM entity_aliases WHERE entity_type='customer' AND entity_id=? "
        "ORDER BY confidence DESC", (cid,))]
    d["stats"] = {
        "inquiries": c.execute("SELECT COUNT(*) FROM inquiries WHERE customer_id=?",
                               (cid,)).fetchone()[0],
        "attachments": c.execute(
            "SELECT COUNT(*) FROM attachments a JOIN inquiries i ON i.id=a.inquiry_id "
            "WHERE i.customer_id=?", (cid,)).fetchone()[0],
        "follow_ups": c.execute("SELECT COUNT(*) FROM follow_ups WHERE customer_id=?",
                                (cid,)).fetchone()[0],
        "open_todos": c.execute("SELECT COUNT(*) FROM todos WHERE customer_id=? "
                                "AND status='open'", (cid,)).fetchone()[0],
        "amount": c.execute("SELECT COALESCE(SUM(amount),0) FROM finance "
                            "WHERE customer_id=?", (cid,)).fetchone()[0],
    }
    return {"ok": True, "item": d}


def pipeline(c, scope_sql: str = "", scope_args: tuple | list = ()) -> dict:
    from core import STAGES, STAGE_LABEL
    has_visits = bool(c.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='customer_visits'"
    ).fetchone())
    has_pay = bool(c.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='pay_contracts'"
    ).fetchone())
    v_cols = (
        ",(SELECT COUNT(*) FROM customer_visits v WHERE v.customer_id=cu.id AND COALESCE(v.deleted_at,'')='') AS visit_count"
        ",(SELECT MAX(COALESCE(NULLIF(v.visit_date,''), substr(v.created_at,1,10))) FROM customer_visits v WHERE v.customer_id=cu.id AND COALESCE(v.deleted_at,'')='') AS last_visit_at"
    ) if has_visits else ",0 AS visit_count,'' AS last_visit_at"
    p_cols = (
        ",(SELECT COALESCE(SUM(MAX(COALESCE(pc.original_value,0)-COALESCE((SELECT SUM(r.amount) FROM pay_receipts r WHERE r.contract_id=pc.id),0),0)),0) "
        "FROM pay_contracts pc WHERE pc.customer_id=cu.id AND COALESCE(pc.deleted_at,'')='') AS owing"
        ",(SELECT pc.currency FROM pay_contracts pc WHERE pc.customer_id=cu.id AND COALESCE(pc.deleted_at,'')='' LIMIT 1) AS owing_cur"
    ) if has_pay else ",0 AS owing,'' AS owing_cur"
    where = ["COALESCE(cu.deleted_at,'')=''", "(cu.merged_into IS NULL OR cu.merged_into=0)"]
    args = list(scope_args or [])
    if scope_sql:
        where.append(scope_sql)
    rows = [dict(r) for r in c.execute(
        "SELECT cu.id,cu.company_name,cu.contact_person,cu.email,cu.importance,cu.entity_type,cu.stage,"
        "cu.country,cu.next_action,cu.next_action_at,cu.owner,"
        "(SELECT MAX(received_at) FROM inquiries i WHERE i.customer_id=cu.id) AS last_at,"
        "(SELECT COUNT(*) FROM todos t WHERE t.customer_id=cu.id AND t.status='open') AS open_todos" +
        v_cols + p_cols + " FROM customers cu WHERE " + " AND ".join(where) +
        " ORDER BY cu.last_inquiry_at DESC", args)]
    cols = {s: [] for s in STAGES}
    for r in rows:
        r["level_label"] = {"A": "A 重点客户", "B": "B 常规客户",
                            "C": "C 观察客户"}.get(r.get("importance"), "B 常规客户")
        r["type_label"] = ENTITY_LABEL.get(r.get("entity_type"), "待判定")
        r["overdue"] = bool(r["next_action_at"] and
                            r["next_action_at"][:10] < datetime.now().strftime("%Y-%m-%d"))
        cols.get(r["stage"] or "lead", cols["lead"]).append(r)
    return {"stages": [{"key": s, "label": STAGE_LABEL[s], "items": cols[s]}
                       for s in STAGES],
            "total": len(rows)}
