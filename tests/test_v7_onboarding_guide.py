# -*- coding: utf-8 -*-
"""Tests for 3. 正式报价单 metadata alignment and interactive onboarding guide."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run() -> None:
    passed = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal passed
        if not cond:
            raise AssertionError(f"FAIL: {name}" + (f" ({detail})" if detail else ""))
        passed += 1
        print(f"[PASS] {name}")

    qjs = (ROOT / "web" / "quotation.js").read_text(encoding="utf-8")
    css = (ROOT / "web" / "workbench_v7.css").read_text(encoding="utf-8")
    guide = (ROOT / "web" / "guide.js").read_text(encoding="utf-8")
    shell = (ROOT / "web" / "ui_shell.js").read_text(encoding="utf-8")
    com = (ROOT / "web" / "commercial.js").read_text(encoding="utf-8")
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")

    # 1. Formal quote 2-row metadata grid alignment
    check("quotation.js uses qt-meta-wrap with qt-meta-row1 and qt-meta-row2", "qt-meta-wrap" in qjs and "qt-meta-row1" in qjs and "qt-meta-row2" in qjs)
    check("quotation.js Row 2 qtMargin has qt-fx-head & qt-fx-meta", "qt-margin-field" in qjs and "修改后实时重算全表与明细" in qjs)
    check("css defines qt-meta-row1 (5 col) & qt-meta-row2 (4 col)", ".qt-meta-row1{grid-template-columns:repeat(5,minmax(0,1fr))}" in css and ".qt-meta-row2{grid-template-columns:" in css)
    check("css qt-pallet-cnt height matches 40px input", ".qt-pallet-cnt{" in css and "height:40px" in css)
    check("css qt-fx-head enforces single-line label", ".qt-fx-head>span:first-child{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0}" in css)

    # 2. Onboarding guide chapters & presets
    for ch in ("overview", "imap", "settings", "quotation", "crm", "commercial", "install"):
        check(f"guide.js includes chapter '{ch}'", f"id: '{ch}'" in guide)

    for host in (
        "imap.qiye.163.com",
        "imap.exmail.qq.com",
        "imap.qiye.aliyun.com",
        "imap.qq.com",
        "imap.163.com",
        "imap.gmail.com",
        "outlook.office365.com",
    ):
        check(f"guide.js includes mail preset '{host}'", host in guide)

    check("guide.js calls live settings & commercial overview endpoints", "/api/settings" in guide and "/api/commercial/overview" in guide)
    check("guide.js includes keygen.py command, Cloudflare Tunnel & FRP", "tools/keygen.py" in guide and "Cloudflare Tunnel" in guide and "FRP" in guide)
    check("guide.js includes Windows & MacBook M-series install instructions", "一键安装到本机.bat" in guide and "双击安装-外贸工作台Pro.command" in guide and "TradeDeskCRM" in guide)
    check("guide.js injects inline #sImapPreset bar into settings", "sImapPreset" in guide and "btnOpenImapGuide" in guide)

    # 3. Entry points wired
    check("index.html loads /static/guide.js", "/static/guide.js" in html)
    check("ui_shell.js promotes #topTour pill and command palette items", "v7-guide-pill" in shell and "openOnboardingGuide('imap')" in shell and "openOnboardingGuide('commercial')" in shell)
    check("commercial.js exposes TDSetCommercialTab & guide button", "window.TDSetCommercialTab" in com and "btnComGuide" in com)

    # 4. CSS dark mode overrides for guide modal
    check("css includes dark mode overrides for guide modal", 'html[data-theme="dark"] .v7-guide-box' in css and 'html[data-theme="dark"] .v7-imap-preset-bar' in css)

    print(f"ALL {passed} CHECKS PASSED")


if __name__ == "__main__":
    run()
