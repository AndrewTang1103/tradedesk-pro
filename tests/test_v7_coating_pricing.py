# -*- coding: utf-8 -*-
"""外贸工作台 Pro v7.0 · 涂层体系与基板镀层联动调价专项测试。"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_TMP_DIR = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["CRM_DATA_DIR"] = _TMP_DIR.name
sys.path.insert(0, str(ROOT))

import core  # noqa: E402
import quotation  # noqa: E402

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
    core.init_db()
    with core.DB_LOCK, core.connect() as c:
        quotation.ensure(c)

        print("1. 全 8 大板材品类涂层阶梯调价严格递增（含 pure_core 与 earl_diamond）")
        groups = [
            ("pure_core", "rockwool"),
            ("pu_edge", "rockwool"),
            ("single", ""),
            ("pir", ""),
            ("nonstd", ""),
            ("sy_pu_pir", "pu"),
            ("earl", "straight"),
            ("earl", "diamond"),
        ]
        base_params = {"outer_t": 0.5, "outer_p": 7540, "inner_t": 0.5, "inner_p": 7240, "core_t": 200, "core_p": 310}
        for grp, sk in groups:
            costs = []
            for code in ("PE_STD", "PE_25", "SMP", "HDP", "PVDF"):
                r = quotation.calculate_matrix(c, {
                    "group": grp, "sub_kind": sk,
                    "coating_code": code, "substrate_code": "AZ100",
                    "params": dict(base_params),
                })
                costs.append(r["cells"][0]["unit_cost_cny"])
            strict = all(costs[i] < costs[i + 1] for i in range(len(costs) - 1))
            check(strict, f"{grp}/{sk or '-'} 涂层阶梯 PE<PE25<SMP<HDP<PVDF: {costs}")

        print("2. 基板镀层阶梯调价（AZ60 < AZ100 < AZ150 < AZ180 < Z275）")
        sub_costs = []
        sub_surs = []
        for sub in ("AZ60", "AZ100", "AZ150", "AZ180", "Z275"):
            r = quotation.calculate_matrix(c, {
                "group": "pure_core", "sub_kind": "rockwool",
                "coating_code": "PE_STD", "substrate_code": sub,
                "params": dict(base_params),
            })
            cell = r["cells"][0]
            sub_costs.append(cell["unit_cost_cny"])
            sub_surs.append(cell["substrate_surcharge_ton"])
        check(
            sub_surs == [-200.0, 0.0, 300.0, 480.0, 630.0]
            and all(sub_costs[i] < sub_costs[i + 1] for i in range(len(sub_costs) - 1)),
            f"0.5mm 镀层价差与成本严格递增: sur={sub_surs}, costs={sub_costs}",
        )

        print("3. 不同外板厚度自动匹配钢厂涂层分档价")
        pvdf_surs = []
        for ot in (0.4, 0.5, 0.7):
            r = quotation.calculate_matrix(c, {
                "group": "pure_core", "sub_kind": "rockwool",
                "coating_code": "PVDF", "substrate_code": "AZ100",
                "params": {**base_params, "outer_t": ot},
            })
            pvdf_surs.append(r["cells"][0]["paint_surcharge_ton"])
        check(pvdf_surs == [1450.0, 1350.0, 1000.0], f"PVDF 分档吨加价 (0.4/0.5/0.7mm): {pvdf_surs}")

        print("4. /api/quote/overview 返回 coating_presets 与 substrate_presets")
        ov = quotation._handle_get(c, "/api/quote/overview", {})
        check(
            isinstance(ov.get("coating_presets"), list) and len(ov["coating_presets"]) == 6
            and isinstance(ov.get("substrate_presets"), list) and len(ov["substrate_presets"]) == 7,
            f"overview 含 6 档涂层与 7 档镀层预设 (coating={len(ov.get('coating_presets', []))}, substrate={len(ov.get('substrate_presets', []))})",
        )

    print(f"\n汇总：PASS={PASS}, FAIL={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
