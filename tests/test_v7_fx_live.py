# -*- coding: utf-8 -*-
"""Tests for real-time FX rate service and select single-line overflow CSS/JS fixes."""
from __future__ import annotations

import json
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import quotation  # noqa: E402


def make_db() -> sqlite3.Connection:
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE IF NOT EXISTS settings (k TEXT PRIMARY KEY, v TEXT)")
    return c


def run() -> None:
    passed = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal passed
        if not cond:
            raise AssertionError(f"FAIL: {name}" + (f" ({detail})" if detail else ""))
        passed += 1
        print(f"[PASS] {name}")

    # 1. Live fetch (or verify fallback cleanly if sandbox offline)
    c = make_db()
    orig_fetch = quotation._fetch_fx_from_providers
    live = quotation.get_live_fx_rates(c, force=True, allow_network=True)
    check("fx live response ok", bool(live.get("ok")), str(live))
    rates = live.get("rates_to_cny") or {}
    check("fx CNY == 1.0", float(rates.get("CNY") or 0) == 1.0, str(rates))
    check("fx USD in range 3..15", 3.0 <= float(rates.get("USD") or 0) <= 15.0, str(rates.get("USD")))
    check("fx EUR in range 3..15", 3.0 <= float(rates.get("EUR") or 0) <= 15.0, str(rates.get("EUR")))
    check("fx AED/SAR derived", float(rates.get("AED") or 0) > 0 and float(rates.get("SAR") or 0) > 0, str(rates))

    if live.get("live"):
        row = c.execute("SELECT v FROM settings WHERE k=?", (quotation.FX_SETTING_KEY,)).fetchone()
        check("fx persisted in settings table", bool(row and row[0]))
        saved = json.loads(row[0])
        check("fx persisted USD matches", saved["rates_to_cny"]["USD"] == rates["USD"])

        # 2. Cache hit without calling network provider
        def boom(timeout=6.0):
            raise AssertionError("Should NOT call network when cache is fresh!")

        quotation._fetch_fx_from_providers = boom
        try:
            cached = quotation.get_live_fx_rates(c, force=False, allow_network=True)
            check("fx fresh cache hit avoids network", bool(cached.get("cached")) and not cached.get("stale"), str(cached))
        finally:
            quotation._fetch_fx_from_providers = orig_fetch

    # 3. Offline fallback with expired cache -> returns cached rates marked stale
    c_exp = make_db()
    expired_payload = {
        "rates_to_cny": {"CNY": 1.0, "USD": 6.8888, "EUR": 7.4444},
        "source": "mock-cache",
        "market_date": "2026-12-01",
        "updated_at": "2026-12-01 10:00:00",
        "fetched_ts": int(time.time()) - 99999,
        "live": True,
    }
    c_exp.execute(
        "INSERT INTO settings(k, v) VALUES(?, ?)",
        (quotation.FX_SETTING_KEY, json.dumps(expired_payload)),
    )
    quotation._fetch_fx_from_providers = lambda timeout=6.0: None
    try:
        stale_res = quotation.get_live_fx_rates(c_exp, force=False, allow_network=True)
        check(
            "fx offline expired cache returns stale cache",
            stale_res.get("ok") and stale_res.get("stale") and stale_res.get("cached") and not stale_res.get("live")
            and stale_res["rates_to_cny"]["USD"] == 6.8888,
            str(stale_res),
        )

        # 4. Offline fallback with empty cache -> returns FX_DEFAULT_RATES
        c_empty = make_db()
        dft_res = quotation.get_live_fx_rates(c_empty, force=False, allow_network=True)
        check(
            "fx offline empty cache returns default rates",
            dft_res.get("ok") and dft_res.get("stale") and not dft_res.get("cached") and not dft_res.get("live")
            and dft_res["rates_to_cny"]["USD"] == 7.1,
            str(dft_res),
        )
    finally:
        quotation._fetch_fx_from_providers = orig_fetch

    # 5. HTTP route handler checks (/api/quote/fx and /api/quote/overview fx_cache)
    c_api = make_db()
    c_api.execute(
        "CREATE TABLE IF NOT EXISTS customers (id INTEGER PRIMARY KEY, company_name TEXT, country TEXT, email TEXT, merged_into INTEGER, deleted_at TEXT)"
    )
    r_fx = quotation._handle_get(c_api, "/api/quote/fx", {"refresh": "0"})
    check("/api/quote/fx returns ok with rates_to_cny", bool(r_fx and r_fx.get("ok") and r_fx.get("rates_to_cny")), str(r_fx))
    r_ov = quotation._handle_get(c_api, "/api/quote/overview", {})
    check("/api/quote/overview exposes fx_cache", bool(r_ov and isinstance(r_ov.get("fx_cache"), dict) and r_ov["fx_cache"].get("rates_to_cny")))

    # 6. Sanity check _invert_cny_rates
    inv = quotation._invert_cny_rates({"USD": 0.1490, "EUR": 0.1396, "GBP": 0.1170})
    check("invert CNY->USD rate works", 6.7 <= inv["USD"] <= 6.75, str(inv["USD"]))
    check("invert derives AED and SAR", inv["AED"] > 1.5 and inv["SAR"] > 1.5, str(inv))

    # 7. Static CSS & JS checks
    css = (ROOT / "web" / "workbench_v7.css").read_text(encoding="utf-8")
    qjs = (ROOT / "web" / "quotation.js").read_text(encoding="utf-8")
    qtpl = (ROOT / "web" / "quote_template.js").read_text(encoding="utf-8")
    sjs = (ROOT / "web" / "steel_est.js").read_text(encoding="utf-8")
    sel_line = next((ln for ln in css.splitlines() if ln.startswith(".select,select.select{")), "")
    check(
        "css .select single-line clipping without duplicate arrow",
        bool(sel_line)
        and "white-space:nowrap" in sel_line
        and "overflow:hidden" in sel_line
        and "text-overflow:ellipsis" in sel_line
        and "line-height:normal" in sel_line
        and "appearance:none" not in sel_line
        and "data:image/svg+xml" not in css[css.find("/* ---------- 25."):],
        sel_line,
    )
    check("css .qt-fx-row and .qt-freight-row present", ".qt-fx-row" in css and ".qt-fx-btn" in css and ".qt-freight-row" in css)
    check("quotation.js has btnQtLiveFx & /api/quote/fx", "btnQtLiveFx" in qjs and "/api/quote/fx" in qjs)
    check("quotation.js persists selCoilIdx & selCoreIdx", "selCoilIdx" in qjs and "selCoreIdx" in qjs and "st.selCoilIdx = e.target.value" in qjs and "st.selCoreIdx = e.target.value" in qjs)
    check("quotation.js has 40HQ freight helpers & controls", "qtFreightCnt" in qjs and "freight_per_box" in qjs and "syncQuoteFreight" in qjs and "hydrateQuoteFreight" in qjs)
    check("quotation.js uses compact shortMap labels in qtCoatingSel", "shortMap[c.code] || c.short || c.label" in qjs)
    check("quote_template.js exports tdEstimate40HQCount & renders 40HQ freight", "tdEstimate40HQCount" in qtpl and "箱(40HQ)" in qtpl and "Ocean Freight (40HQ)" in qtpl)
    check("steel_est.js has btnStLiveFx & /api/quote/fx", "btnStLiveFx" in sjs and "/api/quote/fx" in sjs)

    # 8. Excel 40HQ freight formula & unit verification via openpyxl
    import io
    import openpyxl
    import quote_xlsx

    sample_q = {
        "quote_no": "QT-2026-FX1",
        "title": "40HQ Freight Test",
        "customer_name": "Acme Ltd",
        "incoterm": "CIF",
        "port": "Dar Es Salaam",
        "currency": "USD",
        "fx_rate": 6.7084,
        "freight_per_box": 3500,
        "freight_containers": 4,
        "freight_total": 14000,
        "install_meta": {"freight_per_box": 3500, "freight_containers": 4, "freight_containers_manual": True},
    }
    sample_items = [{
        "profile_code": "SW-PU-RW-1000",
        "profile_name": "聚氨酯侧封岩棉墙板",
        "panel_kind": "sandwich",
        "spec_summary": "100mm",
        "thickness_mm": 100,
        "core_thickness_mm": 100,
        "width_mm": 1000,
        "length_m": 6.0,
        "qty_sqm": 1000,
        "unit_cost_cny": 120,
        "unit_price_fx": 20.0,
        "subtotal_fx": 20000.0,
        "subtotal_cny": 134168.0,
        "weight_kg_m2": 18.0,
        "total_weight_kg": 18000.0,
    }]
    _, xbytes = quote_xlsx.build_formal_quote_xlsx(sample_q, sample_items, lang="zh", prefs={"includePackingRow": False})
    wb = openpyxl.load_workbook(io.BytesIO(xbytes), data_only=False)
    ws = wb.worksheets[0]
    found_freight = False
    for r in range(1, ws.max_row + 1):
        nm = str(ws.cell(r, 2).value or "")
        if "国际海运费 (40HQ)" in nm:
            found_freight = (
                str(ws.cell(r, 5).value) == "箱(40HQ)"
                and float(ws.cell(r, 6).value) == 4.0
                and float(ws.cell(r, 7).value) == 3500.0
                and str(ws.cell(r, 8).value) == f"=ROUND(F{r}*G{r},2)"
            )
            break
    check("excel zh renders 40HQ freight qty=4 x 3500 with ROUND formula", found_freight)

    _, xbytes_en = quote_xlsx.build_formal_quote_xlsx(sample_q, sample_items, lang="en", prefs={"includePackingRow": False})
    wb_en = openpyxl.load_workbook(io.BytesIO(xbytes_en), data_only=False)
    ws_en = wb_en.worksheets[0]
    found_freight_en = any(
        "Ocean Freight (40HQ)" in str(ws_en.cell(r, 2).value or "") and str(ws_en.cell(r, 5).value) == "40HQ"
        for r in range(1, ws_en.max_row + 1)
    )
    check("excel en renders 40HQ freight unit", found_freight_en)

    # 9. /api/quote/save computes freight_total from freight_per_box * freight_containers
    c_save = make_db()
    quotation.ensure(c_save)
    res_save = quotation._handle_post(
        c_save,
        "/api/quote/save",
        {
            "quote_no": "QT-2026-F40",
            "title": "Save 40HQ test",
            "currency": "USD",
            "fx_rate": 6.71,
            "target_margin": 0.14,
            "freight_per_box": 3200,
            "freight_containers": 3,
            "freight_containers_manual": True,
            "freight_container_type": "40HQ",
            "items": sample_items,
        },
        user={"username": "admin"},
    )
    check("/api/quote/save returns ok", bool(res_save.get("ok")), str(res_save))
    row_q = c_save.execute("SELECT freight_total, install_meta_json, total_fx FROM quotations WHERE id=?", (res_save["id"],)).fetchone()
    im_saved = json.loads(row_q["install_meta_json"] or "{}")
    check(
        "/api/quote/save persists 40HQ freight_total=9600 and meta",
        float(row_q["freight_total"]) == 9600.0
        and im_saved.get("freight_per_box") == 3200.0
        and im_saved.get("freight_containers") == 3
        and im_saved.get("freight_container_type") == "40HQ"
        and abs(float(row_q["total_fx"]) - 29600.0) < 0.01,
        f"freight={row_q['freight_total']}, total_fx={row_q['total_fx']}, meta={im_saved}",
    )

    # 10. Pre-filled steel pallet packing fee (¥4,500 / 40HQ) parity across JS / Excel / DB
    check(
        "quotation.js pre-fills DEFAULT_PALLET_PER_40HQ_CNY=4500 & btnQtPalletSaveDft",
        "DEFAULT_PALLET_PER_40HQ_CNY = 4500" in qjs
        and "loadDefaultPalletPerBox" in qjs
        and "btnQtPalletSaveDft" in qjs,
    )
    sample_q_pal = dict(sample_q, pallet_per_box=4500)
    _, xbytes_pal = quote_xlsx.build_formal_quote_xlsx(sample_q_pal, sample_items, lang="zh", prefs={"includePackingRow": True})
    wb_pal = openpyxl.load_workbook(io.BytesIO(xbytes_pal), data_only=False)
    ws_pal = wb_pal.worksheets[0]
    expected_up = round(4500.0 / 6.7084, 2)
    found_pal = False
    for r in range(1, ws_pal.max_row + 1):
        nm = str(ws_pal.cell(r, 2).value or "")
        if "钢托盘包装" in nm:
            found_pal = (
                str(ws_pal.cell(r, 5).value) == "柜"
                and float(ws_pal.cell(r, 6).value) == 4.0
                and abs(float(ws_pal.cell(r, 7).value) - expected_up) < 0.01
                and str(ws_pal.cell(r, 8).value) == f"=ROUND(F{r}*G{r},2)"
            )
            break
    check("excel zh renders pre-filled pallet 4 x 4500/fx with ROUND formula", found_pal)

    res_save_pal = quotation._handle_post(
        c_save,
        "/api/quote/save",
        {
            "quote_no": "QT-2026-P40",
            "title": "Save Pallet 40HQ test",
            "currency": "USD",
            "fx_rate": 6.71,
            "target_margin": 0.14,
            "freight_per_box": 0,
            "freight_containers": 3,
            "pallet_per_box": 4500,
            "items": sample_items,
        },
        user={"username": "admin"},
    )
    row_p = c_save.execute("SELECT pallet_fee_total, install_meta_json FROM quotations WHERE id=?", (res_save_pal["id"],)).fetchone()
    im_p = json.loads(row_p["install_meta_json"] or "{}")
    check(
        "/api/quote/save computes pallet_fee_total=13500 from 4500 x 3",
        float(row_p["pallet_fee_total"]) == 13500.0
        and im_p.get("pallet_per_box") == 4500.0
        and im_p.get("pallet_containers") == 3,
        f"pallet={row_p['pallet_fee_total']}, meta={im_p}",
    )

    print(f"ALL {passed} CHECKS PASSED")


if __name__ == "__main__":
    run()
