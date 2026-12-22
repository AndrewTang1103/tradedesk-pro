# -*- coding: utf-8 -*-
"""v7.1 全媒体 RSS 聚合与站内全文阅读器专项测试。"""
from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import core
import news_hub


class TestNewsReader(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="v71_news_")
        self._orig_db = core.DB_PATH
        self._orig_data = core.DATA
        self._orig_cfg = core.CONFIG_PATH
        core.DB_PATH = Path(self.tmpdir) / "news.db"
        core.DATA = Path(self.tmpdir)
        core.CONFIG_PATH = Path(self.tmpdir) / "config.json"
        core.init_db()
        self.conn = core.connect()
        news_hub.ensure(self.conn)
        self.conn.commit()

    def tearDown(self):
        try:
            self.conn.close()
        except Exception:
            pass
        core.DB_PATH = self._orig_db
        core.DATA = self._orig_data
        core.CONFIG_PATH = self._orig_cfg
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    @contextmanager
    def _locked(self):
        c = core.connect()
        try:
            yield c
            c.commit()
        finally:
            c.close()

    def test_01_six_channels_twenty_sources_and_legacy_migration(self):
        res = news_hub.feed(self.conn, {})
        self.assertTrue(res["ok"])
        self.assertEqual(set(res["categories"].keys()), {"politics", "trade", "finance", "tech", "sales", "management"})
        self.assertGreaterEqual(len(res["items"]), 12)
        src = news_hub._handle_get(self.conn, "/api/news/sources", {})
        self.assertGreaterEqual(len(src["items"]), 20)
        # Legacy macro alias resolves cleanly
        r_mac = news_hub.feed(self.conn, {"category": "macro"})
        self.assertTrue(r_mac["ok"] and all(it["category"] == "trade" for it in r_mac["items"]))

    def test_02_sanitize_html_strips_xss_and_resolves_images(self):
        dirty = (
            '<div><h1>标题</h1><script>alert(1)</script>'
            '<p onclick="evil()">第一段<strong>加粗</strong>文字。</p>'
            '<img src="/img/hero.jpg" data-src="/img/lazy.jpg">'
            '<img src="https://x.com/pixel_1x1.gif" width="1" height="1">'
            '<iframe src="https://evil.test"></iframe></div>'
        )
        safe_html, plain, img = news_hub._sanitize_article_html(dirty, base_url="https://news.example.com/post/1")
        self.assertNotIn("<script", safe_html.lower())
        self.assertNotIn("onclick", safe_html.lower())
        self.assertNotIn("<iframe", safe_html.lower())
        self.assertIn("https://news.example.com/img/hero.jpg", safe_html)
        self.assertEqual(img, "https://news.example.com/img/hero.jpg")
        self.assertNotIn("pixel_1x1", safe_html)
        self.assertIn("第一段加粗文字", plain)

    def test_03_extract_article_from_utf8_and_gbk_html(self):
        utf8_html = (
            '<html><head><meta property="og:image" content="/cover.jpg"><meta name="author" content="Alice"></head>'
            '<body><nav>导航菜单 首页 登录 注册</nav>'
            '<article class="post-body">'
            '<h2>深度解析全球供应链走势</h2>'
            '<p>近年来全球制造业格局经历深刻重塑，出口企业对数字化报价与集装箱配载效率的要求越来越高，跨区域产能协作成为新趋势。</p>'
            '<p>从原料彩涂卷采购锁价、多工厂产线协同到目的港清关单证一致性，每一个环节的细微优化都能带来实实在在的利润提升。</p>'
            '</article><div class="sidebar-comments"><p>路人评论不应该被抓进去</p></div></body></html>'
        ).encode("utf-8")
        out = news_hub._extract_article_from_html(utf8_html, "text/html; charset=utf-8", "https://media.example.com/a/1")
        self.assertEqual(out["cover_image"], "https://media.example.com/cover.jpg")
        self.assertEqual(out["author"], "Alice")
        self.assertIn("深度解析全球供应链走势", out["content_html"])
        self.assertNotIn("路人评论", out["content_html"])
        self.assertNotIn("导航菜单", out["content_html"])

        gbk_html = (
            '<html><head><meta charset="gb2312"></head><body>'
            '<div class="left_zw"><p>这是来自中文传统门户网站的编码测试段落，涵盖时政要闻与宏观经济数据深度报道。</p>'
            '<p>在编码自动识别器正常工作时，所有汉字都能被准确还原并排版呈现给业务员站内阅读。</p></div></body></html>'
        ).encode("gb18030")
        out2 = news_hub._extract_article_from_html(gbk_html, "text/html", "https://cn.example.com/1.shtml")
        self.assertIn("所有汉字都能被准确还原", out2["plain_text"])

    def test_04_get_article_with_prev_next_and_clean_xml(self):
        items = news_hub.feed(self.conn, {})["items"]
        first_id = items[0]["id"]
        second_id = items[1]["id"]
        r = news_hub.get_article(self._locked, {"id": str(second_id)})
        self.assertTrue(r["ok"])
        art = r["article"]
        self.assertEqual(art["prev_id"], first_id)
        self.assertGreaterEqual(art["read_minutes"], 1)
        self.assertIn("<p>", art["content_html"])

        bad_xml = b"\xef\xbb\xbf  <?xml version='1.0'?><rss><channel><item><title>A & B \x07Test</title></item></channel></rss>"
        cleaned = news_hub._clean_xml_bytes(bad_xml)
        import xml.etree.ElementTree as ET
        root = ET.fromstring(cleaned)
        self.assertEqual(root.findtext(".//title"), "A & B Test")

    def test_05_live_rss_refresh_smoke(self):
        # 实测 1 个高速稳定源（爱范儿或中新网）验证真实抓取+正文写入闭环
        self.conn.execute("UPDATE trade_news_sources SET enabled=0")
        self.conn.execute("UPDATE trade_news_sources SET enabled=1 WHERE url IN ('https://www.ifanr.com/feed','https://www.chinanews.com.cn/rss/importnews.xml')")
        self.conn.commit()
        res = news_hub.refresh_sources(self._locked, force=True)
        self.assertTrue(res["ok"])
        if res["sources_ok"] > 0:
            self.assertGreater(res["added"], 0)
            live_rows = self.conn.execute("SELECT id, full_fetched, content_html FROM trade_news WHERE is_live=1").fetchall()
            self.assertGreater(len(live_rows), 0)

    def test_06_netfix_vpn_sanitize_and_per_host(self):
        import netfix
        self.assertEqual(netfix._sanitize_proxy_url("https://127.0.0.1:7890"), "http://127.0.0.1:7890")
        self.assertEqual(netfix._sanitize_proxy_url("127.0.0.1:7897"), "http://127.0.0.1:7897")
        self.assertEqual(netfix._sanitize_proxy_url("socks5://127.0.0.1:1080"), "")
        netfix._host_modes["api.example.com"] = "direct"
        order = netfix._order("api.example.com")
        self.assertEqual(order[0], "direct")
        self.assertIn("local_vpn", order)

    def test_07_ai_assist_summary_and_cache(self):
        items = news_hub.feed(self.conn, {})["items"]
        nid = items[0]["id"]
        res1 = news_hub.ai_assist(self._locked, {"id": nid, "force": True})
        self.assertTrue(res1["ok"])
        self.assertGreaterEqual(len(res1["bullets"]), 1)
        self.assertLessEqual(len(res1["bullets"]), 3)
        res2 = news_hub.ai_assist(self._locked, {"id": nid})
        self.assertTrue(res2["ok"])
        self.assertEqual(res2["engine"], "cache")
        art = news_hub.get_article(self._locked, {"id": str(nid)})["article"]
        self.assertEqual(art["ai_summary_list"], res1["bullets"])

    def test_08_profile_diagram_and_image_roundtrip(self):
        import base64
        import quotation
        quotation.ensure(self.conn)
        row = self.conn.execute("SELECT id, code FROM quote_profiles LIMIT 1").fetchone()
        r1 = quotation._handle_post(self.conn, "/api/quote/profile/diagram", {
            "id": row["id"],
            "code": row["code"],
            "diagram": {"shape": "trapezoid", "wave_count": 5, "wave_height_mm": 38, "theme": "emerald", "note": "测试标注"},
            "effective_width_mm": 910,
        })
        self.assertTrue(r1["ok"])
        self.assertEqual(r1["profile"]["diagram"]["wave_count"], 5)
        self.assertEqual(r1["profile"]["effective_width_mm"], 910.0)

        png_1x1 = base64.b64encode(b"\x89PNG\r\n\x1a\nfake").decode("ascii")
        r2 = quotation._handle_post(self.conn, "/api/quote/profile/image", {
            "id": row["id"],
            "code": row["code"],
            "data_base64": "data:image/png;base64," + png_1x1,
        })
        self.assertTrue(r2["ok"])
        fname = r2["profile"]["custom_image"]
        self.assertTrue(fname.endswith(".png"))

        r3 = quotation._handle_get(self.conn, "/api/quote/profile/image", {"file": fname})
        self.assertTrue(r3.get("__binary__"))
        self.assertEqual(r3["ctype"], "image/png")

        r4 = quotation._handle_post(self.conn, "/api/quote/profile/image", {"id": row["id"], "clear": True})
        self.assertTrue(r4["ok"])
        self.assertEqual(r4["profile"]["custom_image"], "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
