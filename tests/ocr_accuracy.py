# -*- coding: utf-8 -*-
"""量化 OCR 精度：同一张图，开/关图像预处理各跑一次，对比关键信息命中率。

只统计「业务上必须读对的东西」：日期、金额、流水号、中文字段名。
运行：python tests/ocr_accuracy.py
"""
import os
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

import core  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="crm_ocr_acc_"))
core.DB_PATH = TMP / "t.db"
core.DATA = TMP
core.CONFIG_PATH = TMP / "c.json"

import payment_ai as pa  # noqa: E402

pa.IMPORT_ROOT = TMP / "pi"
pa.IMPORT_ROOT.mkdir(parents=True, exist_ok=True)
pa.LOG_DIR = TMP / "logs"

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

FONT = "C:/Windows/Fonts/msyh.ttc"

CASES = [
    {
        "name": "银行水单（中小字号）",
        "lines": ["银行入账回单 / BANK CREDIT ADVICE",
                  "2026-10-27  收到货款  USD 215,483.69  流水号 FT26300051385049",
                  "2026-11-02  收到尾款  USD 11,341.25  流水号 FT26315000112233"],
        "size": (1100, 330), "font": 26,
        "must": ["2026-10-27", "215,483.69", "FT26300051385049",
                 "2026-11-02", "11,341.25", "FT26315000112233", "收到货款", "收到尾款"],
    },
    {
        "name": "合同首页（英文条款）",
        "lines": ["CONTRACT / 合同", "Contract No: OGC-2026-002",
                  "Total Contract Value: USD 2,180,272.00",
                  "Advance 40% / B-L 55% / Retention 5%",
                  "Signed 2026-09-15"],
        "size": (1000, 380), "font": 24,
        "must": ["2,180,272.00", "Contract Value", "OGC-2026-002", "2026-09-15"],
    },
    {
        "name": "对账单（小字号密集）",
        "lines": ["对账单 STATEMENT",
                  "2026-10-27  ADVANCE PAYMENT  828,309.13  REF TT20261027A",
                  "2026-10-27  B/L PAYMENT      215,483.69  REF FT26300051385049",
                  "2026-11-02  RETENTION         11,341.25  REF TT20261102B"],
        "size": (1000, 300), "font": 22,
        "must": ["828,309.13", "215,483.69", "11,341.25",
                 "TT20261027A", "FT26300051385049", "TT20261102B"],
    },
]


def make_img(case, path):
    img = Image.new("RGB", case["size"], "white")
    d = ImageDraw.Draw(img)
    f = ImageFont.truetype(FONT, case["font"])
    y = 26
    for ln in case["lines"]:
        d.text((28, y), ln, fill="black", font=f)
        y += int(case["font"] * 2.5)
    img.save(path)


def run(case, prep):
    p = TMP / (case["name"].replace("（", "_").replace("）", "") + ".png")
    make_img(case, p)
    saved = pa.Image
    if not prep:
        pa.Image = None          # 关掉预处理（_ocr_prepare 直接返回原图）
    try:
        r = pa._read_image(p)
    finally:
        pa.Image = saved
    text = (r.get("text") or "").replace(" ", "")
    hit = [m for m in case["must"] if m.replace(" ", "") in text]
    return len(hit), len(case["must"]), hit, r


def main():
    print("OCR 引擎:", pa.ocr_providers())
    total_on = total_all = 0
    for c in CASES:
        n_off, all_n, hit_off, r_off = run(c, False)
        n_on, _, hit_on, r_on = run(c, True)
        total_on += n_on
        total_all += all_n
        print("\n== %s（%d 项关键信息）" % (c["name"], all_n))
        print("  关预处理: %d/%d  缺: %s" % (n_off, all_n,
              [m for m in c["must"] if m not in hit_off]))
        print("  开预处理: %d/%d  缺: %s" % (n_on, all_n,
              [m for m in c["must"] if m not in hit_on]))
        print("  引擎:", r_on.get("method"), "| 文本样例:",
              (r_on.get("text") or "")[:80].replace("\n", " / "))
    print("\n" + "=" * 52)
    print("预处理后总命中 %d / %d = %.0f%%" % (total_on, total_all,
          100.0 * total_on / max(1, total_all)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
