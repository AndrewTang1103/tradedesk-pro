# -*- coding: utf-8 -*-
"""v5.5 文档中心：读文件内容、提取单据要素、全文搜索、Word/Excel/PPT 预览、OnlyOffice 签名与回传。
测试用的 Office 文件是用标准库现拼的，不依赖 python-docx / openpyxl。"""
import contextlib
import json
import sys
import tempfile
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp(prefix="fext_"))
import core  # noqa: E402

core.DB_PATH = TMP / "t.db"
core.DATA = TMP
core.CONFIG_PATH = TMP / "config.json"
core.init_db()
import filing  # noqa: E402
import filing_extract as fx  # noqa: E402
import office_preview  # noqa: E402
import office_online  # noqa: E402

office_online.VERSIONS = TMP / "versions"
ok = fail = 0


def check(name, cond, detail=""):
    global ok, fail
    if cond:
        ok += 1
        print("  ✓", name)
    else:
        fail += 1
        print("  ✗", name, detail)


DISK = TMP / "DUOWEI 客户"
CL = "2. Asia-亚洲/沙特阿拉伯-Saudi Arabia/1. Obeikan Glass Company"
BASE = DISK / CL
CT = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082")


def make_docx(p: Path):
    p.parent.mkdir(parents=True, exist_ok=True)
    W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
    doc = (CT + '<w:document %s><w:body>'
           '<w:p><w:pPr><w:pStyle w:val="Title"/></w:pPr><w:r><w:t>SALES CONTRACT</w:t></w:r></w:p>'
           '<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>Contract No.: DW-T-20251118-56</w:t></w:r></w:p>'
           '<w:p><w:r><w:t>Buyer: Obeikan Glass Company. Price term: CIF Jeddah. Payment: 30%% T/T in advance, 65%% against B/L copy.</w:t></w:r></w:p>'
           '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Item</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Amount</w:t></w:r></w:p></w:tc></w:tr>'
           '<w:tr><w:tc><w:p><w:r><w:t>Sandwich panels</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>USD 2,180,272.00</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
           '<w:p><w:r><w:t>Total Contract Value: USD 2,180,272.00, signed on 2025-11-18.</w:t></w:r></w:p>'
           '<w:p><w:r><w:drawing><a:blip r:embed="rId9"/></w:drawing></w:r></w:p>'
           '</w:body></w:document>') % W
    rels = (CT + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId9" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/image1.png"/></Relationships>')
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("word/document.xml", doc)
        z.writestr("word/_rels/document.xml.rels", rels)
        z.writestr("word/media/image1.png", PNG)


def make_xlsx(p: Path):
    p.parent.mkdir(parents=True, exist_ok=True)
    S = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("xl/workbook.xml", CT + '<workbook %s><sheets><sheet name="Packing List" sheetId="1" r:id="rId1"/>'
                   '<sheet name="Hidden" sheetId="2" state="hidden" r:id="rId2"/></sheets></workbook>' % S)
        z.writestr("xl/_rels/workbook.xml.rels", CT + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="x" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="x" Target="worksheets/sheet2.xml"/></Relationships>')
        z.writestr("xl/sharedStrings.xml", CT + '<sst %s><si><t>Container</t></si><si><t>TCNU2846210</t></si><si><t>Weight</t></si></sst>' % S)
        z.writestr("xl/worksheets/sheet1.xml", CT + '<worksheet %s><sheetData>'
                   '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>2</v></c></row>'
                   '<row r="2"><c r="A2" t="s"><v>1</v></c><c r="B2"><v>21540.5</v></c></row>'
                   '</sheetData></worksheet>' % S)
        z.writestr("xl/worksheets/sheet2.xml", CT + '<worksheet %s><sheetData/></worksheet>' % S)


def make_pptx(p: Path):
    p.parent.mkdir(parents=True, exist_ok=True)
    A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
    with zipfile.ZipFile(p, "w") as z:
        for i, (t, b) in enumerate([("施工技术交底", "夹芯板安装顺序"), ("Roof panel", "Overlap 150 mm")], 1):
            z.writestr("ppt/slides/slide%d.xml" % i, CT + '<p:sld %s><a:p><a:r><a:t>%s</a:t></a:r></a:p><a:p><a:r><a:t>%s</a:t></a:r></a:p></p:sld>' % (A, t, b))


def make_pdf(p: Path, lines):
    p.parent.mkdir(parents=True, exist_ok=True)
    content = "BT /F1 11 Tf 50 750 Td " + " ".join("(%s) Tj 0 -16 Td" % ln.replace("(", "\\(").replace(")", "\\)") for ln in lines) + " ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            "<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content),
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += ("%d 0 obj\n%s\nendobj\n" % (i, o)).encode("latin-1")
    xref = len(out)
    out += ("xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)).encode()
    for o in offs:
        out += ("%010d 00000 n \n" % o).encode()
    out += ("trailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (len(objs) + 1, xref)).encode()
    p.write_bytes(out)


make_docx(BASE / "PURCHASE ORDER/Contract-合同/20251118_OGC-2L_Contract_DW-T-20251118-56_Signed.docx")
make_xlsx(BASE / "OTHERS/4. OGC-HB 运输+报关/20260126_OGC-HB_PL_Packing-List.xlsx")
make_pptx(BASE / "OTHERS/3. 售后+生产/20260414_OGC-HB_Handover_施工技术交底.pptx")
make_pdf(BASE / "OTHERS/4. OGC-HB 运输+报关/20260127_OGC-HB_BL_QGD2549303_Final.pdf",
         ["BILL OF LADING", "B/L No.: QGD2549303", "Container: ECMU4962550 TRHU6675021", "Port of loading: Qingdao", "Date: 27 Jan 2026"])
make_pdf(BASE / "PURCHASE ORDER/Payment Records-付款记录/20261027_OGC-2L_Payment_Bank-TT.pdf",
         ["MT103", "Amount: USD 215,483.69", "Value date 2026-10-27", "Ref: 1st against B/L"])
(BASE / "PICTURE").mkdir(parents=True, exist_ok=True)
(BASE / "PICTURE/20260105_OGC-HB_Photo_1.jpeg").write_bytes(b"\xff\xd8\xff" + b"0" * 100)

c = core.connect()
filing.ensure(c)
c.execute("INSERT INTO customers(company_name) VALUES('Obeikan Glass Company')")
cid = c.execute("SELECT last_insert_rowid()").fetchone()[0]
c.commit()
filing.set_root(str(DISK))
filing.link_customer_folder(c, {"customer_id": cid, "folder": CL})
filing.scan_customer(c, cid)


@contextlib.contextmanager
def ldb():
    yield c


print("读文件内容（后台）")
fx.ensure(c)
todo = fx.pending(c, cid)
check("待读：PDF/Word/Excel/PPT 都在，照片不读", len(todo) == 5 and not any(t["ext"] == "jpeg" for t in todo), [t["name"] for t in todo])
fx.start(ldb, cid)
for _ in range(100):
    if not fx.status()["running"]:
        break
    time.sleep(0.05)
st = fx.status()
check("后台读完", not st["running"] and st["done"] == 5, st)
check("读过的不再重复读", fx.pending(c, cid) == [])


def fid(like):
    return c.execute("SELECT id FROM file_index WHERE name LIKE ?", (like,)).fetchone()[0]


print("提取单据要素")
inf = fx.info(c, fid("%Contract_DW-T%"))["file"]
F = inf["fields"]
check("合同号", "DW-T-20251118-56" in F.get("合同号", []), F)
check("合计金额", F.get("合计") == ["USD 2,180,272.00"], F.get("合计"))
check("贸易术语带港口", any(x.startswith("CIF Jeddah") for x in F.get("贸易术语", [])), F.get("贸易术语"))
check("付款方式", any("T/T in advance" in x for x in F.get("付款方式", [])), F.get("付款方式"))
check("日期", "2025-11-18" in F.get("日期", []), F.get("日期"))
bl = fx.info(c, fid("%BL_QGD%"))["file"]["fields"]
check("PDF：提单号、两个柜号、英文日期", bl.get("提单号") == ["QGD2549303"] and bl.get("柜号") == ["ECMU4962550", "TRHU6675021"]
      and "2026-01-27" in bl.get("日期", []), bl)
pay = fx.info(c, fid("%Payment_Bank%"))["file"]["fields"]
check("水单金额", pay.get("金额") == ["USD 215,483.69"], pay)
check("Excel 里的柜号", fx.info(c, fid("%Packing-List%"))["file"]["fields"].get("柜号") == ["TCNU2846210"])
check("照片没有文字，标为不读", fx.info(c, fid("%Photo_1%"))["file"]["text_status"] == "unsupported")

print("全文搜索")
r = fx.search(c, {"q": "QGD2549303", "customer_id": cid})
check("按提单号搜到 PDF，带命中片段", r["total"] == 1 and "[[QGD2549303]]" in r["items"][0]["snippet"], r["items"][:1])
check("按柜号搜到 Excel 和 PDF", {i["ext"] for i in fx.search(c, {"q": "TCNU2846210"})["items"]} == {"xlsx"}
      and fx.search(c, {"q": "ECMU4962550"})["total"] == 1)
check("中文内容也能搜（PPT 里的「安装顺序」）", fx.search(c, {"q": "安装顺序"})["total"] == 1)
check("两个字退回粗搜", fx.search(c, {"q": "交底"})["total"] >= 1)
check("搜不到返回空", fx.search(c, {"q": "不存在的词语"})["total"] == 0)

print("预览")
d = office_preview.render(BASE / "PURCHASE ORDER/Contract-合同/20251118_OGC-2L_Contract_DW-T-20251118-56_Signed.docx", "docx")
check("Word：标题、粗体、表格、内嵌图片", d["ok"] and "<h1>SALES CONTRACT</h1>" in d["html"] and "<b>Contract No.: DW-T-20251118-56</b>" in d["html"]
      and '<table class="pv-t">' in d["html"] and "data:image/png;base64," in d["html"], d.get("html", "")[:300])
x = office_preview.render(BASE / "OTHERS/4. OGC-HB 运输+报关/20260126_OGC-HB_PL_Packing-List.xlsx", "xlsx")
check("Excel：工作表页签、隐藏表不显示、数字右对齐", x["ok"] and "Packing List" in x["html"] and "Hidden" not in x["html"]
      and '<td class="n">21540.5</td>' in x["html"], x.get("html", "")[:400])
pp = office_preview.render(BASE / "OTHERS/3. 售后+生产/20260414_OGC-HB_Handover_施工技术交底.pptx", "pptx")
check("PPT：逐页显示", pp["ok"] and pp["html"].count('class="pv-slide"') == 2 and "<h3>施工技术交底</h3>" in pp["html"])
bad = TMP / "bad.docx"
bad.write_bytes(b"not a zip")
check("坏文件给出明白的提示", not office_preview.render(bad, "docx")["ok"])
check("预览类型判断", [fx.preview_kind(e) for e in ("pdf", "jpeg", "mp4", "xlsx", "doc", "dwg")] ==
      ["pdf", "image", "video", "office", "office_legacy", "none"])

print("OnlyOffice")
check("没设置时说明怎么接", office_online.editor_config(c, fid("%Contract_DW-T%"), "http://h", None)["code"] == "not_configured")
office_online.save_settings({"url": "http://nas:8090/", "secret": "s3cret", "internal": "http://workbench:8765"})
cfg = office_online.editor_config(c, fid("%Contract_DW-T%"), "http://h", {"username": "andrew", "role": "admin"})
check("配置：类型、可编辑、中文界面、回传地址走内部地址", cfg["ok"] and cfg["config"]["documentType"] == "word"
      and cfg["config"]["editorConfig"]["mode"] == "edit" and cfg["config"]["editorConfig"]["lang"] == "zh-CN"
      and cfg["config"]["editorConfig"]["callbackUrl"].startswith("http://workbench:8765/office/callback?"), cfg)
tok = office_online.jwt_decode(cfg["config"]["token"], "s3cret")
check("JWT 用 HS256 签名，内容和配置一致", tok and tok["document"]["key"] == cfg["config"]["document"]["key"])
check("密钥不对验不过", office_online.jwt_decode(cfg["config"]["token"], "wrong") is None)
from urllib.parse import urlparse, parse_qs  # noqa: E402
q = {k: v[0] for k, v in parse_qs(urlparse(cfg["config"]["document"]["url"]).query).items()}
check("取文件链接签名有效", office_online.check_sig(q, "file") == fid("%Contract_DW-T%"))
check("签名不能挪用到回传", office_online.check_sig(q, "cb") == 0)
check("改了 id 就失效", office_online.check_sig(dict(q, id=str(int(q["id"]) + 1)), "file") == 0)
check("看只读用户不能编辑", office_online.editor_config(c, fid("%Contract_DW-T%"), "http://h", {"role": "viewer"})["config"]["editorConfig"]["mode"] == "view")
check("PDF 只能看", office_online.editor_config(c, fid("%BL_QGD%"), "http://h", None)["config"]["editorConfig"]["mode"] == "view")

NEW = b"PK-new-version"


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", str(len(NEW)))
        self.end_headers()
        self.wfile.write(NEW)

    def log_message(self, *a):
        pass


srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
target = BASE / "PURCHASE ORDER/Contract-合同/20251118_OGC-2L_Contract_DW-T-20251118-56_Signed.docx"
old = target.read_bytes()
body = {"key": "k", "status": 1}
check("编辑中（status 1）只回 0，不动文件", office_online.callback(c, fid("%Contract_DW-T%"), body) == {"error": 0} and target.read_bytes() == old)
payload = {"key": "k", "status": 2, "url": "http://127.0.0.1:%d/out.docx" % srv.server_address[1]}
check("token 不对拒绝", office_online.callback(c, fid("%Contract_DW-T%"), {"token": office_online.jwt_encode(payload, "bad")})["error"] == 1)
r = office_online.callback(c, fid("%Contract_DW-T%"), {"token": office_online.jwt_encode(payload, "s3cret")})
check("保存（status 2）：新内容写回原文件", r == {"error": 0} and target.read_bytes() == NEW, r)
baks = list((TMP / "versions").glob("*"))
check("旧版本先备份", len(baks) == 1 and baks[0].read_bytes() == old)
check("索引里的大小跟着更新", c.execute("SELECT size FROM file_index WHERE id=?", (fid("%Contract_DW-T%"),)).fetchone()[0] == len(NEW))
srv.shutdown()

print("\n通过 %d 项，失败 %d 项" % (ok, fail))
sys.exit(1 if fail else 0)
