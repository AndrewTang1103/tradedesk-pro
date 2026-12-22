# -*- coding: utf-8 -*-
"""v5.7 地球视图：港口、航线（走主航道不穿大陆）、在途货估算位置。"""
import sys, tempfile
from datetime import date
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp(prefix="earth_"))
import core  # noqa: E402
core.DB_PATH, core.DATA, core.CONFIG_PATH = TMP / "t.db", TMP, TMP / "c.json"
core.init_db()
import demo_data, earth, payment  # noqa: E402

ok = fail = 0


def check(name, cond, detail=""):
    global ok, fail
    ok, fail = (ok + 1, fail) if cond else (ok, fail + 1)
    print("  ✓" if cond else "  ✗", name, "" if cond else detail)


print("航线")
r = earth.route("CNTAO", "SAJED")
names = {v: k for k, v in earth.W.items()}
via = [names.get(p) for p in r[1:-1]]
check("青岛到吉达：黄海→东海→台湾海峡→新加坡→马六甲→斯里兰卡南→曼德海峡", via[:4] == ["YELLOW", "ECS", "TWN", "SCS"] and "SG" in via and "BAB" in via and "DONDRA" in via, via)
check("青岛到吉达约 22–32 天", 22 <= earth.transit_days(r) <= 32, earth.transit_days(r))
check("到鹿特丹走苏伊士和直布罗陀", {"SUEZ", "GIB", "DOVER"} <= set(names.get(p) for p in earth.route("CNSHA", "NLRTM")))
check("到拉各斯绕好望角", "CAPE" in [names.get(p) for p in earth.route("CNTAO", "NGAPP")])
check("到纽约过巴拿马", "COLON" in [names.get(p) for p in earth.route("CNNGB", "USNYC")])
check("华南港口去中东不绕台湾海峡", "TWN" not in [names.get(p) for p in earth.route("CNYTN", "SAJED")])
check("天津先出渤海", [names.get(p) for p in earth.route("CNTSN", "AEJEA")][1:3] == ["BOHAI", "YELLOW"])
check("去釜山几乎直达", earth.transit_days(earth.route("CNTAO", "KRPUS")) <= 7)
check("每个非中国港口都有航线", all(len(earth.route("CNTAO", k)) >= 2 for k, p in earth.PORTS.items() if p[2] != "中国"))
pts = earth.route("CNTAO", "SAJED")
check("走到一半的位置在航线上（印度洋）", 0 < earth.position_on(pts, .55)[0] < 15 and 55 < earth.position_on(pts, .55)[1] < 95, earth.position_on(pts, .55))
check("进度 0 在起运港、1 在目的港", earth.position_on(pts, 0) == pts[0] and earth.position_on(pts, 1) == pts[-1])

print("客户与在途货")
c = core.connect()
demo_data.load(c)
c.commit()
o = earth.overview(c, today=date(2026, 11, 25))
check("有国家的客户都上了地球", len(o["customers"]) >= 5 and o["unplaced"] == 0, (len(o["customers"]), o["unplaced"]))
cu = [x for x in o["customers"] if x["contracts"]]
check("有合同的客户带合同额和未收", cu and all(x["total"] > 0 for x in cu))
check("有合同的客户都有航线", {x["port"] for x in cu} <= {r["port"] for r in o["routes"]})
check("已开船未到港的批次算在途", any(s["bl_date"] for s in o["ships"]), o["ships"])
s = o["ships"][0] if o["ships"] else {}
check("在途货有进度、预计到港、当前位置", s and 0 < s["progress"] < 1 and s["eta"] > s["bl_date"] and len(s["pos"]) == 2, s)
cid = s.get("contract_id")
c.execute("UPDATE pay_contracts SET ship_status='arrived' WHERE id=?", (cid,))
check("标了已到港就不算在途", all(x["status"] == "arrived" for x in earth.overview(c, today=date(2026, 11, 25))["ships"] if x["contract_id"] == cid))
c.execute("UPDATE pay_contracts SET ship_status='shipped' WHERE id=?", (cid,))
cid0 = cu[0]["id"]
check("手动改目的港", earth.set_customer_port(c, {"customer_id": cid0, "port": "SADMM"})["ok"]
      and [x for x in earth.overview(c)["customers"] if x["id"] == cid0][0]["port"] == "SADMM")
check("不认识的港口拒绝", not earth.set_customer_port(c, {"customer_id": cid0, "port": "XXX"})["ok"])
check("起运港只能是中国港口", earth.save_settings({"origin": "SAJED"}) and earth.settings()["origin"] == "CNTAO")
earth.save_settings({"origin": "CNSHA"})
check("改起运港", earth.overview(c)["origin"]["name"] == "上海")
print("\n通过 %d 项，失败 %d 项" % (ok, fail))
sys.exit(1 if fail else 0)
