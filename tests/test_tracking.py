# -*- coding: utf-8 -*-
"""v5.9 提单自动跟踪：认提单、建跟踪、船位推算、AIS（本地假服务器）、到港、事件待办、日报、地球数据。"""
import base64, contextlib, hashlib, json, socket, struct, sys, tempfile, threading, time
from datetime import date, datetime, timedelta
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp(prefix="track_"))
import core  # noqa: E402
core.DB_PATH, core.DATA, core.CONFIG_PATH = TMP / "t.db", TMP, TMP / "c.json"
core.BASE = TMP
core.init_db()
import demo_data, earth, tracking  # noqa: E402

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


FIX = ROOT / "tests" / "fixtures"
print("认提单（两份真实提单的文字，联系方式已去掉）")
f1 = tracking.parse_bl((FIX / "bl_cma_layout.txt").read_text(encoding="utf-8"))
check("达飞提单：提单号", f1["bl_no"] == "QGD2549303", f1)
check("达飞提单：船名航次", (f1["vessel"], f1["voyage"]) == ("APL SOUTHAMPTON", "0RDN6W1MA"), f1)
check("达飞提单：青岛 → 吉达", (f1["pol"], f1["pod"]) == ("CNTAO", "SAJED"), f1)
check("达飞提单：日期、柜号、船公司", f1["onboard_date"] == "2026-01-27" and len(f1["containers"]) == 5 and f1["carrier"] == "CMA CGM", f1)
f2 = tracking.parse_bl((FIX / "bl_tslines_ocr.txt").read_text(encoding="utf-8"))
check("德翔扫描件（OCR）：提单号", f2["bl_no"] == "800610277546", f2)
check("德翔扫描件：船名航次", (f2["vessel"], f2["voyage"]) == ("TS HONGKONG", "2604W"), f2)
check("德翔扫描件：新港 → 吉达", (f2["pol"], f2["pod"]) == ("CNTSN", "SAJED"), f2)
check("德翔扫描件：装船日期、5 个柜、船公司", f2["onboard_date"] == "2026-09-28" and len(f2["containers"]) == 5 and f2["carrier"] == "T.S. Lines", f2)
check("条款里的 York/Antwerp 不会被当成目的港", "BEANR" not in (f1["pol"], f1["pod"]))
check("一段里两个港口：装货港取中国的，卸货港取外国的", tracking._pick("QINGDAO JEDDAH", True) == "CNTAO" and tracking._pick("QINGDAO JEDDAH", False) == "SAJED")
check("JEBEL ALI 不会被认成 DUBAI 之外的港", tracking._port_codes("JEBEL ALI, DUBAI") == ["AEJEA"])
check("船名前的 M/V 去掉、航次拆开", tracking._split_vessel("M/V MSC ANNA 425W") == ("MSC ANNA", "425W"))
simple = "B/L No.: COSU6312345670\nVessel / Voyage: COSCO SHIPPING ARIES 041W\nPort of Loading: NINGBO, CHINA\nPort of Discharge: DAMMAM, SAUDI ARABIA\nShipped on Board: 15 Oct 2026\nTGHU1234567 SEAL 99"
f3 = tracking.parse_bl(simple)
check("冒号写法：全认出来", (f3["bl_no"], f3["vessel"], f3["voyage"], f3["pol"], f3["pod"], f3["onboard_date"], f3["carrier"]) ==
      ("COSU6312345670", "COSCO SHIPPING ARIES", "041W", "CNNGB", "SADMM", "2026-10-15", "COSCO"), f3)
check("认不全时列出缺什么", tracking.missing({"vessel": "X"}) == ["起运港", "目的港", "开船日期"])

print("上传提单 → 建跟踪")
c = core.connect()
demo_data.load(c)
c.commit()
cust = c.execute("SELECT id FROM customers WHERE country LIKE '%沙特%' LIMIT 1").fetchone() or c.execute("SELECT id FROM customers LIMIT 1").fetchone()
cid = cust["id"]
c.execute("INSERT INTO pay_contracts(contract_no, customer_id, currency, original_value, ship_status, created_at, updated_at) VALUES ('TEST-SHIP-1', ?, 'USD', 1000, 'preparing', '', '')", (cid,))
contract_id = c.execute("SELECT id FROM pay_contracts WHERE contract_no='TEST-SHIP-1'").fetchone()[0]
c.commit()
c.close()
d0 = (date.today() - timedelta(days=10)).isoformat()
text = simple.replace("15 Oct 2026", d0).replace("DAMMAM", "JEDDAH")
r = tracking.from_upload(locked_db, {"file_name": "COSU6312345670.txt", "data_base64": base64.b64encode(text.encode()).decode(),
                                     "customer_id": cid, "contract_id": contract_id, "use_ai": False})
