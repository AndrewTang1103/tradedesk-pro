# -*- coding: utf-8 -*-
"""v7.2.3 集装箱物理装箱算法全面回归测试。

验证：
1. 50mm×5m×1m 岩棉板（5,000㎡，正常单重 14.5 kg/㎡）在 20GP / 40GP / 40HQ 下的段数、排数、限高、单柜上限与柜数差异。
2. 50mm×5m×1m 岩棉板（5,000㎡，用户截图残留 32.91 kg/㎡）限重瓶颈与 20GP/40HQ 柜数差异。
3. 3D 多段多排包件坐标严格位于容器边界内，5m 板在 40HQ 中铺满前后 2 段 × 左右 2 排共 4 包且重心均衡。
4. 10m 超长板在 20GP 下触发超长不可装拦截，6.0m 板在 40HQ 下触发省柜建议。
5. 宽板 1200mm 自动降为 1 排防穿模；50mm 屋面瓦楞板 20GP vs 40HQ 单包块数差异；单板 single_fixed_2200 容积随柜型缩放。
"""
import os
import sqlite3
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import packing  # noqa: E402

PASS = []
FAIL = []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
        print(f"  [PASS] {name}")
    else:
        FAIL.append((name, detail))
        print(f"  [FAIL] {name} -> {detail}")


tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
tmp.close()
c = sqlite3.connect(tmp.name)
c.row_factory = sqlite3.Row
packing.ensure(c)

