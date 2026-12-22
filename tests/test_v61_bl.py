# -*- coding: utf-8 -*-
"""v6.1 提单：校验纠错、上传查重、同提单号多份文件、到港后仍留在地图、按客户汇总的提单档案。"""
import base64, contextlib, sys, tempfile, threading
from datetime import date, timedelta
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp(prefix="v61_"))
import core  # noqa: E402
core.DB_PATH, core.DATA, core.CONFIG_PATH = TMP / "t.db", TMP, TMP / "c.json"
core.BASE = TMP
core.init_db()
import demo_data, tracking  # noqa: E402

ok = fail = 0


def check(name, cond, detail=""):
    global ok, fail
    ok, fail = (ok + 1, fail) if cond else (ok, fail + 1)
    print("  ✓" if cond else "  ✗", name, "" if cond else detail)


LOCK = threading.RLock()


@contextlib.contextmanager
def locked_db():
    with LOCK:
        c = core.connect()
        try:
            yield c
        finally:
            c.close()


def b64(s):
    return base64.b64encode(s.encode()).decode()


FIX = ROOT / "tests" / "fixtures"
print("柜号校验位")
check("真柜号通过 ISO 6346 校验", all(tracking.iso6346_ok(x) for x in ("CSQU3054383", "TCNU2846210", "ECMU4962550")))
check("错一位不通过", not tracking.iso6346_ok("CSQU3054384"))
check("OCR 把 1 认成 I、0 认成 O：纠正后通过", tracking.fix_container("TCNU", "28462I", "O") == ("TCNU2846210", True))
check("箱主代码里的 0 认成字母 O", tracking.fix_container("TCNU", "284621", "0")[0] == "TCNU2846210")

print("逐项检查")
d0 = (date.today() - timedelta(days=8)).strftime("%d %b %Y")
base = ("BILL OF LADING\nB/L No.: COSU6312345670\nVessel / Voyage: COSCO SHIPPING ARIES 041W\nPort of Loading: NINGBO, CHINA\n"
        "Port of Discharge: DAMMAM, SAUDI ARABIA\nShipped on Board: %s\nCSQU3054383 SEAL 1\nCSQU 305438 4 SEAL 2\nTCNU28462IO\n" % d0)
f = tracking.recognize(base, "COSU6312345670.pdf", use_ai=False)
check("能纠正的柜号纠正（TCNU28462IO → TCNU2846210）", "TCNU2846210" in f["containers"], f["containers"])
check("校验位对不上的柜号标出来让你核对", f["containers_doubt"] == ["CSQU3054384"] and any(x["field"] == "containers" for x in f["checks"]), f)
check("认得准的字段没有多余提示", not any(x["field"] in ("vessel", "pol", "pod", "onboard_date", "bl_no") for x in f["checks"]), f["checks"])
g = tracking.verify({"bl_no": "COSU63I2345O7O", "vessel": "TO ORDER", "voyage": "ABC", "pol": "SAJED", "pod": "CNTAO",
                     "onboard_date": "2031-01-01", "containers": []}, "", "")