check("上传后建了一条跟踪", r.get("ok") and r.get("created"), r)
tid = r.get("id")
check("原件存进 data/bl", any((TMP / "data" / "bl").glob("*COSU6312345670*")))
r2 = tracking.from_upload(locked_db, {"file_name": "again.txt", "data_base64": base64.b64encode(text.encode()).decode(), "use_ai": False})
check("同一份文件再传一次：拦下，指向原来那票", not r2.get("ok") and r2.get("duplicate") == "file" and r2["track_id"] == tid, r2)
bad = tracking.from_upload(locked_db, {"file_name": "x.txt", "data_base64": base64.b64encode(b"hello world").decode(), "use_ai": False})
check("不是提单的文件说清楚", not bad["ok"] and ("没认出" in bad["message"] or "不像提单" in bad["message"]))
with locked_db() as c:
    t = c.execute("SELECT * FROM ship_tracks WHERE id=?", (tid,)).fetchone()
    check("关联了客户和合同", t["customer_id"] == cid and t["contract_id"] == contract_id, dict(t))
    check("合同出运状态变成已开船", c.execute("SELECT ship_status FROM pay_contracts WHERE id=?", (contract_id,)).fetchone()[0] == "shipped")
    check("合同上的预计到港跟着跟踪更新", c.execute("SELECT eta FROM pay_contracts WHERE id=?", (contract_id,)).fetchone()[0] == t["eta"] != "", t["eta"])
    k = tracking.compute(c, t)
    check("估算：在路上、有位置和预计到港", 0.2 < k["progress"] < 0.6 and k["pos"] and k["eta"] > d0 and k["src"] == "est", k)
    check("航线切成已走、没走两段，首尾相接", k["done"][-1] == k["rest"][0] and len(k["done"]) > 3 and len(k["rest"]) > 3)
    check("走了 10 天：已过新加坡，还没到曼德海峡", {g["key"]: g["passed"] for g in k["gates"]}.get("SG") and not {g["key"]: g["passed"] for g in k["gates"]}.get("BAB"), k["gates"])
    ev = [e["kind"] for e in c.execute("SELECT kind FROM ship_events WHERE track_id=?", (tid,))]
    check("记了开船、过新加坡", "departed" in ev and "gate:SG" in ev, ev)

print("AIS 船位")
with locked_db() as c:
    fix_t = (datetime.now() - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")
    c.execute("INSERT INTO ship_fixes(track_id, ts, lat, lng, sog, cog, src) VALUES (?,?,?,?,?,?,'ais')", (tid, fix_t, 12.6, 44.5, 15.0, 300))
    c.commit()
    t = c.execute("SELECT * FROM ship_tracks WHERE id=?", (tid,)).fetchone()
    k2 = tracking.compute(c, t)
    check("有 AIS 船位时用它（在亚丁湾，比估算快）", k2["src"] == "ais" and k2["progress"] > k["progress"], (k2["src"], k2["progress"], k["progress"]))
    check("预计到港按剩余航程重算（几天内）", 0 <= (date.fromisoformat(k2["eta"]) - date.today()).days <= 6, k2["eta"])
    check("实际航迹交给地球画", k2["track"] == [[12.6, 44.5]])
    tracking._refresh_one(c, t)
    ev = [e["kind"] for e in c.execute("SELECT kind FROM ship_events WHERE track_id=?", (tid,))]
    todo = c.execute("SELECT title, due_date FROM todos WHERE thread_key=?", ("ship:%s:soon" % tid,)).fetchone()
    check("快到了：记一笔、建待办提醒客户准备清关", "soon" in ev and todo and "清关" in todo[0], (ev, todo))
    # 到港：AIS 在吉达锚地、几乎不动
    c.execute("INSERT INTO ship_fixes(track_id, ts, lat, lng, sog, cog, src) VALUES (?,?,?,?,?,?,'ais')",
              (tid, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), 21.40, 39.05, 0.3, 0))
    c.commit()
    tracking._refresh_one(c, c.execute("SELECT * FROM ship_tracks WHERE id=?", (tid,)).fetchone())
    t = c.execute("SELECT * FROM ship_tracks WHERE id=?", (tid,)).fetchone()
    check("AIS 船位在目的港附近且停住 → 自动算到港", t["status"] == "arrived" and t["arrived_at"] == date.today().isoformat(), dict(t))
    todo = c.execute("SELECT title, priority FROM todos WHERE thread_key=?", ("ship:%s:arrived" % tid,)).fetchone()
    check("到港建高优先级待办（提货、正本、尾款）", todo and todo[1] == "high" and "尾款" in todo[0], todo)
    check("合同出运状态变成已到港", c.execute("SELECT ship_status FROM pay_contracts WHERE id=?", (contract_id,)).fetchone()[0] == "arrived")
    check("改回在途", tracking.mark_arrived(c, {"id": tid, "undo": 1})["ok"] and
          c.execute("SELECT status FROM ship_tracks WHERE id=?", (tid,)).fetchone()[0] == "sailing")
    check("手动标记到港", tracking.mark_arrived(c, {"id": tid})["ok"] and
          c.execute("SELECT status FROM ship_tracks WHERE id=?", (tid,)).fetchone()[0] == "arrived")

