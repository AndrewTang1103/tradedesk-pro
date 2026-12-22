# -*- coding: utf-8 -*-
"""外贸工作台 Pro 商业化第二期（M2）综合测试：
1. 低毛利报价审批流（红线校验、自动挂起锁定导出、主管特批放行/驳回、权限拦截、审计日志）；
2. 客户寄样与快递单号台账（创建、DHL 追踪链接、状态流转、联动客户阶段=sample、多业务员隔离、软删恢复、Excel 导出）；
3. 老板 BI 业绩驾驶舱（6 大 KPI、6 阶段漏斗、6 月趋势、国家分布、业务员龙虎榜、隔离校验、Excel 报表导出）。
"""
import io
import json
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

TMP = Path(tempfile.mkdtemp(prefix="crm_m2_test_"))
import core  # noqa: E402

core.DB_PATH = TMP / "t.db"
core.DATA = TMP
core.CONFIG_PATH = TMP / "config.json"

import accounts  # noqa: E402
import commercial  # noqa: E402
import crm_m2  # noqa: E402
import sea  # noqa: E402
import app  # noqa: E402

PASS, FAIL = [], []


def check(name, ok, extra=None):
    (PASS if ok else FAIL).append(name)
    print(("  [OK]   " if ok else "  [FAIL] ") + name + ("" if ok else "  -> " + repr(extra)))


core.init_db()
with core.DB_LOCK, core.connect() as _c:
    accounts.ensure(_c)
    sea.ensure(_c)
    crm_m2.ensure(_c)
accounts.reset_cache()

cfg = core.load_config()
cfg.setdefault("auth", {})["require_local_login"] = True
core.save_config(cfg)

PORT = 8841
sys.argv = ["app.py", str(PORT)]
threading.Thread(target=lambda: app.main(open_browser=False), daemon=True).start()
time.sleep(1.8)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def http(path, body=None, cookie=""):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=data)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    if cookie:
        req.add_header("Cookie", cookie)
    try:
        r = urllib.request.build_opener(NoRedirect).open(req, timeout=12)
        return r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


def http_json(path, body=None, cookie=""):
    st, raw, hdr = http(path, body, cookie)
    txt = raw.decode("utf-8", "replace")
    try:
        return st, json.loads(txt), hdr
    except Exception:
        return st, {"raw": txt}, hdr


def cookie_from(hdr):
    for h in (hdr.get_all("Set-Cookie") or []):
        if h.startswith("td_sess="):
            return h.split(";")[0]
    return ""


def valid_ooxml(raw: bytes, inner_name: str) -> bool:
    if not raw or not raw.startswith(b"PK"):
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            return inner_name in zf.namelist()
    except Exception:
        return False


print("0. 初始化管理员与业务员账号")
st, d, hdr = http_json("/api/auth/bootstrap", {
    "app_name": "测试外贸系统",
    "company_cn": "测试建材贸易有限公司",
    "name": "王总",
    "username": "boss",
    "password": "BossPass2026",
    "require_local_login": True,
})
admin_ck = cookie_from(hdr)
check("初始化企业管理员成功", st == 200 and d.get("ok") and bool(admin_ck), (st, d))

_, ov, _ = http_json("/api/commercial/overview", None, admin_ck)
ent_key = commercial.issue_license(ov["machine_code"], edition="enterprise", seats=10, days=365, customer="测试建材")
http_json("/api/commercial/license/activate", {"key": ent_key}, admin_ck)

http_json("/api/accounts/user/save", {"username": "alice", "name": "Alice", "role": "sales", "password": "AlicePass123"}, admin_ck)
http_json("/api/accounts/user/save", {"username": "bob", "name": "Bob", "role": "sales", "password": "BobPass123"}, admin_ck)
_, _, ah = http_json("/api/auth/login", {"username": "alice", "password": "AlicePass123"})
_, _, bh = http_json("/api/auth/login", {"username": "bob", "password": "BobPass123"})
alice_ck, bob_ck = cookie_from(ah), cookie_from(bh)
check("两位业务员登录会话建立", bool(alice_ck and bob_ck), (alice_ck, bob_ck))

# 为 Alice 建档一个海外客户
st, dc, _ = http_json("/api/customer/add", {
    "company_name": "Global Steel LLC",
    "country": "UAE",
    "contact_name": "Omar",
    "email": "omar@globalsteel.ae",
    "stage": "lead",
}, alice_ck)
cust_id = dc.get("id")
check("Alice 新建客户建档成功", st == 200 and dc.get("ok") and bool(cust_id), dc)


