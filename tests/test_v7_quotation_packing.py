# -*- coding: utf-8 -*-
"""外贸工作台 v7.0：自动报价、公式配置、版型库、原料矩阵、安装指导费与装箱模块测试。"""
import base64
import io
import json
import sys
import tempfile
import zipfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

import core  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="crm_v7_qt_test_"))
core.DB_PATH = TMP / "t.db"
core.DATA = TMP
core.CONFIG_PATH = TMP / "config.json"

import framework  # noqa: E402
import quotation  # noqa: E402
import packing  # noqa: E402
import xlsx  # noqa: E402

PASS, FAIL = [], []


def check(name, ok, extra=None):
    (PASS if ok else FAIL).append(name)
    print(("  [OK]   " if ok else "  [FAIL] ") + name + ("" if ok else "  -> " + repr(extra)))


core.init_db()
c = core.connect()
framework.register_builtins()
framework.ensure_all(c)
c.commit()

print("1. 报价公式精准度验证（对齐 Excel 附件）")
r1 = quotation.calculate_item(c, {"profile_code": "SS-01-DW-19", "qty_sqm": 1000, "fx_rate": 7.0, "target_margin": 0.0, "params": {"thickness": 0.5}})
check("DW-19 0.5mm 彩钢板单价=38.48、单重=5.03", abs(r1["unit_cost_cny"] - 38.48) < 0.02 and abs(r1["weight_kg_m2"] - 5.03) < 0.02, r1)

r2 = quotation.calculate_item(c, {"profile_code": "SW-PU-RW-1000", "qty_sqm": 1200, "fx_rate": 7.0, "target_margin": 0.0})
check("聚氨酯侧封岩棉板 100mm 单价=165.50、单重=23.67", abs(r2["unit_cost_cny"] - 165.50) < 0.02 and abs(r2["weight_kg_m2"] - 23.67) < 0.02, r2)

r3 = quotation.calculate_item(c, {"profile_code": "SW-PU-NONSTD", "qty_sqm": 1200, "fx_rate": 7.0, "target_margin": 0.0})
check("聚氨酯侧封非标 800mm 50mm 单价=167.48", abs(r3["unit_cost_cny"] - 167.48) < 0.02, r3)

r4 = quotation.calculate_item(c, {"profile_code": "SW-PURE-RW-1000", "qty_sqm": 1200, "fx_rate": 7.0, "target_margin": 0.0})
check("纯芯材岩棉板 200mm 单价=155.09、单重=32.91", abs(r4["unit_cost_cny"] - 155.09) < 0.02 and abs(r4["weight_kg_m2"] - 32.91) < 0.02, r4)

r5 = quotation.calculate_item(c, {"profile_code": "SW-PIR-1000", "qty_sqm": 1200, "fx_rate": 7.0, "target_margin": 0.0})
check("PIR 夹芯板 125mm 单价=147.59、单重=13.40", abs(r5["unit_cost_cny"] - 147.59) < 0.02 and abs(r5["weight_kg_m2"] - 13.40) < 0.02, r5)

r6 = quotation.calculate_item(c, {"profile_code": "SW-SY-PU", "qty_sqm": 1200, "fx_rate": 7.0, "target_margin": 0.0})
check("沈阳 PU 隐钉板 50mm 单价=114.98", abs(r6["unit_cost_cny"] - 114.98) < 0.02, r6)

r7 = quotation.calculate_item(c, {"profile_code": "SW-SY-PIR", "qty_sqm": 1200, "fx_rate": 7.0, "target_margin": 0.0})
check("沈阳 PIR 隐钉板 50mm 单价=153.40", abs(r7["unit_cost_cny"] - 153.40) < 0.02, r7)

r8 = quotation.calculate_item(c, {"profile_code": "MU-EARL-STR", "qty_sqm": 500, "fx_rate": 7.0, "target_margin": 0.0})
check("直板伯爵板 0.6mm 平米报价=85.74", abs(r8["unit_cost_cny"] - 85.74) < 0.02, r8)

r9 = quotation.calculate_item(c, {"profile_code": "MU-EARL-DIA", "qty_sqm": 500, "fx_rate": 7.0, "target_margin": 0.0})
check("菱形伯爵板系统合计=307.77", abs(r9["unit_cost_cny"] - 307.77) < 0.02, r9)

r_small = quotation.calculate_item(c, {"profile_code": "SW-PU-RW-1000", "qty_sqm": 500, "fx_rate": 7.0, "target_margin": 0.0})
check("小于 1000㎡ 夹芯板触发 ¥3,000 小单开机费与提醒", r_small["small_order_fee_cny"] == 3000.0 and len(r_small["warnings"]) > 0, r_small)

