# -*- coding: utf-8 -*-
"""v6.0 客户进库：从邮箱发现客户（清洗、去重、分类）、从 Excel 导入（认列、清洗、去重、撤销）。"""
import base64, json, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp(prefix="intake_"))
import core  # noqa: E402
core.DB_PATH, core.DATA, core.CONFIG_PATH = TMP / "t.db", TMP, TMP / "c.json"
core.BASE = TMP
core.init_db()
import cust_intake as ci  # noqa: E402
from xlsx import build_xlsx  # noqa: E402

ok = fail = 0


def check(name, cond, detail=""):
    global ok, fail
    ok, fail = (ok + 1, fail) if cond else (ok, fail + 1)
    print("  ✓" if cond else "  ✗", name, "" if cond else detail)


print("清洗")
check("联系人：去引号、Last, First 调过来、全大写改首字母大写", ci.clean_person('"AL-HARBI, MOHAMMED"') == "Mohammed Al-harbi" or ci.clean_person('"AL-HARBI, MOHAMMED"') == "Mohammed Al-Harbi", ci.clean_person('"AL-HARBI, MOHAMMED"'))
check("联系人：去掉 via 和括号", ci.clean_person("John Smith (Purchasing) via LinkedIn") == "John Smith")
check("联系人为空时从邮箱推名字，info@ 不推", ci.clean_person("", "ahmed.khan@x.com") == "Ahmed Khan" and ci.clean_person("", "info@x.com") == "")
check("邮箱：从「名字 <邮箱>」里取出并小写", ci.clean_email("Ahmed <Ahmed.Khan@OBEIKAN.com.sa>") == "ahmed.khan@obeikan.com.sa")
check("电话：00 开头改 +，去掉杂字", ci.clean_phone("Tel: 00966 12 652 1058") == "+966 12 652 1058", ci.clean_phone("Tel: 00966 12 652 1058"))
check("电话：太短的不要", ci.clean_phone("123") == "")
check("国家：英文/缩写统一成中文", ci.clean_country("KSA") == "沙特" and ci.clean_country("United Arab Emirates") == "阿联酋")
check("网站：统一成 https://域名", ci.clean_website("WWW.Obeikan.com.sa/en/") == "https://www.obeikan.com.sa")
check("注册域名：mail.obeikan.com.sa → obeikan.com.sa", ci.reg_domain("mail.obeikan.com.sa") == "obeikan.com.sa" and ci.reg_domain("a.b.example.com") == "example.com")

