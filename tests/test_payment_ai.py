# -*- coding: utf-8 -*-
"""payment_ai 识别引擎自测：构造多格式样本 + 异常样本，逐项断言。

运行：python tests/test_payment_ai.py
不会触碰正式库：把 core.DB_PATH 指向临时库后再 init_db。
"""
from __future__ import annotations

import base64
import os
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp(prefix="payai_"))
os.environ.setdefault("PYTHONIOENCODING", "utf-8")

import core  # noqa: E402

core.DB_PATH = TMP / "test.db"
core.DATA = TMP / "data"
core.CONFIG_PATH = TMP / "config.json"   # 绝不触碰正式配置
(core.DATA / "logs").mkdir(parents=True, exist_ok=True)
core.LOG_DIR = core.DATA / "logs"

import payment_ai  # noqa: E402

payment_ai.IMPORT_ROOT = core.DATA / "payment_imports"
payment_ai.LOG_DIR = core.DATA / "logs"
payment_ai.IMPORT_ROOT.mkdir(parents=True, exist_ok=True)
core.init_db()

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  [OK]   " if cond else "  [FAIL] ") + name + ("" if cond else "  → " + str(detail)))


# ------------------------------------------------------------------ 样本构造

def write_xlsx(path: Path, sheets: list) -> None:
    """最小可用 xlsx：sheets = [{"name":..., "rows":[[...]]}]，第一表用 sharedStrings。"""
    shared, sst = [], {}
    for sh in sheets:
        for row in sh["rows"]:
            for c in row:
                c = str(c)
                if c and c not in sst:
                    sst[c] = len(shared)
                    shared.append(c)

    def col(i):
        s = ""
        i += 1
        while i:
            i, r = divmod(i - 1, 26)
            s = chr(65 + r) + s
        return s

    def sheet_xml(rows, use_shared):
        out = ['<?xml version="1.0" encoding="UTF-8"?><worksheet '
               'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>']
        for ri, row in enumerate(rows, 1):
            out.append('<row r="%d">' % ri)
            for ci, val in enumerate(row):
                val = str(val)
                if not val:
                    continue
                ref = "%s%d" % (col(ci), ri)
                if use_shared:
                    out.append('<c r="%s" t="s"><v>%d</v></c>' % (ref, sst[val]))
                else:
                    out.append('<c r="%s" t="inlineStr"><is><t>%s</t></is></c>'
                               % (ref, val.replace("&", "&amp;").replace("<", "&lt;")))
            out.append("</row>")
        out.append("</sheetData></worksheet>")
        return "".join(out)

    n = len(sheets)
    ct = ['<?xml version="1.0" encoding="UTF-8"?><Types '
          'xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>']
    for i in range(1, n + 1):
        ct.append('<Override PartName="/xl/worksheets/sheet%d.xml" ContentType="application/'
                  'vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' % i)
    ct.append('<Override PartName="/xl/sharedStrings.xml" ContentType="application/'
              'vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/></Types>')

    rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.'
            'openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
            'officeDocument" Target="xl/workbook.xml"/></Relationships>')

    wb = ['<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats'
          '.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/'
          'officeDocument/2006/relationships"><sheets>']
    wbrels = ['<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.'
              'openxmlformats.org/package/2006/relationships">']
    for i, sh in enumerate(sheets, 1):
        wb.append('<sheet name="%s" sheetId="%d" r:id="rId%d"/>' % (sh["name"], i, i))
        wbrels.append('<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/'
                      'officeDocument/2006/relationships/worksheet" '
                      'Target="worksheets/sheet%d.xml"/>' % (i, i))
    wb.append("</sheets></workbook>")
    n_rel = n + 1
    wbrels.append('<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/'
                  'officeDocument/2006/relationships/sharedStrings" '
                  'Target="sharedStrings.xml"/>' % n_rel)
    wbrels.append("</Relationships>")

    sst_xml = ('<?xml version="1.0" encoding="UTF-8"?><sst xmlns="http://schemas.'
               'openxmlformats.org/spreadsheetml/2006/main" count="%d" uniqueCount="%d">%s</sst>'
               % (len(shared), len(shared),
                  "".join('<si><t>%s</t></si>' % s.replace("&", "&amp;").replace("<", "&lt;")
                          for s in shared)))

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "".join(ct))
        z.writestr("_rels/.rels", rels)
        z.writestr("xl/workbook.xml", "".join(wb))
        z.writestr("xl/_rels/workbook.xml.rels", "".join(wbrels))
        z.writestr("xl/sharedStrings.xml", sst_xml)
        for i, sh in enumerate(sheets, 1):
            z.writestr("xl/worksheets/sheet%d.xml" % i, sheet_xml(sh["rows"], i == 1))


