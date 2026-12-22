# -*- coding: utf-8 -*-
"""v4.9 新增能力的后端测试：单笔银行回单解析、OCR 前处理、原文兜底、
客户清理（含防误删）、附件预览、外部存储。

重点覆盖「曾经出错的那张图」：尾款网上银行电子回单.png 的 OCR 文本
——它既是回归用例，也是这套逻辑的说明书。

运行：python tests/test_receipt_doc.py
"""

import sys
import tempfile
import zipfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

import core  # noqa: E402

TMP = Path(tempfile.mkdtemp())
core.DB_PATH = TMP / "test.db"
core.DATA = TMP / "data"
core.CONFIG_PATH = TMP / "config.json"
core.DATA.mkdir(parents=True, exist_ok=True)

import cust_clean  # noqa: E402
import payment_ai  # noqa: E402
import preview  # noqa: E402
import trash  # noqa: E402

payment_ai.IMPORT_ROOT = core.DATA / "payment_imports"
payment_ai.IMPORT_ROOT.mkdir(parents=True, exist_ok=True)
payment_ai.LOG_DIR = core.DATA / "logs"
payment_ai.LOG_DIR.mkdir(parents=True, exist_ok=True)

PASS, FAIL = [], []


def check(name, ok, extra=None):
    (PASS if ok else FAIL).append(name)
    print(("  [OK]   " if ok else "  [FAIL] ") + name +
          ("" if ok else "  → " + repr(extra)))


core.init_db()

# 真实回单的 OCR 结果（原样拷贝，含 OCR 的粘连与错字）
RECEIPT = """## b6e20e7de9_尾款网上银行电子回单
中国工商银行网上银行电子回单
电子回单号码：0906-3211-0207-1100 | 打印日期：2025.12.31日
户名南通四建集团有限公司户名多维联合集团股份有限公司
付款账号 | 32050164746800001577 | 收款账号 | 0200026409200025989
人中国建设银行股份有限公司南通通州人
开户银行开户银行工行房山良乡支行
经济开发区支行
金额 | ￥988,000.00元金额(大写) | 人民币玖拾捌万捌仟元整
摘要材料款业务(产品)种类跨行收报
用途
交易流水号 | 10384359,2025-12-31-10.25.21.241957
备注：材料款
附言:材料款支付交易序号:64724240报文种类:小额客户发起普通
贷记业务委托日期:2025-12-31业务类型(种类):普通汇兑原账号:0
电子回单 | 200026409200025989原账号名称:多维联合集团股份有限公司
专用章
验证码：HqLWVdvi4oq/5Bwvk6S3mPEeJeM=
2025.12.31
记账网点 | 00264 | 记账柜员 00495 | 记账日期日
重要提示：
1.如果您是收款方,请到工行网站www.icbc.com.cn电子回单验证处进行回单验证。
重复记账。3.您可以选择发送邮件,将此电子回单发送给指定的接收人。"""

print("\n[1] 根因复现：按「一行一条」永远读不出回单")
lr = payment_ai._records_from_lines(RECEIPT, [], strict=True)
check("回单版式按行提取得到 0 条（这就是 no_records 的来源）", len(lr["rows"]) == 0,
      lr["rows"])
check("被跳过的行给出了原因", len(lr["skipped"]) > 0)

print("\n[2] 单据级解析：跨行聚合金额与日期")
d = payment_ai._records_from_document(RECEIPT, [], "尾款网上银行电子回单.png")
check("认出这是回单版式", d["kind"] == "receipt", d["kind"])
check("产出 1 条收款", len(d["rows"]) == 1, d["rows"])
row = d["rows"][0] if d["rows"] else {}
check("金额 = 988000.00", row.get("amount") == 988000.0, row.get("amount"))
check("日期 = 2025-12-31", row.get("date") == "2025-12-31", row.get("date"))
check("币种 = CNY", row.get("currency") == "CNY", row.get("currency"))
check("款项类型识别为尾款", row.get("type") == "Retention", row.get("type"))
check("流水号取交易流水号而非回单号", row.get("bank_ref") == "10384359", row.get("bank_ref"))
check("付款方是付款方户名（不是粘连的两个公司名）",
      row.get("payer") == "南通四建集团有限公司", row.get("payer"))
check("置信度高（大写小写交叉校验通过）", row.get("conf_label") == "high",
      row.get("confidence"))
check("默认勾选", row.get("selected") is True)

print("\n[3] 中文大写金额解析")
cases = [("人民币玖拾捌万捌仟元整", 988000.0), ("壹拾贰万伍仟元整", 125000.0),
         ("贰仟叁佰肆拾伍元陆角柒分", 2345.67), ("壹亿元整", 100000000.0),
         ("叁万贰仟元零伍角", 32000.5)]
