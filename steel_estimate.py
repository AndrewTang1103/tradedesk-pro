# -*- coding: utf-8 -*-
"""外贸工作台 · 钢结构工程量与项目成本概算引擎（v7.2）。

忠实实现客户提供的《项目成本分析表》四表联动模型：
  1. 工程量：多栋建筑尺度（长/宽/檐高/夹层/女儿墙）与建筑类型用钢指标概算；
  2. 油漆：C5/C4/C3 多道涂装（固含量/干膜厚/损耗/稀释剂 20%）主钢/次钢涂装单价精算；
  3. 板材：聚氨酯侧封岩棉夹芯板（90% 芯材 + 10% B3 侧封 + 分厚制造费 + 板面加价）与压型单板计算；
  4. 成本：Part1 钢构 + Part2 围护 + Part3 门窗天沟 + 40HQ 箱数/运费 + 退税/不退税增值税与双口径毛利，
     并支持 P+CNY/USD 分摊、多表 Excel 导出及一键导入正式报价单。
"""
from __future__ import annotations

import io
import math
import zipfile
from xml.sax.saxutils import escape as _xml_esc

PRESETS = {
    "std_factory": {
        "code": "std_factory",
        "label": "常规钢结构厂房",
        "tag": "30 kg/㎡",
        "kg_main": 30.0,
        "kg_sec": 4.0,
        "kg_purlin": 8.0,
        "kg_mezz": 0.0,
        "desc": "单层轻钢门式刚架（无吊车），主钢约 25–30 kg/㎡",
    },
    "light_warehouse": {
        "code": "light_warehouse",
        "label": "轻型物流仓储",
        "tag": "25 kg/㎡",
        "kg_main": 25.0,
        "kg_sec": 6.0,
        "kg_purlin": 8.0,
        "kg_mezz": 0.0,
        "desc": "大跨度轻钢物流库（对照 27,736㎡ 样例口径）",
    },
    "crane_factory": {
        "code": "crane_factory",
        "label": "有吊车重型厂房",
        "tag": "40 kg/㎡",
        "kg_main": 36.0,
        "kg_sec": 6.0,
        "kg_purlin": 8.0,
        "kg_mezz": 0.0,
        "desc": "含行车牛腿、吊车梁及加强抗风柱（约 40+ kg/㎡）",
    },
    "two_story_frame": {
        "code": "two_story_frame",
        "label": "一层钢框架+二层门刚",
        "tag": "50 kg/㎡",
        "kg_main": 50.0,
        "kg_sec": 6.0,
        "kg_purlin": 8.0,
        "kg_mezz": 60.0,
        "desc": "带办公/生产夹层楼承板体系，夹层主钢 60 kg/㎡",
    },
}

PAINT_PRESETS = {
    "c5": {
        "code": "c5",
        "label": "C5 重防腐体系（360μm）",
        "desc": "环氧磷酸锌底漆 150μm + 环氧云铁中间漆 150μm + 聚氨酯面漆 60μm",
        "main_area_per_t": 20.0,
        "main_loss": 1.8,
        "sec_area_per_t": 35.0,
        "sec_loss": 2.2,
        "thinner_ratio": 0.20,
        "thinner_price_l": 13.0,
        "coats": [
            {"name": "环氧磷酸锌底漆", "code": "Primer", "dft_um": 150.0, "solid_pct": 64.0, "sg": 2.11, "price_l": 29.0},
            {"name": "环氧云铁中间漆", "code": "EPOXY MIO 2000", "dft_um": 150.0, "solid_pct": 87.0, "sg": 2.10, "price_l": 40.0},
            {"name": "聚氨酯面漆", "code": "ACROLON 891", "dft_um": 60.0, "solid_pct": 60.0, "sg": 1.30, "price_l": 33.0},
        ],
    },
    "c4": {
        "code": "c4",
        "label": "C4 工业及沿海防腐（240μm）",
        "desc": "环氧底漆 100μm + 环氧云铁中间漆 80μm + 聚氨酯面漆 60μm",
        "main_area_per_t": 20.0,
        "main_loss": 1.7,
        "sec_area_per_t": 35.0,
        "sec_loss": 2.0,
        "thinner_ratio": 0.20,
        "thinner_price_l": 13.0,
        "coats": [
            {"name": "环氧磷酸锌底漆", "code": "Primer", "dft_um": 100.0, "solid_pct": 64.0, "sg": 2.11, "price_l": 29.0},
            {"name": "环氧云铁中间漆", "code": "EPOXY MIO", "dft_um": 80.0, "solid_pct": 87.0, "sg": 2.10, "price_l": 40.0},
            {"name": "聚氨酯面漆", "code": "PU Topcoat", "dft_um": 60.0, "solid_pct": 60.0, "sg": 1.30, "price_l": 33.0},
        ],
    },
    "c3": {
        "code": "c3",
        "label": "C3 常规室内防锈（150μm）",
        "desc": "醇酸/环氧底漆 80μm + 聚氨酯面漆 70μm",
        "main_area_per_t": 20.0,
        "main_loss": 1.6,
        "sec_area_per_t": 35.0,
        "sec_loss": 1.9,
        "thinner_ratio": 0.15,
        "thinner_price_l": 13.0,
        "coats": [
            {"name": "防锈底漆", "code": "Base Primer", "dft_um": 80.0, "solid_pct": 60.0, "sg": 1.85, "price_l": 24.0},
            {"name": "聚氨酯面漆", "code": "Topcoat", "dft_um": 70.0, "solid_pct": 60.0, "sg": 1.30, "price_l": 32.0},
        ],
    },
}