check("提单号数字段里的 O/I 改回数字", g["bl_no"] == "COSU6312345070", g["bl_no"])
check("船名是 TO ORDER 这类字样：清空并提示", g["vessel"] == "" and any(x["field"] == "vessel" for x in g["checks"]))
check("航次没有数字：清空", g["voyage"] == "")
check("起运港不在中国、目的港在中国：对调", (g["pol"], g["pod"]) == ("CNTAO", "SAJED"))
check("日期离谱：提示核对", any(x["field"] == "onboard_date" for x in g["checks"]))
h = tracking.verify({"bl_no": "", "containers": []}, "", "BL_MEDU1234567.pdf")
check("单据上没认出提单号：用文件名里的，并说明", h["bl_no"] == "MEDU1234567" and any("文件名" in x["text"] for x in h["checks"]))
cma = tracking.recognize((FIX / "bl_cma_layout.txt").read_text(encoding="utf-8"), "x.pdf", use_ai=False)
check("真提单（达飞）：5 个柜号全部通过校验", len(cma["containers"]) == 5 and not cma["containers_doubt"], cma["containers"])
ts = tracking.recognize((FIX / "bl_tslines_ocr.txt").read_text(encoding="utf-8"), "x.pdf", use_ai=False)
check("扫描件（德翔）：日期在标签上方也能找到签发日期", ts["onboard_date"] == "2026-09-28" and ts["conf"].get("onboard_date") == "issue", ts["conf"])
check("扫描件：柜号全部通过校验", len(ts["containers"]) == 5 and not ts["containers_doubt"], ts["containers"])
check("草本 / 正本 / 电放 区分", tracking.doc_kind("", "BL DRAFT.pdf") == "draft" and tracking.doc_kind("TELEX RELEASE", "x") == "telex"
      and tracking.doc_kind("ORIGINAL", "x") == "original")

check("短航次（7W）也能和船名分开", tracking._split_vessel("ZIM ROTTERDAM 7W") == ("ZIM ROTTERDAM", "7W"))

print("AI 交叉核对（拿不准时）")
import payment_ai  # noqa: E402
payment_ai.ai_enabled = lambda: True
payment_ai.ai_json = lambda prompt, text: {"bl_no": "COSU6312345670", "vessel": "COSCO SHIPPING ARIES", "voyage": "041W",
                                           "port_of_loading": "NINGBO", "port_of_discharge": "JEDDAH", "onboard_date": "2026-10-15"}
weak = "BILL OF LADING\nB/L No.: COSU6312345670\nOcean Vessel: COSCO SHIPPING ARIES 041W\nShipped on Board: 15 Oct 2026\nfrom NINGBO to JEDDAH"
r = tracking.recognize(weak, "x.pdf", use_ai=True)
check("目的港是从全文猜的 → 让 AI 再认一遍", r.get("ai") and r["pod"] == "SAJED", r)
check("规则有把握的字段不被 AI 改掉", r["bl_no"] == "COSU6312345670" and r["vessel"] == "COSCO SHIPPING ARIES")
payment_ai.ai_json = lambda prompt, text: {"vessel": "COSCO ARIES", "port_of_discharge": "DAMMAM"}
r2 = tracking.recognize(weak, "x.pdf", use_ai=True)
check("AI 和规则不一致：给出备选让你挑", "pod" in r2.get("alts", {}) or "vessel" in r2.get("alts", {}), r2.get("alts"))
check("不一致的写进待核对", any("AI" in x["text"] for x in r2["checks"]), r2["checks"])
payment_ai.ai_enabled = lambda: False

print("上传查重")
c = core.connect()
demo_data.load(c)
c.commit()
cid = c.execute("SELECT id FROM customers LIMIT 1").fetchone()[0]
cid2 = c.execute("SELECT id FROM customers WHERE id<>? LIMIT 1", (cid,)).fetchone()[0]
c.close()
u1 = tracking.from_upload(locked_db, {"file_name": "COSU6312345670 DRAFT.txt", "data_base64": b64(base), "customer_id": cid, "use_ai": False})
check("第一次上传：建跟踪，记作草本", u1["ok"] and u1.get("created") and u1["kind"] == "draft", u1)
u2 = tracking.from_upload(locked_db, {"file_name": "改了名字.txt", "data_base64": b64(base), "use_ai": False})
check("同一份文件换个名字再传：拦下", not u2["ok"] and u2["duplicate"] == "file" and u2["track_id"] == u1["id"], u2)
check("拦下时说清楚是哪天传过、原文件名", "COSU6312345670 DRAFT.txt" in u2["message"] and u2["first_at"])
with locked_db() as c:
    n = c.execute("SELECT COUNT(*) FROM ship_tracks WHERE deleted=0 AND bl_no='COSU6312345670'").fetchone()[0]
    dups = c.execute("SELECT COUNT(*) FROM ship_uploads WHERE status='dup_file'").fetchone()[0]