print("估算过期、手动登记、改信息")
with locked_db() as c:
    old = (date.today() - timedelta(days=40)).isoformat()
    r = tracking.manual(c, {"bl_no": "OLD123456789", "vessel": "EVER GIVEN", "voyage": "001W", "pol": "CNTAO", "pod": "SAJED", "onboard_date": old})
    check("手动登记一票", r["ok"])
    t = c.execute("SELECT * FROM ship_tracks WHERE id=?", (r["id"],)).fetchone()
    check("没有 AIS、按估算已过到港日 → 提醒你确认，不替你宣布到港", t["status"] == "sailing" and
          c.execute("SELECT 1 FROM ship_events WHERE track_id=? AND kind='due'", (t["id"],)).fetchone(), dict(t))
    check("MMSI 必须 9 位数字", not tracking.save(c, {"id": t["id"], "mmsi": "12345"})["ok"])
    check("港口代码要认识", not tracking.save(c, {"id": t["id"], "pod": "XXXXX"})["ok"])
    check("日期格式检查", not tracking.save(c, {"id": t["id"], "onboard_date": "10/12/2026"})["ok"])
    check("改信息后重新推算", tracking.save(c, {"id": t["id"], "onboard_date": (date.today() - timedelta(days=3)).isoformat()})["ok"] and
          tracking.compute(c, c.execute("SELECT * FROM ship_tracks WHERE id=?", (t["id"],)).fetchone())["progress"] < 0.2)
    check("补一个船位", tracking.add_fix(c, {"id": t["id"], "lat": 5.5, "lng": 80.5, "sog": 14})["ok"] and
          tracking.compute(c, c.execute("SELECT * FROM ship_tracks WHERE id=?", (t["id"],)).fetchone())["progress"] > 0.4)
    check("船位越界拒绝", not tracking.add_fix(c, {"id": t["id"], "lat": 95, "lng": 0})["ok"])
    check("手动登记至少要提单号或船名", not tracking.manual(c, {"pol": "CNTAO"})["ok"])
    ever = t["id"]

print("AIS 认船和收船位（本地假的 aisstream）")


