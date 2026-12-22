# -*- coding: utf-8 -*-
"""外贸工作台 v7.2：2026 新图集 26DWBXT-1 + 钢结构概算四表联动引擎 + HTTP 接口自动化测试。"""
import io
import json
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

TMP = Path(tempfile.mkdtemp(prefix="crm_v7_steel3d_test_"))
import core  # noqa: E402

core.DB_PATH = TMP / "t.db"
core.DATA = TMP
core.CONFIG_PATH = TMP / "config.json"

import app  # noqa: E402
import accounts  # noqa: E402
import framework  # noqa: E402
import quotation  # noqa: E402
import rebar_truss_data  # noqa: E402
import steel_estimate  # noqa: E402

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

print("1. 2026 新版图集 (26DWBXT-1, 100页) 与新板型数据校验")
pdf_path = quotation._manual_pdf_path()
check("识别最新 26DWBXT-1.pdf 资源路径", pdf_path.name == "26DWBXT-1.pdf" and pdf_path.exists(), str(pdf_path))

p1 = quotation._render_manual_page(1)
p43 = quotation._render_manual_page(43)
check("pypdfium2 矢量渲染第 1 页返回 PNG", len(p1) > 8000 and p1.startswith(b"\x89PNG"), len(p1))
check("pypdfium2 矢量渲染第 43 页返回 PNG", len(p43) > 8000 and p43.startswith(b"\x89PNG"), len(p43))

codes = {r["code"]: quotation._row_profile(r) for r in c.execute("SELECT * FROM quote_profiles").fetchall()}
check("DB 已写入 2026 新增板型 (维客丽B/F/NCB900-75)", all(k in codes for k in ("SW-WKL-B", "SW-WKL-F", "SS-46-NCB900-75")), sorted(codes.keys()))
check("DB 板型手册绑定为 26DWBXT-1", codes["SW-WKL-B"].get("custom", {}).get("manual_doc") == "26DWBXT-1" and int(codes["SW-WKL-B"].get("manual_page") or 0) > 0, codes["SW-WKL-B"])

print("2. 钢结构概算四表联动公式与 Excel 导出验证")
res_dft = steel_estimate.calculate({})
pm = res_dft["paint"]["main"]
ps = res_dft["paint"]["sec"]
check("C5 油漆精算：主钢 659.20 元/t · 次钢 1409.95 元/t", abs(pm["total_per_ton"] - 659.20) < 0.05 and abs(ps["total_per_ton"] - 1409.95) < 0.05, (pm["total_per_ton"], ps["total_per_ton"]))

rows_by_code = {r["code"]: r for r in res_dft["rows"]}
check("主钢含税单价联动油漆 = 6049.20 元/t", abs(rows_by_code["STEEL-MAIN"]["unit_inc"] - 6049.20) < 0.05, rows_by_code["STEEL-MAIN"])
check("彩钢天沟单价 = 52.34 元/m", abs(rows_by_code["OPEN-GUTTER"]["unit_inc"] - 52.34) < 0.05, rows_by_code["OPEN-GUTTER"])

res_ss = steel_estimate.calculate({"openings": {"gutter_type": "stainless"}})
rows_ss = {r["code"]: r for r in res_ss["rows"]}
check("不锈钢天沟单价 = 234.11 元/m", abs(rows_ss["OPEN-GUTTER"]["unit_inc"] - 234.11) < 0.05, rows_ss["OPEN-GUTTER"])

res_sw75 = steel_estimate.calculate({"cladding": {"mode": "sandwich", "sandwich": {"core_t": 75.0}}})
rows_sw75 = {r["code"]: r for r in res_sw75["rows"]}
check("75mm PU侧封岩棉板墙/屋面含税单价 = 109.62 / 114.62", abs(rows_sw75["CLAD-WALL"]["unit_inc"] - 109.62) < 0.05 and abs(rows_sw75["CLAD-ROOF"]["unit_inc"] - 114.62) < 0.05, (rows_sw75["CLAD-WALL"]["unit_inc"], rows_sw75["CLAD-ROOF"]["unit_inc"]))