m_pu = quotation.calculate_matrix(c, {"group": "pu_edge", "sub_kind": "rockwool", "qty_sqm": 800, "fx_rate": 7.0, "target_margin": 0.0})
check("矩阵接口：聚氨酯侧封板返回5种面饰价格(+0/+2/+2/+15/+5)与开机费提醒",
      m_pu["ok"] and len(m_pu["cells"]) == 5 and m_pu["small_order_fee_cny"] == 3000.0 and
      abs(m_pu["cells"][0]["unit_cost_cny"] - 165.50) < 0.02 and
      abs(m_pu["cells"][3]["unit_cost_cny"] - 180.50) < 0.02 and
      abs(m_pu["cells"][4]["unit_cost_cny"] - 170.50) < 0.02, m_pu)

m_ns = quotation.calculate_matrix(c, {"group": "nonstd", "qty_sqm": 1200, "fx_rate": 7.0, "target_margin": 0.0})
check("矩阵接口：非标多产线一次返回3条线×4种工艺共12格价格",
      m_ns["ok"] and len(m_ns["cells"]) == 12 and m_ns["cells"][0]["group_line"] == "天津2号线", m_ns)

m_single = quotation.calculate_matrix(c, {"group": "single", "profile_code": "SS-01-DW-19", "qty_sqm": 1000, "fx_rate": 7.0, "target_margin": 0.0})
m_pure = quotation.calculate_matrix(c, {"group": "pure_core", "sub_kind": "rockwool", "qty_sqm": 1200, "fx_rate": 7.0, "target_margin": 0.0})
m_pir = quotation.calculate_matrix(c, {"group": "pir", "qty_sqm": 1200, "fx_rate": 7.0, "target_margin": 0.0})
m_sy = quotation.calculate_matrix(c, {"group": "sy_pu_pir", "sub_kind": "pu", "qty_sqm": 1200, "fx_rate": 7.0, "target_margin": 0.0})
m_earl = quotation.calculate_matrix(c, {"group": "earl", "sub_kind": "straight", "qty_sqm": 500, "fx_rate": 7.0, "target_margin": 0.0})
m_truss = quotation.calculate_matrix(c, {"group": "truss", "system": "576V", "model": "TD1-70", "qty_sqm": 1000, "length_m": 4.0, "auto_surcharge": True, "fx_rate": 7.0, "target_margin": 0.0})
check("矩阵接口：单板/纯芯材/PIR/沈阳/伯爵/桁架全8大组返回正常",
      len(m_single["cells"]) == 4 and len(m_pure["cells"]) == 5 and len(m_pir["cells"]) == 4 and
      len(m_sy["cells"]) == 4 and len(m_earl["cells"]) == 3 and len(m_truss["cells"]) >= 3 and len(m_truss["warnings"]) >= 1,
      (len(m_single["cells"]), len(m_truss["cells"])))

inst = quotation.calculate_install_fee({"people": 1, "days": 30, "fx_rate": 6.7, "margin": 0.14})
check("安装指导费（华为津巴布韦30天）一次$6,595、人天$203、总计$12,685",
      inst["one_time_quote_usd"] == 6595 and inst["daily_rate_usd"] == 203 and inst["total_quote_usd"] == 12685, inst)

print("2. 安全公式沙盒与自定义公式 CRUD")
bad_ok = True
for bad_expr in ("__import__('os').system('echo x')", "(lambda x: x)(1)", "open('a').read()", "[x for x in [1,2]]"):
    try:
        quotation.safe_eval_expr(bad_expr, {"x": 1})
        bad_ok = False
    except Exception:
        pass
check("AST 沙盒拦截恶意表达式", bad_ok)

fs = quotation._handle_post(c, "/api/quote/formula/save", {
    "code": "custom_test_f",
    "name": "自定义彩钢测试公式",
    "category": "自定义",
    "output_unit": "元/㎡",
    "expr": "steel_price * thickness * 7.85 / 1000 + IF(thickness >= 0.7, 3, 1.5)",
    "weight_expr": "thickness * 7.85",
    "vars": [{"key": "thickness", "default": 0.7}, {"key": "steel_price", "default": 6000}],
    "lookups": {},
})
check("自定义公式保存并通过校验", fs["ok"], fs)
ft = quotation._handle_post(c, "/api/quote/formula/test", {"formula": {"code": "custom_test_f", "expr": "steel_price * thickness * 7.85 / 1000 + IF(thickness >= 0.7, 3, 1.5)", "weight_expr": "thickness * 7.85", "vars": [{"key": "thickness", "default": 0.7}, {"key": "steel_price", "default": 6000}]}})
check("公式沙盒试算结果正确", ft["ok"] and abs(ft["unit_cost_cny"] - 35.97) < 0.02, ft)

