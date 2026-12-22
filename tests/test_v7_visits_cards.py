# -*- coding: utf-8 -*-
"""外贸工作台 Pro · 客户拜访记录 + 客户 360 / 销售管道卡片化后端接口测试"""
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

TMP = Path(tempfile.mkdtemp(prefix="crm_visits_test_"))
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

PORT = 8843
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
    "company_name": "SolarBuild GmbH",
    "country": "Germany",
    "contact_name": "Hans",
    "email": "hans@solarbuild.de",
    "stage": "lead",
}, alice_ck)
cid = dc.get("id")
check("Alice 建档客户 SolarBuild GmbH", st == 200 and dc.get("ok") and bool(cid), dc)

print("1. 客户拜访 CRUD + 自动联动时间线 / 阶段 / 待办")
st, dv1, _ = http_json("/api/visits/save", {
    "customer_id": cid,
    "visit_type": "exhibition",
    "visit_date": "2026-12-05",
    "location": "Munich Hall C2",
    "participants": "Alice, Hans",
    "outcome": "positive",
    "summary": "客户重点询问 75mm 岩棉复合板抗火认证与 FOB 天津交期",
    "next_plan": "发送 75mm 岩棉样品与报价单",
    "next_date": "2026-12-20",
    "create_todo": True,
}, alice_ck)
vid1 = dv1.get("id")
check("登记第 1 条展会拜访并生成 VST 编号",
      st == 200 and dv1.get("ok") and str(dv1.get("visit_no", "")).startswith("VST-"), dv1)

_, det, _ = http_json(f"/api/customers/{cid}", None, alice_ck)
item = det.get("item") or {}
check("客户详情自动附带 visits 且阶段从 lead 推进到 contacted",
      len(item.get("visits", [])) == 1 and item.get("stage") == "contacted", item)
check("同步生成客户回访待办且写入客户时间线",
      any("SolarBuild GmbH" in (t.get("title") or "") for t in item.get("todos", []))
      and any(tl.get("kind") == "visit" for tl in item.get("timeline", [])),
      (item.get("todos"), item.get("timeline")))

_, cust_visited, _ = http_json("/api/customers?visited=1", None, alice_ck)
check("客户列表支持 ?visited=1 筛选并统计 visit_count",
      any(x.get("id") == cid and (x.get("visit_count") or 0) == 1 for x in cust_visited.get("items", [])),
      cust_visited)

st, dv2, _ = http_json("/api/visits/save", {
    "customer_id": cid,
    "visit_type": "factory",
    "visit_date": "2026-12-05",
    "location": "南通工厂",
    "outcome": "sample",
    "summary": "验厂通过，客户现场确认安排寄送 2 块深灰色 B3 侧封样品",
    "next_plan": "安排 DHL 寄样",
    "next_date": "2026-12-10",
}, alice_ck)
_, det2, _ = http_json(f"/api/customers/{cid}", None, alice_ck)
check("结论为确认寄样时自动推进客户阶段至 sample",
      st == 200 and (det2.get("item") or {}).get("stage") == "sample", det2)

st, pipe_al, _ = http_json("/api/pipeline", None, alice_ck)
st_b, pipe_bob, _ = http_json("/api/pipeline", None, bob_ck)
found_card = any(
    c.get("id") == cid and (c.get("visit_count") or 0) == 2
    for s in pipe_al.get("stages", []) for c in s.get("items", [])
)
bob_sees_alice = any(
    c.get("id") == cid
    for s in pipe_bob.get("stages", []) for c in s.get("items", [])
)
check("销售管道包含拜访次数且严格遵循私海隔离", found_card and not bob_sees_alice, (found_card, bob_sees_alice))

print("2. 拜访隔离、软删恢复、BI 统计与 Excel 导出")
_, bob_v, _ = http_json("/api/visits/list", None, bob_ck)
st_forbid, _, _ = http_json("/api/visits/save", {"customer_id": cid, "summary": "越权写入"}, bob_ck)
check("多业务员隔离：Bob 看不到且不可写 Alice 客户的拜访",
      len(bob_v.get("items", [])) == 0 and st_forbid == 403, (bob_v, st_forbid))

st_del, _, _ = http_json("/api/visits/delete", {"id": vid1}, alice_ck)
_, v_after_del, _ = http_json("/api/visits/list", None, alice_ck)
st_res, _, _ = http_json("/api/visits/restore", {"id": vid1}, alice_ck)
_, v_after_res, _ = http_json("/api/visits/list", None, alice_ck)
check("拜访记录软删与撤销恢复正常",
      st_del == 200 and len(v_after_del.get("items", [])) == 1 and st_res == 200 and len(v_after_res.get("items", [])) == 2)

st_vx_bob, _, _ = http("/api/visits/export.xlsx", None, bob_ck)
st_vx_adm, raw_vx, _ = http("/api/visits/export.xlsx", None, admin_ck)
check("拜访台账 Excel 导出权限与 OOXML 结构正常",
      st_vx_bob == 403 and st_vx_adm == 200 and valid_xlsx(raw_vx), (st_vx_bob, st_vx_adm))

_, bi_adm, _ = http_json("/api/bi/overview?period=all", None, admin_ck)
check("老板 BI 总览纳入 visits_count 统计",
      (bi_adm.get("kpis") or {}).get("visits_count", 0) >= 2, bi_adm.get("kpis"))

print(f"\n结果：{len(PASS)} 通过，{len(FAIL)} 失败")
if FAIL:
    print("失败项:", FAIL)
sys.exit(1 if FAIL else 0)