def write_docx(path: Path, table_rows: list, paragraphs: list) -> None:
    def esc(s):
        return str(s).replace("&", "&amp;").replace("<", "&lt;")

    body = "".join('<w:p><w:r><w:t>%s</w:t></w:r></w:p>' % esc(p) for p in paragraphs)
    body += "<w:tbl>"
    for row in table_rows:
        body += "<w:tr>" + "".join("<w:tc><w:p><w:r><w:t>%s</w:t></w:r></w:p></w:tc>"
                                  % esc(c) for c in row) + "</w:tr>"
    body += "</w:tbl>"
    doc = ('<?xml version="1.0" encoding="UTF-8"?><w:document '
           'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           '<w:body>%s</w:body></w:document>' % body)
    ct = ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats'
          '.org/package/2006/content-types"><Default Extension="rels" ContentType="application/'
          'vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" '
          'ContentType="application/xml"/><Override PartName="/word/document.xml" '
          'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.'
          'document.main+xml"/></Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.'
            'openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
            'officeDocument" Target="word/document.xml"/></Relationships>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", doc)


def write_pdf(path: Path, lines: list) -> None:
    """手写最小 PDF：每条文本一行 (xxx) Tj，供回归测试文本层。"""
    stream = ["BT", "/F1 10 Tf", "40 760 Td", "14 TL"]
    for ln in lines:
        safe = str(ln).replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
        stream.append("(%s) Tj T*" % safe)
    stream.append("ET")
    content = "\n".join(stream).encode("latin-1", "replace")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + obj + b"\nendobj\n"
    xref_at = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objs) + 1, xref_at)
    path.write_bytes(bytes(out))


def up(path: Path, contract_id=0, use_ai=False) -> dict:
    return payment_ai.extract({"contract_id": contract_id,
                               "file_name": path.name,
                               "data_base64": base64.b64encode(path.read_bytes()).decode(),
                               "use_ai": use_ai})


# ------------------------------------------------------------------ 1. xlsx 双表

print("\n[1] xlsx（多表 / 合计行 / 千分位 / 币种列）")
x = TMP / "收款明细.xlsx"
write_xlsx(x, [
    {"name": "收款明细", "rows": [
        ["OGC 二线项目收款明细", "", "", "", "", "", ""],
        ["客户：Obeikan Glass", "", "币种：USD", "", "", "", ""],
        ["日期", "币种", "收款金额", "款项性质", "银行流水号", "付款方", "备注"],
        ["2026-10-27", "USD", "215,483.69", "见提单付款", "FT26300051385049", "Obeikan Glass", "第1批"],
        ["2026-11-02", "USD", "11,341.25", "尾款", "FT26315000112233", "Obeikan Glass", "5% retention"],
        ["合计", "", "226,824.94", "", "", "", ""],
        ["余额", "", "1,088,000.00", "", "", "", ""],
    ]},
    {"name": "银行流水", "rows": [
        ["交易日期", "交易金额", "币种", "摘要", "交易流水号"],
        ["2026/11/10", "1,000.00", "USD", "预付款", "T001"],
        ["2026/11/11", "2,500.50", "USD", "收款", "T002"],
        ["2026/11/12", "(500.00)", "USD", "退款", "T003"],
    ]},
])
r = up(x)
check("xlsx 识别成功", r.get("ok"), r.get("message"))
rows = r.get("rows") or []
check("xlsx 识别 4 条（2+2，合计/余额/退款已排除）", len(rows) == 4, len(rows))
if rows:
    check("金额精确到分 215483.69", any(abs(x["amount"] - 215483.69) < 0.001 for x in rows),
          [x["amount"] for x in rows])
    check("币种识别 USD", all(x["currency"] == "USD" for x in rows),
          [x["currency"] for x in rows])
    check("条款类型 infer：尾款=Retention",
          any(x["type"] == "Retention" for x in rows), [(x["type"]) for x in rows])
    check("提单款识别 B/L payment",
          any(x["type"] == "B/L payment" for x in rows), [(x["type"]) for x in rows])
    check("日期归一化 YYYY-MM-DD",
          all(len(x["date"]) == 10 and x["date"][4] == "-" for x in rows),
          [x["date"] for x in rows])
    check("流水号保留", any(x["bank_ref"] == "FT26300051385049" for x in rows))
    check("金额合计正确",
          abs(r["summary"]["total"] -
              sum(x["amount"] for x in rows)) < 0.01, r["summary"]["total"])
