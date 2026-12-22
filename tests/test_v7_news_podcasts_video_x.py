# -*- coding: utf-8 -*-
"""外贸工作台 Pro v7.0 · 国外播客、YouTube 热点视频、X 热点与每日自动抓取专项测试。"""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_TMP_DIR = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["CRM_DATA_DIR"] = _TMP_DIR.name
sys.path.insert(0, str(ROOT))

import news_hub  # noqa: E402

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


def test_parsers() -> None:
    print("1. YouTube Atom / Podcast RSS / X 热点解析校验")
    yt_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" xmlns:media="http://search.yahoo.com/mrss/" xmlns="http://www.w3.org/2005/Atom">
  <title>All-In Podcast</title>
  <entry>
    <id>yt:video:_sRSveVyX6M</id>
    <yt:videoId>_sRSveVyX6M</yt:videoId>
    <title>Amazon CEO on AI Cloud Infrastructure</title>
    <link rel="alternate" href="https://www.youtube.com/watch?v=_sRSveVyX6M"/>
    <author><name>All-In Podcast</name></author>
    <published>2026-12-17T19:35:55+00:00</published>
    <media:group>
      <media:thumbnail url="https://i4.ytimg.com/vi/_sRSveVyX6M/hqdefault.jpg" width="480" height="360"/>
      <media:description>Deep dive into global cloud and manufacturing supply chain.</media:description>
      <media:community><media:statistics views="128000"/></media:community>
    </media:group>
  </entry>
</feed>"""
    yt_items = news_hub._parse_feed_xml(yt_xml, "All-In Podcast", "podcast", "global", "en", source_url="https://www.youtube.com/feeds/videos.xml?channel_id=UCESLZhusAkFfsNsApnjF_Cg")
    check(len(yt_items) == 1, "YouTube Atom 正确解析条目")
    y0 = yt_items[0]
    check(
        y0["category"] == "podcast"
        and y0["media_type"] == "video"
        and y0["platform"] == "youtube"
        and y0["media_url"] == "https://www.youtube-nocookie.com/embed/_sRSveVyX6M?rel=0"
        and y0["duration"] == "12.8万播放"
        and y0["full_fetched"] == 1,
        f"YouTube 视频嵌入链接与播放量正确 ({y0['media_url']} · {y0['duration']})",
    )

    pod_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">
  <channel>
    <title>Acquired</title>
    <itunes:image href="https://cdn.example.com/acquired.jpg"/>
    <item>
      <title>NVIDIA: The Dawn of AI Factories</title>
      <link>https://www.acquired.fm/episodes/nvidia</link>
      <pubDate>Thu, 17 Dec 2026 10:00:00 +0000</pubDate>
      <description><![CDATA[<p>How GPU clusters reshaped industrial computing.</p>]]></description>
      <itunes:duration>3120</itunes:duration>
      <enclosure url="https://cdn.example.com/nvidia.mp3" type="audio/mpeg" length="45000000"/>
    </item>
  </channel>
</rss>"""
    pod_items = news_hub._parse_feed_xml(pod_xml, "Acquired", "podcast", "global", "en", source_url="https://feeds.transistor.fm/acquired")
    check(len(pod_items) == 1, "Podcast RSS 正确解析条目")
    p0 = pod_items[0]
    check(
        p0["category"] == "podcast"
        and p0["media_type"] == "podcast"
        and p0["platform"] == "podcast"
        and p0["media_url"] == "https://cdn.example.com/nvidia.mp3"
        and p0["cover_image"] == "https://cdn.example.com/acquired.jpg"
        and p0["duration"] == "52 分钟"
        and p0["full_fetched"] == 1,
        f"Podcast 音频/封面/时长提取正确 ({p0['duration']} · {p0['media_url']})",
    )

    x_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>X Buzz</title>
    <item>
      <title>Elon Musk on X shares new Optimus factory video</title>
      <link>https://news.google.com/rss/articles/test_x</link>
      <pubDate>Thu, 17 Dec 2026 12:00:00 +0000</pubDate>
      <description>Trending post on X sparks wide discussion among hardware engineers.</description>
    </item>
  </channel>
