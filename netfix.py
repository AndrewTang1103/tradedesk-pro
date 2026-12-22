# -*- coding: utf-8 -*-
"""v6.0.1 联网更稳：自动换连接方式、把报错翻成人话、一键网络诊断。

常见情况
- 「[SSL: UNEXPECTED_EOF_WHILE_READING]」：HTTPS 连到一半被掐断。多半是系统代理/VPN（Clash、v2rayN 等）
  开着但没在运行、或者规则把这个网站拦了；公司防火墙也会这样。
- 「getaddrinfo failed / Errno 11001」：域名解析失败。电脑没联网、DNS 出问题，或 VPN 接管了 DNS。
- Python 默认会用 Windows 的系统代理。代理坏了的时候，浏览器可能还能上（走了别的规则），程序却连不上。

做法：调用外部接口时依次试「上次成功的方式 → 跟随系统代理 → 不走代理直连 → 直连并限定 TLS 1.2 → 手动填的代理」，
哪种通了就记住，下次先用它。服务器已经回了 HTTP 状态码（401、429…）说明网络是通的，不再换方式。
"""
from __future__ import annotations

import http.client
import socket
import ssl
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

from core import load_config, save_config, log

MODES = ("system", "local_vpn", "direct", "tls12", "manual")
MODE_LABEL = {
    "system": "跟随系统代理",
    "local_vpn": "自动本机 VPN 端口",
    "direct": "不走代理直连",
    "tls12": "直连（TLS 1.2）",
    "manual": "手动代理",
}
_last = {"mode": None}
_host_modes: dict = {}
_local_proxy_cache = {"ts": 0.0, "url": ""}
_COMMON_VPN_PORTS = (7890, 7897, 10809, 10808, 7891, 1080)


def settings() -> dict:
    n = load_config().get("network") or {}
    return {"proxy": str(n.get("proxy") or "").strip(), "http_mode": n.get("http_mode") or ""}


def save_settings(p: dict) -> dict:
    cfg = load_config()
    n = cfg.setdefault("network", {})
    proxy = str(p.get("proxy") or "").strip()
    if proxy and not proxy.startswith(("http://", "https://", "socks")):
        proxy = "http://" + proxy
    if proxy.startswith("socks"):
        return {"ok": False, "message": "只支持 HTTP 代理（Clash、v2rayN 的「HTTP 端口」，一般是 http://127.0.0.1:7890）"}
    n["proxy"] = proxy
    if p.get("reset"):
        n["http_mode"] = ""
        _last["mode"] = None
    save_config(cfg)
    return {"ok": True, "message": "网络设置已保存"}


def _sanitize_proxy_url(raw: str) -> str:
    """规范化 Windows/VPN 代理地址：把误写成 https://127.0.0.1 的代理改成 http://，忽略不兼容的 socks。"""
    val = (raw or "").strip()
    if not val:
        return ""
    low = val.lower()
    if low.startswith("socks"):
        return ""
    if low.startswith("https://"):
        val = "http://" + val[8:]
    elif "://" not in val:
        val = "http://" + val
    return val


def _sanitized_system_proxies() -> dict:
    raw = urllib.request.getproxies() or {}
    out = {}
    for k, v in raw.items():
        lk = k.lower()
        if lk in ("http", "https"):
            cleaned = _sanitize_proxy_url(v)
            if cleaned:
                out[lk] = cleaned
    if "http" in out and "https" not in out:
        out["https"] = out["http"]
    return out


def _detect_local_vpn_proxy() -> str:
    """探测常见本机 VPN 客户端本地代理端口（Clash/v2rayN/Shadowrocket 等），结果缓存 30 秒。"""
    now = time.time()
    if now - _local_proxy_cache["ts"] < 30.0:
        return _local_proxy_cache["url"]
    found = ""
    for port in _COMMON_VPN_PORTS:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.22):
                found = f"http://127.0.0.1:{port}"
                break
        except OSError:
            continue
    _local_proxy_cache["ts"] = now
    _local_proxy_cache["url"] = found
    return found