check("跳过行有说明（合计/余额/退款）", r.get("skipped_total", 0) >= 3,
      r.get("skipped_total"))
check("跳过原因含合计", any("合计" in s["reason"] for s in r.get("skipped", [])),
      [s["reason"] for s in r.get("skipped", [])])

# ------------------------------------------------------------------ 2. 重复检测

print("\n[2] 与合同已有收款去重")
with core.DB_LOCK, core.connect() as c:
    c.execute("INSERT INTO pay_contracts(id,contract_no,title,currency,original_value,"
              "created_at,updated_at) VALUES(1,'T-1','测试合同','USD',100000,'x','x')")
    c.execute("INSERT INTO pay_receipts(contract_id,date,type,bank_ref,amount,created_at) "
              "VALUES(1,'2026-10-27','B/L payment','FT26300051385049',215483.69,'x')")
r2 = up(x, contract_id=1)
dup = [x for x in r2["rows"] if x["duplicate"]]
check("识别到 1 条与已有收款重复", len(dup) == 1, len(dup))
check("重复记录默认不勾选", dup and dup[0]["selected"] is False)
check("摘要提示重复数", r2["summary"]["duplicates"] == 1, r2["summary"]["duplicates"])

# ------------------------------------------------------------------ 3. CSV 欧陆写法

print("\n[3] CSV（分号分隔 / 1.234,56 欧陆金额 / 日.月.年）")
c1 = TMP / "bank.csv"
c1.write_bytes("交易日期;金额;币种;参考号;摘要\n27.10.2026;1.234,56;EUR;EU-1;首付款\n"
               "2026-10-30;2 000,00;EUR;EU-2;尾款\n".encode("utf-8"))
r3 = up(c1)
check("CSV 识别成功", r3.get("ok"), r3.get("message"))
rows3 = r3.get("rows") or []
check("CSV 识别 2 条", len(rows3) == 2, len(rows3))
if rows3:
    check("欧陆金额 1234.56", abs(rows3[0]["amount"] - 1234.56) < 0.001, rows3[0]["amount"])
    check("日期 27.10.2026 → 2026-10-27", rows3[0]["date"] == "2026-10-27", rows3[0]["date"])
    check("EUR 币种", rows3[0]["currency"] == "EUR", rows3[0]["currency"])

# ------------------------------------------------------------------ 4. 纯文本布局

print("\n[4] 纯文本（多空格分列 + 合计行）")
t1 = TMP / "流水.txt"
t1.write_text("交易日期        收款金额     币种   流水号\n"
              "2026-11-01      12,000.00    USD    TT20261101001\n"
              "2026-11-05      8,500.00     USD    TT20261105002\n"
              "合计            20,500.00\n", encoding="utf-8")
r4 = up(t1)
check("文本识别成功", r4.get("ok"), r4.get("message"))
check("文本识别 2 条（合计已排除）", len(r4.get("rows") or []) == 2,
      len(r4.get("rows") or []))