print("1. 低毛利报价审批流（红线拦截 -> 导出锁定 -> 主管审批 -> 解锁导出）")
quote_items = [{
    "profile_code": "M950-RW",
    "profile_name": "M950 岩棉屋面板",
    "qty_sqm": 1000,
    "unit_cost_cny": 100.0,
    "unit_price_fx": 14.8,
    "subtotal_fx": 14800.0,
    "subtotal_cny": 105080.0,
}]
st, dq, _ = http_json("/api/quote/save", {
    "title": "UAE 岩棉夹芯板特价单",
    "customer_id": cust_id,
    "customer_name": "Global Steel LLC",
    "incoterm": "FOB",
    "port": "Tianjin",
    "currency": "USD",
    "fx_rate": 7.1,
    "target_margin": 0.05,
    "items": quote_items,
}, alice_ck)
qid = dq.get("id")
check("Alice 保存低毛利报价单自动进入待审批(pending)",
      st == 200 and dq.get("ok") and dq.get("approval_status") == "pending" and (dq.get("actual_margin") or 0) < 10.0, dq)

docx_payload = {
    "quotation": {
        "id": qid,
        "quote_no": dq.get("quote_no"),
        "title": "UAE 岩棉夹芯板特价单",
        "customer_name": "Global Steel LLC",
        "incoterm": "FOB",
        "port": "Tianjin",
        "currency": "USD",
        "fx_rate": 7.1,
        "total_fx": 14800.0,
        "total_cny": 105080.0,
        "items": quote_items,
    },
    "contract": {"contract_no": "SC-TEST-01"},
}
st_xls, _, _ = http(f"/api/quote/export.xlsx?id={qid}", None, alice_ck)
st_doc, _, _ = http("/api/quote/export/contract.docx", docx_payload, alice_ck)
check("待审批报价单禁止业务员导出 Excel（403）", st_xls == 403, st_xls)
check("待审批报价单禁止业务员导出 Word 合同（403）", st_doc == 403, st_doc)

st_forbid, _, _ = http_json("/api/approvals/decide", {"quotation_id": qid, "decision": "approved"}, alice_ck)
check("业务员无权自行审批或调整红线（403）", st_forbid == 403, st_forbid)

st, ap_list, _ = http_json("/api/approvals/list?status=pending", None, admin_ck)
check("主管端待审批列表可见该报价单",
      st == 200 and any(x.get("id") == qid for x in ap_list.get("items", [])), ap_list)

st, dec_ok, _ = http_json("/api/approvals/decide", {
    "quotation_id": qid,
    "decision": "approved",
    "note": "战略大客户首单特批放行",
}, admin_ck)
check("主管审批放行成功", st == 200 and dec_ok.get("ok") and dec_ok.get("approval_status") == "approved", dec_ok)

st_xls2, raw_xls, _ = http(f"/api/quote/export.xlsx?id={qid}", None, alice_ck)
st_doc2, raw_doc, _ = http("/api/quote/export/contract.docx", docx_payload, alice_ck)
check("审批放行后业务员可正常导出 Excel 报价表", st_xls2 == 200 and valid_ooxml(raw_xls, "xl/workbook.xml"), st_xls2)
check("审批放行后业务员可正常导出 Word 合同", st_doc2 == 200 and valid_ooxml(raw_doc, "word/document.xml"), st_doc2)

http_json("/api/approvals/decide", {"quotation_id": qid, "decision": "rejected", "note": "价格过低驳回重报"}, admin_ck)
st_xls3, _, _ = http(f"/api/quote/export.xlsx?id={qid}", None, alice_ck)
check("主管驳回后重新锁定报价单导出（403）", st_xls3 == 403, st_xls3)
# 恢复为批准以便后续 BI 统计检验
http_json("/api/approvals/decide", {"quotation_id": qid, "decision": "approved", "note": "复核放行"}, admin_ck)

st, cfg_res, _ = http_json("/api/approvals/config", {"approval_enabled": True, "min_margin_pct": 8.5}, admin_ck)
check("主管可动态调整全公司最低毛利红线", st == 200 and cfg_res.get("ok") and abs((cfg_res.get("plugins") or {}).get("min_margin_pct", 0) - 8.5) < 0.01, cfg_res)