for txt, want in cases:
    got = payment_ai.parse_cn_amount(txt)
    check("大写 %s → %s" % (txt, want), got == want, got)
check("乱码大写返回 None", payment_ai.parse_cn_amount("玖拾损万指仟元整") is None)
check("非金额文本返回 None", payment_ai.parse_cn_amount("材料款") is None)

print("\n[4] 金额候选：排除流水号与账号")
text = ("多付款人交易流水号用途摘要金额开户银行账号户名 10384359 材料款"
        " ￥988,000.00元 32050164746800001577 人民币玖拾捌万捌仟元整")
facts = payment_ai._amount_date_direction(text)
check("倾斜粘连时不会把流水号 10384359 当金额",
      facts["amount"] == 988000.0, facts["amount"])
check("金额来源标记为 label/symbol", facts["amount_source"] in ("label", "symbol"),
      facts["amount_source"])

print("\n[5] 坏格式金额：988.000.00 / 988 000 00")
for raw in ("金额 ￥988.000.00元", "金额 988 000 00", "金额：￥988,000.00"):
    st = payment_ai._stitch_amount_tokens(raw)
    v, _c, _i = payment_ai.parse_amount(
        payment_ai.AMT_LABEL_RE.search(st).group(1) if payment_ai.AMT_LABEL_RE.search(st)
        else st)
    check("%s → 988000" % raw, abs((v or 0) - 988000) < 0.01, v)
check("拼接不破坏正确的千分位",
      "988,000.00" in payment_ai._stitch_amount_tokens("金额 ￥988,000.00元"),
      payment_ai._stitch_amount_tokens("金额 ￥988,000.00元"))

print("\n[6] 日期优先级：交易日期 > 打印日期")
t2 = "打印日期：2025-12-20\n委托日期：2025-12-31\n金额 ￥1,000.00元\n贷记"
f2 = payment_ai._amount_date_direction(t2)
check("取委托日期而非打印日期", f2["date"] == "2025-12-31", f2["date"])

print("\n[7] 收付方向：付款回单不计入收款")
out = ("招商银行付款回单\n付款账号 1234567890123456\n收款账号 6543210987654321\n"
       "金额 ￥5,000.00元\n交易日期：2025-11-01\n回单号码 998877")
d2 = payment_ai._records_from_document(out, [], "付款回单.png")
check("付款方向不产出收款记录", len(d2["rows"]) == 0, d2["rows"])
check("kind 标记为 receipt-out", d2["kind"] == "receipt-out", d2["kind"])
check("提示写明是付款方向", "付款" in (d2["note"] or ""), d2["note"])

print("\n[8] 缺字段时给出定向提示 + 预填事实")
partial = ("中国工商银行电子回单\n交易流水号 10384359\n"
           "户名某某集团有限公司\n贷记\n金额(大写) 人民币玖拾捌万捌仟元整")
d3 = payment_ai._records_from_document(partial, [], "x.png")
check("缺日期时不硬凑成一条", len(d3["rows"]) == 0)
check("missing 里指出缺日期", d3.get("missing") == ["日期"], d3.get("missing"))
check("facts 里带回已读到的金额供预填",
      (d3.get("facts") or {}).get("amount") == "988000.00", d3.get("facts"))

print("\n[9] 原文兜底：改过的文本可重新解析")
r = payment_ai.parse_text({"contract_id": 0, "text": RECEIPT,
                           "file_name": "尾款网上银行电子回单.png"})
check("原文重解析得到 1 条", r["ok"] and len(r["rows"]) == 1, r.get("message"))
check("原文重解析金额正确", r["rows"][0]["amount"] == 988000.0)
r2 = payment_ai.parse_text({"contract_id": 0, "text": "今天天气不错，随便写点。"})
check("无效文本明确失败并给补录入口", not r2["ok"] and r2.get("can_manual") is True)
r3 = payment_ai.parse_text({"contract_id": 0, "text": ""})
check("空文本返回 empty_text", r3.get("code") == "empty_text")

print("\n[10] 按行提取：优先带小数的金额")
line_txt = ("2026-10-27 收到货款 流水号 10384359 金额 215,483.69 USD\n"
            "2026-11-02 收到尾款 金额 11,341.25 USD")
lr2 = payment_ai._records_from_lines(line_txt, [], strict=False)
check("两行都能提取", len(lr2["rows"]) == 2, len(lr2["rows"]))
check("不会把整数流水号当金额",
      all(r["amount"] < 1000000 for r in lr2["rows"]),
      [r["amount"] for r in lr2["rows"]])

