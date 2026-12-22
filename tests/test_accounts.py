# -*- coding: utf-8 -*-
"""账号、角色、技能中心。运行：python tests/test_accounts.py
包含一段真实的 HTTP 测试：以局域网方式启动服务，分别从本机地址和局域网地址访问。"""
import http.server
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

import core

TMP = Path(tempfile.mkdtemp(prefix="crm_acc_test_"))
core.DB_PATH = TMP / "t.db"
core.DATA = TMP
core.CONFIG_PATH = TMP / "config.json"

import accounts as acc  # noqa: E402
import demo_data  # noqa: E402
import skills  # noqa: E402

PASS, FAIL = [], []


def check(name, ok, extra=None):
    (PASS if ok else FAIL).append(name)
    print(("  [OK]   " if ok else "  [FAIL] ") + name + ("" if ok else "  -> " + repr(extra)))


core.init_db()
c = core.connect()
demo_data.load(c)
c.commit()

print("账号")
check("没建账号时不启用", acc.enabled(c) is False)
check("密码太短被拒绝", not acc.save_user(c, {"username": "boss", "password": "abc123"})["ok"])
check("纯数字密码被拒绝", not acc.save_user(c, {"username": "boss", "password": "12345678"})["ok"])
r = acc.save_user(c, {"username": "boss", "name": "老板", "role": "sales", "password": "Trade2026!"})
check("第一个账号强制为管理员并启用", r["ok"] and r["first"] and acc.enabled(c)
      and c.execute("SELECT role FROM users WHERE username='boss'").fetchone()[0] == "admin", r)
check("密码不以明文保存", "Trade2026!" not in json.dumps([dict(x) for x in c.execute("SELECT * FROM users")]))
check("用户名重复被拒绝（不分大小写）", not acc.save_user(c, {"username": "BOSS", "password": "Trade2026!"})["ok"])
sid = acc.save_user(c, {"username": "xiaoli", "name": "小李", "role": "sales", "password": "Sales#2026"})["id"]
mid = acc.save_user(c, {"username": "wang", "role": "manager", "password": "Manager#2026"})["id"]
check("不能把唯一的管理员降级", not acc.save_user(c, {"id": 1, "role": "sales"})["ok"])
check("不能停用唯一的管理员", not acc.save_user(c, {"id": 1, "role": "admin", "active": False})["ok"])

print("登录")
check("密码错误登录失败", not acc.login(c, "xiaoli", "wrong")["ok"])
check("不存在的用户与密码错误提示相同", acc.login(c, "nobody", "x")["message"] == acc.login(c, "xiaoli", "wrong")["message"])
r = acc.login(c, "XiaoLi", "Sales#2026")
tok = r.get("token", "")
check("登录成功（用户名不分大小写）", r["ok"] and len(tok) > 30, r)
check("会话令牌不以明文保存", not c.execute("SELECT 1 FROM user_sessions WHERE token_hash=?", (tok,)).fetchone())
check("令牌能换回用户", (acc.user_for_token(c, tok) or {}).get("username") == "xiaoli")
check("乱写的令牌无效", acc.user_for_token(c, "abc") is None and acc.user_for_token(c, "") is None)
for _ in range(acc.MAX_FAILS):
    acc.login(c, "wang", "bad")
check("连续输错 5 次后锁定，正确密码也进不去", not acc.login(c, "wang", "Manager#2026")["ok"])
acc.set_password(c, {"id": mid, "password": "Manager#2027"})
check("管理员重置密码后解锁", acc.login(c, "wang", "Manager#2027")["ok"])
acc.save_user(c, {"id": sid, "role": "sales", "active": False})
check("停用后原会话立即失效、也不能再登录", acc.user_for_token(c, tok) is None and not acc.login(c, "xiaoli", "Sales#2026")["ok"])
acc.save_user(c, {"id": sid, "role": "sales", "active": True})
u = acc.login(c, "xiaoli", "Sales#2026")["user"]
check("改自己的密码要验证原密码", not acc.change_my_password(c, u, {"old": "x", "password": "New#20261"})["ok"]
      and acc.change_my_password(c, u, {"old": "Sales#2026", "password": "New#20261"})["ok"]
      and acc.login(c, "xiaoli", "New#20261")["ok"])

