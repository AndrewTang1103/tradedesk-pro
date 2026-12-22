# -*- coding: utf-8 -*-
"""集装箱装箱核算与钢托盘包装规则模块（v7.0）。

对齐《板材包装》及《单板板型价格计算》中的真实业务口径：
1. 夹芯墙板（无瓦楞，钢托盘，单包高 2400mm，2 列）：按厚度查表或 floor(2400 / t) 计算单包块数、单柜面积及单方包装费。
2. 夹芯屋面板（42mm 瓦楞扣合，钢托盘）：按扣合高度表（50→34, 60→30, 75→24, 100→20, 120→16, 150→14, 200→10）计算单柜面积。
3. 单板板型：按 20 吨载重上限（20000 / 平米重）或体积上限（如 DW-19 / DW65-300 限 2200㎡）取最小值核定单柜装量。
4. 支持多品项自动分柜（FFD 启发式），生成每柜载重率、容积率、包装费与标准 Excel 装箱单导出。
"""
from __future__ import annotations

import json
import math
from datetime import datetime
from urllib.parse import quote

from core import now_str
import quote_seed_data as seed
import xlsx

SCHEMA = """
CREATE TABLE IF NOT EXISTS container_specs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    inner_len_mm REAL DEFAULT 12032,
    inner_w_mm REAL DEFAULT 2352,
    inner_h_mm REAL DEFAULT 2698,
    max_weight_kg REAL DEFAULT 26500,
    volume_m3 REAL DEFAULT 76.3,
    default_pallet_fee_cny REAL DEFAULT 4000,
    is_default INTEGER DEFAULT 0,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS packing_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    category TEXT DEFAULT 'sandwich',
    bundle_max_h_mm REAL DEFAULT 2400,
    wave_h_mm REAL DEFAULT 0,
    pallet_cols INTEGER DEFAULT 2,
    pallet_fee_cny REAL DEFAULT 4000,
    weight_limit_kg REAL DEFAULT 20000,
    volume_cap_sqm REAL DEFAULT 0,
    table_json TEXT DEFAULT '[]',
    notes TEXT DEFAULT '',
    is_builtin INTEGER DEFAULT 1,
    deleted_at TEXT DEFAULT '',
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS packing_plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_no TEXT NOT NULL UNIQUE,
    title TEXT DEFAULT '',
    quotation_id INTEGER,
    container_code TEXT DEFAULT '40HQ',
    weight_limit_kg REAL DEFAULT 20000,
    pallet_fee_cny REAL DEFAULT 4000,
    containers_needed INTEGER DEFAULT 0,
    total_sqm REAL DEFAULT 0,
    total_weight_kg REAL DEFAULT 0,
    max_weight_util REAL DEFAULT 0,
    max_vol_util REAL DEFAULT 0,
    total_pallet_fee_cny REAL DEFAULT 0,
    result_json TEXT DEFAULT '{}',
    remark TEXT DEFAULT '',
    deleted_at TEXT DEFAULT '',
    created_at TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS packing_plan_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id INTEGER NOT NULL,
    profile_code TEXT DEFAULT '',
    name TEXT DEFAULT '',
    kind TEXT DEFAULT 'sandwich_wall',
    thickness_mm REAL DEFAULT 50,
    width_mm REAL DEFAULT 1000,
    length_m REAL DEFAULT 10.0,
    qty_sqm REAL DEFAULT 0,
    weight_kg_m2 REAL DEFAULT 12.0,
    sort_order INTEGER DEFAULT 0,
    deleted_at TEXT DEFAULT ''
);
"""