check("没有多出一条跟踪，拦下的也有记录", n == 1 and dups == 1)
final = base.replace("COSCO SHIPPING ARIES 041W", "COSCO SHIPPING ARIES 042W") + "ORIGINAL\n"
u3 = tracking.from_upload(locked_db, {"file_name": "COSU6312345670 正本.txt", "data_base64": b64(final), "use_ai": False})
check("同提单号的另一份文件（正本）：并进原来那票，不新建", u3["ok"] and u3["id"] == u1["id"] and u3["duplicate"] == "bl" and u3["kind"] == "original", u3)
check("并进时列出和已存的不一样的地方", any(x["field"] == "voyage" and x["old"] == "041W" and x["new"] == "042W" for x in u3["diffs"]), u3.get("diffs"))
with locked_db() as c:
    check("没选客户时沿用原来那票的客户", c.execute("SELECT customer_id FROM ship_tracks WHERE id=?", (u1["id"],)).fetchone()[0] == cid)
u4 = tracking.from_upload(locked_db, {"file_name": "x.txt", "data_base64": b64(base), "use_ai": False, "force": True})
check("确实要再传一次（force）：放行", u4["ok"] and u4["id"] == u1["id"])
with locked_db() as c:
    tracking.delete(c, {"id": u1["id"]})
u5 = tracking.from_upload(locked_db, {"file_name": "again.txt", "data_base64": b64(base), "use_ai": False})
check("那票删掉以后，同一份文件可以重新上传", u5["ok"] and u5["id"] != u1["id"], u5)

print("一直留在地图上 + 提单档案")
other = base.replace("COSU6312345670", "OOLU2700000001").replace("DAMMAM, SAUDI ARABIA", "JEDDAH, SAUDI ARABIA")
u6 = tracking.from_upload(locked_db, {"file_name": "OOLU.txt", "data_base64": b64(other), "customer_id": cid2, "use_ai": False})
with locked_db() as c:
    old = (date.today() - timedelta(days=90)).isoformat()
    c.execute("UPDATE ship_tracks SET status='arrived', arrived_at=? WHERE id=?", (old, u6["id"]))
    c.commit()
    ships = tracking.earth_ships(c)
    check("90 天前到港的也还在地图上", any(s["id"] == u6["id"] and s["status"] == "arrived" for s in ships))
    check("到港的画完整航线", next(s for s in ships if s["id"] == u6["id"])["done"])
    check("在途的有航线和船位", next(s for s in ships if s["id"] == u5["id"])["pos"])
    a = tracking.archive(c)
    names = [g["customer"] for g in a["groups"]]
    check("档案按客户分组", len(a["groups"]) >= 2 and a["total"] >= 2, names)
    g1 = next(g for g in a["groups"] if any(i["id"] == u6["id"] for i in g["items"]))
    check("分组里统计在途 / 到港 / 柜数", g1["arrived"] == 1 and g1["containers"] >= 2, g1)
    check("每票带上传过的文件", next(i for i in g1["items"] if i["id"] == u6["id"])["uploads"])
    check("拦下的重复次数", a["dups_blocked"] >= 1)
    ul = tracking.handle_get(c, "/api/track/uploads", {})
    check("上传记录：成功、并入、重复、失败都看得到", {"ok", "version", "dup_file"} <= {x["status"] for x in ul["items"]}, [x["status"] for x in ul["items"]])
    up_id = next(x["id"] for x in ul["items"] if x["status"] == "version")
    check("每份上传的原件都能打开", tracking.upload_path(c, up_id) is not None)

print("\n通过 %d 项，失败 %d 项" % (ok, fail))
sys.exit(1 if fail else 0)
