# -*- coding: utf-8 -*-
"""外贸自动报价引擎、公式配置与版型库管理（v7.0）。

特性：
1. AST 白名单安全公式求值器：支持四则运算、条件 IF/OR/AND、查表 LOOKUP 及分项透明追踪。
2. 预置源自《外贸部板材成本计价工具》《彩涂价格表2026-10-16》《安装指导费》的全量版型、11 套公式与 360+ 原料价格矩阵。
3. 支持公式在线编辑、沙盒试算、版型 CRUD 与 Excel/CSV/JSON 批量导入导出。
"""
from __future__ import annotations

import ast
import base64
import csv
import io
import json
import math
import re
import time
import zipfile
import xml.etree.ElementTree as ET
from collections import OrderedDict
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote
import urllib.request

from core import BASE, DATA, RES_DIR, now_str
try:
    import netfix
except Exception:
    netfix = None
import contract_doc
import quote_seed_data as seed
import quote_xlsx
import rebar_truss_data as truss_data
import steel_estimate
import xlsx

SCHEMA = """
CREATE TABLE IF NOT EXISTS quote_profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    category TEXT DEFAULT '单板',
    panel_kind TEXT DEFAULT 'single',
    material TEXT DEFAULT '彩钢板',
    density REAL DEFAULT 7.85,
    uncoiled_width_mm REAL DEFAULT 1000,
    effective_width_mm REAL DEFAULT 1000,
    thickness_options_json TEXT DEFAULT '[]',
    default_thickness REAL DEFAULT 0.5,
    default_steel_price REAL DEFAULT 6500,
    default_process_fee REAL DEFAULT 1.7,
    process_note TEXT DEFAULT '',
    formula_code TEXT DEFAULT 'single_sheet_std',
    pack_rule_code TEXT DEFAULT 'single_weight_20t',
    pack_cap_sqm REAL DEFAULT 0,
    variants_json TEXT DEFAULT '[]',
    custom_json TEXT DEFAULT '{}',
    is_builtin INTEGER DEFAULT 0,
    deleted_at TEXT DEFAULT '',
    created_at TEXT,
    updated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_qp_cat ON quote_profiles(category, deleted_at);

CREATE TABLE IF NOT EXISTS quote_formulas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    category TEXT DEFAULT '单板',
    output_unit TEXT DEFAULT '元/㎡',
    description TEXT DEFAULT '',
    expr TEXT NOT NULL,
    weight_expr TEXT DEFAULT '0',
    vars_json TEXT DEFAULT '[]',
    lookups_json TEXT DEFAULT '{}',
    is_builtin INTEGER DEFAULT 0,
    deleted_at TEXT DEFAULT '',
    created_at TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS quote_materials (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL DEFAULT 'coil',
    mill TEXT DEFAULT '',
    grade TEXT DEFAULT '',
    spec TEXT DEFAULT '',
    coating TEXT DEFAULT '',
    density TEXT DEFAULT '',
    price_50mm REAL DEFAULT 0,
    price_60plus REAL DEFAULT 0,
    price_ton REAL DEFAULT 0,
    unit TEXT DEFAULT '元/吨',
    effective_date TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    is_builtin INTEGER DEFAULT 0,
    deleted_at TEXT DEFAULT '',
    updated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_qm_kind ON quote_materials(kind, mill, deleted_at);

CREATE TABLE IF NOT EXISTS quotations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    quote_no TEXT NOT NULL UNIQUE,
    title TEXT DEFAULT '',
    customer_id INTEGER,
    customer_name TEXT DEFAULT '',
    inquiry_id INTEGER,
    incoterm TEXT DEFAULT 'FOB',
    port TEXT DEFAULT 'Tianjin / Xingang',
    currency TEXT DEFAULT 'USD',
    fx_rate REAL DEFAULT 7.1,
    target_margin REAL DEFAULT 0.14,
    valid_days INTEGER DEFAULT 15,
    freight_total REAL DEFAULT 0,
    pallet_fee_total REAL DEFAULT 0,
    install_fee_usd REAL DEFAULT 0,
    install_meta_json TEXT DEFAULT '{}',
    total_cny REAL DEFAULT 0,
    total_fx REAL DEFAULT 0,
    status TEXT DEFAULT 'draft',
    remark TEXT DEFAULT '',
    deleted_at TEXT DEFAULT '',
    created_by TEXT DEFAULT '',
    created_at TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS quotation_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    quotation_id INTEGER NOT NULL,
    profile_code TEXT DEFAULT '',
    profile_name TEXT DEFAULT '',
    formula_code TEXT DEFAULT '',
    spec_summary TEXT DEFAULT '',
    thickness_mm REAL DEFAULT 0,
    core_thickness_mm REAL DEFAULT 0,
    width_mm REAL DEFAULT 1000,
    length_m REAL DEFAULT 6.0,
    qty_sqm REAL DEFAULT 0,
    unit_cost_cny REAL DEFAULT 0,
    unit_price_fx REAL DEFAULT 0,
    weight_kg_m2 REAL DEFAULT 0,
    total_weight_kg REAL DEFAULT 0,
    subtotal_cny REAL DEFAULT 0,
    subtotal_fx REAL DEFAULT 0,
    params_json TEXT DEFAULT '{}',
    breakdown_json TEXT DEFAULT '{}',
    sort_order INTEGER DEFAULT 0,
    deleted_at TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_qi_qid ON quotation_items(quotation_id, deleted_at);
"""


def ensure(c) -> None:
    c.executescript(SCHEMA)
    now = now_str()
    for f in (seed.BUILTIN_FORMULAS + truss_data.TRUSS_FORMULAS):
        c.execute(
            "INSERT OR IGNORE INTO quote_formulas(code,name,category,output_unit,description,"
            "expr,weight_expr,vars_json,lookups_json,is_builtin,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,1,?,?)",
            (f["code"], f["name"], f["category"], f["output_unit"], f["description"],
             f["expr"], f["weight_expr"],
             json.dumps(f["vars"], ensure_ascii=False),
             json.dumps(f["lookups"], ensure_ascii=False), now, now),
        )
    all_profiles = seed.SINGLE_SHEET_PROFILES + seed.SANDWICH_PROFILES + truss_data.NEW_2025_PROFILES
    for p in all_profiles:
        custom = dict(p.get("custom") or truss_data.PROFILE_MANUAL_LINKS.get(p["code"]) or {})
        c.execute(
            "INSERT OR IGNORE INTO quote_profiles(code,name,category,panel_kind,material,density,"
            "uncoiled_width_mm,effective_width_mm,thickness_options_json,default_thickness,"
            "default_steel_price,default_process_fee,process_note,formula_code,pack_rule_code,"
            "pack_cap_sqm,variants_json,custom_json,is_builtin,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?,?)",
            (p["code"], p["name"], p["category"], p["panel_kind"], p["material"], p["density"],
             p["uncoiled_width_mm"], p["effective_width_mm"],
             json.dumps(p["thickness_options"], ensure_ascii=False),
             p["default_thickness"], p["default_steel_price"], p["default_process_fee"],
             p["process_note"], p["formula_code"], p["pack_rule_code"], p["pack_cap_sqm"],
             json.dumps(p["variants"], ensure_ascii=False),
             json.dumps(custom, ensure_ascii=False), now, now),
        )
    # 兼容老库：同步最新 26DWBXT-1 图集页码映射（保留用户自定义 diagram / custom_image）
    existing_custom = {
        r["code"]: r["custom_json"] or "{}"
        for r in c.execute("SELECT code, custom_json FROM quote_profiles WHERE is_builtin=1")
    }
    for code, link in truss_data.PROFILE_MANUAL_LINKS.items():
        if code in existing_custom:
            try:
                cur_c = json.loads(existing_custom[code] or "{}")
            except Exception:
                cur_c = {}
            if cur_c.get("manual_doc") != "26DWBXT-1" or cur_c.get("manual_page") != link.get("manual_page"):
                cur_c.update(link)
                cur_c["manual_doc"] = "26DWBXT-1"
                c.execute("UPDATE quote_profiles SET custom_json=? WHERE code=?",
                          (json.dumps(cur_c, ensure_ascii=False), code))
    if not c.execute("SELECT 1 FROM quote_materials LIMIT 1").fetchone():
        for m in seed.COIL_PRICE_MATRIX:
            c.execute(
                "INSERT INTO quote_materials(kind,mill,grade,spec,coating,price_ton,unit,effective_date,notes,is_builtin,updated_at) "
                "VALUES('coil',?,?,?,?,?,?,?,?,1,?)",
                (m["mill"], m["material_type"], m["spec"], m["coating"],
                 m["price_ton"], m["unit"], m["effective_date"], m["notes"], now),
            )
        for cm in seed.CORE_MATERIAL_PRICES:
            c.execute(
                "INSERT INTO quote_materials(kind,mill,grade,spec,coating,density,price_50mm,price_60plus,unit,effective_date,notes,is_builtin,updated_at) "
                "VALUES('core',?,?,?,?,?,?,?,'元/m3','2025-07-20',?,1,?)",
                (cm["brand"], cm["grade"], "50mm / ≥60mm", cm["brand"], cm["density"],
                 cm["price_50mm"], cm["price_60plus"], cm["note"], now),
            )


# ---------------- AST 安全公式求值器 ----------------

def _fn_if(cond, a, b):
    return a if cond else b


def _fn_or(*args):
    return any(bool(x) for x in args)


def _fn_and(*args):
    return all(bool(x) for x in args)


def _fn_round(val, ndigits=0):
    # 对齐 Excel 四舍五入（远离零，避免银行家舍入 .5 偏差）
    n = int(ndigits or 0)
    factor = 10 ** n
    x = float(val) * factor
    r = math.floor(x + 0.5) if x >= 0 else math.ceil(x - 0.5)
    return r / factor if n else r


def _fn_lookup(val, table_or_name, lookups):
    tbl = lookups.get(table_or_name) if isinstance(table_or_name, str) else table_or_name
    if not isinstance(tbl, list) or not tbl:
        raise ValueError("查表参数无效：%s" % table_or_name)
    pairs = sorted(((float(k), v) for k, v in tbl), key=lambda kv: kv[0])
    target = float(val)
    for k, v in pairs:
        if abs(k - target) < 1e-9:
            return v
    chosen = pairs[0][1]
    for k, v in pairs:
        if k <= target:
            chosen = v
    return chosen


def safe_eval_expr(expr: str, env: dict, lookups: dict | None = None):
    """基于 Python AST 白名单的安全算术/条件表达式求值。"""
    expr = (expr or "").strip()
    if not expr:
        return 0.0
    if len(expr) > 2500:
        raise ValueError("公式过长")
    tree = ast.parse(expr, mode="eval")
    lookups = lookups or {}

    def _eval(node):
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float, str, bool)):
                return node.value
            raise ValueError("不支持的常量类型")
        if isinstance(node, ast.Name):
            if node.id.startswith("__"):
                raise ValueError("禁止访问双下划线变量")
            if node.id in env:
                return env[node.id]
            raise ValueError("缺少公式变量：%s" % node.id)
        if isinstance(node, ast.UnaryOp):
            v = _eval(node.operand)
            if isinstance(node.op, ast.UAdd):
                return +float(v)
            if isinstance(node.op, ast.USub):
                return -float(v)
            if isinstance(node.op, ast.Not):
                return not bool(v)
            raise ValueError("不支持的一元运算符")
        if isinstance(node, ast.BinOp):
            l, r = float(_eval(node.left)), float(_eval(node.right))
            if isinstance(node.op, ast.Add):
                return l + r
            if isinstance(node.op, ast.Sub):
                return l - r
            if isinstance(node.op, ast.Mult):
                return l * r
            if isinstance(node.op, ast.Div):
                if abs(r) < 1e-12:
                    raise ValueError("公式出现除以 0")
                return l / r
            if isinstance(node.op, ast.FloorDiv):
                if abs(r) < 1e-12:
                    raise ValueError("公式出现整除 0")
                return l // r
            if isinstance(node.op, ast.Mod):
                return l % r
            if isinstance(node.op, ast.Pow):
                if abs(r) > 20:
                    raise ValueError("幂指数过大")
                return l ** r
            raise ValueError("不支持的二元运算符")
        if isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                res = True
                for v in node.values:
                    res = _eval(v)
                    if not res:
                        return res
                return res
            if isinstance(node.op, ast.Or):
                for v in node.values:
                    res = _eval(v)
                    if res:
                        return res
                return False
            raise ValueError("不支持的布尔运算")
        if isinstance(node, ast.Compare):
            left = _eval(node.left)
            for op, comp in zip(node.ops, node.comparators):
                right = _eval(comp)
                ok = (
                    (isinstance(op, ast.Eq) and left == right)
                    or (isinstance(op, ast.NotEq) and left != right)
                    or (isinstance(op, ast.Lt) and left < right)
                    or (isinstance(op, ast.LtE) and left <= right)
                    or (isinstance(op, ast.Gt) and left > right)
                    or (isinstance(op, ast.GtE) and left >= right)
                )
                if not ok:
                    return False
                left = right
            return True
        if isinstance(node, ast.IfExp):
            return _eval(node.body) if _eval(node.test) else _eval(node.orelse)
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.keywords:
                raise ValueError("仅支持白名单函数且不支持关键字参数")
            fn = node.func.id.upper()
            args = [_eval(a) for a in node.args]
            if fn == "IF" and len(args) == 3:
                return _fn_if(*args)
            if fn == "OR":
                return _fn_or(*args)
            if fn == "AND":
                return _fn_and(*args)
            if fn == "MIN" and args:
                return min(float(x) for x in args)
            if fn == "MAX" and args:
                return max(float(x) for x in args)
            if fn == "ROUND" and 1 <= len(args) <= 2:
                return _fn_round(*args)
            if fn == "CEIL" and len(args) == 1:
                return math.ceil(float(args[0]))
            if fn == "FLOOR" and len(args) == 1:
                return math.floor(float(args[0]))
            if fn == "ABS" and len(args) == 1:
                return abs(float(args[0]))
            if fn == "LOOKUP" and len(args) == 2:
                return _fn_lookup(args[0], args[1], lookups)
            raise ValueError("禁止或不支持的函数：%s" % node.func.id)
        raise ValueError("不支持的公式语法节点：%s" % type(node).__name__)

    return _eval(tree)


def _row_formula(r) -> dict:
    d = dict(r)
    d["vars"] = json.loads(d.pop("vars_json") or "[]")
    d["lookups"] = json.loads(d.pop("lookups_json") or "{}")
    return d


COATING_PRESETS = [
    {"code": "PE_STD", "label": "PE 普通聚酯 (20/5μm)", "short": "PE (20/5μm)", "surcharge_by_t": {0.4: 0, 0.5: 0, 0.6: 0, 0.7: 0, 0.8: 0}},
    {"code": "PE_25", "label": "PE 加厚聚酯 (25/5μm)", "short": "PE (25/5μm)", "surcharge_by_t": {0.4: 140, 0.5: 120, 0.6: 100, 0.7: 80, 0.8: 70}},
    {"code": "SMP", "label": "SMP 硅改性聚酯 (23-25/5-7μm)", "short": "SMP 硅改 (23-25μm)", "surcharge_by_t": {0.4: 350, 0.5: 290, 0.6: 230, 0.7: 180, 0.8: 140}},
    {"code": "HDP", "label": "HDP 高耐候聚酯 (23-25/5-7μm)", "short": "HDP 高耐候 (23-25μm)", "surcharge_by_t": {0.4: 370, 0.5: 320, 0.6: 270, 0.7: 220, 0.8: 200}},
    {"code": "PVDF", "label": "PVDF 氟碳涂层 (23-25/5-7μm)", "short": "PVDF 氟碳 (25μm)", "surcharge_by_t": {0.4: 1450, 0.5: 1350, 0.6: 1150, 0.7: 1000, 0.8: 900}},
    {"code": "BARE", "label": "镀锌 / 铝镁锰原色 (无涂层)", "short": "无涂层原色", "surcharge_by_t": {0.4: 0, 0.5: 0, 0.6: 0, 0.7: 0, 0.8: 0}},
]
_COATING_MAP = {p["code"]: p for p in COATING_PRESETS}