</rss>"""
    x_items = news_hub._parse_feed_xml(
        x_xml,
        "X (Twitter) · 全球AI与科技焦点热议",
        "x_hot",
        "global",
        "en",
        source_url="https://news.google.com/rss/search?q=%22on+X%22",
    )
    check(
        len(x_items) == 1
        and x_items[0]["category"] == "x_hot"
        and x_items[0]["media_type"] == "social"
        and x_items[0]["platform"] == "x",
        "X 热点频道标记 media_type='social', platform='x' 正确",
    )

    check(
        news_hub._normalize_source_url("https://www.youtube.com/channel/UCESLZhusAkFfsNsApnjF_Cg")
        == "https://www.youtube.com/feeds/videos.xml?channel_id=UCESLZhusAkFfsNsApnjF_Cg",
        "YouTube 频道页链接自动转换为官方 Atom RSS",
    )


def test_db_sources_schedule_and_live_refresh() -> None:
    print("2. 36 路源预置、每日定时不重抓校验与真实联网抓取测试")
    db_path = Path(_TMP_DIR.name) / "news_test.db"

    @contextmanager
    def locked_db():
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    with locked_db() as c:
        news_hub.ensure(c)
        c.commit()
        src_cnt = c.execute("SELECT COUNT(*) FROM trade_news_sources").fetchone()[0]
        check(src_cnt == len(news_hub.DEFAULT_SOURCES) and src_cnt >= 36, f"预设全媒体订阅源齐备 ({src_cnt} 路)")
        fd = news_hub.feed(c, {})
        for cat_k in ("podcast", "video", "x_hot"):
            check(fd["counts"].get(cat_k, 0) >= 1, f"新频道 '{cat_k}' 在库中有初始化内容")

        saved = news_hub.save_schedule_config({"enabled": True, "daily_time": "08:00", "auto_fetch_on_start": True}, c)
        check(saved["ok"] and saved["daily_time"] == "08:00", "每日抓取计划可正常保存")
        bad = news_hub.save_schedule_config({"daily_time": "25:99"}, c)
        check(not bad["ok"], "非法每日时间格式被拒绝")

    # 校验：真机并发抓取 + 每日去重控制
    called = {"n": 0}
    real_res = news_hub.refresh_sources(locked_db, force=True)
    check(real_res["ok"] and real_res["sources_total"] >= 36, f"并发刷新执行完成 ({real_res['sources_ok']}/{real_res['sources_total']} 源)")
    print(f"    -> 实时同步结果: {real_res['message']}")

    with locked_db() as c:
        fd_after = news_hub.feed(c, {"limit": 80})
        if real_res["sources_ok"] > 0:
            check(fd_after["counts"].get("podcast", 0) >= 2, f"播客频道已拉取内容 ({fd_after['counts'].get('podcast', 0)} 条)")
            check(fd_after["counts"].get("video", 0) >= 2, f"热点视频频道已拉取内容 ({fd_after['counts'].get('video', 0)} 条)")
            check(fd_after["counts"].get("x_hot", 0) >= 2, f"X 热点频道已拉取内容 ({fd_after['counts'].get('x_hot', 0)} 条)")
            yt_art = next((x for x in fd_after["items"] if x.get("platform") == "youtube" and x.get("media_url")), None)
            check(yt_art is not None, "实时拉取到带 YouTube 嵌入播放地址的视频条目")
            if yt_art:
                art_res = news_hub.get_article(locked_db, {"id": yt_art["id"]})
                check(art_res["ok"] and art_res["article"]["media_url"] == yt_art["media_url"], "get_article 正确返回视频播放地址")

    # 定时触发一次与同日不重复触发测试
    orig_refresh = news_hub.refresh_sources
    try:
        def fake_refresh(_ldb, force=True):
            called["n"] += 1
            return {"ok": True, "added": 5, "sources_ok": 10, "sources_total": 36, "skipped": False}

        news_hub.refresh_sources = fake_refresh
        t_morning = datetime(2026, 12, 18, 7, 30)
        did_early = news_hub.run_daily_if_due(locked_db, now_dt=t_morning, is_startup=False)
        check(not did_early and called["n"] == 0, "未到设定时间 08:00 时定时检查不提前抓取")

        t_due = datetime(2026, 12, 18, 8, 5)
        did_first = news_hub.run_daily_if_due(locked_db, now_dt=t_due, is_startup=False)
        check(did_first and called["n"] == 1, "到达 08:00 后自动触发当日抓取")

        did_second = news_hub.run_daily_if_due(locked_db, now_dt=datetime(2026, 12, 18, 9, 0), is_startup=False)
        check((not did_second) and called["n"] == 1, "同一天内不重复触发每日抓取")
    finally:
        news_hub.refresh_sources = orig_refresh


def main() -> int:
    test_parsers()
    test_db_sources_schedule_and_live_refresh()
    print(f"\n总计：通过 {PASS} 项，失败 {FAIL} 项")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