check("文本合计 20500", abs((r4.get("summary") or {}).get("total", 0) - 20500) < 0.01,
      (r4.get("summary") or {}).get("total"))

# ------------------------------------------------------------------ 5. docx 表格

print("\n[5] docx（表格 + 正文）")
d1 = TMP / "对账单.docx"
write_docx(d1, [["日期", "金额", "摘要"],
                ["2026-09-28", "5,000.00", "定金"],
                ["2026-10-08", "15,000.00", "发货前付款"]], ["XX 项目对账单", "请核对"])
r5 = up(d1)
check("docx 识别成功", r5.get("ok"), r5.get("message"))
check("docx 识别 2 条", len(r5.get("rows") or []) == 2, len(r5.get("rows") or []))
check("docx 定金 → Advance",
      any(x["type"] == "Advance" for x in (r5.get("rows") or [])),
      [x["type"] for x in (r5.get("rows") or [])])

# ------------------------------------------------------------------ 6. PDF

print("\n[6] PDF（文字层）")
p1 = TMP / "statement.pdf"
write_pdf(p1, ["Transaction Date   Amount    Reference",
               "2026-10-01         3,200.00  PDF-001",
               "2026-10-02         1,800.00  PDF-002"])
r6 = up(p1)
check("PDF 识别成功", r6.get("ok"), r6.get("message"))
check("PDF 识别 2 条", len(r6.get("rows") or []) == 2, len(r6.get("rows") or []))

# ------------------------------------------------------------------ 7. 异常样本

print("\n[7] 异常与失败提示")
png = TMP / "scan.png"
png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 64)
r7 = up(png)
# v4.5：图片走 OCR 通道，本机有无引擎都应给出明确失败码与可执行建议
check("图片 → 明确失败码（need_ocr/ocr_failed）",
      r7.get("code") in ("need_ocr", "ocr_failed") and bool(r7.get("hint")),
      (r7.get("code"), r7.get("message")))

bad = TMP / "broken.xlsx"
bad.write_bytes(b"not a zip at all")
r8 = up(bad)
check("损坏文件 → parse_error", r8.get("code") == "parse_error" and r8.get("hint"),
      r8.get("message"))

xls = TMP / "old.xls"
xls.write_bytes(b"\xd0\xcf\x11\xe0")
r9 = up(xls)
check("旧版 xls → legacy_format", r9.get("code") == "legacy_format", r9.get("message"))

empty = TMP / "empty.xlsx"
write_xlsx(empty, [{"name": "Sheet1", "rows": [["日期", "金额"], ["", ""]]}])
r10 = up(empty)
check("空表 → no_records 带排查建议",
      r10.get("code") == "no_records" and "日期" in (r10.get("hint") or ""),
      r10.get("message"))

onlybal = TMP / "balance.csv"
onlybal.write_text("日期,余额\n2026-01-01,1000\n2026-01-02,2000\n", encoding="utf-8")
r11 = up(onlybal)
check("只有余额列 → 不误报为收款", not r11.get("ok") or not (r11.get("rows") or []),
      (r11.get("rows") or [])[:1])

r12 = payment_ai.extract({"file_name": "x.exe", "data_base64": "AAAA"})
check("不支持扩展名 → unsupported_ext", r12.get("code") == "unsupported_ext")

r13 = payment_ai.extract({"file_name": "a.csv", "data_base64": "!!!notbase64"})
check("坏 base64 → bad_base64", r13.get("code") == "bad_base64")

# ------------------------------------------------------------------ 8. 提交入库

print("\n[8] 提交入库与进度重算")
r14 = up(x, contract_id=1)
sel = [dict(x) for x in r14["rows"] if x["selected"]]
res = payment_ai.commit({"contract_id": 1, "import_id": r14["import_id"], "rows": sel})
check("提交成功", res.get("ok"), res.get("message"))
check("写入条数 = 勾选条数", (res.get("inserted") or 0) == len(sel),
      "%s vs %s" % (res.get("inserted"), len(sel)))
