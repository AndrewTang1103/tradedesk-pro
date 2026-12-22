# -*- coding: utf-8 -*-
"""外贸工作台 v7.3：真实 3D 集装箱布局与重心、可编辑正式 Excel（含公式与 Logo）、涂层价格构成自动化测试。"""
import io
import json
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

TMP = Path(tempfile.mkdtemp(prefix="crm_v7_c3d_xlsx_test_"))
import core  # noqa: E402

core.DB_PATH = TMP / "t.db"
core.DATA = TMP
core.CONFIG_PATH = TMP / "config.json"

import app  # noqa: E402
import accounts  # noqa: E402
import framework  # noqa: E402
import packing  # noqa: E402
import quotation  # noqa: E402
import quote_xlsx  # noqa: E402

PASS, FAIL = [], []


def check(name, ok, extra=None):
    (PASS if ok else FAIL).append(name)
    print(("  [OK]   " if ok else "  [FAIL] ") + name + ("" if ok else "  -> " + repr(extra)))


core.init_db()
c = core.connect()
framework.register_builtins()
framework.ensure_all(c)
c.commit()
accounts.reset_cache()

print("1. 官方蓝色 DUOWEI Logo 资源校验")
for lp in (BASE / "assets" / "duowei_logo.png", BASE / "web" / "duowei_logo.png"):
    raw = lp.read_bytes() if lp.exists() else b""
    check(f"{lp.relative_to(BASE)} 存在且为合法 PNG", lp.exists() and raw.startswith(b"\x89PNG") and len(raw) > 2000, len(raw))

print("2. 涂层定价算法校验 (PE / SMP / HDP / PVDF)")
check("PE_STD 0.5mm 涂层加价 = 0", quotation._coating_surcharge_ton("PE_STD", 0.5)[0] == 0.0)
check("SMP 0.5mm 涂层加价 = 290 元/t", quotation._coating_surcharge_ton("SMP", 0.5)[0] == 290.0)
check("HDP 0.5mm 涂层加价 = 320 元/t", quotation._coating_surcharge_ton("HDP", 0.5)[0] == 320.0)
check("PVDF 0.5mm 涂层加价 = 1350 元/t", quotation._coating_surcharge_ton("PVDF", 0.5)[0] == 1350.0)

m_pe = quotation.calculate_matrix(c, {"group": "single", "profile_code": "SS-01-DW-19", "coating_code": "PE_STD", "substrate_code": "AZ100", "qty_sqm": 1000, "fx_rate": 7.1, "target_margin": 0.14})
m_pvdf = quotation.calculate_matrix(c, {"group": "single", "profile_code": "SS-01-DW-19", "coating_code": "PVDF", "substrate_code": "AZ150", "qty_sqm": 1000, "fx_rate": 7.1, "target_margin": 0.14})
c_pe0 = m_pe["cells"][0]
c_pv0 = m_pvdf["cells"][0]
check("PVDF 涂层矩阵成本显著高于 PE_STD 并回传涂层字段",
      c_pv0["unit_cost_cny"] > c_pe0["unit_cost_cny"] + 4.0 and
      c_pv0["paint_surcharge_ton"] == 1350.0 and
      c_pv0["substrate_surcharge_ton"] == 300.0 and
      c_pv0["coating_surcharge_ton"] == 1650.0 and
      "AZ150" in c_pv0["coating_spec"] and "PVDF" in c_pv0["coating_spec"],
      (c_pe0["unit_cost_cny"], c_pv0["unit_cost_cny"], c_pv0.get("coating_spec")))

print("3. 可编辑正式 Excel 报价单 (.xlsx · 含动态公式与 Logo)")
fname, xlsx_bytes = quote_xlsx.build_formal_quote_xlsx(
    {
        "quote_no": "QT-2026-888",
        "title": "测试项目报价",
        "customer_name": "Acme Steel Ltd",
        "incoterm": "FOB",
        "port": "Tianjin",
        "currency": "USD",
        "fx_rate": 7.1,
        "total_fx": 12500.0,
    },
    [
        {
            "profile_code": "SW-PU-RW-1000",
            "profile_name": "聚氨酯侧封岩棉屋面板",
            "panel_kind": "sandwich",
            "spec_summary": "100mm 岩棉 · 1000mm 有效宽",
            "coating_spec": "AZ150 · PVDF 氟碳 (25μm)",
            "coating_surcharge_ton": 1350,
            "qty_sqm": 1200,
            "unit_cost_cny": 172.5,
            "unit_price_fx": 28.5,
            "weight_kg_m2": 23.67,
            "params": {"coating_spec": "AZ150 · PVDF 氟碳 (25μm)", "coating_surcharge_ton": 1350},
        }
    ],
)
with zipfile.ZipFile(io.BytesIO(xlsx_bytes), "r") as zf:
    names = set(zf.namelist())
    s1 = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
    s2 = zf.read("xl/worksheets/sheet2.xml").decode("utf-8")
    drw = zf.read("xl/drawings/drawing1.xml").decode("utf-8") if "xl/drawings/drawing1.xml" in names else ""
    # Parse critical XML files to ensure strict well-formedness
    for xname in ("[Content_Types].xml", "xl/workbook.xml", "xl/styles.xml", "xl/worksheets/sheet1.xml", "xl/worksheets/sheet2.xml", "xl/worksheets/sheet3.xml", "xl/drawings/drawing1.xml"):
        ET.fromstring(zf.read(xname))
    check(".xlsx 嵌入真实 PNG Logo、3 张表及动态 ROUND/SUM 公式且保留 PVDF 涂层列",
          fname.endswith(".xlsx") and
          "xl/media/image1.png" in names and
          "xl/drawings/drawing1.xml" in names and
          "<f>ROUND(" in s1 and "<f>SUM(" in s1 and
          "PVDF" in s1 and "PVDF" in s2 and "DUOWEI Logo" in drw,
          sorted(names))