def ensure(c) -> None:
    c.executescript(SCHEMA)
    now = now_str()
    if not c.execute("SELECT 1 FROM container_specs LIMIT 1").fetchone():
        for sp in seed.CONTAINER_SPECS:
            c.execute(
                "INSERT OR IGNORE INTO container_specs(code,name,inner_len_mm,inner_w_mm,inner_h_mm,"
                "max_weight_kg,volume_m3,default_pallet_fee_cny,is_default,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (sp["code"], sp["name"], sp["inner_len_mm"], sp["inner_w_mm"], sp["inner_h_mm"],
                 sp["max_weight_kg"], sp["volume_m3"], sp["default_pallet_fee_cny"], sp["is_default"], now),
            )
    if not c.execute("SELECT 1 FROM packing_rules LIMIT 1").fetchone():
        rules = [
            ("sandwich_wall", "夹芯墙板 · 无瓦楞钢托盘", "sandwich", 2400, 0, 2, 4000, 20000, 0,
             seed.WALL_PACK_TABLE, "按单包高2400mm、双排1m宽计算，标准长10m，4000元/柜分摊"),
            ("sandwich_roof", "夹芯屋面板 · 42mm瓦楞扣合钢托盘", "sandwich", 2400, 42, 2, 4000, 20000, 0,
             seed.ROOF_PACK_TABLE, "带42mm瓦楞扣合，单包块数随扣合高度折算"),
            ("single_fixed_2200", "单板 · 体积上限 2200㎡（如DW-19/DW65）", "single", 0, 0, 2, 0, 20000, 2200,
             [], "受板块波形占用体积约束，单柜以 2200㎡ 与 20 吨双重取小"),
            ("single_weight_20t", "单板 · 20吨载重优先（如OTW/OTN/D36）", "single", 0, 0, 2, 0, 20000, 0,
             [], "单板紧密叠放，以 20000kg / 平米重 核定单柜装箱面积"),
        ]
        for code, name, cat, max_h, wave_h, cols, fee, wt_lim, vcap, tbl, note in rules:
            c.execute(
                "INSERT OR IGNORE INTO packing_rules(code,name,category,bundle_max_h_mm,wave_h_mm,"
                "pallet_cols,pallet_fee_cny,weight_limit_kg,volume_cap_sqm,table_json,notes,is_builtin,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,1,?)",
                (code, name, cat, max_h, wave_h, cols, fee, wt_lim, vcap,
                 json.dumps(tbl, ensure_ascii=False), note, now),
            )


def _lookup_bundle_pcs(kind: str, thickness_mm: float, rule_row: dict) -> int:
    tbl = rule_row.get("table") or []
    t = float(thickness_mm or 50)
    for r in tbl:
        if abs(float(r["thickness_mm"]) - t) < 1e-6:
            return int(r["pcs_per_bundle"])
    max_h = float(rule_row.get("bundle_max_h_mm") or 2400)
    if kind == "sandwich_roof":
        wave = float(rule_row.get("wave_h_mm") or 42)
        return max(1, int(math.floor(max_h / max(t * 2 + wave, 1.0)) * 2))
    return max(1, int(math.floor(max_h / max(t, 1.0))))