again = payment_ai.commit({"contract_id": 1, "import_id": r14["import_id"], "rows": sel})
check("重复提交被拦截（去重生效）", not again.get("ok"), again.get("message"))
with core.DB_LOCK, core.connect() as c:
    n = c.execute("SELECT COUNT(*) FROM pay_receipts WHERE contract_id=1 AND source='ai'"
                  ).fetchone()[0]
    rec = payment_ai._existing_receipts(1)
check("库中 AI 来源收款 = 勾选数", n == len(sel), n)
check("人工录入不受影响（仍为 manual 记录）", len(rec) >= 1)

import payment  # noqa: E402
with core.DB_LOCK, core.connect() as c:
    d = payment.detail(c, 1)
check("付款详情读取正常（含 source 字段）", d.get("ok") and
      "source" in (d["receipts"][0] if d["receipts"] else {}), d.get("ok"))

# ------------------------------------------------------------------ 9. 历史与设置

print("\n[9] 历史 / 状态 / AI 设置")
h = payment_ai.history(20)
check("历史列表有记录", h.get("ok") and h["items"], h.get("total"))
check("历史含失败记录", any(x["status"] == "failed" for x in h["items"]),
      [x["status"] for x in h["items"]])
st = payment_ai.status()
check("状态含格式清单", len(st.get("formats") or []) >= 6)
check("AI 默认未启用", st["ai"]["enabled"] is False)
sres = payment_ai.save_ai_settings({"enabled": True, "endpoint": "http://127.0.0.1:9/v1/chat",
                                    "model": "test-model", "api_key": "sk-test-123"})
check("保存 AI 设置成功", sres.get("ok"), sres)
st2 = payment_ai.status()
check("密钥已加密存储且可解密", st2["ai"]["key_set"] and payment_ai.ai_key() == "sk-test-123")
check("配置里看不到明文密钥",
      "sk-test-123" not in (core.CONFIG_PATH.read_text(encoding="utf-8")
                            if core.CONFIG_PATH.exists() else ""))
tres = payment_ai.test_ai()
check("AI 不通时给出明确失败提示", not tres.get("ok") and ("接口不" in tres.get("message", "") or "连不上 AI 接口" in tres.get("message", "")),
      tres.get("message"))
payment_ai.save_ai_settings({"enabled": False, "clear_key": True})
check("清空密钥生效", not payment_ai.status()["ai"]["key_set"])

# ------------------------------------------------------------------ 10. 汇总口径

print("\n[10] 汇总口径")
if r.get("summary"):
    s = r["summary"]
    check("按类型汇总之和 = 总额",
          abs(sum(x["amount"] for x in s["by_type"]) - s["total"]) < 0.01,
          (sum(x["amount"] for x in s["by_type"]), s["total"]))
    check("按月份汇总之和 = 总额",
          abs(sum(x["amount"] for x in s["by_month"]) - s["total"]) < 0.01)
    check("置信度分布合计 = 条数",
          sum(s["confidence"].values()) == s["selected"],
          (s["confidence"], s["selected"]))

# ------------------------------------------------------------------ 11. AI 增强（本地 mock）

print("\n[11] AI 增强调用链（本地 mock 服务）")
import json  # noqa: E402
import threading  # noqa: E402
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # noqa: E402

# 本地引擎无法结构化的叙述式文本：用来验证 AI 增强确实能补位
narr = TMP / "付款通知.txt"
narr.write_text("付款通知\n"
                "我方已于 2026-10-01 收到买家货款 3200.00 美元，参考号 PDF-001。\n"
                "另于 2026-10-02 收到 1800.00 美元，参考号 PDF-002。\n", encoding="utf-8")
r_local = up(narr, contract_id=0)
# v4.5：列对不齐不再整份放弃，改为「按行兜底提取」并强制人工核对
_narr_rows = r_local.get("rows") or []
check("叙述式文本按行提取出 2 条候选", len(_narr_rows) == 2,
      [(r.get("date"), r.get("amount")) for r in _narr_rows])