# 依据《彩涂价格表2026-10-16》多钢厂 0.5mm 镀层相对 AZ100 基准价差校准
SUBSTRATE_PRESETS = [
    {"code": "AZ100", "label": "AZ100 镀铝锌 (基准)", "surcharge_by_t": {0.4: 0, 0.5: 0, 0.6: 0, 0.7: 0, 0.8: 0}},
    {"code": "AZ150", "label": "AZ150 镀铝锌", "surcharge_by_t": {0.4: 360, 0.5: 300, 0.6: 250, 0.7: 220, 0.8: 190}},
    {"code": "AZ180", "label": "AZ180 镀铝锌", "surcharge_by_t": {0.4: 560, 0.5: 480, 0.6: 400, 0.7: 350, 0.8: 300}},
    {"code": "AZ60", "label": "AZ60 镀铝锌", "surcharge_by_t": {0.4: -240, 0.5: -200, 0.6: -170, 0.7: -140, 0.8: -120}},
    {"code": "Z180", "label": "Z180 镀锌", "surcharge_by_t": {0.4: 360, 0.5: 300, 0.6: 250, 0.7: 220, 0.8: 190}},
    {"code": "Z275", "label": "Z275 高镀锌", "surcharge_by_t": {0.4: 750, 0.5: 630, 0.6: 530, 0.7: 460, 0.8: 400}},
    {"code": "3003H44 铝镁锰", "label": "3003H44 铝镁锰 (独立基材价)", "surcharge_by_t": {0.4: 0, 0.5: 0, 0.6: 0, 0.7: 0, 0.8: 0}},
]
_SUBSTRATE_MAP = {p["code"]: p for p in SUBSTRATE_PRESETS}
SUBSTRATE_OPTIONS = [p["code"] for p in SUBSTRATE_PRESETS]


def _thickness_tier(thickness_mm: float) -> float:
    t = float(thickness_mm or 0.5)
    return 0.4 if t <= 0.45 else (0.5 if t <= 0.55 else (0.6 if t <= 0.65 else (0.7 if t <= 0.75 else 0.8)))


def _coating_surcharge_ton(coating_code: str, thickness_mm: float, custom_ton=None) -> tuple[float, dict]:
    code = (coating_code or "PE_STD").strip().upper()
    preset = _COATING_MAP.get(code) or COATING_PRESETS[0]
    if custom_ton not in (None, ""):
        return float(custom_ton), preset
    tier = _thickness_tier(thickness_mm)
    return float(preset["surcharge_by_t"].get(tier, 0.0)), preset


def _substrate_surcharge_ton(substrate_code: str, thickness_mm: float) -> tuple[float, dict]:
    raw = (substrate_code or "AZ100").strip() or "AZ100"
    preset = _SUBSTRATE_MAP.get(raw) or SUBSTRATE_PRESETS[0]
    tier = _thickness_tier(thickness_mm)
    return float(preset["surcharge_by_t"].get(tier, 0.0)), preset


def _apply_coating_to_params(params: dict, pkind: str, formula_vars: list | None, coating_code: str, substrate_code: str, custom_sur_ton=None) -> tuple[dict, dict]:
    out = dict(params or {})
    var_dfts = {v["key"]: v.get("default", 0) for v in (formula_vars or []) if "key" in v}
    if pkind == "sandwich":
        thk = float(out.get("outer_t") or var_dfts.get("outer_t") or 0.5)
    else:
        thk = float(out.get("thickness") or var_dfts.get("thickness") or 0.5)
    paint_sur_ton, preset = _coating_surcharge_ton(coating_code, thk)
    sub_sur_ton, sub_preset = _substrate_surcharge_ton(substrate_code, thk)
    sub = sub_preset["code"]
    if custom_sur_ton not in (None, ""):
        total_sur_ton = float(custom_sur_ton)
    else:
        total_sur_ton = paint_sur_ton + sub_sur_ton

    if pkind == "sandwich":
        price_key, fallback_p = "outer_p", 7500.0
    elif "raw_price" in var_dfts or ("raw_price" in out and "steel_price" not in var_dfts):
        price_key, fallback_p = "raw_price", 6000.0
    else:
        price_key, fallback_p = "steel_price", 6500.0

    base_p = float(out.get(price_key) if out.get(price_key) not in (None, "") else (var_dfts.get(price_key) or fallback_p))
    eff_p = max(1000.0, round(base_p + total_sur_ton, 2)) if abs(total_sur_ton) > 1e-9 else round(base_p, 2)
    if abs(total_sur_ton) > 1e-9:
        out[price_key] = eff_p

    coat_spec = f"{sub} · {preset['short']}"
    return out, {
        "coating_code": preset["code"],
        "coating_label": preset["label"],
        "substrate_code": sub,
        "coating_spec": coat_spec,
        "paint_surcharge_ton": round(paint_sur_ton, 2),
        "substrate_surcharge_ton": round(sub_sur_ton, 2),
        "coating_surcharge_ton": round(total_sur_ton, 2),
        "effective_steel_price": eff_p,
    }


def _renders_dir() -> Path:
    for r in (BASE / "assets" / "renders", RES_DIR / "assets" / "renders", Path(__file__).resolve().parent / "assets" / "renders"):
        if r.exists():
            return r
    return RES_DIR / "assets" / "renders"


def _row_profile(r) -> dict:
    d = dict(r)
    d["thickness_options"] = json.loads(d.pop("thickness_options_json") or "[]")
    d["variants"] = json.loads(d.pop("variants_json") or "[]")
    custom = json.loads(d.pop("custom_json") or "{}")
    d["custom"] = custom
    d["manual_code"] = custom.get("manual_code", "")
    d["manual_page"] = custom.get("manual_page") or 0
    d["diagram"] = custom.get("diagram") or {}
    d["custom_image"] = custom.get("custom_image", "")
    renders_dir = _renders_dir()
    spec = truss_data.PROFILE_RENDER_ASSETS.get(d["code"]) or {}
    views = [
        {"file": v["file"], "label": v["label"]}
        for v in (spec.get("views") or [])
        if (renders_dir / v["file"]).exists()
    ]
    prim = spec.get("primary") or ""
    d["render_views"] = views
    d["render_image"] = prim if (prim and (renders_dir / prim).exists()) else (views[0]["file"] if views else "")
    return d


def evaluate_formula(formula: dict, overrides: dict | None = None) -> dict:
    vars_list = formula.get("vars") or []
    lookups = formula.get("lookups") or {}
    env = {}
    for v in vars_list:
        key = v["key"]
        raw_val = (overrides or {}).get(key, v.get("default", 0))
        try:
            env[key] = float(raw_val)
        except (TypeError, ValueError):
            env[key] = raw_val
    for k, val in (overrides or {}).items():
        if k not in env:
            try:
                env[k] = float(val)
            except (TypeError, ValueError):
                env[k] = val

    unit_cost = float(safe_eval_expr(formula["expr"], env, lookups))
    weight_kg_m2 = float(safe_eval_expr(formula.get("weight_expr") or "0", env, lookups))
    trace = [
        {"name": v.get("label") or v["key"], "key": v["key"], "value": env.get(v["key"]), "unit": v.get("unit", "")}
        for v in vars_list
    ]
    return {
        "ok": True,
        "formula_code": formula.get("code", ""),
        "output_unit": formula.get("output_unit", "元/㎡"),
        "unit_cost_cny": round(unit_cost, 4),
        "weight_kg_m2": round(weight_kg_m2, 4),
        "env": env,
        "trace": trace,
    }


def calculate_item(c, payload: dict) -> dict:
    ensure(c)
    pcode = (payload.get("profile_code") or "").strip()
    fcode = (payload.get("formula_code") or "").strip()
    prof = None
    if pcode:
        r = c.execute("SELECT * FROM quote_profiles WHERE code=? AND COALESCE(deleted_at,'')=''", (pcode,)).fetchone()
        if r:
            prof = _row_profile(r)
            if not fcode:
                fcode = prof["formula_code"]
    if not fcode:
        fcode = "single_sheet_std"
    fr = c.execute("SELECT * FROM quote_formulas WHERE code=? AND COALESCE(deleted_at,'')=''", (fcode,)).fetchone()
    if not fr:
        return {"ok": False, "message": "未找到报价公式：%s" % fcode}
    formula = _row_formula(fr)
    params = dict(payload.get("params") or {})

    # 按版型同步默认尺寸和材料参
    if prof:
        if prof["panel_kind"] == "single":
            params.setdefault("density", prof["density"])
            params.setdefault("uncoiled_width", prof["uncoiled_width_mm"] / 1000.0)
            params.setdefault("effective_width", prof["effective_width_mm"] / 1000.0)
            params.setdefault("thickness", prof["default_thickness"])
            params.setdefault("steel_price", prof["default_steel_price"])
            params.setdefault("process_fee", prof["default_process_fee"])
            # 若选定具体厚度且存在对应变体价格，自动带入但仍允许覆盖
            thk = float(params.get("thickness") or prof["default_thickness"])
            var = next((v for v in prof.get("variants", []) if abs(float(v["t"]) - thk) < 1e-6), None)
            if var and "steel_price" not in (payload.get("params") or {}):
                params["steel_price"] = var["mat_p"]
            if var and "process_fee" not in (payload.get("params") or {}):
                params["process_fee"] = var["proc_p"]
        elif prof["panel_kind"] == "sandwich":
            params.setdefault("core_density", prof["density"])
            if "core_t" not in params:
                params["core_t"] = prof["default_thickness"]

    coat_code = (payload.get("coating_code") or params.get("coating_code") or "").strip()
    sub_code = (payload.get("substrate_code") or params.get("substrate_code") or "AZ100").strip()
    custom_sur_ton = payload.get("coating_surcharge_ton") if payload.get("coating_surcharge_ton") is not None else params.get("coating_surcharge_ton")
    pkind = prof["panel_kind"] if prof else "custom"
    params, coat_meta = _apply_coating_to_params(params, pkind, formula.get("vars"), coat_code, sub_code, custom_sur_ton)

    ev = evaluate_formula(formula, params)
    coat_sur_ton = float(coat_meta["coating_surcharge_ton"] or 0.0)
    if abs(coat_sur_ton) > 1e-9:
        if pkind == "sandwich":
            ow = float(params.get("outer_w") or 1200) / 1000.0
            ot = float(params.get("outer_t") or 0.5)
            coat_sqm = round(ow * ot * 7.85 * coat_sur_ton / 1000.0, 2)
        else:
            coat_sqm = round(float(ev["weight_kg_m2"] or 0) * coat_sur_ton / 1000.0, 2)
        ev["trace"].append({"name": f"涂层/镀层调价 ({coat_meta['coating_spec']})", "key": "coating_surcharge_ton", "value": coat_sur_ton, "unit": "元/吨"})
    else:
        coat_sqm = 0.0
    qty = float(payload.get("qty_sqm") or 1000)
    fx_rate = max(0.01, float(payload.get("fx_rate") or 7.1))
    margin = float(payload.get("target_margin") or 0.14)
    if margin >= 0.95:
        margin = 0.95
    if margin < -0.5:
        margin = 0.0
    small_order_fee = 0.0
    warnings = []
    if prof and prof["panel_kind"] == "sandwich" and 0 < qty < 1000:
        small_order_fee = 3000.0
        warnings.append("订单面积小于 1000 ㎡，按工艺规范需加收小单开机费 ¥3,000/单（或按 1.025% 损耗评估）")

    unit_cost_cny = ev["unit_cost_cny"]
    unit_sale_cny = unit_cost_cny / (1.0 - margin) if margin < 1.0 else unit_cost_cny
    unit_price_fx = unit_sale_cny / fx_rate
    subtotal_cny = round(unit_sale_cny * qty + small_order_fee, 2)
    subtotal_fx = round(subtotal_cny / fx_rate, 2)
    total_weight_kg = round(ev["weight_kg_m2"] * qty, 2)

    return {
        "ok": True,
        "profile_code": prof["code"] if prof else pcode,
        "profile_name": prof["name"] if prof else "",
        "panel_kind": prof["panel_kind"] if prof else "custom",
        "formula_code": formula["code"],
        "formula_name": formula["name"],
        "output_unit": formula["output_unit"],
        "unit_cost_cny": round(unit_cost_cny, 2),
        "unit_sale_cny": round(unit_sale_cny, 2),
        "unit_price_fx": round(unit_price_fx, 2),
        "weight_kg_m2": round(ev["weight_kg_m2"], 2),
        "total_weight_kg": total_weight_kg,
        "qty_sqm": qty,
        "small_order_fee_cny": small_order_fee,
        "subtotal_cny": subtotal_cny,
        "subtotal_fx": subtotal_fx,
        "fx_rate": fx_rate,
        "target_margin": margin,
        "coating_code": coat_meta["coating_code"],
        "coating_label": coat_meta["coating_label"],
        "substrate_code": coat_meta["substrate_code"],
        "coating_spec": coat_meta["coating_spec"],
        "paint_surcharge_ton": coat_meta["paint_surcharge_ton"],
        "substrate_surcharge_ton": coat_meta["substrate_surcharge_ton"],
        "coating_surcharge_ton": coat_meta["coating_surcharge_ton"],
        "coating_surcharge_sqm": coat_sqm,
        "effective_steel_price": coat_meta["effective_steel_price"],
        "warnings": warnings,
        "trace": ev["trace"],
        "params": params,
    }


def calculate_install_fee(payload: dict) -> dict:
    """对齐《安装指导费-华为津巴布韦-30天》表格模型。"""
    people = max(1, int(payload.get("people") or 1))
    days = max(1, int(payload.get("days") or 30))
    fx_rate = max(0.01, float(payload.get("fx_rate") or 6.7))
    margin = float(payload.get("margin") if payload.get("margin") is not None else 0.14)
    if margin >= 0.95:
        margin = 0.95
    flight = float(payload.get("flight") if payload.get("flight") is not None else 12000)
    visa = float(payload.get("visa") if payload.get("visa") is not None else 2000)
    insurance = float(payload.get("insurance") if payload.get("insurance") is not None else 3000)
    hotel = float(payload.get("hotel_night") if payload.get("hotel_night") is not None else 700)
    meals = float(payload.get("meals_day") if payload.get("meals_day") is not None else 200)
    transport = float(payload.get("transport_day") if payload.get("transport_day") is not None else 160)
    telecom = float(payload.get("telecom_day") if payload.get("telecom_day") is not None else 10)
    salary = float(payload.get("salary_day") if payload.get("salary_day") is not None else 800)

    one_time_per_person = flight + visa + insurance + hotel * days
    one_time_cost_cny = one_time_per_person * people
    one_time_quote_usd = _fn_round(one_time_cost_cny / fx_rate / (1.0 - margin), 0)

    daily_per_person = (meals + transport + telecom + salary) * days
    daily_cost_cny = daily_per_person * people
    daily_quote_cny = daily_cost_cny / (1.0 - margin)
    daily_rate_usd = _fn_round(daily_quote_cny / fx_rate / people / days, 0)

    total_cost_cny = round(one_time_cost_cny + daily_cost_cny, 2)
    total_quote_usd = round(one_time_quote_usd + daily_rate_usd * people * days, 2)
    total_quote_cny = round(total_quote_usd * fx_rate, 2)
    actual_margin = 1.0 - (total_cost_cny / total_quote_cny) if total_quote_cny else 0.0

    return {
        "ok": True,
        "people": people,
        "days": days,
        "fx_rate": fx_rate,
        "target_margin": margin,
        "markup": round(1.0 / (1.0 - margin), 4),
        "one_time_cost_cny": one_time_cost_cny,
        "one_time_quote_usd": one_time_quote_usd,
        "daily_cost_cny": daily_cost_cny,
        "daily_quote_cny": round(daily_quote_cny, 2),
        "daily_rate_usd": daily_rate_usd,
        "total_cost_cny": total_cost_cny,
        "total_quote_usd": total_quote_usd,
        "total_quote_cny": total_quote_cny,
        "actual_margin": round(actual_margin, 4),
    }