def evaluate_item_capacity(item: dict, container: dict, rules_map: dict, weight_limit_override: float | None, pallet_fee_override: float | None) -> dict:
    kind = (item.get("kind") or "sandwich_wall").strip()
    rule = rules_map.get(kind) or rules_map.get("sandwich_wall") or {}
    t_mm = float(item.get("thickness_mm") or 50)
    w_mm = float(item.get("width_mm") or 1000)
    length_m = float(item.get("length_m") or 10.0)
    qty_sqm = max(0.0, float(item.get("qty_sqm") or 0))
    unit_w = max(0.01, float(item.get("weight_kg_m2") or 12.0))
    w_lim = float(weight_limit_override or rule.get("weight_limit_kg") or container.get("max_weight_kg") or 20000)
    pallet_fee = float(pallet_fee_override if pallet_fee_override is not None else (rule.get("pallet_fee_cny") or container.get("default_pallet_fee_cny") or 4000))
    cols = int(rule.get("pallet_cols") or 2)

    warnings = []
    max_len_m = float(container.get("inner_len_mm") or 12032) / 1000.0
    if length_m > max_len_m - 0.15:
        warnings.append(f"板长 {length_m:.2f}m 接近或超出 {container['code']} 内长 {max_len_m:.2f}m")

    if kind in ("sandwich_wall", "sandwich_roof"):
        pcs_bundle = _lookup_bundle_pcs(kind, t_mm, rule)
        w_m = max(0.2, w_mm / 1000.0)
        vol_cap_sqm = round(pcs_bundle * length_m * w_m * cols, 2)
        wt_cap_sqm = round(w_lim / unit_w, 2)
        cap_sqm = min(vol_cap_sqm, wt_cap_sqm) if wt_cap_sqm > 0 else vol_cap_sqm
        bottleneck = "体积/托盘高限" if vol_cap_sqm <= wt_cap_sqm else "限重瓶颈"
        fee_per_sqm = round(pallet_fee / vol_cap_sqm, 4) if vol_cap_sqm > 0 else 0.0
        pack_desc = f"钢托盘 · 每包{pcs_bundle}块 · 2排 · 单柜上限{cap_sqm:.0f}㎡"
    else:
        pcs_bundle = 0
        wt_cap_sqm = round(w_lim / unit_w, 2)
        vcap = float(item.get("pack_cap_sqm") or rule.get("volume_cap_sqm") or 0)
        if vcap > 0:
            cap_sqm = min(vcap, wt_cap_sqm)
            bottleneck = "体积上限" if vcap <= wt_cap_sqm else "限重瓶颈"
        else:
            cap_sqm = wt_cap_sqm
            bottleneck = "限重瓶颈"
        vol_cap_sqm = cap_sqm
        fee_per_sqm = 0.0
        pack_desc = f"紧贴裸装/木垫 · 单柜按{w_lim/1000:.1f}t上限可装{cap_sqm:.0f}㎡"

    total_wt = round(qty_sqm * unit_w, 2)
    container_share = round(qty_sqm / max(cap_sqm, 1e-6), 4)
    vol_share = round(qty_sqm / max(vol_cap_sqm, 1e-6), 4)
    wt_share = round(total_wt / max(w_lim, 1e-6), 4)
    est_fee = round(qty_sqm * fee_per_sqm, 2)

    return {
        "profile_code": item.get("profile_code") or "",
        "name": item.get("name") or "未命名板材",
        "kind": kind,
        "thickness_mm": t_mm,
        "width_mm": w_mm,
        "length_m": length_m,
        "qty_sqm": qty_sqm,
        "weight_kg_m2": unit_w,
        "total_weight_kg": total_wt,
        "pcs_per_bundle": pcs_bundle,
        "vol_cap_sqm": vol_cap_sqm,
        "wt_cap_sqm": wt_cap_sqm,
        "container_cap_sqm": round(cap_sqm, 2),
        "container_share": container_share,
        "vol_share": vol_share,
        "wt_share": wt_share,
        "bottleneck": bottleneck,
        "fee_per_sqm": fee_per_sqm,
        "pallet_fee_cny": est_fee,
        "pack_desc": pack_desc,
        "warnings": warnings,
    }