res_sw50 = steel_estimate.calculate({"cladding": {"mode": "sandwich", "sandwich": {"core_t": 50.0}}})
rows_sw50 = {r["code"]: r for r in res_sw50["rows"]}
check("50mm PU侧封岩棉板墙/屋面含税单价 = 99.64 / 104.64", abs(rows_sw50["CLAD-WALL"]["unit_inc"] - 99.64) < 0.05 and abs(rows_sw50["CLAD-ROOF"]["unit_inc"] - 104.64) < 0.05, rows_sw50["CLAD-WALL"])

s_dft = res_dft["summary"]
check("退税与双口径毛利正确 (含退税毛利率 > 直接净利率)", s_dft["rebate_cny"] > 0 and s_dft["margin_with_rebate_pct"] > s_dft["margin_no_rebate_pct"] and s_dft["quote_usd"] > 0, s_dft)

xlsx_name, xlsx_bytes = steel_estimate.export_xlsx({})
with zipfile.ZipFile(io.BytesIO(xlsx_bytes), "r") as zf:
    wb_xml = zf.read("xl/workbook.xml").decode("utf-8")
    check("三表联动 .xlsx 包含 3 个中文工作表且结构合法",
          xlsx_name.endswith(".xlsx") and "工程量概算" in wb_xml and "项目成本分析表" in wb_xml and "防腐油漆精算" in wb_xml and "xl/worksheets/sheet3.xml" in zf.namelist(),
          zf.namelist())

print("3. 隔离 HTTP 接口回归测试 (/api/quote/manual/* & /api/quote/steel/*)")
PORT = 8847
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


st_cat, raw_cat = http_req("/api/quote/manual/catalog")
cat = json.loads(raw_cat.decode("utf-8"))
check("HTTP GET /api/quote/manual/catalog = 200 且返回 26DWBXT-1 100页",
      st_cat == 200 and cat.get("ok") and cat.get("total_pages") == 100 and cat.get("doc_code") == "26DWBXT-1", cat.get("doc_code"))

st_pg, raw_pg = http_req("/api/quote/manual/page?page=4")
check("HTTP GET /api/quote/manual/page?page=4 = 200 且返回 PNG 图片",
      st_pg == 200 and raw_pg.startswith(b"\x89PNG") and len(raw_pg) > 5000, (st_pg, len(raw_pg)))

st_sd, raw_sd = http_req("/api/quote/steel/defaults")
sd = json.loads(raw_sd.decode("utf-8"))
check("HTTP GET /api/quote/steel/defaults = 200 且含 4 个建筑预设",
      st_sd == 200 and sd.get("ok") and len(sd.get("presets", [])) == 4, st_sd)

st_sc, raw_sc = http_req("/api/quote/steel/calc", {"preset": "crane_factory", "paint_preset": "c4"})
sc_res = json.loads(raw_sc.decode("utf-8"))
check("HTTP POST /api/quote/steel/calc = 200 且应用有吊车 + C4 涂装",
      st_sc == 200 and sc_res.get("ok") and sc_res.get("paint_preset") == "c4", st_sc)

st_sx, raw_sx = http_req("/api/quote/steel/export.xlsx", {"project_name": "HTTP 测试项目"})
check("HTTP POST /api/quote/steel/export.xlsx = 200 且返回有效 zip",
      st_sx == 200 and raw_sx.startswith(b"PK") and len(raw_sx) > 2000, (st_sx, len(raw_sx)))

print("4. 官方高清渲染资产、多视图映射与 /api/quote/render 接口校验")
renders_dir = BASE / "assets" / "renders"
all_referenced = set()
for code_k, spec in rebar_truss_data.PROFILE_RENDER_ASSETS.items():
    all_referenced.add(spec["primary"])
    for vw in spec["views"]:
        all_referenced.add(vw["file"])
missing_webp = [fn for fn in sorted(all_referenced) if not (renders_dir / fn).exists()]
bad_webp = []
for fn in sorted(all_referenced):
    fp = renders_dir / fn
    if fp.exists():
        hd = fp.read_bytes()[:12]
        if not (hd[:4] == b"RIFF" and hd[8:12] == b"WEBP"):
            bad_webp.append(fn)
