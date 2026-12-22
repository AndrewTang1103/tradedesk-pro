# -*- coding: utf-8 -*-
"""Google Drive 业务资料接入专项测试：钢筋桁架楼承板2025、25DWBXT-1版型手册、法务双语外贸合同模板。"""
from __future__ import annotations

import io
import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import core
import contract_doc
import quotation
import quote_seed_data
import rebar_truss_data


class TestGDriveIntegration(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="crm_v7_gd_")
        self._orig_db = core.DB_PATH
        self._orig_data = core.DATA
        self._orig_cfg = core.CONFIG_PATH
        core.DB_PATH = Path(self.tmpdir) / "test_v7_gd.db"
        core.DATA = Path(self.tmpdir)
        core.CONFIG_PATH = Path(self.tmpdir) / "config.json"
        core.init_db()
        self.conn = core.connect()
        quotation.ensure(self.conn)

    def tearDown(self):
        try:
            self.conn.close()
        except Exception:
            pass
        core.DB_PATH = self._orig_db
        core.DATA = self._orig_data
        core.CONFIG_PATH = self._orig_cfg
        import shutil
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_01_rebar_truss_648_models_match_excel_zero_error(self):
        self.assertEqual(len(rebar_truss_data.SYSTEM_ORDER), 6)
        total_models = 0
        for sys_code in rebar_truss_data.SYSTEM_ORDER:
            models = rebar_truss_data.SYSTEMS[sys_code]["models"]
            self.assertEqual(len(models), 108, f"{sys_code} should have 108 models")
            for m in models:
                total_models += 1
                r = quotation.calculate_truss({
                    "system": sys_code,
                    "model": m["code"],
                    "qty_sqm": 1000,
                    "length_m": 6.0,
                    "fx_rate": 7.1,
                    "target_margin": 0.14,
                    "auto_surcharge": False,
                })
                self.assertTrue(r["ok"])
                self.assertLessEqual(
                    abs(r["unit_cost_cny"] - m["excel_price"]),
                    0.01,
                    f"{sys_code} {m['code']} cost {r['unit_cost_cny']} vs excel {m['excel_price']}",
                )
        self.assertEqual(total_models, 648)

    def test_02_truss_surcharge_and_special_calculators(self):
        # TD7-260 (H=260 > 150 -> +3.0) + short L=2.5m (+2.5) = +5.5
        base = quotation.calculate_truss({"system": "576V", "model": "TD7-260", "length_m": 6.0, "auto_surcharge": False})
        sur = quotation.calculate_truss({"system": "576V", "model": "TD7-260", "length_m": 2.5, "auto_surcharge": True})
        self.assertAlmostEqual(sur["surcharge_cny"], 5.5, places=2)
        self.assertAlmostEqual(sur["unit_cost_cny"] - base["unit_cost_cny"], 5.5, places=2)

        # TD4-200 (non-TD7 150<=H<=200 -> +1.0) + L=4.0m (+1.5) = +2.5
        base4 = quotation.calculate_truss({"system": "600V", "model": "TD4-200", "length_m": 6.0, "auto_surcharge": False})
        sur4 = quotation.calculate_truss({"system": "600V", "model": "TD4-200", "length_m": 4.0, "auto_surcharge": True})
        self.assertAlmostEqual(sur4["surcharge_cny"], 2.5, places=2)
        self.assertAlmostEqual(sur4["unit_cost_cny"] - base4["unit_cost_cny"], 2.5, places=2)

        # 腹杆钢筋计算默认参数 -> 1.6742 kg/m2
        web = quotation.calculate_truss_web_and_tn({"mode": "web", "ls": 200, "c_bot": 15, "ht": 80, "dc": 4})
        self.assertAlmostEqual(web["wt_per_m2"], 1.6742, places=2)

        # 直角桁架计算默认参数 -> 2.4766 kg/m
        tn = quotation.calculate_truss_web_and_tn({"mode": "tn", "ht": 90, "d1": 12, "d2": 10, "dc": 4.5, "net_gap": 64})
        self.assertAlmostEqual(tn["truss_wt_m"], 2.4766, places=2)

    def test_03_manual_catalog_and_upright_page_rendering(self):
        cat = quotation._handle_get(self.conn, "/api/quote/manual/catalog", {})
        self.assertTrue(cat["ok"] and cat["available"])
        self.assertEqual(cat["total_pages"], 88)
        self.assertEqual(len(cat["units"]), 11)  # 前序 + 10单元

        # Page 1 is JP2 cover (RGBA -> RGB JPEG)
        p1 = quotation._handle_get(self.conn, "/api/quote/manual/page", {"page": "1"})
        self.assertTrue(p1["__binary__"] and p1["ctype"] == "image/jpeg")
        im1 = Image.open(io.BytesIO(p1["data"]))
        self.assertGreater(im1.width, im1.height)

        # Page 41 (DR600) is stored portrait in PDF; rendered image must be auto-rotated upright landscape!
        p41 = quotation._handle_get(self.conn, "/api/quote/manual/page", {"page": "41"})
        im41 = Image.open(io.BytesIO(p41["data"]))
        self.assertGreater(im41.width, im41.height)

        # Page 23 (维客丽-Pro) is landscape JPEG
        p23 = quotation._handle_get(self.conn, "/api/quote/manual/page", {"page": "23"})
        im23 = Image.open(io.BytesIO(p23["data"]))
        self.assertGreater(im23.width, im23.height)

    def test_04_idempotent_db_upgrade_adds_new_profiles_and_manual_links(self):
        # Simulate pre-integration v7.0 DB without 2025 profiles/manual links
        self.conn.execute("DELETE FROM quote_profiles WHERE code IN ('SS-40-DR600','TD-576V','SW-WKL-PRO')")
        self.conn.execute("DELETE FROM quote_formulas WHERE code IN ('rebar_truss_std','rebar_truss_tdd','right_angle_truss')")
        self.conn.execute("UPDATE quote_profiles SET custom_json='{}' WHERE code='SS-01-DW-19'")
        self.conn.commit()

        quotation.ensure(self.conn)
        res = quotation._handle_get(self.conn, "/api/quote/profiles", {})
        by_code = {p["code"]: p for p in res["items"]}
        self.assertIn("SS-40-DR600", by_code)
        self.assertIn("SW-WKL-PRO", by_code)
        self.assertIn("TD-576V", by_code)
        self.assertEqual(by_code["SS-01-DW-19"]["manual_page"], 38)
        self.assertEqual(by_code["SS-40-DR600"]["manual_page"], 41)

    def test_05_legal_bilingual_sales_contract_docx_from_quotation(self):
        payload = {
            "quotation": {
                "quote_no": "QT-2026-888",
                "title": "Zimbabwe Workshop Truss & DR600",
                "customer_name": "Harare Steel Engineering Ltd.",
                "incoterm": "CIF",
                "port": "Beira / Durban",
                "currency": "USD",
                "fx_rate": 7.1,
                "freight_total": 3800,
                "pallet_fee_total": 1420,
                "install_fee_usd": 12685,
                "items": [
                    {
                        "profile_name": "钢筋桁架楼承板 576V TD1-70",
                        "spec_summary": "8,4.5,6mm · L=6m",
                        "qty_sqm": 2000,
                        "unit_price_fx": 11.72,
                        "subtotal_fx": 23440.0,
                    }
                ],
            },
            "contract": {
                "contract_no": "SC-2026-888",
                "buyer_name": "Harare Steel Engineering Ltd.",
                "buyer_address": "Plot 12 Industrial Park, Harare, Zimbabwe",
                "bank_name": "Bank of China Beijing",
                "swift_code": "BKCHCNBJ110",
                "account_no": "320756018888",
                "advance_pct": 0.30,
                "balance_pct": 0.70,
                "lead_days": 25,
            },
        }
        r = quotation._handle_post(self.conn, "/api/quote/export/contract.docx", payload, user={"username": "admin"})
        self.assertTrue(r["__binary__"])
        with zipfile.ZipFile(io.BytesIO(r["data"])) as z:
            xml = z.read("word/document.xml").decode("utf-8")
            root = ET.fromstring(xml)
        for token in (
            "SC-2026-888",
            "Harare Steel Engineering Ltd.",
            "Beijing Duowei EISPT International Project Technology Co., Ltd",
            "sales@duowei.net.cn",
            "Singapore International Arbitration Center",
            "ARTICLE ONE",
            "ARTICLE NINTEEN",
            "Bank of China Beijing",
            "BKCHCNBJ110",
            "钢筋桁架楼承板 576V TD1-70",
        ):
            self.assertIn(token, xml)
        tbls = root.findall(".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}tbl")
        self.assertEqual(len(tbls), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