def calculate_packing(c, payload: dict) -> dict:
    ensure(c)
    ccode = (payload.get("container_code") or "40HQ").strip()
    crow = c.execute("SELECT * FROM container_specs WHERE code=?", (ccode,)).fetchone()
    if not crow:
        crow = c.execute("SELECT * FROM container_specs WHERE is_default=1 LIMIT 1").fetchone()
    container = dict(crow)
    rules_map = {}
    for r in c.execute("SELECT * FROM packing_rules WHERE COALESCE(deleted_at,'')=''").fetchall():
        d = dict(r)
        d["table"] = json.loads(d.pop("table_json") or "[]")
        rules_map[d["code"]] = d

    w_lim = payload.get("weight_limit_kg")
    w_lim = float(w_lim) if w_lim not in (None, "", 0, "0") else None
    p_fee = payload.get("pallet_fee_cny")
    p_fee = float(p_fee) if p_fee not in (None, "") else None

    raw_items = [x for x in (payload.get("items") or []) if float(x.get("qty_sqm") or 0) > 0]
    evaluated = [evaluate_item_capacity(it, container, rules_map, w_lim, p_fee) for it in raw_items]

    # 按货量占比拆分并 First-Fit Decreasing 装入集装箱
    slices = []
    for ev in evaluated:
        cap_sqm = max(ev["container_cap_sqm"], 1.0)
        rem_sqm = ev["qty_sqm"]
        rem_wt = ev["total_weight_kg"]
        part = 1
        while rem_sqm > 1e-4:
            take_sqm = min(rem_sqm, cap_sqm)
            ratio = take_sqm / ev["qty_sqm"] if ev["qty_sqm"] > 0 else 1.0
            take_wt = round(ev["total_weight_kg"] * ratio, 2)
            take_share = take_sqm / cap_sqm
            take_vol = ev["vol_share"] * ratio
            take_fee = round(take_sqm * ev["fee_per_sqm"], 2)
            slices.append({
                "profile_code": ev["profile_code"],
                "name": ev["name"] + (f" (批#{part})" if ev["qty_sqm"] > cap_sqm else ""),
                "kind": ev["kind"],
                "thickness_mm": ev["thickness_mm"],
                "width_mm": ev["width_mm"],
                "length_m": ev["length_m"],
                "qty_sqm": round(take_sqm, 2),
                "weight_kg": take_wt,
                "share": take_share,
                "vol_share": take_vol,
                "pallet_fee_cny": take_fee,
                "pcs_per_bundle": ev["pcs_per_bundle"],
            })
            rem_sqm -= take_sqm
            rem_wt -= take_wt
            part += 1

    slices.sort(key=lambda s: s["share"], reverse=True)
    eff_w_lim = float(w_lim or 20000)
    eff_p_fee = float(p_fee if p_fee is not None else container.get("default_pallet_fee_cny") or 4000)
    bins = []
    for sl in slices:
        placed = False
        for b in bins:
            if b["used_share"] + sl["share"] <= 1.0001 and b["used_weight_kg"] + sl["weight_kg"] <= eff_w_lim + 1e-6:
                b["items"].append(sl)
                b["used_share"] += sl["share"]
                b["used_vol_share"] += sl["vol_share"]
                b["used_weight_kg"] += sl["weight_kg"]
                b["used_sqm"] += sl["qty_sqm"]
                b["pallet_fee_cny"] += sl["pallet_fee_cny"]
                placed = True
                break
        if not placed:
            bins.append({
                "index": len(bins) + 1,
                "container_code": container["code"],
                "items": [sl],
                "used_share": sl["share"],
                "used_vol_share": sl["vol_share"],
                "used_weight_kg": sl["weight_kg"],
                "used_sqm": sl["qty_sqm"],
                "pallet_fee_cny": sl["pallet_fee_cny"],
            })

    for b in bins:
        b["used_sqm"] = round(b["used_sqm"], 2)
        b["used_weight_kg"] = round(b["used_weight_kg"], 2)
        b["weight_util_pct"] = round(min(100.0, b["used_weight_kg"] / max(eff_w_lim, 1) * 100.0), 1)
        b["vol_util_pct"] = round(min(100.0, b["used_vol_share"] * 100.0), 1)
        b["fill_pct"] = round(min(100.0, max(b["weight_util_pct"], b["vol_util_pct"])), 1)
        b["pallet_fee_cny"] = round(b["pallet_fee_cny"], 2)
        _build_3d_layout(b, container)

    total_sqm = round(sum(e["qty_sqm"] for e in evaluated), 2)
    total_wt = round(sum(e["total_weight_kg"] for e in evaluated), 2)
    total_fee = round(sum(e["pallet_fee_cny"] for e in evaluated), 2)
    avg_wt_util = round(sum(b["weight_util_pct"] for b in bins) / len(bins), 1) if bins else 0.0
    avg_vol_util = round(sum(b["vol_util_pct"] for b in bins) / len(bins), 1) if bins else 0.0

    return {
        "ok": True,
        "container": container,
        "weight_limit_kg": eff_w_lim,
        "default_pallet_fee_cny": eff_p_fee,
        "containers_needed": len(bins),
        "total_sqm": total_sqm,
        "total_weight_kg": total_wt,
        "total_weight_tons": round(total_wt / 1000.0, 2),
        "avg_weight_util": avg_wt_util,
        "avg_vol_util": avg_vol_util,
        "total_pallet_fee_cny": total_fee,
        "items": evaluated,
        "containers": bins,
    }


