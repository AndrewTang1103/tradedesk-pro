# -*- coding: utf-8 -*-
"""v6.0 客户进库的两条路：从邮箱发现客户、从 Excel 导入客户。

从邮箱发现
- 扫描已同步的全部邮件（不只是询盘）、你发出去的邮件收件人、来信里一起抄送的同事，
  按「公司邮箱域名」把联系人归到同一家公司；用免费邮箱（gmail、163…）的按人算。
- 清洗：联系人姓名去引号和多余格式、邮箱统一小写、公司名取签名里出现最多的写法、国家取多数、电话规整。
- 去重：同一家公司的不同域名（obeikan.com / obeikan.com.sa）合成一家；再和客户库比对——
  邮箱或域名一致 = 已在库里（只补空白字段、加联系人）；公司名很像 = 疑似重复（你来选合并还是新建）。
- 分类：终端客户、贸易商/经销商、承包商/设计院、物流/货代、供应商、服务机构（银行/检验/展会/平台）、
  同事（自己公司域名）、广告/系统邮件。每家都写明判断依据，可以改。
- 只列候选，你勾选后才进库；不要的可以「忽略」，下次不再出现。

从 Excel 导入
- 认 .xlsx / .csv（老的 .xls 请先另存为 .xlsx）。自动找表头行、按中英文列名对上字段，可以手动改。
- 每行清洗、校验，同一个文件里重复的行先合并，再和客户库比对：新客户 / 已在库里 / 疑似重复。
- 已在库里的默认只补空白字段，也可以选「用表格覆盖」。每次导入都能整批撤销。
"""
from __future__ import annotations

import difflib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from core import (FREE_DOMAINS, company_key, company_domain_key, domain_of, load_config,
                  now_str, log, ENTITY_LABEL, DEFAULT_CONFIG)

KINDS = {
    "buyer": "终端客户", "distributor": "贸易商/经销商", "contractor": "承包商/设计院",
    "logistics": "物流/货代", "supplier": "供应商", "service": "服务机构",
    "internal": "同事", "junk": "广告/系统", "unknown": "待判定",
}
IMPORTABLE = ("buyer", "distributor", "contractor", "logistics", "supplier", "service", "unknown")
DEFAULT_PICK = ("buyer", "distributor", "contractor")

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-']+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")

JUNK_SENDER = re.compile(
    r"(?i)^(no-?reply|do-?not-?reply|donotreply|noreply|mailer-daemon|postmaster|bounce[s]?|newsletter|"
    r"news|marketing|notifications?|notify|alerts?|system|support|service|info@.*(alibaba|made-in-china)|"
    r"digest|promo|account|billing|webmaster|admin|auto|robot|reply)[@._-]")
JUNK_DOMAINS = (
    "alibaba.com", "alibaba-inc.com", "aliyun.com", "made-in-china.com", "globalsources.com", "linkedin.com",
    "facebookmail.com", "facebook.com", "google.com", "googlemail.com", "microsoft.com", "office365.com",
    "outlook.office365.com", "apple.com", "zoom.us", "dingtalk.com", "wechat.com", "tencent.com",
    "mailchimp.com", "sendgrid.net", "amazonses.com", "hubspot.com", "salesforce.com", "github.com",
    "anthropic.com", "openai.com", "deepseek.com", "aisstream.io", "x.com", "twitter.com", "youtube.com",
    "tradekey.com", "ec21.com", "indiamart.com", "tradeindia.com", "europages.com",
)
SERVICE_WORDS = (
    "bank", "banque", "banco", "insurance", "sinosure", "inspection", "certification", "certificate",
    "sgs", "intertek", "bureau veritas", "tuv", "tüv", "saso", "exhibition", "expo", "fair", "messe",
    "canton fair", "chamber of commerce", "consulate", "embassy", "customs", "audit", "accounting",
    "law firm", "legal", "translation", "software", "cloud", "hosting", "marketing agency", "seo",
    "银行", "保险", "中信保", "检验", "认证", "展会", "会展", "商会", "海关", "律师", "会计", "翻译",
)
SERVICE_DOMAINS = re.compile(r"(?i)(bank|banque|sgs\.|intertek|bureauveritas|tuv|sinosure|expo|fair|messe|\.gov(\.|$))")
DISTRIBUTOR_WORDS = (
    "trading", "traders", "general trading", "import", "importer", "export", "distributor", "distribution",
    "dealer", "wholesale", "agency", "agent", "supply", "supplies", "merchandise", "commercial", "est.",
    "贸易", "经销", "代理", "进出口",
)
CONTRACTOR_WORDS = (
    "contracting", "contractor", "contractors", "construction", "constructions", "engineering", "engineers",
    "epc", "consultant", "consultants", "consulting", "design", "architect", "architects", "builders",
    "building systems", "steel structures", "infrastructure", "projects", "project management",
    "承包", "工程", "设计院", "建设", "建筑", "施工",
)
BUYER_WORDS = (
    "factory", "manufacturing", "plant", "industries", "industrial", "glass", "cement", "food", "dairy",
    "farm", "poultry", "hospital", "university", "school", "hotel", "mall", "developer", "development",
    "real estate", "properties", "owner", "procurement", "purchasing", "rfq", "request for quotation",
    "inquiry", "enquiry", "quotation", "工厂", "业主", "采购", "询价",
)
SUPPLIER_HINT = re.compile(r"(?i)(we are (a|an|the)? ?(leading )?(manufacturer|factory|supplier|producer)|"
                           r"our (factory|mill|production line)|price list attached|our best price|"
                           r"原材料|钢厂|报价如下|我司报价)")
OWN_TITLES = re.compile(r"(?i)\b(mr|mrs|ms|miss|dr|eng|engr|eng\.)\.?\s+")


# ---------------------------------------------------------------- 表
def ensure(c) -> None:
    c.executescript("""
    CREATE TABLE IF NOT EXISTS customer_contacts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        customer_id INTEGER NOT NULL, name TEXT DEFAULT '', email TEXT DEFAULT '', phone TEXT DEFAULT '',
        position TEXT DEFAULT '', source TEXT DEFAULT '', mails_in INTEGER DEFAULT 0, mails_out INTEGER DEFAULT 0,
        first_seen TEXT DEFAULT '', last_seen TEXT DEFAULT '', created_at TEXT
    );
    CREATE UNIQUE INDEX IF NOT EXISTS ux_contacts_email ON customer_contacts(customer_id, email);
    CREATE TABLE IF NOT EXISTS discover_ignore (
        key TEXT PRIMARY KEY, label TEXT DEFAULT '', created_at TEXT
    );
    CREATE TABLE IF NOT EXISTS customer_imports (
        id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, file_name TEXT DEFAULT '', created INTEGER DEFAULT 0,
        updated INTEGER DEFAULT 0, skipped INTEGER DEFAULT 0, created_ids TEXT DEFAULT '[]',
        snapshot TEXT DEFAULT '{}', undone INTEGER DEFAULT 0, created_at TEXT
    );
    """)