def _opener(mode: str, proxy: str = ""):
    if mode == "system":
        proxies = _sanitized_system_proxies()
        if proxies:
            return urllib.request.build_opener(urllib.request.ProxyHandler(proxies))
        return urllib.request.build_opener()
    if mode == "local_vpn":
        lp = _detect_local_vpn_proxy()
        if lp:
            return urllib.request.build_opener(urllib.request.ProxyHandler({"http": lp, "https": lp}))
        return None
    if mode == "direct":
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    if mode == "tls12":
        ctx = ssl.create_default_context()
        ctx.maximum_version = ssl.TLSVersion.TLSv1_2
        return urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=ctx))
    if mode == "manual" and proxy:
        p = _sanitize_proxy_url(proxy)
        if p:
            return urllib.request.build_opener(urllib.request.ProxyHandler({"http": p, "https": p}))
    return None


def _order(host: str = "") -> list:
    st = settings()
    first = (_host_modes.get(host) if host else None) or _last["mode"] or st["http_mode"]
    order = [first] if first in MODES else []
    if st["proxy"]:
        order.append("manual")
    order += ["system", "local_vpn", "direct", "tls12"]
    seen = []
    for m in order:
        if m and m not in seen and (m != "manual" or st["proxy"]):
            seen.append(m)
    return seen


def _remember(mode: str, host: str = "") -> None:
    if host:
        _host_modes[host] = mode
    if _last["mode"] == mode:
        return
    _last["mode"] = mode
    try:
        cfg = load_config()
        if (cfg.get("network") or {}).get("http_mode") != mode:
            cfg.setdefault("network", {})["http_mode"] = mode
            save_config(cfg)
            log("INFO", "外网连接改用：%s" % MODE_LABEL.get(mode, mode))
    except Exception:
        pass


def urlopen(req, timeout: float = 60):
    """和 urllib.request.urlopen 一样用；网络层出错时自动换一种连接方式再试（按域名记忆最优路径）。"""
    st = settings()
    errors = []
    if isinstance(req, str):
        req = urllib.request.Request(req)
    host = (urlparse(req.full_url).hostname or "").lower()
    for mode in _order(host):
        op = _opener(mode, st["proxy"])
        if not op:
            continue
        # 每次都用新的请求对象：走代理时 urllib 会改写请求里的主机，原对象不能再用来直连
        fresh = urllib.request.Request(req.full_url, data=req.data, headers=dict(req.header_items()),
                                       method=req.get_method())
        try:
            r = op.open(fresh, timeout=timeout)
            _remember(mode, host)
            return r
        except urllib.error.HTTPError:
            _remember(mode, host)
            raise
        except (urllib.error.URLError, ssl.SSLError, ConnectionError, socket.timeout,
                TimeoutError, OSError, http.client.HTTPException, ValueError) as e:
            errors.append((mode, e))
            continue
    if errors:
        raise urllib.error.URLError(explain(errors[0][1]) + "（已试：%s）" % "、".join(MODE_LABEL[m] for m, _ in errors))
    raise urllib.error.URLError("没有可用的连接方式")


def explain(e) -> str:
    """把常见网络报错翻成人话。"""
    r = getattr(e, "reason", e)
    s = str(r)
    low = s.lower()
    if isinstance(r, socket.gaierror) or "getaddrinfo" in low or "11001" in s or "name or service not known" in low:
        return "域名解析失败：电脑可能没联网，或者 DNS / VPN 有问题"
    if "unexpected_eof" in low or "eof occurred" in low or "connection reset" in low or "10054" in s:
        return "连接被中途掐断：多半是代理/VPN（如 Clash）没在运行或拦了这个网站，也可能是公司防火墙"
    if "certificate" in low:
        return "证书校验失败：可能是代理/杀毒软件在拦截 HTTPS，或者电脑时间不对"
    if "timed out" in low or isinstance(r, (socket.timeout, TimeoutError)):
        return "连接超时：网络慢或被墙/被防火墙拦了"
    if "refused" in low or "10061" in s:
        return "对方拒绝连接：代理端口没开，或者地址端口写错了"
    if "proxy" in low or "tunnel" in low:
        return "通过代理连不上：代理软件没在运行，或者代理不让访问这个网站"
    return s[:160]


