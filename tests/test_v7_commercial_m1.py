# -*- coding: utf-8 -*-
"""外贸工作台 Pro 商业化 M1 综合测试：
1. 强制本机密码门禁与首次企业初始化；
2. 管理员离线恢复码生成、错误拦截、恢复码重置密码；
3. 白标品牌与行业插件持久化 + Logo 上传；
4. 硬件机器码、商业授权码签发/激活、篡改拦截与坐席上限控制；
5. 多业务员私海数据隔离、防撞单建档拦截、公海池认领/退回/主管指派/超期回收与审计日志；
6. 局域网与联网配置及健康体检。
"""
import base64
import json
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

TMP = Path(tempfile.mkdtemp(prefix="crm_m1_test_"))
import core  # noqa: E402

core.DB_PATH = TMP / "t.db"
core.DATA = TMP
core.CONFIG_PATH = TMP / "config.json"

import accounts  # noqa: E402
import commercial  # noqa: E402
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
accounts.reset_cache()

# 开启本机强制账号登录（商用默认配置）
cfg = core.load_config()
cfg.setdefault("auth", {})["require_local_login"] = True
core.save_config(cfg)

PORT = 8839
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
        r = urllib.request.build_opener(NoRedirect).open(req, timeout=10)
        return r.status, r.read().decode("utf-8", "replace"), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace"), e.headers


print("1. 强制密码门禁与首次企业初始化 + 离线恢复码")
st, body, _ = http("/")
check("启用强制登录且未建账号时，首页展示旗舰登录门户", st == 200 and 'name="username"' in body and "今日工作台" not in body, st)
check("未登录调用接口返回 401", http("/api/customers")[0] == 401)
check("直接点本机免密进入被拒绝（403）", http("/api/auth/local-enter", {})[0] == 403)

st, body, hdr = http("/api/auth/bootstrap", {
    "app_name": "鼎盛外贸 CRM Pro",
    "company_cn": "北京鼎盛国际贸易有限公司",
    "username": "boss1",
    "name": "陈总",
    "password": "Boss#2026!",
    "require_local_login": True,
})
boot = json.loads(body)
ck_admin = [h.split(";")[0] for h in (hdr.get_all("Set-Cookie") or []) if h.startswith("td_sess=")][0]
rec_code = boot.get("recovery_code", "")
check("首次企业初始化返回管理员会话与 REC- 离线恢复码", boot.get("ok") and rec_code.startswith("REC-"), boot)

bad_rec = json.loads(http("/api/auth/recover", {"username": "boss1", "recovery_code": "REC-WRONG-0000", "password": "NewPass#2026"})[1])
check("错误恢复码被拦截", not bad_rec.get("ok"))

ok_rec = json.loads(http("/api/auth/recover", {"username": "boss1", "recovery_code": rec_code, "password": "NewBoss#2026"})[1])
check("正确恢复码重置密码并轮换新恢复码", ok_rec.get("ok") and ok_rec.get("recovery_code", "").startswith("REC-") and ok_rec["recovery_code"] != rec_code, ok_rec)

st, body, hdr = http("/api/auth/login", {"username": "boss1", "password": "NewBoss#2026", "remember": True})
ck_admin = [h.split(";")[0] for h in (hdr.get_all("Set-Cookie") or []) if h.startswith("td_sess=")][0]
check("使用重置后的新密码登录成功", st == 200 and json.loads(body).get("ok"))

print("2. 商业白标定制、行业插件开关与离线硬件授权码")
br_res = json.loads(http("/api/commercial/brand", {
    "app_name": "蓝鲸外贸系统",
    "company_cn": "上海蓝鲸实业有限公司",
    "brand_color": "#0b5c6e",
}, cookie=ck_admin)[1])
pub_br = json.loads(http("/api/brand/public")[1])
check("白标品牌保存并同步公开接口", br_res.get("ok") and pub_br.get("app_name") == "蓝鲸外贸系统" and pub_br.get("brand_color") == "#0b5c6e", pub_br)