# ---------------- 钢筋桁架楼承板(2025) & 腹杆/直角桁架核算 ----------------

def _find_truss_model(system_code: str, model_code: str):
    sys_code = (system_code or "576V").strip().upper()
    if sys_code not in truss_data.SYSTEMS:
        sys_code = "576V"
    sys_obj = truss_data.SYSTEMS[sys_code]
    mcode = (model_code or "TD1-70").strip().upper()
    m = next((x for x in sys_obj["models"] if x["code"] == mcode), None)
    if not m:
        m = sys_obj["models"][0]
    return sys_obj, m


def calculate_truss(payload: dict) -> dict:
    """对齐《钢筋桁架楼承板报价软件-2025.xls》6 大系列 × 108 型号、加价细则与外贸报价核算。"""
    sys_obj, m = _find_truss_model(payload.get("system") or "576V", payload.get("model") or "TD1-70")
    dft = sys_obj["defaults"]
    top_p = float(payload["top_p"]) if payload.get("top_p") not in (None, "") else float(dft["top_p"])
    bot_p = float(payload["bot_p"]) if payload.get("bot_p") not in (None, "") else float(dft["bot_p"])
    web_p = float(payload["web_p"]) if payload.get("web_p") not in (None, "") else float(dft["web_p"])
    sheet_p = float(payload["sheet_p"]) if payload.get("sheet_p") not in (None, "") else float(dft["sheet_p"])
    loss_r = float(payload.get("loss_r") if payload.get("loss_r") not in (None, "") else m["loss_r"])
    loss_s = float(payload.get("loss_s") if payload.get("loss_s") not in (None, "") else m["loss_s"])
    mfg_fee = float(payload["mfg_fee"]) if payload.get("mfg_fee") not in (None, "") else float(m["mfg_fee"])

    qty = max(1.0, float(payload.get("qty_sqm") or 1000))
    length_m = float(payload.get("length_m") or 6.0)
    fx_rate = max(0.01, float(payload.get("fx_rate") or 7.1))
    margin = min(0.95, max(-0.5, float(payload.get("target_margin") if payload.get("target_margin") is not None else 0.14)))
    auto_surcharge = bool(payload.get("auto_surcharge"))

    surcharge_cny = 0.0
    surcharge_reasons = []
    if auto_surcharge:
        h = int(m["height_mm"])
        is_td7 = m["series"] == "TD7"
        if is_td7:
            if 150 < h <= 270:
                surcharge_cny += 3.0
                surcharge_reasons.append("TD7系列 150<H<=270 加价 +3.0元/㎡")
            elif 120 <= h < 150:
                surcharge_cny += 1.5
                surcharge_reasons.append("TD7系列 120<=H<150 加价 +1.5元/㎡")
        else:
            if 150 <= h <= 200:
                surcharge_cny += 1.0
                surcharge_reasons.append("桁架高度 150<=H<=200 加价 +1.0元/㎡")
            elif 200 < h <= 270:
                surcharge_cny += 2.0
                surcharge_reasons.append("桁架高度 200<H<=270 加价 +2.0元/㎡")
        if 0 < length_m < 3.0:
            surcharge_cny += 2.5
            surcharge_reasons.append("短板 L<3m 加价 +2.5元/㎡")
        elif 3.0 <= length_m <= 5.0:
            surcharge_cny += 1.5
            surcharge_reasons.append("短板 3<=L<=5m 加价 +1.5元/㎡")
    if payload.get("extra_surcharge") not in (None, ""):
        es = float(payload["extra_surcharge"])
        if es:
            surcharge_cny += es
            surcharge_reasons.append(f"人工附加加价 {es:+.2f}元/㎡")

    rebar_cost = (m["top_wt"] * top_p + m["bot_wt"] * bot_p + m["web_wt"] * web_p) * loss_r
    if sys_obj["kind"] == "tdd":
        form_fee = float(payload.get("form_fee") if payload.get("form_fee") not in (None, "") else m.get("tdd_form", 22.3214))
        clip_fee = float(payload.get("clip_fee") if payload.get("clip_fee") not in (None, "") else m.get("tdd_clip", 5.1042))
        nail_fee = float(payload.get("nail_fee") if payload.get("nail_fee") not in (None, "") else m.get("tdd_nail", 2.1146))
        brace_fee = float(payload.get("brace_fee") if payload.get("brace_fee") not in (None, "") else m.get("tdd_brace", 4.8611))
        other_cost = form_fee + clip_fee + nail_fee + brace_fee
        bottom_cost = 0.0
    else:
        other_cost = float(payload.get("other_fee") if payload.get("other_fee") not in (None, "") else m["other_fee"])
        bottom_cost = m["bottom_wt"] * sheet_p * loss_s
    unit_cost = rebar_cost + bottom_cost + mfg_fee + other_cost + surcharge_cny
    weight_m2 = m["top_wt"] + m["bot_wt"] + m["web_wt"] + m["bottom_wt"]
    unit_sale_cny = unit_cost / (1.0 - margin) if margin < 1.0 else unit_cost
    unit_price_fx = unit_sale_cny / fx_rate
    subtotal_cny = round(unit_sale_cny * qty, 2)
    subtotal_fx = round(subtotal_cny / fx_rate, 2)

    trace = [
        {"name": "体系 / 有效宽度", "key": "system", "value": f"{sys_obj['code']} ({int(sys_obj['effective_width_m']*1000)}mm)", "unit": ""},
        {"name": "型号 / 钢筋直径", "key": "model", "value": f"{m['code']} ({m['rebar_diam']} mm)", "unit": ""},
        {"name": "上弦钢筋成本", "key": "top_cost", "value": round(m["top_wt"] * top_p * loss_r, 3), "unit": f"{m['top_wt']}kg*{top_p}"},
        {"name": "下弦钢筋成本", "key": "bot_cost", "value": round(m["bot_wt"] * bot_p * loss_r, 3), "unit": f"{m['bot_wt']}kg*{bot_p}"},
        {"name": "腹杆钢筋成本", "key": "web_cost", "value": round(m["web_wt"] * web_p * loss_r, 3), "unit": f"{m['web_wt']}kg*{web_p}"},
    ]
    if sys_obj["kind"] == "tdd":
        trace += [
            {"name": "底模(25%损耗)", "key": "form_fee", "value": round(form_fee, 3), "unit": "元/㎡"},
            {"name": "扣件 / 钉子 / 支撑件", "key": "acc_fee", "value": round(clip_fee + nail_fee + brace_fee, 3), "unit": "元/㎡"},
        ]
    else:
        trace.append({"name": "镀锌底模成本", "key": "bottom_cost", "value": round(bottom_cost, 3), "unit": f"{m['bottom_wt']}kg*{sheet_p}"})
    trace += [
        {"name": "制作费 + 支座/包装", "key": "mfg_other", "value": round(mfg_fee + (other_cost if sys_obj["kind"] != "tdd" else 0.0), 3), "unit": "元/㎡"},
        {"name": "高度/短板加价", "key": "surcharge", "value": round(surcharge_cny, 2), "unit": "元/㎡"},
        {"name": "Excel 2025 内部基准价", "key": "excel_price", "value": round(m["excel_price"], 2), "unit": "元/㎡"},
    ]
    return {
        "ok": True,
        "system": sys_obj["code"],
        "model": m["code"],
        "profile_code": f"TD-{sys_obj['code']}",
        "profile_name": f"钢筋桁架楼承板 {sys_obj['code']} {m['code']}",
        "panel_kind": "truss",
        "formula_code": "rebar_truss_tdd" if sys_obj["kind"] == "tdd" else "rebar_truss_std",
        "output_unit": "元/㎡",
        "rebar_diam": m["rebar_diam"],
        "height_mm": m["height_mm"],
        "effective_width_mm": round(sys_obj["effective_width_m"] * 1000, 1),
        "span_simple": m["span_simple"],
        "span_cont": m["span_cont"],
        "unit_cost_cny": round(unit_cost, 4),
        "unit_sale_cny": round(unit_sale_cny, 2),
        "unit_price_fx": round(unit_price_fx, 2),
        "weight_kg_m2": round(weight_m2, 3),
        "total_weight_kg": round(weight_m2 * qty, 2),
        "qty_sqm": qty,
        "length_m": length_m,
        "surcharge_cny": round(surcharge_cny, 2),
        "surcharge_reasons": surcharge_reasons,
        "excel_ref_price": round(m["excel_price"], 4),
        "subtotal_cny": subtotal_cny,
        "subtotal_fx": subtotal_fx,
        "fx_rate": fx_rate,
        "target_margin": margin,
        "warnings": surcharge_reasons,
        "trace": trace,
        "params": {
            "system": sys_obj["code"], "model": m["code"], "panel_width": round(sys_obj["effective_width_m"] * 1000, 1),
            "thickness": m["height_mm"], "top_p": top_p, "bot_p": bot_p, "web_p": web_p, "sheet_p": sheet_p,
        },
    }


def _calc_formula_cell(c, formula_cache: dict, fcode: str, pcode: str, pname: str, pkind: str,
                       key: str, label: str, tag: str, params: dict, fx_rate: float, margin: float,
                       pack_cap_sqm: float = 0.0, group_line: str = "", coating_cfg: dict | None = None) -> dict:
    fr = formula_cache.get(fcode)
    if not fr:
        row = c.execute("SELECT * FROM quote_formulas WHERE code=? AND COALESCE(deleted_at,'')=''", (fcode,)).fetchone()
        if not row:
            raise ValueError(f"未找到公式 {fcode}")
        fr = _row_formula(row)
        formula_cache[fcode] = fr
    ccfg = coating_cfg or {}
    eff_params, coat_meta = _apply_coating_to_params(
        params, pkind, fr.get("vars"),
        ccfg.get("coating_code") or "", ccfg.get("substrate_code") or "AZ100", ccfg.get("custom_sur"),
    )
    ev = evaluate_formula(fr, eff_params)
    coat_sur_ton = float(coat_meta["coating_surcharge_ton"] or 0.0)
    wt = float(ev["weight_kg_m2"])
    if abs(coat_sur_ton) > 1e-9:
        if pkind == "sandwich":
            v_dfts = {v["key"]: v.get("default", 0) for v in (fr.get("vars") or []) if "key" in v}
            ow = float(eff_params.get("outer_w") or v_dfts.get("outer_w") or 1200) / 1000.0
            ot = float(eff_params.get("outer_t") or v_dfts.get("outer_t") or 0.5)
            coat_sqm = round(ow * ot * 7.85 * coat_sur_ton / 1000.0, 2)
        else:
            coat_sqm = round(wt * coat_sur_ton / 1000.0, 2)
        ev["trace"].append({"name": f"涂层/镀层调价 ({coat_meta['coating_spec']})", "key": "coating_surcharge_ton", "value": coat_sur_ton, "unit": "元/吨"})
    else:
        coat_sqm = 0.0
    unit_cost_cny = float(ev["unit_cost_cny"])
    unit_sale_cny = unit_cost_cny / (1.0 - margin) if margin < 1.0 else unit_cost_cny
    unit_price_fx = unit_sale_cny / fx_rate
    pack_est = round(pack_cap_sqm, 1) if pack_cap_sqm else (round(20000.0 / wt, 1) if wt > 0 else 0.0)
    return {
        "key": key,
        "label": label,
        "tag": tag,
        "group_line": group_line,
        "profile_code": pcode,
        "profile_name": pname,
        "panel_kind": pkind,
        "formula_code": fcode,
        "output_unit": fr["output_unit"],
        "unit_cost_cny": round(unit_cost_cny, 2),
        "unit_sale_cny": round(unit_sale_cny, 2),
        "unit_price_fx": round(unit_price_fx, 2),
        "weight_kg_m2": round(wt, 2),
        "pack_est_sqm": pack_est,
        "coating_code": coat_meta["coating_code"],
        "coating_label": coat_meta["coating_label"],
        "substrate_code": coat_meta["substrate_code"],
        "coating_spec": coat_meta["coating_spec"],
        "paint_surcharge_ton": coat_meta["paint_surcharge_ton"],
        "substrate_surcharge_ton": coat_meta["substrate_surcharge_ton"],
        "coating_surcharge_ton": coat_meta["coating_surcharge_ton"],
        "coating_surcharge_sqm": coat_sqm,
        "effective_steel_price": coat_meta["effective_steel_price"],
        "params": dict(eff_params),
        "trace": ev["trace"],
    }