print("权限")
A = acc.allowed
check("业务员：日常操作可以", A("sales", "POST", "/api/customer/update") and A("sales", "POST", "/api/payments/receipt")
      and A("sales", "GET", "/api/customers") and A("sales", "POST", "/api/skills/run") and A("sales", "POST", "/api/ws/note/save"))
check("业务员：不能导出、合并、删合同、改分类", not A("sales", "GET", "/api/export/customers.xlsx") and not A("sales", "POST", "/api/customer/merge")
      and not A("sales", "POST", "/api/payments/delete") and not A("sales", "POST", "/api/ws/category/save"))
check("主管：可以导出、合并、管分类", A("manager", "GET", "/api/export/customers.xlsx") and A("manager", "POST", "/api/customer/merge")
      and A("manager", "POST", "/api/ws/field/delete"))
check("主管：不能改系统设置、备份、管账号、看设置", not A("manager", "POST", "/api/settings") and not A("manager", "POST", "/api/backup/run")
      and not A("manager", "POST", "/api/accounts/user/save") and not A("manager", "GET", "/api/settings") and not A("manager", "POST", "/api/skills/model"))
check("管理员：都可以", A("admin", "POST", "/api/settings") and A("admin", "POST", "/api/accounts/user/save") and A("admin", "POST", "/api/trash/empty"))
check("人人可用：查看自己、退出、改自己密码", all(A("sales", m, p) for m, p in (("GET", "/api/accounts/me"), ("POST", "/api/accounts/logout"), ("POST", "/api/accounts/my-password"))))
acc.audit_request(c, u, "10.0.0.8", "/api/customer/update", {"id": 3, "company_name": "Harbor"})
acc.audit_request(c, u, "10.0.0.8", "/api/todo/update", {"id": 1})
log = acc.audit_list(c)["items"]
check("要紧的操作有记录，琐碎的不记", log[0]["action"] == "修改客户" and "Harbor" in log[0]["detail"] and all(x["action"] != "/api/todo/update" for x in log), log[:2])

print("技能中心")
HID = c.execute("SELECT id FROM customers WHERE company_name LIKE 'Harbor%'").fetchone()[0]
cat = skills.catalog(c)
check("8 个内置技能，说明文字不下发", len(cat["skills"]) == 8 and all("instructions" not in s for s in cat["skills"]))
check("默认没有启用模型", cat["model"]["ready"] is False)
check("必填项没填会提示", "请先填写" in skills.prompt_text(c, {"skill": "cold_email", "inputs": {}})["message"])
pr = skills.prompt_text(c, {"skill": "dunning", "customer_id": HID, "inputs": {"detail": "SC-2026-034 USD 13,340 逾期 3 天", "level": "乱填"}})
check("提示词带上客户资料，非法选项回落到第一个", pr["ok"] and "Harbor Home Goods" in pr["prompt"] and "友好提醒" in pr["prompt"] and "乱填" not in pr["prompt"], pr.get("prompt", "")[:200])
md = "---\nname: cold-email\ndescription: Write B2B cold emails\n  that get replies.\n---\n# Cold Email\n\nYou are an expert cold email writer. Keep it short."
p = skills.parse_skill_md(md)
check("解析 SKILL.md 的名称、描述、正文", p["name"] == "cold-email" and p["description"] == "Write B2B cold emails that get replies." and p["instructions"].startswith("# Cold Email"), p)
r = skills.save_custom(c, {"skill_md": md, "source": "github.com/example/repo (MIT)"})
check("导入为自己的技能", r["ok"] and any(s["id"] == r["id"] and s["custom"] for s in skills.catalog(c)["skills"]), r)
check("说明太短被拒绝", not skills.save_custom(c, {"name": "x", "instructions": "短"})["ok"])
check("接口地址必须是网址", not skills.save_model({"endpoint": "ftp://x"})["ok"])
c.commit()