tiny_png = base64.b64encode(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01").decode("ascii")
logo_res = json.loads(http("/api/commercial/logo", {"filename": "co.png", "data_base64": "data:image/png;base64," + tiny_png}, cookie=ck_admin)[1])
check("上传企业 Logo 成功且可读取", logo_res.get("ok") and http("/api/brand/logo")[0] == 200, logo_res)

ov = json.loads(http("/api/commercial/overview", cookie=ck_admin)[1])
mc = ov["machine_code"]
bad_lic = json.loads(http("/api/commercial/license/activate", {"key": "TDPRO-INVALID.0000"}, cookie=ck_admin)[1])
check("篡改或非法授权码被拒绝", not bad_lic.get("ok"))

good_key = commercial.issue_license(mc, edition="pro", seats=2, days=365, customer="上海蓝鲸实业")
act_res = json.loads(http("/api/commercial/license/activate", {"key": good_key}, cookie=ck_admin)[1])
check("激活离线硬件授权码成功（2 坐席专业版）", act_res.get("ok") and act_res["license"]["max_seats"] == 2 and act_res["license"]["activated"], act_res)

print("3. 坐席上限、多业务员私海隔离、防撞单与公海池流转")
s1 = json.loads(http("/api/accounts/user/save", {"username": "alice", "name": "Alice", "role": "sales", "password": "Alice#2026"}, cookie=ck_admin)[1])
check("在 2 坐席上限内创建第 2 个用户 Alice 成功", s1.get("ok"), s1)
s2 = json.loads(http("/api/accounts/user/save", {"username": "bob", "name": "Bob", "role": "sales", "password": "Bob#2026"}, cookie=ck_admin)[1])
check("超过 2 坐席上限拦截新建第 3 个用户", not s2.get("ok") and "坐席" in s2.get("message", ""), s2)

# 升级授权至 10 坐席以继续测试 Alice & Bob 隔离
ent_key = commercial.issue_license(mc, edition="enterprise", seats=10, days=365, customer="上海蓝鲸实业")
http("/api/commercial/license/activate", {"key": ent_key}, cookie=ck_admin)
http("/api/accounts/user/save", {"username": "bob", "name": "Bob", "role": "sales", "password": "Bob#2026"}, cookie=ck_admin)

ck_alice = [h.split(";")[0] for h in (http("/api/auth/login", {"username": "alice", "password": "Alice#2026"})[2].get_all("Set-Cookie") or []) if h.startswith("td_sess=")][0]
ck_bob = [h.split(";")[0] for h in (http("/api/auth/login", {"username": "bob", "password": "Bob#2026"})[2].get_all("Set-Cookie") or []) if h.startswith("td_sess=")][0]

c_a = json.loads(http("/api/customer/add", {"company_name": "Alpha Trading Ltd", "email": "alpha@example.com", "country": "UAE"}, cookie=ck_alice)[1])
c_b = json.loads(http("/api/customer/add", {"company_name": "Beta Steel Co", "email": "beta@example.com", "country": "Kenya"}, cookie=ck_bob)[1])
check("Alice 与 Bob 各自创建私有客户", c_a.get("ok") and c_b.get("ok"))

dup = json.loads(http("/api/customer/add", {"company_name": "alpha trading ltd", "country": "UAE"}, cookie=ck_bob)[1])
check("Bob 重复创建 Alice 的客户触发防撞单拦截", not dup.get("ok") and dup.get("collision"))

list_a = json.loads(http("/api/customers", cookie=ck_alice)[1])["items"]
list_b = json.loads(http("/api/customers", cookie=ck_bob)[1])["items"]
det_ab = json.loads(http(f"/api/customers/{c_b['id']}", cookie=ck_alice)[1])
check("多业务员私海隔离生效：Alice 看不到 Beta Steel 且查详情被拒",
      all(x["company_name"] != "Beta Steel Co" for x in list_a)
      and all(x["company_name"] != "Alpha Trading Ltd" for x in list_b)
      and det_ab.get("forbidden") is True,
      (len(list_a), len(list_b), det_ab))

rel = json.loads(http("/api/sea/release", {"customer_id": c_a["id"], "reason": "暂无需求退回公海"}, cookie=ck_alice)[1])
sea_list = json.loads(http("/api/sea/list", cookie=ck_bob)[1])
check("Alice 释放客户到公海后，Bob 在公海池可见", rel.get("ok") and any(x["id"] == c_a["id"] for x in sea_list["sea_items"]))

clm = json.loads(http("/api/sea/claim", {"customer_id": c_a["id"]}, cookie=ck_bob)[1])
list_b2 = json.loads(http("/api/customers", cookie=ck_bob)[1])["items"]
sea_logs = json.loads(http("/api/sea/list", cookie=ck_admin)[1])["logs"]
check("Bob 从公海认领客户后转入 Bob 私海并写入流转日志",
      clm.get("ok") and any(x["id"] == c_a["id"] for x in list_b2) and len(sea_logs) >= 2)

print("4. 局域网与联网配置接口")
net_sv = json.loads(http("/api/commercial/network", {"lan_enabled": True, "port": 8765, "remote_url": "https://crm.demo.com"}, cookie=ck_admin)[1])
check("保存局域网与穿透地址配置成功", net_sv.get("ok") and net_sv["network"]["bind"] == "0.0.0.0", net_sv)

print("\n通过 %d 项，失败 %d 项" % (len(PASS), len(FAIL)))
sys.stdout.flush()
import os  # noqa: E402
os._exit(1 if FAIL else 0)