DEFAULT_INPUT = {
    "project_name": "坦桑尼亚 12600㎡ 钢结构厂房概算",
    "preset": "std_factory",
    "paint_preset": "c5",
    "use_paint_calc": True,
    "buildings": [
        {
            "name": "主厂房 #1",
            "length": 150.0,
            "width": 80.0,
            "wall_h": 8.0,
            "roof_slope": 0.08,
            "parapet_h": 1.5,
            "mezz_area": 0.0,
            "skylight_ratio": 0.08,
            "deck_area": 328.0,
            "canopy_area": 91.5,
            "kg_main": 31.43,
            "kg_sec": 4.05,
            "kg_mezz": 60.0,
            "kg_purlin": 8.0,
        }
    ],
    "steel": {
        "main_raw": 3500.0,
        "main_loss_rate": 0.04,
        "main_proc": 1400.0,
        "main_design": 50.0,
        "main_detail": 50.0,
        "main_bolt": 250.0,
        "main_paint_manual": 660.0,
        "sec_raw": 3500.0,
        "sec_loss_rate": 0.03,
        "sec_proc": 1600.0,
        "sec_design": 50.0,
        "sec_detail": 50.0,
        "sec_bolt": 250.0,
        "sec_paint_manual": 1400.0,
        "purlin_raw": 4000.0,
        "purlin_loss_rate": 0.02,
        "purlin_proc": 100.0,
        "purlin_design": 50.0,
        "purlin_detail": 50.0,
        "purlin_bolt": 150.0,
        "pack_steel_per_t": 350.0,
        "pack_purlin_per_t": 300.0,
        "ton_per_box": 20.0,
    },
    "cladding": {
        "mode": "single",
        "single": {
            "thickness": 0.5,
            "uncoil_m": 1.2,
            "eff_m": 0.95,
            "steel_price_kg": 6.5,
            "proc_per_m": 0.7,
            "roof_insul_fee": 10.0,
            "roof_mesh_fee": 7.0,
            "frp_price": 52.63,
            "deck_t": 1.0,
            "deck_steel_kg": 5.0,
            "deck_proc": 1.1,
            "deck_eff": 0.72,
            "canopy_unit": 100.0,
            "trim_per_sqm": 8.0,
            "startup_fee": 0.0,
            "panel_pack_boxes": 4,
            "panel_pack_unit": 4000.0,
        },
        "sandwich": {
            "inner_t": 0.5,
            "inner_w": 1070.0,
            "inner_p": 6500.0,
            "outer_t": 0.5,
            "outer_w": 1200.0,
            "outer_p": 6500.0,
            "core_t": 75.0,
            "core_p": 280.0,
            "edge_p": 1000.0,
            "glue": 6.0,
            "waste_factor": 1.02,
            "wall_surcharge": 0.0,
            "roof_surcharge": 5.0,
        },
    },
    "openings": {
        "gutter_type": "color_steel",
        "gutter_color_price": 6.5,
        "gutter_ss_price": 15.0,
        "downspout_unit": 45.0,
        "doors": [
            {"name": "单板推拉门 1", "w": 5.5, "h": 6.0, "unit_sqm": 320.0, "qty": 6},
            {"name": "单板推拉门 2", "w": 4.5, "h": 6.0, "unit_sqm": 320.0, "qty": 4},
        ],
        "door_pack_boxes": 2,
        "door_pack_unit": 7000.0,
    },
    "commercial": {
        "markup": 1.15,
        "fx_rate": 6.70,
        "inland_per_box": 4000.0,
        "ocean_usd_per_box": 0.0,
        "insurance_rate": 0.0,
        "install_fee": 0.0,
        "design_fee": 0.0,
        "sales_fee_rate": 0.0,
        "mgmt_fee_rate": 0.0,
        "info_fee": 0.0,
        "contingency_fee": 0.0,
        "vat_rate": 0.13,
        "vat_surcharge_rate": 0.12,
        "rebate_rate": 0.13,
        "roof_no_rebate_share": 0.65,
    },
}


def _deep_merge(base: dict, over: dict) -> dict:
    out = {}
    for k, v in base.items():
        if isinstance(v, dict) and isinstance(over.get(k), dict):
            out[k] = _deep_merge(v, over[k])
        elif k in over and over[k] is not None:
            out[k] = over[k]
        else:
            out[k] = list(v) if isinstance(v, list) else v
    for k, v in over.items():
        if k not in out:
            out[k] = v
    return out


def _sandwich_mfg_fee(core_t: float) -> float:
    t = round(float(core_t or 0))
    if t <= 60:
        return 16.5
    if t <= 80:
        return 17.5
    if t <= 100:
        return 18.5
    if t <= 125:
        return 19.5
    if t <= 150:
        return 20.5
    if t <= 200:
        return 22.5
    return 24.5


