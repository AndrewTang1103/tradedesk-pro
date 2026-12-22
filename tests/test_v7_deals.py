# -*- coding: utf-8 -*-
"""外贸工作台 Pro · 商机管道（Deals / 一客多单 / 金额预测 / 赢单转合同）接口与权限测试"""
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

TMP = Path(tempfile.mkdtemp(prefix="crm_deals_test_"))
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

PORT = 8845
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


def valid_xlsx(raw: bytes) -> bool:
    if not raw or not raw.startswith(b"PK"):
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            return "xl/workbook.xml" in zf.namelist()
    except Exception:
        return False


print("0. 初始化企业与双业务员")
st, d, hdr = http_json("/api/auth/bootstrap", {
    "app_name": "测试外贸系统",
    "company_cn": "测试建材公司",
    "name": "陈总",
    "username": "boss",
    "password": "BossPass2026",
    "require_local_login": True,
})
admin_ck = cookie_from(hdr)
_, ov, _ = http_json("/api/commercial/overview", None, admin_ck)
ent_key = commercial.issue_license(ov["machine_code"], edition="enterprise", seats=10, days=365, customer="测试")
http_json("/api/commercial/license/activate", {"key": ent_key}, admin_ck)
http_json("/api/accounts/user/save", {"username": "alice", "name": "Alice", "role": "sales", "password": "AlicePass123"}, admin_ck)
http_json("/api/accounts/user/save", {"username": "bob", "name": "Bob", "role": "sales", "password": "BobPass123"}, admin_ck)
alice_ck = cookie_from(http_json("/api/auth/login", {"username": "alice", "password": "AlicePass123"})[2])
bob_ck = cookie_from(http_json("/api/auth/login", {"username": "bob", "password": "BobPass123"})[2])
check("双业务员登录建立", bool(admin_ck and alice_ck and bob_ck))

st, dc, _ = http_json("/api/customer/add", {
    "company_name": "NordicPanel AB",
    "country": "Sweden",
    "contact_name": "Erik",
    "email": "erik@nordicpanel.se",
    "stage": "quoted",
}, alice_ck)
cid = dc.get("id")
check("Alice 建档客户 NordicPanel AB", st == 200 and dc.get("ok") and bool(cid), dc)

print("1. 一客多单并发商机 + 加权预测")
st, dl1, _ = http_json("/api/deals/save", {
    "title": "NordicPanel 一期冷库 100mm PU板",
    "customer_id": cid,
    "stage": "quoted",
    "amount": 100000,
    "currency": "USD",
    "probability": 50,
    "expected_close": "2026-12-20",
    "product_summary": "100mm PIR/PU 3200 sqm",
    "next_step": "跟进终版报价反馈",
}, alice_ck)
st2, dl2, _ = http_json("/api/deals/save", {
    "title": "NordicPanel 二期厂房 75mm 岩棉板",
    "customer_id": cid,
    "stage": "sample",
    "amount": 142000,
    "currency": "CNY",
    "probability": 70,
    "expected_close": "2026-12-28",
    "product_summary": "75mm Rockwool 1500 sqm",
    "next_step": "确认样块快递签收",
}, alice_ck)
did1, did2 = dl1.get("id"), dl2.get("id")
check("同一客户建立 2 笔独立商机",
      st == 200 and st2 == 200 and dl1.get("ok") and dl2.get("ok") and did1 != did2
      and dl1.get("deal_no", "").startswith("DL-") and dl2.get("deal_no", "").startswith("DL-"),
      (dl1, dl2))

st, lst_al, _ = http_json("/api/deals/list", None, alice_ck)
k = lst_al.get("kpis") or {}
check("多币种折算 USD 与加权预测正确",
      st == 200 and k.get("open_count") == 2
      and abs(k.get("open_amount_usd", 0) - 120000.0) < 1.0
      and abs(k.get("weighted_usd", 0) - 64000.0) < 1.0,
      k)

print("2. 阶段推进 + 客户 360 联动 + 私海权限隔离")
st, mv, _ = http_json("/api/deals/stage", {"id": did1, "stage": "contract"}, alice_ck)
check("阶段推进自动更新赢率到 85%", st == 200 and mv.get("ok") and mv.get("probability") == 85, mv)

st, det, _ = http_json(f"/api/customers/{cid}", None, alice_ck)
check("客户 360 接口返回名下全部商机与时间线动态",
      st == 200 and len((det.get("item") or {}).get("deals") or []) == 2
      and any(t.get("kind") == "deal" for t in ((det.get("item") or {}).get("timeline") or [])),
      det.get("item", {}).get("deals"))

st_b, lst_bob, _ = http_json("/api/deals/list", None, bob_ck)
st_bmv, bob_mv, _ = http_json("/api/deals/stage", {"id": did1, "stage": "lost"}, bob_ck)
st_bsv, bob_sv, _ = http_json("/api/deals/save", {"title": "越权新建", "customer_id": cid}, bob_ck)
check("私海隔离：Bob 看不到且无法操作 Alice 商机",
      st_b == 200 and len(lst_bob.get("items") or []) == 0 and st_bmv == 403 and st_bsv == 403,
      (lst_bob.get("items"), st_bmv, st_bsv))

print("3. 赢单一键转合同 + BI 联动 + Excel 导出权限 + 软删恢复")
st, conv1, _ = http_json("/api/deals/to_contract", {"id": did1}, alice_ck)
st_re, conv2, _ = http_json("/api/deals/to_contract", {"id": did1}, alice_ck)
check("赢单转合同创建真实合同并幂等防重复",
      st == 200 and conv1.get("ok") and bool(conv1.get("contract_id"))
      and st_re == 200 and conv2.get("already") is True and conv2.get("contract_id") == conv1.get("contract_id"),
      (conv1, conv2))

_, det_after, _ = http_json(f"/api/customers/{cid}", None, alice_ck)
check("转合同后客户状态同步推进至 won 且商机绑定 contract_id",
      (det_after.get("item") or {}).get("stage") == "won"
      and any(x["id"] == did1 and x["contract_id"] == conv1["contract_id"] and x["stage"] == "won" for x in (det_after["item"]["deals"])),
      det_after["item"]["deals"])

st, bi, _ = http_json("/api/bi/overview?period=all", None, admin_ck)
check("Boss BI 漏斗已自动切换为基于真实商机统计",
      st == 200 and bi.get("ok") and abs((bi.get("kpis") or {}).get("weighted_pipeline_usd", 0) - 14000.0) < 1.0,
      bi.get("kpis"))

st_ax, raw_ax, _ = http("/api/deals/export.xlsx", None, admin_ck)
st_sx, _, _ = http("/api/deals/export.xlsx", None, alice_ck)
check("管理员可导出商机 Excel，普通业务员返回 403",
      st_ax == 200 and valid_xlsx(raw_ax) and st_sx == 403, (st_ax, st_sx))

st_dl, ddel, _ = http_json("/api/deals/delete", {"id": did2}, alice_ck)
_, lst_after_del, _ = http_json("/api/deals/list", None, alice_ck)
st_rs, dres, _ = http_json("/api/deals/restore", {"id": did2}, alice_ck)
_, lst_after_res, _ = http_json("/api/deals/list", None, alice_ck)
check("商机软删除与撤销恢复闭环生效",
      st_dl == 200 and ddel.get("ok") and len(lst_after_del["items"]) == 1
      and st_rs == 200 and dres.get("ok") and len(lst_after_res["items"]) == 2,
      (ddel, dres))

print("\n通过 %d 项，失败 %d 项" % (len(PASS), len(FAIL)))
sys.exit(1 if FAIL else 0)
