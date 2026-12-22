# -*- coding: utf-8 -*-
"""外贸工作台 Pro v7.2 · 快速报价单出口退税与双口径毛利核算自动化测试。"""
from __future__ import annotations

import io
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PASS = 0
FAIL = 0


def check(cond: bool, msg: str) -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [OK]   {msg}")
    else:
        FAIL += 1
        print(f"  [FAIL] {msg}")


def main() -> int:
    import core
    import quotation
    import quote_xlsx

    print("1. 板型默认退税率预置")
    check(quotation.default_item_rebate_rate("pu_edge_rockwool_1000", "sandwich_wall") == 0.13, "夹芯板默认 13% 出口退税")
    check(quotation.default_item_rebate_rate("earl_straight", "curtain") == 0.13, "幕墙板默认 13% 出口退税")
    check(quotation.default_item_rebate_rate("rebar_truss_std", "truss") == 0.13, "钢筋桁架板默认 13% 出口退税")
    check(quotation.default_item_rebate_rate("single_sheet_std", "single") == 0.0, "彩涂单板默认 0%（不退税）")
    check(quotation.default_item_rebate_rate("manual_fee", "") == 0.0, "手工费用项默认 0%")

    sample_items = [
        {
            "profile_code": "PU-RW-100",
            "profile_name": "聚氨酯封边岩棉板 100mm",
            "formula_code": "pu_edge_rockwool_1000",
            "panel_kind": "sandwich_wall",
            "qty_sqm": 1000,
            "unit_cost_cny": 113.0,
            "unit_price_fx": 20.0,
            "weight_kg_m2": 16.0,
            "total_weight_kg": 16000.0,
            "subtotal_fx": 20000.0,
            "subtotal_cny": 142000.0,
        },
        {
            "profile_code": "DW-19",
            "profile_name": "压型单板 DW-19",
            "formula_code": "single_sheet_std",
            "panel_kind": "single",
            "qty_sqm": 1000,
            "unit_cost_cny": 45.0,
            "unit_price_fx": 8.0,
            "weight_kg_m2": 4.5,
            "total_weight_kg": 4500.0,
            "subtotal_fx": 8000.0,
            "subtotal_cny": 56800.0,
        },
    ]

    print("2. 外贸企业免退税核算（含不退税单板增值税及 12% 附加）")
    r_trade = quotation.calc_quote_tax_rebate(sample_items, "USD", 7.1, {
        "enabled": True,
        "enterprise_type": "trade",
        "vat_rate": 0.13,
        "surcharge_rate": 0.12,
        "rate_mode": "auto",
    })
    check(r_trade["enabled"] is True and r_trade["enterprise_type"] == "trade", "返回外贸企业免退税口径")
    # 夹芯板成本 113000 / 1.13 * 0.13 = 13000.00
    check(abs(r_trade["rebate_total_cny"] - 13000.0) < 0.05, f"夹芯板预计退税 = ¥13,000 (实得 {r_trade['rebate_total_cny']})")
    # 单板利润 = 56800 - 45000 = 11800, VAT = 11800 / 1.13 * 0.13 = 1357.52, surcharge = 162.90
    check(abs(r_trade["vat_total_cny"] - 1357.52) < 0.1, f"不退税单板增值税 = ¥1,357.52 (实得 {r_trade['vat_total_cny']})")
    check(abs(r_trade["surcharge_total_cny"] - 162.90) < 0.1, f"不退税附加税 = ¥162.90 (实得 {r_trade['surcharge_total_cny']})")
    check(r_trade["profit_with_rebate_cny"] > r_trade["profit_no_rebate_cny"], "含退税财务毛利高于不含退税毛利")

    print("3. 生产企业免抵退与 9% / 0% 统一模式")
    r_fac = quotation.calc_quote_tax_rebate(sample_items[:1], "USD", 7.1, {
        "enabled": True,
        "enterprise_type": "factory",
        "vat_rate": 0.13,
        "rate_mode": "9",
    })
    expected_fac_reb = round(142000.0 * 0.09, 2)
    check(abs(r_fac["rebate_total_cny"] - expected_fac_reb) < 0.05, f"生产企业 9% 退税按货值计 = ¥{expected_fac_reb} (实得 {r_fac['rebate_total_cny']})")

    r_cny = quotation.calc_quote_tax_rebate(sample_items, "CNY", 1.0, {"enabled": True})
    check(r_cny["enabled"] is False and r_cny["rebate_total_cny"] == 0.0, "CNY 人民币内销自动关闭出口退税")

    print("4. /api/quote/calc_tax 与 /api/quote/save 持久化")
    core.init_db()
    c = core.connect()
    try:
        quotation.ensure(c)
        api_res = quotation._handle_post(c, "/api/quote/calc_tax", {
            "items": sample_items,
            "currency": "USD",
            "fx_rate": 7.1,
            "tax_rebate": {"enabled": True, "enterprise_type": "trade", "rate_mode": "auto"},
        })
        check(api_res.get("ok") and abs(api_res.get("rebate_total_cny", 0) - 13000.0) < 0.05, "POST /api/quote/calc_tax 返回精确退税金额")

        save_res = quotation._handle_post(c, "/api/quote/save", {
            "quote_no": "QT-TAX-TEST",
            "title": "退税持久化测试",
            "customer_name": "Tax Test Co",
            "currency": "USD",
            "fx_rate": 7.1,
            "target_margin": 0.14,
            "items": sample_items,
            "tax_rebate": {"enabled": True, "enterprise_type": "factory", "vat_rate": 0.13, "rate_mode": "auto", "pass_to_price": True},
        }, user={"username": "tester", "role": "admin"})
        check(save_res.get("ok") is True, "保存带退税配置的报价单成功")
        qid = save_res["id"]
        det = quotation._handle_get(c, "/api/quote/detail", {"id": str(qid)})
        im = (det.get("quotation") or {}).get("install_meta") or {}
        if isinstance(im, str):
            im = json.loads(im)
        elif not im:
            im = json.loads((det.get("quotation") or {}).get("install_meta_json") or "{}")
        check(
            isinstance(im.get("tax_rebate"), dict)
            and im["tax_rebate"].get("enterprise_type") == "factory"
            and im["tax_rebate"].get("pass_to_price") is True
            and isinstance(im.get("tax_rebate_summary"), dict),
            "install_meta_json 持久化保存 tax_rebate 与测算汇总",
        )
        # 清理测试记录
        c.execute("DELETE FROM quotation_items WHERE quotation_id=?", (qid,))
        c.execute("DELETE FROM quotations WHERE id=?", (qid,))
        c.commit()
    finally:
        c.close()

    print("5. Excel 导出隔离校验（Sheet 4 含退税公式，Sheet 1 绝无内部退税/成本泄露）")
    _, xbytes = quote_xlsx.build_formal_quote_xlsx(
        {
            "quote_no": "QT-TAX-XLSX",
            "customer_name": "Export Client",
            "currency": "USD",
            "fx_rate": 7.1,
            "tax_rebate": {"enabled": True, "enterprise_type": "trade", "vat_rate": 0.13, "rate_mode": "auto"},
        },
        sample_items,
        lang="zh",
    )
    with zipfile.ZipFile(io.BytesIO(xbytes)) as xz:
        s1_xml = xz.read("xl/worksheets/sheet1.xml").decode("utf-8", errors="replace")
        s4_xml = xz.read("xl/worksheets/sheet4.xml").decode("utf-8", errors="replace")
    check("预计退税" not in s1_xml and "不退税税负" not in s1_xml and "含税成本" not in s1_xml, "Sheet 1 客户正式报价单零内部退税与成本信息泄露")
    check("预计退税(CNY)" in s4_xml and "含退税毛利率" in s4_xml and "SUM(N" in s4_xml and "SUM(O" in s4_xml, "Sheet 4 内部核算表含退税列与动态公式")
    check("预计出口退税合计 (CNY)" in s4_xml and "含退税财务总毛利 (CNY)" in s4_xml, "Sheet 4 底部汇总含预计退税与双口径财务毛利")

    print(f"\n总计：通过 {PASS} 项，失败 {FAIL} 项")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
