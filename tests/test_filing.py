# -*- coding: utf-8 -*-
"""v5.4 文档中心：客户 → 项目 → 4P1O → 类型 抽屉。用 Obeikan 真实文件名的缩样测试。"""
import base64
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp(prefix="filing_"))
import core  # noqa: E402

core.DB_PATH = TMP / "t.db"
core.DATA = TMP
core.CONFIG_PATH = TMP / "config.json"
core.init_db()
import filing  # noqa: E402

ok = fail = 0


def check(name, cond, detail=""):
    global ok, fail
    if cond:
        ok += 1
        print("  ✓", name)
    else:
        fail += 1
        print("  ✗", name, detail)


def mk(rel, size=100, body=None):
    p = DISK / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(body if body is not None else (rel.encode() * (size // max(1, len(rel.encode())) + 1))[:size])


DISK = TMP / "DUOWEI 客户"
CL = "2. Asia-亚洲/沙特阿拉伯-Saudi Arabia/1. Obeikan Glass Company"
same = b"X" * 30000          # 重复副本：内容一样
files = [
    "PRICE/板材（夹芯板+单板）/Quotation-报价/20250902_OGC-HB_Quotation_List_Rev01.pdf",
    "PRICE/板材（夹芯板+单板）/Price Calculation Process-算价过程/20250821_OGC-HB_CostAnalysis_岩棉夹芯板-算价草稿_Rev01_Draft.pdf",
    "OTHERS/1. 售前+拜访/拜访上海普利森相关文件/20250822_OGC-HB_Minutes_拜访记录.docx",
    "OTHERS/1. 售前+拜访/拜访上海普利森相关文件/20250825_OGC-HB_Drawing_选型.pdf",
    "OTHERS/4. OGC-HB 运输+报关/3. 物流和清关文件/【正本】x/20260127_OGC-HB_BL_QGD2549303_Final.pdf",
    "PRICE/板材（夹芯板+单板）/Quotation-报价/20251010_OGC-2L_Quotation_CIF-PRICE-LIST_Rev01.pdf",
    "PRICE/板材（夹芯板+单板）/Quotation-报价/20251103_OGC-2L_CostAnalysis_板材成本.xlsx",
    "PRODUCT ARTWORKS/OGC-2ND LINE 设计相关/20251020_OGC-2L_Drawing_IFA.pdf",
    "PURCHASE ORDER/Contract-合同/OGC-2ND LINE合同/正式合同/20251118_OGC-2L_Contract_DW-T-20251118-56_Signed.pdf",
    "PURCHASE ORDER/Payment Records-付款记录/20261027_OGC-2L_Payment_Bank-TT-USD-215-483-69.pdf",
    "OTHERS/8. OGC-2ND LINE 运输+报关/第二批-AGC&BLDG05/PI-20261106-01_Obeikan_Shipment2.pdf",
    "PRICE/OGC-2nd Line 钢结构/报价-Quotation/20260113_OGC-2L_Quotation_BOQ-Steel-Structure_Rev02.pdf",
    "PRODUCT ARTWORKS/多维-OGC 2ND LINE 钢结构方案/会议/20251217_OGC-2L_Minutes_钢结构详细会议纪要.docx",
    "PRODUCT ARTWORKS/多维-OGC 2ND LINE 钢结构方案/OGC-2ND LINE/20251215_OGC-2L_Drawing_GEN-LAYOUT.dwg",
    "PRICE/檩条+配件/SP8232_檩条询价资料/20251126_OGC-BH_RFQ_SP8232-檩条询价资料.zip",
    "PRICE/料仓檩条/成本分析/20251201_OGC-BH_CostAnalysis_几字檩成本分析.xlsx",
    "PRICE/料仓檩条/报价/20251230_OGC-BH_Quotation_Purlin-List.xlsx",
    "PURCHASE ORDER/Contract-合同/料仓檩条合同/20260630_OGC-BH_Contract_Stamped-Purlin-Sales-CIF_Signed.pdf",
    "OTHERS/5. 客户公司资料/20250912_OGC_Certificate_OBEIKAN股份公司注册证书.pdf",
    "PURCHASE ORDER/Bank Guarantee-银行保函/20251113_OGC_BankGuarantee_Advance-Payment-Guarantee.doc",
    "PICTURE/客户个人照片/20260604_OGC_Photo_父与子.jpeg",
    "OTHERS/2. 售中+执行/20250911_OGC_Reference_案例.pptx",
    "OTHERS/2. 售中+执行/20250915_OGC_Reference_案例2.pptx",
    "OTHERS/2. 售中+执行/20250917_OGC_Minutes_会议.docx",
    "OTHERS/2. 售中+执行/20250918_OGC-HB_Quotation_List_Rev02.pdf",
    "OTHERS/2. 售中+执行/20251020_OGC-HB_Quotation_List_Rev03.pdf",
]
for f in files:
    mk(CL + "/" + f)
mk(CL + "/OTHERS/PI_Obeikan_Shipment1_20261020.pdf", body=same)
mk(CL + "/OTHERS/8. OGC-2ND LINE 运输+报关/20261020_OGC-2L_PI_Shipment1.pdf", body=same)
mk(CL + "/_改名脚本/改名清单.tsv")
mk(CL + "/PRICE/板材（夹芯板+单板）/desktop.ini")
mk("2. Asia-亚洲/沙特阿拉伯-Saudi Arabia/5. Bajrai International Group Company Ltd/PRICE/x.pdf")

c = core.connect()
filing.ensure(c)
c.execute("INSERT INTO customers(company_name) VALUES('Obeikan Glass Company')")
cid = c.execute("SELECT last_insert_rowid()").fetchone()[0]
c.commit()

print("文件名解析：两套代码都认")
a = filing.parse_name("SK-2026-GOT-001-B101_SS_GA_MainFrame_RevA_20260815.pdf")
check("公司规范：编号、单体、产品、类型、版本、日期", (a["tag"], a["building"], a["product"], a["type"], a["rev"], a["date"]) ==
      ("SK-2026-GOT-001", "B101", "SS", "GA", "RevA", "20260815"), a)
b = filing.parse_name("20260610_OGC-2L_Amendment_Both-Singed-Stamped-Supplemental_Signed.pdf")
check("Obeikan 长单词：Amendment → AMD，状态 Signed", (b["tag"], b["type"], b["status"], b["date"]) == ("OGC-2L", "AMD", "Signed", "20260610"), b)
check("CostAnalysis → CA，Rev01 + Draft", filing.parse_name("20250821_OGC-HB_CostAnalysis_x_Rev01_Draft.pdf")["type"] == "CA"
      and filing.parse_name("20250821_OGC-HB_CostAnalysis_x_Rev01_Draft.pdf")["rev"] == "Rev01")
check("不合规的文件名只抽日期", filing.parse_name("PI_Obeikan_Shipment1_20261020.pdf")["date"] == "20261020"
      and not filing.parse_name("PI_Obeikan_Shipment1_20261020.pdf")["type"])

print("根目录与关联")
check("根目录不存在时拒绝", not filing.set_root(str(TMP / "nope"))["ok"])
check("设置根目录", filing.set_root(str(DISK))["ok"])
br = filing.browse("2. Asia-亚洲/沙特阿拉伯-Saudi Arabia")
check("浏览文件夹并认出带 4P1O 的客户文件夹", [d["client_like"] for d in br["dirs"]] == [True, True], br)
check("路径不能跳出根目录", filing.abs_path("../../etc") is None)
check("关联客户文件夹", filing.link_customer_folder(c, {"customer_id": cid, "folder": CL})["ok"])

print("扫描")
r = filing.scan_customer(c, cid)
check("扫描到全部业务文件（跳过改名脚本、desktop.ini）", r["total"] == len(files) + 2, r)
check("发现 1 组重复副本", r["duplicates"] == 1, r)
tags = {t["tag"]: t for t in r["tags"]}
check("发现 4 个标签，OGC 是客户通用资料", set(tags) == {"OGC-HB", "OGC-2L", "OGC-BH", "OGC"} and tags["OGC"]["general"]
      and not tags["OGC-HB"]["general"], tags)
check("开始日期避开零星旧文件，取业务文件集中的那段", tags["OGC-HB"]["start"] == "20250821", tags["OGC-HB"])
row = c.execute("SELECT area, phys_area, doc_type FROM file_index WHERE name LIKE '%Payment_Bank-TT%'").fetchone()
check("水单归 PURCHASE ORDER 抽屉、类型 PAY", tuple(row) == ("PURCHASE ORDER", "PURCHASE ORDER", "PAY"), tuple(row))
row = c.execute("SELECT area, phys_area FROM file_index WHERE name LIKE '%HB_BL_%'").fetchone()
check("提单放在 OTHERS 里，按类型仍进 PURCHASE ORDER 抽屉，并记下实际位置", tuple(row) == ("PURCHASE ORDER", "OTHERS"), tuple(row))
row = c.execute("SELECT doc_type FROM file_index WHERE name='PI-20261106-01_Obeikan_Shipment2.pdf'").fetchone()
check("不合规文件名按文字猜出形式发票", row[0] == "PI", row[0])

print("按标签建项目编号")
items = [{"tag": "OGC-HB", "name": "OGC-HB 氢气站厂房板材", "start": tags["OGC-HB"]["start"]},
         {"tag": "OGC-2L", "name": "OGC-2L 二号线板材", "start": tags["OGC-2L"]["start"], "path_keywords": "2ND LINE"},
         {"tag": "OGC-2L", "name": "OGC-2L 二号线钢结构", "path_require": "钢结构", "path_keywords": "2ND LINE"},
         {"tag": "OGC-BH", "name": "OGC-BH 料仓檩条", "start": tags["OGC-BH"]["start"], "path_keywords": "料仓,Batch House"}]
check("没填国家/客户代码时拒绝", not filing.create_projects_from_tags(c, cid, {"items": items})["ok"])
r = filing.create_projects_from_tags(c, cid, {"country_code": "sa", "client_code": "obe", "items": items})
check("一次建 4 个，编号连续", r["ok"] and r["created"] == ["SA-2025-OBE-001", "SA-2025-OBE-002", "SA-2025-OBE-003", "SA-2025-OBE-004"], r)
pno = {row["name"]: row["project_no"] for row in c.execute("SELECT name, project_no FROM projects")}
check("流水号按开始日期：HB(8月) < 二号线板材(10月) < 料仓(11-26) < 钢结构(12月)",
      pno["OGC-HB 氢气站厂房板材"] == "SA-2025-OBE-001" and pno["OGC-2L 二号线板材"] == "SA-2025-OBE-002"
      and pno["OGC-BH 料仓檩条"] == "SA-2025-OBE-003" and pno["OGC-2L 二号线钢结构"] == "SA-2025-OBE-004", pno)
check("下一个编号接 005", filing.next_project_no(c, "SA", 2025, "OBE") == "SA-2025-OBE-005")
check("换年份从 001 起", filing.next_project_no(c, "SA", 2026, "OBE") == "SA-2026-OBE-001")
check("客户记下国家、客户代码", tuple(c.execute("SELECT country_code, client_code FROM customers WHERE id=?", (cid,)).fetchone()) == ("SA", "OBE"))


def proj_of(like):
    r = c.execute("SELECT p.project_no FROM file_index f LEFT JOIN projects p ON p.id=f.project_id WHERE f.name LIKE ?", (like,)).fetchone()
    return r[0] if r else "?"


check("路径有「钢结构」的二号线文件归钢结构项目", proj_of("%BOQ-Steel-Structure%") == "SA-2025-OBE-004"
      and proj_of("%GEN-LAYOUT%") == "SA-2025-OBE-004")
check("其余二号线文件归板材项目", proj_of("%CIF-PRICE-LIST%") == "SA-2025-OBE-002" and proj_of("%DW-T-20251118-56%") == "SA-2025-OBE-002")
check("没有标签的文件靠路径关键词认项目", proj_of("PI-20261106-01%") == "SA-2025-OBE-002")
check("BH 文件放在二号线文件夹里也按标签归 BH", proj_of("%Stamped-Purlin%") == "SA-2025-OBE-003")
check("OGC 通用文件留在客户资料", proj_of("%注册证书%") is None and proj_of("%Guarantee%") is None)

print("抽屉")
d = filing.drawers(c, cid)
check("4 个项目 + 客户资料", len(d["projects"]) == 4 and d["general"]["files"] > 0)
hb = [p for p in d["projects"] if p["project_no"] == "SA-2025-OBE-001"][0]
po = [a for a in hb["areas"] if a["key"] == "PURCHASE ORDER"][0]
check("HB 的 PURCHASE ORDER 抽屉里有提单", any(t["code"] == "BL" for t in po["types"]), po)
check("五个大抽屉顺序固定", [a["key"] for a in hb["areas"]] == ["PRICE", "PRODUCT ARTWORKS", "PURCHASE ORDER", "PICTURE", "OTHERS"])
check("统计放错文件夹的文件", sum(p["misplaced"] for p in d["projects"]) >= 2)
fl = filing.files(c, {"customer_id": cid, "project_id": hb["id"], "area": "PRICE", "type": "QUO"})
check("按项目 + 抽屉 + 类型列文件，新的在前", fl["total"] == 3 and fl["items"][0]["doc_date"] >= fl["items"][-1]["doc_date"], fl["total"])
check("重复副本单独能列出来", filing.files(c, {"customer_id": cid, "dups": "1"})["total"] == 1)

print("手动改归属，重扫保留")
fid = c.execute("SELECT id FROM file_index WHERE name LIKE '%案例2%'").fetchone()[0]
check("改项目和类型", filing.update_file(c, {"id": fid, "project_id": hb["id"], "doc_type": "QUO"})["ok"])
filing.scan_customer(c, cid)
rr = c.execute("SELECT project_id, doc_type, manual FROM file_index WHERE id=?", (fid,)).fetchone()
check("重新扫描后保留手动改的", tuple(rr) == (hb["id"], "QUO", 1), tuple(rr))

print("放进抽屉：按公司规范命名，写到对应 4P1O 子目录")
r = filing.upload(c, {"customer_id": cid, "project_id": hb["id"], "doc_type": "PAY", "subject": "Balance SWIFT",
                      "file_name": "swift.pdf", "data_base64": base64.b64encode(b"%PDF").decode()})
check("文件名 = 项目编号_类型_主题_日期", r["ok"] and r["name"].startswith("SA-2025-OBE-001_PAY_Balance-SWIFT_") and r["name"].endswith(".pdf"), r)
check("写到 PURCHASE ORDER/04_收款_Payment/04_银行水单SWIFT", "/PURCHASE ORDER/04_收款_Payment/04_银行水单SWIFT_Bank Slip SWIFT/" in r["rel_path"], r)
check("磁盘上真的有这个文件", (DISK / r["rel_path"]).exists())
r2 = filing.upload(c, {"customer_id": cid, "project_id": hb["id"], "doc_type": "PAY", "subject": "Balance SWIFT",
                       "file_name": "swift.pdf", "data_base64": base64.b64encode(b"%PDF2").decode()})
check("同名不覆盖，自动加 -2", r2["ok"] and r2["name"].endswith("-2.pdf"), r2)
check("没关联文件夹的客户不能放", not filing.upload(c, {"customer_id": 999, "doc_type": "PAY", "file_name": "a.pdf",
                                                    "data_base64": "QQ=="})["ok"])

print("换机器（电脑 ↔ NAS）：只改根目录")
moved = TMP / "nas" / "DUOWEI 客户"
moved.parent.mkdir()
shutil.copytree(DISK, moved)
filing.set_root(str(moved))
fid = c.execute("SELECT id FROM file_index WHERE name LIKE '%CIF-PRICE-LIST%'").fetchone()[0]
got = filing.file_for_send(c, fid)
check("同一份索引在新根目录下照样打开原件", got and str(got[1]).startswith(str(moved)), got)
os.remove(moved / CL / "PRICE/料仓檩条/报价/20251230_OGC-BH_Quotation_Purlin-List.xlsx")
r = filing.scan_customer(c, cid)
check("文件在资源管理器里删了，重扫标记为找不到", r["missing"] == 1, r)

print("\n通过 %d 项，失败 %d 项" % (ok, fail))
sys.exit(1 if fail else 0)