# ---------------------------------------------------------------- 诊断
def _probe(host: str, port: int, tls: bool, timeout: float = 8) -> dict:
    row = {"host": host, "port": port}
    t0 = time.time()
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        row["ip"] = infos[0][4][0]
        row["dns_ms"] = int((time.time() - t0) * 1000)
    except Exception as e:
        row["error"] = explain(e)
        row["step"] = "域名解析"
        return row
    t1 = time.time()
    try:
        s = socket.create_connection((row["ip"], port), timeout=timeout)
        row["tcp_ms"] = int((time.time() - t1) * 1000)
    except Exception as e:
        row["error"] = explain(e)
        row["step"] = "建立连接"
        return row
    if tls:
        try:
            ctx = ssl.create_default_context()
            ss = ctx.wrap_socket(s, server_hostname=host)
            row["tls"] = ss.version()
            ss.close()
        except Exception as e:
            row["error"] = explain(e)
            row["step"] = "加密握手"
            s.close()
            return row
    else:
        s.close()
    row["ok"] = True
    return row


def diagnose() -> dict:
    cfg = load_config()
    targets = [("www.baidu.com", 443, "国内网站（看看有没有联网）")]
    ic = cfg.get("imap") or {}
    if ic.get("host"):
        targets.append((ic["host"], int(ic.get("port") or 993), "收邮件（IMAP）"))
    try:
        import payment_ai
        ep = payment_ai.ai_settings().get("endpoint") or ""
        u = urlparse(ep)
        if u.hostname:
            targets.append((u.hostname, u.port or 443, "AI 模型接口"))
    except Exception:
        pass
    if (cfg.get("tracking") or {}).get("ais_key"):
        targets.append(("stream.aisstream.io", 443, "AIS 船位"))
    rows = []
    for host, port, label in targets:
        r = _probe(host, port, True)
        r["label"] = label
        rows.append(r)
    proxies = {}
    try:
        proxies = urllib.request.getproxies()
    except Exception:
        pass
    sys_proxy = proxies.get("https") or proxies.get("http") or ""
    proxy_alive = None
    if sys_proxy:
        u = urlparse(sys_proxy if "://" in sys_proxy else "http://" + sys_proxy)
        try:
            socket.create_connection((u.hostname, u.port or 80), timeout=3).close()
            proxy_alive = True
        except Exception:
            proxy_alive = False
    # 用真实 HTTPS 请求试一下 AI 接口在各种方式下通不通
    http = []
    try:
        import payment_ai
        ep = payment_ai.ai_settings().get("endpoint") or ""
        if ep:
            st = settings()
            for mode in ("system", "direct", "tls12") + (("manual",) if st["proxy"] else ()):
                op = _opener(mode, st["proxy"])
                t0 = time.time()
                try:
                    op.open(urllib.request.Request(ep, method="GET"), timeout=10).close()
                    http.append({"mode": MODE_LABEL[mode], "ok": True, "ms": int((time.time() - t0) * 1000)})
                except urllib.error.HTTPError as e:
                    http.append({"mode": MODE_LABEL[mode], "ok": True, "ms": int((time.time() - t0) * 1000), "note": "服务器回 %d（正常）" % e.code})
                except Exception as e:
                    http.append({"mode": MODE_LABEL[mode], "ok": False, "error": explain(e)})
    except Exception:
        pass
    advice = []
    online = rows and rows[0].get("ok")
    if not online:
        advice.append("连国内网站都不通：先检查网线/Wi-Fi，或者 VPN 是不是把网络整个接管了。")
    if sys_proxy and proxy_alive is False:
        advice.append("系统代理设成了 %s，但这个代理现在没在运行。要么打开代理软件，要么在 Windows「设置 → 网络 → 代理」里关掉「使用代理服务器」。" % sys_proxy)
    if any(r.get("step") == "域名解析" for r in rows[1:]) and online:
        advice.append("部分网站域名解析失败：可能是 VPN 的 DNS 规则问题，换个节点或关掉 VPN 再试。")
    if http and not any(h["ok"] for h in http):
        advice.append("AI 接口用各种方式都连不上：如果你用代理上网，在下面填上代理地址（如 http://127.0.0.1:7890）再试。")
    elif http and not http[0]["ok"] and any(h["ok"] for h in http):
        ok_mode = next(h["mode"] for h in http if h["ok"])
        advice.append("跟随系统代理连不上，但「%s」能连，程序已经会自动改用这种方式。" % ok_mode)
    if not advice:
        advice.append("网络看起来正常。如果还报错，把这一页截图发给开发者。")
    return {"ok": True, "rows": rows, "system_proxy": sys_proxy, "proxy_alive": proxy_alive, "http": http,
            "advice": advice, "mode": MODE_LABEL.get(_last["mode"] or settings()["http_mode"], "未定"),
            "manual_proxy": settings()["proxy"]}