# ---------------------------------------------------------------- 清洗
def clean_email(s: str) -> str:
    m = EMAIL_RE.search(s or "")
    return m.group(0).strip(".'").lower() if m else ""


def clean_person(name: str, email: str = "") -> str:
    """联系人姓名：去引号、去邮箱、去「via xx」、Last, First 调成 First Last、全大写/全小写改首字母大写。"""
    s = (name or "").strip().strip("\"'“”‘’<>")
    s = EMAIL_RE.sub("", s)
    s = re.sub(r"(?i)\s+(via|on behalf of)\s+.*$", "", s)
    s = re.sub(r"[\[\(（].*?[\]\)）]", "", s)
    s = re.sub(r"\s+", " ", s).strip(" ,;-_|")
    if re.fullmatch(r"[A-Za-z' \-]+,\s*[A-Za-z' \-]+", s):
        last, first = [x.strip() for x in s.split(",", 1)]
        s = first + " " + last
    if s and (s.isupper() or s.islower()) and re.search(r"[A-Za-z]", s):
        s = " ".join(w.capitalize() if len(w) > 2 or w.islower() else w for w in s.lower().split())
    if not s and email:
        local = email.split("@")[0]
        if not re.search(r"\d{3,}|^(info|sales|admin|office|contact|purchase|procurement|enquiry|inquiry|export|import|hr|account)", local, re.I):
            parts = [p for p in re.split(r"[._\-]+", local) if p.isalpha() and len(p) > 1]
            if 1 <= len(parts) <= 3:
                s = " ".join(p.capitalize() for p in parts)
    return s[:60]


def clean_company(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "")
    s = re.sub(r"\s+", " ", s).strip(" ,;:，。；：-_|\"'")
    if s.endswith(".") and not re.search(r"(?i)\b(co|ltd|inc|corp|est|llc|plc|bhd|pte|s\.a|w\.l\.l)\.$", s):
        s = s.rstrip(".")
    s = s.lstrip(".")
    s = re.sub(r"(?i)^(re|fw|fwd)\s*:\s*", "", s)
    if s.islower() and re.search(r"[a-z]", s):
        s = s.title()
    s = re.sub(r"(?i)\bco\.\s*,?\s*ltd\.?", "Co., Ltd.", s)
    s = re.sub(r"(?i)\bllc\b", "LLC", s)
    return s[:120]


def clean_phone(s: str) -> str:
    s = (s or "").strip()
    if not s:
        return ""
    s = re.sub(r"[^\d+()\-\s/]", " ", s)
    s = re.sub(r"\s+", " ", s).strip(" -/")
    digits = re.sub(r"\D", "", s)
    if not 6 <= len(digits) <= 18:
        return ""
    if s.startswith("00"):
        s = "+" + s[2:]
    return s[:40]


def clean_country(s: str) -> str:
    s = (s or "").strip()
    if not s:
        return ""
    try:
        import geo
        name = geo.normalize_country(s)[0]
        if name:
            return name
    except Exception:
        pass
    return s[:40]


def clean_website(s: str) -> str:
    s = (s or "").strip().lower()
    if not s:
        return ""
    s = re.sub(r"^https?://", "", s).strip("/ ")
    if not re.match(r"^[a-z0-9.\-]+\.[a-z]{2,}(/.*)?$", s):
        return ""
    return "https://" + s.split("/")[0]


def reg_domain(dom: str) -> str:
    """mail.obeikan.com.sa → obeikan.com.sa（取公司注册的那一段）。"""
    parts = [p for p in (dom or "").lower().split(".") if p]
    if len(parts) <= 2:
        return ".".join(parts)
    if parts[-2] in ("co", "com", "net", "org", "gov", "edu", "ac") and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def domain_company(dom: str) -> str:
    main = reg_domain(dom).split(".")[0]
    return clean_company(main.replace("-", " ").title()) if main else ""