try:
    print("1. 50mm×5m×1m 岩棉板 5,000㎡（常规单重 14.5 kg/㎡）")
    it_norm = {
        "profile_code": "SW-RW-50", "name": "50mm岩棉墙板", "kind": "sandwich_wall",
        "thickness_mm": 50, "width_mm": 1000, "length_m": 5.0, "qty_sqm": 5000, "weight_kg_m2": 14.5,
    }
    r20 = packing.calculate_packing(c, {"container_code": "20GP", "items": [it_norm]})
    r40g = packing.calculate_packing(c, {"container_code": "40GP", "items": [it_norm]})
    r40h = packing.calculate_packing(c, {"container_code": "40HQ", "items": [it_norm]})
    e20, e40g, e40h = r20["items"][0], r40g["items"][0], r40h["items"][0]

    check("20GP: 1段×2排, 限高2095mm, 41块/包, 上限410㎡, 需13柜",
          e20["len_bays"] == 1 and e20["cols"] == 2 and e20["eff_stack_h_mm"] == 2095
          and e20["pcs_per_bundle"] == 41 and e20["vol_cap_sqm"] == 410 and r20["containers_needed"] == 13,
          (e20, r20["containers_needed"]))
    check("40GP: 2段×2排, 限高2095mm, 41块/包, 上限820㎡, 需7柜",
          e40g["len_bays"] == 2 and e40g["cols"] == 2 and e40g["eff_stack_h_mm"] == 2095
          and e40g["pcs_per_bundle"] == 41 and e40g["vol_cap_sqm"] == 820 and r40g["containers_needed"] == 7,
          (e40g, r40g["containers_needed"]))
    check("40HQ: 2段×2排, 限高2400mm, 48块/包, 上限960㎡, 需6柜",
          e40h["len_bays"] == 2 and e40h["cols"] == 2 and e40h["eff_stack_h_mm"] == 2400
          and e40h["pcs_per_bundle"] == 48 and e40h["vol_cap_sqm"] == 960 and r40h["containers_needed"] == 6,
          (e40h, r40h["containers_needed"]))
    check("严格单调性：20GP柜数 > 40GP柜数 > 40HQ柜数 且 单柜上限 40HQ > 40GP > 20GP",
          r20["containers_needed"] > r40g["containers_needed"] > r40h["containers_needed"]
          and e40h["container_cap_sqm"] > e40g["container_cap_sqm"] > e20["container_cap_sqm"],
          (r20["containers_needed"], r40g["containers_needed"], r40h["containers_needed"]))

    print("2. 用户截图原样参数（50mm×5m×1m, 5,000㎡, 残留单重 32.91 kg/㎡）")
    it_user = dict(it_norm, weight_kg_m2=32.91)
    u20 = packing.calculate_packing(c, {"container_code": "20GP", "items": [it_user]})
    u40h = packing.calculate_packing(c, {"container_code": "40HQ", "items": [it_user]})
    u40h_25 = packing.calculate_packing(c, {"container_code": "40HQ", "weight_limit_kg": 25000, "items": [it_user]})
    check("20GP(默认21.7t): vol_cap=410, 需13柜",
          u20["items"][0]["vol_cap_sqm"] == 410 and u20["containers_needed"] == 13,
          (u20["items"][0]["vol_cap_sqm"], u20["containers_needed"]))
    check("40HQ(默认26.5t): vol_cap=960, wt_cap≈805.23, 限重瓶颈, 需7柜",
          u40h["items"][0]["vol_cap_sqm"] == 960
          and abs(u40h["items"][0]["wt_cap_sqm"] - 805.23) < 0.2
          and u40h["items"][0]["bottleneck"] == "限重瓶颈"
          and u40h["containers_needed"] == 7,
          (u40h["items"][0], u40h["containers_needed"]))
    check("40HQ(手填25t): wt_cap≈759.65, 需7柜且不同于20GP(13柜)",
          abs(u40h_25["items"][0]["wt_cap_sqm"] - 759.65) < 0.2
          and u40h_25["containers_needed"] == 7
          and u20["containers_needed"] != u40h_25["containers_needed"],
          (u40h_25["items"][0]["wt_cap_sqm"], u40h_25["containers_needed"]))

    print("3. 3D 排布与重心平衡校验（40HQ 满柜 5m 岩棉板）")
    b0 = r40h["containers"][0]
    pls = b0["placements"]
    sp = r40h["container"]
    cog = b0["cog"]
    bounds_ok = all(
        0 <= p["x_mm"] and p["x_mm"] + p["dx_mm"] <= sp["inner_len_mm"] + 1
        and 0 <= p["z_mm"] and p["z_mm"] + p["dz_mm"] <= sp["inner_w_mm"] + 1
        and 0 <= p["y_mm"] and p["y_mm"] + p["dy_mm"] <= sp["inner_h_mm"] + 1
        for p in pls
    )
    check("生成 4 个包件(2段×2排)且后段 x_mm > 5000",
          len(pls) == 4 and max(p["x_mm"] for p in pls) > 5000,
          [(p["bay"], p["col"], p["x_mm"], p["z_mm"]) for p in pls])
    check("所有 3D 包件严格位于容器边界内且重心均衡",
          bounds_ok and cog["balanced"] is True,
          (bounds_ok, cog))

    print("4. 超长板物理拦截与 6.0m 省柜提示")
    over = packing.calculate_packing(c, {
        "container_code": "20GP",
        "items": [{"name": "10m超长板", "kind": "sandwich_wall", "thickness_mm": 50, "width_mm": 1000, "length_m": 10.0, "qty_sqm": 500, "weight_kg_m2": 14.5}],
    })
    check("10m 板切 20GP：cannot_fit=True, oversize_length=True, 0柜, 含超长不可装告警",
          over["items"][0]["cannot_fit"] is True
          and over["items"][0]["oversize_length"] is True
          and over["containers_needed"] == 0
          and len(over["unfit_items"]) == 1
          and any("超长不可装" in w for w in over["warnings"]),
          over)

    opt6 = packing.calculate_packing(c, {
        "container_code": "40HQ",
        "items": [{"name": "6m墙板", "kind": "sandwich_wall", "thickness_mm": 50, "width_mm": 1000, "length_m": 6.0, "qty_sqm": 600, "weight_kg_m2": 14.5}],
    })
    check("6.0m 板装 40HQ：len_bays=1 且提示省柜建议 ≤ 5.90m",
          opt6["items"][0]["len_bays"] == 1
          and any("省柜建议" in w and "5.90m" in w for w in opt6["warnings"]),
          (opt6["items"][0]["len_bays"], opt6["warnings"]))

    print("5. 宽度列数校验、屋面瓦楞板与单板容积缩放")
    w1200 = packing.calculate_packing(c, {
        "container_code": "40HQ",
        "items": [{"name": "1200mm宽墙板", "kind": "sandwich_wall", "thickness_mm": 50, "width_mm": 1200, "length_m": 5.0, "qty_sqm": 500, "weight_kg_m2": 14.5}],
    })
    check("1200mm 宽板在 40HQ 自动降为 1 排防穿模",
          w1200["items"][0]["cols"] == 1,
          w1200["items"][0]["cols"])

    rf20 = packing.calculate_packing(c, {
        "container_code": "20GP",
        "items": [{"name": "50mm屋面", "kind": "sandwich_roof", "thickness_mm": 50, "width_mm": 1000, "length_m": 5.0, "qty_sqm": 500, "weight_kg_m2": 16.0}],
    })
    rf40 = packing.calculate_packing(c, {
        "container_code": "40HQ",
        "items": [{"name": "50mm屋面", "kind": "sandwich_roof", "thickness_mm": 50, "width_mm": 1000, "length_m": 5.0, "qty_sqm": 500, "weight_kg_m2": 16.0}],
    })
    check("50mm 屋面瓦楞板：40HQ=34块/包, 20GP=30块/包",
          rf40["items"][0]["pcs_per_bundle"] == 34 and rf20["items"][0]["pcs_per_bundle"] == 30,
          (rf40["items"][0]["pcs_per_bundle"], rf20["items"][0]["pcs_per_bundle"]))

    sg20 = packing.calculate_packing(c, {
        "container_code": "20GP",
        "items": [{"name": "DW-19单板", "kind": "single_fixed_2200", "thickness_mm": 0.5, "width_mm": 468, "length_m": 5.0, "qty_sqm": 1800, "weight_kg_m2": 5.03}],
    })
    sg40 = packing.calculate_packing(c, {
        "container_code": "40HQ",
        "items": [{"name": "DW-19单板", "kind": "single_fixed_2200", "thickness_mm": 0.5, "width_mm": 468, "length_m": 5.0, "qty_sqm": 1800, "weight_kg_m2": 5.03}],
    })
    check("single_fixed_2200 容积随柜型缩放：20GP < 40HQ 且 20GP 约 957㎡",
          950 <= sg20["items"][0]["vol_cap_sqm"] <= 965 and sg40["items"][0]["vol_cap_sqm"] == 2200
          and sg20["containers_needed"] > sg40["containers_needed"],
          (sg20["items"][0]["vol_cap_sqm"], sg40["items"][0]["vol_cap_sqm"], sg20["containers_needed"], sg40["containers_needed"]))

finally:
    c.close()
    try:
        os.unlink(tmp.name)
    except OSError:
        pass

print(f"\n总计：通过 {len(PASS)} 项，失败 {len(FAIL)} 项")
if FAIL:
    sys.exit(1)