def calculate_matrix(c, payload: dict) -> dict:
    """对齐《外贸部板材成本计价工具(1).xlsx》全部 11 张工作表及《钢筋桁架楼承板-2025》，一次性返回整行/多产线可点选矩阵。"""
    ensure(c)
    group = (payload.get("group") or "pu_edge").strip()
    sub_kind = (payload.get("sub_kind") or "").strip()
    pcode = (payload.get("profile_code") or "").strip()
    qty = max(1.0, float(payload.get("qty_sqm") or 1000))
    fx_rate = max(0.01, float(payload.get("fx_rate") or 7.1))
    margin = min(0.95, max(-0.5, float(payload.get("target_margin") if payload.get("target_margin") is not None else 0.14)))
    raw_params = dict(payload.get("params") or {})
    coat_cfg = {
        "coating_code": (payload.get("coating_code") or raw_params.get("coating_code") or "").strip(),
        "substrate_code": (payload.get("substrate_code") or raw_params.get("substrate_code") or "AZ100").strip(),
        "custom_sur": payload.get("coating_surcharge_ton") if payload.get("coating_surcharge_ton") is not None else raw_params.get("coating_surcharge_ton"),
    }
    fcache: dict = {}
    cells: list[dict] = []
    warnings: list[str] = []
    small_order_fee = 0.0

    def get_prof(code):
        r = c.execute("SELECT * FROM quote_profiles WHERE code=? AND COALESCE(deleted_at,'')=''", (code,)).fetchone()
        return _row_profile(r) if r else None

    if group == "single":
        prof = get_prof(pcode or "SS-01-DW-19") or get_prof("SS-01-DW-19")
        pcode = prof["code"]
        fcode = prof["formula_code"] or "single_sheet_std"
        base = {
            "density": float(raw_params.get("density") or prof["density"]),
            "uncoiled_width": float(raw_params.get("uncoiled_width") or (prof["uncoiled_width_mm"] / 1000.0)),
            "effective_width": float(raw_params.get("effective_width") or (prof["effective_width_mm"] / 1000.0)),
        }
        custom_thk = float(raw_params.get("thickness") or prof["default_thickness"])
        thks = list(prof.get("thickness_options") or [prof["default_thickness"]])
        if all(abs(float(x) - custom_thk) > 1e-6 for x in thks):
            thks.insert(0, custom_thk)
        has_custom_sp = "steel_price" in raw_params and raw_params["steel_price"] not in (None, "")
        has_custom_pf = "process_fee" in raw_params and raw_params["process_fee"] not in (None, "")
        for t in thks[:8]:
            t_val = float(t)
            var = next((v for v in prof.get("variants", []) if abs(float(v["t"]) - t_val) < 1e-6), None)
            sp = float(raw_params["steel_price"]) if has_custom_sp else (var["mat_p"] if var else prof["default_steel_price"])
            pf = float(raw_params["process_fee"]) if has_custom_pf else (var["proc_p"] if var else prof["default_process_fee"])
            prms = {**base, "thickness": t_val, "steel_price": sp, "process_fee": pf}
            cells.append(_calc_formula_cell(
                c, fcache, fcode, pcode, f"{prof['name']} · {t_val:g}mm", "single",
                f"t_{t_val:g}", f"厚 {t_val:g} mm", "单板标准", prms, fx_rate, margin,
                pack_cap_sqm=float(prof.get("pack_cap_sqm") or 0), coating_cfg=coat_cfg,
            ))
    elif group == "pu_edge":
        is_gw = sub_kind == "glasswool"
        pcode = "SW-PU-GW-1000" if is_gw else "SW-PU-RW-1000"
        fcode = "pu_edge_glasswool_1000" if is_gw else "pu_edge_rockwool_1000"
        req_code = (payload.get("profile_code") or "").strip()
        if req_code and req_code not in ("SW-PU-RW-1000", "SW-PU-GW-1000"):
            rp = get_prof(req_code)
            if rp and rp.get("panel_kind") == "sandwich":
                pcode = req_code
                if not is_gw and rp.get("formula_code"):
                    fcode = rp["formula_code"]
        prof = get_prof(pcode)
        base = {**raw_params}
        base.setdefault("core_density", 64 if is_gw else 120)
        finishes = [
            ("wall_wave", "墙面 · 外板水波纹/方波", "标准基准", 0),
            ("wall_flat", "墙面 · 外板纯平", "+2 元/㎡", 2),
            ("wall_emboss", "墙面 · 单面压花", "+2 元/㎡", 2),
            ("wall_perf", "墙面 · 单面冲孔", "+15 元/㎡", 15),
            ("roof", "屋面板 · 42mm 高波", "+5 元/㎡", 5),
        ]
        for k, lbl, tag, sur in finishes:
            prms = {**base, "finish_surcharge": sur}
            cells.append(_calc_formula_cell(
                c, fcache, fcode, pcode, f"{prof['name']} ({lbl})", "sandwich",
                k, lbl, tag, prms, fx_rate, margin, coating_cfg=coat_cfg,
            ))
    elif group == "pure_core":
        is_gw = sub_kind == "glasswool"
        pcode = "SW-PURE-RW-1000"
        fcode = "pure_core_panel"
        req_code = (payload.get("profile_code") or "").strip()
        if req_code and req_code != "SW-PURE-RW-1000":
            rp = get_prof(req_code)
            if rp and rp.get("panel_kind") == "sandwich":
                pcode = req_code
        prof = get_prof(pcode)
        base = {**raw_params}
        if "core_density" not in raw_params:
            base["core_density"] = 64 if is_gw else 120
        mat_lbl = "玻璃丝棉" if is_gw else "岩棉"
        finishes = [
            ("wall_wave", f"纯{mat_lbl}墙面 · 水波纹/方波", "标准基准", 0),
            ("wall_flat", f"纯{mat_lbl}墙面 · 外板纯平", "+2 元/㎡", 2),
            ("wall_emboss", f"纯{mat_lbl}墙面 · 单面压花", "+2 元/㎡", 2),
            ("wall_perf", f"纯{mat_lbl}墙面 · 单面冲孔", "+15 元/㎡", 15),
            ("roof", f"纯{mat_lbl}屋面板", "+5 元/㎡", 5),
        ]
        for k, lbl, tag, sur in finishes:
            prms = {**base, "finish_surcharge": sur}
            cname = f"{prof['name']} ({lbl})" if pcode != "SW-PURE-RW-1000" else f"纯芯材{mat_lbl}板 ({lbl})"
            cells.append(_calc_formula_cell(
                c, fcache, fcode, pcode, cname, "sandwich",
                k, lbl, tag, prms, fx_rate, margin, coating_cfg=coat_cfg,
            ))
    elif group == "pir":
        pcode = "SW-PIR-1000"
        fcode = "pir_1000"
        prof = get_prof(pcode)
        base = {**raw_params}
        finishes = [
            ("wall_wave", "墙面 · 外板水波纹/方波", "标准基准", 0),
            ("wall_flat", "墙面 · 外板纯平", "+2 元/㎡", 2),
            ("wall_emboss", "墙面 · 单面压花", "+2 元/㎡", 2),
            ("roof", "屋面板 · PIR 屋面", "+5 元/㎡", 5),
        ]
        for k, lbl, tag, sur in finishes:
            prms = {**base, "finish_surcharge": sur}
            cells.append(_calc_formula_cell(
                c, fcache, fcode, pcode, f"{prof['name']} ({lbl})", "sandwich",
                k, lbl, tag, prms, fx_rate, margin, coating_cfg=coat_cfg,
            ))
    elif group == "nonstd":
        pcode = "SW-PU-NONSTD"
        fcode = "pu_edge_nonstd"
        prof = get_prof(pcode)
        base = {**raw_params}
        pw = int(float(base.get("panel_width") or 800))
        cls_adj = float(base.get("class_adj") or 0)
        cls_tag = "工程类 +1" if cls_adj >= 0.5 else "销售类"
        lines = [
            ("tj2", "天津2号线", -1.5, 1.02),
            ("tj1", "天津1号线", 0.0, 1.02),
            ("nt", "南通产线 (1.025损耗)", 0.0, 1.025),
        ]
        finishes = [
            ("std", "普通板", "基准", 0),
            ("flat", "纯平板", "+2 元", 2),
            ("roof", "屋面板", "+5 元", 5),
            ("emboss", "普通压花", "+2 元", 2),
        ]
        for lk, l_name, l_adj, wf in lines:
            for fk, f_name, f_tag, sur in finishes:
                prms = {**base, "line_adj": l_adj, "waste_factor": wf, "finish_surcharge": sur}
                cells.append(_calc_formula_cell(
                    c, fcache, fcode, pcode, f"{l_name} {pw}mm {f_name}", "sandwich",
                    f"{lk}_{fk}", f"{l_name} · {f_name}", f"{cls_tag} {f_tag}", prms, fx_rate, margin,
                    group_line=l_name, coating_cfg=coat_cfg,
                ))
    elif group == "sy_pu_pir":
        is_pir = sub_kind == "pir"
        pcode = "SW-SY-PIR" if is_pir else "SW-SY-PU"
        fcode = "sy_pir_panel" if is_pir else "sy_pu_panel"
        prof = get_prof(pcode)
        base = {**raw_params}
        b1b2 = float(base.get("b1b2_glue") or 0)
        combos = [
            ("hidden_wall", "隐钉板 · 墙面板", "1.07/1.20系数", 1.20, 0),
            ("hidden_roof", "隐钉板 · 屋面板", "+5 元/㎡", 1.20, 5),
            ("exp_wall", "明钉/冷库板 · 墙面板", "1.07/1.07系数", 1.07, 0),
            ("exp_roof", "明钉/冷库板 · 屋面板", "+5 元/㎡", 1.07, 5),
        ]
        for k, lbl, tag, oc, rext in combos:
            prms = {**base, "inner_coef": 1.07, "outer_coef": oc, "roof_extra": rext, "b1b2_glue": b1b2}
            cells.append(_calc_formula_cell(
                c, fcache, fcode, pcode, f"{prof['name']} ({lbl})", "sandwich",
                k, lbl, tag, prms, fx_rate, margin, coating_cfg=coat_cfg,
            ))
    elif group == "earl":
        is_dia = sub_kind == "diamond"
        if is_dia:
            pcode = "MU-EARL-DIA"
            fcode = "earl_diamond"
            prof = get_prof(pcode)
            cells.append(_calc_formula_cell(
                c, fcache, fcode, pcode, prof["name"], "curtain",
                "diamond_sys", "菱形伯爵板 + 镀锌底板系统", "含配件合计", {**raw_params}, fx_rate, margin,
                coating_cfg=coat_cfg,
            ))
        else:
            pcode = "MU-EARL-STR"
            fcode = "earl_straight"
            prof = get_prof(pcode)
            base = {**raw_params}
            for k, lbl, tag, cf in [
                ("str", "直板企口幕墙", "标准", 0),
                ("L_corner", "L 型转角板", "+5 元/块", 5),
                ("U_corner", "U 型转角板", "+7 元/块", 7),
            ]:
                prms = {**base, "corner_fee": cf}
                cells.append(_calc_formula_cell(
                    c, fcache, fcode, pcode, f"{prof['name']} · {lbl}", "curtain",
                    k, lbl, tag, prms, fx_rate, margin, coating_cfg=coat_cfg,
                ))
            est_ton = round((cells[0]["weight_kg_m2"] * qty) / 1000.0, 2) if cells else 0
            if 0 < est_ton < 5:
                warnings.append(f"当前估算钢卷需求约 {est_ton} 吨（< 5 吨）：按表格规则纵剪费需按 350 元/次 核算")
    elif group == "truss":
        sys_code = (payload.get("system") or "576V").strip().upper()
        mod_code = (payload.get("model") or "TD1-70").strip().upper()
        sys_obj, active_m = _find_truss_model(sys_code, mod_code)
        series_models = [x for x in sys_obj["models"] if x["series"] == active_m["series"]]
        if active_m not in series_models:
            series_models.insert(0, active_m)
        idx = next((i for i, x in enumerate(series_models) if x["code"] == active_m["code"]), 0)
        start = max(0, idx - 1)
        picked = series_models[start:start + 5]
        for tm in picked:
            tr = calculate_truss({**payload, "system": sys_obj["code"], "model": tm["code"]})
            cells.append({
                "key": tm["code"],
                "label": f"{tm['code']} (H{tm['height_mm']}mm)",
                "tag": f"配筋 {tm['rebar_diam']}mm · 简支 {tm['span_simple']}m",
                "profile_code": tr["profile_code"],
                "profile_name": tr["profile_name"],
                "panel_kind": "truss",
                "formula_code": tr["formula_code"],
                "output_unit": "元/㎡",
                "unit_cost_cny": round(tr["unit_cost_cny"], 2),
                "unit_sale_cny": round(tr["unit_sale_cny"], 2),
                "unit_price_fx": round(tr["unit_price_fx"], 2),
                "weight_kg_m2": round(tr["weight_kg_m2"], 2),
                "pack_est_sqm": round(20000.0 / tr["weight_kg_m2"], 1) if tr["weight_kg_m2"] > 0 else 0,
                "params": {"height_mm": tm["height_mm"], "rebar_diam": tm["rebar_diam"], "length_m": tr["length_m"]},
                "trace": tr["trace"],
                "is_active": tm["code"] == active_m["code"],
                "surcharge_cny": tr["surcharge_cny"],
            })
        main_tr = calculate_truss({**payload, "system": sys_obj["code"], "model": active_m["code"]})
        warnings.extend(main_tr.get("surcharge_reasons") or [])

    if group in ("pu_edge", "pure_core", "pir", "nonstd", "sy_pu_pir") and 0 < qty < 1000:
        small_order_fee = 3000.0
        warnings.append("订单面积小于 1000 ㎡：按外贸部计价表规范需加收 ¥3,000/次 开机费")

    return {
        "ok": True,
        "group": group,
        "sub_kind": sub_kind,
        "qty_sqm": qty,
        "fx_rate": fx_rate,
        "target_margin": margin,
        "small_order_fee_cny": small_order_fee,
        "warnings": warnings,
        "cells": cells,
    }


def calculate_truss_web_and_tn(payload: dict) -> dict:
    """对齐《腹杆钢筋计算》《直角桁架计算》与《TN成本分析》三表专算。"""
    mode = (payload.get("mode") or "web").strip().lower()
    if mode == "tn":
        ht = float(payload.get("ht") or 90)
        d1 = float(payload.get("d1") or 12)
        d2 = float(payload.get("d2") or 10)
        dc = float(payload.get("dc") or 4.5)
        net_gap = float(payload.get("net_gap") or 64)
        total_len = float(payload.get("total_len_m") or 1000)
        chord_p = float(payload.get("chord_p") or 4.4)
        web_p = float(payload.get("web_p") or 4.52)
        loss_pct = float(payload.get("loss_pct") if payload.get("loss_pct") is not None else 0.03)
        mfg_per_kg = float(payload.get("mfg_per_kg") if payload.get("mfg_per_kg") is not None else 0.4)
        freight_m = float(payload.get("freight_m") if payload.get("freight_m") is not None else 0.24)
        quote_ton = float(payload.get("quote_ton") or 6000)

        pi = 3.1415926
        top_wt_m = (d1 / 2.0) ** 2 * pi * 7.85 / 1000.0
        bot_wt_m = (d2 / 2.0) ** 2 * pi * 7.85 / 1000.0 * 2.0
        af2 = (net_gap / 2.0) ** 2 + ht * ht
        ag = math.sqrt(af2 + 10000.0)
        web_unit = (dc / 2.0) ** 2 * pi * 7.85 / 1000.0
        web_wt_m = (ag * 20.0 / 1000.0 * web_unit) * 1.03
        chord_wt_m = top_wt_m + bot_wt_m
        truss_wt_m = chord_wt_m + web_wt_m
        mat_cost_m = (chord_wt_m * chord_p + web_wt_m * web_p) * (1.0 + loss_pct)
        mfg_m = truss_wt_m * mfg_per_kg
        total_cost_m = mat_cost_m + mfg_m + freight_m
        quote_m = truss_wt_m * quote_ton / 1000.0
        total_ton = total_len * truss_wt_m / 1000.0
        total_amount = quote_ton * total_ton
        margin_pct = ((quote_m - total_cost_m) / quote_m) if quote_m else 0.0
        return {
            "ok": True,
            "mode": "tn",
            "top_wt_m": round(top_wt_m, 4),
            "bot_wt_m": round(bot_wt_m, 4),
            "web_wt_m": round(web_wt_m, 4),
            "chord_wt_m": round(chord_wt_m, 4),
            "truss_wt_m": round(truss_wt_m, 4),
            "mat_cost_m": round(mat_cost_m, 4),
            "total_cost_m": round(total_cost_m, 4),
            "quote_m": round(quote_m, 4),
            "quote_ton": round(quote_ton, 2),
            "total_ton": round(total_ton, 4),
            "total_amount": round(total_amount, 2),
            "gross_margin_pct": round(margin_pct * 100.0, 2),
        }

    # 默认：腹杆钢筋计算
    ls = float(payload.get("ls") or 200)
    c_bot = float(payload.get("c_bot") or 15)
    ht = float(payload.get("ht") or 80)
    dc = float(payload.get("dc") or 4.0)
    ad = math.sqrt((ht + c_bot) ** 2 + (75.0 / 2.0) ** 2)
    af = ad + 35.0
    fg = math.sqrt(af ** 2 + (ls / 2.0) ** 2)
    len_per_m = fg * 20.0 / 1000.0
    wt_per_m = len_per_m * 3.1415926 * (dc / 2.0) ** 2 * 7.85 / 1000.0
    wt_per_m2 = wt_per_m * 3.0 / 0.6
    return {
        "ok": True,
        "mode": "web",
        "ad_mm": round(ad, 4),
        "af_mm": round(af, 4),
        "fg_mm": round(fg, 4),
        "len_per_m": round(len_per_m, 4),
        "wt_per_m": round(wt_per_m, 4),
        "wt_per_m2": round(wt_per_m2, 4),
    }