def calc_paint(paint_cfg: dict) -> dict:
    """严格对齐《油漆》工作表：TSR / PSR / 用量(L) / 20% 稀释剂，分别计算主钢与次钢每吨涂装费。"""
    coats = paint_cfg.get("coats") or PAINT_PRESETS["c5"]["coats"]
    thinner_ratio = max(0.0, float(paint_cfg.get("thinner_ratio", 0.20)))
    thinner_price = max(0.0, float(paint_cfg.get("thinner_price_l", 13.0)))

    def _one(area_per_t: float, loss: float) -> dict:
        rows = []
        paint_l_sum = 0.0
        paint_cost_sum = 0.0
        total_dft = 0.0
        for c in coats:
            dft = max(1.0, float(c.get("dft_um") or 60.0))
            solid = max(1.0, float(c.get("solid_pct") or 60.0))
            sg = max(0.1, float(c.get("sg") or 1.5))
            price_l = max(0.0, float(c.get("price_l") or 30.0))
            tsr = solid / dft * 10.0
            psr = tsr / max(0.1, loss)
            unit_m2 = price_l / psr
            unit_kg = price_l / sg
            liters = area_per_t / psr
            total = liters * price_l
            total_dft += dft
            paint_l_sum += liters
            paint_cost_sum += total
            rows.append({
                "name": str(c.get("name") or ""),
                "code": str(c.get("code") or ""),
                "dft_um": round(dft, 1),
                "solid_pct": round(solid, 1),
                "sg": round(sg, 2),
                "tsr": round(tsr, 2),
                "psr": round(psr, 2),
                "price_l": round(price_l, 2),
                "price_m2": round(unit_m2, 2),
                "price_kg": round(unit_kg, 2),
                "liters": round(liters, 2),
                "total_cny": round(total, 2),
            })
        thinner_l = paint_l_sum * thinner_ratio
        thinner_cost = thinner_l * thinner_price
        grand_cost = paint_cost_sum + thinner_cost
        return {
            "area_per_t": round(area_per_t, 1),
            "loss": round(loss, 2),
            "total_dft": round(total_dft, 1),
            "coats": rows,
            "paint_liters": round(paint_l_sum, 2),
            "paint_cost": round(paint_cost_sum, 2),
            "thinner_liters": round(thinner_l, 2),
            "thinner_cost": round(thinner_cost, 2),
            "total_liters": round(paint_l_sum + thinner_l, 2),
            "total_per_ton": round(grand_cost, 2),
        }

    main_res = _one(float(paint_cfg.get("main_area_per_t") or 20.0), float(paint_cfg.get("main_loss") or 1.8))
    sec_res = _one(float(paint_cfg.get("sec_area_per_t") or 35.0), float(paint_cfg.get("sec_loss") or 2.2))
    return {"main": main_res, "sec": sec_res, "thinner_ratio": thinner_ratio, "thinner_price_l": thinner_price}