def ws_server(port_box, messages_for):
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(5)
    port_box.append(srv.getsockname()[1])

    def frame(text):
        b = text.encode()
        n = len(b)
        hdr = bytes([0x81]) + (bytes([n]) if n < 126 else bytes([126]) + struct.pack(">H", n))
        return hdr + b

    def serve(conn):
        try:
            data = b""
            while b"\r\n\r\n" not in data:
                data += conn.recv(1024)
            key = [l.split(b": ")[1] for l in data.split(b"\r\n") if l.lower().startswith(b"sec-websocket-key")][0]
            acc = base64.b64encode(hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
            conn.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: " + acc + b"\r\n\r\n")
            b1, b2 = conn.recv(2)
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", conn.recv(2))[0]
            mask = conn.recv(4)
            payload = b""
            while len(payload) < n:
                payload += conn.recv(n - len(payload))
            sub = json.loads(bytes(x ^ mask[i % 4] for i, x in enumerate(payload)))
            SUBS.append(sub)
            conn.sendall(bytes([0x89, 0]))            # ping，客户端要回 pong
            for m in messages_for(sub):
                conn.sendall(frame(json.dumps(m)))
                time.sleep(0.05)
            time.sleep(0.5)
        except Exception:
            pass
        finally:
            conn.close()

    def loop():
        while True:
            try:
                conn, _ = srv.accept()
            except Exception:
                return
            threading.Thread(target=serve, args=(conn,), daemon=True).start()
    threading.Thread(target=loop, daemon=True).start()
    return srv


SUBS = []
from datetime import timezone
utc = (datetime.now(timezone.utc) - timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S.000000 +0000 UTC")


def messages_for(sub):
    if sub.get("FilterMessageTypes") == ["ShipStaticData"]:
        return [{"MessageType": "ShipStaticData", "MetaData": {"MMSI": 111111111, "ShipName": "OTHER SHIP"}, "Message": {"ShipStaticData": {"Name": "OTHER SHIP"}}},
                {"MessageType": "ShipStaticData", "MetaData": {"MMSI": 353136000, "ShipName": "EVER GIVEN"},
                 "Message": {"ShipStaticData": {"Name": "EVER GIVEN", "ImoNumber": 9811000, "Destination": "SA JED",
                                                "Eta": {"Month": (date.today() + timedelta(days=12)).month, "Day": (date.today() + timedelta(days=12)).day}}}}]
    return [{"MessageType": "PositionReport", "MetaData": {"MMSI": 353136000, "time_utc": utc},
             "Message": {"PositionReport": {"Latitude": 6.2, "Longitude": 94.8, "Sog": 16.2, "Cog": 280}}}]


box = []
srv = ws_server(box, messages_for)
cfg = core.load_config()
cfg["tracking"] = {"ais_key": "test-key-123456"}
core.save_config(cfg)
res = tracking.poll_ais(locked_db, url="ws://127.0.0.1:%d/v0/stream" % box[0], id_seconds=3, pos_seconds=3)
check("AIS 一轮跑完", res.get("ok"), res)
check("订阅里带了密钥、按估算位置圈了范围、只要静态资料", SUBS and SUBS[0]["APIKey"] == "test-key-123456" and SUBS[0]["FilterMessageTypes"] == ["ShipStaticData"]
      and SUBS[0]["BoundingBoxes"], SUBS[:1])
with locked_db() as c:
    t = c.execute("SELECT * FROM ship_tracks WHERE id=?", (ever,)).fetchone()
    check("按船名认出 MMSI 和 IMO，记下船报目的地和 ETA", t["mmsi"] == "353136000" and t["imo"] == "9811000" and t["ais_dest"] == "SA JED" and t["ais_eta"], dict(t))
    check("第二轮按 MMSI 订阅船位", len(SUBS) >= 2 and SUBS[1].get("FiltersShipMMSI") == ["353136000"], SUBS[1:2])
    fx = c.execute("SELECT * FROM ship_fixes WHERE track_id=? AND src='ais'", (ever,)).fetchall()
    check("收到的船位存下来了（时间换成本地时间）", fx and abs(fx[-1]["lat"] - 6.2) < 1e-6 and fx[-1]["ts"] > (datetime.now() - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S"), [dict(x) for x in fx])
    check("认船记了一笔动态", c.execute("SELECT 1 FROM ship_events WHERE track_id=? AND kind='ais_id'", (ever,)).fetchone())
cfg["tracking"] = {"ais_key": ""}
core.save_config(cfg)
check("没填密钥时不联网", not tracking.poll_ais(locked_db)["ok"])
srv.close()

print("设置、日报、定时检查、地球")
check("保存设置", tracking.save_settings({"ais_key": "abcdefgh12345678", "interval_hours": 3, "report_time": "08:15"})["ok"])
pub = tracking.public_settings()
check("页面拿不到密钥原文，只看到尾号", pub["ais_key"] == "" and pub["ais_key_set"] and pub["ais_key_hint"] == "…5678" and "abcdefgh" not in json.dumps(pub, ensure_ascii=False))
check("留空不改密钥", tracking.save_settings({"ais_key": ""})["ok"] and tracking.settings()["ais_key"] == "abcdefgh12345678")
tracking.save_settings({"clear_key": 1})
check("可以删掉密钥", tracking.settings()["ais_key"] == "")
with locked_db() as c:
    rep = tracking.report_text(c)
check("日报列出在途的船、预计到港、来源", "EVER GIVEN" in rep and "预计到港" in rep and "在途" in rep, rep[:400])
check("日报列出近 3 天到港的", "✓" in rep and "已到" in rep, rep)
b = tracking.build_report(locked_db)
check("生成日报并存档（没填 Webhook 就只存档）", b["ok"] and "Webhook" in b["note"], b["note"])
with locked_db() as c:
    check("日报能按日期取回", tracking.get_report(c, date.today().isoformat())["report"]["content"] == b["content"])
r = tracking.tick(locked_db, now=datetime.now().replace(hour=23, minute=0))
check("定时检查跑通", r.get("ok"), r)
with locked_db() as c:
    o = earth.overview(c)
    s = next((x for x in o["ships"] if x["id"] == ever), None)
    check("地球拿到在途货：位置、实际航迹、已走/没走、来源、动态", s and s["pos"] and s["track"] and s["done"] and s["rest"] and s["src"].startswith("ais") and s["events"], s and {k: s[k] for k in ("src", "pos", "track")})
    check("地球数据里没有密钥", "abcdefgh" not in json.dumps(o, ensure_ascii=False))
    check("停止跟踪", tracking.delete(c, {"id": ever})["ok"] and not any(x["id"] == ever for x in earth.overview(c)["ships"]))

print("出运批次里填了提单号的自动纳入")
with locked_db() as c:
    c.execute("INSERT INTO pay_batches(contract_id, batch_no, bl_no, vessel_voyage, bl_date, containers) VALUES (?, 2, 'HLCUQIN2601234', 'BERLIN EXPRESS 052W', ?, 3)",
              (contract_id, (date.today() - timedelta(days=5)).isoformat()))
    c.commit()
    n = tracking.sync_sources(c, files=False)
    t = c.execute("SELECT * FROM ship_tracks WHERE bl_no='HLCUQIN2601234'").fetchone()
    check("批次 → 跟踪，船名航次拆开、目的港用客户的港口", n >= 1 and t and t["vessel"] == "BERLIN EXPRESS" and t["voyage"] == "052W" and t["pod"], t and dict(t))
    check("再同步不重复", tracking.sync_sources(c, files=False) == 0)

print("文档中心里放进「提单」抽屉的自动跟踪")
import filing  # noqa: E402
root = TMP / "clients"
(root / "SA" / "OGC" / "OTHERS").mkdir(parents=True)
filing.set_root(str(root))
(root / "SA" / "OGC" / "OTHERS" / "BL.txt").write_text(simple.replace("COSU6312345670", "COSU7777777777").replace("15 Oct 2026", (date.today() - timedelta(days=2)).isoformat()), encoding="utf-8")
with locked_db() as c:
    filing.ensure(c)
    c.execute("INSERT INTO file_index(rel_path, customer_id, name, ext, doc_type, doc_date, missing) VALUES ('SA/OGC/OTHERS/BL.txt', ?, 'BL.txt', 'txt', 'BL', ?, 0)",
              (cid, date.today().strftime("%Y%m%d")))
    c.commit()
n = tracking.sync_files(locked_db)
with locked_db() as c:
    t = c.execute("SELECT * FROM ship_tracks WHERE bl_no='COSU7777777777'").fetchone()
    check("新提单文件自动认出来、关联客户", n == 1 and t and t["customer_id"] == cid and t["vessel"] == "COSCO SHIPPING ARIES", t and dict(t))
check("认过的不再重复认", tracking.sync_files(locked_db) == 0)
r = tracking.from_file_nolock(locked_db, t["file_id"])
check("在预览里点「跟踪这票货」：已在跟踪就补信息", r["ok"] and not r["created"] and r["id"] == t["id"], r)

print("v6.0.1：删除、历史提单归档、不像提单的文件、重新识别")
with locked_db() as c:
    old = (date.today() - timedelta(days=300)).isoformat()
    r = tracking.manual(c, {"bl_no": "QGD2549303", "vessel": "APL SOUTHAMPTON", "voyage": "0RDN6W1MA", "pol": "CNTAO", "pod": "SAJED", "onboard_date": old})
    t = c.execute("SELECT * FROM ship_tracks WHERE id=?", (r["id"],)).fetchone()
    check("很早以前的提单：自动归档成已到港，不建「确认到了没有」待办", t["status"] == "arrived" and
          not c.execute("SELECT 1 FROM todos WHERE thread_key=? AND status='open'", ("ship:%s:due" % t["id"],)).fetchone() and
          c.execute("SELECT 1 FROM ship_events WHERE track_id=? AND kind='archived'", (t["id"],)).fetchone(), dict(t))
    recent = (date.today() - timedelta(days=30)).isoformat()
    r2 = tracking.manual(c, {"bl_no": "LATE00000001", "vessel": "LATE SHIP", "pol": "CNTAO", "pod": "SAJED", "onboard_date": recent})
    todo = c.execute("SELECT id, title FROM todos WHERE thread_key=? AND status='open'", ("ship:%s:due" % r2["id"],)).fetchone()
    check("刚过预计到港几天的：还是提醒确认，标题里港口名不带空格", todo and todo["title"] == "确认货到吉达了没有", todo and todo["title"])
    d = tracking.delete(c, {"id": r2["id"]})
    check("删除跟踪", d["ok"] and c.execute("SELECT deleted FROM ship_tracks WHERE id=?", (r2["id"],)).fetchone()[0] == 1)
    check("删除时它建的待办一起关掉", c.execute("SELECT status FROM todos WHERE id=?", (todo["id"],)).fetchone()[0] == "done")
    check("删掉的不在列表和地球上", not any(x["id"] == r2["id"] for x in tracking.list_tracks(c)["items"]))
    check("改回在途后不再被自动归档", tracking.mark_arrived(c, {"id": r["id"], "undo": 1})["ok"] and
          (tracking._refresh_one(c, c.execute("SELECT * FROM ship_tracks WHERE id=?", (r["id"],)).fetchone()) is not None) and
          c.execute("SELECT status FROM ship_tracks WHERE id=?", (r["id"],)).fetchone()[0] == "sailing")
    d2 = tracking.delete(c, {"ids": [r["id"]]})
    check("批量删除", d2["deleted"] == 1)
check("不像提单的文件不认（报价单、图纸）", tracking.recognize("QUOTATION\nPrice list for sandwich panel, delivery 30 days", "quote.pdf").get("not_bl"))
check("像提单的照常认", not tracking.recognize(simple, "x.pdf").get("not_bl"))
bad2 = tracking.from_upload(locked_db, {"file_name": "quote.txt", "data_base64": base64.b64encode(b"QUOTATION price list " * 10).decode(), "use_ai": False})
check("上传不像提单的文件：说清楚", not bad2["ok"] and "不像提单" in bad2["message"], bad2)
up = tracking.from_upload(locked_db, {"file_name": "BL_REPARSE.txt", "data_base64": base64.b64encode(simple.replace("COSU6312345670", "COSU5555555555").encode()).decode(), "use_ai": False})
with locked_db() as c:
    check("上传的原件记下来、能找到", tracking.src_path(c, up["id"]) is not None)
    c.execute("UPDATE ship_tracks SET vessel='WRONG NAME', pod='' WHERE id=?", (up["id"],))
    c.commit()
rp = tracking.reparse(locked_db, up["id"])
with locked_db() as c:
    t = c.execute("SELECT * FROM ship_tracks WHERE id=?", (up["id"],)).fetchone()
    check("重新识别：用原件里的信息改回来，提单号不变", rp["ok"] and t["vessel"] == "COSCO SHIPPING ARIES" and t["pod"] == "SADMM" and t["bl_no"] == "COSU5555555555", dict(t))
    m = tracking.manual(c, {"bl_no": "NOFILE0000001", "vessel": "X SHIP"})
check("手动登记的没有原件，重新识别说清楚", not tracking.reparse(locked_db, m["id"])["ok"])

print("v7.2.5 回归：隐藏控制台窗口 + 手机号误认过滤 + 德翔双语样单/附页")
if sys.platform == "win32":
    kw = core.win_no_window_kwargs()
    check("win_no_window_kwargs 返回 CREATE_NO_WINDOW 与隐藏 STARTUPINFO",
          bool(kw.get("creationflags")) and kw.get("startupinfo") is not None and kw["startupinfo"].wShowWindow == 0, kw)
for fn in ("payment_ai.py", "parser.py", "tracking.py", "commercial.py", "notifier.py", "updater.py", "voice_asr.py"):
    src = (ROOT / fn).read_text(encoding="utf-8")
    check(f"{fn} 已接入 win_no_window_kwargs", "win_no_window_kwargs" in src)

# 回归 1：扫描件提单（Ocean Vessel 下方紧贴 MOBILE 手机号 + 附页 ßL Number 表格）
ts_scan = """TS LINES BILL OF LADING
Shipper                Carrier Ref.:    B/L No.:
BEIJING DUOWEI         800610277 6
Ocean Vessel:          Voyage No.:
MOBILE: + 966530170024
EMAIL:ABDUL.HAQ@OBEIKAN.COM.SA  TS HONGKONG  2604W
Place of Receipt       Port of Loading
XINGANG, CHINA         XINGANG, CHINA
Port of Discharge      Place of Delivery
JEDDAH, SAUDI ARABIA   JEDDAH, SAUDI ARABIA
ATTACHED SHEET
ßL Number  Vessel Name  Voyage
800610277546  TS HONGKONG  2604W
<<Container Details>>
TSSU5140078 / 40HQ
TLLU8714103 / 40HQ
TSSU5046502 / 40HQ
TEMU7848299 / 40HQ
TRHU8021863 / 40HQ
"""
r_scan = tracking.recognize(ts_scan, "BILL-OF-LADING-TSLHKGB604W7154.pdf", use_ai=False)
check("扫描件附页提单：提单号/船公司/船名/航次/港口/5柜全对，且不含手机号",
      r_scan["bl_no"] == "800610277546" and r_scan["carrier"] == "T.S. Lines"
      and r_scan["vessel"] == "TS HONGKONG" and r_scan["voyage"] == "2604W"
      and r_scan["pol"] == "CNTSN" and r_scan["pod"] == "SAJED"
      and len(r_scan["containers"]) == 5
      and "MOBILE" not in r_scan["vessel"].upper() and "966530170024" not in r_scan["voyage"],
      r_scan)

# 回归 2：中英双语 TSL 样单（提单号：TSLTIWA610W5222 / TS TACOMA/2610W / 括号中文港口标签）
ts_bilingual = """TSL 样单
Shipper （ 发货人 ） 全英文大写
BEIJING DUOWEI EISPT INTERNATIONAL
提单号 ： TSLTIWA610W5222
Consignee （ 收货人 ）
MOBILE # +966 579277749
Ocean Vessel( 船名 )Voy.No.( 航次 )      Port of Loading （ 装货港 ）
TS TACOMA/2610W                          XINGANG,CHINA
Port of Discharge （ 卸货港 ）             Final Destination （ 最终目的地 ）
JEDDAH,SAUDI ARABIA                      JEDDAH,SAUDI ARABIA
Container: TLLU8626487 MAGU5613036
"""
r_bi = tracking.recognize(ts_bilingual, "TSLTIWA610W5222-TSL 样单.pdf", use_ai=False)
check("中英双语 TSL 样单：提单号/船公司/船名/航次/港名全对",
      r_bi["bl_no"] == "TSLTIWA610W5222" and r_bi["carrier"] == "T.S. Lines"
      and r_bi["vessel"] == "TS TACOMA" and r_bi["voyage"] == "2610W"
      and r_bi["pol"] == "CNTSN" and r_bi["pod"] == "SAJED"
      and r_bi["pol_text"] == "XINGANG,CHINA" and r_bi["pod_text"] == "JEDDAH,SAUDI ARABIA",
      r_bi)

check("中文日期解析 2026年09月28日", tracking._parse_date("装船日期：2026年09月28日") == "2026-09-28")
check("纯长数字航次 966530170024 被拒绝", not tracking._is_valid_voyage("966530170024"))
check("真实航次 2604W / 0RDN6W1MA 通过", tracking._is_valid_voyage("2604W") and tracking._is_valid_voyage("0RDN6W1MA"))

print("\n通过 %d 项，失败 %d 项" % (ok, fail))
sys.exit(1 if fail else 0)