def _build_3d_layout(bin_obj: dict, container: dict) -> None:
    """基于重底优先 + 双排极值点 (Extreme Point) 算法生成物理可装包件 3D 坐标与重心校验。"""
    L = float(container.get("inner_len_mm") or 12032.0)
    W = float(container.get("inner_w_mm") or 2352.0)
    H = float(container.get("inner_h_mm") or 2698.0)
    max_stack_h = min(H - 60.0, 2400.0)
    skid_h = 100.0
    col_w = round((W - 140.0) / 2.0, 1)
    palette = ["#2563eb", "#059669", "#d97706", "#7c3aed", "#0891b2", "#dc2626"]

    ordered = sorted(bin_obj.get("items") or [], key=lambda x: -float(x.get("weight_kg") or 0.0))
    # 每个排位分前/后两段极值点高度状态: col_bays[col] = [(x_start, x_end, cur_y)]
    col_y = [0.0, 0.0]
    col_layers = [0, 0]
    col_bay_x = [[60.0, 60.0], [60.0, 60.0]]  # [short_front_x, short_rear_x]
    placements: list[dict] = []

    def _place_piece(it: dict, sku_idx: int, col: int, qty_s: float, wt_s: float, frac_h: float, is_sandwich: bool):
        len_mm = min(max(float(it.get("length_m") or 10.0) * 1000.0, 1200.0), L - 120.0)
        wid_mm = min(max(float(it.get("width_mm") or 1000.0), 480.0), col_w)
        z_base = 55.0 + col * (col_w + 30.0) + max(0.0, (col_w - wid_mm) * 0.5)
        raw_dy = max(180.0, round(frac_h * (max_stack_h - skid_h), 1))

        # 短板 (< (L - 180)/2) 支持同层前后分段装入；长板沿全箱高堆叠
        x_pos = 60.0
        if len_mm <= (L - 180.0) * 0.5 and col_bay_x[col][0] + len_mm + 40.0 <= L * 0.5:
            x_pos = col_bay_x[col][0]
            col_bay_x[col][0] += len_mm + 40.0
        elif col_y[col] + raw_dy + 20.0 > max_stack_h:
            # 另一排若有富裕高度则均衡移位过去
            other = 1 - col
            if col_y[other] < col_y[col]:
                col = other
                z_base = 55.0 + col * (col_w + 30.0) + max(0.0, (col_w - wid_mm) * 0.5)

        y_base = col_y[col]
        is_ground = y_base < 1.0
        eff_dy = min(raw_dy, max(160.0, max_stack_h - y_base - (skid_h if is_ground else 0.0)))
        if eff_dy < 120.0:
            y_base = max(0.0, max_stack_h - 140.0)
            eff_dy = 130.0

        bundle_h = eff_dy + (skid_h if is_ground else 0.0)
        col_layers[col] += 1
        col_y[col] = min(max_stack_h, y_base + bundle_h + 16.0)

        t_mm = max(0.4, float(it.get("thickness_mm") or 50.0))
        pcs_est = int(round(float(it.get("pcs_per_bundle") or 0) * (qty_s / max(float(it.get("qty_sqm") or 1.0), 1.0))))
        if pcs_est <= 0:
            area_1 = max(0.5, (wid_mm / 1000.0) * (len_mm / 1000.0))
            pcs_est = max(1, int(round(qty_s / area_1)))

        placements.append({
            "step": len(placements) + 1,
            "name": it.get("name") or "",
            "profile_code": it.get("profile_code") or "",
            "kind": it.get("kind") or "sandwich_wall",
            "is_sandwich": is_sandwich,
            "col": col,
            "layer": col_layers[col],
            "has_pallet": is_ground,
            "x_mm": round(x_pos, 1),
            "y_mm": round(y_base, 1),
            "z_mm": round(z_base, 1),
            "dx_mm": round(len_mm, 1),
            "dy_mm": round(bundle_h, 1),
            "dz_mm": round(wid_mm, 1),
            "qty_sqm": round(qty_s, 1),
            "weight_kg": round(wt_s, 1),
            "thickness_mm": t_mm,
            "pcs": pcs_est,
            "color_hex": palette[sku_idx % len(palette)],
        })

    for s_idx, it in enumerate(ordered):
        share = max(0.06, min(1.0, float(it.get("vol_share") or it.get("share") or 0.25)))
        qty_s = float(it.get("qty_sqm") or 0.0)
        wt_s = float(it.get("weight_kg") or 0.0)
        is_sw = str(it.get("kind") or "").startswith("sandwich")
        # 若该批次占半柜以上且总排数均空，自然拆成左/右双排均衡配重（对齐真实双排托盘）
        if share >= 0.42 or (qty_s >= 300 and abs(col_y[0] - col_y[1]) < 150.0):
            _place_piece(it, s_idx, 0, qty_s * 0.5, wt_s * 0.5, share, is_sw)
            _place_piece(it, s_idx, 1, qty_s * 0.5, wt_s * 0.5, share, is_sw)
        else:
            pick_col = 0 if col_y[0] <= col_y[1] else 1
            _place_piece(it, s_idx, pick_col, qty_s, wt_s, share * 2.0, is_sw)

    tot_w = sum(p["weight_kg"] for p in placements)
    if tot_w > 0:
        cx = sum((p["x_mm"] + p["dx_mm"] * 0.5) * p["weight_kg"] for p in placements) / tot_w
        cy = sum((p["y_mm"] + p["dy_mm"] * 0.5) * p["weight_kg"] for p in placements) / tot_w
        cz = sum((p["z_mm"] + p["dz_mm"] * 0.5) * p["weight_kg"] for p in placements) / tot_w
        long_pct = round(((cx - L * 0.5) / L) * 100.0, 1)
        lat_pct = round(((cz - W * 0.5) / W) * 100.0, 1)
    else:
        cx, cy, cz, long_pct, lat_pct = L * 0.5, H * 0.3, W * 0.5, 0.0, 0.0

    bin_obj["placements"] = placements
    bin_obj["cog"] = {
        "x_mm": round(cx, 1),
        "y_mm": round(cy, 1),
        "z_mm": round(cz, 1),
        "long_offset_pct": long_pct,
        "lat_offset_pct": lat_pct,
        "balanced": abs(long_pct) <= 12.0 and abs(lat_pct) <= 10.0,
    }