print("3. 版型库、原料库、导入与报价单导出")
ov = quotation._handle_get(c, "/api/quote/overview", {})
check("预置版型>=48个、公式>=11套、原料>=360条",
      ov["counts"]["profiles"] >= 48 and ov["counts"]["formulas"] >= 11 and ov["counts"]["materials"] >= 360, ov["counts"])

imp = quotation._handle_post(c, "/api/quote/profiles/import", {
    "csv_text": "code,name,category,material,uncoiled_width_mm,effective_width_mm,default_thickness,default_steel_price,default_process_fee\nIMP-900,导入测试900型,墙面板,彩钢板,1000,900,0.5,6200,1.5\n"
})
check("CSV 批量导入版型成功", imp["ok"] and imp["imported"] == 1, imp)

# 构造一份真实 .xlsx 上传导入测试
xb = xlsx.build_xlsx([{"name": "版型", "columns": [("版型编码", 12), ("名称", 18), ("默认厚(mm)", 10)], "rows": [["XLS-01", "表格导入板", 0.6]]}])
imp_x = quotation._handle_post(c, "/api/quote/profiles/import", {"data_base64": base64.b64encode(xb).decode()})
check("OOXML .xlsx 上传导入版型成功", imp_x["ok"] and imp_x["imported"] == 1, imp_x)

qs = quotation._handle_post(c, "/api/quote/save", {
    "title": "测试客户项目报价",
    "customer_name": "Sample Steel Buyer",
    "fx_rate": 7.0,
    "items": [r2],
    "install_fee_usd": 12685,
})
check("保存自动报价单并计算总价", qs["ok"] and qs["total_fx"] > 0, qs)
qexp = quotation._handle_get(c, "/api/quote/export.xlsx", {"id": qs["id"]})
with zipfile.ZipFile(io.BytesIO(qexp["data"]), "r") as zf:
    check("报价单导出合法 OOXML xlsx", "xl/workbook.xml" in zf.namelist())

print("4. 集装箱装箱核算与导出（对齐《板材包装》& 20t 限重）")
pk1 = packing.calculate_packing(c, {
    "container_code": "40HQ", "weight_limit_kg": 20000, "pallet_fee_cny": 4000,
    "items": [{"profile_code": "W50", "name": "50mm岩棉墙板", "kind": "sandwich_wall", "thickness_mm": 50, "width_mm": 1000, "length_m": 10.0, "qty_sqm": 960, "weight_kg_m2": 13.5}],
})
check("50mm 夹芯墙板：48块/包、960㎡/柜、4.17元/㎡、需1柜",
      pk1["containers_needed"] == 1 and pk1["items"][0]["pcs_per_bundle"] == 48 and pk1["items"][0]["vol_cap_sqm"] == 960 and abs(pk1["items"][0]["fee_per_sqm"] - 4.1667) < 0.01, pk1)

pk2 = packing.calculate_packing(c, {
    "container_code": "40HQ", "weight_limit_kg": 20000, "pallet_fee_cny": 4000,
    "items": [
        {"profile_code": "R100", "name": "100mm屋面瓦楞板", "kind": "sandwich_roof", "thickness_mm": 100, "width_mm": 1000, "length_m": 10.0, "qty_sqm": 400, "weight_kg_m2": 19.0},
        {"profile_code": "OTW1000", "name": "OTW1000压筋 0.5mm", "kind": "single_weight_20t", "thickness_mm": 0.5, "width_mm": 1000, "length_m": 10.0, "qty_sqm": 4246, "weight_kg_m2": 4.71},
    ],
})
check("100mm 屋面(20块/包,400㎡/柜) + OTW1000(4246㎡/柜) = 需2柜",
      pk2["containers_needed"] == 2 and pk2["items"][0]["pcs_per_bundle"] == 20 and pk2["items"][0]["vol_cap_sqm"] == 400 and abs(pk2["items"][1]["container_cap_sqm"] - 4246.28) < 1.0, pk2)

pks = packing._handle_post(c, "/api/packing/plan/save", {
    "title": "混合配柜保存测试", "container_code": "40HQ", "weight_limit_kg": 20000, "pallet_fee_cny": 4000,
    "items": [{"name": "50mm墙板", "kind": "sandwich_wall", "thickness_mm": 50, "width_mm": 1000, "length_m": 10.0, "qty_sqm": 1920, "weight_kg_m2": 13.5}],
})
check("保存装箱方案（1920㎡ = 2柜）", pks["ok"] and pks["result"]["containers_needed"] == 2, pks)
pexp = packing._handle_get(c, "/api/packing/export.xlsx", {"id": pks["id"]})
with zipfile.ZipFile(io.BytesIO(pexp["data"]), "r") as zf:
    check("装箱方案导出合法 OOXML xlsx", "xl/workbook.xml" in zf.namelist())

c.close()
print("\n通过 %d 项，失败 %d 项" % (len(PASS), len(FAIL)))
sys.exit(1 if FAIL else 0)
