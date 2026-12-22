# -*- coding: utf-8 -*-
"""外贸工作台 Pro v7.0 · 可编辑 Excel 报价单与三页式 PDF 版式 1:1 对齐校验。"""
from __future__ import annotations

import io
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import openpyxl  # noqa: E402
import quote_xlsx  # noqa: E402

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
    head = {
        "quote_no": "QT-2026-901",
        "title": "坦桑尼亚厂房围护项目",
        "customer_name": "Acme Steel Ltd",
        "incoterm": "FOB",
        "port": "Tianjin / Xingang",
        "currency": "USD",
        "fx_rate": 7.1,
        "valid_days": 15,
    }
    items = [
        {
            "profile_code": "SW-PU-RW-1000",
            "profile_name": "聚氨酯侧封岩棉屋面板",
            "panel_kind": "sandwich",
            "core_thickness_mm": 100,
            "thickness_mm": 0.5,
            "width_mm": 1000,
            "length_m": 10.0,
            "coating_spec": "AZ150 · PVDF 氟碳 (25μm)",
            "coating_surcharge_ton": 1650,
            "qty_sqm": 1200,
            "unit_cost_cny": 172.5,
            "unit_price_fx": 28.5,
            "weight_kg_m2": 23.67,
            "params": {"outer_t": 0.5, "inner_t": 0.5, "core_t": 100, "core_density": 120, "coating_spec": "AZ150 · PVDF 氟碳 (25μm)", "coating_surcharge_ton": 1650},
        },
        {
            "profile_code": "SW-PURE-RW-1000",
            "profile_name": "纯芯材岩棉板 (纯岩棉墙面 · 外板纯平)",
            "panel_kind": "sandwich",
            "core_thickness_mm": 100,
            "thickness_mm": 0.5,
            "width_mm": 1000,
            "length_m": 10.0,
            "coating_spec": "AZ100 · PE (20/5μm)",
            "coating_surcharge_ton": 0,
            "qty_sqm": 600,
            "unit_cost_cny": 135.0,
            "unit_price_fx": 22.1,
            "weight_kg_m2": 21.0,
            "params": {"outer_t": 0.5, "inner_t": 0.5, "core_t": 100, "core_density": 120},
        },
    ]

    print("1. 中文正式版 4-Sheet 工作簿 openpyxl 解析与 XML 完整性")
    fn_zh, raw_zh = quote_xlsx.build_formal_quote_xlsx(head, items, prefs={"includePackingRow": True, "packFeeCny": 4500}, lang="zh")
    check(fn_zh.endswith(".xlsx") and len(raw_zh) > 10000, f"生成有效中文 .xlsx ({fn_zh}, {len(raw_zh)} bytes)")
    with zipfile.ZipFile(io.BytesIO(raw_zh)) as zf:
        names = set(zf.namelist())
        for nm in names:
            if nm.endswith(".xml") or nm.endswith(".rels"):
                ET.fromstring(zf.read(nm))
        s1_xml = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
        s3_xml = zf.read("xl/worksheets/sheet3.xml").decode("utf-8")
        drw1 = zf.read("xl/drawings/drawing1.xml").decode("utf-8")
        check("showGridLines=\"0\"" in s1_xml, "Sheet 1 关闭网格线呈白纸印刷感")
        check("oneCellAnchor" in drw1 and "DUOWEI Logo" in drw1, "Sheet 1 使用 oneCellAnchor 等比嵌入 DUOWEI Logo")
        check("orientation=\"landscape\"" in s3_xml, "Sheet 3（40HQ装柜方案）为 A4 横版")
        check("xl/drawings/drawing2.xml" in names and "xl/media/image2.png" in names, "Sheet 2 嵌入真实板型 3D 渲染 PNG 图片")
        check("163A70" in zf.read("xl/styles.xml").decode("utf-8"), "样式表采用与 PDF 一致的 #163A70 深海军蓝主色")

    wb = openpyxl.load_workbook(io.BytesIO(raw_zh), data_only=False)
    check(wb.sheetnames == ["正式报价单", "附页1-板型图", "附页2-40HQ装柜方案", "成本与毛利核算"], f"4 个工作表命名正确: {wb.sheetnames}")
    ws1 = wb["正式报价单"]
    flat1 = "\n".join(str(cell.value or "") for row in ws1.iter_rows() for cell in row)
    check("Building No. 4" in flat1 and "岩棉夹芯板报价单" in flat1, "Sheet 1 含企业地址与 PDF 同款动态主标题")
    check("外板：0.5 mm 彩涂钢板" in flat1 and "芯材：岩棉 120 kg/m³" in flat1, "Sheet 1 夹芯板使用 4 行结构化规格")
    check("一、屋面板" in flat1 and "二、墙面板" in flat1 and "三、包装与交付" in flat1, "Sheet 1 分项顺排不跳号")
    check("钢托盘包装" in flat1 and "按 40HQ 混装方案计费" in flat1, "Sheet 1 自动按 40HQ 混装方案计入钢托盘包装行")
    check("7. 板材 3D 渲染图与详细技术参数见" in flat1 and "报价备注" in flat1, "Sheet 1 含完整 7 条编号报价备注")
    check("=ROUND(" in flat1 and "=SUM(" in flat1, "Sheet 1 保留可编辑 ROUND/SUM 动态公式")

    ws3 = wb["附页2-40HQ装柜方案"]
    flat3 = "\n".join(str(cell.value or "") for row in ws3.iter_rows() for cell in row)
    check("一、装柜清单" in flat3 and "12032×2340×2597" in flat3 and "QT-2026-901-ZG-01" in flat3, "Sheet 3 含装柜清单、5 条说明与图框图号")

    print("2. English Export Formal 4-Sheet 工作簿验证")
    _, raw_en = quote_xlsx.build_formal_quote_xlsx(head, items, prefs={"includePackingRow": True, "packFeeCny": 4500}, lang="en")
    wb_en = openpyxl.load_workbook(io.BytesIO(raw_en), data_only=False)
    check(wb_en.sheetnames == ["Quotation", "Profile Drawings", "40HQ Loading Plan", "Cost & Margin"], f"英文版 4 个工作表命名正确: {wb_en.sheetnames}")
    flat_en = "\n".join(str(cell.value or "") for row in wb_en["Quotation"].iter_rows() for cell in row)
    check("PROJECT QUOTATION" in flat_en and "Grand Total (USD)" in flat_en and "Remarks" in flat_en, "英文版表头、总计与备注完整对齐 PDF")

    print(f"\n汇总：PASS={PASS}, FAIL={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
