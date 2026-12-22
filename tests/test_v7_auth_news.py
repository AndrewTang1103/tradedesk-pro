# -*- coding: utf-8 -*-
"""外贸工作台 v7.0：可扩展注册表、登录门户与会话流程、行业新闻模块 HTTP 测试。"""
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

TMP = Path(tempfile.mkdtemp(prefix="crm_v7_auth_test_"))
import core  # noqa: E402

core.DB_PATH = TMP / "t.db"
core.DATA = TMP
core.CONFIG_PATH = TMP / "config.json"

import app  # noqa: E402
import accounts  # noqa: E402
import framework  # noqa: E402

PASS, FAIL = [], []


def check(name, ok, extra=None):
    (PASS if ok else FAIL).append(name)
    print(("  [OK]   " if ok else "  [FAIL] ") + name + ("" if ok else "  -> " + repr(extra)))


core.init_db()
framework.register_builtins()
accounts.reset_cache()

PORT = 8827
sys.argv = ["app.py", str(PORT)]
threading.Thread(target=lambda: app.main(open_browser=False), daemon=True).start()
time.sleep(1.8)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def http(path, body=None, cookie="", form=None):
    data = json.dumps(body).encode() if body is not None else (form.encode() if form else None)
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


print("1. 可扩展模块清单与首页实时资讯 API")
st, body, _ = http("/api/framework/modules")
mods = json.loads(body)
ids = [m["id"] for m in mods.get("modules", [])]
check("模块注册表包含 news / quotation / packing", all(x in ids for x in ("news", "quotation", "packing")), mods)

st, body, _ = http("/api/news/feed")
news = json.loads(body)
check("行业新闻中心开箱返回行业情报与跑马灯", st == 200 and news["ok"] and len(news["items"]) >= 6 and len(news["ticker"]) >= 6, len(news.get("items", [])))

nid = news["items"][0]["id"]
st, body, _ = http("/api/news/bookmark", {"id": nid, "bookmarked": True})
check("新闻收藏成功", json.loads(body)["bookmarked"] is True)
st, body, _ = http("/api/news/source/save", {"name": "自定义贸易RSS", "category": "macro", "url": "https://example.com/rss.xml"})
check("添加自定义 RSS 源成功", json.loads(body)["ok"] is True)

print("2. 独立登录页面、初始化、退出、记住我与本机策略")
st, body, _ = http("/login")
check("GET /login 返回新版账号登录页面且不含今日工作台文案", st == 200 and 'name="username"' in body and 'name="remember"' in body and "今日工作台" not in body)

st, body, hdr = http("/api/auth/bootstrap", {"username": "admin7", "name": "主管", "password": "Trade2026!"})
boot = json.loads(body)
ck_admin = (hdr.get("Set-Cookie") or "").split(";")[0]
check("本机首次初始化管理员并签发会话 Cookie", st == 200 and boot["ok"] and ck_admin.startswith("td_sess="), (st, boot))

st, body, hdr = http("/api/accounts/logout", {}, cookie=ck_admin)
cookies_out = hdr.get_all("Set-Cookie") or []
ck_logged_out = "; ".join(x.split(";")[0] for x in cookies_out if "td_logged_out=1" in x)
check("退出登录后设置 td_logged_out=1，再访问本机 / 停留在登录页", "td_logged_out=1" in ck_logged_out)

st, body, _ = http("/", cookie=ck_logged_out)
check("退出态访问本机首页展示登录页而非绕回系统", st == 200 and 'name="username"' in body and "今日工作台" not in body)

st, body, hdr = http("/api/auth/login", {"username": "admin7", "password": "Trade2026!", "remember": True})
login_res = json.loads(body)
check("JSON 登录接口验证通过并下发新 Cookie", st == 200 and login_res["ok"] and any("td_sess=" in h for h in (hdr.get_all("Set-Cookie") or [])), login_res)

st, body, _ = http("/api/auth/local-policy", {"require_local_login": True})
check("开启本机强制账号登录成功", st == 200 and json.loads(body)["require_local_login"] is True)
st, body, _ = http("/")
check("开启本机强制登录后未带 Cookie 访问 / 展示登录页", st == 200 and 'name="username"' in body and "今日工作台" not in body)

# 还原关闭本机强制登录以免影响后续工具
ck2 = [h.split(";")[0] for h in (hdr.get_all("Set-Cookie") or []) if h.startswith("td_sess=")][0]
st, body, _ = http("/api/auth/local-policy", {"require_local_login": False}, cookie=ck2)
check("关闭本机强制登录成功", st == 200 and json.loads(body)["require_local_login"] is False)

print("\n通过 %d 项，失败 %d 项" % (len(PASS), len(FAIL)))
sys.stdout.flush()
import os
os._exit(1 if FAIL else 0)