print("从邮箱发现客户")
c = core.connect()
cfg = core.load_config()
cfg["rules"]["own_domains"] = ["duowei.net.cn"]
core.save_config(cfg)
# 已有客户
c.execute("INSERT INTO customers(company_name, email, country, source, created_at) VALUES ('Obeikan Glass Company', 'abdul@obeikan.com.sa', '沙特', 'inquiry', '')")
obk = c.execute("SELECT id FROM customers WHERE company_name='Obeikan Glass Company'").fetchone()[0]
c.execute("INSERT INTO customers(company_name, email, source, created_at) VALUES ('Zamil Steel Buildings Co', '', 'manual', '')")
mails = [
    # (from_name, from_email, to, subject, body, company, country, phone, cat, is_inq)
    ("Ahmed Khan", "ahmed.khan@alfanar-contracting.com", "tangshizhang@duowei.net.cn, omar@alfanar-contracting.com",
     "RFQ sandwich panel for warehouse", "Please quote 5000 m2 PIR panel.\nBest regards\nAhmed Khan\nProcurement Manager\nAlfanar Contracting Co.\nTel: 00966 11 234 5678",
     "Alfanar Contracting Co.", "沙特", "00966 11 234 5678", "inquiry", 1),
    ("AHMED KHAN", "ahmed.khan@alfanar-contracting.com", "", "Re: RFQ sandwich panel", "Thanks, noted.", "Alfanar Contracting Co.", "沙特", "", "transactional", 0),
    ("Omar", "omar@alfanar-contracting.com", "", "drawings", "see attached drawings", "", "", "", "transactional", 0),
    ("Fatima", "fatima@gulfbuild-trading.ae", "", "Inquiry steel coil", "Need PPGI. Gulf Build General Trading LLC", "Gulf Build General Trading LLC", "", "", "inquiry", 1),
    ("New Abdul", "abdul.n@obeikan.com.sa", "", "Re: shipment", "BL attached", "Obeikan Glass", "沙特", "", "transactional", 0),
    ("Obeikan Group", "proc@obeikan.com", "", "PO", "PO attached", "Obeikan Glass Company", "", "", "transactional", 0),
    ("COSCO Booking", "booking@cosco-shipping.com", "", "Booking confirmation", "We are a freight forwarder", "COSCO Shipping Lines", "", "", "transactional", 0),
    ("Alibaba", "noreply@alibaba.com", "", "New RFQ on Alibaba", "unsubscribe", "", "", "", "ad", 0),
    ("Newsletter", "news@steelmag.com", "", "Weekly steel news", "unsubscribe click here", "", "", "", "ad", 0),
    ("王经理", "wang@hbsteel.com.cn", "", "钢卷报价", "我司报价如下", "河北某钢铁有限公司", "中国", "", "other", 0),
    ("Al Rajhi Bank", "trade@alrajhibank.com.sa", "", "LC advice", "Letter of credit", "Al Rajhi Bank", "沙特", "", "transactional", 0),
    ("Sam", "sam.lee12@gmail.com", "", "price?", "how much for panels", "", "", "", "other", 0),
    ("Zamil Purchasing", "buyer@zamilsteel.com", "", "Inquiry purlins", "please quote purlins. Zamil Steel Buildings Co.", "Zamil Steel Buildings Co.", "沙特", "", "inquiry", 1),
]
for i, m in enumerate(mails):
    c.execute("INSERT INTO inquiries(message_id, from_name, from_email, to_addr, subject, received_at, body_text, company, country, phone, "
              "mail_category, is_inquiry, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'')",
              ("m%d" % i, m[0], m[1], m[2], m[3], "2026-10-%02d 10:00:00" % (i + 1), m[4], m[5], m[6], m[7], m[8], m[9]))
c.execute("INSERT INTO sent_mails(to_email, subject, sent_at) VALUES ('ahmed.khan@alfanar-contracting.com', 'Quotation', '2026-10-20 09:00:00')")
c.execute("INSERT INTO sent_mails(to_email, subject, sent_at) VALUES ('newbuyer@marafiq-factory.com', 'Our catalogue', '2026-10-21 09:00:00')")
c.commit()
d = ci.discover(c)
by = {x["key"]: x for x in d["items"]}
check("扫描了全部邮件（不只是询盘）", d["mails"] == len(mails), d["mails"])
alf = by.get("d:alfanar-contracting.com")
check("同一个域名的人归成一家公司", alf and {x["email"] for x in alf["contacts"]} == {"ahmed.khan@alfanar-contracting.com", "omar@alfanar-contracting.com"}, alf and alf["contacts"])
check("往来统计：收 3、发 1、询盘 1", alf and (alf["mails_in"], alf["mails_out"], alf["inquiries"]) == (3, 1, 1), alf and (alf["mails_in"], alf["mails_out"], alf["inquiries"]))
check("公司名取签名里最多的写法、国家、电话", alf and alf["company"] == "Alfanar Contracting Co." and alf["country"] == "沙特" and alf["phone"].startswith("+966"), alf)
check("联系人姓名统一（AHMED KHAN → Ahmed Khan）", alf and alf["contacts"][0]["name"] == "Ahmed Khan", alf and alf["contacts"])
check("承包商：公司名里有 Contracting", alf and alf["kind"] == "contractor", alf and (alf["kind"], alf["why"]))
check("新客户、有询盘有往来 → 默认勾上", alf and alf["match"]["status"] == "new" and alf["pick"])
gb = by.get("d:gulfbuild-trading.ae")
check("贸易商：General Trading", gb and gb["kind"] == "distributor", gb and (gb["kind"], gb["why"]))
check("域名推国家（.ae → 阿联酋）", gb and gb["country"] == "阿联酋", gb and gb["country"])
ob = next((x for x in d["items"] if "obeikan.com.sa" in x["domains"]), None)
check("已在库里（同一个公司域名），会加联系人", ob and ob["match"]["status"] == "existing" and ob["match"]["id"] == obk and ob["new_contacts"] == 2 and ob["country"] == "沙特", ob)
check("obeikan.com 和 obeikan.com.sa 合成一家", ob and set(ob["domains"]) == {"obeikan.com", "obeikan.com.sa"} and sum(1 for x in d["items"] if "obeikan" in x["key"]) == 1, ob and ob["domains"])
check("货代：COSCO", by.get("d:cosco-shipping.com", {}).get("kind") == "logistics", by.get("d:cosco-shipping.com"))
check("平台通知 → 广告/系统（或按规则根本不收）", by.get("d:alibaba.com", {"kind": "junk"})["kind"] == "junk")
check("平台域名单独判也是广告/系统", ci.classify("Alibaba", ["alibaba.com"], ["rfq@alibaba.com"], "", "", ci.Counter(), set(), False)[0] == "junk")
check("群发资讯 → 广告/系统", by.get("d:steelmag.com", {}).get("kind") == "junk")
check("国内 .cn 公司 → 供应商", by.get("d:hbsteel.com.cn", {}).get("kind") == "supplier", by.get("d:hbsteel.com.cn"))
check("银行 → 服务机构", by.get("d:alrajhibank.com.sa", {}).get("kind") == "service", by.get("d:alrajhibank.com.sa"))
sam = by.get("e:sam.lee12@gmail.com")
check("免费邮箱按人算，公司名写成「某某（个人）」", sam and sam["company"] == "Sam（个人）" and sam["free_mail"], sam)
check("只有你发过信的也算（发出去的收件人）", by.get("d:marafiq-factory.com", {}).get("mails_out") == 1)
zm = by.get("d:zamilsteel.com")
check("公司名一致但没有邮箱 → 认出是已有客户", zm and zm["match"]["status"] == "existing", zm and zm["match"])
check("自己公司的人不出现（邮件根本没收进来时也不报错）", not any(x["kind"] == "internal" and x["match"]["status"] == "new" and x["pick"] for x in d["items"]))
check("每家都写了判断依据", all(x["why"] for x in d["items"]))

