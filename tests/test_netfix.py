# -*- coding: utf-8 -*-
"""v6.0.1 联网更稳：系统代理坏了自动换直连、报错翻成人话、IMAP 重试、诊断。"""
import json, os, socket, sys, tempfile, threading, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp(prefix="net_"))
import core  # noqa: E402
core.DB_PATH, core.DATA, core.CONFIG_PATH = TMP / "t.db", TMP, TMP / "c.json"
core.init_db()
import netfix  # noqa: E402

ok = fail = 0


def check(name, cond, detail=""):
    global ok, fail
    ok, fail = (ok + 1, fail) if cond else (ok, fail + 1)
    print("  ✓" if cond else "  ✗", name, "" if cond else detail)


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/401":
            self.send_response(401); self.end_headers(); return
        b = json.dumps({"ok": 1}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def log_message(self, *a):
        pass


srv = HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
url = "http://127.0.0.1:%d/" % srv.server_address[1]
dead = socket.socket(); dead.bind(("127.0.0.1", 0)); dead_port = dead.getsockname()[1]; dead.close()   # 没人监听的端口

for k in list(os.environ):
    if k.lower() in ("http_proxy", "https_proxy", "all_proxy", "no_proxy"):
        os.environ.pop(k)
os.environ["http_proxy"] = "http://127.0.0.1:%d" % dead_port      # 模拟：系统代理开着但代理软件没运行
os.environ["no_proxy"] = ""

print("系统代理坏了自动换直连")
try:
    urllib.request.build_opener().open(url, timeout=3)
    check("前提：跟随系统代理确实连不上", False)
except Exception:
    check("前提：跟随系统代理确实连不上", True)
r = netfix.urlopen(urllib.request.Request(url), timeout=5)
check("netfix 自动改用直连，拿到结果", json.loads(r.read())["ok"] == 1)
check("记住了能用的方式", core.load_config()["network"]["http_mode"] == "direct" and netfix._last["mode"] == "direct")
r = netfix.urlopen(urllib.request.Request(url), timeout=5)
check("下次直接用记住的方式", r.status == 200)
try:
    netfix.urlopen(urllib.request.Request(url + "401"), timeout=5)
    check("服务器回 401 不再换方式，原样抛出", False)
except urllib.error.HTTPError as e:
    check("服务器回 401 不再换方式，原样抛出", e.code == 401)
try:
    netfix.urlopen(urllib.request.Request("http://127.0.0.1:%d/" % dead_port), timeout=3)
    check("全都连不上时，报错是人话并列出试过的方式", False)
except urllib.error.URLError as e:
    check("全都连不上时，报错是人话并列出试过的方式", "已试" in str(e.reason) and "直连" in str(e.reason), e.reason)

print("手动代理")
check("socks 代理说明只支持 HTTP", not netfix.save_settings({"proxy": "socks5://127.0.0.1:1080"})["ok"])
check("没写 http:// 自动补上", netfix.save_settings({"proxy": "127.0.0.1:7890", "reset": 1})["ok"] and netfix.settings()["proxy"] == "http://127.0.0.1:7890")
check("填了手动代理会排进尝试顺序", "manual" in netfix._order())
netfix.save_settings({"proxy": ""})

print("报错翻成人话")
check("域名解析失败", "域名解析失败" in netfix.explain(socket.gaierror(11001, "getaddrinfo failed")))
check("SSL EOF（代理/VPN 掐断）", "代理" in netfix.explain(OSError("[SSL: UNEXPECTED_EOF_WHILE_READING] EOF occurred in violation of protocol (_ssl.c:1006)")))
check("超时", "超时" in netfix.explain(socket.timeout("timed out")))
check("拒绝连接", "拒绝" in netfix.explain(ConnectionRefusedError(10061, "refused")))
check("证书", "证书" in netfix.explain(OSError("certificate verify failed")))

print("IMAP")
import sources  # noqa: E402
sources.time.sleep = lambda s: None
try:
    sources.imap_connect("no-such-host.invalid", 993, timeout=3)
    check("收信服务器连不上：报错是人话", False)
except Exception as e:
    check("收信服务器连不上：报错是人话", "连不上收信服务器" in str(e) and "域名解析失败" in str(e), str(e))
check("网易企业邮箱有备用服务器", "imaphz.qiye.163.com" in sources.IMAP_ALT["imap.qiye.163.com"])

print("诊断")
cfg = core.load_config()
cfg["imap"] = {"host": "no-such-host.invalid", "port": 993}
core.save_config(cfg)
d = netfix.diagnose()
check("诊断出报告：逐个地址、代理状态、建议", d["ok"] and d["rows"] and d["advice"], d)
row = next((r for r in d["rows"] if r["host"] == "no-such-host.invalid"), None)
check("指出卡在哪一步", row and row.get("step") == "域名解析", row)
check("发现系统代理没在运行并给出办法", d["system_proxy"] and d["proxy_alive"] is False and any("没在运行" in a for a in d["advice"]), d["advice"])

print("本机请求不走代理（启动器）")
import launcher  # noqa: E402
check("启动器连 127.0.0.1 用的是不走代理的连接", isinstance(launcher._LOCAL, urllib.request.OpenerDirector) and
      not any(isinstance(h, urllib.request.ProxyHandler) and h.proxies for h in launcher._LOCAL.handlers))

srv.shutdown()
print("\n通过 %d 项，失败 %d 项" % (ok, fail))
sys.exit(1 if fail else 0)