# ---------------------------------------------------------------- 客户库索引
class Library:
    """客户库的查找表：按邮箱、域名、公司名主键、别名找已有客户。"""

    def __init__(self, c):
        self.by_email, self.by_dom, self.by_key, self.rows = {}, {}, {}, {}
        active = "(merged_into IS NULL OR merged_into=0) AND COALESCE(deleted_at,'')=''"
        for r in c.execute("SELECT id, company_name, email, website, phone, mobile, country, contact_person, address, "
                           "position, entity_type, importance, notes FROM customers WHERE " + active):
            r = dict(r)
            self.rows[r["id"]] = r
            e = clean_email(r["email"])
            if e:
                self.by_email.setdefault(e, r["id"])
                dk = company_domain_key(e)
                if dk:
                    self.by_dom.setdefault(reg_domain(domain_of(e)), r["id"])
            w = clean_website(r["website"])
            if w:
                self.by_dom.setdefault(reg_domain(w[8:]), r["id"])
            k = company_key(r["company_name"])
            if k and len(k) >= 3:
                self.by_key.setdefault(k, r["id"])
        try:
            for r in c.execute("SELECT customer_id, email FROM customer_contacts"):
                if r["customer_id"] in self.rows and r["email"]:
                    self.by_email.setdefault(r["email"].lower(), r["customer_id"])
        except Exception:
            pass
        try:
            for r in c.execute("SELECT entity_id, alias_norm FROM entity_aliases WHERE entity_type='customer'"):
                if r["entity_id"] in self.rows and r["alias_norm"] and len(r["alias_norm"]) >= 3:
                    self.by_key.setdefault(r["alias_norm"], r["entity_id"])
        except Exception:
            pass
        self.keys = list(self.by_key.items())

    def match(self, company: str, emails: list, domains: list) -> dict:
        """返回 {status: existing/similar/new, id, name, how, score}。"""
        for e in emails:
            if e in self.by_email:
                return self._hit("existing", self.by_email[e], "邮箱 %s 已在库里" % e)
        for d in domains:
            if d and d in self.by_dom:
                return self._hit("existing", self.by_dom[d], "同一个公司域名 %s" % d)
        k = company_key(company)
        if k and len(k) >= 3 and k in self.by_key:
            return self._hit("existing", self.by_key[k], "公司名一致")
        if k and len(k) >= 4:
            best, bid = 0.0, None
            for kk, cid in self.keys:
                if abs(len(kk) - len(k)) > max(6, len(k) // 2):
                    continue
                s = difflib.SequenceMatcher(None, k, kk).ratio()
                if s > best:
                    best, bid = s, cid
            if bid and best >= 0.86:
                return self._hit("similar", bid, "公司名很像（%d%%）" % round(best * 100), best)
        return {"status": "new"}

    def _hit(self, status, cid, how, score=1.0):
        r = self.rows.get(cid) or {}
        return {"status": status, "id": cid, "name": r.get("company_name", ""), "how": how, "score": round(score, 2)}


# ---------------------------------------------------------------- 分类
def classify(company: str, domains: list, emails: list, texts: str, subjects: str, cats: Counter,
             own: set, is_free: bool) -> tuple:
    """返回 (类型, 依据)。"""
    if any(d in own or any(d.endswith("." + o) for o in own) for d in domains):
        return "internal", "自己公司的邮箱域名"
    total = sum(cats.values()) or 1
    if any(d in JUNK_DOMAINS or any(d.endswith("." + j) for j in JUNK_DOMAINS) for d in domains):
        return "junk", "平台/系统通知域名"
    if emails and all(JUNK_SENDER.search(e) for e in emails):
        return "junk", "系统或群发邮箱（noreply / newsletter 之类）"
    if cats.get("ad", 0) / total >= 0.6:
        return "junk", "邮件大多被判成广告/系统"
    name = (company or "").lower()
    low = (texts or "").lower()
    subj = (subjects or "").lower()
    try:
        import entity
        ev_name = entity._evidence_hits(company + " " + " ".join(domains))
        ev_body = entity._evidence_hits(texts)
        intro = False
        for m in entity.SELF_INTRO.finditer(texts or ""):
            w = (texts or "")[m.start():m.start() + 140].lower()
            if any(x in w for x in entity.LOGISTICS_IDENTITY + entity.LOGISTICS_BRANDS):
                intro = True
                break
    except Exception:
        ev_name, ev_body, intro = {"identity": [], "brands": []}, {"identity": [], "brands": []}, False
    if ev_name["identity"] or ev_name["brands"]:
        return "logistics", "公司名里有货代/船公司字样：%s" % "、".join((ev_name["identity"] + ev_name["brands"])[:2])
    if intro:
        return "logistics", "签名或自我介绍是货代/物流公司"
    hit = lambda words, s: [w for w in words if re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", s)]
    sv = hit(SERVICE_WORDS, name) or [d for d in domains if SERVICE_DOMAINS.search(d)]
    if sv:
        return "service", "银行/检验/展会/机构：%s" % sv[0]
    cn = any(d.endswith(".cn") or d.endswith(".com.cn") for d in domains) or bool(re.search(r"[一-鿿]{2,}(有限公司|公司|厂)", company or ""))
    if cn or SUPPLIER_HINT.search(texts or ""):
        if len(ev_body.get("identity") or []) >= 2:
            return "logistics", "国内公司，往来内容是订舱/报关"
        return "supplier", "国内公司或自称工厂/供应商" if cn else "邮件里自称工厂/供应商"
    ct = hit(CONTRACTOR_WORDS, name)
    if ct:
        return "contractor", "公司名里有「%s」" % ct[0]
    ds = hit(DISTRIBUTOR_WORDS, name)
    if ds:
        return "distributor", "公司名里有「%s」" % ds[0]
    by = hit(BUYER_WORDS, name)
    inq = cats.get("inquiry", 0) + cats.get("transactional", 0)
    if by:
        return "buyer", "公司名里有「%s」" % by[0]
    ct2 = hit(CONTRACTOR_WORDS[:12], low[:4000])
    if ct2 and inq:
        return "contractor", "签名里有「%s」" % ct2[0]
    if inq:
        return "buyer", "有 %d 封询盘或业务往来" % inq
    if is_free:
        return "unknown", "免费邮箱，邮件里看不出身份"
    if hit(BUYER_WORDS, subj):
        return "buyer", "邮件标题是询价/项目"
    return "unknown", "证据不足"


# ---------------------------------------------------------------- 从邮箱发现
def discover(c, limit_mails: int = 30000) -> dict:
    ensure(c)
    cfg = load_config()
    rules = cfg.get("rules", DEFAULT_CONFIG["rules"])
    own = {d.lower() for d in rules.get("own_domains", [])}
    for acct in (cfg.get("imap") or {}, cfg.get("smtp") or {}):
        u = str(acct.get("user") or "") if isinstance(acct, dict) else ""
        if "@" in u:
            own.add(reg_domain(domain_of(u)))
    excluded = [t.lower() for t in rules.get("exclude_senders", [])]
    ignored = {r[0] for r in c.execute("SELECT key FROM discover_ignore")}

    people = {}          # email → 统计

    def person(e):
        p = people.get(e)
        if not p:
            p = people[e] = {"email": e, "names": Counter(), "in": 0, "out": 0, "cc": 0, "first": "", "last": "",
                             "companies": Counter(), "countries": Counter(), "phones": Counter(), "cats": Counter(),
                             "texts": [], "subjects": [], "inq": 0}
        return p

    def seen(p, when):
        when = (when or "")[:19]
        if when:
            p["first"] = min(p["first"] or when, when)
            p["last"] = max(p["last"], when)

    n_mail = 0
    rows = c.execute("SELECT from_name, from_email, to_addr, subject, received_at, body_text, company, country, phone, "
                     "COALESCE(mail_category,'') AS cat, is_inquiry FROM inquiries ORDER BY received_at DESC LIMIT ?",
                     (limit_mails,)).fetchall()
    for r in rows:
        n_mail += 1
        e = clean_email(r["from_email"])
        if not e or any(t in e for t in excluded):
            continue
        p = person(e)
        p["in"] += 1
        seen(p, r["received_at"])
        nm = clean_person(r["from_name"], e)
        if nm:
            p["names"][nm] += 1
        if r["company"]:
            p["companies"][clean_company(r["company"])] += 1
        if r["country"]:
            p["countries"][r["country"]] += 1
        if r["phone"]:
            ph = clean_phone(r["phone"])
            if ph:
                p["phones"][ph] += 1
        p["cats"][r["cat"] or ("inquiry" if r["is_inquiry"] else "other")] += 1
        if r["is_inquiry"]:
            p["inq"] += 1
        if len(p["texts"]) < 3:
            p["texts"].append((r["body_text"] or "")[-1200:])
        if len(p["subjects"]) < 4:
            p["subjects"].append(r["subject"] or "")
        # 来信里一起收信/抄送的人：和发件人同一个公司域名的，算同一家公司的联系人
        for e2 in set(clean_email(x) for x in re.split(r"[,;]", r["to_addr"] or "")):
            if e2 and e2 != e and reg_domain(domain_of(e2)) == reg_domain(domain_of(e)) and domain_of(e2) not in FREE_DOMAINS:
                q = person(e2)
                q["cc"] += 1
                seen(q, r["received_at"])
    try:
        for r in c.execute("SELECT to_email, sent_at FROM sent_mails ORDER BY sent_at DESC LIMIT ?", (limit_mails,)):
            for e in set(clean_email(x) for x in re.split(r"[,;]", r["to_email"] or "")):
                if e:
                    p = person(e)
                    p["out"] += 1
                    seen(p, r["sent_at"])
    except Exception:
        pass

    # 按公司归组：企业域名按注册域名，免费邮箱按人
    groups = defaultdict(list)
    for e, p in people.items():
        d = domain_of(e)
        key = ("d:" + reg_domain(d)) if d and d not in FREE_DOMAINS else ("e:" + e)
        groups[key].append(p)

    lib = Library(c)
    items = []
    for key, ps in groups.items():
        doms = sorted({reg_domain(domain_of(p["email"])) for p in ps})
        is_free = key.startswith("e:")
        comp = Counter()
        for p in ps:
            comp.update({k: v for k, v in p["companies"].items() if k})
        company = ""
        for name, _ in comp.most_common(5):
            if name and not re.fullmatch(r"(?i)(gmail|yahoo|hotmail|outlook|qq|163)", name):
                company = name
                break
        if not company:
            if is_free:
                best = max(ps, key=lambda p: p["in"] + p["out"])
                nm = best["names"].most_common(1)[0][0] if best["names"] else best["email"].split("@")[0]
                company = nm + "（个人）"
            else:
                company = domain_company(doms[0])
        ps.sort(key=lambda p: (p["in"] + p["out"] * 2 + p["cc"] * 0.3), reverse=True)
        contacts = [{"name": (p["names"].most_common(1)[0][0] if p["names"] else clean_person("", p["email"])),
                     "email": p["email"], "in": p["in"], "out": p["out"], "cc": p["cc"], "last": p["last"][:10]}
                    for p in ps if p["in"] or p["out"] or p["cc"] >= 2][:12]
        if not contacts:
            continue
        cats = Counter()
        for p in ps:
            cats.update(p["cats"])
        texts = "\n".join(t for p in ps for t in p["texts"])[:8000]
        subjects = " | ".join(s for p in ps for s in p["subjects"])[:600]
        kind, why = classify(company, doms, [x["email"] for x in contacts], texts, subjects, cats, own, is_free)
        countries = Counter()
        phones = Counter()
        for p in ps:
            countries.update(p["countries"])
            phones.update(p["phones"])
        country = clean_country(countries.most_common(1)[0][0]) if countries else ""
        if not country and doms and not is_free:
            tld = doms[0].rsplit(".", 1)[-1]
            country = clean_country({"sa": "Saudi Arabia", "ae": "UAE", "qa": "Qatar", "kw": "Kuwait", "om": "Oman",
                                     "bh": "Bahrain", "eg": "Egypt", "jo": "Jordan", "iq": "Iraq", "tr": "Turkey",
                                     "in": "India", "pk": "Pakistan", "bd": "Bangladesh", "lk": "Sri Lanka",
                                     "vn": "Vietnam", "th": "Thailand", "my": "Malaysia", "id": "Indonesia",
                                     "ph": "Philippines", "au": "Australia", "nz": "New Zealand", "za": "South Africa",
                                     "ng": "Nigeria", "ke": "Kenya", "tz": "Tanzania", "gh": "Ghana", "ma": "Morocco",
                                     "dz": "Algeria", "de": "Germany", "fr": "France", "it": "Italy", "es": "Spain",
                                     "uk": "United Kingdom", "nl": "Netherlands", "pl": "Poland", "ru": "Russia",
                                     "br": "Brazil", "mx": "Mexico", "cl": "Chile", "pe": "Peru", "ca": "Canada",
                                     "cn": "China", "kr": "South Korea", "jp": "Japan", "sg": "Singapore"}.get(tld, ""))
        emails = [x["email"] for x in contacts]
        m = lib.match(company, emails, [] if is_free else doms)
        mails_in = sum(p["in"] for p in ps)
        mails_out = sum(p["out"] for p in ps)
        inq = sum(p["inq"] for p in ps)
        first = min((p["first"] for p in ps if p["first"]), default="")
        last = max((p["last"] for p in ps), default="")
        item = {"key": key, "company": company, "kind": kind, "kind_label": KINDS[kind], "why": why,
                "country": country, "phone": phones.most_common(1)[0][0] if phones else "",
                "website": "" if is_free else "https://" + doms[0], "domains": [] if is_free else doms,
                "contacts": contacts, "mails_in": mails_in, "mails_out": mails_out, "inquiries": inq,
                "first": first[:10], "last": last[:10], "free_mail": is_free, "subjects": [s for p in ps for s in p["subjects"]][:3],
                "match": m, "ignored": key in ignored}
        if m["status"] == "existing":
            row = lib.rows.get(m["id"]) or {}
            fill = [lab for f, lab, v in (("country", "国家", country), ("phone", "电话", item["phone"]),
                                         ("website", "网站", item["website"]), ("contact_person", "联系人", contacts[0]["name"]),
                                         ("email", "邮箱", contacts[0]["email"])) if v and not (row.get(f) or "").strip()]
            known = {e for e, cid in lib.by_email.items() if cid == m["id"]}
            new_people = [x for x in contacts if x["email"] not in known]
            item["fill"] = fill
            item["new_contacts"] = len(new_people)
            item["useful"] = bool(fill or new_people)
        item["pick"] = (m["status"] == "new" and kind in DEFAULT_PICK and not item["ignored"]
                        and (mails_out > 0 or inq > 0 or mails_in >= 2))
        items.append(item)

    # 同一家公司用了几个域名（obeikan.com / obeikan.com.sa）：公司名主键相同的合成一家
    merged, by_ck = [], {}
    for it in sorted(items, key=lambda x: (x["match"]["status"] != "existing", -(x["mails_in"] + x["mails_out"]))):
        ck = company_key(it["company"]) if not it["free_mail"] else ""
        if ck and len(ck) >= 4 and ck in by_ck and it["kind"] not in ("internal", "junk"):
            host = by_ck[ck]
            host["contacts"] = (host["contacts"] + it["contacts"])[:12]
            host["domains"] = sorted(set(host["domains"] + it["domains"]))
            host["mails_in"] += it["mails_in"]
            host["mails_out"] += it["mails_out"]
            host["inquiries"] += it["inquiries"]
            host["first"] = min(filter(None, (host["first"], it["first"])), default="")
            host["last"] = max(host["last"], it["last"])
            host["also_keys"] = host.get("also_keys", []) + [it["key"]]
            for k in ("country", "phone"):
                host[k] = host[k] or it[k]
            if host["match"]["status"] == "existing":
                known = {e for e, cid in lib.by_email.items() if cid == host["match"]["id"]}
                host["new_contacts"] = sum(1 for x in host["contacts"] if x["email"] not in known)
                host["useful"] = bool(host.get("fill") or host["new_contacts"])
            elif it["match"]["status"] == "existing":
                host["match"] = it["match"]
            continue
        if ck and len(ck) >= 4:
            by_ck[ck] = it
        merged.append(it)
    items = merged

    order = {"new": 0, "similar": 1, "existing": 2}
    items.sort(key=lambda x: (x["ignored"], x["kind"] in ("internal", "junk"), order[x["match"]["status"]],
                              -(x["mails_out"] * 2 + x["mails_in"] + x["inquiries"] * 3)))
    counts = Counter(x["kind"] for x in items if not x["ignored"])
    status = Counter(x["match"]["status"] for x in items if not x["ignored"] and x["kind"] not in ("internal", "junk"))
    return {"ok": True, "items": items, "mails": n_mail, "people": len(people), "companies": len(items),
            "counts": {k: counts.get(k, 0) for k in KINDS}, "status": dict(status),
            "ignored": sum(1 for x in items if x["ignored"]), "kinds": KINDS}


# ---------------------------------------------------------------- 写入（两条路共用）
FIELDS = ("company_name", "contact_person", "position", "email", "phone", "mobile", "country", "address",
          "website", "category", "notes", "importance", "entity_type", "stage", "background", "next_action")


def _snapshot(c, cid) -> dict:
    r = c.execute("SELECT " + ",".join(FIELDS) + " FROM customers WHERE id=?", (cid,)).fetchone()
    return dict(r) if r else {}


def _upsert_contacts(c, cid, contacts, source) -> int:
    n = 0
    for x in contacts or []:
        e = clean_email(x.get("email"))
        if not e and not x.get("name"):
            continue
        cur = c.execute("INSERT OR IGNORE INTO customer_contacts(customer_id, name, email, phone, position, source, mails_in, "
                        "mails_out, first_seen, last_seen, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (cid, clean_person(x.get("name") or "", e), e, clean_phone(x.get("phone") or ""),
                         (x.get("position") or "")[:60], source, int(x.get("in") or 0), int(x.get("out") or 0),
                         x.get("first") or "", x.get("last") or "", now_str()))
        n += cur.rowcount or 0
    return n


def _link_mails(c, cid, emails) -> int:
    """把这些联系人发来的、还没归到客户的邮件挂到这个客户名下。"""
    n = 0
    for e in emails:
        if not e:
            continue
        cur = c.execute("UPDATE inquiries SET customer_id=? WHERE customer_id IS NULL AND lower(from_email)=?", (cid, e))
        n += cur.rowcount or 0
    if n:
        r = c.execute("SELECT MIN(received_at), MAX(received_at), SUM(is_inquiry) FROM inquiries WHERE customer_id=?", (cid,)).fetchone()
        c.execute("UPDATE customers SET first_inquiry_at=COALESCE(first_inquiry_at, ?), last_inquiry_at=?, "
                  "inquiry_count=? WHERE id=?", (r[0], r[1], int(r[2] or 0), cid))
    return n


def _unique_name(c, name) -> str:
    base, n, out = name, 1, name
    while c.execute("SELECT 1 FROM customers WHERE company_name=?", (out,)).fetchone():
        n += 1
        out = "%s (%d)" % (base, n)
    return out


def _create(c, vals: dict, source: str) -> int:
    vals = {k: v for k, v in vals.items() if k in FIELDS and v not in (None, "")}
    vals["company_name"] = _unique_name(c, vals.get("company_name") or "未命名客户")
    vals.setdefault("importance", "B")
    vals.setdefault("entity_type", "unknown")
    cols = list(vals) + ["source", "status", "created_at"]
    cur = c.execute("INSERT INTO customers(" + ",".join(cols) + ") VALUES (" + ",".join("?" * len(cols)) + ")",
                    list(vals.values()) + [source, "active", now_str()])
    return cur.lastrowid


def _update(c, cid: int, vals: dict, overwrite: bool) -> list:
    row = _snapshot(c, cid)
    sets = {}
    for k, v in vals.items():
        if k not in FIELDS or k == "company_name" or v in (None, ""):
            continue
        cur = row.get(k)
        cur = cur.strip() if isinstance(cur, str) else cur
        if k == "entity_type" and cur == "unknown":
            cur = ""                      # 「待判定」当作空白
        if k == "notes" and cur and v not in cur:
            sets[k] = cur + "\n" + v       # 备注追加，不覆盖
        elif not cur or (overwrite and str(cur) != str(v)):
            sets[k] = v
    if sets:
        c.execute("UPDATE customers SET " + ",".join(k + "=?" for k in sets) + " WHERE id=?", list(sets.values()) + [cid])
    return list(sets)


def _after(c, cid, company, how, kind_label=""):
    try:
        import entity
        k = company_key(company)
        if k:
            c.execute("INSERT OR IGNORE INTO entity_aliases(entity_type, entity_id, alias, alias_norm, source, confidence, created_at) "
                      "VALUES ('customer',?,?,?,?,1,?)", (cid, company, k, how, now_str()))
        entity.add_activity(c, cid, "note", "customers", cid, how, kind_label, "user")
    except Exception:
        pass


def apply_discovered(c, p: dict) -> dict:
    """勾选的候选进库。每条 {key, action: create/merge/ignore, company, kind, country, target_id, contacts, ...}"""
    ensure(c)
    created, updated, ignored, linked = [], {}, 0, 0
    for it in p.get("items") or []:
        act = it.get("action") or "create"
        keys = [it.get("key")] + list(it.get("also_keys") or [])
        if act == "ignore":
            for k in keys:
                if k:
                    c.execute("INSERT OR REPLACE INTO discover_ignore(key, label, created_at) VALUES (?,?,?)",
                              (k, it.get("company") or "", now_str()))
            ignored += 1
            continue
        if act == "unignore":
            for k in keys:
                c.execute("DELETE FROM discover_ignore WHERE key=?", (k,))
            continue
        contacts = it.get("contacts") or []
        emails = [clean_email(x.get("email")) for x in contacts if clean_email(x.get("email"))]
        kind = it.get("kind") if it.get("kind") in ENTITY_LABEL else "unknown"
        vals = {"company_name": clean_company(it.get("company") or ""), "country": clean_country(it.get("country")),
                "phone": clean_phone(it.get("phone")), "website": clean_website(it.get("website")),
                "contact_person": contacts[0].get("name") if contacts else "", "email": emails[0] if emails else "",
                "entity_type": kind}
        tid = int(it.get("target_id") or 0)
        if act == "merge" and tid:
            snap = _snapshot(c, tid)
            if not snap:
                continue
            changed = _update(c, tid, {k: v for k, v in vals.items() if k != "entity_type"}, overwrite=False)
            if changed:
                updated.setdefault(tid, {k: snap.get(k) for k in changed})
            cid = tid
            _after(c, cid, vals["company_name"], "从邮箱补充资料")
        else:
            cid = _create(c, vals, "mail_discover")
            created.append(cid)
            _after(c, cid, vals["company_name"], "从邮箱发现建档", KINDS.get(it.get("kind"), ""))
        _upsert_contacts(c, cid, contacts, "mail")
        linked += _link_mails(c, cid, emails)
        try:
            c.execute("UPDATE customers SET type_confidence=?, type_evidence=? WHERE id=? AND COALESCE(type_evidence,'') IN ('','{}')",
                      (0.6, json.dumps({"rule": "邮箱发现", "why": it.get("why") or ""}, ensure_ascii=False), cid))
        except Exception:
            pass
    rec = None
    if created or updated:
        cur = c.execute("INSERT INTO customer_imports(kind, file_name, created, updated, created_ids, snapshot, created_at) "
                        "VALUES ('mail','邮箱发现',?,?,?,?,?)", (len(created), len(updated), json.dumps(created),
                                                              json.dumps(updated, ensure_ascii=False), now_str()))
        rec = cur.lastrowid
    c.commit()
    msg = []
    if created:
        msg.append("新建 %d 家" % len(created))
    if updated:
        msg.append("补充 %d 家已有客户" % len(updated))
    if linked:
        msg.append("挂上 %d 封邮件" % linked)
    if ignored:
        msg.append("忽略 %d 家" % ignored)
    return {"ok": True, "created": len(created), "updated": len(updated), "ignored": ignored, "linked": linked,
            "import_id": rec, "message": "，".join(msg) or "没有变化"}


# ---------------------------------------------------------------- Excel 导入
COLUMN_WORDS = {
    "company_name": ["公司名称", "公司", "客户名称", "客户名", "客户", "单位名称", "单位", "企业名称", "company name", "company",
                     "customer name", "customer", "client name", "client", "organization", "organisation", "account name", "firm", "buyer"],
    "contact_person": ["联系人", "联系人姓名", "姓名", "名字", "contact person", "contact name", "contact", "name", "full name", "person"],
    "first_name": ["first name", "firstname", "given name", "名"],
    "last_name": ["last name", "lastname", "surname", "family name", "姓"],
    "position": ["职位", "职务", "头衔", "title", "position", "job title", "designation", "role"],
    "email": ["邮箱", "电子邮件", "电子邮箱", "邮件", "邮件地址", "email", "e-mail", "email address", "mail", "e-mail address"],
    "phone": ["电话", "座机", "固话", "联系电话", "办公电话", "tel", "telephone", "phone", "office phone", "phone number", "landline"],
    "mobile": ["手机", "手机号", "移动电话", "whatsapp", "mobile", "cell", "cellphone", "mobile phone", "wechat", "微信"],
    "country": ["国家", "国家/地区", "国家地区", "地区", "country", "country/region", "nation", "region"],
    "city": ["城市", "city", "town"],
    "address": ["地址", "公司地址", "详细地址", "address", "company address", "street"],
    "website": ["网站", "网址", "官网", "公司网站", "website", "web site", "web", "url", "homepage"],
    "importance": ["重要级别", "客户级别", "客户等级", "级别", "等级", "重要性", "level", "grade", "priority", "rating"],
    "entity_type": ["客户类型", "实体类型", "类型", "customer type", "type", "company type", "business type"],
    "category": ["分类", "行业", "所属行业", "产品", "category", "industry", "sector", "product", "products"],
    "stage": ["销售阶段", "阶段", "跟进阶段", "stage", "status", "sales stage"],
    "notes": ["备注", "说明", "附注", "notes", "note", "remark", "remarks", "comment", "comments", "memo"],
    "background": ["客户背景", "背景", "简介", "公司简介", "background", "description", "profile"],
    "next_action": ["下一步行动", "下一步", "next action", "next step"],
    "source_channel": ["来源", "渠道", "客户来源", "source", "channel", "lead source"],
    "skip": ["客户id", "id", "序号", "编号", "no", "no.", "#", "询盘数", "未完成待办", "附件数", "财务金额¥",
             "首次询盘", "最近询盘", "建档时间", "系统建议"],
}
FIELD_LABEL = {
    "company_name": "公司名称", "contact_person": "联系人", "first_name": "名（First name）", "last_name": "姓（Last name）",
    "position": "职位", "email": "邮箱", "phone": "电话", "mobile": "手机/WhatsApp", "country": "国家",
    "city": "城市", "address": "地址", "website": "网站", "importance": "重要级别", "entity_type": "客户类型",
    "category": "分类/行业", "stage": "销售阶段", "notes": "备注", "background": "客户背景",
    "next_action": "下一步行动", "source_channel": "来源（写进备注）", "skip": "不导入",
}
TYPE_WORDS = {"终端客户": "buyer", "终端": "buyer", "end user": "buyer", "end customer": "buyer", "owner": "buyer", "buyer": "buyer",
              "贸易商": "distributor", "经销商": "distributor", "代理": "distributor", "distributor": "distributor",
              "trader": "distributor", "trading": "distributor", "dealer": "distributor", "importer": "distributor",
              "承包商": "contractor", "总包": "contractor", "设计院": "contractor", "contractor": "contractor", "epc": "contractor",
              "consultant": "contractor", "物流": "logistics", "货代": "logistics", "forwarder": "logistics", "logistics": "logistics",
              "供应商": "supplier", "工厂": "supplier", "supplier": "supplier", "服务": "service", "银行": "service", "service": "service",
              "待判定": "unknown"}
STAGE_WORDS = {"线索": "lead", "lead": "lead", "已联系": "contacted", "contacted": "contacted", "已报价": "quoted", "quoted": "quoted",
               "样品": "sample", "打样": "sample", "sample": "sample", "合同": "contract", "contract": "contract",
               "成交": "won", "won": "won", "流失": "lost", "lost": "lost"}


def _norm_head(s) -> str:
    return re.sub(r"[\s_:：*（）()]+", " ", str(s or "")).strip().lower()


def guess_mapping(header: list) -> dict:
    out, used = {}, set()
    for i, h in enumerate(header):
        hn = _norm_head(h)
        if not hn:
            continue
        best = None
        for field, words in COLUMN_WORDS.items():
            for w in words:
                wn = _norm_head(w)
                if hn == wn:
                    best = (field, 3)
                    break
                if len(wn) >= 3 and (hn.startswith(wn) or wn in hn) and (not best or best[1] < 2):
                    best = (field, 2)
            if best and best[1] == 3:
                break
        if best and (best[0] == "skip" or best[0] not in used):
            out[i] = best[0]
            if best[0] != "skip":
                used.add(best[0])
    return out


def find_header(rows: list) -> int:
    """前 15 行里认得出最多列名的那一行就是表头。"""
    best, idx = 0, 0
    for i, r in enumerate(rows[:15]):
        m = guess_mapping(r)
        score = sum(1 for f in m.values() if f != "skip")
        if score > best:
            best, idx = score, i
    return idx if best >= 1 else 0


def read_table(path: Path) -> dict:
    import payment_ai
    ext = path.suffix.lower()
    if ext in (".xlsx", ".xlsm"):
        r = payment_ai._read_xlsx(path)
    elif ext in (".csv", ".txt", ".tsv"):
        r = payment_ai._read_csv(path)
    elif ext == ".xls":
        return {"ok": False, "message": "这是老版 Excel（.xls），请在 Excel 里「另存为 .xlsx」再导入"}
    else:
        return {"ok": False, "message": "只认 .xlsx 和 .csv 文件"}
    return r


def _norm_level(v) -> str:
    s = str(v or "").strip().upper()
    if not s:
        return ""
    if s[0] in "ABC":
        return s[0]
    if any(w in s for w in ("重点", "重要", "VIP", "KEY", "HIGH")):
        return "A"
    if any(w in s for w in ("观察", "低", "LOW", "COLD")):
        return "C"
    return "B"


def _norm_type(v) -> str:
    s = str(v or "").strip().lower()
    for w, t in TYPE_WORDS.items():
        if w in s:
            return t
    return ""


def clean_row(raw: dict) -> tuple:
    """一行原始值 → (清洗后的字段, 问题列表, 额外联系人)。"""
    v = {k: re.sub(r"\s+", " ", str(x or "")).strip() for k, x in raw.items()}
    issues, extra = [], []
    out = {}
    emails = EMAIL_RE.findall(v.get("email", "") + " " + v.get("contact_person", ""))
    emails = list(dict.fromkeys(e.lower().strip(".'") for e in emails))
    if v.get("email") and not emails:
        issues.append("邮箱格式不对：%s" % v["email"][:40])
    out["email"] = emails[0] if emails else ""
    name = v.get("contact_person") or (v.get("first_name", "") + " " + v.get("last_name", "")).strip()
    out["contact_person"] = clean_person(name, out["email"])
    for e in emails[1:]:
        extra.append({"name": "", "email": e})
    out["company_name"] = clean_company(v.get("company_name", ""))
    if not out["company_name"] and out["email"]:
        d = domain_of(out["email"])
        if d and d not in FREE_DOMAINS:
            out["company_name"] = domain_company(d)
            issues.append("公司名按邮箱域名推断")
        elif out["contact_person"]:
            out["company_name"] = out["contact_person"] + "（个人）"
    out["position"] = v.get("position", "")[:60]
    out["phone"] = clean_phone(v.get("phone", ""))
    out["mobile"] = clean_phone(v.get("mobile", ""))
    if v.get("phone") and not out["phone"]:
        issues.append("电话看不出号码")
    out["country"] = clean_country(v.get("country", ""))
    addr = v.get("address", "")
    if v.get("city") and v["city"].lower() not in addr.lower():
        addr = (v["city"] + ", " + addr).strip(", ")
    out["address"] = addr[:200]
    out["website"] = clean_website(v.get("website", ""))
    if not out["website"] and out["email"]:
        d = domain_of(out["email"])
        if d and d not in FREE_DOMAINS:
            out["website"] = "https://" + reg_domain(d)
    out["importance"] = _norm_level(v.get("importance"))
    out["entity_type"] = _norm_type(v.get("entity_type"))
    out["category"] = v.get("category", "")[:60]
    st = v.get("stage", "").lower()
    out["stage"] = next((s for w, s in STAGE_WORDS.items() if w in st), "")
    notes = v.get("notes", "")
    if v.get("source_channel"):
        notes = ("来源：" + v["source_channel"] + ("；" + notes if notes else ""))
    out["notes"] = notes[:1000]
    out["background"] = v.get("background", "")[:2000]
    out["next_action"] = v.get("next_action", "")[:200]
    out = {k: x for k, x in out.items() if x}
    return out, issues, extra


def excel_preview(c, path: Path, file_name: str, sheet: int = 0, header_row=None, mapping=None) -> dict:
    ensure(c)
    t = read_table(path)
    if not t.get("ok"):
        return {"ok": False, "message": t.get("message", "读不出表格")}
    sheets = t["sheets"]
    sheet = max(0, min(int(sheet or 0), len(sheets) - 1))
    rows = sheets[sheet]["rows"]
    if not rows:
        return {"ok": False, "message": "这个工作表是空的"}
    h = find_header(rows) if header_row in (None, "") else max(0, min(int(header_row), len(rows) - 1))
    header = [str(x) for x in rows[h]]
    mp = {int(k): v for k, v in (mapping or {}).items() if v} if mapping else guess_mapping(header)
    if not any(f in ("company_name", "email", "contact_person") for f in mp.values()):
        return {"ok": False, "message": "没认出公司名称或邮箱这一列，请在下面手动指定每一列是什么",
                "sheets": [s["name"] for s in sheets], "sheet": sheet, "header_row": h, "header": header,
                "mapping": {str(k): v for k, v in mp.items()}, "fields": FIELD_LABEL, "rows": [], "need_mapping": True,
                "samples": [[str(x) for x in r] for r in rows[h + 1:h + 4]]}
    lib = Library(c)
    seen, out = {}, []
    for ri, r in enumerate(rows[h + 1:], start=h + 2):
        raw = {}
        for ci, field in mp.items():
            if field == "skip" or ci >= len(r):
                continue
            val = str(r[ci] or "").strip()
            if val:
                raw[field] = (raw[field] + " " + val) if field in raw else val
        if not raw:
            continue
        vals, issues, extra = clean_row(raw)
        if not vals.get("company_name") and not vals.get("email"):
            out.append({"row": ri, "vals": vals, "issues": ["没有公司名也没有邮箱，跳过"], "status": "skip"})
            continue
        dk = company_key(vals.get("company_name", "")) or vals.get("email", "")
        if dk in seen:                                     # 同一个文件里重复：合到前一行
            host = out[seen[dk]]
            for k, x in vals.items():
                if not host["vals"].get(k):
                    host["vals"][k] = x
                elif k == "email" and x != host["vals"][k]:
                    host["extra"].append({"name": vals.get("contact_person", ""), "email": x, "phone": vals.get("mobile") or vals.get("phone", "")})
            host["dup_rows"].append(ri)
            continue
        m = lib.match(vals.get("company_name", ""), [vals["email"]] if vals.get("email") else [],
                      [reg_domain(domain_of(vals["email"]))] if vals.get("email") and domain_of(vals["email"]) not in FREE_DOMAINS else [])
        item = {"row": ri, "vals": vals, "issues": issues, "extra": extra, "dup_rows": [], "status": m["status"], "match": m}
        if m["status"] == "existing":
            row = lib.rows.get(m["id"]) or {}
            item["fill"] = [FIELD_LABEL.get(k, k) for k, x in vals.items() if k in row and x and not (row.get(k) or "")]
            item["diff"] = [FIELD_LABEL.get(k, k) for k, x in vals.items() if k in row and k != "company_name" and x and row.get(k) and str(row.get(k)) != str(x)]
        seen[dk] = len(out)
        out.append(item)
    st = Counter(x["status"] for x in out)
    return {"ok": True, "file_name": file_name, "sheets": [s["name"] for s in sheets], "sheet": sheet, "header_row": h,
            "header": header, "mapping": {str(k): v for k, v in mp.items()}, "fields": FIELD_LABEL,
            "rows": out, "counts": {"new": st.get("new", 0), "existing": st.get("existing", 0),
                                    "similar": st.get("similar", 0), "skip": st.get("skip", 0)},
            "dups": sum(len(x.get("dup_rows") or []) for x in out)}


def excel_commit(c, p: dict) -> dict:
    """确认导入。p: {file_name, rows:[{row, vals, extra, status, match, action(create/merge/skip), target_id}], overwrite}"""
    ensure(c)
    overwrite = bool(p.get("overwrite"))
    created, updated, skipped = [], {}, 0
    for it in p.get("rows") or []:
        act = it.get("action") or {"new": "create", "existing": "merge", "similar": "merge", "skip": "skip"}.get(it.get("status"), "create")
        vals = {k: v for k, v in (it.get("vals") or {}).items() if k in FIELDS}
        if act == "skip" or not (vals.get("company_name") or vals.get("email")):
            skipped += 1
            continue
        contacts = []
        if vals.get("contact_person") or vals.get("email"):
            contacts.append({"name": vals.get("contact_person", ""), "email": vals.get("email", ""),
                             "phone": vals.get("mobile") or vals.get("phone", ""), "position": vals.get("position", "")})
        contacts += it.get("extra") or []
        tid = int(it.get("target_id") or (it.get("match") or {}).get("id") or 0)
        if act == "merge" and tid:
            snap = _snapshot(c, tid)
            if not snap:
                skipped += 1
                continue
            changed = _update(c, tid, vals, overwrite)
            if changed and tid not in updated:
                updated[tid] = {k: snap.get(k) for k in changed}
            cid = tid
        else:
            cid = _create(c, vals, "excel")
            created.append(cid)
            _after(c, cid, vals.get("company_name", ""), "从 Excel 导入")
        _upsert_contacts(c, cid, contacts, "excel")
        _link_mails(c, cid, [clean_email(x.get("email")) for x in contacts])
    cur = c.execute("INSERT INTO customer_imports(kind, file_name, created, updated, skipped, created_ids, snapshot, created_at) "
                    "VALUES ('excel',?,?,?,?,?,?,?)", (p.get("file_name") or "", len(created), len(updated), skipped,
                                                       json.dumps(created), json.dumps(updated, ensure_ascii=False), now_str()))
    c.commit()
    return {"ok": True, "created": len(created), "updated": len(updated), "skipped": skipped, "import_id": cur.lastrowid,
            "message": "新建 %d 家，更新 %d 家%s" % (len(created), len(updated), "，跳过 %d 行" % skipped if skipped else "")}


def imports(c) -> dict:
    ensure(c)
    return {"ok": True, "items": [dict(r) for r in c.execute(
        "SELECT id, kind, file_name, created, updated, skipped, undone, created_at FROM customer_imports ORDER BY id DESC LIMIT 20")]}


def undo_import(c, p: dict) -> dict:
    """撤销一次导入：这次新建的客户移进回收站，这次改过的字段改回去。"""
    ensure(c)
    r = c.execute("SELECT * FROM customer_imports WHERE id=?", (int(p.get("id") or 0),)).fetchone()
    if not r:
        return {"ok": False, "message": "找不到这次导入"}
    if r["undone"]:
        return {"ok": False, "message": "这次导入已经撤销过了"}
    ids = json.loads(r["created_ids"] or "[]")
    for cid in ids:
        c.execute("UPDATE customers SET deleted_at=?, deleted_reason='撤销导入' WHERE id=? AND COALESCE(deleted_at,'')=''",
                  (now_str(), cid))
        c.execute("UPDATE inquiries SET customer_id=NULL WHERE customer_id=?", (cid,))
    snap = json.loads(r["snapshot"] or "{}")
    for cid, before in snap.items():
        if before:
            c.execute("UPDATE customers SET " + ",".join(k + "=?" for k in before) + " WHERE id=?",
                      [v if v is not None else "" for v in before.values()] + [int(cid)])
    c.execute("UPDATE customer_imports SET undone=1 WHERE id=?", (r["id"],))
    c.commit()
    return {"ok": True, "message": "已撤销：%d 家新客户移进回收站，%d 家改回原样" % (len(ids), len(snap))}


def contacts_of(c, cid: int) -> list:
    ensure(c)
    return [dict(r) for r in c.execute("SELECT id, name, email, phone, position, source, mails_in, mails_out, last_seen "
                                       "FROM customer_contacts WHERE customer_id=? ORDER BY mails_in+mails_out DESC, id", (cid,))]


# ---------------------------------------------------------------- 接口
def _save_upload(p: dict):
    import base64
    from core import BASE
    name = re.sub(r"[\\/:*?\"<>|]+", "-", str(p.get("file_name") or "customers.xlsx"))
    raw = base64.b64decode(p.get("data_base64") or "")
    folder = BASE / "data" / "imports"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (datetime.now().strftime("%Y%m%d%H%M%S_") + name)
    path.write_bytes(raw)
    return path, name


def handle_get(c, path: str, q: dict):
    if path == "/api/customers/discover":
        return discover(c)
    if path == "/api/customers/imports":
        return imports(c)
    m = re.fullmatch(r"/api/customers/(\d+)/contacts", path)
    if m:
        return {"ok": True, "items": contacts_of(c, int(m.group(1)))}
    return None


def handle_post(c, path: str, p: dict):
    if path == "/api/customers/discover/apply":
        return apply_discovered(c, p)
    if path == "/api/customers/excel/preview":
        if p.get("data_base64"):
            fp, name = _save_upload(p)
        else:
            from core import BASE
            fp = BASE / "data" / "imports" / Path(str(p.get("saved") or "")).name
            name = p.get("file_name") or fp.name
            if not fp.exists():
                return {"ok": False, "message": "文件找不到了，请重新选择"}
        r = excel_preview(c, fp, name, p.get("sheet") or 0, p.get("header_row"), p.get("mapping"))
        r["saved"] = fp.name
        return r
    if path == "/api/customers/excel/commit":
        return excel_commit(c, p)
    if path == "/api/customers/imports/undo":
        return undo_import(c, p)
    return None