def _next_plan_no(c) -> str:
    yr = datetime.now().strftime("%Y")
    rows = c.execute("SELECT plan_no FROM packing_plans WHERE plan_no LIKE ?", (f"PK-{yr}-%",)).fetchall()
    mx = 0
    for r in rows:
        try:
            mx = max(mx, int(r["plan_no"].rsplit("-", 1)[-1]))
        except Exception:
            pass
    return f"PK-{yr}-{mx + 1:03d}"


def _handle_get(c, path: str, q: dict):
    ensure(c)
    if path == "/api/packing/config":
        specs = [dict(r) for r in c.execute("SELECT * FROM container_specs ORDER BY id").fetchall()]
        rules = []
        for r in c.execute("SELECT * FROM packing_rules WHERE COALESCE(deleted_at,'')='' ORDER BY id").fetchall():
            d = dict(r)
            d["table"] = json.loads(d.pop("table_json") or "[]")
            rules.append(d)
        return {
            "ok": True,
            "containers": specs,
            "rules": rules,
            "wall_table": seed.WALL_PACK_TABLE,
            "roof_table": seed.ROOF_PACK_TABLE,
            "next_plan_no": _next_plan_no(c),
        }
    if path == "/api/packing/plans":
        rows = [dict(r) for r in c.execute(
            "SELECT * FROM packing_plans WHERE COALESCE(deleted_at,'')='' ORDER BY id DESC LIMIT 100"
        )]
        return {"ok": True, "items": rows}
    if path == "/api/packing/plan":
        pid = int(q.get("id") or 0)
        head = c.execute("SELECT * FROM packing_plans WHERE id=? AND COALESCE(deleted_at,'')=''", (pid,)).fetchone()
        if not head:
            return {"ok": False, "message": "装箱方案不存在"}
        items = [dict(r) for r in c.execute(
            "SELECT * FROM packing_plan_items WHERE plan_id=? AND COALESCE(deleted_at,'')='' ORDER BY sort_order, id",
            (pid,),
        )]
        d = dict(head)
        d["result"] = json.loads(d.pop("result_json") or "{}")
        return {"ok": True, "plan": d, "items": items}
    if path == "/api/packing/export.xlsx":
        pid = int(q.get("id") or 0)
        head = c.execute("SELECT * FROM packing_plans WHERE id=?", (pid,)).fetchone()
        if not head:
            return {"ok": False, "message": "装箱方案不存在"}
        res = json.loads(head["result_json"] or "{}")
        containers = res.get("containers") or []
        eval_items = res.get("items") or []
        bin_rows = []
        for b in containers:
            for it in b.get("items", []):
                bin_rows.append([
                    f"柜 #{b['index']} ({b['container_code']})",
                    it["profile_code"], it["name"], it["thickness_mm"], it["length_m"],
                    it["qty_sqm"], it["weight_kg"], f"{b['weight_util_pct']}%", f"{b['vol_util_pct']}%",
                    it["pallet_fee_cny"],
                ])
        data = xlsx.build_xlsx([
            {
                "name": "分柜装箱明细",
                "columns": [
                    ("集装箱编号", 18), ("版型编码", 18), ("品名/版型", 28), ("厚度(mm)", 10),
                    ("板长(m)", 10), ("装货面积(㎡)", 14), ("货物毛重(kg)", 14),
                    ("整柜载重率", 12), ("整柜容积率", 12), ("托盘包装费(CNY)", 16),
                ],
                "rows": bin_rows or [["暂无", "", "", "", "", "", "", "", "", ""]],
            },
            {
                "name": "物料核算汇总",
                "columns": [
                    ("品名", 26), ("包装方式", 26), ("单包块数", 12), ("总面积(㎡)", 12),
                    ("单柜上限(㎡)", 14), ("占柜系数", 12), ("瓶颈类型", 14), ("包装费(CNY)", 14),
                ],
                "rows": [
                    [it["name"], it["pack_desc"], it["pcs_per_bundle"] or "散装", it["qty_sqm"],
                     it["container_cap_sqm"], it["container_share"], it["bottleneck"], it["pallet_fee_cny"]]
                    for it in eval_items
                ],
            },
        ])
        return {
            "__binary__": True, "data": data,
            "ctype": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "headers": {"Content-Disposition": "attachment; filename*=UTF-8''" + quote(f"{head['plan_no']}_装箱清单.xlsx")},
        }
    return None