print("4. 3D 集装箱 Extreme-Point 布局与重心平衡校验")
pk = packing.calculate_packing(c, {
    "container_code": "40HQ",
    "items": [
        {"profile_code": "SW-PU-RW-1000", "name": "聚氨酯侧封岩棉板", "kind": "sandwich_wall", "thickness_mm": 100, "width_mm": 1000, "length_m": 10.0, "qty_sqm": 960, "weight_kg_m2": 23.67},
        {"profile_code": "SS-01-DW-19", "name": "屋面板 DW-19", "kind": "single_fixed_2200", "thickness_mm": 0.5, "width_mm": 468, "length_m": 5.0, "qty_sqm": 1200, "weight_kg_m2": 5.03},
    ],
})
b1 = pk["containers"][0]
pls = b1.get("placements") or []
cog = b1.get("cog") or {}
spec = pk["container"]
bounds_ok = all(
    0 <= p["x_mm"] and p["x_mm"] + p["dx_mm"] <= spec["inner_len_mm"] + 1 and
    0 <= p["z_mm"] and p["z_mm"] + p["dz_mm"] <= spec["inner_w_mm"] + 1 and
    0 <= p["y_mm"] and p["y_mm"] + p["dy_mm"] <= spec["inner_h_mm"] + 1
    for p in pls
)
check("packing 3D 布局包件全部位于柜内边界且输出重心校验对象",
      len(pls) >= 2 and bounds_ok and "balanced" in cog and "long_offset_pct" in cog and "lat_offset_pct" in cog,
      (len(pls), cog))

print("5. 隔离 HTTP 接口回归 (/static/duowei_logo.png, export_formal.xlsx, packing/calculate, matrix)")
PORT = 8857
sys.argv = ["app.py", str(PORT)]
threading.Thread(target=lambda: app.main(open_browser=False), daemon=True).start()
time.sleep(1.8)


def http_req(path, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=data)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    try:
        r = urllib.request.urlopen(req, timeout=15)
        return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


st_lg, raw_lg = http_req("/static/duowei_logo.png")
check("HTTP GET /static/duowei_logo.png = 200 且返回 PNG", st_lg == 200 and raw_lg.startswith(b"\x89PNG"), (st_lg, len(raw_lg)))

st_fx, raw_fx = http_req("/api/quote/export_formal.xlsx", {
    "quotation": {"quote_no": "QT-HTTP-01", "currency": "USD", "fx_rate": 7.1, "total_fx": 28500},
    "items": [{"profile_code": "SW-PU-RW-1000", "profile_name": "岩棉板", "panel_kind": "sandwich", "coating_spec": "AZ150 · PVDF", "qty_sqm": 1000, "unit_price_fx": 28.5, "weight_kg_m2": 22.0}],
})
check("HTTP POST /api/quote/export_formal.xlsx = 200 且返回有效 OOXML zip", st_fx == 200 and raw_fx.startswith(b"PK") and len(raw_fx) > 4000, (st_fx, len(raw_fx)))

st_pk, raw_pk = http_req("/api/packing/calculate", {
    "container_code": "40HQ",
    "items": [{"profile_code": "SW-PU-RW-1000", "name": "岩棉板", "kind": "sandwich_wall", "thickness_mm": 100, "width_mm": 1000, "length_m": 10.0, "qty_sqm": 960, "weight_kg_m2": 23.67}],
})
pk_res = json.loads(raw_pk.decode("utf-8"))
check("HTTP POST /api/packing/calculate = 200 且含 3D placements 与 cog",
      st_pk == 200 and pk_res.get("ok") and len(pk_res["containers"][0].get("placements") or []) >= 1 and "cog" in pk_res["containers"][0], st_pk)

st_mx, raw_mx = http_req("/api/quote/matrix", {"group": "single", "profile_code": "SS-01-DW-19", "coating_code": "PVDF", "substrate_code": "AZ150", "qty_sqm": 1000})
mx_res = json.loads(raw_mx.decode("utf-8"))
check("HTTP POST /api/quote/matrix (PVDF) = 200 且包含涂层明细",
      st_mx == 200 and mx_res.get("ok") and "PVDF" in mx_res["cells"][0].get("coating_spec", ""), st_mx)

print(f"\n总计：通过 {len(PASS)} 项，失败 {len(FAIL)} 项")
if FAIL:
    sys.exit(1)
