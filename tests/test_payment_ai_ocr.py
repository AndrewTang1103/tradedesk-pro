# -*- coding: utf-8 -*-
"""v4.5 新增能力的定向测试：图片 OCR 的结构重建、合同总金额提取、按行兜底。

只测纯函数与本地解析，不依赖网络与 OCR 引擎本身是否安装；
引擎可用性由 status() 报告，这里验证「不可用时的提示」与「可用时的管线」。
运行：python tests/test_payment_ai_ocr.py
"""
import sys
import tempfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import core  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="crm_ocr_test_"))
core.DB_PATH = TMP / "test.db"
core.DATA = TMP / "data"
core.CONFIG_PATH = TMP / "config.json"

import payment_ai  # noqa: E402

payment_ai.IMPORT_ROOT = core.DATA / "payment_imports"
payment_ai.IMPORT_ROOT.mkdir(parents=True, exist_ok=True)
payment_ai.LOG_DIR = core.DATA / "logs"

PASS, FAIL = [], []


def check(name, ok, extra=None):
    (PASS if ok else FAIL).append(name)
    print(("  [OK]   " if ok else "  [FAIL] ") + name + ("" if ok else "  -> " + repr(extra)))


# ---------------------------------------------------------------- 1. 结构重建
print("\n[1] 文字块 → 行（同一水平带聚成一行）")
boxes = [
    [40, 100, 120, 118, "2026-10-27"],
    [300, 101, 420, 119, "215,483.69"],
    [520, 99, 700, 117, "FT26300051385049"],
    [40, 130, 120, 148, "2026-11-02"],
    [300, 131, 420, 149, "11,341.25"],
    [520, 129, 700, 147, "FT26315000112233"],
    [40, 160, 300, 178, "合计"],
    [300, 161, 420, 179, "226,824.94"],
]
lines = payment_ai._boxes_to_rows(boxes)
check("聚成 3 行", len(lines) == 3, lines)
check("第一行含日期+金额+流水号", "2026-10-27" in lines[0] and "215,483.69" in lines[0]
      and "FT26300051385049" in lines[0], lines[0])
check("列之间用双空格分隔", "  " in lines[0], repr(lines[0]))
rows = [payment_ai._split_line(x) for x in lines]
check("前两行切回 3 列", all(len(r) == 3 for r in rows[:2]), rows)
check("合计行按实际间隙切分（不硬凑列数）", len(rows[2]) == 1, rows[2])

print("\n[2] 倾斜/轻微错位仍能归行")
wobble = [[40, 100, 120, 120, "A"], [300, 108, 400, 128, "B"]]   # 中心差 8，行高 20
check("同一行（容差内）", len(payment_ai._boxes_to_rows(wobble)) == 1)
far = [[40, 100, 120, 120, "A"], [300, 160, 400, 180, "B"]]
check("不同行被分开", len(payment_ai._boxes_to_rows(far)) == 2)

# ------------------------------------------------------------ 3. 合同金额提取
print("\n[3] 合同总金额提取")
cases = [
    ("中文标准", "合同总金额：USD 2,180,272.00\n付款方式：T/T", 2180272.00, "USD", "original_value"),
    ("英文标准", "Total Contract Value: USD 2,180,272.00\nPayment: T/T", 2180272.00, "USD", "original_value"),
    ("中文千分位", "合同总额 人民币 15,600,000.00 元", 15600000.00, "CNY", "original_value"),
    ("补充协议", "补充协议金额：USD 75,000.00", 75000.00, "USD", "supplemental_value"),
    ("带大写干扰", "合同总金额：USD 2,180,272.00（SAY US DOLLARS TWO MILLION ONLY）",
     2180272.00, "USD", "original_value"),
]
for name, text, want_v, want_c, want_f in cases:
    got = payment_ai.guess_contract_value(text)
    b = got.get("best") or {}
    check("%s → %s %s" % (name, want_c, "{:,.2f}".format(want_v)),
          got["found"] and abs(b.get("value", 0) - want_v) < 0.01
          and (b.get("currency") or "") == want_c and b.get("field") == want_f,
          b)

