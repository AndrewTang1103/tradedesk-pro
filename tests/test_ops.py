# -*- coding: utf-8 -*-
"""操作链路：新建合同、合同步骤、重复合同、删除/合并项目、删除项目文档。运行：python tests/test_ops.py"""
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
import core

TMP = Path(tempfile.mkdtemp(prefix="crm_ops_test_"))
core.DB_PATH = TMP / "t.db"
core.DATA = TMP
core.CONFIG_PATH = TMP / "config.json"
import demo_data  # noqa: E402
import knowledge  # noqa: E402
import ops  # noqa: E402
import payment  # noqa: E402

PASS, FAIL = [], []


def check(name, ok, extra=None):
    (PASS if ok else FAIL).append(name)
    print(("  [OK]   " if ok else "  [FAIL] ") + name + ("" if ok else "  -> " + repr(extra)))


core.init_db()
c = core.connect()
demo_data.load(c)
c.commit()
CU = c.execute("SELECT id FROM customers WHERE company_name LIKE 'Lumen%'").fetchone()[0]
base = {"customer_id": CU, "title": "LED 台灯 2000 台", "contract_no": "SC-2026-040", "original_value": "18,500",
        "advance_pct": 30, "bl_pct": 70, "retention_pct": 0}

print("新建合同")
check("没选客户被拒绝", not ops.new_contract(c, dict(base, customer_id=0))["ok"])
check("没填金额被拒绝", not ops.new_contract(c, dict(base, original_value=""))["ok"])
r = ops.new_contract(c, dict(base, advance_pct=30, bl_pct=60))
check("比例不到 100% 被拒绝并说明现在是多少", not r["ok"] and "90" in r["message"], r)
r = ops.new_contract(c, base)
CID = r.get("id")
row = dict(c.execute("SELECT * FROM pay_contracts WHERE id=?", (CID,)).fetchone())
check("建成：金额去千分位、比例存成小数", r["ok"] and row["original_value"] == 18500 and abs(row["advance_pct"] - 0.3) < 1e-9 and row["customer_id"] == CU, row)
r = ops.new_contract(c, base)
check("同一合同号再建会被拦下并指向已有的那份", not r["ok"] and r.get("duplicate") and r["duplicate_id"] == CID, r)
r = ops.new_contract(c, dict(base, allow_duplicate=True))
DUP = r.get("id")
check("确认后允许重复建", r["ok"] and DUP != CID)
d = ops.duplicate_contracts(c)["duplicates"]
check("重复合同互相标出", d.get(CID) == [DUP] and d.get(DUP) == [CID], d)
payment.delete_row(c, "contract", DUP)
check("删掉一份后不再提示重复", CID not in ops.duplicate_contracts(c)["duplicates"])

print("合同步骤")
f = ops.flow(c, CID)
check("新合同：停在排付款之后，下一步等预付款", f["ok"] and [s["done"] for s in f["steps"]] == [True, True, False, False, False] and f["next"]["action"] == "receipt", f)
payment.save_receipt(c, {"contract_id": CID, "date": "2026-11-10", "amount": 5550, "type": "Advance"})
f = ops.flow(c, CID)
check("收到预付款后：下一步安排出运", f["steps"][3]["done"] and f["next"]["key"] == "ship", f["next"])
c.execute("UPDATE pay_contracts SET ship_status='shipped' WHERE id=?", (CID,))
f = ops.flow(c, CID)
check("出运后：下一步收回余款，并写出金额", f["steps"][2]["done"] and "12,950.00" in f["next"]["title"], f["next"])
payment.save_receipt(c, {"contract_id": CID, "date": "2026-11-15", "amount": 12950, "type": "B/L payment"})
f = ops.flow(c, CID)
check("收齐后：五步全完成，显示已结清", all(s["done"] for s in f["steps"]) and f["next"]["key"] == "settled", f)
HID = c.execute("SELECT id FROM pay_contracts WHERE contract_no='SC-2026-034'").fetchone()[0]
f = ops.flow(c, HID)
check("有逾期款的合同：先催款", f["overdue"] >= 1 and "催款" in f["next"]["title"], f["next"])
check("不存在的合同", not ops.flow(c, 99999)["ok"])