print("\n[11] OCR 变体与图像预处理（无引擎时也要能降级）")
check("_ocr_variants 在缺 PIL 时返回空字典或 up 变体",
      isinstance(payment_ai._ocr_variants(Path("不存在的.png")), dict))
check("_ocr_rank 空输入返回 -1", payment_ai._ocr_rank([])[0] == -1)
check("_ocr_usable 能判断文本是否含金额+日期",
      payment_ai._ocr_usable(["金额 ￥988,000.00元", "2025-12-31"]))

print("\n[12] 客户清理：扫描 → 影响面 → 删除（防误删）")
with core.DB_LOCK, core.connect() as c:
    c.execute("INSERT INTO customers(company_name,email,country,created_at,stage,"
              "inquiry_count) VALUES(?,?,?,?,?,?)",
              ("空壳公司", "", "", core.now_str(), "lead", 0))
    empty_id = c.execute("SELECT id FROM customers WHERE company_name='空壳公司'"
                         ).fetchone()["id"]
    c.execute("INSERT INTO customers(company_name,email,country,created_at,stage,"
              "inquiry_count) VALUES(?,?,?,?,?,?)",
              ("正常客户", "ok@example.com", "美国", core.now_str(), "contacted", 3))
    live_id = c.execute("SELECT id FROM customers WHERE company_name='正常客户'"
                        ).fetchone()["id"]
    c.execute("INSERT INTO inquiries(message_id,from_email,subject,received_at,"
              "customer_id,is_inquiry) VALUES(?,?,?,?,?,?)",
              ("m1", "ok@example.com", "RFQ", core.now_str(), live_id, 1))
    c.commit()

sc = cust_clean.scan()
kinds = [g["kind"] for g in sc["groups"]]
check("扫描能发现空档案", "empty" in kinds, kinds)
pv = cust_clean.preview([live_id])
check("影响面统计到关联询盘", pv["items"][0]["impact"]["inquiries"] == 1,
      pv["items"][0]["impact"])
check("影响面提示可恢复", "回收站" in pv["note"])
no_conf = cust_clean.delete_customers({"ids": [live_id]})
check("缺少确认标记时拒绝删除", not no_conf["ok"] and "确认" in no_conf["message"],
      no_conf)
too_many = cust_clean.delete_customers({"ids": list(range(1, 200)), "confirm": True})
check("超过 100 条被拒绝", not too_many["ok"] and "100" in too_many["message"], too_many)
ok_del = cust_clean.delete_customers({"ids": [empty_id], "confirm": True,
                                      "reason": "empty"})
check("空档案删除成功", ok_del["ok"] and ok_del["deleted"], ok_del)
with core.DB_LOCK, core.connect() as c:
    still = c.execute("SELECT deleted_at FROM customers WHERE id=?",
                      (empty_id,)).fetchone()["deleted_at"]
    inq = c.execute("SELECT COUNT(*) AS n FROM inquiries WHERE customer_id=?",
                    (live_id,)).fetchone()["n"]
check("删除是软删除（deleted_at 有值）", bool(still), still)
check("往来询盘没有被连坐删除", inq == 1, inq)
check("回收站能列出被删客户",
      any(x["kind"] == "customer" and x["id"] == empty_id
          for x in trash.list_items()["items"]))
res = trash.restore({"kind": "customer", "id": empty_id})
check("回收站可恢复客户", res["ok"], res)
with core.DB_LOCK, core.connect() as c:
    back = c.execute("SELECT deleted_at FROM customers WHERE id=?",
                     (empty_id,)).fetchone()["deleted_at"]
check("恢复后 deleted_at 清空", not back, back)
mv = cust_clean.delete_customers({"ids": [live_id], "confirm": True,
                                  "reassign_to": empty_id, "reason": "manual"})
check("删除时可把往来记录转到指定客户", mv["ok"] and mv["moved"] >= 1, mv)
with core.DB_LOCK, core.connect() as c:
    moved = c.execute("SELECT customer_id FROM inquiries WHERE message_id='m1'"
                      ).fetchone()["customer_id"]
check("询盘归属已转移", moved == empty_id, moved)

print("\n[13] 附件预览：Office / CSV / ZIP / 未知格式")
work = TMP / "pv"
work.mkdir(parents=True, exist_ok=True)

# 造一个最小 docx
docx = work / "a.docx"
with zipfile.ZipFile(docx, "w") as z:
    z.writestr("word/document.xml",
               '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
               '<w:body><w:p><w:r><w:t>合同正文第一段</w:t></w:r></w:p>'
               '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>金额</w:t></w:r></w:p></w:tc>'
               '<w:tc><w:p><w:r><w:t>988000</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
               '</w:body></w:document>')