print("\n[4] 不该被误认成合同总金额")
neg = [
    ("余额行", "期末余额 USD 1,061,479.18", 1061479.18),
    ("已收行", "已收金额 USD 1,118,792.82", 1118792.82),
    ("单价行", "单价 USD 12.50/箱", 12.5),
]
for name, text, val in neg:
    got = payment_ai.guess_contract_value(text)
    hit = got.get("best") or {}
    check("%s 不误判" % name, not (got["found"] and abs(hit.get("value", 0) - val) < 0.01),
          hit)

print("\n[5] 币种优先级（合同是 USD，候选是 CNY 时压低置信度）")
a = payment_ai.guess_contract_value("合同总金额：CNY 15,600,000", "USD")["best"]
b = payment_ai.guess_contract_value("合同总金额：USD 2,180,272", "USD")["best"]
check("本币候选置信度更高", a["confidence"] < b["confidence"], (a["confidence"], b["confidence"]))

print("\n[6] 多候选按置信度排序")
multi = ("合同总金额：USD 2,180,272.00\n"
         "订单金额：USD 1,900,000.00\n"
         "Total: USD 999,999.00")
m = payment_ai.guess_contract_value(multi)
check("给出最多 3 个候选", 1 <= len(m["candidates"]) <= 3, len(m["candidates"]))
check("首选是「合同总金额」那条", abs(m["best"]["value"] - 2180272) < 0.01, m["best"])
check("全部候选都带原文证据", all(c.get("evidence") for c in m["candidates"]),
      [c.get("evidence") for c in m["candidates"]])

# ---------------------------------------------------- 7. 列丢失时按行兜底提取
print("\n[7] 按行兜底提取（OCR 无表格列时的退路）")
prose = """招商银行交易明细
2026-10-27  收到 OBEIKAN 货款 USD 215,483.69  流水号 FT26300051385049
2026-11-02  收到尾款 USD 11,341.25  流水号 FT26315000112233
期末余额 USD 1,061,479.18
合计 USD 226,824.94
2026-11-10  已付运费 USD 3,200.00
"""
lr = payment_ai._records_from_lines(prose, [])
rows, skipped = lr["rows"], lr["skipped"]
check("只提取 2 条收款", len(rows) == 2, [(r["date"], r["amount"]) for r in rows])
check("金额正确", sorted(round(r["amount"], 2) for r in rows) == [11341.25, 215483.69],
      [r["amount"] for r in rows])
check("日期正确", sorted(r["date"] for r in rows) == ["2026-10-27", "2026-11-02"],
      [r["date"] for r in rows])
check("流水号已抓出", any(r["bank_ref"] == "FT26300051385049" for r in rows),
      [r["bank_ref"] for r in rows])
check("余额/合计/付款行被排除", all(abs(r["amount"] - 1061479.18) > 1 for r in rows))
check("支出行进了跳过清单并说明原因",
      any("支出" in (x or "") for x in [k["reason"] for k in skipped]),
      [k["reason"] for k in skipped])
check("一律标低置信度并附核对提示",
      all(r["confidence"] <= 0.7 and any("核对" in i for i in r["issues"]) for r in rows),
      [(r["confidence"], r["issues"]) for r in rows])
check("币种识别为 USD", all(r["currency"] == "USD" for r in rows),
      [r["currency"] for r in rows])

print("\n[8] 与已有收款去重（按行兜底路径）")
existing = [{"date": "2026-10-27", "amount": 215483.69, "bank_ref": "FT26300051385049"}]
rows2 = payment_ai._records_from_lines(prose, existing)["rows"]
dup = [r for r in rows2 if r["duplicate"]]
check("已存在的那条被标记重复且默认不勾选",
      len(dup) == 1 and dup[0]["selected"] is False, [(r["duplicate"], r["selected"]) for r in rows2])

# ---------------------------------------------------------- 9. 无引擎时的提示
print("\n[9] 图片但没有 OCR 引擎时的失败提示")
orig = payment_ai.ocr_providers
payment_ai.ocr_providers = lambda: []
r = payment_ai._read_image(TMP / "not-exist.png")
check("返回 need_ocr", r.get("code") == "need_ocr", r.get("code"))
check("提示里给出 pip 安装命令", "rapidocr" in (r.get("hint") or ""), r.get("hint"))
check("提示里给出替代路径", "txt" in (r.get("hint") or ""), r.get("hint"))
payment_ai.ocr_providers = orig