print("项目")
p1 = knowledge.create_project(c, {"name": "Lumen 台灯项目", "customer_id": CU})
p2 = knowledge.create_project(c, {"name": "Lumen 台灯项目（重复）", "customer_id": CU})
P1, P2 = p1.get("id") or p1["project"]["id"], p2.get("id") or p2["project"]["id"]
c.execute("UPDATE pay_contracts SET project_id=? WHERE id=?", (P2, CID))
f1 = TMP / "spec.pdf"; f1.write_bytes(b"x")
outside = Path(tempfile.mkdtemp()) / "keep.txt"; outside.write_text("keep")
c.execute("INSERT INTO project_docs(project_id,file_name,file_path,uploaded_at) VALUES(?,?,?,?)", (P2, "spec.pdf", str(f1), core.now_str()))
D1 = c.execute("SELECT last_insert_rowid()").fetchone()[0]
c.execute("INSERT INTO project_docs(project_id,file_name,file_path,uploaded_at) VALUES(?,?,?,?)", (P2, "keep.txt", str(outside), core.now_str()))
D2 = c.execute("SELECT last_insert_rowid()").fetchone()[0]
n2 = c.execute("SELECT COUNT(*) FROM project_nodes WHERE project_id=?", (P2,)).fetchone()[0]
r = ops.merge_projects(c, {"keep_id": P1, "merge_id": P2})
check("合并项目：合同、文档、节点都搬到保留的项目", r["ok"] and c.execute("SELECT project_id FROM pay_contracts WHERE id=?", (CID,)).fetchone()[0] == P1
      and c.execute("SELECT COUNT(*) FROM project_docs WHERE project_id=?", (P1,)).fetchone()[0] == 2
      and not c.execute("SELECT 1 FROM projects WHERE id=?", (P2,)).fetchone(), r)
check("不能自己并自己", not ops.merge_projects(c, {"keep_id": P1, "merge_id": P1})["ok"])
r = ops.delete_project_doc(c, {"id": D1})
check("删项目文档先确认", not r["ok"] and r.get("need_confirm") and f1.exists())
check("确认后删除记录和原件", ops.delete_project_doc(c, {"id": D1, "confirm": True})["ok"] and not f1.exists())
r = ops.delete_project(c, {"id": P1})
check("删项目先给出影响面", not r["ok"] and r["need_confirm"] and r["impact"]["contracts"] == 1 and r["impact"]["project_docs"] == 1, r)
r = ops.delete_project(c, {"id": P1, "confirm": True})
check("删项目：合同保留、只是不再归属；项目和节点清掉", r["ok"] and c.execute("SELECT project_id FROM pay_contracts WHERE id=?", (CID,)).fetchone()[0] is None
      and c.execute("SELECT COUNT(*) FROM pay_contracts WHERE id=?", (CID,)).fetchone()[0] == 1
      and c.execute("SELECT COUNT(*) FROM project_nodes WHERE project_id=?", (P1,)).fetchone()[0] == 0
      and c.execute("SELECT COUNT(*) FROM project_docs WHERE id=?", (D2,)).fetchone()[0] == 0, r)
check("数据目录以外的文件不会被删", outside.exists())
print("v5.3 合同右栏与询盘要点")
HID2 = c.execute("SELECT id FROM pay_contracts WHERE contract_no='SC-2026-034'").fetchone()[0]
sd = ops.contract_side(c, HID2)
st = {p["label"]: p["status"] for p in sd["plan"]}
check("付款计划：预付已收齐、见提单逾期、无尾款", st.get("预付款") == "已收齐" and st.get("见提单款", "").startswith("逾期") and st.get("尾款") == "没有这一段", st)
check("最近动态：有建立合同、开船、到账，按日期倒序", sd["log"] and [x["ts"] for x in sd["log"]] == sorted([x["ts"] for x in sd["log"]], reverse=True)
      and any("到账" in x["text"] for x in sd["log"]) and any("开船" in x["text"] for x in sd["log"]), sd["log"])
check("不存在的合同", not ops.contract_side(c, 99999)["ok"])
facts = {}
for (iid, subj) in c.execute("SELECT id, subject FROM inquiries").fetchall():
    facts[subj] = {f["k"]: f["v"] for f in ops.inquiry_facts(c, iid)["facts"]}
q = facts["RE: Quotation for 5,000 pcs vacuum flask"]
check("询盘要点：从标题认出产品和数量", q["产品"] == "vacuum flask" and q["数量"] == "5,000 pcs", q)
check("询盘要点：认出柜型数量", facts["Inquiry: storage boxes, 40HQ"]["数量"] == "40HQ", facts["Inquiry: storage boxes, 40HQ"])
check("询盘要点：客户在问什么", "交期" in q["客户在问"], q)
check("询盘要点：有逾期款的客户会标出来", "逾期" in facts["Inquiry: storage boxes, 40HQ"]["客户"], facts["Inquiry: storage boxes, 40HQ"])
check("不存在的询盘", not ops.inquiry_facts(c, 99999)["ok"])
check("未知路径返回 None", ops.handle(c, "GET", "/api/ops/x", {}) is None)

