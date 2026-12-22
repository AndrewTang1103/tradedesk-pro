# -*- coding: utf-8 -*-
"""逐封邮件性质分类器：基于完整正文判定 真正询盘 / 事务性 / 广告 / 其他往来。

与旧的关键词打分不同，这里的关键处理是：
1. 先剥离引用块与签名，只保留「本封邮件自己写的内容」；
2. 事务性执行信号优先于询价词，避免订单执行邮件被误判为询盘；
3. 只有出现明确「新需求 / 请求报价」动作才算真正询盘；
4. 广告/系统邮件直接过滤，不进入任何整理结果；
5. 同时抽取项目或公司分组键，供分组分层呈现。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from core import BASE, now_str
from todo import clean_body

OVERRIDE_PATH = BASE / "data" / "mail_overrides.json"

CATEGORY_LABEL = {
    "inquiry": "真正询盘",
    "transactional": "事务性工作邮件",
    "other": "其他往来",
    "ad": "广告/系统（忽略）",
}

# ---------------------------------------------------------------- 正文清洗

def current_body(raw: str) -> str:
    """只保留本封邮件自己的话：去引用、去签名、去旧邮件头。"""
    text = clean_body(raw or "")
    if len(text.strip()) < 25:
        lines = [l for l in (raw or "").replace("\r\n", "\n").split("\n")
                 if not l.lstrip().startswith(">")]
        text = "\n".join(lines)
        text = re.sub(r"(?im)^\s*(from|sent|to|cc|subject)\s*:.*$", " ", text)
        text = text[:1600]
    text = re.sub(r"\[cid:[^\]]+\]", " ", text, flags=re.I)
    text = re.sub(r"(?i)https?://\S+", " ", text)
    text = re.sub(r"[ \t\xa0]+", " ", text)
    return text.strip()[:12000]


def is_reply(subject: str) -> bool:
    return bool(re.match(r"(?i)^\s*(re|fw|fwd|答复|回复|转发)\s*(?:\[\d+\])?\s*[:：]", subject or ""))


# ---------------------------------------------------------------- 信号词

AD_SENDER = re.compile(
    r"(?i)(noreply|no-reply|donotreply|newsletter|marketing|notifications?@|"
    r"showguide|arcadiala|info@|promo|digest@|bounce|mailer-daemon)")
AD_TEXT = re.compile(
    r"(?i)(unsubscribe|newsletter|promotional|promotion|webinar|marketing campaign|"
    r"opt[- ]out|click here to|view in browser|exhibition invitation|"
    r"退订|订阅|推广|广告|会刊|展位|展会邀请|行业资讯|营销|促销|优惠活动|"
    r"strategic platform evolution|quick check-in|great news|loading date is here|"
    r"next loading date|the vista \|)")
AD_FOLDER = re.compile(r"(订阅|推广|广告|垃圾|行业资讯)")

# 硬执行信号：已有订单/单据/款项在执行（出现这些，即使正文提到 quotation 也不是新询盘）
TXN_ORDER = re.compile(
    r"(?i)("
    r"\bPO[- ]?\d{4,}|purchase order|revised order|order confirmation|"
    r"contract (no|number)|sales contract|signed contract|sign and stamp|stamp and sign|"
    r"bank guarantee|\bBG\b|proforma invoice|commercial invoice|invoice paid|"
    r"\bL/C\b|bank details|advance payment|we paid|payment has been|"
    r"SASO|SABER|bill of lading|\bB/L\b|\bMBL\b|\bCOO\b|NCD letter|duty bayan|"
    r"draft bank guarantee|customs duties|delivery delay|shipment status|"
    r"保函|函证|付款|发票|报关|清关|提单|订舱|回签|盖章|"
    r"acknowledgement|please proceed accordingly|approved by management|"
    r"keep (us|you) posted|well received|well noted|sounds good|"
    r"will review|will revert|will come back|"
    r"teams meeting|meeting invite|meeting invitation|"
    r"revised purchase order|temporary suspension of vendor"
    r")")
# 软信号：询价邮件里也会出现（付款条款、HS 码、图纸澄清），不能单独判定为事务邮件
TXN_SOFT = re.compile(
    r"(?i)(payment terms|HS code|customs clearance|clearing|shipment|delivery|"
    r"loading (date|plan)|drawing|clarification|\bBOQ\b|图纸|澄清|规格确认|"
    r"please advise|please confirm|please check|kindly check|for your review|"
    r"for your reference|attached (is|are|herein)|please find attached|"
    r"as discussed|status|update|thank you|thanks|received|noted|"
    r"确认收到|请查收|请确认|请查|附件)")

# 明确的新需求 / 请求报价动作（不含 "we need to" 这类普通表达）
INQ_STRONG = re.compile(
    r"(?i)("
    r"\bRFQ\b|request for quotation|request for quote|quotation (is )?requested|"
    r"request for price offer|price offer|request for proposal|"
    r"invites? your (formal |competitive )?quotation|invitation to (bid|tender)|"
    r"official quotation|competitive quotation|"
    r"please (kindly )?quote|kindly quote|"
    r"(please |kindly )?(send|provide|submit) (us )?(your |a |the )?"
    r"(best |official |competitive |formal |revised )?(quotation|quote|offer|bid|proposal)|"
    r"provide (us with )?(a |your )?(quotation|quote|offer)|"
    r"we would like to (request|inquire|enquire)|we are (interested|looking) (in|for)|"
    r"we (need|require) (a |your )?(quotation|quote|pricing|price list)|"
    r"intends? to purchase|we are approaching you|"
    r"submit your (bid|tender|quotation)|tender document|bid document|"
    r"询价|请报价|请提供报价|求购|采购需求|报价单|请报价格|能否报价|需要报价|烦请报"
    r")")
INQ_NEED = re.compile(
    r"(?i)(we need|we require|we are looking for|we intend to purchase|"
    r"our (client|customer) (needs|requires|is looking)|"
    r"需要采购|拟采购|希望采购|需要以下|请提供.*价格)")
QTY = re.compile(
    r"(?i)(\b\d[\d,.]*\s*(sqm|m2|m²|tons?|kg|pcs|sets?|containers?|mm|meters?)\b|"
    r"\d[\d,.]*\s*(平方米|吨|件|套|米))")
PRODUCT = re.compile(
    r"(?i)(sandwich panel|pu panel|pir panel|rockwool|eps panel|steel structure|"
    r"color coated|ppgi|ppgl|roofing sheet|wall panel|cladding|cold room|"
    r"purlin|girt|gable panel|single sheet|夹芯板|彩钢|钢结构|屋面板|檩条|墙面板)")
INQ_ATTACH = re.compile(r"(?i)(rfq|inquiry|enquiry|tender|\bboq\b|quotation\s*(sheet|format)|specification)")
TXN_ATTACH = re.compile(
    r"(?i)(invoice|\bbl\b|\bmbl\b|packing list|contract|\bpo\d|drawing|"
    r"shop dwg|ncd|bayan|saso|saber|bank|guarantee|\bci\b|\bpl\b)")


# ---------------------------------------------------------------- 项目 / 公司分组

SYSTEM_FOLDERS = {"收件箱", "已发送", "已删除", "草稿箱", "垃圾邮件", "红旗邮件", "发件箱",
                  "本地草稿", "本地回收站", "本地临时", "inbox", "sent", "drafts",
                  "trash", "junk", "spam", "deleted", "outbox", ""}

# 同一主体的不同写法合并，避免同一家公司被拆成多个分组
GROUP_ALIAS = {
    "obeikan": "OBEIKAN 玻璃厂（Obeikan）",
    "obeikan glass company": "OBEIKAN 玻璃厂（Obeikan）",
    "obeikan glass": "OBEIKAN 玻璃厂（Obeikan）",
    "obeikan 玻璃厂": "OBEIKAN 玻璃厂（Obeikan）",
    "ogc": "OGC 2nd Line · 钢结构",
    "ogc-hb": "OGC-HB 运输报关",
    "baydo": "BAYDO",
    "jexteriors": "JEXTERIORS",
    "bfm": "BF Teams",
    "bf teams": "BF Teams",
    "akwaba éléphant d'or（个人）": "AKWABA 项目（科特迪瓦）",
    "akwabaelephantdor": "AKWABA 项目（科特迪瓦）",
    "akkakappaghana": "GH-2026-DMA 加纳项目（Akkakappaghana）",
    "gh-2026-dma 加纳项目": "GH-2026-DMA 加纳项目（Akkakappaghana）",
    "ekkanoo": "Ekkanoo 车棚扩建",
    "bf teams": "BF Teams 图纸往来",
    "bfm": "BF Teams 图纸往来",
    "gmail": "个人客户 / 未归属",
    "hotmail": "个人客户 / 未归属",
    "outlook": "个人客户 / 未归属",
    "yahoo": "个人客户 / 未归属",
    "odoo": "ConstructAfrica 平台通知",
    "showguide": "展会会务通知",
    "arcadiala": "行业订阅",
}
FREE_MAIL = {"gmail.com", "hotmail.com", "outlook.com", "yahoo.com", "yahoo.co.uk",
             "163.com", "126.com", "qq.com", "foxmail.com", "icloud.com", "me.com"}

PROJECT_RULES = [
    (r"(?i)OGC[-\s]?HB|运输报关", "OGC-HB 运输报关"),
    (r"(?i)OGC[-\s]?(2nd|second)[-\s]?line.*檩条|檩条", "OGC 2nd Line · 檩条"),
    (r"(?i)OGC[-\s]?(2nd|second)[-\s]?line|OGC 二期|Float Line II", "OGC 2nd Line · 钢结构"),
    (r"(?i)OBEIKAN.*玻璃|玻璃厂|OBEIKAN GLASS", "OBEIKAN 玻璃厂（Obeikan）"),
    (r"(?i)JGC|DUO-00\d|PAPUA LNG|E002150", "JGC · PAPUA LNG 项目"),
    (r"(?i)PO-?25001331|PO-?26000957|PO1421H", "PO 订单执行"),
    (r"(?i)HUAWEI|华为|Orange|津巴布韦", "华为数据中心项目"),
    (r"(?i)MAPINGA", "Mapinga Food Factory"),
    (r"(?i)DR\.?\s*MA|LEVEL 2 STORAGE", "Dr. Ma 仓储项目"),
    (r"(?i)GH-\d{4}-DMA|AKKAKAPPAGHANA", "GH-2026-DMA 加纳项目"),
    (r"(?i)G462|GUELCOS|BRAZIL", "G462 巴西夹芯板"),
    (r"(?i)RAC\b|RACENG", "RAC 项目"),
    (r"(?i)PRECISION|普利森", "PRECISION 普利森"),
    (r"(?i)SASO|SABER|CERTIFICATION REQUIREMENT", "SASO / 认证事务"),
    (r"(?i)BANK GUARANTEE|函证|BANK INFORMATION", "银行保函 / 财务函证"),
    (r"(?i)几内亚|GUINEA", "几内亚钢结构"),
    (r"(?i)RFQ-PEB|PEB Warehouse|WATER FACTORY", "PEB Warehouse / Water Factory 项目"),
    (r"(?i)BF[- ]?TEAMS|BF TEAMS", "BF Teams 图纸往来"),
    (r"(?i)NIGERIA|尼加拉瓜|住房", "尼加拉瓜保障房"),
    (r"(?i)EKKANOO|CAR PARK SHADE", "Ekkanoo 车棚扩建"),
]

COMPANY_FALLBACK = re.compile(r"(?i)(obeikan|huawei|jgc|twc|guelcos|ekkanoo|baydo|"
                              r"estimconstruction|akkakappaghana|shpws|dml|bf[- ]?teams|"
                              r"novu|arcelik|raceng|idealjed|clicks|jexteriors|qai)")


def domain_company(email: str) -> str:
    addr = (email or "").lower()
    if "@" not in addr:
        return "未知公司"
    dom = addr.rsplit("@", 1)[-1]
    parts = [p for p in dom.split(".") if p]
    generic = {"co", "com", "net", "org", "gov", "edu", "ac", "info", "biz", "sa"}
    main = parts[0]
    if len(parts) >= 3 and parts[-2] not in generic and len(parts[-2]) > 2:
        main = parts[-2]
    return main.replace("-", " ").title()


def project_group(row: dict, body: str, customer_name: str) -> tuple[str, str]:
    folder = (row.get("folder") or "").strip()
    subject = row.get("subject") or ""
    hay = folder + " " + subject + " " + body[:600]
    if (folder and folder not in SYSTEM_FOLDERS and not AD_FOLDER.search(folder)
            and not re.search(r"展会|建筑建材展", folder)):
        for pat, name in PROJECT_RULES:
            if re.search(pat, folder):
                return name, "project"
        return GROUP_ALIAS.get(folder.lower(), folder), "project"
    for pat, name in PROJECT_RULES:
        if re.search(pat, hay):
            return name, "project"
    m = COMPANY_FALLBACK.search(hay)
    if m:
        key = m.group(1).lower().replace("-", " ")
        return GROUP_ALIAS.get(key, key.upper().replace("-", " ")), "company"
    sender_domain = (row.get("from_email") or "").rsplit("@", 1)[-1].lower()
    if sender_domain in FREE_MAIL:
        return "个人客户 / 未归属", "company"
    name = (customer_name or "").strip()
    if not name or name.lower() in ("未知客户", "about duowei union group"):
        name = domain_company(row.get("from_email") or "")
    return GROUP_ALIAS.get((name or "").strip().lower(), name) or "未分组", "company"


# ---------------------------------------------------------------- 主分类

def classify_mail(row: dict, attachments: list[dict] | None = None,
                  customer_name: str = "") -> dict:
    attachments = attachments or []
    subject = row.get("subject") or ""
    raw = row.get("body_text") or ""
    body = current_body(raw)
    low = body.lower()
    folder = row.get("folder") or ""
    sender = row.get("from_email") or ""
    att_names = " ".join(a.get("file_name", "") for a in attachments)
    reasons = []

    # 1) 广告 / 营销 / 系统通知 —— 直接忽略
    ad_score = 0
    if AD_FOLDER.search(folder):
        ad_score += 3; reasons.append("归入订阅/推广文件夹")
    if AD_SENDER.search(sender):
        ad_score += 2; reasons.append("营销/系统发件地址")
    if AD_TEXT.search(subject):
        ad_score += 3; reasons.append("主题含营销/退订特征")
    if AD_TEXT.search(body[:2500]):
        ad_score += 2; reasons.append("正文含营销/退订特征")
    if re.search(r"(?i)(automatic reply|out of office|mail delivery|delivery failure)", subject):
        ad_score += 4; reasons.append("系统自动回复/退信")
    if re.search(r"(?i)\((?:autoresponse|auto.?response)\)|automatic reply", subject):
        ad_score += 5; reasons.append("自动回复")
    if re.search(r"(?i)(we have received your email|due to high email volumes|"
                 r"merci de l.intérêt|talebiniz hakkında|new exhibitor inquiry|"
                 r"booth sales|金蝶发票云|数电发票|审核通过|审核不通过)",
                 subject + " " + body[:600]):
        ad_score += 4; reasons.append("系统/会务通知")
    if AD_SENDER.search(sender) and re.search(r"展会|资料表|配置表|收集|审核|会刊", subject):
        ad_score += 3; reasons.append("展会会务批量通知")
    # 业务系统通知不算广告（如 JGC 供应商平台停用通知）
    biz_notice = bool(re.search(r"(?i)(vendor access|job code|project\s*:)", body[:1200]))
    if (ad_score >= 4 and not biz_notice) or ad_score >= 8:
        group, gtype = project_group(row, body, customer_name)
        return {"id": row["id"], "category": "ad", "confidence": 0.95,
                "reason": "；".join(reasons[:3]), "group": group,
                "group_type": gtype, "review": False, "body_excerpt": body[:200]}

    # 2) 事务性执行信号（硬信号才足以压过询价动作）
    order_hits = [m.group(0) for m in TXN_ORDER.finditer(body[:4000])]
    soft_hits = [m.group(0) for m in TXN_SOFT.finditer(body[:4000])]
    txn_att = bool(TXN_ATTACH.search(att_names))
    reply = is_reply(subject)
    teams = bool(re.search(r"(?i)microsoft teams|teams meeting|meeting invitation",
                           body[:600]))

    # 3) 明确的新需求 / 请求报价动作
    inq_strong = [m.group(0) for m in INQ_STRONG.finditer(body[:4000])]
    inq_need = bool(INQ_NEED.search(body[:4000]))
    qty = bool(QTY.search(body[:4000]))
    product = bool(PRODUCT.search(body[:4000]) or PRODUCT.search(subject))
    inq_att = bool(INQ_ATTACH.search(att_names))
    received_quote = bool(re.search(
        r"(?i)(thank you for (your )?quotation|well received your quotation|"
        r"收到.{0,6}报价|报价收到|we will review (it|the quotation)|"
        r"thank you for your prompt response)", body[:1500]))

    if order_hits:
        reasons.append("执行信号：" + "、".join(list(dict.fromkeys(order_hits))[:4]))
    if inq_strong:
        reasons.append("询价动作：" + "、".join(list(dict.fromkeys(inq_strong))[:3]))

    group, gtype = project_group(row, body, customer_name)

    exec_signal = bool(order_hits) or txn_att or \
        (len(soft_hits) >= 4 and not inq_strong)
    short_reply = reply and len(body) < 420
    if teams:
        cat, conf = "transactional", 0.9
        reasons.append("会议/协调邀请")
    elif inq_strong and not order_hits and not received_quote:
        cat, conf = "inquiry", 0.92
        if inq_att:
            conf = 0.96; reasons.append("附件为 RFQ/招标/规格文件")
        if qty and product:
            conf = min(0.98, conf + 0.03); reasons.append("含数量与产品需求")
        if reply and len(body) < 300:
            conf = 0.7; reasons.append("回复链中的询价，需复核")
    elif exec_signal or short_reply:
        cat, conf = "transactional", 0.9 if exec_signal else 0.75
        reasons.append("订单执行/事务往来，非新询盘")
    elif inq_need and qty and product and not exec_signal:
        cat, conf = "inquiry", 0.8
        reasons.append("新需求描述（数量+产品+需求动作）")
    elif inq_att and not exec_signal and not received_quote and (inq_need or product):
        cat, conf = "inquiry", 0.78
        reasons.append("附件为询价类文件")
    elif soft_hits:
        cat, conf = "transactional", 0.65
        reasons.append("一般性确认/资料往来")
    elif len(body) < 60 and not inq_strong:
        cat, conf = "transactional", 0.6
        reasons.append("短确认邮件")
    else:
        cat, conf = "other", 0.5
        reasons.append("无明显新需求或执行信号，保留待查")

    review = (cat == "inquiry" and conf < 0.88) or (cat == "other") or \
             (cat == "transactional" and bool(inq_strong)) or conf < 0.7
    return {"id": row["id"], "category": cat, "confidence": round(conf, 2),
            "reason": "；".join(dict.fromkeys(reasons))[:300],
            "group": group, "group_type": gtype, "review": bool(review),
            "body_excerpt": re.sub(r"\s+", " ", body)[:220]}


# ---------------------------------------------------------------- 覆写与批量

def load_overrides() -> dict:
    if OVERRIDE_PATH.exists():
        try:
            return json.loads(OVERRIDE_PATH.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def apply_overrides(result: dict, overrides: dict) -> dict:
    o = overrides.get(str(result["id"]))
    if not o:
        return result
    if o.get("category"):
        result["category"] = o["category"]
        result["confidence"] = 1.0
        result["reason"] = (result["reason"] + "；人工复核：" +
                            o.get("note", "逐封确认")).strip("；")
        result["review"] = False
        result["reviewed"] = True
    if o.get("group"):
        result["group"] = o["group"]
        result["group_type"] = o.get("group_type", result["group_type"])
    return result