def calculate(payload: dict | None = None) -> dict:
    raw = payload or {}
    cfg = _deep_merge(DEFAULT_INPUT, raw)

    # 若指定了涂装预设但未传自定义 coats，则应用对应预设参数
    p_key = str(cfg.get("paint_preset") or "c5")
    base_paint = dict(PAINT_PRESETS.get(p_key, PAINT_PRESETS["c5"]))
    if isinstance(raw.get("paint"), dict):
        base_paint.update({k: v for k, v in raw["paint"].items() if v is not None})
    paint_res = calc_paint(base_paint)

    # ---------- 一、工程量计算（支持多栋相加）----------
    b_rows = []
    tot_build_area = 0.0
    tot_roof = 0.0
    tot_wall_solid = 0.0
    tot_frp = 0.0
    tot_parapet = 0.0
    tot_deck = 0.0
    tot_canopy = 0.0
    tot_gutter = 0.0
    tot_downspout = 0.0
    tot_main_t = 0.0
    tot_sec_t = 0.0
    tot_purlin_t = 0.0

    buildings = cfg.get("buildings") or DEFAULT_INPUT["buildings"]
    for idx, b in enumerate(buildings):
        L = max(1.0, float(b.get("length") or 100.0))
        W = max(1.0, float(b.get("width") or 60.0))
        H = max(2.0, float(b.get("wall_h") or 8.0))
        slope = max(0.05, float(b.get("roof_slope") or 0.08))
        parapet_h = max(0.0, float(b.get("parapet_h") if b.get("parapet_h") is not None else 1.5))
        mezz = max(0.0, float(b.get("mezz_area") or 0.0))
        sky_ratio = max(0.0, min(0.5, float(b.get("skylight_ratio") if b.get("skylight_ratio") is not None else 0.08)))
        deck_a = max(0.0, float(b.get("deck_area") if b.get("deck_area") is not None else mezz))
        canopy_a = max(0.0, float(b.get("canopy_area") if b.get("canopy_area") is not None else 0.0))
        kg_m = max(0.0, float(b.get("kg_main") if b.get("kg_main") is not None else 30.0))
        kg_s = max(0.0, float(b.get("kg_sec") if b.get("kg_sec") is not None else 4.0))
        kg_mz = max(0.0, float(b.get("kg_mezz") if b.get("kg_mezz") is not None else 60.0))
        kg_p = max(0.0, float(b.get("kg_purlin") if b.get("kg_purlin") is not None else 8.0))

        # 屋面按半跨斜坡估算，并计入檐口挑出 (+1/+2)
        slope_factor = math.sqrt(1.0 + slope * slope)
        roof_area = (L + 1.0) * (W + 2.0) * slope_factor
        wall_gross = max(0.0, (L + W - 5.0) * 2.0 * H)
        frp_area = wall_gross * sky_ratio
        wall_solid = max(0.0, wall_gross - frp_area)
        parapet_area = (W + 1.0) * 2.0 * parapet_h
        build_area = L * W + mezz

        main_t = (L * W * kg_m + mezz * kg_mz) / 1000.0
        sec_t = build_area * kg_s / 1000.0
        purlin_t = (roof_area + wall_solid + frp_area + parapet_area) * kg_p / 1000.0
        gutter_m = (L + 3.0) * 2.0
        col_count = max(2, math.ceil(L / 7.5) + 1)
        downspout_m = col_count * 2.0 * H

        tot_build_area += build_area
        tot_roof += roof_area
        tot_wall_solid += wall_solid
        tot_frp += frp_area
        tot_parapet += parapet_area
        tot_deck += deck_a
        tot_canopy += canopy_a
        tot_gutter += gutter_m
        tot_downspout += downspout_m
        tot_main_t += main_t
        tot_sec_t += sec_t
        tot_purlin_t += purlin_t

        b_rows.append({
            "name": str(b.get("name") or ("单体 #%d" % (idx + 1))),
            "length": L,
            "width": W,
            "wall_h": H,
            "roof_slope": slope,
            "mezz_area": mezz,
            "build_area": round(build_area, 2),
            "roof_area": round(roof_area, 2),
            "wall_area": round(wall_solid + parapet_area, 2),
            "frp_area": round(frp_area, 2),
            "deck_area": round(deck_a, 2),
            "canopy_area": round(canopy_a, 2),
            "main_t": round(main_t, 2),
            "sec_t": round(sec_t, 2),
            "purlin_t": round(purlin_t, 2),
            "gutter_m": round(gutter_m, 2),
            "downspout_m": round(downspout_m, 2),
        })

    # 允许人工覆盖汇总工程量（兼容精细算量与快速概算）
    ov = cfg.get("qty_overrides") or {}
    q_main_t = float(ov["main_t"]) if ov.get("main_t") not in (None, "") else tot_main_t
    q_sec_t = float(ov["sec_t"]) if ov.get("sec_t") not in (None, "") else tot_sec_t
    q_purlin_t = float(ov["purlin_t"]) if ov.get("purlin_t") not in (None, "") else tot_purlin_t
    q_roof = float(ov["roof_area"]) if ov.get("roof_area") not in (None, "") else tot_roof
    q_wall = float(ov["wall_area"]) if ov.get("wall_area") not in (None, "") else (tot_wall_solid + tot_parapet)
    q_frp = float(ov["frp_area"]) if ov.get("frp_area") not in (None, "") else tot_frp
    q_deck = float(ov["deck_area"]) if ov.get("deck_area") not in (None, "") else tot_deck
    q_canopy = float(ov["canopy_area"]) if ov.get("canopy_area") not in (None, "") else tot_canopy
    q_gutter = float(ov["gutter_m"]) if ov.get("gutter_m") not in (None, "") else tot_gutter
    q_downspout = float(ov["downspout_m"]) if ov.get("downspout_m") not in (None, "") else tot_downspout

    total_steel_t = q_main_t + q_sec_t + q_purlin_t
    steel_per_sqm = (total_steel_t * 1000.0 / tot_build_area) if tot_build_area > 0 else 0.0

    # ---------- 二、Part 1 钢结构成本（含油漆联动）----------
    sc = cfg["steel"]
    use_paint = bool(cfg.get("use_paint_calc", True))
    paint_main_t = paint_res["main"]["total_per_ton"] if use_paint else float(sc["main_paint_manual"])
    paint_sec_t = paint_res["sec"]["total_per_ton"] if use_paint else float(sc["sec_paint_manual"])

    u_main = float(sc["main_raw"]) * (1.0 + float(sc["main_loss_rate"])) + float(sc["main_proc"]) + paint_main_t + float(sc["main_design"]) + float(sc["main_detail"]) + float(sc["main_bolt"])
    u_sec = float(sc["sec_raw"]) * (1.0 + float(sc["sec_loss_rate"])) + float(sc["sec_proc"]) + paint_sec_t + float(sc["sec_design"]) + float(sc["sec_detail"]) + float(sc["sec_bolt"])
    u_purlin = float(sc["purlin_raw"]) * (1.0 + float(sc["purlin_loss_rate"])) + float(sc["purlin_proc"]) + float(sc["purlin_design"]) + float(sc["purlin_detail"]) + float(sc["purlin_bolt"])

    ton_per_box = max(1.0, float(sc["ton_per_box"] or 20.0))
    steel_boxes = math.ceil(total_steel_t / ton_per_box) if total_steel_t > 0 else 0
    steel_pack_qty = q_main_t + q_sec_t

    # ---------- 三、Part 2 围护板材（单板 vs 聚氨酯侧封夹芯板）----------
    cl = cfg["cladding"]
    cl_mode = str(cl.get("mode") or "single")
    if cl_mode == "sandwich":
        sw = cl["sandwich"]
        core_t = float(sw["core_t"] or 75.0)
        base_sw = (
            (float(sw["inner_w"]) / 1000.0 * float(sw["inner_t"]) * 7.85 * float(sw["inner_p"]) / 1000.0)
            + (float(sw["outer_w"]) / 1000.0 * float(sw["outer_t"]) * 7.85 * float(sw["outer_p"]) / 1000.0)
            + (core_t / 1000.0 * float(sw["core_p"]) * 0.9)
            + (float(sw["edge_p"]) * core_t / 1000.0 * 0.1)
            + float(sw["glue"])
        ) * float(sw["waste_factor"] or 1.02) + _sandwich_mfg_fee(core_t)
        u_wall = base_sw + float(sw.get("wall_surcharge") or 0.0)
        u_roof = base_sw + float(sw.get("roof_surcharge") or 5.0)
        roof_spec = "%gmm 聚氨酯侧封岩棉屋面板（1000mm 有效宽 · 含B3侧封）" % core_t
        wall_spec = "%gmm 聚氨酯侧封岩棉墙面板（1000mm 有效宽 · 含B3侧封）" % core_t
        sn = cl["single"]
    else:
        sn = cl["single"]
        sheet_base = (float(sn["thickness"]) * 7.85 * float(sn["uncoil_m"]) * float(sn["steel_price_kg"]) + float(sn["proc_per_m"])) / max(0.2, float(sn["eff_m"]))
        u_wall = sheet_base
        u_roof = sheet_base + float(sn["roof_insul_fee"]) + float(sn["roof_mesh_fee"])
        roof_spec = "%gmm 彩色涂层压型钢板（35-190-950），含 %g 元保温棉及钢丝网" % (float(sn["thickness"]), float(sn["roof_insul_fee"]) + float(sn["roof_mesh_fee"]))
        wall_spec = "%gmm 彩色涂层压型钢板（板型 35-190-950）" % float(sn["thickness"])

    u_frp = float(sn.get("frp_price") or 52.63)
    u_deck = (float(sn["deck_t"]) * 7.85 * float(sn["deck_steel_kg"]) + float(sn["deck_proc"])) / max(0.2, float(sn["deck_eff"]))
    u_canopy = float(sn.get("canopy_unit") or 100.0)
    trim_qty = q_roof + q_wall + q_frp + q_deck
    u_trim = float(sn.get("trim_per_sqm") or 8.0)
    u_startup = float(sn.get("startup_fee") or 0.0)
    panel_boxes = int(sn.get("panel_pack_boxes") or 0)
    u_panel_pack = float(sn.get("panel_pack_unit") or 4000.0)

    # ---------- 四、Part 3 门窗 + 天沟 + 雨水管 ----------
    op = cfg["openings"]
    if str(op.get("gutter_type")) == "stainless":
        u_gutter = 1.5 * 1.2 * 7.93 * float(op.get("gutter_ss_price") or 15.0) + 20.0
        gutter_spec = "1.5mm 不锈钢折弯天沟"
    else:
        u_gutter = 0.6 * 1.2 * 7.85 * float(op.get("gutter_color_price") or 6.5) + 13.0 * 1.2
        gutter_spec = "0.6mm 彩色涂层钢板天沟"
    u_downspout = float(op.get("downspout_unit") or 45.0)
    door_boxes = int(op.get("door_pack_boxes") or 0)
    u_door_pack = float(op.get("door_pack_unit") or 7000.0)

    # ---------- 组装 Part 1 / Part 2 / Part 3 明细行（含税与不含税）----------
    com = cfg["commercial"]
    vat_rate = max(0.01, float(com.get("vat_rate") or 0.13))

    def _row(part: str, code: str, name: str, spec: str, unit: str, qty: float, unit_inc: float, rebate_exempt_ratio: float = 0.0):
        amt_inc = round(qty * unit_inc, 2)
        unit_ex = round(unit_inc / (1.0 + vat_rate), 2)
        amt_ex = round(amt_inc / (1.0 + vat_rate), 2)
        return {
            "part": part,
            "code": code,
            "name": name,
            "spec": spec,
            "unit": unit,
            "qty": round(qty, 2),
            "unit_ex": unit_ex,
            "amt_ex": amt_ex,
            "unit_inc": round(unit_inc, 2),
            "amt_inc": amt_inc,
            "rebate_exempt_ratio": rebate_exempt_ratio,
        }

    rows = [
        _row("part1", "STEEL-MAIN", "主钢结构", "材质 Q235B/Q355B · 含加工/防腐/设计详图/螺栓", "T", q_main_t, u_main),
        _row("part1", "STEEL-SEC", "次钢结构", "抗风柱/系杆/支撑等 · 含高难度涂装防腐", "T", q_sec_t, u_sec),
        _row("part1", "STEEL-PURLIN", "檩条系统", "热镀锌 C/Z 型屋面墙面檩条", "T", q_purlin_t, u_purlin, 1.0),
        _row("part1", "STEEL-PACK-M", "钢结构包装费", "出口钢托盘与防磕碰捆扎", "T", steel_pack_qty, float(sc["pack_steel_per_t"])),
        _row("part1", "STEEL-PACK-P", "檩条包装费", "钢托盘与槽型捆装", "T", q_purlin_t, float(sc["pack_purlin_per_t"])),
        _row("part2", "CLAD-ROOF", "屋面板", roof_spec, "㎡", q_roof, u_roof, float(com.get("roof_no_rebate_share") or 0.65)),
        _row("part2", "CLAD-WALL", "墙面板", wall_spec, "㎡", q_wall, u_wall, 1.0),
        _row("part2", "CLAD-FRP", "墙面 FRP 采光板", "1.5mm FRP 采光带，板型与墙面一致", "㎡", q_frp, u_frp),
        _row("part2", "CLAD-DECK", "楼承板", "镀锌压型钢板 51-240-720 组合楼板", "㎡", q_deck, u_deck, 1.0),
        _row("part2", "CLAD-CANOPY", "雨棚", "门头挑檐雨棚（含钢骨架与单板）", "㎡", q_canopy, u_canopy, 1.0),
        _row("part2", "CLAD-TRIM", "围护收边与自攻钉", "包角/泛水/屋脊盖板与碳钢涂层自攻钉", "㎡", trim_qty, u_trim),
        _row("part2", "CLAD-START", "非标开机费", "小批非标压型设备开机调模费", "项", 1.0 if u_startup > 0 else 0.0, u_startup),
        _row("part2", "CLAD-PACK", "板材包装费", "出口防水覆膜与专用木/钢框架包装", "箱", float(panel_boxes), u_panel_pack),
        _row("part3", "OPEN-GUTTER", "屋面天沟", gutter_spec, "m", q_gutter, u_gutter, 1.0),
        _row("part3", "OPEN-PIPE", "雨水管及弯头", "160mm 直径 PVC 雨水管与卡箍配件", "m", q_downspout, u_downspout),
    ]
    for idx, dr in enumerate(op.get("doors") or []):
        dw = max(0.5, float(dr.get("w") or 4.0))
        dh = max(1.0, float(dr.get("h") or 4.0))
        du = max(0.0, float(dr.get("unit_sqm") or 320.0))
        dqty = max(0.0, float(dr.get("qty") or 0.0))
        rows.append(_row("part3", f"OPEN-DOOR-{idx+1}", str(dr.get("name") or f"推拉门 {idx+1}"), f"{dw:g}m × {dh:g}m 工业单板推拉门", "樘", dqty, dw * dh * du))
    rows.append(_row("part3", "OPEN-PACK", "门窗及配件包装", "出口木箱与防护打包", "箱", float(door_boxes), u_door_pack))

    part_subtotals = {}
    for pt in ("part1", "part2", "part3"):
        p_rows = [r for r in rows if r["part"] == pt]
        part_subtotals[pt] = {
            "amt_ex": round(sum(r["amt_ex"] for r in p_rows), 2),
            "amt_inc": round(sum(r["amt_inc"] for r in p_rows), 2),
        }

    direct_inc = round(sum(r["amt_inc"] for r in rows), 2)
    direct_ex = round(direct_inc / (1.0 + vat_rate), 2)
    total_boxes = steel_boxes + panel_boxes + door_boxes

    # ---------- 五、运费、税负、退税与双口径毛利 ----------
    fx = max(0.01, float(com.get("fx_rate") or 6.70))
    markup = max(1.0, float(com.get("markup") or 1.15))
    inland_total = round(total_boxes * float(com.get("inland_per_box") or 0.0), 2)
    ocean_total = round(total_boxes * float(com.get("ocean_usd_per_box") or 0.0) * fx, 2)
    quote_cny = round(direct_inc * markup, 2)
    quote_usd = round(quote_cny / fx, 2)
    ins_total = round(quote_cny * float(com.get("insurance_rate") or 0.0), 2)
    freight_total = round(inland_total + ocean_total + ins_total, 2)

    install_fee = round(float(com.get("install_fee") or 0.0), 2)
    design_fee = round(float(com.get("design_fee") or 0.0), 2)
    sales_fee = round(quote_cny * float(com.get("sales_fee_rate") or 0.0), 2)
    mgmt_fee = round(quote_cny * float(com.get("mgmt_fee_rate") or 0.0), 2)
    extra_fee = round(float(com.get("info_fee") or 0.0) + float(com.get("contingency_fee") or 0.0), 2)

    non_rebate_cost = round(sum(r["amt_inc"] * r["rebate_exempt_ratio"] for r in rows), 2)
    non_rebate_quote = round(non_rebate_cost * markup, 2)
    vat_cny = round(max(0.0, (non_rebate_quote - non_rebate_cost) / (1.0 + vat_rate) * vat_rate), 2)
    vat_surcharge = round(vat_cny * float(com.get("vat_surcharge_rate") or 0.12), 2)
    rebate_cny = round(max(0.0, (direct_inc - non_rebate_cost) / (1.0 + vat_rate) * float(com.get("rebate_rate") or 0.13)), 2)

    total_cost_inc = round(direct_inc + freight_total + install_fee + design_fee + sales_fee + mgmt_fee + vat_cny + vat_surcharge + extra_fee, 2)
    quote_ex_base = round(non_rebate_quote / (1.0 + vat_rate) + max(0.0, quote_cny - non_rebate_quote), 2)

    profit_no_rebate = round(quote_cny - total_cost_inc, 2)
    margin_no_rebate_pct = round((profit_no_rebate / quote_ex_base * 100.0) if quote_ex_base > 0 else 0.0, 2)
    profit_with_rebate = round(profit_no_rebate + rebate_cny, 2)
    margin_with_rebate_pct = round((profit_with_rebate / quote_ex_base * 100.0) if quote_ex_base > 0 else 0.0, 2)
    rebate_pct = round((rebate_cny / quote_ex_base * 100.0) if quote_ex_base > 0 else 0.0, 2)

    # 分摊系数 (成本!R3 = (I69 - I41) / I36) 计算各行对外报价 P+CNY / P+USD
    dist_ratio = ((quote_cny - freight_total) / direct_inc) if direct_inc > 0 else markup
    for r in rows:
        r["quote_unit_cny"] = round(r["unit_inc"] * dist_ratio, 2)
        r["quote_amt_cny"] = round(r["quote_unit_cny"] * r["qty"], 2)
        r["quote_unit_usd"] = round(r["quote_unit_cny"] / fx, 2)
        r["quote_amt_usd"] = round(r["quote_unit_usd"] * r["qty"], 2)

    return {
        "ok": True,
        "project_name": str(cfg.get("project_name") or "钢结构项目概算"),
        "preset": str(cfg.get("preset") or "std_factory"),
        "paint_preset": p_key,
        "use_paint_calc": use_paint,
        "cladding_mode": cl_mode,
        "summary": {
            "build_area_sqm": round(tot_build_area, 2),
            "roof_area_sqm": round(q_roof, 2),
            "wall_area_sqm": round(q_wall, 2),
            "frp_area_sqm": round(q_frp, 2),
            "deck_area_sqm": round(q_deck, 2),
            "main_steel_t": round(q_main_t, 2),
            "sec_steel_t": round(q_sec_t, 2),
            "purlin_steel_t": round(q_purlin_t, 2),
            "total_steel_t": round(total_steel_t, 2),
            "steel_kg_per_sqm": round(steel_per_sqm, 2),
            "gutter_m": round(q_gutter, 2),
            "downspout_m": round(q_downspout, 2),
            "steel_boxes": steel_boxes,
            "panel_boxes": panel_boxes,
            "door_boxes": door_boxes,
            "total_boxes": total_boxes,
            "direct_ex_cny": direct_ex,
            "direct_inc_cny": direct_inc,
            "direct_per_sqm_cny": round(direct_inc / tot_build_area, 2) if tot_build_area > 0 else 0.0,
            "freight_cny": freight_total,
            "inland_cny": inland_total,
            "ocean_cny": ocean_total,
            "vat_cny": vat_cny,
            "vat_surcharge_cny": vat_surcharge,
            "rebate_cny": rebate_cny,
            "rebate_pct": rebate_pct,
            "total_cost_inc_cny": total_cost_inc,
            "quote_cny": quote_cny,
            "quote_usd": quote_usd,
            "quote_ex_base_cny": quote_ex_base,
            "fx_rate": fx,
            "markup": markup,
            "dist_ratio": round(dist_ratio, 4),
            "profit_no_rebate_cny": profit_no_rebate,
            "margin_no_rebate_pct": margin_no_rebate_pct,
            "profit_with_rebate_cny": profit_with_rebate,
            "margin_with_rebate_pct": margin_with_rebate_pct,
            "paint_main_per_t": round(paint_main_t, 2),
            "paint_sec_per_t": round(paint_sec_t, 2),
        },
        "buildings": b_rows,
        "paint": paint_res,
        "rows": rows,
        "part_subtotals": part_subtotals,
    }