print("流程顺手：合同列表带客户名、登了提单自动「已出运」")
lst = payment.list_contracts(c)["items"]
check("合同列表带客户名", all(x["customer_name"] for x in lst if x["customer_id"]), [(x["contract_no"], x["customer_name"]) for x in lst])
cid0 = c.execute("SELECT id FROM pay_contracts WHERE COALESCE(ship_status,'') IN ('','preparing') AND COALESCE(deleted_at,'')='' LIMIT 1").fetchone()[0]
c.execute("UPDATE pay_contracts SET ship_status='preparing', etd='' WHERE id=?", (cid0,))
r = payment.save_batch(c, {"contract_id": cid0, "batch_no": 9, "containers": 1})
st = c.execute("SELECT ship_status FROM pay_contracts WHERE id=?", (cid0,)).fetchone()[0]
check("没登提单的批次不改出运进度", st == "preparing", st)
r = payment.save_batch(c, {"contract_id": cid0, "batch_no": 10, "bl_no": "HLCU1", "bl_date": "2026-11-15"})
row = c.execute("SELECT ship_status, etd FROM pay_contracts WHERE id=?", (cid0,)).fetchone()
check("登了提单：出运进度改成已出运，开船日用提单日", row[0] == "shipped" and row[1] == "2026-11-15" and "已出运" in r["message"], (tuple(row), r))
c.execute("UPDATE pay_contracts SET ship_status='arrived' WHERE id=?", (cid0,))
payment.save_batch(c, {"contract_id": cid0, "batch_no": 11, "bl_no": "HLCU2", "bl_date": "2026-11-16"})
check("已到港的不往回改", c.execute("SELECT ship_status FROM pay_contracts WHERE id=?", (cid0,)).fetchone()[0] == "arrived")
c.commit()

print("接入 DeepSeek：询盘要点、统一开关")
import contextlib, json as _json, threading  # noqa: E402
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # noqa: E402
import payment_ai  # noqa: E402
import skills  # noqa: E402
SEEN = []


class _H(BaseHTTPRequestHandler):
    def do_POST(self):
        body = _json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SEEN.append(body)
        out = {"product": "真空保温杯 500ml", "quantity": "5,000 只", "asks": ["报价", "交期"],
               "destination": "洛杉矶", "deadline": "", "summary": "要报价和交期"}
        d = _json.dumps({"choices": [{"message": {"content": _json.dumps(out, ensure_ascii=False)}}]}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(d))); self.end_headers(); self.wfile.write(d)

    def log_message(self, *a):
        pass


srv = ThreadingHTTPServer(("127.0.0.1", 0), _H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
url = "http://127.0.0.1:%d/deepseek/chat/completions" % srv.server_address[1]
iid = c.execute("SELECT id FROM inquiries WHERE subject LIKE 'RE: Quotation%'").fetchone()[0]
v0 = ops.inquiry_facts_view(c, iid)
check("没接模型时按规则识别，并告诉前端 AI 不可用", v0["engine"] == "local" and not v0["ai_ready"], v0)
skills.save_model({"endpoint": url, "model": "deepseek-v4-flash", "api_key": "sk-test", "enabled": True})
st = payment_ai.ai_status()
check("技能中心一个开关，收款识别也跟着开", st["ready"] and st["provider"] == "DeepSeek" and st["text_only"], st)
check("DeepSeek 不看图片：OCR 里不放视觉模型", "vision" not in payment_ai.ocr_providers())


@contextlib.contextmanager
def _ldb():
    yield c


r = ops.inquiry_facts_ai(_ldb, {"id": iid})
fx = {f["k"]: f["v"] for f in r.get("facts", [])}
check("DeepSeek 读出的产品和数量进了四格", fx.get("产品") == "真空保温杯 500ml" and fx.get("数量") == "5,000 只", r)
check("「客户」一格仍用本地账上的数据", "合同" in fx.get("客户", "") or "逾期" in fx.get("客户", ""), fx)
check("带一句话总结和来源", r.get("summary") == "要报价和交期" and r.get("provider") == "DeepSeek", r)
check("请求 DeepSeek 时要求返回 JSON", SEEN and SEEN[-1].get("response_format") == {"type": "json_object"}, SEEN[-1:])
n = len(SEEN)
v1 = ops.inquiry_facts_view(c, iid)
check("再打开直接用存下来的结果，不重复调用", v1["engine"] == "ai" and v1.get("cached") and len(SEEN) == n, v1)
skills.save_model({"endpoint": url, "model": "deepseek-v4-flash", "enabled": False})
check("关掉开关后收款识别也不再调用", not payment_ai.ai_status()["ready"])
r2 = ops.inquiry_facts_ai(_ldb, {"id": iid})
check("关掉后点「重新读」给出明确原因", not r2["ok"] and "未开启" in r2["message"], r2)
srv.shutdown()
c.close()
print("\n通过 %d 项，失败 %d 项" % (len(PASS), len(FAIL)))
sys.exit(1 if FAIL else 0)