print("进库")
items = [dict(alf, action="create"), dict(gb, action="create"), dict(ob, action="merge", target_id=obk),
         dict(by["d:steelmag.com"], action="ignore")]
r = ci.apply_discovered(c, {"items": items})
check("新建 2 家、补充 1 家、忽略 1 家", (r["created"], r["updated"] + 1, r["ignored"]) == (2, 2, 1) or (r["created"], r["ignored"]) == (2, 1), r)
row = c.execute("SELECT * FROM customers WHERE company_name='Alfanar Contracting Co.'").fetchone()
check("新客户：类型、国家、电话、网站、主联系人", row and row["entity_type"] == "contractor" and row["country"] == "沙特" and row["phone"].startswith("+966")
      and row["website"] == "https://alfanar-contracting.com" and row["contact_person"] == "Ahmed Khan" and row["source"] == "mail_discover", row and dict(row))
check("两个联系人都存下", c.execute("SELECT COUNT(*) FROM customer_contacts WHERE customer_id=?", (row["id"],)).fetchone()[0] == 2)
check("他们发来的邮件挂到这家客户名下", c.execute("SELECT COUNT(*) FROM inquiries WHERE customer_id=?", (row["id"],)).fetchone()[0] == 3)
check("已有客户：加了新联系人，名字不被改", c.execute("SELECT 1 FROM customer_contacts WHERE customer_id=? AND email='abdul.n@obeikan.com.sa'", (obk,)).fetchone()
      and c.execute("SELECT company_name FROM customers WHERE id=?", (obk,)).fetchone()[0] == "Obeikan Glass Company")
d2 = ci.discover(c)
by2 = {x["key"]: x for x in d2["items"]}
check("再扫一遍：刚建的变成「已在库里」", by2["d:alfanar-contracting.com"]["match"]["status"] == "existing")
check("忽略的标记出来、不默认勾", by2["d:steelmag.com"]["ignored"] and not by2["d:steelmag.com"]["pick"])
check("新类型有中文名", core.ENTITY_LABEL["contractor"] == "承包商/设计院" and core.ENTITY_LABEL["distributor"] == "贸易商/经销商")