class FakeModel(http.server.BaseHTTPRequestHandler):
    seen = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeModel.seen.append((self.headers.get("Authorization"), body))
        if self.headers.get("Authorization") != "Bearer sk-test-123":
            self.send_response(401); self.end_headers(); return
        out = json.dumps({"choices": [{"message": {"role": "assistant", "content": "Subject: Hello\n\nDear Emma, ..."}}]}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)

    def log_message(self, *a):
        pass


fake = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeModel)
threading.Thread(target=fake.serve_forever, daemon=True).start()
url = "http://127.0.0.1:%d/v1/chat/completions" % fake.server_port
import contextlib  # noqa: E402


@contextlib.contextmanager
def db():
    cc = core.connect()
    try:
        yield cc
        cc.commit()
    finally:
        cc.close()


check("保存模型设置", skills.save_model({"endpoint": url, "model": "test-model", "api_key": "sk-test-123", "enabled": True})["ok"] and skills.settings()["ready"])
check("密钥不出现在对外的设置里", "sk-test-123" not in json.dumps(skills.settings()) and "sk-test-123" not in json.dumps(skills.catalog(c)))
check("测试连接成功", skills.test_model()["ok"], skills.test_model())
r = skills.run(db, {"skill": "cold_email", "customer_id": HID, "inputs": {"product": "保温杯 500ml"}}, "xiaoli")
auth, sent = FakeModel.seen[-1]
check("运行技能拿到结果", r["ok"] and r["text"].startswith("Subject: Hello"), r)
check("发给模型的内容：系统说明 + 填的内容 + 客户资料", sent["model"] == "test-model" and sent["messages"][0]["role"] == "system"
      and "保温杯 500ml" in sent["messages"][1]["content"] and "Harbor Home Goods" in sent["messages"][1]["content"])
check("运行有记录", c.execute("SELECT username, ok FROM skill_runs ORDER BY id DESC").fetchone()[:] == ("xiaoli", 1))
skills.save_model({"endpoint": url, "model": "test-model", "api_key": "wrong", "enabled": True})
r = skills.run(db, {"skill": "polish", "inputs": {"draft": "你好"}}, "xiaoli")
check("密钥不对时给出看得懂的原因，并先用模板写一份", r["ok"] and r.get("mode") == "offline" and "密钥" in r.get("fallback", ""), r)
skills.save_model({"endpoint": "http://127.0.0.1:9/v1", "model": "m", "enabled": True})
check("接口连不上时给出看得懂的原因", "连不上" in skills.run(db, {"skill": "polish", "inputs": {"draft": "你好"}}).get("fallback", ""))
c.close()