def _handle_post(c, path: str, b: dict, user=None):
    ensure(c)
    now = now_str()
    if path == "/api/packing/calculate":
        return calculate_packing(c, b)
    if path == "/api/packing/container/save":
        code = (b.get("code") or "").strip().upper()
        name = (b.get("name") or "").strip()
        if not code or not name:
            return {"ok": False, "message": "柜型代码和名称不能为空"}
        c.execute(
            "INSERT INTO container_specs(code,name,inner_len_mm,inner_w_mm,inner_h_mm,max_weight_kg,volume_m3,default_pallet_fee_cny,is_default,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(code) DO UPDATE SET name=excluded.name,"
            "inner_len_mm=excluded.inner_len_mm,inner_w_mm=excluded.inner_w_mm,inner_h_mm=excluded.inner_h_mm,"
            "max_weight_kg=excluded.max_weight_kg,volume_m3=excluded.volume_m3,"
            "default_pallet_fee_cny=excluded.default_pallet_fee_cny,updated_at=excluded.updated_at",
            (code, name, float(b.get("inner_len_mm") or 12032), float(b.get("inner_w_mm") or 2352),
             float(b.get("inner_h_mm") or 2698), float(b.get("max_weight_kg") or 26500),
             float(b.get("volume_m3") or 76.3), float(b.get("default_pallet_fee_cny") or 4000),
             1 if b.get("is_default") else 0, now),
        )
        return {"ok": True, "message": "柜型规格已保存"}
    if path == "/api/packing/rule/save":
        code = (b.get("code") or "").strip()
        name = (b.get("name") or "").strip()
        if not code or not name:
            return {"ok": False, "message": "包装规则编码与名称不能为空"}
        c.execute(
            "INSERT INTO packing_rules(code,name,category,bundle_max_h_mm,wave_h_mm,pallet_cols,"
            "pallet_fee_cny,weight_limit_kg,volume_cap_sqm,notes,is_builtin,deleted_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,0,'',?) ON CONFLICT(code) DO UPDATE SET name=excluded.name,"
            "bundle_max_h_mm=excluded.bundle_max_h_mm,wave_h_mm=excluded.wave_h_mm,pallet_cols=excluded.pallet_cols,"
            "pallet_fee_cny=excluded.pallet_fee_cny,weight_limit_kg=excluded.weight_limit_kg,"
            "volume_cap_sqm=excluded.volume_cap_sqm,notes=excluded.notes,deleted_at='',updated_at=excluded.updated_at",
            (code, name, b.get("category") or "sandwich", float(b.get("bundle_max_h_mm") or 2400),
             float(b.get("wave_h_mm") or 0), int(b.get("pallet_cols") or 2),
             float(b.get("pallet_fee_cny") or 4000), float(b.get("weight_limit_kg") or 20000),
             float(b.get("volume_cap_sqm") or 0), b.get("notes") or "", now),
        )
        return {"ok": True, "message": "包装规则已保存"}
    if path == "/api/packing/plan/save":
        res = calculate_packing(c, b)
        pno = (b.get("plan_no") or "").strip() or _next_plan_no(c)
        pid = int(b.get("id") or 0)
        title = (b.get("title") or pno).strip()
        if pid:
            c.execute(
                "UPDATE packing_plans SET title=?,quotation_id=?,container_code=?,weight_limit_kg=?,"
                "pallet_fee_cny=?,containers_needed=?,total_sqm=?,total_weight_kg=?,max_weight_util=?,"
                "max_vol_util=?,total_pallet_fee_cny=?,result_json=?,remark=?,updated_at=? WHERE id=?",
                (title, b.get("quotation_id") or None, res["container"]["code"], res["weight_limit_kg"],
                 res["default_pallet_fee_cny"], res["containers_needed"], res["total_sqm"],
                 res["total_weight_kg"], res["avg_weight_util"], res["avg_vol_util"],
                 res["total_pallet_fee_cny"], json.dumps(res, ensure_ascii=False), b.get("remark") or "", now, pid),
            )
            c.execute("DELETE FROM packing_plan_items WHERE plan_id=?", (pid,))
        else:
            cur = c.execute(
                "INSERT INTO packing_plans(plan_no,title,quotation_id,container_code,weight_limit_kg,"
                "pallet_fee_cny,containers_needed,total_sqm,total_weight_kg,max_weight_util,max_vol_util,"
                "total_pallet_fee_cny,result_json,remark,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (pno, title, b.get("quotation_id") or None, res["container"]["code"], res["weight_limit_kg"],
                 res["default_pallet_fee_cny"], res["containers_needed"], res["total_sqm"],
                 res["total_weight_kg"], res["avg_weight_util"], res["avg_vol_util"],
                 res["total_pallet_fee_cny"], json.dumps(res, ensure_ascii=False), b.get("remark") or "", now, now),
            )
            pid = cur.lastrowid
        for idx, it in enumerate(b.get("items") or [], 1):
            c.execute(
                "INSERT INTO packing_plan_items(plan_id,profile_code,name,kind,thickness_mm,width_mm,"
                "length_m,qty_sqm,weight_kg_m2,sort_order) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (pid, it.get("profile_code") or "", it.get("name") or "", it.get("kind") or "sandwich_wall",
                 float(it.get("thickness_mm") or 50), float(it.get("width_mm") or 1000),
                 float(it.get("length_m") or 10), float(it.get("qty_sqm") or 0),
                 float(it.get("weight_kg_m2") or 12), idx),
            )
        return {"ok": True, "id": pid, "plan_no": pno, "result": res, "message": "装箱方案 %s 已保存" % pno}
    if path == "/api/packing/plan/delete":
        c.execute("UPDATE packing_plans SET deleted_at=? WHERE id=?", (now, int(b.get("id") or 0)))
        return {"ok": True, "message": "装箱方案已删除"}
    return None


def get_module_spec():
    from framework import ModuleSpec
    return ModuleSpec(
        id="packing",
        name="智能装箱与托盘核算",
        version="7.0.0",
        prefix="/api/packing/",
        description="20GP/40GP/40HQ 载重与体积平衡配柜、钢托盘包装规则速查与装箱单导出",
        ensure_schema=ensure,
        handle_get=_handle_get,
        handle_post=_handle_post,
        audit_names={
            "/api/packing/plan/save": "保存装箱方案",
            "/api/packing/plan/delete": "删除装箱方案",
        },
        sub_entries=[
            {"id": "calculator", "label": "智能配柜核算"},
            {"id": "rules", "label": "钢托盘包装速查表"},
        ],
    )