print("2. 客户寄样与快递单号台账 + 客户阶段联动")
st, ds, _ = http_json("/api/samples/save", {
    "customer_id": cust_id,
    "customer_name": "Global Steel LLC",
    "contact_person": "Omar",
    "country": "UAE",
    "product_desc": "PU 侧封 75mm 岩棉板样品段",
    "qty_desc": "2 片 / 纸箱",
    "carrier": "DHL",
    "tracking_no": "DHL-88261099",
    "sample_fee_usd": 120,
    "courier_fee_cny": 480,
    "fee_payer": "我方承担",
    "status": "shipped",
}, alice_ck)
sid = ds.get("id")
check("新建寄样记录并生成 SMP 编号",
      st == 200 and ds.get("ok") and str(ds.get("sample_no", "")).startswith("SMP-"), ds)

st, cust_detail, _ = http_json(f"/api/customers/{cust_id}", None, alice_ck)
cust_stage = cust_detail.get("stage") or (cust_detail.get("customer") or cust_detail.get("item") or {}).get("stage")
check("寄样发出后自动推进客户阶段至 sample（寄样验证中）", cust_stage == "sample", cust_detail)

st, st_upd, _ = http_json("/api/samples/status", {"id": sid, "status": "feedback_ok", "feedback": "客户满意涂层光泽与芯材密度"}, alice_ck)
check("推进寄样状态为客户认可成功", st == 200 and st_upd.get("ok") and "客户认可" in st_upd.get("message", ""), st_upd)

st, alice_smp, _ = http_json("/api/samples/list", None, alice_ck)
st, bob_smp, _ = http_json("/api/samples/list", None, bob_ck)
has_track_url = any("DHL-88261099" in (x.get("track_url") or "") for x in alice_smp.get("items", []))
check("DHL 追踪直链生成且包含单号", has_track_url, alice_smp)
check("多业务员隔离：Bob 无法查看 Alice 的寄样台账", len(bob_smp.get("items", [])) == 0, bob_smp)

st_smp_del, _, _ = http_json("/api/samples/delete", {"id": sid}, alice_ck)
_, smp_after_del, _ = http_json("/api/samples/list", None, alice_ck)
st_smp_res, _, _ = http_json("/api/samples/restore", {"id": sid}, alice_ck)
_, smp_after_res, _ = http_json("/api/samples/list", None, alice_ck)
check("寄样软删与撤销恢复正常",
      st_smp_del == 200 and len(smp_after_del.get("items", [])) == 0 and st_smp_res == 200 and len(smp_after_res.get("items", [])) == 1)

st_sx_bob, _, _ = http("/api/samples/export.xlsx", None, bob_ck)
st_sx_adm, raw_sx, _ = http("/api/samples/export.xlsx", None, admin_ck)
check("寄样台账 Excel 导出权限与文件结构正常",
      st_sx_bob == 403 and st_sx_adm == 200 and valid_ooxml(raw_sx, "xl/workbook.xml"), (st_sx_bob, st_sx_adm))


print("3. 老板 BI 业绩驾驶舱")
st, bi_adm, _ = http_json("/api/bi/overview?period=all", None, admin_ck)
st_m, bi_m, _ = http_json("/api/bi/overview?period=month", None, admin_ck)
st_b, bi_bob, _ = http_json("/api/bi/overview?period=all", None, bob_ck)
k = bi_adm.get("kpis") or {}
check("管理员 BI 总览包含报价/寄样 KPI 与 6 阶段漏斗/6 月趋势",
      st == 200 and st_m == 200 and bi_adm.get("scoped") is False
      and k.get("quotes_count", 0) >= 1 and k.get("samples_count", 0) >= 1
      and len(bi_adm.get("funnel", [])) == 6 and len(bi_adm.get("monthly_trend", [])) == 6
      and any(c.get("country") == "UAE" for c in bi_adm.get("countries", [])),
      bi_adm)
check("业务员视图自动降级为个人隔离口径（Bob quotes=0）",
      st_b == 200 and bi_bob.get("scoped") is True and (bi_bob.get("kpis") or {}).get("quotes_count") == 0, bi_bob)

st_bx_al, _, _ = http("/api/bi/export.xlsx?period=all", None, alice_ck)
st_bx_ad, raw_bx, _ = http("/api/bi/export.xlsx?period=all", None, admin_ck)
check("老板 BI Excel 经营报表导出权限与文件结构正常",
      st_bx_al == 403 and st_bx_ad == 200 and valid_ooxml(raw_bx, "xl/workbook.xml"), (st_bx_al, st_bx_ad))

print(f"\n结果：{len(PASS)} 通过，{len(FAIL)} 失败")
if FAIL:
    print("失败项:", FAIL)
sys.exit(1 if FAIL else 0)