total_render_bytes = sum(p.stat().st_size for p in renders_dir.glob("*.webp"))
check("全部官方 WebP 渲染文件存在且均为有效 RIFF+WEBP (<15MB)",
      not missing_webp and not bad_webp and 0 < total_render_bytes < 15 * 1024 * 1024,
      (missing_webp, bad_webp, total_render_bytes))

multi_view_ok = all(
    codes[k].get("render_image") and len(codes[k].get("render_views") or []) >= exp_n
    for k, exp_n in (("SS-01-DW-19", 2), ("SS-40-DR600", 2), ("SW-PU-RW-1000", 4), ("SW-WKL-PRO", 2), ("MU-EARL-STR", 1))
)
check("_row_profile 返回 render_image 与多视图 render_views", multi_view_ok)

st_rd, raw_rd = http_req("/api/quote/render?file=dw19.webp")
check("HTTP GET /api/quote/render?file=dw19.webp = 200 且返回有效 WebP",
      st_rd == 200 and raw_rd[:4] == b"RIFF" and raw_rd[8:12] == b"WEBP", (st_rd, raw_rd[:16]))

st_tr, raw_tr = http_req("/api/quote/render?file=../app.py")
check("路径穿越 /api/quote/render?file=../app.py 未泄露源码",
      b"def main" not in raw_tr and b"HTTPServer" not in raw_tr, (st_tr, raw_tr[:120]))

print("5. 夹芯复合板 / 冷库板 / 高端幕墙板 / 钢筋桁架楼承板选型联动验证")
m_wkl_b = quotation.calculate_matrix(c, {"group": "pure_core", "profile_code": "SW-WKL-B", "qty_sqm": 1200, "fx_rate": 7.0, "target_margin": 0.14})
m_wkl_p = quotation.calculate_matrix(c, {"group": "pure_core", "profile_code": "SW-WKL-PRO", "qty_sqm": 1200, "fx_rate": 7.0, "target_margin": 0.14})
m_rv = quotation.calculate_matrix(c, {"group": "pu_edge", "profile_code": "SW-ROOF-V", "qty_sqm": 1200, "fx_rate": 7.0, "target_margin": 0.14})
m_pir = quotation.calculate_matrix(c, {"group": "pir", "profile_code": "SW-PIR-1000", "qty_sqm": 1200, "fx_rate": 7.0, "target_margin": 0.14})
m_earl = quotation.calculate_matrix(c, {"group": "earl", "profile_code": "MU-EARL-STR", "qty_sqm": 500, "fx_rate": 7.0, "target_margin": 0.14})
m_truss = quotation.calculate_matrix(c, {"group": "truss", "profile_code": "TD-590M", "system": "590M", "model": "TD1-70", "qty_sqm": 1000, "fx_rate": 7.0, "target_margin": 0.14})
check("各非单板分类与型号矩阵均返回真实版型编码与名称",
      m_wkl_b["cells"][0]["profile_code"] == "SW-WKL-B" and "维客丽B型" in m_wkl_b["cells"][0]["profile_name"] and
      m_wkl_p["cells"][0]["profile_code"] == "SW-WKL-PRO" and "维客丽-Pro" in m_wkl_p["cells"][0]["profile_name"] and
      m_rv["cells"][0]["profile_code"] == "SW-ROOF-V" and "屋面夹芯板V型" in m_rv["cells"][0]["profile_name"] and
      m_pir["cells"][0]["profile_code"] == "SW-PIR-1000" and
      m_earl["cells"][0]["profile_code"] == "MU-EARL-STR" and
      m_truss["ok"] and len(m_truss["cells"]) >= 3,
      (m_wkl_b["cells"][0], m_rv["cells"][0], len(m_truss.get("cells", []))))

print(f"\n总计：通过 {len(PASS)} 项，失败 {len(FAIL)} 项")
if FAIL:
    sys.exit(1)