def _col_name(idx: int) -> str:
    s = ""
    n = idx + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        s = chr(65 + rem) + s
    return s


def _sheet_xml(rows_data: list[list]) -> bytes:
    lines = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>',
    ]
    for r_idx, row in enumerate(rows_data, 1):
        lines.append(f'<row r="{r_idx}">')
        for c_idx, val in enumerate(row):
            ref = f"{_col_name(c_idx)}{r_idx}"
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                lines.append(f'<c r="{ref}"><v>{val}</v></c>')
            else:
                txt = _xml_esc("" if val is None else str(val))
                lines.append(f'<c r="{ref}" t="inlineStr"><is><t>{txt}</t></is></c>')
        lines.append("</row>")
    lines.append("</sheetData></worksheet>")
    return "".join(lines).encode("utf-8")


def export_xlsx(payload: dict | None = None) -> tuple[str, bytes]:
    """将钢结构概算三张核心核算表导出为标准多 Sheet .xlsx 文件。"""
    res = calculate(payload)
    s = res["summary"]

    qty_rows = [
        ["多维钢结构工程量概算明细", res["project_name"], "生成口径", "公式自动概算"],
        [],
        ["单体名称", "长(m)", "宽(m)", "檐高(m)", "坡度", "夹层(㎡)", "建筑面积(㎡)", "屋面(㎡)", "墙面(㎡)", "采光(㎡)", "楼承板(㎡)", "主钢(T)", "次钢(T)", "檩条(T)", "天沟(m)", "雨水管(m)"],
    ]
    for b in res["buildings"]:
        qty_rows.append([
            b["name"], b["length"], b["width"], b["wall_h"], b["roof_slope"], b["mezz_area"],
            b["build_area"], b["roof_area"], b["wall_area"], b["frp_area"], b["deck_area"],
            b["main_t"], b["sec_t"], b["purlin_t"], b["gutter_m"], b["downspout_m"],
        ])
    qty_rows.append([
        "工程量合计", "", "", "", "", "",
        s["build_area_sqm"], s["roof_area_sqm"], s["wall_area_sqm"], s["frp_area_sqm"], s["deck_area_sqm"],
        s["main_steel_t"], s["sec_steel_t"], s["purlin_steel_t"], s["gutter_m"], s["downspout_m"],
    ])
    qty_rows.append(["总用钢量(T)", s["total_steel_t"], "单位含钢量(kg/㎡)", s["steel_kg_per_sqm"], "预估 40HQ 总箱数", s["total_boxes"]])

    cost_rows = [
        ["项目成本分析表", res["project_name"], "建筑面积(㎡)", s["build_area_sqm"], "汇率", s["fx_rate"], "报价系数", s["markup"]],
        [],
        ["分区", "编码", "项目名称", "规格与说明", "单位", "数量", "不含税单价(CNY)", "不含税合价(CNY)", "含税单价(CNY)", "含税合价(CNY)", "对外单价(CNY)", "对外合价(CNY)", "对外单价(USD)", "对外合价(USD)"],
    ]
    part_label = {"part1": "Part 1 钢结构", "part2": "Part 2 围护板材", "part3": "Part 3 门窗天沟"}
    for r in res["rows"]:
        cost_rows.append([
            part_label.get(r["part"], r["part"]), r["code"], r["name"], r["spec"], r["unit"], r["qty"],
            r["unit_ex"], r["amt_ex"], r["unit_inc"], r["amt_inc"],
            r["quote_unit_cny"], r["quote_amt_cny"], r["quote_unit_usd"], r["quote_amt_usd"],
        ])
    cost_rows.extend([
        [],
        ["汇总指标", "数值", "备注"],
        ["直接材料费总计（含税 CNY）", s["direct_inc_cny"], f"单方直接成本 {s['direct_per_sqm_cny']} 元/㎡"],
        ["直接材料费总计（不含税 CNY）", s["direct_ex_cny"], ""],
        ["运输与保险合计（CNY）", s["freight_cny"], f"共计 {s['total_boxes']} 个 40HQ 集装箱"],
        ["不退税部分增值税及附加（CNY）", round(s["vat_cny"] + s["vat_surcharge_cny"], 2), "含 12% 附加税"],
        ["项目总成本（CNY）", s["total_cost_inc_cny"], ""],
        ["对外总报价（CNY）", s["quote_cny"], f"系数 {s['markup']}"],
        ["对外总报价（USD）", s["quote_usd"], f"汇率 {s['fx_rate']}"],
        ["出口退税金额（CNY）", s["rebate_cny"], f"退税率占比 {s['rebate_pct']}%"],
        ["不含退税净利（CNY / %）", s["profit_no_rebate_cny"], f"{s['margin_no_rebate_pct']}%"],
        ["财务含退税毛利（CNY / %）", s["profit_with_rebate_cny"], f"{s['margin_with_rebate_pct']}%"],
    ])

    paint_rows = [
        ["防腐油漆精算明细", "体系", res["paint_preset"].upper(), "稀释剂配比", f"{int(res['paint']['thinner_ratio'] * 100)}%", "稀释剂单价(元/L)", res["paint"]["thinner_price_l"]],
        [],
        ["构件类别", "涂装道次/产品", "代码", "干膜(μm)", "固含量(%)", "比重(kg/L)", "T.S.R(㎡/L)", "损耗系数", "P.S.R(㎡/L)", "单价(RMB/L)", "单价(RMB/㎡)", "用量(L/吨)", "总价(RMB/吨)"],
    ]
    for k, title in (("main", "主钢结构 (默认 20㎡/t)"), ("sec", "次钢结构 (默认 35㎡/t)")):
        blk = res["paint"][k]
        for c_row in blk["coats"]:
            paint_rows.append([
                title, c_row["name"], c_row["code"], c_row["dft_um"], c_row["solid_pct"], c_row["sg"],
                c_row["tsr"], blk["loss"], c_row["psr"], c_row["price_l"], c_row["price_m2"], c_row["liters"], c_row["total_cny"],
            ])
        paint_rows.append([title, "稀释剂及小计", "", blk["total_dft"], "", "", "", blk["loss"], "", "", "", blk["total_liters"], blk["total_per_ton"]])

    sheets = [
        ("工程量概算", qty_rows),
        ("项目成本分析表", cost_rows),
        ("防腐油漆精算", paint_rows),
    ]

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        overrides = "".join(
            f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for i in range(1, len(sheets) + 1)
        )
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            + overrides + "</Types>",
        )
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )
        wb_sheets = "".join(
            f'<sheet name="{_xml_esc(name)}" sheetId="{i}" r:id="rId{i}"/>'
            for i, (name, _) in enumerate(sheets, 1)
        )
        wb_rels = "".join(
            f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>'
            for i in range(1, len(sheets) + 1)
        )
        zf.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f'<sheets>{wb_sheets}</sheets></workbook>',
        )
        zf.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'{wb_rels}</Relationships>',
        )
        for i, (_, data_rows) in enumerate(sheets, 1):
            zf.writestr(f"xl/worksheets/sheet{i}.xml", _sheet_xml(data_rows))

    return "钢结构概算成本分析表.xlsx", buf.getvalue()