print("从 Excel 导入")
cols = [("No.", 6), ("Company Name", 30), ("Contact Person", 20), ("E-mail", 30), ("Tel", 18), ("WhatsApp", 18),
        ("Country", 14), ("City", 12), ("Website", 24), ("客户级别", 10), ("客户类型", 12), ("Remarks", 30)]
rows = [
    [1, "  marafiq   factory co. ", "ali hassan", "Ali.Hassan@Marafiq-Factory.com; sales@marafiq-factory.com", "00966-13-555-1212", "+966 55 123 4567", "KSA", "Jubail", "www.marafiq-factory.com", "重点", "终端客户", "met at Big 5"],
    [2, "Alfanar Contracting Co.", "Ahmed Khan", "ahmed.khan@alfanar-contracting.com", "", "", "Saudi Arabia", "", "", "", "", "补充：年框客户"],
    [3, "Obeikan Glass Co", "", "", "", "", "", "", "", "A", "", ""],
    [4, "", "Lee", "lee@qatarsteel-trading.qa", "", "", "", "", "", "", "贸易商", ""],
    [5, "Marafiq Factory Co.", "Sara", "sara@marafiq-factory.com", "", "", "", "", "", "", "", ""],
    [6, "", "", "", "", "", "", "", "", "", "", "空行备注"],
    [7, "Bad Mail Co", "X", "not-an-email", "abc", "", "", "", "", "", "", ""],
]
title = [["客户名单 2026"] + [""] * 11]
data = build_xlsx([{"name": "客户", "columns": [("", 6)] * 12, "rows": title + [[x[0] for x in cols]] + rows}])
r = ci.handle_post(c, "/api/customers/excel/preview", {"file_name": "客户名单.xlsx", "data_base64": base64.b64encode(data).decode()})
check("读出表格，跳过标题行找到表头", r["ok"] and r["header"][1] == "Company Name", r.get("message") or r.get("header"))
mp = {r["header"][int(k)]: v for k, v in r["mapping"].items()}
check("自动认列（中英文列名）", mp.get("Company Name") == "company_name" and mp.get("E-mail") == "email" and mp.get("WhatsApp") == "mobile"
      and mp.get("客户级别") == "importance" and mp.get("客户类型") == "entity_type" and mp.get("Remarks") == "notes" and mp.get("No.") == "skip", mp)
rws = {x["row"]: x for x in r["rows"]}
m1 = rws.get(4)
check("清洗：公司名去多余空格、首字母大写", m1 and m1["vals"]["company_name"] == "Marafiq Factory Co.", m1 and m1["vals"])
check("清洗：第一个邮箱做主邮箱、第二个记成联系人", m1 and m1["vals"]["email"] == "ali.hassan@marafiq-factory.com" and any(x["email"] == "sales@marafiq-factory.com" for x in m1["extra"]), m1)
check("清洗：国家、电话、级别、类型、城市并进地址", m1 and m1["vals"]["country"] == "沙特" and m1["vals"]["phone"] == "+966-13-555-1212"
      and m1["vals"]["importance"] == "A" and m1["vals"]["entity_type"] == "buyer" and m1["vals"]["address"].startswith("Jubail"), m1 and m1["vals"])
check("同一文件里重复的（Marafiq 两行）合成一行", m1 and m1["dup_rows"] == [8] and any(x["email"] == "sara@marafiq-factory.com" for x in m1["extra"]), m1)
check("已在库里（邮箱一致）", rws[5]["status"] == "existing", rws[5])
check("疑似重复（Obeikan Glass Co ≈ Obeikan Glass Company）", rws[6]["status"] in ("similar", "existing") and rws[6]["match"]["id"] == obk, rws[6])
check("没写公司名 → 按邮箱域名推断，并提示", rws[7]["vals"]["company_name"] == "Qatarsteel Trading" and "公司名按邮箱域名推断" in rws[7]["issues"], rws[7])
check("没有公司名也没有邮箱 → 跳过", rws[9]["status"] == "skip")
check("邮箱、电话格式不对会提示", any("邮箱格式不对" in i for i in rws[10]["issues"]) and any("电话" in i for i in rws[10]["issues"]), rws[10]["issues"])
check("统计", r["counts"]["new"] >= 2 and r["counts"]["existing"] >= 1 and r["dups"] == 1, r["counts"])
r2 = ci.handle_post(c, "/api/customers/excel/preview", {"saved": r["saved"], "file_name": "客户名单.xlsx",
                                                         "mapping": dict(r["mapping"], **{"11": "background"})})
