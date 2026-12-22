# -*- coding: utf-8 -*-
"""交付前审美与工程审核打分。

用法：
  python tools/review.py [--full] [--live http://127.0.0.1:18767]

满分 100，分五项：
  功能正确（30） + 操作链路（20） + 视觉纪律与 DESIGN.md（25） + 可读与可达（15） + 运行时（10）
  >= 90 可以交付；80–89 可以交付但必须在交付说明里列出扣分项；< 80 不交付。
"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
OWN_TESTS = ["test_today", "test_receivable", "test_workspace", "test_accounts", "test_ops"]
BASE_TESTS = ["test_soft_delete", "test_customer_merge", "test_doc_tree", "test_receipt_doc", "test_payment_ai_ocr"]
V7_TESTS = ["test_v7_commercial_m1", "test_v7_commercial_m2", "test_v7_visits_cards", "test_v7_deals", "test_v58_look"]
rows = []


def item(group, name, got, full, note=""):
    rows.append((group, name, got, full, note))


def run(cmd, timeout=300):
    try:
        p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as e:                                   # noqa: BLE001
        return 1, str(e)


# ---------- 一、功能正确（30）----------
test_list = list(OWN_TESTS + BASE_TESTS)
if "--full" in sys.argv:
    test_list += V7_TESTS
fails = []
for t in test_list:
    code, out = run([sys.executable, "tests/%s.py" % t])
    if code != 0:
        fails.append(t)
n = len(test_list)
item("功能正确", "自动化测试全部通过（%d 组）" % n, 24 * (n - len(fails)) / n, 24, "失败：" + "、".join(fails) if fails else "")
bad_py = [p.name for p in ROOT.glob("*.py") if run([sys.executable, "-m", "py_compile", str(p)])[0] != 0]
bad_js = [p.name for p in WEB.glob("*.js") if run(["node", "--check", str(p)])[0] != 0]
item("功能正确", "所有 Python / JS 文件语法正确", 6 if not (bad_py or bad_js) else 0, 6, "、".join(bad_py + bad_js))

# ---------- 二、操作链路（20）：每种业务实体都要能建、能改、能删、删了能找回 ----------
src = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in list(ROOT.glob("*.py")) + list(WEB.glob("*.js")))
CHAIN = [
    ("客户", ["/api/customer/add", "/api/customer/update", "/api/customer/cleanup", "/api/customer/merge", "kind: 'customer'"]),
    ("商机管道", ["/api/deals/save", "/api/deals/stage", "/api/deals/to_contract", "/api/deals/delete", "/api/deals/restore"]),
    ("客户拜访", ["/api/visits/save", "/api/visits/list", "/api/visits/delete", "/api/visits/restore"]),
    ("寄样与审批", ["/api/samples/save", "/api/samples/delete", "/api/samples/restore", "/api/approvals/decide"]),
    ("合同", ["/api/ops/contract/new", "/api/payments/contract", "data-del-contract", "kind: 'contract'", "/api/ops/contract/flow"]),
    ("收款与批次", ["/api/payments/receipt", "/api/payments/batch", "data-paydel"]),
    ("文档", ["/api/documents/upload", "/api/documents/update", "/api/documents/delete", "docBulkDel"]),
    ("项目", ["/api/projects", "/api/ops/project/delete", "/api/ops/project/merge", "/api/ops/projectdoc/delete"]),
    ("待办", ["/api/todo/add", "/api/todo/update", "/api/todo/delete"]),
    ("便签/网站/分类/字段", ["/api/ws/note/delete", "/api/ws/link/delete", "/api/ws/category/delete", "/api/ws/field/delete"]),
    ("回收站", ["/api/trash/restore", "undoToast("]),
    ("技能", ["skills_offline", "skTpl", "/api/skills/custom/save", "/api/skills/custom/delete"]),
]
for name, needles in CHAIN:
    miss = [x for x in needles if x not in src]
    item("操作链路", "%s：新建 / 修改 / 删除 / 找回的入口齐全" % name, (20 / len(CHAIN)) * (len(needles) - len(miss)) / len(needles), 20 / len(CHAIN),
         "缺：" + "、".join(miss) if miss else "")

# ---------- 三、视觉纪律与 DESIGN.md（25）----------
css_all = {p.name: re.sub(r"/\*.*?\*/", "", p.read_text(encoding="utf-8"), flags=re.S) for p in WEB.glob("*.css")}
css = css_all.get("style.css", "") + css_all.get("polish.css", "") + css_all.get("apple.css", "")
v7_css = css_all.get("workbench_v7.css", "")
css_v7 = css + v7_css
ap = css_all.get("apple.css", "")
modern = ap + v7_css


def cap(name, count, ok, full, hint):
    item("视觉纪律", "%s（现有 %d，上限 %d）" % (name, count, ok), full if count <= ok else max(0, full * (1 - (count - ok) / max(ok, 1))), full,
         hint if count > ok else "")


grad = len(re.findall(r"(?:linear|radial|conic)-gradient\(", re.sub(r"--sk-[\w-]+:[^;}]+", "", css_v7)))
cap("装饰性渐变（拟物令牌 --sk-* 以外）", grad, 2, 4, "界面里不用渐变做装饰；按钮质感只用 --sk-* 令牌")
shadows = {v.strip() for v in re.findall(r"box-shadow:\s*([^;}]+)", modern)
           if "inset" not in v and not re.match(r"\s*(none|0 0 0 |var\(--elev\)|var\(--lift\)|var\(--ring|var\(--sk-)", v) and "0 0 0" not in v}
cap("新样式里的投影写法种类（--lift 悬停、--elev 浮层之外）", len(shadows), 5, 3, "投影统一用 --lift 和 --elev：" + "；".join(sorted(shadows))[:160])
radii = {v.strip() for v in re.findall(r"border-radius:\s*([^;}]+)", css_v7)} - {"50%", "999px", "0", "0!important", "inherit"}
lit = {v for v in radii if not v.startswith("var(") and not re.fullmatch(r"(0|var\(--[\w-]+\)|\s)+", v)}
cap("写死的圆角数值种类", len(lit), 6, 3, "圆角只用 --rad-1…4：" + "、".join(sorted(lit))[:120])
cap("backdrop-filter / blur（毛玻璃、光斑）", len(re.findall(r"backdrop-filter|filter:\s*blur", css_v7)), 0, 3, "不用毛玻璃和模糊光斑")
cap("transition: all", len(re.findall(r"transition:\s*all", css_v7)), 0, 2, "只过渡用到的属性")
curves = set(re.findall(r"cubic-bezier\([^)]*\)", modern))
cap("动效曲线种类（统一用 --ease）", len(curves), 1, 2, "新样式里的缓动曲线应只有 --ease 一种：" + "".join(sorted(curves)))
cap("全大写标签", len(re.findall(r"text-transform:\s*uppercase", css_v7)), 0, 2, "中文界面不需要全大写的小标签")
cap("z-index ≥ 9999", len([z for z in re.findall(r"z-index:\s*(\d+)", css_v7) if int(z) >= 9999]), 0, 1, "层级用小而有序的数字")

pol = css_all.get("apple.css", "") or css_all.get("polish.css", "")
design_p = ROOT / "DESIGN.md"
design_txt = design_p.read_text(encoding="utf-8") if design_p.exists() else ""
tokens_ok = all(t in pol for t in ("--rad-1", "--elev", "--lift", "--ease", "--dur", "--ui", "--brand"))
design_ok = bool(design_txt) and all(k in design_txt for k in ("Visual Theme", "Color Palette", "Typography", "Motion", "Vercel Web Interface Guidelines"))
dark_v7_ok = 'html[data-theme="dark"]' in v7_css and "var(--font)" not in v7_css
spec_got = (2 if tokens_ok else 0) + (2 if design_ok else 0) + (1 if dark_v7_ok else 0)
spec_miss = ([] if tokens_ok else ["CSS 令牌不全"]) + ([] if design_ok else ["缺 DESIGN.md 或核心章节"]) + ([] if dark_v7_ok else ["workbench_v7.css 缺深色覆盖或含未定义 --font"])
item("视觉纪律", "DESIGN.md 审美规范、全量令牌与 v7 深色纪律达标", spec_got, 5, "；".join(spec_miss))

# ---------- 四、可读与可达（15，对齐 Vercel Web Interface Guidelines）----------
def lum(h):
    h = h.lstrip("#"); h = "".join(c * 2 for c in h) if len(h) == 3 else h
    f = lambda v: v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4          # noqa: E731
    r, g, b = (f(int(h[i:i + 2], 16) / 255) for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ratio(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def tokens(block):
    return dict(re.findall(r"(--[\w-]+):\s*(#[0-9a-fA-F]{3,6})", block))


light = tokens(pol.split('html[data-theme="dark"]')[0])
dm = re.search(r'html\[data-theme="dark"\]\{([^}]*)\}', pol)
dark = dict(light, **tokens(dm.group(1))) if dm else {}
PAIRS = [("--ink", "--panel", 7), ("--muted", "--panel", 4.5), ("--faint", "--panel", 4.5), ("--brand", "--panel", 4.5),
         ("--accent", "--panel", 4.5), ("--side-ink", "--side", 7), ("--side-mute", "--side", 4.5), ("--ink", "--bg", 7)]
for label, tk in (("浅色", light), ("深色", dark)):
    bad = ["%s/%s %.1f" % (a, b, ratio(tk[a], tk[b])) for a, b, need in PAIRS if a in tk and b in tk and ratio(tk[a], tk[b]) < need]
    item("可读与可达", "%s主题：文字与底色的对比度达标（正文 7:1，次要文字 4.5:1）" % label, 4 * (len(PAIRS) - len(bad)) / len(PAIRS), 4, "；".join(bad))

bare_outline = len(re.findall(r"outline\s*:\s*(?:none|0)\b", v7_css))
item("可读与可达", "键盘焦点可见（:focus-visible 且扩展样式无裸 outline:none）",
     2 if (":focus-visible" in pol and bare_outline == 0) else 0, 2,
     "workbench_v7.css 含 %d 处 outline:none" % bare_outline if bare_outline else "")
item("可读与可达", "可以关掉动效（设置里的开关，或跟随系统）", 2 if ("prefers-reduced-motion" in pol or 'data-motion="reduce"' in pol) else 0, 2)

html = (WEB / "index.html").read_text(encoding="utf-8")
icon_btns = len(re.findall(r'<button\b(?![^>]*(?:aria-label|title)=)[^>]*>\s*[^\w\u4e00-\u9fff<]{1,2}\s*</button>', html))
imgs_no_alt = len(re.findall(r"<img\b(?![^>]*\balt=)[^>]*>", html))
toast_ok = 'id="toast"' in html and 'aria-live="polite"' in html
zoom_ok = not re.search(r"user-scalable\s*=\s*no|maximum-scale\s*=\s*1(?:\.0)?\b", html, re.I)
a11y_miss = []
if icon_btns:
    a11y_miss.append("%d 个图标按钮缺说明" % icon_btns)
if imgs_no_alt:
    a11y_miss.append("%d 张图片缺 alt" % imgs_no_alt)
if not toast_ok:
    a11y_miss.append("#toast 缺 aria-live=\"polite\"")
if not zoom_ok:
    a11y_miss.append("viewport 禁止了缩放")
item("可读与可达", "无障碍与界面礼仪（图标说明 / img alt / toast live / 允许缩放）",
     max(0.0, 3.0 - 0.75 * (icon_btns + imgs_no_alt + (0 if toast_ok else 1) + (0 if zoom_ok else 1))),
     3, "；".join(a11y_miss))

# ---------- 五、运行时（10，需要 --live）----------
live = sys.argv[sys.argv.index("--live") + 1] if "--live" in sys.argv else ""
if live:
    code, out = run([sys.executable, "-c", r'''
import json, sys
from pathlib import Path
from playwright.sync_api import sync_playwright
url = sys.argv[1]; errs = []; over = []
launch_kw = {"args": ["--no-sandbox"]}
if Path("/usr/bin/google-chrome").exists():
    launch_kw["executable_path"] = "/usr/bin/google-chrome"
with sync_playwright() as p:
    b = p.chromium.launch(**launch_kw); pg = b.new_page(viewport={"width": 1280, "height": 800})
    pg.on("pageerror", lambda e: errs.append(str(e)[:120])); pg.on("console", lambda m: errs.append(m.text[:120]) if m.type == "error" else None)
    pg.goto(url + "/?notour"); pg.wait_for_timeout(1500)
    views = pg.eval_on_selector_all(".nav-item:not([hidden])", "a=>a.map(x=>x.dataset.view)")
    for th in ("light", "dark"):
        pg.evaluate("t=>{t==='dark'?document.documentElement.setAttribute('data-theme','dark'):document.documentElement.removeAttribute('data-theme')}", th)
        for v in views:
            pg.click('.nav-item[data-view="%s"]' % v); pg.wait_for_timeout(450)
            if pg.evaluate("document.documentElement.scrollWidth>window.innerWidth+2"): over.append(th + ":" + v)
    b.close()
print(json.dumps({"errs": errs, "over": over, "views": len(views)}))
''', live], timeout=400)
    try:
        r = json.loads(out.strip().splitlines()[-1])
        item("运行时", "逐页打开 %d 个页面（浅色 + 深色）没有脚本报错" % r["views"], 6 if not r["errs"] else 0, 6, "；".join(r["errs"][:3]))
        item("运行时", "1280 宽度下没有页面横向溢出", 4 if not r["over"] else max(0, 4 - len(r["over"])), 4, "、".join(r["over"][:6]))
    except Exception:                                        # noqa: BLE001
        item("运行时", "逐页走查", 0, 10, "没跑起来：" + out[-200:])
else:
    item("运行时", "逐页走查（未运行：加 --live 地址）", 0, 10, "没有运行，不得分")

# ---------- 汇总 ----------
total = sum(r[2] for r in rows)
full = sum(r[3] for r in rows)
verdict = "可以交付" if total >= 90 else "可以交付，但必须列出扣分项" if total >= 80 else "不交付"
lines = ["# 审核报告", "", "总分 **%.1f / %d**：%s" % (total, round(full), verdict), "", "| 项目 | 检查 | 得分 | 满分 | 说明 |", "|---|---|---|---|---|"]
for g in dict.fromkeys(r[0] for r in rows):
    sub = [r for r in rows if r[0] == g]
    lines.append("| **%s** | | **%.1f** | **%d** | |" % (g, sum(r[2] for r in sub), round(sum(r[3] for r in sub))))
    lines += ["| | %s | %s | %s | %s |" % (r[1], ("%.1f" % r[2]).rstrip("0").rstrip("."), ("%.1f" % r[3]).rstrip("0").rstrip("."), r[4]) for r in sub]
out = "\n".join(lines) + "\n"
(ROOT / "docs" / "审核报告.md").write_text(out, encoding="utf-8")
print(out)
sys.exit(0 if total >= 80 else 1)
