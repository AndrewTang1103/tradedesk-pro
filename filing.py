# -*- coding: utf-8 -*-
"""文档中心 v5.4：按「客户 → 项目 → 4P1O → 文件类型」分抽屉。

设计依据（用户提供）：
  - 《4P1O 中英双语项目归档目录》BAT：PRICE / PRODUCT ARTWORKS / PURCHASE ORDER / PICTURE / OTHERS 五大块
  - 《海外项目编号及文件命名规则》xlsx：项目编号 CC-YYYY-CLIENT-NNN，文件类型短代码，
    文件名 ProjectNo[-Building]_Product_DocType_Subject_Revision_Date.ext
  - 已结项项目 Obeikan Glass Company 的真实目录（1,218 个文件，已按
    日期_项目_类型_主题[_RevXX][_状态] 改过名，类型用长单词 Quotation / CostAnalysis …）

关键做法：
  - 软件**不复制**客户文件，只给客户文件夹建索引，记相对路径；
    「客户文件夹根目录」按机器设置（电脑上是 D:\\…\\DUOWEI 客户，NAS 上是同步过去的目录），
    同一份索引换机器只要改根目录。
  - 两套类型代码都能认（公司规范短代码 + Obeikan 长单词），新文件一律用短代码命名。
  - 文件归哪个项目：按文件名里的项目标签 / 项目编号，再按路径关键词细分
    （例：OGC-2L 的文件，路径里有「钢结构」的归二号线钢结构项目）。
  - 用户手动改过的归属在重新扫描时保留。
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
from datetime import datetime
from pathlib import Path

from core import load_config, now_str, save_config

AREAS = [
    ("PRICE", "报价与成本", "PRICE"),
    ("PRODUCT ARTWORKS", "图纸与技术", "PRODUCT ARTWORKS"),
    ("PURCHASE ORDER", "合同、生产与发运", "PURCHASE ORDER"),
    ("PICTURE", "照片", "PICTURE"),
    ("OTHERS", "项目管理与其他", "OTHERS"),
]
AREA_LABEL = {k: v for k, v, _ in AREAS}
AREA_ORDER = {k: i for i, (k, _, _) in enumerate(AREAS)}

# 文件类型：短代码 → (中文, English, 4P1O 大类, 建议子目录, 长单词别名)
# 前半来自公司《文件类型代码表》；标「新增」的是 Obeikan 实际用到、原表没有的
DOC_TYPES = [
    ("RFQ", "询价文件", "Request for Quotation", "PRICE", r"01_询价工程量_RFQ BOQ", ["RFQ"]),
    ("BOQ", "工程量清单", "Bill of Quantities", "PRICE", r"01_询价工程量_RFQ BOQ", ["BOQ"]),
    ("CA", "成本分析", "Cost Analysis", "PRICE", r"02_成本分析_Cost Analysis", ["CostAnalysis"]),
    ("SQ", "供应商报价", "Supplier Quotation", "PRICE", r"03_供应商成本_Supplier Cost", ["SupplierQuote"]),
    ("QUO", "对客报价", "Quotation", "PRICE", r"04_对客报价_Quotation", ["Quotation"]),
    ("NEG", "商务谈判 / 调价", "Commercial Negotiation", "PRICE", r"05_商务谈判_Commercial Negotiation", ["PriceAdjustment"]),  # 新增
    ("FRT", "运费", "Freight", "PRICE", r"06_运费税费_Freight Tax\01_运费报价_Freight Quote", ["Freight"]),  # 新增
    ("RFI", "技术答疑", "Request for Information", "PRODUCT ARTWORKS", r"09_RFI技术答疑_RFI Clarification", ["TQ"]),
    ("CAL", "计算书", "Calculation", "PRODUCT ARTWORKS", r"01_钢结构_Steel Structure\02_计算书_Calculation", []),
    ("GA", "总布置图", "General Arrangement", "PRODUCT ARTWORKS", "", []),
    ("DET", "详图", "Detail Drawing", "PRODUCT ARTWORKS", "", []),
    ("SHOP", "深化加工图", "Shop Drawing", "PRODUCT ARTWORKS", "", []),
    ("BOM", "材料清单", "Bill of Materials", "PRODUCT ARTWORKS", "", []),
    ("MTO", "材料统计", "Material Take-Off", "PRODUCT ARTWORKS", "", []),
    ("APR", "审批图", "Approval Drawing", "PRODUCT ARTWORKS", "", []),
    ("ABD", "竣工图", "As-Built Drawing", "PRODUCT ARTWORKS", "", []),
    ("DWG", "图纸（未细分）", "Drawing", "PRODUCT ARTWORKS", "", ["Drawing"]),  # 新增
    ("SPEC", "技术参数 / 数据表", "Specification / TDS", "PRODUCT ARTWORKS", r"08_技术报审_Technical Submittal\01_技术数据表_TDS", ["Spec"]),  # 新增
    ("CS", "颜色与规格", "Color Specification", "PRODUCT ARTWORKS", r"07_钢卷原材料_Coil Raw Material\02_颜色涂层_Color Coating", ["ColorSpec"]),  # 新增
    ("SMP", "样品", "Sample", "PRODUCT ARTWORKS", r"08_技术报审_Technical Submittal\03_样品审批_Sample Approval", ["Sample"]),  # 新增
    ("MS", "施工方案", "Method Statement", "PRODUCT ARTWORKS", r"08_技术报审_Technical Submittal\04_施工方案_Method Statement", ["MethodStatement"]),  # 新增
    ("PO", "客户订单", "Purchase Order", "PURCHASE ORDER", r"01_客户订单_Customer PO", ["PO"]),
    ("CTR", "合同", "Contract", "PURCHASE ORDER", r"02_合同_Contract", ["Contract"]),
    ("AMD", "补充协议", "Amendment", "PURCHASE ORDER", r"02_合同_Contract\03_补充协议_Amendment Addendum", ["Amendment"]),  # 新增
    ("HO", "交办单", "Internal Handover", "PURCHASE ORDER", r"03_内部交办_Internal Handover", ["Handover"]),
    ("PAY", "收款证明", "Payment Proof", "PURCHASE ORDER", r"04_收款_Payment\04_银行水单SWIFT_Bank Slip SWIFT", ["Payment"]),
    ("BG", "银行保函", "Bank Guarantee", "PURCHASE ORDER", r"04_收款_Payment\01_预付款_Deposit", ["BankGuarantee"]),  # 新增
    ("PI", "形式发票", "Proforma Invoice", "PURCHASE ORDER", r"05_发票_Invoice\01_形式发票_Proforma Invoice", ["PI"]),  # 新增
    ("INV", "发票", "Invoice", "PURCHASE ORDER", r"05_发票_Invoice\02_商业发票_Commercial Invoice", ["CI", "Invoice"]),
    ("PROD", "生产单 / 备料单", "Production Order", "PURCHASE ORDER", r"06_生产_Production\01_生产单_Production Order", ["ProdOrder", "CoilOrder"]),
    ("PLAN", "生产与发货计划", "Production Schedule", "PURCHASE ORDER", r"06_生产_Production\02_生产计划_Production Schedule", ["ProdPlan"]),  # 新增
    ("QC", "质检 / 材质证明", "QC / Inspection", "PURCHASE ORDER", r"07_质检_QC Inspection", ["MTC"]),
    ("PL", "装箱单", "Packing List", "PURCHASE ORDER", r"08_发货物流_Delivery Shipping\02_装箱单_Packing List", ["PL"]),
    ("DN", "发货单", "Delivery Note", "PURCHASE ORDER", r"08_发货物流_Delivery Shipping\03_发货单_Delivery Note", ["DN"]),
    ("BL", "提单", "Bill of Lading", "PURCHASE ORDER", r"08_发货物流_Delivery Shipping\05_提单_Bill of Lading", ["BL"]),
    ("CIN", "货运保险", "Cargo Insurance", "PURCHASE ORDER", r"08_发货物流_Delivery Shipping\07_货运保险_Cargo Insurance", ["Insurance"]),  # 新增
    ("CO", "原产地证", "Certificate of Origin", "PURCHASE ORDER", r"09_出口报关_Export Customs\02_原产地证_Certificate of Origin", ["COO"]),
    ("CUS", "报关文件", "Customs Declaration", "PURCHASE ORDER", r"09_出口报关_Export Customs\01_报关单_Customs Declaration", ["Customs"]),
    ("CER", "认证 / 证书", "Certificate / Compliance", "PURCHASE ORDER", r"09_出口报关_Export Customs", ["Certificate"]),
    ("WAR", "质保文件", "Warranty", "PURCHASE ORDER", r"10_项目结项_Project Closeout\03_质保保函_Warranty Guarantee", []),
    ("CLA", "索赔文件", "Claim", "PURCHASE ORDER", r"10_项目结项_Project Closeout\04_索赔_Claims", []),
    ("MIN", "会议纪要", "Meeting Minutes", "OTHERS", r"01_项目管理_Project Management\04_会议纪要_Meeting Minutes", ["Minutes"]),
    ("CRM", "沟通记录", "Communication Record", "OTHERS", r"02_沟通记录_Communication\01_邮件_Email", []),
    ("LET", "正式函件", "Formal Letter", "OTHERS", r"02_沟通记录_Communication\03_正式函件_Formal Letters", ["Letter"]),  # 新增
    ("CON", "联系人 / 名片", "Contact", "OTHERS", r"03_客户背调_Client Background\03_联系人_Contact List", ["Contact"]),  # 新增
    ("STD", "标准法规", "Standards", "OTHERS", r"04_资质合规_Qualification Compliance\03_标准法规_Standards Regulations", ["Standard"]),  # 新增
    ("REF", "参考资料", "Reference", "OTHERS", r"07_参考资料_Reference", ["Reference", "Doc", "Travel"]),
    ("ARC", "压缩包", "Archive", "OTHERS", r"99_待归档_To Be Sorted", ["Archive"]),  # 新增
    ("PIC", "照片 / 视频", "Picture / Photo", "PICTURE", "", ["Photo"]),
    ("OTH", "未分类", "Unsorted", "OTHERS", r"99_待归档_To Be Sorted", []),
]
TYPE = {t[0]: {"code": t[0], "cn": t[1], "en": t[2], "area": t[3], "folder": t[4], "aliases": t[5]}
        for t in DOC_TYPES}
ALIAS = {}
for _t in DOC_TYPES:
    ALIAS[_t[0].upper()] = _t[0]
    for _a in _t[5]:
        ALIAS[_a.upper()] = _t[0]
TYPE_ORDER = {t[0]: i for i, t in enumerate(DOC_TYPES)}

PRODUCT_CODES = {"SS": "钢结构", "RWP": "屋墙面板", "SP": "夹芯板", "PSS": "压型单板",
                 "FD": "楼承板", "SC": "钢卷", "INS": "保温材料", "DW": "门窗",
                 "SKY": "采光系统", "VEN": "通风器", "ACC": "泛水及附件", "MIX": "综合供货"}

STATUS_WORDS = {"DRAFT": "草稿", "SIGNED": "已签署", "FINAL": "最终版", "ANSWERED": "已答复"}
SKIP_NAMES = {"desktop.ini", "thumbs.db", ".ds_store"}
SKIP_DIRS = {"_改名脚本", "claude outputs", "__pycache__", ".git", "@eadir", "#recycle", ".@__thumb"}
SKIP_EXT = {"tmp", "log", "pyc", "ndjson", "bak", "lnk"}
MEDIA_EXT = {"jpg", "jpeg", "png", "gif", "webp", "bmp", "heic", "mp4", "mov", "avi", "mkv", "svg"}

PROJECT_NO_RE = re.compile(r"^([A-Z]{2})-(\d{4})-([A-Z]{2,5})-(\d{3})$")
# Obeikan 用的：日期_项目_类型_主题[_RevXX][_状态]
OLD_NAME_RE = re.compile(r"^(\d{8})_([A-Za-z0-9][A-Za-z0-9\-]*)_([A-Za-z]+)_(.+)$")
# 公司规范：ProjectNo[-Bxxx]_[Product_]DocType_Subject[_Rev]_YYYYMMDD
NEW_HEAD_RE = re.compile(r"^([A-Z]{2}-\d{4}-[A-Z]{2,5}-\d{3})(?:-([A-Z][A-Za-z0-9]{1,6}))?_(.+)$")
REV_RE = re.compile(r"^(Rev[0-9A-Z]{1,3})$", re.I)

# 文件名解析不出类型时，按路径里的字眼猜（从具体到笼统）
PATH_HINTS = [
    (r"报价|quotation", "QUO"), (r"成本|cost analysis|算价", "CA"), (r"询价|rfq", "RFQ"),
    (r"涨价|谈判|negotiation", "NEG"), (r"补充协议|amendment|supplemental", "AMD"),
    (r"合同|contract", "CTR"), (r"\bpo\b|采购订单|purchase order", "PO"),
    (r"付款|收款|payment|水单|swift", "PAY"), (r"保函|guarantee", "BG"),
    (r"(^|[^a-z])pi[-_ ]|形式发票|proforma", "PI"), (r"(^|[^a-z])ci[-_ ]|商业发票|commercial invoice", "INV"),
    (r"提单|bill of lading|b/l", "BL"), (r"装箱|packing", "PL"), (r"报关|清关|customs|saber", "CUS"),
    (r"产地证|origin", "CO"), (r"保险|insurance", "CIN"), (r"生产单|下料单|备料|production order", "PROD"),
    (r"计划|schedule|plan", "PLAN"), (r"质检|材质|inspection|mtc", "QC"), (r"答疑|澄清|clarification|q&a|q-a", "RFI"),
    (r"会议|minutes|meeting", "MIN"), (r"颜色|选色|color|colour", "CS"), (r"样品|样块|sample", "SMP"),
    (r"施工|安装|method statement|installation", "MS"), (r"认证|证书|certificate", "CER"),
    (r"名片|联系人|contact", "CON"), (r"标准|standard", "STD"), (r"图纸|drawing|dwg|layout|ifc|ifa", "DWG"),
    (r"渲染|rendering|照片|photo|picture", "PIC"),
]

DUP_MIN_SIZE = 20 * 1024


# ---------------------------------------------------------------- 表
SCHEMA = """
CREATE TABLE IF NOT EXISTS file_index (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rel_path TEXT NOT NULL UNIQUE,          -- 相对「客户文件夹根目录」，统一用 /
    customer_id INTEGER, project_id INTEGER,
    name TEXT NOT NULL, ext TEXT DEFAULT '', size INTEGER DEFAULT 0, mtime REAL DEFAULT 0,
    area TEXT DEFAULT 'OTHERS', doc_type TEXT DEFAULT 'OTH',
    phys_area TEXT DEFAULT '',              -- 实际放在哪个 4P1O 文件夹（不在 4P1O 下为空）
    doc_date TEXT DEFAULT '', tag TEXT DEFAULT '', product TEXT DEFAULT '',
    subject TEXT DEFAULT '', rev TEXT DEFAULT '', status TEXT DEFAULT '',
    named_ok INTEGER DEFAULT 0,             -- 文件名符合命名规范
    fingerprint TEXT DEFAULT '', dup_of INTEGER,
    manual INTEGER DEFAULT 0,               -- 用户手动改过归属/类型，重扫不覆盖
    missing INTEGER DEFAULT 0, scanned_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_fi_cust ON file_index(customer_id, project_id, area, doc_type);
"""

PROJECT_COLS = {"project_no": "TEXT DEFAULT ''", "country_code": "TEXT DEFAULT ''",
                "client_code": "TEXT DEFAULT ''", "year": "INTEGER", "seq": "INTEGER",
                "tags": "TEXT DEFAULT ''", "path_require": "TEXT DEFAULT ''",
                "path_keywords": "TEXT DEFAULT ''", "product_scope": "TEXT DEFAULT ''",
                "folder": "TEXT DEFAULT ''"}
CUSTOMER_COLS = {"client_code": "TEXT DEFAULT ''", "country_code": "TEXT DEFAULT ''",
                 "folder": "TEXT DEFAULT ''"}


def ensure(c) -> None:
    c.executescript(SCHEMA)
    for table, cols in (("projects", PROJECT_COLS), ("customers", CUSTOMER_COLS),
                        ("file_index", {"phys_area": "TEXT DEFAULT ''"})):
        have = {r[1] for r in c.execute("PRAGMA table_info(%s)" % table)}
        for k, decl in cols.items():
            if k not in have:
                c.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, k, decl))


# ---------------------------------------------------------------- 根目录
def root_path() -> str:
    return str(((load_config().get("filing") or {}).get("root")) or "")


def set_root(path: str) -> dict:
    path = str(path or "").strip().strip('"')
    if path and not Path(path).is_dir():
        return {"ok": False, "message": "找不到这个文件夹：%s" % path}
    cfg = load_config()
    cfg.setdefault("filing", {})["root"] = path
    save_config(cfg)
    return {"ok": True, "root": path, "message": "客户文件夹根目录已设为 %s" % (path or "（空）")}


def _root() -> Path | None:
    r = root_path()
    return Path(r) if r and Path(r).is_dir() else None


def _rel(p: Path, root: Path) -> str:
    return p.relative_to(root).as_posix()


def abs_path(rel: str) -> Path | None:
    """相对路径 → 本机绝对路径，并确认没有跳出根目录。"""
    root = _root()
    if not root or not rel:
        return None
    p = (root / rel).resolve()
    try:
        p.relative_to(root.resolve())
    except ValueError:
        return None
    return p


def browse(rel: str = "") -> dict:
    """列出根目录下某一层的文件夹，用来给客户挑对应的文件夹。"""
    root = _root()
    if not root:
        return {"ok": False, "code": "no_root", "message": "还没设置客户文件夹根目录"}
    base = abs_path(rel) if rel else root.resolve()
    if not base or not base.is_dir():
        return {"ok": False, "message": "文件夹不存在"}
    dirs = []
    for e in sorted(base.iterdir(), key=lambda x: x.name.lower()):
        if e.is_dir() and not e.name.startswith(".") and e.name.lower() not in SKIP_DIRS:
            sub = _rel(e, root.resolve())
            is_4p1o = any((e / a).is_dir() for a, _, _ in AREAS)
            dirs.append({"name": e.name, "rel": sub, "client_like": is_4p1o})
    return {"ok": True, "rel": rel, "dirs": dirs, "root": str(root)}


# ---------------------------------------------------------------- 项目编号
def next_project_no(c, country: str, year: int, client: str) -> str:
    country, client = country.upper().strip(), client.upper().strip()
    if not (re.fullmatch(r"[A-Z]{2}", country) and re.fullmatch(r"[A-Z]{2,5}", client) and 1990 < int(year) < 2100):
        raise ValueError("国家代码 2 位字母、客户代码 2–5 位字母、年份 4 位")
    rows = c.execute("SELECT project_no FROM projects WHERE project_no LIKE ?",
                     ("%s-%d-%s-%%" % (country, int(year), client),)).fetchall()
    n = max([int(r[0][-3:]) for r in rows if PROJECT_NO_RE.match(r[0] or "")] + [0])
    return "%s-%d-%s-%03d" % (country, int(year), client, n + 1)


def save_project(c, p: dict) -> dict:
    ensure(c)
    pid = int(p.get("id") or 0)
    cid = int(p.get("customer_id") or 0) or None
    name = str(p.get("name") or "").strip()
    if not name:
        return {"ok": False, "message": "项目名称不能为空"}
    country = str(p.get("country_code") or "").upper().strip()
    client = str(p.get("client_code") or "").upper().strip()
    year = int(p.get("year") or 0) or datetime.now().year
    no = str(p.get("project_no") or "").strip().upper()
    if not no and country and client:
        try:
            no = next_project_no(c, country, year, client)
        except ValueError as e:
            return {"ok": False, "message": str(e)}
    if no:
        m = PROJECT_NO_RE.match(no)
        if not m:
            return {"ok": False, "message": "项目编号格式应为 CC-YYYY-CLIENT-NNN，如 SA-2025-OBE-001"}
        dup = c.execute("SELECT id FROM projects WHERE project_no=? AND id<>?", (no, pid)).fetchone()
        if dup:
            return {"ok": False, "message": "项目编号 %s 已被占用" % no}
        country, year, client, seq = m.group(1), int(m.group(2)), m.group(3), int(m.group(4))
    else:
        seq = None
    vals = dict(name=name, customer_id=cid, project_no=no, code=no or str(p.get("code") or ""),
                country_code=country, client_code=client, year=year, seq=seq,
                tags=_norm_list(p.get("tags")), path_require=_norm_list(p.get("path_require")),
                path_keywords=_norm_list(p.get("path_keywords")),
                product_scope=str(p.get("product_scope") or "").strip(),
                folder=str(p.get("folder") or "").strip().strip("/"),
                status=str(p.get("status") or "active"), updated_at=now_str())
    if pid:
        c.execute("UPDATE projects SET " + ",".join("%s=?" % k for k in vals) + " WHERE id=?",
                  list(vals.values()) + [pid])
    else:
        vals["created_at"] = now_str()
        c.execute("INSERT INTO projects(" + ",".join(vals) + ") VALUES(" + ",".join("?" * len(vals)) + ")",
                  list(vals.values()))
        pid = c.execute("SELECT last_insert_rowid()").fetchone()[0]
    if cid and client:
        c.execute("UPDATE customers SET client_code=COALESCE(NULLIF(client_code,''),?), "
                  "country_code=COALESCE(NULLIF(country_code,''),?) WHERE id=?", (client, country, cid))
    c.commit()
    return {"ok": True, "id": pid, "project_no": no, "message": "项目已保存" + ("：" + no if no else "")}


def _norm_list(v) -> str:
    if isinstance(v, (list, tuple)):
        v = ",".join(map(str, v))
    return ",".join(x.strip() for x in re.split(r"[,，;；\n]", str(v or "")) if x.strip())


def _split(v: str) -> list:
    return [x for x in (v or "").split(",") if x]


# ---------------------------------------------------------------- 解析文件名
def parse_name(name: str) -> dict:
    stem, ext = (name.rsplit(".", 1) + [""])[:2] if "." in name else (name, "")
    ext = ext.lower()
    out = {"ext": ext, "date": "", "tag": "", "type": "", "subject": stem, "rev": "",
           "status": "", "product": "", "building": "", "named_ok": 0}
    m = NEW_HEAD_RE.match(stem)
    if m:                                    # 公司规范
        out["tag"], out["building"] = m.group(1), m.group(2) or ""
        toks = m.group(3).split("_")
        if toks and toks[0] in PRODUCT_CODES and len(toks) > 1 and toks[1].upper() in ALIAS:
            out["product"] = toks.pop(0)
        if toks and toks[0].upper() in ALIAS:
            out["type"] = ALIAS[toks.pop(0).upper()]
        if toks and re.fullmatch(r"\d{8}", toks[-1]):
            out["date"] = toks.pop()
        if toks and REV_RE.match(toks[-1]):
            out["rev"] = toks.pop()
        out["subject"] = "_".join(toks)
        out["named_ok"] = int(bool(out["type"] and out["date"]))
        return out
    m = OLD_NAME_RE.match(stem)
    if m and m.group(3).upper() in ALIAS:     # Obeikan 用的长单词
        out["date"], out["tag"] = m.group(1), m.group(2)
        out["type"] = ALIAS[m.group(3).upper()]
        toks = m.group(4).split("_")
        if toks and toks[-1].upper() in STATUS_WORDS:
            out["status"] = toks.pop().capitalize()
        if toks and REV_RE.match(toks[-1]):
            out["rev"] = toks.pop()
        out["subject"] = "_".join(toks)
        out["named_ok"] = 1
        return out
    d = re.search(r"(20\d{2})[-_.]?(\d{2})[-_.]?(\d{2})", stem)   # 只抽日期
    if d and 1 <= int(d.group(2)) <= 12 and 1 <= int(d.group(3)) <= 31:
        out["date"] = d.group(1) + d.group(2) + d.group(3)
    return out


def guess_type(rel: str, ext: str, area: str) -> str:
    low = rel.lower()
    if area == "PICTURE" or ext in MEDIA_EXT:
        return "PIC"
    for pat, code in PATH_HINTS:
        if re.search(pat, low):
            return code
    if ext in ("zip", "rar", "7z"):
        return "ARC"
    if ext in ("dwg", "dxf", "ifc", "rvt", "tekla"):
        return "DWG"
    return "OTH"


def phys_area_of(rel_in_client: str) -> str:
    top = rel_in_client.split("/", 1)[0].upper()
    return top if top in AREA_LABEL else ""


def area_of(rel_in_client: str, doc_type: str) -> str:
    """抽屉按文件类型走（逻辑归类）：水单不管放在哪个文件夹，都在 PURCHASE ORDER 抽屉里。
    认不出类型的才按它实际所在的 4P1O 文件夹放。"""
    if doc_type and doc_type != "OTH":
        return TYPE[doc_type]["area"]
    return phys_area_of(rel_in_client) or "OTHERS"


# ---------------------------------------------------------------- 项目匹配
def match_project(projects: list, tag: str, rel: str) -> int | None:
    """按项目编号 / 标签 / 路径关键词打分，取最高。没有任何依据返回 None（客户资料）。"""
    low = rel.lower()
    best, best_score = None, 0
    for p in projects:
        score = 0
        if p["project_no"] and tag == p["project_no"]:
            score += 100
        tags = [t.lower() for t in _split(p["tags"])]
        if tag and tag.lower() in tags:
            score += 10
        req = [k.lower() for k in _split(p["path_require"])]
        if req:
            if not all(k in low for k in req):
                continue
            if score:
                score += 5
        kws = [k.lower() for k in _split(p["path_keywords"])]
        if not tag or tag.lower() not in tags:
            score += 3 * sum(1 for k in kws if k in low)
        if score > best_score:
            best, best_score = p["id"], score
    return best


# ---------------------------------------------------------------- 扫描
def _fingerprint(p: Path, size: int) -> str:
    h = hashlib.sha1(str(size).encode())
    with open(p, "rb") as f:
        h.update(f.read(65536))
        if size > 131072:
            f.seek(-65536, 2)
            h.update(f.read(65536))
    return h.hexdigest()


def scan_customer(c, customer_id: int) -> dict:
    ensure(c)
    root = _root()
    if not root:
        return {"ok": False, "code": "no_root", "message": "先在文档中心设置「客户文件夹根目录」"}
    cu = c.execute("SELECT id, company_name, folder FROM customers WHERE id=?", (customer_id,)).fetchone()
    if not cu:
        return {"ok": False, "message": "客户不存在"}
    if not cu["folder"]:
        return {"ok": False, "code": "no_folder", "message": "这个客户还没关联客户文件夹"}
    base = abs_path(cu["folder"])
    if not base or not base.is_dir():
        return {"ok": False, "message": "找不到客户文件夹：%s" % cu["folder"]}
    rootr = root.resolve()
    projects = [dict(r) for r in c.execute(
        "SELECT id, project_no, tags, path_require, path_keywords FROM projects "
        "WHERE customer_id=? AND COALESCE(status,'')<>'deleted'", (customer_id,))]
    old = {r["rel_path"]: dict(r) for r in c.execute(
        "SELECT * FROM file_index WHERE customer_id=?", (customer_id,))}
    seen, added, updated = set(), 0, 0
    tag_stats: dict = {}
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = [d for d in dirnames if d.lower() not in SKIP_DIRS and not d.startswith(".")]
        for fn in filenames:
            ext = fn.rsplit(".", 1)[-1].lower() if "." in fn else ""
            if fn.lower() in SKIP_NAMES or fn.startswith("~$") or fn.startswith(".") or ext in SKIP_EXT:
                continue
            p = Path(dirpath) / fn
            try:
                st = p.stat()
            except OSError:
                continue
            rel = _rel(p, rootr)
            in_client = _rel(p, base.resolve())
            seen.add(rel)
            info = parse_name(fn)
            phys = phys_area_of(in_client)
            dtype = info["type"] or guess_type(in_client, ext, phys)
            area = area_of(in_client, dtype)
            date = info["date"] or datetime.fromtimestamp(st.st_mtime).strftime("%Y%m%d")
            pid = match_project(projects, info["tag"], in_client)
            if info["tag"]:
                s = tag_stats.setdefault(info["tag"], {"files": 0, "dates": []})
                s["files"] += 1
                if info["date"] and dtype in ("RFQ", "BOQ", "QUO", "CA", "MIN", "RFI", "DWG", "SPEC", "NEG"):
                    s["dates"].append(info["date"])
            row = dict(rel_path=rel, customer_id=customer_id, project_id=pid, name=fn, ext=ext,
                       size=st.st_size, mtime=st.st_mtime, area=area, phys_area=phys, doc_type=dtype, doc_date=date,
                       tag=info["tag"], product=info["product"], subject=info["subject"][:120],
                       rev=info["rev"], status=info["status"], named_ok=info["named_ok"],
                       missing=0, scanned_at=now_str())
            prev = old.get(rel)
            if prev:
                if prev["manual"]:
                    for k in ("project_id", "area", "doc_type"):
                        row[k] = prev[k]
                if prev["size"] != st.st_size or abs((prev["mtime"] or 0) - st.st_mtime) > 1:
                    row["fingerprint"] = ""
                c.execute("UPDATE file_index SET " + ",".join("%s=?" % k for k in row) + " WHERE id=?",
                          list(row.values()) + [prev["id"]])
                updated += 1
            else:
                c.execute("INSERT INTO file_index(" + ",".join(row) + ") VALUES(" + ",".join("?" * len(row)) + ")",
                          list(row.values()))
                added += 1
    reassign(c, customer_id)            # 没标签的文件跟着所在文件夹的主标签归项目
    gone = [r for r in old if r not in seen]
    for r in gone:
        c.execute("UPDATE file_index SET missing=1 WHERE rel_path=?", (r,))
    dups = _mark_duplicates(c, customer_id)
    c.commit()
    total = c.execute("SELECT COUNT(*) FROM file_index WHERE customer_id=? AND missing=0", (customer_id,)).fetchone()[0]
    return {"ok": True, "total": total, "added": added, "updated": updated, "missing": len(gone),
            "duplicates": dups, "tags": suggest_projects(c, customer_id, tag_stats),
            "message": "已扫描 %d 个文件（新增 %d，%d 个找不到了），发现 %d 个重复副本" % (total, added, len(gone), dups)}


def _mark_duplicates(c, customer_id: int) -> int:
    rows = c.execute("SELECT id, rel_path, size, fingerprint FROM file_index WHERE customer_id=? AND missing=0 "
                     "AND size>=? ORDER BY size, id", (customer_id, DUP_MIN_SIZE)).fetchall()
    c.execute("UPDATE file_index SET dup_of=NULL WHERE customer_id=?", (customer_id,))
    by_size: dict = {}
    for r in rows:
        by_size.setdefault(r["size"], []).append(r)
    n = 0
    for size, grp in by_size.items():
        if len(grp) < 2:
            continue
        fps: dict = {}
        for r in grp:
            fp = r["fingerprint"]
            if not fp:
                p = abs_path(r["rel_path"])
                try:
                    fp = _fingerprint(p, size) if p else ""
                except OSError:
                    fp = ""
                c.execute("UPDATE file_index SET fingerprint=? WHERE id=?", (fp, r["id"]))
            if not fp:
                continue
            # 保留路径最「正规」的一份（文件名合规、路径短）作为原件
            fps.setdefault(fp, []).append(r)
        for same in fps.values():
            if len(same) < 2:
                continue
            same.sort(key=lambda r: (len(r["rel_path"]), r["id"]))
            keep = same[0]["id"]
            for r in same[1:]:
                c.execute("UPDATE file_index SET dup_of=? WHERE id=?", (keep, r["id"]))
                n += 1
    return n


def _start_date(dates: list) -> str:
    """项目开始日：业务文件里，后 60 天内还有 ≥2 个文件的最早日期（避开零星的旧参考资料）。"""
    ds = sorted(datetime.strptime(d, "%Y%m%d") for d in dates if re.fullmatch(r"\d{8}", d))
    for i, d in enumerate(ds):
        if sum(1 for x in ds[i + 1:] if (x - d).days <= 60) >= 2:
            return d.strftime("%Y%m%d")
    return ds[0].strftime("%Y%m%d") if ds else ""


def suggest_projects(c, customer_id: int, tag_stats: dict | None = None) -> list:
    """扫描后给出「发现的项目标签」：哪些已经对上项目、哪些还没有，以及建议编号。"""
    if tag_stats is None:
        tag_stats = {}
        for r in c.execute("SELECT tag, doc_type, doc_date FROM file_index WHERE customer_id=? AND missing=0 AND tag<>''",
                           (customer_id,)):
            s = tag_stats.setdefault(r["tag"], {"files": 0, "dates": []})
            s["files"] += 1
            if r["doc_type"] in ("RFQ", "BOQ", "QUO", "CA", "MIN", "RFI", "DWG", "SPEC", "NEG"):
                s["dates"].append(r["doc_date"])
    projects = [dict(r) for r in c.execute("SELECT id, project_no, name, tags FROM projects WHERE customer_id=?",
                                           (customer_id,))]
    out = []
    for tag, s in tag_stats.items():
        if PROJECT_NO_RE.match(tag):
            continue
        hit = [p for p in projects if tag.lower() in [t.lower() for t in _split(p["tags"])]]
        out.append({"tag": tag, "files": s["files"], "start": _start_date(s["dates"]),
                    "projects": [{"id": p["id"], "project_no": p["project_no"], "name": p["name"]} for p in hit]})
    # 客户层面的通用标签（文件最多、又短的那个，例如 OGC）一般不是项目
    out.sort(key=lambda x: (x["start"] or "99999999", x["tag"]))
    shortest = min((x["tag"] for x in out), key=len, default="")
    for x in out:
        x["general"] = bool(shortest) and x["tag"] == shortest and any(
            y["tag"].startswith(shortest + "-") for y in out)
    return out


def create_projects_from_tags(c, customer_id: int, p: dict) -> dict:
    """一次把勾选的标签建成项目，流水号按开始日期先后排。"""
    ensure(c)
    cu = c.execute("SELECT company_name, client_code, country_code FROM customers WHERE id=?", (customer_id,)).fetchone()
    country = str(p.get("country_code") or (cu and cu["country_code"]) or "").upper()
    client = str(p.get("client_code") or (cu and cu["client_code"]) or "").upper()
    if not re.fullmatch(r"[A-Z]{2}", country) or not re.fullmatch(r"[A-Z]{2,5}", client):
        return {"ok": False, "message": "先填国家代码（2 位，如 SA）和客户代码（2–5 位，如 OBE）"}
    c.execute("UPDATE customers SET country_code=?, client_code=? WHERE id=?", (country, client, customer_id))
    items = list(p.get("items") or [])
    for it in items:                        # 按文件夹拆出来的项目：开始日期只看这部分文件
        req = [k.lower() for k in _split(_norm_list(it.get("path_require")))]
        if req and it.get("tag"):
            ds = [r["doc_date"] for r in c.execute(
                "SELECT rel_path, doc_date, doc_type FROM file_index WHERE customer_id=? AND tag=? AND missing=0",
                (customer_id, it["tag"])) if all(k in r["rel_path"].lower() for k in req)
                and r["doc_type"] in ("RFQ", "BOQ", "QUO", "CA", "MIN", "RFI", "DWG", "SPEC", "NEG")]
            it["start"] = _start_date(ds) or it.get("start")
    items.sort(key=lambda x: (x.get("start") or "99999999", x.get("tag") or "", bool(x.get("path_require"))))
    made = []
    for it in items:
        year = int((it.get("start") or str(datetime.now().year))[:4])
        r = save_project(c, {"customer_id": customer_id, "name": it.get("name") or it.get("tag"),
                             "country_code": country, "client_code": client, "year": year,
                             "tags": it.get("tag", ""), "path_require": it.get("path_require", ""),
                             "path_keywords": it.get("path_keywords", ""),
                             "product_scope": it.get("product_scope", "")})
        if not r["ok"]:
            return r
        made.append(r["project_no"])
    reassign(c, customer_id)
    return {"ok": True, "created": made, "message": "已建 %d 个项目：%s" % (len(made), "、".join(made))}


def _folder_tags(items: list) -> dict:
    """每个文件夹里，带项目标签的文件以哪个标签为主（≥70% 且至少 2 个）。
    文件名没标签的文件，跟着它所在文件夹的主标签走：例如「8. OGC-2ND LINE 运输+报关」里
    大多是 OGC-2L 的文件，里面的「PI-20261106-01_Obeikan_Shipment2.pdf」也算二号线。"""
    cnt: dict = {}
    for rel, tag in items:
        if not tag:
            continue
        parts = rel.split("/")[:-1]
        for i in range(1, len(parts) + 1):
            d = cnt.setdefault("/".join(parts[:i]), {})
            d[tag] = d.get(tag, 0) + 1
    out = {}
    for folder, d in cnt.items():
        tot = sum(d.values())
        tag, n = max(d.items(), key=lambda x: x[1])
        if n >= 2 and n >= 0.7 * tot:
            out[folder] = tag
    return out


def _inherit(implied: dict, rel: str) -> str:
    parts = rel.split("/")[:-1]
    for i in range(len(parts), 0, -1):
        t = implied.get("/".join(parts[:i]))
        if t:
            return t
    return ""


def reassign(c, customer_id: int) -> int:
    """项目规则改了以后，把非手动的文件重新归一遍项目（不用重新扫磁盘）。"""
    projects = [dict(r) for r in c.execute(
        "SELECT id, project_no, tags, path_require, path_keywords FROM projects "
        "WHERE customer_id=? AND COALESCE(status,'')<>'deleted'", (customer_id,))]
    cu = c.execute("SELECT folder FROM customers WHERE id=?", (customer_id,)).fetchone()
    prefix = ((cu and cu["folder"]) or "").strip("/") + "/"
    n = 0
    rows = c.execute("SELECT id, rel_path, tag FROM file_index WHERE customer_id=? AND manual=0",
                     (customer_id,)).fetchall()
    rels = {r["id"]: (r["rel_path"][len(prefix):] if r["rel_path"].startswith(prefix) else r["rel_path"]) for r in rows}
    implied = _folder_tags([(rels[r["id"]], r["tag"]) for r in rows])
    for r in rows:
        rel = rels[r["id"]]
        tag = r["tag"] or _inherit(implied, rel)
        pid = match_project(projects, tag, rel)
        c.execute("UPDATE file_index SET project_id=? WHERE id=?", (pid, r["id"]))
        n += 1
    c.commit()
    return n


# ---------------------------------------------------------------- 查询
def overview(c) -> dict:
    """左栏：所有客户 + 文件数 + 是否已关联文件夹。"""
    ensure(c)
    rows = c.execute(
        "SELECT cu.id, cu.company_name, cu.country, cu.folder, cu.client_code, cu.country_code, "
        "(SELECT COUNT(*) FROM file_index f WHERE f.customer_id=cu.id AND f.missing=0) AS files, "
        "(SELECT COUNT(*) FROM projects p WHERE p.customer_id=cu.id AND COALESCE(p.status,'')<>'deleted') AS projects "
        "FROM customers cu WHERE COALESCE(cu.deleted_at,'')='' ORDER BY (cu.folder='') , cu.company_name COLLATE NOCASE"
    ).fetchall() if _has_col(c, "customers", "deleted_at") else c.execute(
        "SELECT cu.id, cu.company_name, cu.country, cu.folder, cu.client_code, cu.country_code, "
        "(SELECT COUNT(*) FROM file_index f WHERE f.customer_id=cu.id AND f.missing=0) AS files, "
        "(SELECT COUNT(*) FROM projects p WHERE p.customer_id=cu.id) AS projects "
        "FROM customers cu ORDER BY (cu.folder=''), cu.company_name COLLATE NOCASE").fetchall()
    return {"ok": True, "root": root_path(), "root_ok": bool(_root()),
            "customers": [dict(r) for r in rows],
            "types": [{"code": t["code"], "cn": t["cn"], "en": t["en"], "area": t["area"]} for t in TYPE.values()],
            "areas": [{"key": k, "label": v} for k, v, _ in AREAS]}


def _has_col(c, table, col) -> bool:
    return any(r[1] == col for r in c.execute("PRAGMA table_info(%s)" % table))


def drawers(c, customer_id: int) -> dict:
    """中栏：这个客户的项目（含「客户资料」），每个项目下 5 个大抽屉，每个抽屉里按类型计数。"""
    ensure(c)
    cu = c.execute("SELECT id, company_name, folder, client_code, country_code FROM customers WHERE id=?",
                   (customer_id,)).fetchone()
    if not cu:
        return {"ok": False, "message": "客户不存在"}
    projects = [dict(r) for r in c.execute(
        "SELECT id, project_no, name, tags, path_require, path_keywords, product_scope, status, year "
        "FROM projects WHERE customer_id=? AND COALESCE(status,'')<>'deleted' "
        "ORDER BY CASE WHEN project_no='' THEN 1 ELSE 0 END, project_no, id", (customer_id,))]
    counts = c.execute(
        "SELECT project_id, area, doc_type, COUNT(*) n, SUM(size) sz, SUM(CASE WHEN dup_of IS NOT NULL THEN 1 ELSE 0 END) d, "
        "SUM(CASE WHEN phys_area<>'' AND phys_area<>area THEN 1 ELSE 0 END) mis, "
        "MAX(doc_date) last FROM file_index WHERE customer_id=? AND missing=0 GROUP BY project_id, area, doc_type",
        (customer_id,)).fetchall()
    groups = {}
    for r in counts:
        g = groups.setdefault(r["project_id"] or 0, {"files": 0, "size": 0, "dups": 0, "mis": 0, "last": "", "areas": {}})
        g["mis"] += r["mis"] or 0
        g["files"] += r["n"]
        g["size"] += r["sz"] or 0
        g["dups"] += r["d"] or 0
        g["last"] = max(g["last"], r["last"] or "")
        a = g["areas"].setdefault(r["area"], {"files": 0, "types": []})
        a["files"] += r["n"]
        a["types"].append({"code": r["doc_type"], "cn": TYPE.get(r["doc_type"], TYPE["OTH"])["cn"], "files": r["n"]})

    def pack(pid):
        g = groups.get(pid, {"files": 0, "size": 0, "dups": 0, "mis": 0, "last": "", "areas": {}})
        areas = []
        for k, label, _ in AREAS:
            a = g["areas"].get(k, {"files": 0, "types": []})
            a["types"].sort(key=lambda t: TYPE_ORDER.get(t["code"], 99))
            areas.append({"key": k, "label": label, "files": a["files"], "types": a["types"]})
        return {"files": g["files"], "size": g["size"], "dups": g["dups"], "misplaced": g["mis"], "last": g["last"], "areas": areas}

    out = []
    for p in projects:
        out.append(dict(p, **pack(p["id"])))
    general = dict(id=0, project_no="", name="客户资料（不属于具体项目）", **pack(0))
    return {"ok": True, "customer": dict(cu), "projects": out, "general": general,
            "unlinked": not cu["folder"]}


def files(c, q: dict) -> dict:
    ensure(c)
    cid = int(q.get("customer_id") or 0)
    where, args = ["f.customer_id=?", "f.missing=0"], [cid]
    if str(q.get("project_id", "")) != "":
        pid = int(q.get("project_id") or 0)
        where.append("COALESCE(f.project_id,0)=?")
        args.append(pid)
    if q.get("area"):
        where.append("f.area=?")
        args.append(q["area"])
    if q.get("type"):
        where.append("f.doc_type=?")
        args.append(q["type"])
    if q.get("dups") == "1":
        where.append("f.dup_of IS NOT NULL")
    if q.get("misplaced") == "1":
        where.append("f.phys_area<>'' AND f.phys_area<>f.area")
    if q.get("q"):
        where.append("(f.name LIKE ? OR f.subject LIKE ? OR f.rel_path LIKE ?)")
        args += ["%" + q["q"] + "%"] * 3
    order = "f.doc_date DESC, f.name" if q.get("sort") != "name" else "f.name"
    rows = c.execute(
        "SELECT f.*, p.project_no, p.name AS project_name FROM file_index f LEFT JOIN projects p ON p.id=f.project_id "
        "WHERE " + " AND ".join(where) + " ORDER BY " + order + " LIMIT 2000", args).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        t = TYPE.get(d["doc_type"], TYPE["OTH"])
        d["type_cn"] = t["cn"]
        d["folder"] = d["rel_path"].rsplit("/", 1)[0] if "/" in d["rel_path"] else ""
        items.append(d)
    return {"ok": True, "items": items, "total": len(items)}


def update_file(c, p: dict) -> dict:
    fid = int(p.get("id") or 0)
    row = c.execute("SELECT * FROM file_index WHERE id=?", (fid,)).fetchone()
    if not row:
        return {"ok": False, "message": "文件不存在"}
    sets, args = [], []
    if "project_id" in p:
        sets.append("project_id=?")
        args.append(int(p["project_id"] or 0) or None)
    if p.get("doc_type"):
        code = ALIAS.get(str(p["doc_type"]).upper())
        if not code:
            return {"ok": False, "message": "不认识的文件类型"}
        sets.append("doc_type=?")
        args.append(code)
        if not p.get("area"):
            sets.append("area=?")
            args.append(TYPE[code]["area"] if row["area"] not in AREA_LABEL else row["area"])
    if p.get("area") in AREA_LABEL:
        sets.append("area=?")
        args.append(p["area"])
    if not sets:
        return {"ok": False, "message": "没有要改的内容"}
    c.execute("UPDATE file_index SET " + ",".join(sets) + ", manual=1 WHERE id=?", args + [fid])
    c.commit()
    return {"ok": True, "message": "已改，重新扫描也会保留"}


def link_customer_folder(c, p: dict) -> dict:
    ensure(c)
    cid = int(p.get("customer_id") or 0)
    rel = str(p.get("folder") or "").strip().strip("/")
    if rel and not (abs_path(rel) and abs_path(rel).is_dir()):
        return {"ok": False, "message": "找不到这个文件夹"}
    sets = {"folder": rel}
    for k in ("client_code", "country_code"):
        if p.get(k):
            sets[k] = str(p[k]).upper().strip()
    c.execute("UPDATE customers SET " + ",".join("%s=?" % k for k in sets) + " WHERE id=?",
              list(sets.values()) + [cid])
    c.commit()
    return {"ok": True, "message": "已关联客户文件夹" if rel else "已取消关联"}


def file_for_send(c, fid: int):
    r = c.execute("SELECT name, rel_path FROM file_index WHERE id=?", (fid,)).fetchone()
    if not r:
        return None
    p = abs_path(r["rel_path"])
    if not p or not p.is_file():
        return None
    return r["name"], p


# ---------------------------------------------------------------- 上传进抽屉
def standard_name(project_no: str, doc_type: str, subject: str, ext: str, rev: str = "",
                  date: str = "", product: str = "", building: str = "") -> str:
    """公司规范：ProjectNo[-Building]_Product_DocType_Subject_Revision_Date.ext（空的可选段跳过）。"""
    subj = re.sub(r"[\\/:*?\"<>|]+", "-", str(subject or "").strip())
    subj = re.sub(r"\s+", "-", subj).strip("-_")[:40] or "File"
    head = project_no + (("-" + building) if building else "")
    parts = [head]
    if product:
        parts.append(product)
    parts += [doc_type, subj]
    if rev:
        parts.append(rev if rev.lower().startswith("rev") else "Rev" + rev)
    parts.append(date or datetime.now().strftime("%Y%m%d"))
    return "_".join(parts) + "." + ext.lower().lstrip(".")


def upload(c, p: dict) -> dict:
    """上传到抽屉 = 按规范改名后写进客户文件夹里对应的 4P1O 子目录，再建索引。"""
    ensure(c)
    cid = int(p.get("customer_id") or 0)
    cu = c.execute("SELECT folder FROM customers WHERE id=?", (cid,)).fetchone()
    if not cu or not cu["folder"]:
        return {"ok": False, "message": "这个客户还没关联客户文件夹，不知道该放到哪里"}
    code = ALIAS.get(str(p.get("doc_type") or "").upper())
    if not code:
        return {"ok": False, "message": "选一个文件类型"}
    pid = int(p.get("project_id") or 0)
    pr = c.execute("SELECT project_no, folder FROM projects WHERE id=?", (pid,)).fetchone() if pid else None
    orig = str(p.get("file_name") or "file")
    ext = orig.rsplit(".", 1)[-1] if "." in orig else "bin"
    try:
        raw = base64.b64decode(p.get("data_base64") or "")
    except Exception:
        return {"ok": False, "message": "文件内容读取失败"}
    if p.get("keep_name") or not (pr and pr["project_no"]):
        name = re.sub(r"[\\/:*?\"<>|]+", "-", orig)
    else:
        name = standard_name(pr["project_no"], code, p.get("subject") or orig.rsplit(".", 1)[0], ext,
                             rev=str(p.get("rev") or ""), product=str(p.get("product") or ""))
    t = TYPE[code]
    area = t["area"]
    sub = t["folder"].replace("\\", "/")
    parts = [cu["folder"]]
    if pr and pr["folder"]:
        parts.append(pr["folder"])
    parts.append(area)
    if sub:
        parts.append(sub)
    target_dir = abs_path("/".join(parts))
    if not target_dir:
        return {"ok": False, "message": "目标文件夹不合法"}
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / name
    stem, n = target.stem, 2
    while target.exists():
        target = target_dir / ("%s-%d%s" % (stem, n, target.suffix))
        n += 1
    target.write_bytes(raw)
    root = _root().resolve()
    rel = _rel(target.resolve(), root)
    info = parse_name(target.name)
    st = target.stat()
    cur = c.execute("INSERT OR REPLACE INTO file_index(rel_path, customer_id, project_id, name, ext, size, mtime, area, phys_area, "
              "doc_type, doc_date, tag, product, subject, rev, status, named_ok, manual, missing, scanned_at) "
              "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,0,?)",
              (rel, cid, pid or None, target.name, ext.lower(), st.st_size, st.st_mtime, area, area, code,
               info["date"] or datetime.now().strftime("%Y%m%d"), info["tag"], info["product"],
               info["subject"], info["rev"], info["status"], info["named_ok"], now_str()))
    c.commit()
    return {"ok": True, "id": cur.lastrowid, "name": target.name, "rel_path": rel, "doc_type": code,
            "message": "已存到 %s" % "/".join(rel.split("/")[-3:])}


def project_for_contract(c, contract_id: int) -> dict:
    r = c.execute("SELECT pc.customer_id, pc.project_id FROM pay_contracts pc WHERE pc.id=?", (contract_id,)).fetchone()
    return {"ok": bool(r), "customer_id": r and r["customer_id"], "project_id": r and r["project_id"]}


def handle(c, method: str, path: str, data: dict):
    if method == "GET":
        if path == "/api/filing":
            return overview(c)
        if path == "/api/filing/drawers":
            return drawers(c, int(data.get("customer_id") or 0))
        if path == "/api/filing/files":
            return files(c, data)
        if path == "/api/filing/browse":
            return browse(data.get("rel", ""))
        if path == "/api/filing/suggest":
            return {"ok": True, "tags": suggest_projects(c, int(data.get("customer_id") or 0))}
        if path == "/api/filing/next_no":
            try:
                return {"ok": True, "project_no": next_project_no(c, data.get("country", ""), int(data.get("year") or 0),
                                                                    data.get("client", ""))}
            except (ValueError, TypeError) as e:
                return {"ok": False, "message": str(e)}
        if path == "/api/filing/for_contract":
            return project_for_contract(c, int(data.get("id") or 0))
    else:
        if path == "/api/filing/root":
            return set_root(data.get("root", ""))
        if path == "/api/filing/link":
            return link_customer_folder(c, data)
        if path == "/api/filing/scan":
            return scan_customer(c, int(data.get("customer_id") or 0))
        if path == "/api/filing/project":
            r = save_project(c, data)
            if r.get("ok") and data.get("customer_id"):
                reassign(c, int(data["customer_id"]))
            return r
        if path == "/api/filing/projects_from_tags":
            return create_projects_from_tags(c, int(data.get("customer_id") or 0), data)
        if path == "/api/filing/file":
            return update_file(c, data)
        if path == "/api/filing/upload":
            return upload(c, data)
    return None