check("叙述式候选金额正确",
      sorted(round(r["amount"], 2) for r in _narr_rows) == [1800.0, 3200.0],
      [r["amount"] for r in _narr_rows])
check("叙述式候选一律低置信度并带核对提示",
      all(r["confidence"] <= 0.7 and any("核对" in i for i in r["issues"])
          for r in _narr_rows),
      [(r["confidence"], r["issues"]) for r in _narr_rows])

MOCK_CALLS = []


class MockAI(BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n) or b"{}")
        MOCK_CALLS.append({"auth": self.headers.get("Authorization"), "body": body})
        ua = body.get("messages", [{}])[-1].get("content", "")
        if "回复 OK" in ua:
            payload = {"choices": [{"message": {"content": "OK"}}]}
        else:
            recs = {"records": [
                {"date": "2026-10-01", "amount": 3200.0, "currency": "USD",
                 "type": "Advance", "bank_ref": "PDF-001", "payer": "ACME",
                 "remark": "model row", "line": 2},
                {"date": "2026-10-02", "amount": 1800.0, "currency": "USD",
                 "type": "Other", "bank_ref": "PDF-002", "payer": "ACME",
                 "remark": "model row", "line": 3},
                {"date": "2026-10-03", "amount": 0, "currency": "USD"}]}
            payload = {"choices": [{"message": {"content":
                       "```json\n" + json.dumps(recs) + "\n```"}}]}
        raw = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *a):
        pass


srv = ThreadingHTTPServer(("127.0.0.1", 0), MockAI)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()

payment_ai.save_ai_settings({"enabled": True,
                             "endpoint": "http://127.0.0.1:%d/v1/chat/completions" % port,
                             "model": "mock-1", "api_key": "sk-mock-abc", "timeout": 10})
check("AI 就绪状态", payment_ai.ai_status()["ready"])
ok_test = payment_ai.test_ai()
check("连通性探针通过", ok_test.get("ok"), ok_test.get("message"))
check("探针带上 Bearer 密钥",
      any(c["auth"] == "Bearer sk-mock-abc" for c in MOCK_CALLS),
      [c["auth"] for c in MOCK_CALLS])

ai_text = TMP / "付款通知_无结构化.txt"
ai_text.write_text("付款通知\n货款两笔已到账，参考号 PDF-001 与 PDF-002，请查收。\n",
                  encoding="utf-8")
r15 = up(ai_text, contract_id=0, use_ai=True)
check("本地 + AI 合并成功", r15.get("ok"), r15.get("message"))
check("引擎标记为 local+ai", r15.get("engine") == "local+ai", r15.get("engine"))
ai_rows = [x for x in (r15.get("rows") or []) if x["engine"] == "llm"]
check("AI 补充记录已并入", len(ai_rows) == 2, len(ai_rows))
check("AI 记录金额解析正确",
      sorted(x["amount"] for x in ai_rows) == [1800.0, 3200.0],
      [x["amount"] for x in ai_rows])
check("AI 记录带核对提示", all("AI 模型识别" in " ".join(x["issues"]) for x in ai_rows))
check("AI 无金额记录被丢弃", all(x["amount"] > 0 for x in ai_rows))
check("本地与 AI 同键不重复",
      len({(x["date"], x["amount"], x["bank_ref"]) for x in r15["rows"]}) ==
      len(r15["rows"]), len(r15["rows"]))

payment_ai.save_ai_settings({"enabled": False, "clear_key": True})
srv.shutdown()
r16 = up(p1, contract_id=0, use_ai=True)
check("未启用时 use_ai 静默回退本地", r16.get("ok") and r16.get("engine") == "local",
      r16.get("engine"))

print("\n" + "=" * 60)
print("通过 %d 项，失败 %d 项" % (len(PASS), len(FAIL)))
if FAIL:
    print("失败项：" + "、".join(FAIL))
print("临时目录：" + str(TMP))
sys.exit(1 if FAIL else 0)