# ---------------- 26DWBXT-1 版型手册 PDF 页面按需渲染与缓存 ----------------

_MANUAL_DOC = None
_MANUAL_DOC_PATH = ""
_MANUAL_READER = None
_MANUAL_PAGE_CACHE: OrderedDict = OrderedDict()


def _manual_pdf_path() -> Path:
    roots = (BASE / "assets", RES_DIR / "assets", Path(__file__).resolve().parent / "assets")
    for fname in ("26DWBXT-1.pdf", "25DWBXT-1.pdf"):
        for r in roots:
            cand = r / fname
            if cand.exists():
                return cand
    return RES_DIR / "assets" / "26DWBXT-1.pdf"


def _render_manual_page(page_no: int, rot: int = 0, max_w: int = 1600) -> bytes | None:
    pdf_path = _manual_pdf_path()
    if not pdf_path.exists():
        return None
    rot_norm = (int(rot or 0) // 90 * 90) % 360
    max_w = max(480, min(2400, int(max_w or 1600)))
    key = (str(pdf_path), int(page_no or 1), rot_norm, max_w)
    if key in _MANUAL_PAGE_CACHE:
        _MANUAL_PAGE_CACHE.move_to_end(key)
        return _MANUAL_PAGE_CACHE[key]

    global _MANUAL_DOC, _MANUAL_DOC_PATH, _MANUAL_READER
    data = None
    try:
        import pypdfium2 as pdfium  # noqa: PLC0415

        if _MANUAL_DOC is None or _MANUAL_DOC_PATH != str(pdf_path):
            _MANUAL_DOC = pdfium.PdfDocument(str(pdf_path))
            _MANUAL_DOC_PATH = str(pdf_path)
        total = len(_MANUAL_DOC)
        p = max(1, min(total, int(page_no or 1)))
        page = _MANUAL_DOC[p - 1]
        scale = float(max_w) / max(1.0, float(page.get_width()))
        im = page.render(scale=scale).to_pil()
        if rot_norm:
            im = im.rotate(-rot_norm, expand=True)
        out = io.BytesIO()
        im.save(out, "PNG", optimize=True)
        data = out.getvalue()
    except ImportError:
        from PIL import Image  # noqa: PLC0415
        from pypdf import PdfReader  # noqa: PLC0415

        if _MANUAL_READER is None or _MANUAL_DOC_PATH != str(pdf_path):
            _MANUAL_READER = PdfReader(str(pdf_path))
            _MANUAL_DOC_PATH = str(pdf_path)
        total = len(_MANUAL_READER.pages)
        p = max(1, min(total, int(page_no or 1)))
        page = _MANUAL_READER.pages[p - 1]
        if not page.images:
            return None
        im = Image.open(io.BytesIO(page.images[0].data))
        if im.mode in ("RGBA", "LA", "P"):
            rgba = im.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (255, 255, 255))
            bg.paste(rgba, mask=rgba.split()[3])
            im = bg
        elif im.mode != "RGB":
            im = im.convert("RGB")
        if im.height > im.width:
            im = im.rotate(90, expand=True)
        if rot_norm:
            im = im.rotate(-rot_norm, expand=True)
        im.thumbnail((max_w, max_w))
        out = io.BytesIO()
        im.save(out, "JPEG", quality=84, optimize=True)
        data = out.getvalue()

    if data:
        _MANUAL_PAGE_CACHE[key] = data
        if len(_MANUAL_PAGE_CACHE) > 24:
            _MANUAL_PAGE_CACHE.popitem(last=False)
    return data


def _build_quote_contract(c, payload: dict | None = None, qid: int = 0):
    """基于报价单与法务模板生成中英双语外贸销售合同 Word 字节。"""
    payload = payload or {}
    q_data = dict(payload.get("quotation") or {})
    items = list(q_data.get("items") or payload.get("items") or [])
    if qid:
        head = c.execute("SELECT * FROM quotations WHERE id=? AND COALESCE(deleted_at,'')=''", (qid,)).fetchone()
        if not head:
            return None, None
        q_data = dict(head)
        items = [
            dict(r) for r in c.execute(
                "SELECT * FROM quotation_items WHERE quotation_id=? AND COALESCE(deleted_at,'')='' ORDER BY sort_order, id",
                (qid,),
            )
        ]

    con_meta = dict(payload.get("contract") or {})
    cust = None
    cid = q_data.get("customer_id") or con_meta.get("customer_id")
    if cid:
        cust = c.execute("SELECT company_name, address, country, contact_person, email FROM customers WHERE id=?", (int(cid),)).fetchone()

    from core import load_config
    company = (load_config().get("company") or {})
    cur = q_data.get("currency") or "USD"
    fx = max(0.01, float(q_data.get("fx_rate") or 7.1))
    raw_im = q_data.get("install_meta")
    if isinstance(raw_im, dict):
        im = raw_im
    else:
        try:
            im = json.loads(raw_im or q_data.get("install_meta_json") or "{}")
            if not isinstance(im, dict):
                im = {}
        except Exception:
            im = {}
    f_per = float(q_data.get("freight_per_box") or im.get("freight_per_box") or 0)
    f_cnt = int(round(float(q_data.get("freight_containers") or im.get("freight_containers") or 0)))
    if f_per > 0 and f_cnt > 0:
        freight = round(f_per * f_cnt, 2)
        freight_label = f"国际海运费 Ocean Freight ({f_cnt} × 40HQ @ {cur} {f_per:,.2f}/箱)"
    else:
        freight = float(q_data.get("freight_total") or 0)
        freight_label = "国际海运费 Ocean Freight"
    p_per = float(q_data.get("pallet_per_box") or im.get("pallet_per_box") or 0)
    p_cnt = int(round(float(q_data.get("freight_containers") or im.get("pallet_containers") or im.get("freight_containers") or 0)))
    if p_per > 0 and p_cnt > 0:
        pallet_fx = round((p_per * p_cnt) / fx, 2)
        pallet_label = f"钢托盘出口包装费 Steel Pallet Packaging ({p_cnt} × 40HQ @ ¥{p_per:,.0f}/箱)"
    else:
        pallet_fx = round(float(q_data.get("pallet_fee_total") or 0) / fx, 2)
        pallet_label = "钢托盘出口包装费 Steel Pallet Packaging"
    install_usd = float(q_data.get("install_fee_usd") or 0)
    items_fx = sum(float(it.get("subtotal_fx") or 0) for it in items)
    total_fx = float(q_data.get("total_fx") or round(items_fx + pallet_fx + freight + install_usd, 2))
    qno = (q_data.get("quote_no") or con_meta.get("contract_no") or "DRAFT").strip()
    cno = (con_meta.get("contract_no") or ("SC-" + qno.replace("QT-", ""))).strip()
    meta = {
        "contract_no": cno,
        "po_no": con_meta.get("po_no") or "",
        "signed_at": con_meta.get("signed_at") or "Beijing",
        "title": q_data.get("title") or "DUOWEI Metal Cladding & Decking Materials",
        "currency": cur,
        "fx_rate": fx,
        "contract_total": total_fx,
        "buyer_name": con_meta.get("buyer_name") or q_data.get("customer_name") or (cust and cust["company_name"]) or "",
        "buyer_address": con_meta.get("buyer_address") or ", ".join(x for x in ((cust and cust["address"]) or "", (cust and cust["country"]) or "") if x),
        "buyer_contact": con_meta.get("buyer_contact") or " ".join(x for x in ((cust and cust["contact_person"]) or "", (cust and cust["email"]) or "") if x),
        "seller_name": con_meta.get("seller_name") or company.get("name") or "",
        "seller_address": con_meta.get("seller_address") or company.get("address") or "",
        "incoterm": q_data.get("incoterm") or "FOB",
        "port": q_data.get("port") or "Tianjin / Xingang",
        "lead_days": int(con_meta.get("lead_days") or 30),
        "advance_pct": float(con_meta.get("advance_pct") if con_meta.get("advance_pct") not in (None, "") else 0.30),
        "balance_pct": float(con_meta.get("balance_pct") if con_meta.get("balance_pct") not in (None, "") else 0.70),
        "bank_name": con_meta.get("bank_name") or "",
        "swift_code": con_meta.get("swift_code") or "",
        "account_no": con_meta.get("account_no") or "",
        "remark": con_meta.get("remark") or q_data.get("remark") or "",
        "extra_rows": [
            (pallet_label, pallet_fx),
            (freight_label, freight),
            ("海外安装指导费 Installation Supervision Service", install_usd),
        ],
    }
    data = contract_doc.build_sales_contract_docx(meta, items)
    return f"外贸销售合同-{cno}.docx", data