print("技能：不配置模型时用内置模板")
skills.save_model({"endpoint": url, "model": "test-model", "enabled": False})
c = core.connect()
HID = c.execute("SELECT id FROM customers WHERE company_name LIKE 'Harbor%'").fetchone()[0]
c.close()
n_before = len(FakeModel.seen)
R = lambda sk, inputs=None, cid=0, **kw: skills.run(db, dict({"skill": sk, "inputs": inputs or {}, "customer_id": cid}, **kw))
c = core.connect(); cat2 = skills.catalog(c); c.commit(); c.close()
check("目录里 8 个内置技能都标明可离线使用", all(s["offline"] for s in cat2["skills"] if not s.get("custom")))
r = R("dunning", {"detail": "随便写", "level": "正式催收"}, HID)
check("催款邮件：自动带出系统里的合同号、金额、逾期天数", r["ok"] and r["mode"] == "offline" and "SC-2026-034" in r["text"] and "13,340.00" in r["text"] and "days overdue" in r["text"] and "overdue" in r["text"], r.get("text", r)[:300])
check("催款邮件：按联系人名字称呼", "Hi Emma," in r["text"] or "Hello," in r["text"])
r = R("cold_email", {"product": "Stainless steel vacuum flask 500ml\nCustom logo\nMOQ 1000"}, HID)
check("开发信：成稿含主题行、客户名、卖点和备选主题", r["ok"] and r["text"].startswith("Subject:") and "Harbor Home Goods" in r["text"] and "Custom logo" in r["text"] and "备选主题行" in r["text"])
check("开发信：填了中文会提醒改成英文", "改成英文" in R("cold_email", {"product": "保温杯"})["text"])
r = R("inquiry_reply", {"inquiry": "Please quote 5000 pcs vacuum flask, CIF Hamburg. What is your payment term and can we get samples?", "points": "USD 4.2/pc\n交期 35 天"})
check("询盘回复：指出客户问了但没回应的项", r["ok"] and "付款方式" in r["text"] and "样品" in r["text"] and "- USD 4.2/pc" in r["text"], r["text"][-200:])
check("跟进邮件：三种次数三种写法", len({R("follow_up", {"context": "x", "nth": n})["text"][:400] for n in ("第 1 次", "第 2 次", "第 3 次或更多")}) == 3)
r = R("polish", {"draft": "DEAR FRIEND, pls send me the PRICE asap!!! delivery 11/12"})
check("润色：按规则挑出套话、全大写、含糊日期", r["ok"] and all(k in r["text"] for k in ("Dear friend", "感叹号", "11/12", "全大写")), r["text"])
check("润色：中文草稿明确说模板做不了翻译", "做不了翻译" in R("polish", {"draft": "你好，样品已寄出"})["text"])
r = R("customer_brief", {}, HID)
check("客户摘要：汇总资料并给出下一步", r["ok"] and "Harbor Home Goods" in r["text"] and "建议的下一步" in r["text"] and "逾期" in r["text"], r.get("text", r)[-200:])
check("客户摘要：没选客户会提示", not R("customer_brief", {})["ok"])
r = R("quote_check", {"quote": "Vacuum flask 500ml, 5000 pcs, USD 4.20/pc FOB, T/T, delivery within 35 days"})
check("报价检查：分出已写明与缺少，并发现 FOB 没写港口、T/T 没写比例", r["ok"] and "报价有效期" in r["text"].split("缺少的")[1] and "港口" in r["text"] and "比例" in r["text"] and "valid for 30 days" in r["text"], r["text"])
r = R("call_notes", {"notes": "客户说外箱要换五层瓦楞\n周三前要发新报价\n请寄两个样品到汉堡\n聊了下市场行情"}, HID)
check("纪要转待办：识别出动作句和日期", r["ok"] and len(r["todos"]) == 3 and "周三" in r["text"] and r["todos"][0]["customer_id"] == HID, r)
check("整个过程没有调用模型", len(FakeModel.seen) == n_before)
c2 = core.connect(); sid2 = skills.save_custom(c2, {"name": "自建技能", "instructions": "这是一段足够长的说明文字用于测试"})["id"]; c2.commit(); c2.close()
r = R(sid2, {"input": "x"})
check("自建技能没有模板：说明原因并指向复制提示词", not r["ok"] and r.get("no_offline") and "复制提示词" in r["message"], r)
skills.save_model({"endpoint": url, "model": "test-model", "api_key": "sk-test-123", "enabled": True})
check("配了模型也可以选用模板", R("quote_check", {"quote": "FOB Ningbo"}, offline=True)["mode"] == "offline" and len(FakeModel.seen) == n_before)

print("HTTP：局域网方式启动，本机与局域网地址分别访问")
import app  # noqa: E402