print("\n[10] status 暴露 OCR 能力")
core.init_db()
st = payment_ai.status()
check("status 含 ocr 段", isinstance(st.get("ocr"), dict), st.get("ocr"))
check("图片格式已列入 formats", any(f["ext"] == "png" for f in st["formats"]),
      [f["ext"] for f in st["formats"]])
check("ocr 段含 providers/label",
      "providers" in st["ocr"] and isinstance(st["ocr"].get("providers"), list), st["ocr"])


# ------------------------------------------------ 11. OCR 文字修复（真机经验）
print("\n[11] OCR 文字修复")
rep = payment_ai._repair_ocr_numbers
check("汉字之间的空格被合并", rep("收 到 货 款") == "收到货款", rep("收 到 货 款"))
check("数字与逗号之间的空格被合并",
      rep("2 , 180 , 272 . 00") == "2,180,272.00", rep("2 , 180 , 272 . 00"))
check("非标准分隔符（阿拉伯字母）还原为逗号",
      "2,180,272" in rep("2 \u062d 180 \u062d 272"), rep("2 \u062d 180 \u062d 272"))
check("全角数字转半角", rep("２，１８０") == "2,180", rep("２，１８０"))
check("日期不被破坏", rep("Signed 2026-09-15") == "Signed 2026-09-15", rep("Signed 2026-09-15"))

print("\n[12] 被切开的数字按位数还原")
split_cases = [
    ([[40, 100, 60, 118, "21"], [62, 100, 120, 118, "5,483"], [122, 100, 150, 118, "69"]],
     "215,483.69"),
    ([[40, 100, 50, 118, "2"], [52, 100, 80, 118, "180"], [82, 100, 110, 118, "272"],
      [112, 100, 130, 118, "00"]], "2,180,272.00"),
    ([[40, 100, 90, 118, "2026.1"], [92, 100, 130, 118, "0.27"]], "2026.10.27"),
]
for boxes, want in split_cases:
    got = payment_ai._boxes_to_rows(boxes)[0]
    check("还原 %s" % want, got == want, got)

print("\n[13] OCR 严格模式：不把合同条款当收款")
loose = "2026-10-27 收到 OBEIKAN 货款 USD 215,483.69 流水号 FT26300051385049"
check("带收款语义的行照常提取",
      len(payment_ai._records_from_lines(loose, [], strict=True)["rows"]) == 1)
contract = "Signed 2026-09-15 合同总金额 2,180,272.00"
r13 = payment_ai._records_from_lines(contract, [], strict=True)
check("合同条款行被跳过并说明原因", not r13["rows"] and r13["skipped"], r13)
check("严格模式不影响非 OCR 文本（宽松）",
      len(payment_ai._records_from_lines(contract, [], strict=False)["rows"]) == 1)

print("\n[14] OCR 结果压低置信度")
g_ocr = payment_ai.guess_contract_value("Total Contract Value: USD 2,180,272.00", "", ocr=True)
g_txt = payment_ai.guess_contract_value("Total Contract Value: USD 2,180,272.00", "")
check("OCR 置信度被压到 ≤0.72", g_ocr["best"]["confidence"] <= 0.72,
      g_ocr["best"]["confidence"])
check("OCR 结果带核对提示",
      any("OCR" in i for i in g_ocr["best"].get("issues", [])), g_ocr["best"].get("issues"))
check("非 OCR 置信度更高", g_txt["best"]["confidence"] > g_ocr["best"]["confidence"],
      (g_txt["best"]["confidence"], g_ocr["best"]["confidence"]))
check("from_ocr 标记正确", g_ocr.get("from_ocr") is True and g_txt.get("from_ocr") is False)

print("\n" + "=" * 56)
print("通过 %d 项，失败 %d 项" % (len(PASS), len(FAIL)))
if FAIL:
    print("失败项：" + "、".join(FAIL))
print("临时目录：" + str(TMP))
sys.exit(1 if FAIL else 0)