def _parse_uploaded_rows(b: dict) -> list[dict]:
    """解析 JSON rows、CSV 文本或 base64 xlsx（openpyxl 优先，回退 OOXML）。"""
    if isinstance(b.get("rows"), list):
        return [r for r in b["rows"] if isinstance(r, dict)]
    if b.get("csv_text"):
        rdr = csv.DictReader(io.StringIO(str(b["csv_text"]).lstrip("\ufeff")))
        return [dict(r) for r in rdr]
    b64 = b.get("data_base64") or ""
    if b64:
        if "," in b64 and b64.startswith("data:"):
            b64 = b64.split(",", 1)[1]
        raw = base64.b64decode(b64)
        try:
            import openpyxl
            wb = openpyxl.load_workbook(io.BytesIO(raw), data_only=True)
            ws = wb.active
            rows_it = list(ws.iter_rows(values_only=True))
            if len(rows_it) < 2:
                return []
            headers = [str(h or "").strip() for h in rows_it[0]]
            out = []
            for row in rows_it[1:]:
                if not any(v is not None and str(v).strip() for v in row):
                    continue
                out.append({headers[i]: row[i] for i in range(min(len(headers), len(row))) if headers[i]})
            return out
        except ImportError:
            with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
                sheet_name = next((n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")), "")
                if not sheet_name:
                    return []
                shared = []
                if "xl/sharedStrings.xml" in zf.namelist():
                    sroot = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
                    for si in sroot.findall(f"{ns}si"):
                        shared.append("".join(t.text or "" for t in si.iter(f"{ns}t")))
                root = ET.fromstring(zf.read(sheet_name))
                ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
                matrix = []
                for row in root.findall(f".//{ns}row"):
                    vals = []
                    for cell in row.findall(f"{ns}c"):
                        t = cell.attrib.get("t", "")
                        if t == "inlineStr":
                            v = "".join(x.text or "" for x in cell.iter(f"{ns}t"))
                        else:
                            ve = cell.find(f"{ns}v")
                            v = ve.text if ve is not None else ""
                            if t == "s" and v.isdigit() and int(v) < len(shared):
                                v = shared[int(v)]
                        vals.append(v)
                    if any(str(x).strip() for x in vals):
                        matrix.append(vals)
                if len(matrix) < 2:
                    return []
                hdr = [str(h).strip() for h in matrix[0]]
                return [{hdr[i]: r[i] if i < len(r) else "" for i in range(len(hdr)) if hdr[i]} for r in matrix[1:]]
    return []


def _next_quote_no(c) -> str:
    yr = datetime.now().strftime("%Y")
    rows = c.execute("SELECT quote_no FROM quotations WHERE quote_no LIKE ?", (f"QT-{yr}-%",)).fetchall()
    mx = 0
    for r in rows:
        try:
            mx = max(mx, int(r["quote_no"].rsplit("-", 1)[-1]))
        except Exception:
            pass
    return f"QT-{yr}-{mx + 1:03d}"


FX_DEFAULT_RATES = {
    "CNY": 1.0,
    "USD": 7.10,
    "EUR": 7.70,
    "GBP": 9.00,
    "AUD": 4.65,
    "AED": 1.93,
    "SAR": 1.89,
    "HKD": 0.91,
    "JPY": 0.047,
}
FX_CURRENCIES = ("USD", "EUR", "GBP", "AUD", "AED", "SAR", "HKD", "JPY")
FX_CACHE_TTL_SECONDS = 1800
FX_SETTING_KEY = "quote_live_fx_cache"


def _http_get_json(url: str, timeout: float = 6.0) -> dict:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "InquiryCRM/7.0", "Accept": "application/json"},
    )
    opener = netfix.urlopen if netfix is not None else urllib.request.urlopen
    with opener(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    return json.loads(raw)


def _invert_cny_rates(raw_rates: dict, lowercase: bool = False) -> dict:
    rates: dict[str, float] = {"CNY": 1.0}
    for cur in FX_CURRENCIES:
        k = cur.lower() if lowercase else cur
        v = raw_rates.get(k)
        if v is None:
            continue
        fv = float(v)
        if fv > 0:
            rates[cur] = round(1.0 / fv, 4)
    usd = rates.get("USD")
    if usd and usd > 0:
        rates.setdefault("AED", round(usd / 3.6725, 4))
        rates.setdefault("SAR", round(usd / 3.75, 4))
    if not (3.0 <= rates.get("USD", 0.0) <= 15.0) or not (3.0 <= rates.get("EUR", 0.0) <= 15.0):
        raise ValueError("FX rate sanity check failed")
    return rates


def _fetch_fx_from_providers(timeout: float = 6.0) -> dict | None:
    # 1. open.er-api.com
    try:
        data = _http_get_json("https://open.er-api.com/v6/latest/CNY", timeout=timeout)
        if data.get("result") == "success" and isinstance(data.get("rates"), dict):
            rates = _invert_cny_rates(data["rates"], lowercase=False)
            mdate = ""
            utc_s = data.get("time_last_update_utc") or ""
            if utc_s:
                try:
                    mdate = parsedate_to_datetime(utc_s).strftime("%Y-%m-%d")
                except Exception:
                    mdate = ""
            return {
                "rates_to_cny": rates,
                "source": "open.er-api.com",
                "market_date": mdate or datetime.now().strftime("%Y-%m-%d"),
                "updated_at": now_str(),
                "fetched_ts": int(time.time()),
                "live": True,
            }
    except Exception:
        pass
    # 2. frankfurter.app
    try:
        data = _http_get_json(
            "https://api.frankfurter.app/latest?from=CNY&to=USD,EUR,GBP,AUD,HKD,JPY",
            timeout=timeout,
        )
        if isinstance(data.get("rates"), dict):
            rates = _invert_cny_rates(data["rates"], lowercase=False)
            return {
                "rates_to_cny": rates,
                "source": "frankfurter.app",
                "market_date": str(data.get("date") or datetime.now().strftime("%Y-%m-%d"))[:10],
                "updated_at": now_str(),
                "fetched_ts": int(time.time()),
                "live": True,
            }
    except Exception:
        pass
    # 3. jsdelivr currency-api
    try:
        data = _http_get_json(
            "https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@latest/v1/currencies/cny.json",
            timeout=timeout,
        )
        if isinstance(data.get("cny"), dict):
            rates = _invert_cny_rates(data["cny"], lowercase=True)
            return {
                "rates_to_cny": rates,
                "source": "currency-api",
                "market_date": str(data.get("date") or datetime.now().strftime("%Y-%m-%d"))[:10],
                "updated_at": now_str(),
                "fetched_ts": int(time.time()),
                "live": True,
            }
    except Exception:
        pass
    return None


def get_live_fx_rates(c, force: bool = False, allow_network: bool = True) -> dict:
    c.execute("CREATE TABLE IF NOT EXISTS settings (k TEXT PRIMARY KEY, v TEXT)")
    cached = None
    row = c.execute("SELECT v FROM settings WHERE k=?", (FX_SETTING_KEY,)).fetchone()
    if row and row[0]:
        try:
            obj = json.loads(row[0])
            if isinstance(obj, dict) and isinstance(obj.get("rates_to_cny"), dict):
                cached = obj
        except Exception:
            cached = None
    now_ts = int(time.time())
    if not force and cached and (now_ts - int(cached.get("fetched_ts") or 0)) < FX_CACHE_TTL_SECONDS:
        return {**cached, "ok": True, "cached": True, "stale": False}
    if allow_network:
        fresh = _fetch_fx_from_providers()
        if fresh:
            c.execute(
                "INSERT OR REPLACE INTO settings(k, v) VALUES(?, ?)",
                (FX_SETTING_KEY, json.dumps(fresh, ensure_ascii=False)),
            )
            return {**fresh, "ok": True, "cached": False, "stale": False}
    if cached:
        return {
            **cached,
            "ok": True,
            "live": False,
            "cached": True,
            "stale": True,
            "message": "当前未联网，已使用最近缓存汇率",
        }
    return {
        "ok": True,
        "live": False,
        "cached": False,
        "stale": True,
        "source": "内置参考汇率",
        "market_date": "",
        "updated_at": "",
        "fetched_ts": 0,
        "rates_to_cny": dict(FX_DEFAULT_RATES),
        "message": "无法连接实时汇率服务，已使用内置参考汇率",
    }


def _handle_get(c, path: str, q: dict):
    ensure(c)
    if path == "/api/quote/fx":
        force = str(q.get("refresh") or "").lower() in ("1", "true", "yes")
        return get_live_fx_rates(c, force=force, allow_network=True)
    if path == "/api/quote/overview":
        p_cnt = c.execute("SELECT COUNT(*) FROM quote_profiles WHERE COALESCE(deleted_at,'')=''").fetchone()[0]
        f_cnt = c.execute("SELECT COUNT(*) FROM quote_formulas WHERE COALESCE(deleted_at,'')=''").fetchone()[0]
        m_cnt = c.execute("SELECT COUNT(*) FROM quote_materials WHERE COALESCE(deleted_at,'')=''").fetchone()[0]
        q_cnt = c.execute("SELECT COUNT(*) FROM quotations WHERE COALESCE(deleted_at,'')=''").fetchone()[0]
        cats = [r[0] for r in c.execute("SELECT DISTINCT category FROM quote_profiles WHERE COALESCE(deleted_at,'')='' ORDER BY category")]
        custs = [dict(r) for r in c.execute(
            "SELECT id, company_name, country, email FROM customers "
            "WHERE (merged_into IS NULL OR merged_into=0) AND COALESCE(deleted_at,'')='' ORDER BY company_name LIMIT 300"
        )]
        return {
            "ok": True,
            "counts": {"profiles": p_cnt, "formulas": f_cnt, "materials": m_cnt, "quotations": q_cnt},
            "categories": cats,
            "customers": custs,
            "coating_presets": COATING_PRESETS,
            "substrate_presets": SUBSTRATE_PRESETS,
            "substrate_options": SUBSTRATE_OPTIONS,
            "fx_cache": get_live_fx_rates(c, force=False, allow_network=False),
            "next_quote_no": _next_quote_no(c),
        }
    if path == "/api/quote/profiles":
        cat = (q.get("category") or "").strip()
        kind = (q.get("kind") or "").strip()
        kw = (q.get("q") or "").strip()
        where, args = ["COALESCE(deleted_at,'')=''"], []
        if cat:
            where.append("category=?"); args.append(cat)
        if kind:
            where.append("panel_kind=?"); args.append(kind)
        if kw:
            lk = "%" + kw + "%"
            where.append("(code LIKE ? OR name LIKE ? OR material LIKE ? OR process_note LIKE ?)")
            args += [lk] * 4
        rows = [_row_profile(r) for r in c.execute(
            f"SELECT * FROM quote_profiles WHERE {' AND '.join(where)} ORDER BY is_builtin DESC, id", args
        )]
        return {"ok": True, "items": rows}
    if path == "/api/quote/profiles/export.xlsx":
        rows = [_row_profile(r) for r in c.execute(
            "SELECT * FROM quote_profiles WHERE COALESCE(deleted_at,'')='' ORDER BY category, id"
        )]
        data = xlsx.build_xlsx([{
            "name": "版型库",
            "columns": [
                ("版型编码", 18), ("名称", 28), ("分类", 14), ("类型", 10), ("材质", 16),
                ("密度", 10), ("展宽(mm)", 12), ("有效宽(mm)", 12), ("默认厚(mm)", 12),
                ("默认吨价(元)", 14), ("加工费(元/m)", 14), ("关联公式", 22), ("装箱规则", 18), ("工艺说明", 28),
            ],
            "rows": [
                [r["code"], r["name"], r["category"], r["panel_kind"], r["material"], r["density"],
                 r["uncoiled_width_mm"], r["effective_width_mm"], r["default_thickness"],
                 r["default_steel_price"], r["default_process_fee"], r["formula_code"], r["pack_rule_code"], r["process_note"]]
                for r in rows
            ],
        }])
        return {
            "__binary__": True, "data": data,
            "ctype": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "headers": {"Content-Disposition": "attachment; filename*=UTF-8''" + quote("多维板材版型库.xlsx")},
        }
    if path == "/api/quote/formulas":
        rows = [_row_formula(r) for r in c.execute(
            "SELECT * FROM quote_formulas WHERE COALESCE(deleted_at,'')='' ORDER BY is_builtin DESC, id"
        )]
        return {"ok": True, "items": rows}
    if path == "/api/quote/materials":
        kind = (q.get("kind") or "coil").strip()
        mill = (q.get("mill") or "").strip()
        kw = (q.get("q") or "").strip()
        where, args = ["COALESCE(deleted_at,'')=''", "kind=?"], [kind]
        if mill:
            where.append("mill=?"); args.append(mill)
        if kw:
            lk = "%" + kw + "%"
            where.append("(mill LIKE ? OR spec LIKE ? OR coating LIKE ? OR grade LIKE ? OR notes LIKE ?)")
            args += [lk] * 5
        rows = [dict(r) for r in c.execute(
            f"SELECT * FROM quote_materials WHERE {' AND '.join(where)} ORDER BY id", args
        )]
        mills = [r[0] for r in c.execute(
            "SELECT DISTINCT mill FROM quote_materials WHERE kind=? AND COALESCE(deleted_at,'')='' ORDER BY mill",
            (kind,),
        )]
        return {"ok": True, "items": rows, "mills": mills}
    if path == "/api/quote/list":
        rows = [dict(r) for r in c.execute(
            "SELECT * FROM quotations WHERE COALESCE(deleted_at,'')='' ORDER BY id DESC LIMIT 100"
        )]
        return {"ok": True, "items": rows}
    if path == "/api/quote/detail":
        qid = int(q.get("id") or 0)
        head = c.execute("SELECT * FROM quotations WHERE id=? AND COALESCE(deleted_at,'')=''", (qid,)).fetchone()
        if not head:
            return {"ok": False, "message": "报价单不存在"}
        items = [dict(r) for r in c.execute(
            "SELECT * FROM quotation_items WHERE quotation_id=? AND COALESCE(deleted_at,'')='' ORDER BY sort_order, id",
            (qid,),
        )]
        for it in items:
            it["params"] = json.loads(it.pop("params_json") or "{}")
            it["breakdown"] = json.loads(it.pop("breakdown_json") or "{}")
        d = dict(head)
        d["install_meta"] = json.loads(d.pop("install_meta_json") or "{}")
        return {"ok": True, "quotation": d, "items": items}
    if path == "/api/quote/export.xlsx":
        qid = int(q.get("id") or 0)
        head = c.execute("SELECT * FROM quotations WHERE id=?", (qid,)).fetchone()
        if not head:
            return {"ok": False, "message": "报价单不存在"}
        items = []
        for r in c.execute(
            "SELECT * FROM quotation_items WHERE quotation_id=? AND COALESCE(deleted_at,'')='' ORDER BY sort_order, id",
            (qid,),
        ):
            it = dict(r)
            it["params"] = json.loads(it.pop("params_json") or "{}")
            items.append(it)
        fname, data = quote_xlsx.build_formal_quote_xlsx(dict(head), items)
        return {
            "__binary__": True, "data": data,
            "ctype": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "headers": {"Content-Disposition": "attachment; filename*=UTF-8''" + quote(fname)},
        }
    if path == "/api/quote/export/contract.docx":
        qid = int(q.get("id") or 0)
        fname, data = _build_quote_contract(c, {}, qid=qid)
        if not data:
            return {"ok": False, "message": "报价单不存在"}
        return {
            "__binary__": True, "data": data,
            "ctype": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "headers": {"Content-Disposition": "attachment; filename*=UTF-8''" + quote(fname)},
        }
    if path == "/api/quote/truss/catalog":
        sys_code = (q.get("system") or "576V").strip().upper()
        if sys_code not in truss_data.SYSTEMS:
            sys_code = "576V"
        sys_obj = truss_data.SYSTEMS[sys_code]
        return {
            "ok": True,
            "systems": [
                {"code": k, "label": truss_data.SYSTEMS[k]["label"], "effective_width_m": truss_data.SYSTEMS[k]["effective_width_m"],
                 "kind": truss_data.SYSTEMS[k]["kind"], "defaults": truss_data.SYSTEMS[k]["defaults"]}
                for k in truss_data.SYSTEM_ORDER
            ],
            "active_system": sys_code,
            "defaults": sys_obj["defaults"],
            "models": sys_obj["models"],
            "surcharge_rules": truss_data.SURCHARGE_RULES,
        }
    if path == "/api/quote/render":
        fname = re.sub(r"[^A-Za-z0-9._-]", "", Path((q.get("file") or "").strip()).name)
        if not fname:
            return {"ok": False, "message": "渲染图文件名无效"}
        r_path = _renders_dir() / fname
        if not r_path.exists():
            return {"ok": False, "message": "官方渲染图不存在"}
        ext = r_path.suffix.lower()
        ctype = "image/webp" if ext == ".webp" else ("image/png" if ext == ".png" else "image/jpeg")
        return {
            "__binary__": True, "data": r_path.read_bytes(), "ctype": ctype,
            "headers": {"Cache-Control": "private, max-age=86400"},
        }
    if path == "/api/quote/profile/image":
        fname = re.sub(r"[^A-Za-z0-9._-]", "", Path((q.get("file") or "").strip()).name)
        if not fname:
            return {"ok": False, "message": "图片文件名无效"}
        img_path = DATA / "profile_images" / fname
        if not img_path.exists():
            return {"ok": False, "message": "版型图片不存在"}
        ext = img_path.suffix.lower()
        ctype = "image/png" if ext == ".png" else ("image/webp" if ext == ".webp" else "image/jpeg")
        return {
            "__binary__": True, "data": img_path.read_bytes(), "ctype": ctype,
            "headers": {"Cache-Control": "private, max-age=3600"},
        }
    if path == "/api/quote/manual/catalog":
        pdf_ok = _manual_pdf_path().exists()
        return {"ok": True, "available": pdf_ok, **truss_data.MANUAL_25DWBXT1}
    if path == "/api/quote/manual/page":
        data = _render_manual_page(int(q.get("page") or 1), int(q.get("rot") or 0), int(q.get("w") or 1600))
        if not data:
            return {"ok": False, "message": "版型手册 PDF 或目标页未找到"}
        ctype = "image/png" if data.startswith(b"\x89PNG") else "image/jpeg"
        return {
            "__binary__": True, "data": data, "ctype": ctype,
            "headers": {"Cache-Control": "private, max-age=3600"},
        }
    if path == "/api/quote/manual/pdf":
        p_pdf = _manual_pdf_path()
        if not p_pdf.exists():
            return {"ok": False, "message": "版型手册 PDF 未找到"}
        disp = "attachment" if q.get("download") in ("1", "true") else "inline"
        dl_name = "多维金属围护系统版型手册-26DWBXT-1.pdf" if "26DWBXT" in p_pdf.name else "多维金属围护系统版型手册-25DWBXT-1.pdf"
        return {
            "__binary__": True, "data": p_pdf.read_bytes(), "ctype": "application/pdf",
            "headers": {"Content-Disposition": f"{disp}; filename*=UTF-8''" + quote(dl_name)},
        }
    if path == "/api/quote/steel/defaults":
        return {
            "ok": True,
            "presets": list(steel_estimate.PRESETS.values()),
            "paint_presets": list(steel_estimate.PAINT_PRESETS.values()),
            "default_input": steel_estimate.DEFAULT_INPUT,
            "sample": steel_estimate.calculate(),
        }
    return None


def default_item_rebate_rate(formula_code: str, panel_kind: str = "") -> float:
    """按板型/公式预置中国出口退税率（默认彩涂单板按取消退税 0%，夹芯/幕墙/桁架 13%）。"""
    fc = str(formula_code or "").strip().lower()
    pk = str(panel_kind or "").strip().lower()
    if fc == "manual_fee":
        return 0.0
    if fc == "single_sheet_std" or pk == "single":
        return 0.0
    return 0.13


def calc_quote_tax_rebate(
    items: list[dict],
    currency: str = "USD",
    fx_rate: float = 7.1,
    tax_cfg: dict | None = None,
) -> dict:
    """核算快速报价单的出口退税、不退税增值税及附加与双口径毛利。

    支持：
    - enterprise_type: 'trade'（外贸企业免退税，按进项不含税成本 × 退税率）
                       'factory'（生产企业免抵退，按出口 FOB 货值 × 退税率）
    - rate_mode: 'auto'（按板型智能匹配，支持单行自定义 rebate_rate）| '13' | '9' | '0'
    - currency == 'CNY' 时视为内销含税价，自动关闭退税测算。
    """
    cur = str(currency or "USD").strip().upper()
    fx = max(0.01, float(fx_rate or 7.1))
    tc = dict(tax_cfg or {})
    is_export = cur != "CNY"
    enabled = bool(tc.get("enabled", True)) and is_export
    ent = "factory" if str(tc.get("enterprise_type") or "trade").strip().lower() == "factory" else "trade"
    vat_rate = min(0.25, max(0.01, float(tc.get("vat_rate") if tc.get("vat_rate") is not None else 0.13)))
    surcharge_rate = min(0.30, max(0.0, float(tc.get("surcharge_rate") if tc.get("surcharge_rate") is not None else 0.12)))
    rate_mode = str(tc.get("rate_mode") or "auto").strip().lower()
    pass_to_price = bool(tc.get("pass_to_price", False))

    items_cost_inc = 0.0
    items_sale_cny = 0.0
    rebate_total = 0.0
    vat_total = 0.0
    surcharge_total = 0.0
    tax_diff_total = 0.0
    out_lines = []

    for it in (items or []):
        qty = float(it.get("qty_sqm") or 0.0)
        unit_cost = float(it.get("unit_cost_cny") or 0.0)
        unit_fx = float(it.get("unit_price_fx") or 0.0)
        line_cost = round(qty * unit_cost, 2)
        line_sale = round(qty * unit_fx * fx, 2)
        items_cost_inc += line_cost
        items_sale_cny += line_sale

        fc = str(it.get("formula_code") or "")
        pk = str(it.get("panel_kind") or "")
        if not enabled or fc == "manual_fee":
            r_rate = 0.0
        elif rate_mode == "auto":
            if it.get("rebate_rate") not in (None, ""):
                r_rate = max(0.0, min(0.25, float(it.get("rebate_rate") or 0.0)))
            else:
                r_rate = default_item_rebate_rate(fc, pk)
        else:
            try:
                r_rate = max(0.0, min(0.25, float(rate_mode) / 100.0))
            except Exception:
                r_rate = default_item_rebate_rate(fc, pk)

        line_rebate = 0.0
        line_vat = 0.0
        line_sur = 0.0
        line_diff = 0.0
        if enabled and fc != "manual_fee":
            if r_rate > 0:
                if ent == "factory":
                    line_rebate = round(line_sale * r_rate, 2)
                    line_diff = round(line_sale * max(0.0, vat_rate - r_rate), 2)
                else:
                    cost_ex = line_cost / (1.0 + vat_rate)
                    line_rebate = round(cost_ex * r_rate, 2)
                    line_diff = round(cost_ex * max(0.0, vat_rate - r_rate), 2)
            else:
                line_vat = round(max(0.0, (line_sale - line_cost) / (1.0 + vat_rate) * vat_rate), 2)
                line_sur = round(line_vat * surcharge_rate, 2)

        rebate_total += line_rebate
        vat_total += line_vat
        surcharge_total += line_sur
        tax_diff_total += line_diff
        line_profit_no = line_sale - line_cost - line_vat - line_sur
        line_profit_with = line_profit_no + line_rebate
        out_lines.append({
            "profile_code": str(it.get("profile_code") or ""),
            "rebate_rate": round(r_rate, 4),
            "cost_inc_cny": line_cost,
            "sale_cny": line_sale,
            "rebate_cny": line_rebate,
            "vat_cny": line_vat,
            "surcharge_cny": line_sur,
            "tax_diff_cny": line_diff,
            "margin_no_rebate_pct": round((line_profit_no / line_sale * 100.0) if line_sale > 0 else 0.0, 2),
            "margin_with_rebate_pct": round((line_profit_with / line_sale * 100.0) if line_sale > 0 else 0.0, 2),
        })

    items_cost_inc = round(items_cost_inc, 2)
    items_sale_cny = round(items_sale_cny, 2)
    rebate_total = round(rebate_total, 2)
    vat_total = round(vat_total, 2)
    surcharge_total = round(surcharge_total, 2)
    vat_and_surcharge = round(vat_total + surcharge_total, 2)
    tax_diff_total = round(tax_diff_total, 2)

    profit_no = round(items_sale_cny - items_cost_inc - vat_and_surcharge, 2)
    profit_with = round(profit_no + rebate_total, 2)
    margin_no_pct = round((profit_no / items_sale_cny * 100.0) if items_sale_cny > 0 else 0.0, 2)
    margin_with_pct = round((profit_with / items_sale_cny * 100.0) if items_sale_cny > 0 else 0.0, 2)
    rebate_pct = round((rebate_total / items_sale_cny * 100.0) if items_sale_cny > 0 else 0.0, 2)

    return {
        "ok": True,
        "enabled": enabled,
        "is_export": is_export,
        "enterprise_type": ent,
        "vat_rate": vat_rate,
        "surcharge_rate": surcharge_rate,
        "rate_mode": rate_mode,
        "pass_to_price": pass_to_price,
        "currency": cur,
        "fx_rate": fx,
        "items_cost_inc_cny": items_cost_inc,
        "items_sale_cny": items_sale_cny,
        "rebate_total_cny": rebate_total,
        "rebate_pct": rebate_pct,
        "vat_total_cny": vat_total,
        "surcharge_total_cny": surcharge_total,
        "vat_and_surcharge_cny": vat_and_surcharge,
        "tax_diff_cny": tax_diff_total,
        "profit_no_rebate_cny": profit_no,
        "margin_no_rebate_pct": margin_no_pct,
        "profit_with_rebate_cny": profit_with,
        "margin_with_rebate_pct": margin_with_pct,
        "lines": out_lines,
    }


def _handle_post(c, path: str, b: dict, user=None):
    ensure(c)
    now = now_str()
    if path == "/api/quote/calculate":
        return calculate_item(c, b)
    if path == "/api/quote/calc_tax":
        return calc_quote_tax_rebate(
            b.get("items") or [],
            str(b.get("currency") or "USD"),
            float(b.get("fx_rate") or 7.1),
            b.get("tax_rebate") if isinstance(b.get("tax_rebate"), dict) else b,
        )
    if path == "/api/quote/matrix":
        return calculate_matrix(c, b)
    if path == "/api/quote/truss/calc":
        return calculate_truss(b)
    if path == "/api/quote/truss/web-calc":
        return calculate_truss_web_and_tn(b)
    if path == "/api/quote/steel/calc":
        return steel_estimate.calculate(b)
    if path == "/api/quote/steel/export.xlsx":
        fname, data = steel_estimate.export_xlsx(b)
        return {
            "__binary__": True, "data": data,
            "ctype": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "headers": {"Content-Disposition": "attachment; filename*=UTF-8''" + quote(fname)},
        }
    if path == "/api/quote/export/contract.docx":
        fname, data = _build_quote_contract(c, b, qid=int(b.get("quotation_id") or 0))
        if not data:
            return {"ok": False, "message": "生成合同失败"}
        return {
            "__binary__": True, "data": data,
            "ctype": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "headers": {"Content-Disposition": "attachment; filename*=UTF-8''" + quote(fname)},
        }
    if path == "/api/quote/install-fee":
        return calculate_install_fee(b)
    if path == "/api/quote/formula/test":
        try:
            r = evaluate_formula(b.get("formula") or b, b.get("inputs") or {})
            return r
        except Exception as e:
            return {"ok": False, "message": "公式试算失败：%s" % e}
    if path == "/api/quote/formula/save":
        code = (b.get("code") or "").strip()
        name = (b.get("name") or "").strip()
        expr = (b.get("expr") or "").strip()
        if not code or not name or not expr:
            return {"ok": False, "message": "公式编码、名称与主公式表达式不能为空"}
        # 先做一次沙盒试算验证语法与变量合法性
        vars_list = b.get("vars") or []
        lookups = b.get("lookups") or {}
        if isinstance(lookups, str):
            lookups = json.loads(lookups or "{}")
        try:
            test_f = {"code": code, "expr": expr, "weight_expr": b.get("weight_expr") or "0", "vars": vars_list, "lookups": lookups}
            evaluate_formula(test_f, {})
        except Exception as e:
            return {"ok": False, "message": "公式语法或默认变量校验失败：%s" % e}
        fid = int(b.get("id") or 0)
        if fid:
            c.execute(
                "UPDATE quote_formulas SET name=?,category=?,output_unit=?,description=?,expr=?,weight_expr=?,"
                "vars_json=?,lookups_json=?,deleted_at='',updated_at=? WHERE id=?",
                (name, b.get("category") or "自定义", b.get("output_unit") or "元/㎡", b.get("description") or "",
                 expr, b.get("weight_expr") or "0",
                 json.dumps(vars_list, ensure_ascii=False), json.dumps(lookups, ensure_ascii=False), now, fid),
            )
        else:
            c.execute(
                "INSERT INTO quote_formulas(code,name,category,output_unit,description,expr,weight_expr,"
                "vars_json,lookups_json,is_builtin,deleted_at,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,0,'',?,?) "
                "ON CONFLICT(code) DO UPDATE SET name=excluded.name,category=excluded.category,"
                "output_unit=excluded.output_unit,description=excluded.description,expr=excluded.expr,"
                "weight_expr=excluded.weight_expr,vars_json=excluded.vars_json,lookups_json=excluded.lookups_json,"
                "deleted_at='',updated_at=excluded.updated_at",
                (code, name, b.get("category") or "自定义", b.get("output_unit") or "元/㎡", b.get("description") or "",
                 expr, b.get("weight_expr") or "0",
                 json.dumps(vars_list, ensure_ascii=False), json.dumps(lookups, ensure_ascii=False), now, now),
            )
        return {"ok": True, "message": "报价公式已保存"}
    if path == "/api/quote/formula/delete":
        fid = int(b.get("id") or 0)
        c.execute("UPDATE quote_formulas SET deleted_at=? WHERE id=?", (now, fid))
        return {"ok": True, "message": "公式已移出活跃库"}
    if path == "/api/quote/formulas/reset":
        all_fm = seed.BUILTIN_FORMULAS + truss_data.TRUSS_FORMULAS
        for f in all_fm:
            c.execute(
                "INSERT INTO quote_formulas(code,name,category,output_unit,description,expr,weight_expr,"
                "vars_json,lookups_json,is_builtin,deleted_at,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,1,'',?,?) "
                "ON CONFLICT(code) DO UPDATE SET name=excluded.name,category=excluded.category,"
                "output_unit=excluded.output_unit,description=excluded.description,expr=excluded.expr,"
                "weight_expr=excluded.weight_expr,vars_json=excluded.vars_json,lookups_json=excluded.lookups_json,"
                "deleted_at='',updated_at=excluded.updated_at",
                (f["code"], f["name"], f["category"], f["output_unit"], f["description"],
                 f["expr"], f["weight_expr"],
                 json.dumps(f["vars"], ensure_ascii=False), json.dumps(f["lookups"], ensure_ascii=False), now, now),
            )
        return {"ok": True, "message": "已恢复全部 %d 套内置报价公式" % len(all_fm)}
    if path == "/api/quote/profile/save":
        code = (b.get("code") or "").strip()
        name = (b.get("name") or "").strip()
        if not code or not name:
            return {"ok": False, "message": "版型编码和名称不能为空"}
        thks = b.get("thickness_options") or [float(b.get("default_thickness") or 0.5)]
        if isinstance(thks, str):
            thks = [float(x.strip()) for x in thks.split(",") if x.strip()]
        pid = int(b.get("id") or 0)
        vals = (
            name, b.get("category") or "单板", b.get("panel_kind") or "single", b.get("material") or "彩钢板",
            float(b.get("density") or 7.85), float(b.get("uncoiled_width_mm") or 1000),
            float(b.get("effective_width_mm") or 1000), json.dumps(thks, ensure_ascii=False),
            float(b.get("default_thickness") or 0.5), float(b.get("default_steel_price") or 6500),
            float(b.get("default_process_fee") or 1.7), b.get("process_note") or "",
            b.get("formula_code") or "single_sheet_std", b.get("pack_rule_code") or "single_weight_20t",
            float(b.get("pack_cap_sqm") or 0),
        )
        if pid:
            c.execute(
                "UPDATE quote_profiles SET name=?,category=?,panel_kind=?,material=?,density=?,"
                "uncoiled_width_mm=?,effective_width_mm=?,thickness_options_json=?,default_thickness=?,"
                "default_steel_price=?,default_process_fee=?,process_note=?,formula_code=?,pack_rule_code=?,"
                "pack_cap_sqm=?,deleted_at='',updated_at=? WHERE id=?",
                vals + (now, pid),
            )
        else:
            c.execute(
                "INSERT INTO quote_profiles(code,name,category,panel_kind,material,density,uncoiled_width_mm,"
                "effective_width_mm,thickness_options_json,default_thickness,default_steel_price,default_process_fee,"
                "process_note,formula_code,pack_rule_code,pack_cap_sqm,variants_json,is_builtin,deleted_at,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?, '[]',0,'',?,?) "
                "ON CONFLICT(code) DO UPDATE SET name=excluded.name,category=excluded.category,"
                "panel_kind=excluded.panel_kind,material=excluded.material,density=excluded.density,"
                "uncoiled_width_mm=excluded.uncoiled_width_mm,effective_width_mm=excluded.effective_width_mm,"
                "thickness_options_json=excluded.thickness_options_json,default_thickness=excluded.default_thickness,"
                "default_steel_price=excluded.default_steel_price,default_process_fee=excluded.default_process_fee,"
                "process_note=excluded.process_note,formula_code=excluded.formula_code,"
                "pack_rule_code=excluded.pack_rule_code,pack_cap_sqm=excluded.pack_cap_sqm,"
                "deleted_at='',updated_at=excluded.updated_at",
                (code,) + vals + (now, now),
            )
        return {"ok": True, "message": "版型已保存"}
    if path == "/api/quote/profile/delete":
        c.execute("UPDATE quote_profiles SET deleted_at=? WHERE id=?", (now, int(b.get("id") or 0)))
        return {"ok": True, "message": "版型已软删除"}
    if path == "/api/quote/profile/diagram":
        pid = int(b.get("id") or 0)
        code = (b.get("code") or "").strip()
        row = c.execute(
            "SELECT * FROM quote_profiles WHERE " + ("id=?" if pid else "code=?"),
            (pid if pid else code,),
        ).fetchone()
        if not row:
            return {"ok": False, "message": "未找到目标版型"}
        custom = json.loads(row["custom_json"] or "{}")
        diag = b.get("diagram") or {}
        if isinstance(diag, str):
            diag = json.loads(diag or "{}")
        custom["diagram"] = diag
        upd_cols = ["custom_json=?", "updated_at=?"]
        upd_vals = [json.dumps(custom, ensure_ascii=False), now]
        for k in ("effective_width_mm", "uncoiled_width_mm", "default_thickness"):
            if b.get(k) not in (None, ""):
                try:
                    upd_cols.append(f"{k}=?")
                    upd_vals.append(float(b[k]))
                except Exception:
                    pass
        if b.get("process_note") is not None:
            upd_cols.append("process_note=?")
            upd_vals.append(str(b["process_note"]))
        upd_vals.append(row["id"])
        c.execute(f"UPDATE quote_profiles SET {', '.join(upd_cols)} WHERE id=?", upd_vals)
        fresh = c.execute("SELECT * FROM quote_profiles WHERE id=?", (row["id"],)).fetchone()
        return {"ok": True, "profile": _row_profile(fresh), "message": "板型图参数与尺寸标注已保存"}
    if path == "/api/quote/render":
        fname = re.sub(r"[^A-Za-z0-9._-]", "", Path((q.get("file") or "").strip()).name)
        if not fname:
            return {"ok": False, "message": "渲染图文件名无效"}
        r_path = _renders_dir() / fname
        if not r_path.exists():
            return {"ok": False, "message": "官方渲染图不存在"}
        ext = r_path.suffix.lower()
        ctype = "image/webp" if ext == ".webp" else ("image/png" if ext == ".png" else "image/jpeg")
        return {
            "__binary__": True, "data": r_path.read_bytes(), "ctype": ctype,
            "headers": {"Cache-Control": "private, max-age=86400"},
        }
    if path == "/api/quote/profile/image":
        pid = int(b.get("id") or 0)
        code = (b.get("code") or "").strip()
        row = c.execute(
            "SELECT * FROM quote_profiles WHERE " + ("id=?" if pid else "code=?"),
            (pid if pid else code,),
        ).fetchone()
        if not row:
            return {"ok": False, "message": "未找到目标版型"}
        custom = json.loads(row["custom_json"] or "{}")
        img_dir = DATA / "profile_images"
        img_dir.mkdir(parents=True, exist_ok=True)
        if b.get("clear"):
            custom.pop("custom_image", None)
            c.execute("UPDATE quote_profiles SET custom_json=?, updated_at=? WHERE id=?",
                      (json.dumps(custom, ensure_ascii=False), now, row["id"]))
            fresh = c.execute("SELECT * FROM quote_profiles WHERE id=?", (row["id"],)).fetchone()
            return {"ok": True, "profile": _row_profile(fresh), "message": "已恢复默认系统板型图"}
        raw_b64 = (b.get("data_base64") or "").strip()
        if not raw_b64:
            return {"ok": False, "message": "缺少图片数据"}
        ext = ".png"
        if "," in raw_b64 and raw_b64.startswith("data:image/"):
            head, raw_b64 = raw_b64.split(",", 1)
            if "jpeg" in head or "jpg" in head:
                ext = ".jpg"
            elif "webp" in head:
                ext = ".webp"
        try:
            blob = base64.b64decode(raw_b64)
        except Exception:
            return {"ok": False, "message": "图片 Base64 解码失败"}
        if len(blob) > 8 * 1024 * 1024:
            return {"ok": False, "message": "图片文件过大，请控制在 8MB 以内"}
        safe_code = re.sub(r"[^A-Za-z0-9_-]", "_", row["code"]) or f"prof_{row['id']}"
        fname = f"{safe_code}_{int(time.time())}{ext}"
        (img_dir / fname).write_bytes(blob)
        custom["custom_image"] = fname
        c.execute("UPDATE quote_profiles SET custom_json=?, updated_at=? WHERE id=?",
                  (json.dumps(custom, ensure_ascii=False), now, row["id"]))
        fresh = c.execute("SELECT * FROM quote_profiles WHERE id=?", (row["id"],)).fetchone()
        return {"ok": True, "profile": _row_profile(fresh), "message": "自定义板型图已上传并绑定"}
    if path == "/api/quote/profiles/import":
        rows = _parse_uploaded_rows(b)
        if not rows:
            return {"ok": False, "message": "未识别到可导入的版型行"}
        imported = 0
        for idx, row in enumerate(rows, 1):
            code = str(row.get("code") or row.get("版型编码") or row.get("板型") or f"IMP-{idx}").strip()
            name = str(row.get("name") or row.get("名称") or code).strip()
            if not code:
                continue
            def num(keys, dft):
                for k in keys:
                    if row.get(k) not in (None, ""):
                        try:
                            return float(row[k])
                        except Exception:
                            pass
                return dft
            uncoil = num(["uncoiled_width_mm", "展宽(mm)", "原材展宽"], 1000.0)
            eff = num(["effective_width_mm", "有效宽(mm)", "有效宽度"], 1000.0)
            if uncoil < 10:
                uncoil *= 1000.0
            if eff < 10:
                eff *= 1000.0
            thk = num(["default_thickness", "默认厚(mm)", "厚度"], 0.5)
            dens = num(["density", "密度"], 7.85)
            sp = num(["default_steel_price", "默认吨价(元)", "材料吨单价"], 6500.0)
            pf = num(["default_process_fee", "加工费(元/m)", "加工费米单价"], 1.7)
            c.execute(
                "INSERT INTO quote_profiles(code,name,category,panel_kind,material,density,uncoiled_width_mm,"
                "effective_width_mm,thickness_options_json,default_thickness,default_steel_price,default_process_fee,"
                "process_note,formula_code,pack_rule_code,pack_cap_sqm,variants_json,is_builtin,deleted_at,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?, '[]',0,'',?,?) "
                "ON CONFLICT(code) DO UPDATE SET name=excluded.name,category=excluded.category,"
                "material=excluded.material,density=excluded.density,uncoiled_width_mm=excluded.uncoiled_width_mm,"
                "effective_width_mm=excluded.effective_width_mm,default_thickness=excluded.default_thickness,"
                "default_steel_price=excluded.default_steel_price,default_process_fee=excluded.default_process_fee,"
                "deleted_at='',updated_at=excluded.updated_at",
                (code, name, str(row.get("category") or row.get("分类") or "导入版型"),
                 str(row.get("panel_kind") or row.get("类型") or "single"),
                 str(row.get("material") or row.get("材质") or "彩钢板"), dens, uncoil, eff,
                 json.dumps([thk]), thk, sp, pf, str(row.get("process_note") or row.get("工艺说明") or ""),
                 str(row.get("formula_code") or row.get("关联公式") or "single_sheet_std"),
                 str(row.get("pack_rule_code") or row.get("装箱规则") or "single_weight_20t"),
                 num(["pack_cap_sqm"], 0.0), now, now),
            )
            imported += 1
        return {"ok": True, "imported": imported, "message": "已导入 %d 条版型配置" % imported}
    if path == "/api/quote/material/save":
        mid = int(b.get("id") or 0)
        vals = (
            b.get("kind") or "coil", b.get("mill") or "", b.get("grade") or "", b.get("spec") or "",
            b.get("coating") or "", str(b.get("density") or ""), float(b.get("price_50mm") or 0),
            float(b.get("price_60plus") or 0), float(b.get("price_ton") or 0), b.get("unit") or "元/吨",
            b.get("effective_date") or datetime.now().strftime("%Y-%m-%d"), b.get("notes") or "", now,
        )
        if mid:
            c.execute(
                "UPDATE quote_materials SET kind=?,mill=?,grade=?,spec=?,coating=?,density=?,"
                "price_50mm=?,price_60plus=?,price_ton=?,unit=?,effective_date=?,notes=?,deleted_at='',updated_at=? WHERE id=?",
                vals + (mid,),
            )
        else:
            c.execute(
                "INSERT INTO quote_materials(kind,mill,grade,spec,coating,density,price_50mm,price_60plus,"
                "price_ton,unit,effective_date,notes,is_builtin,deleted_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,0,'',?)",
                vals,
            )
        return {"ok": True, "message": "原料价格已保存"}
    if path == "/api/quote/material/delete":
        c.execute("UPDATE quote_materials SET deleted_at=? WHERE id=?", (now, int(b.get("id") or 0)))
        return {"ok": True, "message": "已删除该条原料价目"}
    if path == "/api/quote/materials/import":
        rows = _parse_uploaded_rows(b)
        if not rows:
            return {"ok": False, "message": "未识别到可导入的原料价格行"}
        added = 0
        for row in rows:
            mill = str(row.get("mill") or row.get("钢厂") or row.get("品牌") or "").strip()
            spec = str(row.get("spec") or row.get("规格") or row.get("厚度") or "").strip()
            coating = str(row.get("coating") or row.get("镀层") or "").strip()
            pt = float(row.get("price_ton") or row.get("价格") or row.get("吨价") or 0)
            if not mill or pt <= 0:
                continue
            c.execute(
                "INSERT INTO quote_materials(kind,mill,grade,spec,coating,price_ton,unit,effective_date,notes,is_builtin,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,0,?)",
                (row.get("kind") or "coil", mill, str(row.get("grade") or "彩涂卷"), spec, coating, pt,
                 str(row.get("unit") or "元/吨"), str(row.get("effective_date") or datetime.now().strftime("%Y-%m-%d")),
                 str(row.get("notes") or ""), now),
            )
            added += 1
        return {"ok": True, "imported": added, "message": "已导入 %d 条原料价格记录" % added}
    if path == "/api/quote/save":
        qid = int(b.get("id") or 0)
        qno = (b.get("quote_no") or "").strip() or _next_quote_no(c)
        fx = max(0.01, float(b.get("fx_rate") or 7.1))
        im = dict(b.get("install_meta") or {})
        freight_fx = float(b.get("freight_total") or 0)
        if b.get("freight_per_box") is not None:
            f_per = max(0.0, float(b.get("freight_per_box") or 0))
            f_cnt = max(0, int(round(float(b.get("freight_containers") or 0))))
            im["freight_per_box"] = f_per
            im["freight_containers"] = f_cnt
            im["freight_containers_manual"] = bool(b.get("freight_containers_manual"))
            im["freight_container_type"] = str(b.get("freight_container_type") or "40HQ")
            if f_per > 0 and f_cnt > 0:
                freight_fx = round(f_per * f_cnt, 2)
        pallet_cny = float(b.get("pallet_fee_total") or 0)
        if b.get("pallet_per_box") is not None:
            p_per = max(0.0, float(b.get("pallet_per_box") or 0))
            p_cnt = max(0, int(round(float(b.get("freight_containers") or im.get("freight_containers") or 0))))
            im["pallet_per_box"] = p_per
            im["pallet_containers"] = p_cnt
            if p_cnt > 0:
                pallet_cny = round(p_per * p_cnt, 2)
        if isinstance(b.get("tax_rebate"), dict):
            im["tax_rebate"] = b["tax_rebate"]
        elif isinstance((b.get("install_meta") or {}).get("tax_rebate"), dict):
            im["tax_rebate"] = b["install_meta"]["tax_rebate"]
        if isinstance(im.get("tax_rebate"), dict):
            im["tax_rebate_summary"] = calc_quote_tax_rebate(
                b.get("items") or [],
                str(b.get("currency") or "USD"),
                fx,
                im["tax_rebate"],
            )
        install_usd = float(b.get("install_fee_usd") or 0)
        items = b.get("items") or []
        items_cny = sum(float(it.get("subtotal_cny") or 0) for it in items)
        items_fx = sum(float(it.get("subtotal_fx") or 0) for it in items)
        total_cny = round(items_cny + pallet_cny + freight_fx * fx + install_usd * fx, 2)
        total_fx = round(items_fx + (pallet_cny / fx) + freight_fx + install_usd, 2)
        uname = (user or {}).get("username", "")
        if qid:
            c.execute(
                "UPDATE quotations SET title=?,customer_id=?,customer_name=?,inquiry_id=?,incoterm=?,port=?,"
                "currency=?,fx_rate=?,target_margin=?,valid_days=?,freight_total=?,pallet_fee_total=?,"
                "install_fee_usd=?,install_meta_json=?,total_cny=?,total_fx=?,status=?,remark=?,updated_at=? WHERE id=?",
                (b.get("title") or qno, b.get("customer_id") or None, b.get("customer_name") or "",
                 b.get("inquiry_id") or None, b.get("incoterm") or "FOB", b.get("port") or "Tianjin",
                 b.get("currency") or "USD", fx, float(b.get("target_margin") or 0.14),
                 int(b.get("valid_days") or 15), freight_fx, pallet_cny, install_usd,
                 json.dumps(im, ensure_ascii=False),
                 total_cny, total_fx, b.get("status") or "saved", b.get("remark") or "", now, qid),
            )
            c.execute("DELETE FROM quotation_items WHERE quotation_id=?", (qid,))
        else:
            cur = c.execute(
                "INSERT INTO quotations(quote_no,title,customer_id,customer_name,inquiry_id,incoterm,port,"
                "currency,fx_rate,target_margin,valid_days,freight_total,pallet_fee_total,install_fee_usd,"
                "install_meta_json,total_cny,total_fx,status,remark,created_by,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (qno, b.get("title") or qno, b.get("customer_id") or None, b.get("customer_name") or "",
                 b.get("inquiry_id") or None, b.get("incoterm") or "FOB", b.get("port") or "Tianjin",
                 b.get("currency") or "USD", fx, float(b.get("target_margin") or 0.14),
                 int(b.get("valid_days") or 15), freight_fx, pallet_cny, install_usd,
                 json.dumps(im, ensure_ascii=False),
                 total_cny, total_fx, b.get("status") or "saved", b.get("remark") or "", uname, now, now),
            )
            qid = cur.lastrowid
        for idx, it in enumerate(items, 1):
            c.execute(
                "INSERT INTO quotation_items(quotation_id,profile_code,profile_name,formula_code,spec_summary,"
                "thickness_mm,core_thickness_mm,width_mm,length_m,qty_sqm,unit_cost_cny,unit_price_fx,"
                "weight_kg_m2,total_weight_kg,subtotal_cny,subtotal_fx,params_json,breakdown_json,sort_order) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (qid, it.get("profile_code") or "", it.get("profile_name") or "", it.get("formula_code") or "",
                 it.get("spec_summary") or "", float(it.get("thickness_mm") or 0),
                 float(it.get("core_thickness_mm") or 0), float(it.get("width_mm") or 1000),
                 float(it.get("length_m") or 6.0), float(it.get("qty_sqm") or 0),
                 float(it.get("unit_cost_cny") or 0), float(it.get("unit_price_fx") or 0),
                 float(it.get("weight_kg_m2") or 0), float(it.get("total_weight_kg") or 0),
                 float(it.get("subtotal_cny") or 0), float(it.get("subtotal_fx") or 0),
                 json.dumps(it.get("params") or {}, ensure_ascii=False),
                 json.dumps(it.get("trace") or [], ensure_ascii=False), idx),
            )
        import crm_m2
        actual_margin = crm_m2.compute_quote_margin(items, fx, float(b.get("target_margin") or 0.14))
        submit_note = "__FORCE_PENDING__" if b.get("force_approval") else str(b.get("approval_note") or "")
        ap_status, ap_msg = crm_m2.evaluate_save_approval(c, qid, qno, actual_margin, user, submit_note)
        return {
            "ok": True,
            "id": qid,
            "quote_no": qno,
            "total_cny": total_cny,
            "total_fx": total_fx,
            "actual_margin": round(actual_margin * 100.0, 2),
            "approval_status": ap_status,
            "approval_message": ap_msg,
            "message": ap_msg or ("报价单 %s 已保存" % qno),
        }
    if path == "/api/quote/export_formal.xlsx":
        qhead = b.get("quotation") if isinstance(b.get("quotation"), dict) else b
        qitems = b.get("items") if isinstance(b.get("items"), list) else (qhead.get("items") or [])
        fname, data = quote_xlsx.build_formal_quote_xlsx(
            qhead, qitems, prefs=b.get("prefs") or {}, lang=str(b.get("lang") or "zh"),
        )
        return {
            "__binary__": True, "data": data,
            "ctype": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "headers": {"Content-Disposition": "attachment; filename*=UTF-8''" + quote(fname)},
        }
    if path == "/api/quote/delete":
        c.execute("UPDATE quotations SET deleted_at=? WHERE id=?", (now, int(b.get("id") or 0)))
        return {"ok": True, "message": "报价单已删除"}
    return None


def get_module_spec():
    from framework import ModuleSpec
    return ModuleSpec(
        id="quotation",
        name="自动报价与版型公式库",
        version="7.0.0",
        prefix="/api/quote/",
        description="多维板材/钢筋桁架楼承板自动报价、26DWBXT-1板型图集浏览、AST安全公式配置、彩涂与芯材价目及双语外贸合同导出",
        ensure_schema=ensure,
        handle_get=_handle_get,
        handle_post=_handle_post,
        audit_names={
            "/api/quote/save": "保存自动报价单",
            "/api/quote/delete": "删除报价单",
            "/api/quote/formula/save": "保存报价公式",
            "/api/quote/profile/save": "保存版型库记录",
            "/api/quote/profiles/import": "批量导入版型",
            "/api/quote/export/contract.docx": "导出法务双语销售合同",
        },
        sub_entries=[
            {"id": "builder", "label": "自动报价工作台"},
            {"id": "formulas", "label": "报价公式配置"},
            {"id": "profiles", "label": "版型库管理"},
            {"id": "materials", "label": "彩涂与芯材价目"},
        ],
    )