acc.reset_cache()
lan = app.lan_ip()
sys.argv = ["app.py", "8817", "--lan"]
threading.Thread(target=lambda: app.main(open_browser=False), daemon=True).start()
time.sleep(2.5)


def http(host, path, body=None, cookie="", form=None, origin=None):
    data = json.dumps(body).encode() if body is not None else (form.encode() if form else None)
    req = urllib.request.Request("http://%s:8817%s" % (host, path), data=data)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    if cookie:
        req.add_header("Cookie", cookie)
    if origin:
        req.add_header("Origin", origin)

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    try:
        r = urllib.request.build_opener(NoRedirect).open(req, timeout=10)
        return r.status, r.read().decode("utf-8", "replace"), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace"), e.headers


if lan.startswith("127."):
    print("  [跳过] 这台机器没有局域网地址，无法模拟另一台电脑")
else:
    st, body, _ = http(lan, "/")
    check("局域网未登录：看到的是登录页", st == 200 and 'name="username"' in body and "今日工作台" not in body, body[:80])
    check("局域网未登录：接口返回 401", http(lan, "/api/customers")[0] == 401)
    check("局域网未登录：不能自己建账号", http(lan, "/api/accounts/user/save", {"username": "hack", "password": "Hack#2026", "role": "admin"})[0] == 401)
    st, body, _ = http(lan, "/api/login-form", form="username=xiaoli&password=nope")
    check("密码错误回到登录页并提示", st == 200 and "用户名或密码不对" in body)
    st, _, hd = http(lan, "/api/login-form", form="username=xiaoli&password=New%2320261")
    ck = (hd.get("Set-Cookie") or "").split(";")[0]
    check("登录成功：跳转并下发 HttpOnly 会话", st == 303 and ck.startswith("td_sess=") and "HttpOnly" in hd.get("Set-Cookie", ""), (st, hd.get("Set-Cookie")))
    me = json.loads(http(lan, "/api/accounts/me", cookie=ck)[1])
    check("登录后身份是业务员", me["user"]["username"] == "xiaoli" and me["user"]["role"] == "sales" and not me["can"]["manager"], me)
    check("业务员能看客户", http(lan, "/api/customers", cookie=ck)[0] == 200)
    st, body, _ = http(lan, "/api/export/customers.xlsx", cookie=ck)
    check("业务员导出客户被拒绝，并说明需要什么角色", st == 403 and "主管" in body, (st, body[:80]))
    check("业务员看不到系统设置（含密钥）", http(lan, "/api/settings", cookie=ck)[0] == 403)
    check("业务员不能管账号", http(lan, "/api/accounts/users", cookie=ck)[0] == 403)
    check("别的网站发来的提交被拒绝", http(lan, "/api/todo/add", {"title": "x"}, cookie=ck, origin="http://evil.example")[0] == 403)
    check("本站自己的提交正常", http(lan, "/api/todo/add", {"title": "测试", "kind": "task"}, cookie=ck, origin="http://%s:8817" % lan)[0] == 200)
    http(lan, "/api/accounts/logout", {}, cookie=ck)
    check("退出后会话失效", http(lan, "/api/customers", cookie=ck)[0] == 401)
    check("旧的访问口令方式不再放行", http(lan, "/api/customers?key=anything")[0] == 401)
st, body, _ = http("127.0.0.1", "/api/accounts/me")
check("本机免登录，身份为管理员", st == 200 and json.loads(body)["user"]["role"] == "admin", body[:120])
check("本机能看系统设置", http("127.0.0.1", "/api/settings")[0] == 200)

(BASE / "访问口令.txt").unlink(missing_ok=True)      # 局域网方式启动时程序自己写的，测试完清掉
print("\n通过 %d 项，失败 %d 项" % (len(PASS), len(FAIL)))
sys.stdout.flush()
import os  # noqa: E402
os._exit(1 if FAIL else 0)