pv1 = preview.build(docx, "a.docx")
check("docx 走 html 模式", pv1["mode"] == "html", pv1)
check("docx 正文被解析出来", "合同正文第一段" in pv1["html"])
check("docx 表格被解析出来", "988000" in pv1["html"])

# 最小 xlsx
xlsx = work / "b.xlsx"
with zipfile.ZipFile(xlsx, "w") as z:
    z.writestr("xl/workbook.xml",
               '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
               '<sheets><sheet name="流水"/></sheets></workbook>')
    z.writestr("xl/worksheets/sheet1.xml",
               '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
               '<sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>日期</t></is></c>'
               '<c r="B1" t="inlineStr"><is><t>金额</t></is></c></row>'
               '<row r="2"><c r="A2" t="inlineStr"><is><t>2025-12-31</t></is></c>'
               '<c r="B2"><v>988000</v></c></row></sheetData></worksheet>')
pv2 = preview.build(xlsx, "b.xlsx")
check("xlsx 走 html 模式", pv2["mode"] == "html", pv2)
check("xlsx 表头与数据都在", "日期" in pv2["html"] and "988000" in pv2["html"])

csvp = work / "c.csv"
csvp.write_text("日期,金额\n2025-12-31,988000\n", encoding="utf-8")
pv3 = preview.build(csvp, "c.csv")
check("csv 渲染成表格", pv3["mode"] == "html" and "988000" in pv3["html"], pv3["mode"])

zipp = work / "d.zip"
with zipfile.ZipFile(zipp, "w") as z:
    z.writestr("readme.txt", "hi")
pv4 = preview.build(zipp, "d.zip")
check("zip 列出内部文件", pv4["mode"] == "archive" and pv4["entries"][0]["name"] == "readme.txt",
      pv4)

unknown = work / "e.doc"
unknown.write_bytes(b"\xd0\xcf\x11\xe0")
pv5 = preview.build(unknown, "e.doc")
check("旧版 .doc 明确告知无法预览", (not pv5["ok"]) and "旧版" in pv5["reason"], pv5)

media = work / "f.mp4"
media.write_bytes(b"\x00\x00\x00\x18ftypmp42")
pv6 = preview.build(media, "f.mp4")
check("视频走 media 模式", pv6["mode"] == "media" and pv6["media_kind"] == "video", pv6)

check("不存在的文件给出原因",
      preview.build(work / "nope.pdf", "nope.pdf")["ok"] is False)

print("\n[14] 外部存储：路径测试与保存")
import storage  # noqa: E402

share = TMP / "zspace" / "InquiryCRM"
tres = storage.test({"root": str(share)})
check("可写路径测试通过", tres["ok"], tres)
check("测试返回剩余空间", tres.get("free_gb") is not None, tres)
bad = storage.test({"root": ""})
check("空路径被拒绝", not bad["ok"], bad)
sv = storage.save({"root": str(share)})
check("保存存储路径成功", sv["ok"], sv)
check("保存后提示需要重启", sv.get("need_restart") is True, sv)
cfg = core.load_config()
check("配置里记录了存储根目录",
      (cfg.get("storage") or {}).get("root") == str(share), cfg.get("storage"))
# 迁移测试必须把「本地 data」也指到临时目录，否则会把真实附件搬走（踩过一次）
storage.BASE = TMP / "fake_base"
(storage.BASE / "data" / "attachments").mkdir(parents=True, exist_ok=True)
(storage.BASE / "data" / "attachments" / "a.txt").write_text("x", encoding="utf-8")
storage.DATA = share
no_conf = storage.migrate({})
check("未确认时拒绝迁移", not no_conf["ok"] and "确认" in no_conf["message"], no_conf)
mi = storage.migrate({"confirm": True})
check("确认后迁移可执行", mi["ok"], mi)
check("迁移默认只复制不删原件",
      (storage.BASE / "data" / "attachments" / "a.txt").exists() and mi["moved"] == 0, mi)
check("目标目录已出现文件",
      (share / "attachments" / "a.txt").exists())
mi2 = storage.migrate({"confirm": True, "move": True})
check("显式 move 才删原件",
      mi2["ok"] and not (storage.BASE / "data" / "attachments" / "a.txt").exists(), mi2)
storage.DATA = core.DATA
storage.save({"root": ""})
check("可改回本机存储", (core.load_config().get("storage") or {}).get("root") == "")

print("\n" + "=" * 56)
print("通过 %d 项，失败 %d 项" % (len(PASS), len(FAIL)))
if FAIL:
    print("失败项：")
    for f in FAIL:
        print("  -", f)
print("临时目录：%s" % TMP)
sys.exit(1 if FAIL else 0)