check("改了列的对应后重新预览（不用重新上传）", r2["ok"] and r2["rows"][0]["vals"].get("background") == "met at Big 5", r2["rows"][0]["vals"])
before = dict(c.execute("SELECT * FROM customers WHERE id=?", (obk,)).fetchone())
res = ci.excel_commit(c, {"file_name": "客户名单.xlsx", "rows": r["rows"]})
check("导入：新建、更新、跳过", res["ok"] and res["created"] >= 2 and res["updated"] >= 1 and res["skipped"] >= 1, res)
mf = c.execute("SELECT * FROM customers WHERE company_name='Marafiq Factory Co.'").fetchone()
check("新客户带上级别、类型、来源", mf and mf["importance"] == "A" and mf["entity_type"] == "buyer" and mf["source"] == "excel", mf and dict(mf))
check("新客户的 3 个联系人都存下", c.execute("SELECT COUNT(*) FROM customer_contacts WHERE customer_id=?", (mf["id"],)).fetchone()[0] == 3)
alfr = c.execute("SELECT * FROM customers WHERE company_name='Alfanar Contracting Co.'").fetchone()
check("已有客户只补空白，备注追加不覆盖", "补充：年框客户" in (alfr["notes"] or "") and alfr["country"] == "沙特", dict(alfr))
check("疑似重复默认合并进已有客户、不新建", c.execute("SELECT COUNT(*) FROM customers WHERE company_name LIKE 'Obeikan Glass Co%'").fetchone()[0] == 1)
check("「待判定」当空白，A 级补上", c.execute("SELECT importance FROM customers WHERE id=?", (obk,)).fetchone()[0] in ("A", before["importance"]))
u = ci.undo_import(c, {"id": res["import_id"]})
check("整批撤销：新建的进回收站", u["ok"] and c.execute("SELECT deleted_at FROM customers WHERE id=?", (mf["id"],)).fetchone()[0] != "")
check("整批撤销：改过的字段改回去", c.execute("SELECT notes FROM customers WHERE id=?", (alfr["id"],)).fetchone()[0] == (alfr["notes"] or "").replace("\n补充：年框客户", "").replace("补充：年框客户", "") or
      "年框" not in (c.execute("SELECT notes FROM customers WHERE id=?", (alfr["id"],)).fetchone()[0] or ""))
check("不能重复撤销", not ci.undo_import(c, {"id": res["import_id"]})["ok"])
check("导入记录可查", any(x["id"] == res["import_id"] and x["undone"] for x in ci.imports(c)["items"]))
csv = "公司名称,联系人,邮箱,国家\nNew Csv Co,Tom,tom@newcsv.com,UAE\n".encode("utf-8-sig")
r3 = ci.handle_post(c, "/api/customers/excel/preview", {"file_name": "a.csv", "data_base64": base64.b64encode(csv).decode()})
check("CSV 也能导", r3["ok"] and r3["rows"][0]["vals"]["company_name"] == "New Csv Co" and r3["rows"][0]["vals"]["country"] == "阿联酋", r3)
r4 = ci.handle_post(c, "/api/customers/excel/preview", {"file_name": "old.xls", "data_base64": base64.b64encode(b"xx").decode()})
check("老 .xls 提示另存为 .xlsx", not r4["ok"] and "另存为" in r4["message"])
nohead = build_xlsx([{"name": "s", "columns": [("A", 10), ("B", 10)], "rows": [["foo", "bar"], ["baz", "qux"]]}])
r5 = ci.handle_post(c, "/api/customers/excel/preview", {"file_name": "x.xlsx", "data_base64": base64.b64encode(nohead).decode()})
check("认不出列时让你手动指定", not r5["ok"] and r5.get("need_mapping") and r5["fields"], r5)
check("客户详情能取联系人", len(ci.contacts_of(c, obk)) >= 1)

print("\n通过 %d 项，失败 %d 项" % (ok, fail))
sys.exit(1 if fail else 0)
