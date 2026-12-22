# -*- coding: utf-8 -*-
"""v5.9 提单自动跟踪：上传提单 → 认出船名航次、起运港、目的港、开船日期、柜号 → 自动跟踪船，
定期汇报到港情况，在地球上画出航迹。

船位从哪来
- 默认「估算」：按开船日期、航线长度和平均航速推算现在大概走到哪，不用联网、不用申请任何东西。
- 填了 aisstream.io 的免费密钥后用「AIS 实时船位」：
  · 知道船的 MMSI 时直接订阅它的船位；
  · 不知道时，在估算位置附近收船舶静态资料（每 6 分钟广播一次，含船名、IMO、AIS 上报的目的港和 ETA），
    按船名或 IMO 认出这条船，记住它的 MMSI。
  · aisstream 用的是岸基接收站，船在大洋中间时常常收不到，这段时间从最后一次收到的位置沿航线往前推。
- 有真实船位时，地球上画「实际航迹」（实线），剩下的航线用虚线。

定期汇报
- 每小时检查一次：开船、过新加坡/苏伊士等关键航道、预计到港提前 3 天、到港、预计到港推迟 ≥2 天，
  都会记成事件；需要你动手的（通知客户准备清关、寄正本单据、催尾款）自动建待办，铃铛里能看到。
- 每天在设定时间（默认 09:00）生成一份「在途货日报」，存档，也推送到「每日整理」里填的 Webhook（企业微信/钉钉）。
"""
from __future__ import annotations

import base64
import json
import math
import os
import re
import socket
import ssl
import struct
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from core import load_config, save_config, now_str, log
import earth

KNOTS = earth.KNOTS
ARRIVE_NM = 25.0            # 离目的港这么近、航速很低 → 认为已到港（锚地等泊位也算到了）
AIS_URL = "wss://stream.aisstream.io/v0/stream"

DEFAULTS = {
    "enabled": True,
    "ais_key": "",
    "interval_hours": 6,        # 多久拉一次 AIS 船位
    "report_time": "09:00",     # 每天生成在途货日报的时间
    "report_push": True,        # 日报推送到「每日整理」的 Webhook
    "soon_days": 3,             # 预计到港前几天提醒
}

# 承运人：提单号前缀（SCAC）或单据里出现的名字 → 统一名称
CARRIERS = [
    ("COSCO", ("COSU", "COSCO")), ("OOCL", ("OOLU", "OOCL")), ("MSC", ("MEDU", "MSCU", "MEDITERRANEAN SHIPPING")),
    ("Maersk", ("MAEU", "MAERSK", "SEALAND")), ("CMA CGM", ("CMDU", "CMA CGM", "CMACGM", "APL ")),
    ("Hapag-Lloyd", ("HLCU", "HAPAG")), ("ONE", ("ONEY", "OCEAN NETWORK EXPRESS")), ("Evergreen", ("EGLV", "EVERGREEN")),
    ("HMM", ("HDMU", "HYUNDAI MERCHANT", "HMM ")), ("Yang Ming", ("YMLU", "YANG MING")), ("ZIM", ("ZIMU", "ZIM INTEGRATED")),
    ("PIL", ("PCIU", "PACIFIC INTERNATIONAL LINES")), ("Wan Hai", ("WHLC", "WAN HAI")), ("SITC", ("SITC",)),
    ("T.S. Lines", ("TSLINES", "T.S. LINES", "TS LINES", "T.S.LINES", "@5IS. LINES", "TSL")), ("KMTC", ("KMTU", "KMTC")),
    ("Emirates Shipping", ("ESPU", "EMIRATES SHIPPING")), ("Gold Star", ("GOSU", "GOLD STAR")),
]

# 港口别名（提单上常见写法）→ 港口代码
PORT_ALIAS = {
    "XINGANG": "CNTSN", "TIANJIN": "CNTSN", "TSINGTAO": "CNTAO", "QINGDAO": "CNTAO", "SHANGHAI": "CNSHA",
    "NINGBO": "CNNGB", "YANTIAN": "CNYTN", "SHENZHEN": "CNYTN", "NANSHA": "CNNSA", "GUANGZHOU": "CNNSA",
    "XIAMEN": "CNXMN", "LIANYUNGANG": "CNLYG", "JEDDAH": "SAJED", "JIDDAH": "SAJED", "DAMMAM": "SADMM",
    "JEBEL ALI": "AEJEA", "DUBAI": "AEJEA", "NHAVA SHEVA": "INNSA", "NAVA SHEVA": "INNSA", "JNPT": "INNSA",
    "PORT KLANG": "MYPKG", "LAEM CHABANG": "THLCH", "HO CHI MINH": "VNSGN", "CAT LAI": "VNSGN",
    "TANJUNG PRIOK": "IDTPP", "JAKARTA": "IDTPP", "CHITTAGONG": "BDCGP", "CHATTOGRAM": "BDCGP",
    "UMM QASR": "IQUQR", "HAMAD": "QAHMD", "SHUWAIKH": "KWSWK", "SOHAR": "OMSOH", "AQABA": "JOAQJ",
    "PORT SAID": "EGPSD", "LE HAVRE": "FRLEH", "DAR ES SALAAM": "TZDAR", "BUENOS AIRES": "ARBUE",
    "SAN ANTONIO": "CLSAI", "LOS ANGELES": "USLAX", "LONG BEACH": "USLAX", "NEW YORK": "USNYC",
}
for _code, _p in earth.PORTS.items():
    PORT_ALIAS.setdefault(_p[1].upper(), _code)
    PORT_ALIAS.setdefault(_p[0], _code)

MONTHS = {m: i for i, m in enumerate(("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"), 1)}
DATE_PAT = re.compile(r"\b(\d{1,2})\s*[-/. ]?\s*(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)[A-Z]*\.?\s*[-/., ]?\s*(20\d{2})\b"
                      r"|\b(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})\b"
                      r"|\b(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)[A-Z]*\.?\s+(\d{1,2}),?\s+(20\d{2})\b"
                      r"|(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日?", re.I)
CONTAINER_RE = re.compile(r"\b([A-Z]{3}[UJZ])\s?(\d{6})\s?(\d)\b")

_RUN = threading.Lock()          # 同一时间只跑一次检查
_STATE = {"running": False, "last": "", "note": ""}


# ---------------------------------------------------------------- 表
def ensure(c) -> None:
    c.executescript("""
    CREATE TABLE IF NOT EXISTS ship_tracks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        batch_id INTEGER, contract_id INTEGER, customer_id INTEGER, file_id INTEGER,
        bl_no TEXT DEFAULT '', carrier TEXT DEFAULT '', vessel TEXT DEFAULT '', voyage TEXT DEFAULT '',
        imo TEXT DEFAULT '', mmsi TEXT DEFAULT '', pol TEXT DEFAULT '', pod TEXT DEFAULT '',
        pol_text TEXT DEFAULT '', pod_text TEXT DEFAULT '', onboard_date TEXT DEFAULT '',
        containers TEXT DEFAULT '', status TEXT DEFAULT 'sailing', arrived_at TEXT DEFAULT '',
        eta TEXT DEFAULT '', eta_first TEXT DEFAULT '', ais_eta TEXT DEFAULT '', ais_dest TEXT DEFAULT '',
        last_lat REAL, last_lng REAL, last_sog REAL, last_fix_at TEXT DEFAULT '', last_src TEXT DEFAULT 'est',
        progress REAL DEFAULT 0, passed TEXT DEFAULT '', note TEXT DEFAULT '', parse_src TEXT DEFAULT '',
        created_at TEXT, updated_at TEXT, deleted INTEGER DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS ship_files_seen (file_id INTEGER PRIMARY KEY, ts TEXT);
    CREATE TABLE IF NOT EXISTS ship_uploads (
        id INTEGER PRIMARY KEY AUTOINCREMENT, track_id INTEGER, customer_id INTEGER, file_id INTEGER,
        file_name TEXT DEFAULT '', saved TEXT DEFAULT '', sha1 TEXT DEFAULT '', size INTEGER DEFAULT 0,
        bl_no TEXT DEFAULT '', kind TEXT DEFAULT '', status TEXT DEFAULT 'ok', message TEXT DEFAULT '',
        source TEXT DEFAULT 'upload', created_at TEXT
    );
    CREATE INDEX IF NOT EXISTS ix_ship_uploads_sha ON ship_uploads(sha1);
    CREATE INDEX IF NOT EXISTS ix_ship_uploads_track ON ship_uploads(track_id);
    CREATE TABLE IF NOT EXISTS ship_fixes (
        id INTEGER PRIMARY KEY AUTOINCREMENT, track_id INTEGER, ts TEXT, lat REAL, lng REAL,
        sog REAL, cog REAL, src TEXT DEFAULT 'ais'
    );
    CREATE INDEX IF NOT EXISTS ix_ship_fixes_track ON ship_fixes(track_id, ts);
    CREATE TABLE IF NOT EXISTS ship_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT, track_id INTEGER, ts TEXT, kind TEXT, text TEXT, todo_id INTEGER
    );
    CREATE INDEX IF NOT EXISTS ix_ship_events_track ON ship_events(track_id, kind);
    CREATE TABLE IF NOT EXISTS ship_reports (
        id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT UNIQUE, content TEXT, pushed INTEGER DEFAULT 0,
        note TEXT DEFAULT '', created_at TEXT
    );
    """)
    have = {r[1] for r in c.execute("PRAGMA table_info(ship_tracks)")}
    if "src_file" not in have:
        c.execute("ALTER TABLE ship_tracks ADD COLUMN src_file TEXT DEFAULT ''")


BL_WORDS = re.compile(r"(?i)bill\s*of\s*lading|\bB\s*/\s*L\b|sea\s*way\s*bill|port\s+of\s+(loading|discharge)|提单|海运单|装货港|卸货港")


def looks_like_bl(text: str) -> bool:
    return bool(BL_WORDS.search(text or ""))


def settings() -> dict:
    t = dict(DEFAULTS)
    t.update(load_config().get("tracking") or {})
    return t


def public_settings() -> dict:
    s = settings()
    key = s.get("ais_key") or ""
    s["ais_key"] = ""
    s["ais_key_set"] = bool(key)
    s["ais_key_hint"] = ("…" + key[-4:]) if len(key) > 8 else ""
    s["state"] = dict(_STATE)
    return {"ok": True, **s}


def save_settings(p: dict) -> dict:
    cfg = load_config()
    t = dict(DEFAULTS)
    t.update(cfg.get("tracking") or {})
    if "ais_key" in p and str(p.get("ais_key") or "").strip() not in ("", "******"):
        t["ais_key"] = str(p["ais_key"]).strip()
    if p.get("clear_key"):
        t["ais_key"] = ""
    for k in ("enabled", "report_push"):
        if k in p:
            t[k] = bool(p[k])
    if "interval_hours" in p:
        t["interval_hours"] = max(1, min(24, int(p.get("interval_hours") or 6)))
    if "soon_days" in p:
        t["soon_days"] = max(1, min(10, int(p.get("soon_days") or 3)))
    if re.match(r"^\d{2}:\d{2}$", str(p.get("report_time") or "")):
        t["report_time"] = p["report_time"]
    cfg["tracking"] = t
    save_config(cfg)
    return {"ok": True, "message": "跟踪设置已保存"}


# ---------------------------------------------------------------- 认提单
def _port_code(text: str) -> str:
    """一段文字里提到的港口 → 代码。长的别名优先（JEBEL ALI 先于 DUBAI）。"""
    up = " " + re.sub(r"[^A-Z0-9一-鿿]+", " ", (text or "").upper()) + " "
    m = re.search(r"\b([A-Z]{2})\s?([A-Z]{3})\b", text or "")
    if m and (m.group(1) + m.group(2)) in earth.PORTS:
        return m.group(1) + m.group(2)
    for alias in sorted(PORT_ALIAS, key=len, reverse=True):
        a = alias.upper()
        if (" " + a + " ") in up or (re.search(r"[一-鿿]", a) and a in up):
            return PORT_ALIAS[alias]
    return ""


def _port_codes(text: str) -> list:
    """一段文字里出现的所有港口，按出现顺序。"""
    up = re.sub(r"[^A-Z0-9\u4e00-\u9fff]+", " ", (text or "").upper())
    hits = []
    for alias in sorted(PORT_ALIAS, key=len, reverse=True):
        a = alias.upper()
        for m in re.finditer(r"(?<![A-Z])" + re.escape(a) + r"(?![A-Z])", up):
            if not any(h[0] <= m.start() < h[1] for h in hits):
                hits.append((m.start(), m.end(), PORT_ALIAS[alias]))
    out = []
    for _, _, code in sorted(hits):
        if code not in out:
            out.append(code)
    return out


def _pick(text: str, china: bool) -> str:
    codes = _port_codes(text)
    for c in codes:
        if (earth.PORTS[c][2] == "中国") == china:
            return c
    return codes[0] if len(codes) == 1 else ""


def _parse_date(s: str) -> str:
    m = DATE_PAT.search(s or "")
    if not m:
        return ""
    try:
        if m.group(1):
            d = date(int(m.group(3)), MONTHS[m.group(2).upper()[:3]], int(m.group(1)))
        elif m.group(4):
            d = date(int(m.group(4)), int(m.group(5)), int(m.group(6)))
        elif m.group(10):
            d = date(int(m.group(10)), int(m.group(11)), int(m.group(12)))
        else:
            d = date(int(m.group(9)), MONTHS[m.group(7).upper()[:3]], int(m.group(8)))
        return d.isoformat()
    except (ValueError, KeyError):
        return ""


def _segments(line: str):
    """按两个以上空格切开一行，返回 [(起始列, 文字)]。"""
    return [(m.start(), m.group(0).strip()) for m in re.finditer(r"\S+(?: \S+)*", line)]


LABEL_WORDS = re.compile(r"(?i)\b(vessel|voyage|port of|place of|final destination|destination|bill of lading|number|shipper|consignee|notify|marks|"
                         r"container|description|freight|pre[- ]?carri|receipt|delivery|date of issue)\b|"
                         r"(?:船名|航次|装货港|卸货港|目的港|起运港|最终目的地|提单号|发货人|收货人|通知人|货描|唛头|付费方式|出单方式)")

_NON_VESSEL_RE = re.compile(
    r"(?i)(?:\b(?:MOBILE|TEL|FAX|PHONE|EMAIL|MAIL|VAT|IMPORTER|STREET|ROAD|BUILDING|CO\.|LTD|LIMITED|COMPANY|CORP|"
    r"SAUDI|CHINA|DISTRICT|SQUARE|FLOOR|UNIT|ATTN|FREIGHT|PREPAID|COLLECT|ORIGINAL|SHIPPER|CONSIGNEE|NOTIFY|AGENT|"
    r"TO\s+ORDER|NEGOTIABLE|COPY|PAGE|PORT|LOADING|DISCHARGE|RECEIPT|DELIVERY|DESTINATION|DESCRIPTION|GOODS|MARKS|"
    r"BOX|CITY|INDUSTR(?:Y|IAL)|KINGDOM|NUMBER|REFERENCE|REF)\b|@|\+\s*\d{5,}|P\.?\s*O\.?\s*BOX|CR\s*-)"
)


def _is_valid_voyage(v: str) -> bool:
    s = (v or "").strip().upper()
    if not (2 <= len(s) <= 12):
        return False
    if not re.search(r"\d", s):
        return False
    if not re.fullmatch(r"[A-Z0-9\-]+", s):
        return False
    # 拦截手机号 / 提单号 / 邮编等纯 8 位及以上数字
    if re.fullmatch(r"\d{8,}", s):
        return False
    return True


def _is_bad_vessel_cand(s: str) -> bool:
    t = (s or "").strip()
    if not t:
        return True
    if _NON_VESSEL_RE.search(t):
        return True
    if len(re.findall(r"[A-Za-z]", t)) < 3:
        return True
    return False


def _clean_label_junk(s: str) -> str:
    t = (s or "").strip()
    t = re.sub(r"[（(]\s*(?:船名|航次|装货港|卸货港|目的港|起运港|最终目的地|提单号|发货人|收货人|通知人|货描|唛头|付费方式|出单方式)\s*[）)]?", "", t)
    t = re.sub(r"^[：:、.\s（）()]+", "", t)
    return t.strip()


def _is_label_only(seg: str) -> bool:
    t = (seg or "").strip()
    if not t:
        return True
    if re.match(r"^(?:[（(]\s*[\u4e00-\u9fff/ ]+[）)]?)$", t):
        return True
    cleaned = _clean_label_junk(t)
    if not cleaned:
        return True
    if t.startswith(("（", "(")) and not re.search(r"[A-Za-z0-9]{2,}", cleaned):
        return True
    if re.match(r"(?i)^(no\.?|number|voyage|voy\.?\s*no\.?|port|place|date)\b", cleaned):
        return True
    return False


def _below(lines, i, col, width=40, depth=4):
    """表格式提单：标签在第 i 行第 col 列，值在下面几行、离这一列最近的那一段。"""
    for j in range(i + 1, min(len(lines), i + 1 + depth)):
        segs = [(st, tx) for st, tx in _segments(lines[j]) if tx and not re.fullmatch(r"[*\-_=. ]+", tx)]
        if not segs:
            continue
        if all(LABEL_WORDS.search(tx) for _, tx in segs):
            continue                      # 下一行还是标签
        st, tx = min(segs, key=lambda s: min(abs(s[0] - col), abs(s[0] + len(s[1]) / 2 - col)))
        dist = min(abs(st - col), abs(st + len(tx) / 2 - col))
        if dist <= 45 or st <= col < st + len(tx):
            return re.sub(r"\s{2,}", " ", tx).strip()
    return ""


def _label_value(lines, pats, same_line=True, depth=4):
    """找标签，取同一行冒号后面的值，或者下面一行同一列的值。"""
    for i, line in enumerate(lines):
        for pat in pats:
            m = re.search(pat, line, re.I)
            if not m:
                continue
            if same_line:
                rest = line[m.end():]
                rest = re.sub(r"^[\s:：.#]+", "", rest)
                seg = re.split(r"\s{3,}", rest.strip())[0] if rest.strip() else ""
                if seg and not _is_label_only(seg):
                    seg = _clean_label_junk(seg)
                    if seg and len(seg) >= 3 and not _is_label_only(seg) and not re.match(r"(?i)^(no\.?|number|voyage|port|place|date)\b", seg):
                        return seg
            v = _below(lines, i, m.start(), depth=depth)
            if v:
                cv = _clean_label_junk(v)
                if cv and not _is_label_only(cv):
                    return cv
    return ""


VOY_RE = re.compile(r"^(?P<name>[A-Z][A-Z0-9 .'\-]{2,40}?)\s*(?:V\.?|VOY\.?|/)?\s*(?P<voy>(?=[0-9A-Z]*\d)[0-9A-Z]{2,12}[EWNS]?)$")


def _split_vessel(s: str):
    s = re.sub(r"(?i)^\s*(M/?V|MV\.?|M\.V\.)\s+", "", (s or "").strip().upper())
    s = re.sub(r"\s+", " ", s)
    if _is_bad_vessel_cand(s):
        return "", ""
    m = VOY_RE.match(s)
    if m and len(m.group("name").strip()) >= 3:
        name = m.group("name").strip(" ./-")
        voy = m.group("voy").strip()
        if not _is_bad_vessel_cand(name) and _is_valid_voyage(voy):
            return name, voy
    if _is_bad_vessel_cand(s):
        return "", ""
    return s.strip(" ./-"), ""


def parse_bl(text: str) -> dict:
    """规则认提单。认不出的字段留空，交给 AI 或由你在确认框里补。"""
    raw = text or ""
    lines = [l.rstrip() for l in raw.splitlines()]
    up = raw.upper()
    out = {"bl_no": "", "carrier": "", "vessel": "", "voyage": "", "imo": "", "pol": "", "pod": "",
           "pol_text": "", "pod_text": "", "onboard_date": "", "issue_date": "", "containers": []}

    # 提单号（支持英文 B/L、OCR 误读 ßL 及中文「提单号：」）
    bl_pats = [
        r"BILL\s+OF\s+LADING\s+(?:NO\.?|NUMBER)",
        r"(?<![A-Z])[Bß]\s*/?\s*L\s*(?:NO\.?|NUMBER|N\.?(?=\s*[:：.])|#)",
        r"\bBL\s+(?:NO\.?|NUMBER)",
        r"(?:提单号|海运单号|运单号)",
    ]
    v = _label_value(lines, bl_pats)
    m = re.search(r"\b([A-Z]{2,10}\d[A-Z0-9]{4,16}|\d{9,14})\b", v.upper()) if v else None
    if m:
        out["bl_no"] = m.group(1)
    # 船名航次：表格「BL Number / Vessel Name / Voyage」多列，或「Vessel / Voyage」写在一起
    for i, line in enumerate(lines):
        if re.search(r"(?i)vessel\s+name\s+voyage", line) and i + 1 < len(lines):
            nxt = lines[i + 1].strip()
            cols_2 = [x.strip() for x in re.split(r"\s{2,}", nxt) if x.strip()]
            seg = cols_2 if len(cols_2) >= 3 else nxt.split()
            if len(seg) >= 3:
                cand_bl = re.sub(r"[^A-Z0-9]", "", seg[0].upper())
                cand_voy = seg[-1].upper().strip()
                cand_vsl = re.sub(r"\s+", " ", " ".join(seg[1:-1])).upper().strip()
                if re.fullmatch(r"[A-Z0-9]{8,20}", cand_bl):
                    if not out["bl_no"] or len(cand_bl) > len(out["bl_no"]):
                        out["bl_no"] = cand_bl
                if not _is_bad_vessel_cand(cand_vsl) and _is_valid_voyage(cand_voy):
                    out["vessel"], out["voyage"] = cand_vsl, cand_voy
            break
    if not out["vessel"]:
        for i, line in enumerate(lines):
            m = re.search(r"(?i)(ocean\s+)?vessel(\s*(?:[（(]\s*船名\s*[）)]|name|/|&|and)\s*voy(?:age)?(?:\.|\s*no\.?)?(?:\s*[（(]\s*航次\s*[）)])?)?", line)
            if not m or (re.search(r"(?i)pre[- ]?carri", line[:m.start()] + "x") and not re.search(r"(?i)vessel", line[m.start():])):
                continue
            same_raw = line[m.end():]
            same_raw = re.split(r"(?i)port\s+of\s+loading|装货港", same_raw)[0]
            same_raw = re.sub(r"(?i)[（(]\s*(?:船名|航次)\s*[）)]|voy(?:age)?\.?\s*no\.?", " ", same_raw)
            same = re.sub(r"^\s*[:：()（）]?\s*", "", same_raw)
            cand_list = []
            same_seg = re.split(r"\s{3,}", same.strip())[0] if same.strip() else ""
            if same_seg and not _is_label_only(same_seg) and not re.search(r"(?i)\b(voyage|port|place|no\.)\b", same_seg):
                cand_list.append(same_seg)
            # 扫描下方 1~4 行中的所有片段，优先选择带合法航次且非手机号/地址的片段
            for j in range(i + 1, min(len(lines), i + 5)):
                row_txt = lines[j]
                if not row_txt.strip():
                    continue
                for _, seg_tx in _segments(row_txt):
                    if _is_bad_vessel_cand(seg_tx) or _port_code(seg_tx) == seg_tx.strip().upper():
                        continue
                    cand_list.append(seg_tx)
                # OCR 后同一行右侧可能是「船名  航次」被拆成两个段，尝试最后两个非地址段组合
                good_segs = [tx for _, tx in _segments(row_txt) if not _is_bad_vessel_cand(tx) and not re.fullmatch(r"[A-Z]{2,5}\d{5,}", tx.upper())]
                if len(good_segs) >= 2 and _is_valid_voyage(good_segs[-1]):
                    cand_list.insert(0, good_segs[-2] + " " + good_segs[-1])
                elif len(good_segs) == 1:
                    s_clean = good_segs[0].strip()
                    if re.fullmatch(r"[A-Z][A-Z .'\-/]{2,35}\s*(?=[0-9A-Z]*\d)[0-9A-Z]{2,10}", s_clean.upper()):
                        cand_list.insert(0, s_clean)
            # 先选能拆出合法航次的，再退回只认出船名的
            best_name, best_voy = "", ""
            for cd in cand_list:
                if _port_code(cd) == cd.strip().upper():
                    continue
                nm, vy = _split_vessel(cd)
                if nm and not _is_bad_vessel_cand(nm):
                    if vy and _is_valid_voyage(vy):
                        best_name, best_voy = nm, vy
                        break
                    if not best_name:
                        best_name = nm
            if best_name:
                out["vessel"], out["voyage"] = best_name, best_voy
                break
    if not out["voyage"]:
        v = _label_value(lines, [r"VOYAGE\s+(?:NUMBER|NO\.?)", r"\bVOY\.?\s*NO\.?", r"航次"])
        m = re.search(r"\b((?=[0-9A-Z]*\d)[0-9A-Z]{2,12})\b", v.upper()) if v else None
        if m and _is_valid_voyage(m.group(1)):
            out["voyage"] = m.group(1)
    # 港口
    out["pol_text"] = _clean_label_junk(_label_value(lines, [r"PORT\s+OF\s+LOADING"], same_line=True))
    out["pod_text"] = _clean_label_junk(_label_value(lines, [r"PORT\s+OF\s+DISCHARGE"], same_line=True))
    if not out["pod_text"]:
        out["pod_text"] = _clean_label_junk(_label_value(lines, [r"PLACE\s+OF\s+DELIVERY", r"FINAL\s+DESTINATION"]))
    for k in ("pol_text", "pod_text"):
        if len(out[k]) > 60 or LABEL_WORDS.search(out[k]) or _is_label_only(out[k]):
            out[k] = ""
    out["pol"] = _pick(out["pol_text"], True)
    out["pod"] = _pick(out["pod_text"], False)
    src = {"pol": "label" if out["pol"] else "guess", "pod": "label" if out["pod"] else "guess"}
    if not out["pol"] or not out["pod"]:
        near = set()
        for i, line in enumerate(lines):
            if re.search(r"(?i)port\s+of\s+(loading|discharge)|place\s+of\s+(receipt|delivery)|final\s+destination", line):
                near.update(range(i, min(len(lines), i + 4)))
        found = []
        for i in sorted(near) or range(len(lines)):
            line = lines[i]
            if len(line.strip()) > 140 or re.search(r"(?i)rules|clause|liable|whichever", line):
                continue                  # 条款正文里的地名（York/Antwerp rules）不算
            for code in _port_codes(re.sub(LABEL_WORDS, " ", line)):
                if code not in found:
                    found.append(code)
        cn = [x for x in found if earth.PORTS[x][2] == "中国"]
        far = [x for x in found if earth.PORTS[x][2] != "中国"]
        if not out["pol"]:
            out["pol"] = cn[0] if cn else ""
        if not out["pod"]:
            out["pod"] = far[0] if far else ""
    # 日期：装船日期优先，没有就用签发日期
    for i, line in enumerate(lines):
        if re.search(r"(?i)(shipped|laden|loaded)\s+on\s+board|on\s*board\s+date|date\s+of\s+(shipment|loading)|board\s+the\s+vessel|装船日期|开船日期", line):
            d = _parse_date(line) or next((_parse_date(lines[j]) for j in range(max(0, i - 2), min(len(lines), i + 3)) if _parse_date(lines[j])), "")
            if d:
                out["onboard_date"] = d
                break
    for i, line in enumerate(lines):
        if re.search(r"(?i)date\s+of\s+issue|place\s+and\s+date|issue\s+date|签发日期", line):
            # 扫描件 OCR 后日期常常跑到标签上面几行
            near = [j for k in range(1, 5) for j in (i + k, i - k) if 0 <= j < len(lines)]
            d = _parse_date(line) or next((_parse_date(lines[j]) for j in near if _parse_date(lines[j])), "")
            if d:
                out["issue_date"] = d
                break
    src["onboard_date"] = "label" if out["onboard_date"] else ""
    if not out["onboard_date"] and out["issue_date"]:
        out["onboard_date"], src["onboard_date"] = out["issue_date"], "issue"
    if not out["onboard_date"]:
        ds = sorted({_parse_date(l) for l in lines if _parse_date(l)})
        out["onboard_date"] = ds[-1] if ds else ""
        src["onboard_date"] = "guess" if ds else ""
    if not out["pol"]:
        src["pol"] = ""
    if not out["pod"]:
        src["pod"] = ""
    out["_src"] = src
    # 柜号
    seen = []
    for a, b, d in CONTAINER_RE.findall(up):
        x = a + b + d
        if x not in seen:
            seen.append(x)
    out["containers"] = seen
    # IMO
    m = re.search(r"\bIMO\s*(?:NO\.?|NUMBER)?\s*[:：]?\s*(\d{7})\b", up)
    if m:
        out["imo"] = m.group(1)
    # 承运人
    head = up[:6000]
    for name, keys in CARRIERS:
        if any(k in head for k in keys) or any(out["bl_no"].startswith(k) for k in keys if len(k) == 4):
            out["carrier"] = name
            break
    if not out["carrier"] and (re.search(r"(?<![A-Z])\S{0,3}S\.\s?LINES\b", head) or re.search(r"S/O\s*[:：]?\s*TSL", head)):
        out["carrier"] = "T.S. Lines"         # 扫描件上的商标常被认成 @5IS. LINES
    return out


BL_PROMPT = ("你在读一份海运提单（Bill of Lading）的文字（可能是扫描件识别出来的，有错字）。"
             "只回答 JSON，不要解释：{\"bl_no\":\"提单号\",\"carrier\":\"船公司\",\"vessel\":\"船名（不含航次）\","
             "\"voyage\":\"航次\",\"imo\":\"IMO 号，没有就空\",\"port_of_loading\":\"装货港英文\",\"port_of_discharge\":\"卸货港英文\","
             "\"onboard_date\":\"装船日期 YYYY-MM-DD，没有就用签发日期\",\"containers\":[\"柜号\"]}。认不出的字段给空字符串。")


def ai_fill(text: str, got: dict, full: bool = False) -> dict:
    """规则没认全时让 AI 补（用「系统设置 → AI」里配的模型，没开就跳过）。"""
    try:
        import payment_ai
        if not payment_ai.ai_enabled():
            return got
        j = payment_ai.ai_json(BL_PROMPT, text[:12000])
    except Exception as e:
        log("WARN", "提单 AI 识别失败：%s" % e)
        return got
    if not isinstance(j, dict):
        return got
    out = dict(got)
    pick = lambda k: str(j.get(k) or "").strip()
    for k in ("bl_no", "carrier", "imo", "voyage"):
        if not out.get(k) and pick(k):
            out[k] = pick(k).upper() if k != "carrier" else pick(k)
    if not out.get("vessel") and pick("vessel"):
        out["vessel"], v2 = _split_vessel(pick("vessel"))
        out["voyage"] = out.get("voyage") or v2
    if not out.get("pol") and pick("port_of_loading"):
        out["pol_text"], out["pol"] = pick("port_of_loading"), _port_code(pick("port_of_loading"))
    if not out.get("pod") and pick("port_of_discharge"):
        out["pod_text"], out["pod"] = pick("port_of_discharge"), _port_code(pick("port_of_discharge"))
    if not out.get("onboard_date"):
        out["onboard_date"] = _parse_date(pick("onboard_date")) or (pick("onboard_date") if re.match(r"^\d{4}-\d{2}-\d{2}$", pick("onboard_date")) else "")
    if not out.get("containers") and isinstance(j.get("containers"), list):
        out["containers"] = [str(x).replace(" ", "").upper() for x in j["containers"] if CONTAINER_RE.search(str(x).upper().replace(" ", ""))]
    out["ai"] = True
    return out


def pdf_layout_text(path: Path, pages=3) -> str:
    """按文字坐标重排 PDF：同一高度的字放一行，横向位置换成空格。
    提单是表格，标签和值上下对齐；普通的文字提取会把它们打乱，排回原样才认得准。"""
    try:
        from pypdf import PdfReader
        rd = PdfReader(str(path))
    except Exception:
        return ""
    out = []
    for pg in rd.pages[:pages]:
        items = []

        def v(text, cm, tm, fd, fs):
            if text and text.strip():
                x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
                y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
                items.append((y, x, text))
        try:
            pg.extract_text(visitor_text=v)
        except Exception:
            continue
        unit = float(pg.mediabox.width) / 200.0 or 3.0
        items.sort(key=lambda a: (-a[0], a[1]))
        rows = []
        for y, x, t in items:
            pieces = [q.strip() for q in t.split("\n") if q.strip()]
            if len(pieces) >= 3:
                continue          # 表单模板里整块的文字坐标不可靠，正文里另有一份按位置放好的
            piece = " ".join(pieces)
            if rows and abs(rows[-1][0] - y) < 3:
                rows[-1][1].append((x, piece))
            else:
                rows.append([y, [(x, piece)]])
        for _, parts in rows:
            parts.sort()
            line = ""
            for x, t in parts:
                col = int(x / unit)
                line += " " * (col - len(line)) if len(line) < col else (" " if line else "")
                line += t
            out.append(line.rstrip())
        out.append("")
    return "\n".join(out)


def read_file_text(path: Path) -> str:
    """提单文字：PDF 先按版面重排，没有文字层的扫描件再走 OCR（和收款识别用同一套 OCR）。"""
    ext = path.suffix.lower().lstrip(".")
    text = ""
    if ext == "pdf":
        text = pdf_layout_text(path)
        if len(re.sub(r"\s", "", text)) >= 80:
            return text
    try:
        import filing_extract
        text, _ = filing_extract.read_text(path, ext)
    except Exception:
        text = ""
    if len(re.sub(r"\s", "", text or "")) >= 80:
        return text
    imgs, tmp = [], []
    try:
        if ext == "pdf":
            import tempfile
            # 优先使用 pypdfium2 渲染（自动应用 PDF 旋转/镜像变换矩阵，避免附页倒置丢失）
            try:
                import pypdfium2 as pdfium
                doc = pdfium.PdfDocument(str(path))
                try:
                    for i in range(min(4, len(doc))):
                        im = doc[i].render(scale=2.5).to_pil()
                        fd, fpath = tempfile.mkstemp(prefix="td_bl_p%d_" % (i + 1), suffix=".png")
                        os.close(fd)
                        fp = Path(fpath)
                        im.save(fp, "PNG")
                        imgs.append(fp)
                        tmp.append(fp)
                finally:
                    doc.close()
            except Exception as pe:
                log("WARN", "pypdfium2 渲染提单失败，回退 pypdf 取图：%s" % pe)
                from pypdf import PdfReader
                for i, page in enumerate(PdfReader(str(path)).pages[:4]):
                    for im in list(page.images)[:1]:
                        fd, fpath = tempfile.mkstemp(prefix="td_bl_img%d_" % (i + 1), suffix=(Path(im.name).suffix or ".jpg"))
                        os.close(fd)
                        fp = Path(fpath)
                        fp.write_bytes(im.data)
                        imgs.append(fp)
                        tmp.append(fp)
        elif ext in ("jpg", "jpeg", "png", "bmp", "tif", "tiff", "webp"):
            imgs = [path]
    except Exception as e:
        log("WARN", "提单取图失败：%s" % e)
    parts = []
    try:
        for f in imgs:
            parts.append(ocr_image(f))
    finally:
        for f in tmp:
            try:
                f.unlink()
            except Exception:
                pass
    joined = "\n".join(p for p in parts if p)
    return joined if len(joined) > len(text or "") else text


def ocr_image(path: Path) -> str:
    """一张图 → 文字。用收款识别那套 OCR（fast 模式原图直出，避免重复弹窗与耗时）；都没有时试 tesseract。"""
    try:
        import payment_ai
        r = payment_ai._read_image(path, fast=True)
        if r.get("ok") and r.get("text"):
            return r["text"]
    except Exception as e:
        log("WARN", "提单 OCR 失败：%s" % e)
    try:
        import shutil
        import subprocess
        from core import win_no_window_kwargs
        if shutil.which("tesseract"):
            out = subprocess.run(["tesseract", str(path), "-", "--psm", "6"],
                                 capture_output=True, timeout=120,
                                 **win_no_window_kwargs())
            return out.stdout.decode("utf-8", "replace")
    except Exception:
        pass
    return ""


def missing(f: dict) -> list:
    need = [("vessel", "船名"), ("pol", "起运港"), ("pod", "目的港"), ("onboard_date", "开船日期")]
    return [n for k, n in need if not f.get(k)]


# ---------------------------------------------------------------- 航线与船位
def _route(t) -> list:
    pol = t["pol"] if t["pol"] in earth.PORTS and earth.PORTS[t["pol"]][2] == "中国" else earth.settings()["origin"]
    return earth.route(pol, t["pod"]) if t["pod"] in earth.PORTS else []


def _cum(pts):
    out, run = [0.0], 0.0
    for i in range(len(pts) - 1):
        run += earth._nm(pts[i], pts[i + 1])
        out.append(run)
    return out


def along(pts: list, p) -> tuple:
    """点 p 投到航线上：返回 (从起点走了多少海里, 离航线多远)。按 20 海里一段取样，够用。"""
    cum = _cum(pts)
    best = (0.0, 1e9)
    for i in range(len(pts) - 1):
        seg = cum[i + 1] - cum[i]
        n = max(1, int(seg / 20))
        for k in range(n + 1):
            q = earth._gc_point(pts[i], pts[i + 1], k / n)
            d = earth._nm(q, p)
            if d < best[1]:
                best = (cum[i] + seg * k / n, d)
    return best


def split_at(pts: list, dist: float):
    """航线在 dist 海里处切开：(已走的折线, 没走的折线, 切点)。"""
    cum = _cum(pts)
    if not pts:
        return [], [], None
    dist = max(0.0, min(cum[-1], dist))
    for i in range(len(pts) - 1):
        if cum[i + 1] >= dist:
            seg = cum[i + 1] - cum[i]
            q = earth._gc_point(pts[i], pts[i + 1], (dist - cum[i]) / seg if seg else 0)
            done = pts[:i + 1] + [q]
            rest = [q] + pts[i + 1:]
            return _dense(done), _dense(rest), q
    return _dense(pts), [pts[-1]], pts[-1]


def _dense(pts: list, step=250.0) -> list:
    """大圆折线加密，地球上画出来是弧线不是穿过地心的直线。"""
    out = []
    for i in range(len(pts) - 1):
        n = max(1, int(earth._nm(pts[i], pts[i + 1]) / step))
        for k in range(n):
            out.append(earth._gc_point(pts[i], pts[i + 1], k / n))
    if pts:
        out.append(tuple(pts[-1]))
    return [[round(a, 3), round(b, 3)] for a, b in out]


# 关键航道：过了就记一笔
GATES = {"SG": "新加坡海峡", "MAL3": "马六甲海峡", "DONDRA": "斯里兰卡南端", "BAB": "曼德海峡", "SUEZ": "苏伊士运河",
         "GIB": "直布罗陀海峡", "CAPE": "好望角", "HORMUZ": "霍尔木兹海峡", "PANAMA_P": "巴拿马运河", "BASHI": "巴士海峡"}


def _gates_on(pts: list) -> list:
    cum = _cum(pts)
    res = []
    for k, name in GATES.items():
        w = earth.W.get(k)
        if w and tuple(w) in [tuple(p) for p in pts]:
            res.append((k, name, cum[[tuple(p) for p in pts].index(tuple(w))]))
    return res


def compute(c, t, now: datetime | None = None) -> dict:
    """一条跟踪的当前状态：船位、进度、预计到港、走过/没走的航线、实际航迹。"""
    now = now or datetime.now()
    t = dict(t)
    pts = _route(t)
    res = {"route_ok": bool(pts), "pos": None, "progress": 0.0, "eta": t.get("eta") or "", "done": [], "rest": [],
           "track": [], "src": "est", "remaining_nm": 0, "days_total": 0, "late": False}
    fixes = [dict(r) for r in c.execute("SELECT ts, lat, lng, sog FROM ship_fixes WHERE track_id=? ORDER BY ts", (t["id"],))]
    res["track"] = [[round(f["lat"], 3), round(f["lng"], 3)] for f in fixes]
    if not pts:
        if fixes:
            res["pos"] = res["track"][-1]
            res["src"] = "ais"
        return res
    total = earth.route_length(pts)
    res["days_total"] = earth.transit_days(pts)
    if t.get("status") == "arrived":
        res.update(progress=1.0, pos=list(pts[-1]), done=_dense(pts), rest=[], remaining_nm=0)
        res["eta"] = t.get("arrived_at") or t.get("eta") or ""
        return res
    try:
        d0 = datetime.strptime((t.get("onboard_date") or "")[:10], "%Y-%m-%d")
    except ValueError:
        d0 = None
    port_days = earth.PORT_DAYS
    if fixes:
        f = fixes[-1]
        try:
            ft = datetime.strptime(f["ts"][:19], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            ft = now
        d_fix, off = along(pts, (f["lat"], f["lng"]))
        sog = f["sog"] or 0
        speed = sog if 4 <= sog <= 25 else KNOTS
        hours = max(0.0, (now - ft).total_seconds() / 3600)
        # 收不到信号的这段时间沿航线往前推（最多推到离港 30 海里，不替你宣布到港）
        dist = min(total - 30 if total > 60 else total, d_fix + speed * hours * 0.92) if sog >= 1 or hours > 6 else d_fix
        remaining = max(0.0, total - dist)
        eta = now + timedelta(hours=remaining / speed + port_days * 24 * (remaining / total if total else 0))
        res["src"] = "ais" if hours < 6 else "ais_old"      # 6 小时内算实时，再久就是「最后收到的位置 + 推算」
        res["fix_at"] = f["ts"]
        res["fix_age_h"] = round(hours, 1)
        res["fix_pos"] = [f["lat"], f["lng"]]
        res["sog"] = sog
    elif d0:
        days = res["days_total"] or 1
        el = (now - d0).total_seconds() / 86400
        frac = max(0.0, min(1.0, el / days))
        dist = frac * total
        remaining = total - dist
        eta = d0 + timedelta(days=days)
    else:
        dist, remaining, eta = 0.0, total, None
    if t.get("ais_eta") and not fixes:
        pass
    done, rest, q = split_at(pts, dist)
    res.update(progress=round(dist / total, 3) if total else 0, pos=list(q) if q else None, done=done, rest=rest,
               remaining_nm=int(remaining))
    if eta:
        res["eta"] = eta.strftime("%Y-%m-%d")
        res["late"] = eta.date() < now.date() and t.get("status") != "arrived"
    res["dist"] = dist
    res["gates"] = [{"key": k, "name": n, "passed": dist >= d} for k, n, d in _gates_on(pts)]
    return res


# ---------------------------------------------------------------- 建跟踪
def _find_contract(c, customer_id: int, bl_no: str):
    if bl_no:
        r = c.execute("SELECT b.id AS bid, b.contract_id, pc.customer_id FROM pay_batches b JOIN pay_contracts pc ON pc.id=b.contract_id "
                      "WHERE COALESCE(b.deleted_at,'')='' AND UPPER(REPLACE(b.bl_no,' ',''))=? LIMIT 1", (bl_no.upper(),)).fetchone()
        if r:
            return r["bid"], r["contract_id"], r["customer_id"]
    if customer_id:
        r = c.execute("SELECT id FROM pay_contracts WHERE customer_id=? AND COALESCE(deleted_at,'')='' "
                      "AND COALESCE(ship_status,'') NOT IN ('arrived','delivered','closed') ORDER BY id DESC LIMIT 1", (customer_id,)).fetchone()
        if r:
            return None, r["id"], customer_id
    return None, None, customer_id


def _customer_port(c, customer_id):
    if not customer_id:
        return ""
    try:
        for cu in earth.overview(c)["customers"]:
            if cu["id"] == customer_id:
                return cu["port"]
    except Exception:
        pass
    return ""


def upsert(c, f: dict, *, customer_id=None, file_id=None, batch_id=None, contract_id=None, src="rule") -> dict:
    """按提单号（没有就按船名+开船日）建或更新一条跟踪。"""
    ensure(c)
    bl = (f.get("bl_no") or "").strip().upper()
    b2, c2, cu2 = _find_contract(c, customer_id or 0, bl)
    batch_id = batch_id or b2
    contract_id = contract_id or c2
    customer_id = customer_id or cu2
    if not customer_id and contract_id:
        r = c.execute("SELECT customer_id FROM pay_contracts WHERE id=?", (contract_id,)).fetchone()
        customer_id = r["customer_id"] if r else None
    pod = f.get("pod") or _customer_port(c, customer_id)
    row = None
    if bl:
        row = c.execute("SELECT * FROM ship_tracks WHERE bl_no=? AND deleted=0", (bl,)).fetchone()
    if not row and f.get("vessel") and f.get("onboard_date"):
        row = c.execute("SELECT * FROM ship_tracks WHERE vessel=? AND onboard_date=? AND deleted=0",
                        (f["vessel"], f["onboard_date"])).fetchone()
    if not row and batch_id:
        row = c.execute("SELECT * FROM ship_tracks WHERE batch_id=? AND deleted=0", (batch_id,)).fetchone()
    vals = {"bl_no": bl, "carrier": f.get("carrier") or "", "vessel": (f.get("vessel") or "").upper(),
            "voyage": (f.get("voyage") or "").upper(), "imo": f.get("imo") or "", "pol": f.get("pol") or "",
            "pod": pod or "", "pol_text": (f.get("pol_text") or "")[:80], "pod_text": (f.get("pod_text") or "")[:80],
            "onboard_date": f.get("onboard_date") or "", "containers": ",".join(f.get("containers") or [])
            if isinstance(f.get("containers"), list) else str(f.get("containers") or "")}
    if row:
        sets = {k: v for k, v in vals.items() if v and (not row[k] or src in ("manual", "reparse"))}
        for k, v in (("batch_id", batch_id), ("contract_id", contract_id), ("customer_id", customer_id), ("file_id", file_id)):
            if v and not row[k]:
                sets[k] = v
        if sets:
            sets["updated_at"] = now_str()
            c.execute("UPDATE ship_tracks SET " + ",".join(k + "=?" for k in sets) + " WHERE id=?", list(sets.values()) + [row["id"]])
        tid, created = row["id"], False
    else:
        cur = c.execute("INSERT INTO ship_tracks(batch_id, contract_id, customer_id, file_id, bl_no, carrier, vessel, voyage, imo, pol, pod, "
                        "pol_text, pod_text, onboard_date, containers, status, parse_src, created_at, updated_at) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'sailing',?,?,?)",
                        (batch_id, contract_id, customer_id, file_id, vals["bl_no"], vals["carrier"], vals["vessel"], vals["voyage"],
                         vals["imo"], vals["pol"], vals["pod"], vals["pol_text"], vals["pod_text"], vals["onboard_date"],
                         vals["containers"], src, now_str(), now_str()))
        tid, created = cur.lastrowid, True
    # 回写到出运批次：提单号、船名航次、提单日期（空着才填）
    if batch_id:
        b = c.execute("SELECT bl_no, vessel_voyage, bl_date FROM pay_batches WHERE id=?", (batch_id,)).fetchone()
        if b:
            c.execute("UPDATE pay_batches SET bl_no=CASE WHEN COALESCE(bl_no,'')='' THEN ? ELSE bl_no END, "
                      "vessel_voyage=CASE WHEN COALESCE(vessel_voyage,'')='' THEN ? ELSE vessel_voyage END, "
                      "bl_date=CASE WHEN COALESCE(bl_date,'')='' THEN ? ELSE bl_date END WHERE id=?",
                      (bl, (vals["vessel"] + " " + vals["voyage"]).strip(), vals["onboard_date"], batch_id))
    if contract_id and vals["onboard_date"]:
        c.execute("UPDATE pay_contracts SET ship_status='shipped', etd=CASE WHEN COALESCE(etd,'')='' THEN ? ELSE etd END "
                  "WHERE id=? AND COALESCE(ship_status,'') IN ('','preparing','booked')", (vals["onboard_date"], contract_id))
    c.commit()
    t = c.execute("SELECT * FROM ship_tracks WHERE id=?", (tid,)).fetchone()
    _refresh_one(c, t)
    return {"ok": True, "id": tid, "created": created}


# ---------------------------------------------------------------- 校验（v6.1：认得准）
_CD_VAL = {**{str(i): i for i in range(10)}}
_v = 10
for _ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
    if _v % 11 == 0:
        _v += 1
    _CD_VAL[_ch] = _v
    _v += 1
TO_LETTER = {"0": "O", "1": "I", "2": "Z", "5": "S", "6": "G", "8": "B"}
TO_DIGIT = {"O": "0", "D": "0", "Q": "0", "I": "1", "L": "1", "Z": "2", "S": "5", "B": "8", "G": "6", "T": "7"}
CONTAINER_LOOSE = re.compile(r"(?<![A-Z0-9])([A-Z0-9]{3}[UJZ])\s?([0-9OIDQLZSBGT]{6})\s?-?\s?([0-9OIDQLZSBGT])(?![A-Z0-9])")


def iso6346_ok(code: str) -> bool:
    """集装箱号校验位（ISO 6346）：前 10 位算出来的校验位要等于第 11 位。"""
    code = (code or "").upper()
    if not re.fullmatch(r"[A-Z]{3}[UJZ]\d{7}", code):
        return False
    total = sum(_CD_VAL[ch] * (2 ** i) for i, ch in enumerate(code[:10]))
    return (total % 11) % 10 == int(code[10])


def fix_container(owner: str, serial: str, check: str):
    """OCR 常把 O/0、I/1、S/5、B/8 认反：按位置纠正后再验校验位。返回 (柜号, 是否通过校验)。"""
    o = "".join(TO_LETTER.get(ch, ch) for ch in owner.upper())
    n = "".join(TO_DIGIT.get(ch, ch) for ch in (serial + check).upper())
    code = o + n
    return code, iso6346_ok(code)


def verify(f: dict, text: str = "", name: str = "") -> dict:
    """认完以后逐项检查，能纠正的纠正，拿不准的写进 checks，核对框里标黄。"""
    f = dict(f)
    checks, conf = [], dict(f.get("_src") or {})
    up = (text or "").upper()
    # 柜号：按校验位挑出认对的
    good, doubt = [], []
    for o, sn, cd in CONTAINER_LOOSE.findall(up):
        code, ok = fix_container(o, sn, cd)
        if ok and code not in good:
            good.append(code)
        elif not ok and code not in doubt and re.fullmatch(r"[A-Z]{4}\d{7}", code):
            doubt.append(code)
    for x in f.get("containers") or []:
        if iso6346_ok(x) and x not in good:
            good.append(x)
    doubt = [x for x in doubt if x not in good]
    f["containers"] = good + doubt
    f["containers_doubt"] = doubt
    if doubt:
        checks.append({"field": "containers", "text": "柜号 %s 的校验位对不上，可能认错了一位，请对照原件" % "、".join(doubt[:3])})
    # 提单号：OCR 把数字段里的 O 认成字母
    bl = (f.get("bl_no") or "").upper().replace(" ", "")
    m = re.fullmatch(r"([A-Z]{2,6})([0-9OIL]{5,})", bl)
    if m:
        bl = m.group(1) + "".join(TO_DIGIT.get(ch, ch) for ch in m.group(2))
    f["bl_no"] = bl
    nm = _bl_from_name(name)
    if nm and bl and nm != bl and nm not in up.replace(" ", ""):
        checks.append({"field": "bl_no", "text": "文件名里的提单号是 %s，单据上认出的是 %s" % (nm, bl), "alt": nm})
    elif nm and not bl:
        f["bl_no"] = nm
        conf["bl_no"] = "name"
        checks.append({"field": "bl_no", "text": "单据上没认出提单号，用的是文件名里的 %s" % nm})
    # 船名：不能是公司名、抬头字样、手机号/邮箱
    v = (f.get("vessel") or "").upper()
    if v and _is_bad_vessel_cand(v):
        checks.append({"field": "vessel", "text": "认出的船名「%s」像是抬头、公司名或联系方式，已清空，请填写" % f["vessel"]})
        f["vessel"] = ""
    if f.get("voyage") and not _is_valid_voyage(f["voyage"]):
        checks.append({"field": "voyage", "text": "航次「%s」格式异常（可能误认了手机号或非航次字符），已清空" % f["voyage"]})
        f["voyage"] = ""
    # 港口：出口业务，起运港应该在中国
    pol, pod = f.get("pol") or "", f.get("pod") or ""
    if pol and pod and pol in earth.PORTS and pod in earth.PORTS:
        if earth.PORTS[pol][2] != "中国" and earth.PORTS[pod][2] == "中国":
            f["pol"], f["pod"] = pod, pol
            checks.append({"field": "pol", "text": "起运港和目的港像是写反了（起运港不在中国），已对调"})
        elif pol == pod:
            checks.append({"field": "pod", "text": "起运港和目的港是同一个港口，请核对"})
    if conf.get("pod") == "guess":
        checks.append({"field": "pod", "text": "没在「Port of Discharge」那一格认出目的港，是从全文里找的，请核对"})
    if conf.get("pol") == "guess":
        checks.append({"field": "pol", "text": "没在「Port of Loading」那一格认出起运港，是从全文里找的，请核对"})
    # 日期：合理范围、来源
    d = f.get("onboard_date") or ""
    if d:
        try:
            dd = date.fromisoformat(d)
            if dd > date.today() + timedelta(days=45) or dd < date.today() - timedelta(days=1100):
                checks.append({"field": "onboard_date", "text": "开船日期 %s 不太合理，请核对" % d})
        except ValueError:
            f["onboard_date"] = ""
    if conf.get("onboard_date") == "issue":
        checks.append({"field": "onboard_date", "text": "没找到「Shipped on Board」装船日期，用的是签发日期"})
    elif conf.get("onboard_date") == "guess":
        checks.append({"field": "onboard_date", "text": "没找到装船日期和签发日期，用的是单据上最晚的一个日期，请核对"})
    f["checks"] = checks
    f["conf"] = conf
    return f


def _bl_from_name(name: str) -> str:
    clean = Path(str(name or "")).name
    # 剥离保存原件时自动添加的 14 位时间戳前缀（如 20261222163145_）及常见 YYYYMMDD 日期前缀
    clean = re.sub(r"^\d{14}[_\- ]+", "", clean)
    clean = re.sub(r"^20\d{6}[_\- ]+", "", clean)
    m = re.search(r"\b([A-Z]{3,10}\d[A-Z0-9]{5,14}|\d{10,14})\b", clean.upper().replace("_", " "))
    return m.group(1) if m else ""


def recognize(text: str, name: str = "", use_ai=True) -> dict:
    if not looks_like_bl(text) and not re.search(r"(?i)\b(bl|b-l|bill|lading|提单)\b", name or ""):
        return {"bl_no": "", "vessel": "", "not_bl": True}
    f = verify(parse_bl(text), text, name)
    unsure = {x["field"] for x in f.get("checks") or []}
    if use_ai and (missing(f) or not f["bl_no"] or unsure & {"vessel", "pol", "pod", "onboard_date", "bl_no"}):
        before = {k: f.get(k) for k in ("bl_no", "vessel", "voyage", "pol", "pod", "onboard_date")}
        g = ai_fill(text, {k: v for k, v in f.items() if k not in unsure or k in ("containers",)}, full=True)
        if g.get("ai"):
            alts = {}
            for k, v in before.items():
                av = g.get(k) or ""
                if v and av and av != v:
                    if k in unsure:
                        alts[k] = v              # 拿不准的字段用 AI 的，把规则认的留作备选
                    else:
                        alts[k] = av             # 规则有把握的保留，AI 的留作备选
                        g[k] = v
            g["alts"] = alts
            g = verify(g, text, name)
            g["checks"] = [x for x in g["checks"] if x["field"] not in unsure or x["field"] in alts] + \
                [{"field": k, "text": "规则认的是「%s」，AI 认的是「%s」，用了%s，请核对" % (before[k] if k in unsure else g[k], g[k] if k in unsure else alts[k], "AI 的" if k in unsure else "规则的"), "alt": alts[k]}
                 for k in alts]
            f = g
    if not f.get("bl_no"):
        f["bl_no"] = _bl_from_name(name)
    return f


def from_file(c, file_id: int, *, use_ai=False) -> dict:
    """文档中心里的一份提单 → 跟踪（后台同步用，不调 AI，不联网）。"""
    import filing
    r = c.execute("SELECT * FROM file_index WHERE id=?", (file_id,)).fetchone()
    if not r:
        return {"ok": False, "message": "找不到这份文件"}
    p = filing.abs_path(r["rel_path"])
    text = read_file_text(Path(p)) if p and Path(p).exists() else ""
    f = recognize(text, r["rel_path"], use_ai=use_ai)
    if not (f.get("bl_no") or f.get("vessel")):
        return {"ok": False, "message": "没认出提单内容"}
    res = upsert(c, f, customer_id=r["customer_id"], file_id=file_id, src="ai" if f.get("ai") else "rule")
    res.update(fields=f, missing=missing(f))
    return res


def from_file_nolock(locked_db, file_id: int) -> dict:
    """在文档中心点「跟踪这票货」：读文件、OCR、AI 都在锁外做。"""
    import filing
    with locked_db() as c:
        r = c.execute("SELECT * FROM file_index WHERE id=?", (file_id,)).fetchone()
        r = dict(r) if r else None
    if not r:
        return {"ok": False, "message": "找不到这份文件"}
    p = filing.abs_path(r["rel_path"])
    if not p or not Path(p).exists():
        return {"ok": False, "message": "文件不在了，可能被移走或改名"}
    b = Path(p).read_bytes()
    sha, nm = _sha1(b), Path(p).name
    with locked_db() as c:
        ensure(c)
        dup = find_dup_file(c, sha)
    if dup:
        # 在文档中心点的是「跟踪这票货」，已经在跟踪就直接带你去看那票，不算出错
        return {"ok": True, "id": dup["track_id"], "created": False, "duplicate": "file", "track_id": dup["track_id"], "missing": [],
                "message": "这份提单 %s 已经在跟踪（提单号 %s），不用再建" % (dup["created_at"][:10], dup["bl_no"] or "—")}
    text = read_file_text(Path(p))
    f = recognize(text, r["rel_path"])
    if not (f.get("bl_no") or f.get("vessel")):
        return {"ok": False, "message": "没认出这是提单（找不到提单号和船名）", "fields": f}
    with locked_db() as c:
        same = c.execute("SELECT id FROM ship_tracks WHERE bl_no=? AND deleted=0", (f.get("bl_no") or "",)).fetchone() if f.get("bl_no") else None
        res = upsert(c, f, customer_id=r["customer_id"], file_id=file_id, src="ai" if f.get("ai") else "rule")
        _record(c, track_id=res["id"], customer_id=r["customer_id"], file_id=file_id, file_name=nm, sha1=sha, size=len(b),
                bl_no=f.get("bl_no") or "", kind=doc_kind(text, nm), status="version" if same else "ok", source="folder",
                message="在文档中心点了「跟踪这票货」")
        c.commit()
    res.update(fields=f, missing=missing(f), checks=f.get("checks") or [])
    return res


KIND_LABEL = {"draft": "草本", "original": "正本", "telex": "电放", "seaway": "海运单", "copy": "副本", "": "提单"}


def doc_kind(text: str, name: str) -> str:
    """这份提单是草本、正本、电放还是副本（看文件名和单据上的字）。"""
    s = ((name or "") + " " + (text or "")[:4000]).upper()
    if re.search(r"DRAFT|草本|草稿|确认件", s):
        return "draft"
    if re.search(r"TELEX\s*RELEASE|SURRENDER|电放", s):
        return "telex"
    if re.search(r"SEA\s*WAY\s*BILL|SEAWAY", s):
        return "seaway"
    if re.search(r"NON[- ]?NEGOTIABLE|\bCOPY\b|副本", s):
        return "copy"
    if re.search(r"\bORIGINAL\b|正本|FINAL", s):
        return "original"
    return ""


def _sha1(b: bytes) -> str:
    import hashlib
    return hashlib.sha1(b).hexdigest()


def _record(c, **kw) -> int:
    kw.setdefault("created_at", now_str())
    cols = list(kw)
    cur = c.execute("INSERT INTO ship_uploads(" + ",".join(cols) + ") VALUES (" + ",".join("?" * len(cols)) + ")", list(kw.values()))
    return cur.lastrowid


def find_dup_file(c, sha: str):
    """同一个文件（内容完全一样）以前传过、而且那条跟踪还在 → 返回那次记录。"""
    return c.execute("SELECT u.*, t.vessel, t.voyage, t.status AS tstatus FROM ship_uploads u JOIN ship_tracks t ON t.id=u.track_id "
                     "WHERE u.sha1=? AND u.status IN ('ok','version') AND t.deleted=0 ORDER BY u.id LIMIT 1", (sha,)).fetchone()


DIFF_FIELDS = (("vessel", "船名"), ("voyage", "航次"), ("pol", "起运港"), ("pod", "目的港"), ("onboard_date", "开船日期"))


def _diffs(row, f) -> list:
    out = []
    for k, lab in DIFF_FIELDS:
        a, b = (row[k] or ""), (f.get(k) or "")
        if a and b and a != b:
            show = (lambda x: _pname(x) if k in ("pol", "pod") else x)
            out.append({"field": k, "label": lab, "old": a, "new": b, "old_show": show(a), "new_show": show(b)})
    return out


def from_upload(locked_db, p: dict) -> dict:
    """「上传提单」：先查重，再认，建跟踪或并进已有的那票；原件存进客户文件夹（关联了的话）和 data/bl。"""
    from core import BASE
    name = re.sub(r"[\\/:*?\"<>|]+", "-", str(p.get("file_name") or "bl.pdf"))
    try:
        raw = base64.b64decode(p.get("data_base64") or "")
    except Exception:
        return {"ok": False, "message": "文件读取失败"}
    if not raw:
        return {"ok": False, "message": "文件是空的"}
    sha = _sha1(raw)
    cid = int(p.get("customer_id") or 0)
    with locked_db() as c:
        ensure(c)
        dup = find_dup_file(c, sha)
        if dup and not p.get("force"):
            _record(c, track_id=dup["track_id"], customer_id=cid or None, file_name=name, sha1=sha, size=len(raw),
                    bl_no=dup["bl_no"], status="dup_file", message="同一份文件重复上传，已拦下")
            c.commit()
            return {"ok": False, "duplicate": "file", "track_id": dup["track_id"], "first_at": dup["created_at"],
                    "first_name": dup["file_name"],
                    "message": "这份提单 %s 已经上传过（当时的文件名：%s，提单号 %s），没有重复添加" % (
                        dup["created_at"][:16], dup["file_name"], dup["bl_no"] or "—")}
    folder = BASE / "data" / "bl"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (datetime.now().strftime("%Y%m%d%H%M%S_") + name)
    path.write_bytes(raw)
    text = read_file_text(path)
    f = recognize(text, name, use_ai=p.get("use_ai", True))
    kind = doc_kind(text, name)
    if not (f.get("bl_no") or f.get("vessel")):
        with locked_db() as c:
            _record(c, customer_id=cid or None, file_name=name, saved=path.name, sha1=sha, size=len(raw), status="failed",
                    kind=kind, message="没认出提单号和船名")
            c.commit()
        return {"ok": False, "message": ("这份文件看着不像提单（没找到 Bill of Lading / B/L / Port of Loading 这些字）" if f.get("not_bl") else
                "没认出提单号和船名") + "。扫描件要能 OCR；也可以点「手动填写」。",
                "fields": f, "text_len": len(text)}
    fid = None
    with locked_db() as c:
        same = c.execute("SELECT * FROM ship_tracks WHERE bl_no=? AND deleted=0", (f.get("bl_no") or "",)).fetchone() if f.get("bl_no") else None
        diffs = _diffs(same, f) if same else []
        if not cid and same and same["customer_id"]:
            cid = same["customer_id"]
        if cid:
            try:
                import filing
                cu = c.execute("SELECT folder FROM customers WHERE id=?", (cid,)).fetchone()
                if cu and cu["folder"] and filing._root():
                    r = filing.upload(c, {"customer_id": cid, "project_id": p.get("project_id"), "doc_type": "BL",
                                          "file_name": name, "data_base64": p.get("data_base64"), "keep_name": True})
                    fid = r.get("id") or r.get("file_id")
            except Exception as e:
                log("WARN", "提单存进客户文件夹失败：%s" % e)
        res = upsert(c, f, customer_id=cid or None, file_id=fid, batch_id=int(p.get("batch_id") or 0) or None,
                     contract_id=int(p.get("contract_id") or 0) or None, src="ai" if f.get("ai") else "rule")
        c.execute("UPDATE ship_tracks SET src_file=CASE WHEN COALESCE(src_file,'')='' THEN ? ELSE src_file END WHERE id=?",
                  (path.name, res["id"]))
        n_files = c.execute("SELECT COUNT(*) FROM ship_uploads WHERE track_id=? AND status IN ('ok','version')", (res["id"],)).fetchone()[0]
        _record(c, track_id=res["id"], customer_id=cid or None, file_id=fid, file_name=name, saved=path.name, sha1=sha,
                size=len(raw), bl_no=f.get("bl_no") or "", kind=kind, status="version" if same else "ok",
                message=("同一提单号的另一份文件（%s）" % KIND_LABEL.get(kind, "提单")) if same else "新建跟踪")
        c.commit()
    res.update(fields=f, missing=missing(f), saved=path.name, in_folder=bool(fid), kind=kind, kind_label=KIND_LABEL.get(kind, "提单"),
               checks=f.get("checks") or [], alts=f.get("alts") or {})
    if same:
        res.update(duplicate="bl", diffs=diffs, files=n_files + 1,
                   message="提单号 %s 已经在跟踪，这份记作它的「%s」（共 %d 份文件）%s" % (
                       f["bl_no"], KIND_LABEL.get(kind, "提单"), n_files + 1, "，和已存的有 %d 处不一样" % len(diffs) if diffs else "，内容一致"))
    else:
        res["message"] = "已开始跟踪" + ("，有 %d 处请核对" % len(res["checks"]) if res["checks"] else "")
    return res


def manual(c, p: dict) -> dict:
    """没有提单文件，手动填一票。"""
    f = {k: str(p.get(k) or "").strip() for k in ("bl_no", "carrier", "vessel", "voyage", "pol", "pod", "onboard_date")}
    f["containers"] = [x for x in re.split(r"[\s,;，]+", str(p.get("containers") or "").upper()) if x]
    if not (f["bl_no"] or f["vessel"]):
        return {"ok": False, "message": "至少填提单号或船名"}
    for k in ("pol", "pod"):
        if f[k] and f[k] not in earth.PORTS:
            return {"ok": False, "message": "不认识的港口代码：%s" % f[k]}
    return upsert(c, f, customer_id=int(p.get("customer_id") or 0) or None,
                  contract_id=int(p.get("contract_id") or 0) or None, src="manual")


def save(c, p: dict) -> dict:
    """确认框里改过的字段。"""
    ensure(c)
    tid = int(p.get("id") or 0)
    row = c.execute("SELECT * FROM ship_tracks WHERE id=? AND deleted=0", (tid,)).fetchone()
    if not row:
        return {"ok": False, "message": "找不到这条跟踪"}
    sets = {}
    for k in ("bl_no", "carrier", "vessel", "voyage", "imo", "mmsi", "pol", "pod", "onboard_date", "containers", "note"):
        if k in p:
            v = str(p.get(k) or "").strip()
            if k in ("vessel", "voyage", "bl_no", "containers"):
                v = v.upper()
            if k in ("pol", "pod") and v and v not in earth.PORTS:
                return {"ok": False, "message": "不认识的港口代码：%s" % v}
            if k == "mmsi" and v and not re.fullmatch(r"\d{9}", v):
                return {"ok": False, "message": "MMSI 是 9 位数字（在船舶查询网站上能查到）"}
            if k == "onboard_date" and v and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
                return {"ok": False, "message": "开船日期写成 2026-09-28 这样"}
            sets[k] = v
    for k in ("customer_id", "contract_id", "batch_id"):
        if k in p:
            sets[k] = int(p.get(k) or 0) or None
    if sets:
        if "vessel" in sets and sets["vessel"] != row["vessel"] and "mmsi" not in sets:
            sets["mmsi"] = ""                # 换了船就重新认
        sets["updated_at"] = now_str()
        c.execute("UPDATE ship_tracks SET " + ",".join(k + "=?" for k in sets) + " WHERE id=?", list(sets.values()) + [tid])
        c.commit()
    _refresh_one(c, c.execute("SELECT * FROM ship_tracks WHERE id=?", (tid,)).fetchone())
    return {"ok": True, "message": "已保存，按新信息重新推算"}


def mark_arrived(c, p: dict) -> dict:
    tid = int(p.get("id") or 0)
    t = c.execute("SELECT * FROM ship_tracks WHERE id=? AND deleted=0", (tid,)).fetchone()
    if not t:
        return {"ok": False, "message": "找不到这条跟踪"}
    day = str(p.get("date") or date.today().isoformat())[:10]
    if p.get("undo"):
        c.execute("UPDATE ship_tracks SET status='sailing', arrived_at='', updated_at=? WHERE id=?", (now_str(), tid))
        if not _has_event(c, tid, "unarchived"):     # 你说还没到：以后不再自动归档
            c.execute("INSERT INTO ship_events(track_id, ts, kind, text) VALUES (?,?,?,?)", (tid, now_str(), "unarchived", ""))
        c.commit()
        return {"ok": True, "message": "已改回在途"}
    _arrive(c, t, day, "手动标记")
    c.commit()
    return {"ok": True, "message": "已标记到港"}


def delete(c, p: dict) -> dict:
    """删除跟踪：提单原件不动；这条跟踪自动建的、还没做的待办一并关掉。批量传 ids。"""
    ids = [int(x) for x in (p.get("ids") or [p.get("id")]) if x]
    n = 0
    for tid in ids:
        cur = c.execute("UPDATE ship_tracks SET deleted=1, updated_at=? WHERE id=? AND deleted=0", (now_str(), tid))
        if cur.rowcount:
            n += 1
            _close_todos(c, tid)
            r = c.execute("SELECT file_id FROM ship_tracks WHERE id=?", (tid,)).fetchone()
            if r and r["file_id"]:      # 文档中心里的同一份提单，后台不会再自动建回来
                c.execute("CREATE TABLE IF NOT EXISTS ship_files_seen (file_id INTEGER PRIMARY KEY, ts TEXT)")
                c.execute("INSERT OR REPLACE INTO ship_files_seen(file_id, ts) VALUES (?,?)", (r["file_id"], now_str()))
    c.commit()
    return {"ok": True, "deleted": n, "message": "已删除 %d 条跟踪，相关的待办也关掉了" % n if n > 1 else "已删除这条跟踪，相关的待办也关掉了"}


# ---------------------------------------------------------------- 事件与待办
def _has_event(c, tid, kind) -> bool:
    return bool(c.execute("SELECT 1 FROM ship_events WHERE track_id=? AND kind=?", (tid, kind)).fetchone())


def _event(c, tid, kind, text, todo=None) -> None:
    todo_id = None
    if todo:
        try:
            cur = c.execute("INSERT INTO todos(title, kind, priority, status, due_date, summary, detail, customer_id, auto, "
                            "batch_date, thread_key, created_at) VALUES (?,?,?,?,?,?,?,?,1,?,?,?)",
                            (todo["title"], "shipment", todo.get("priority", "normal"), "open", todo.get("due"),
                             todo.get("summary", ""), todo.get("detail", ""), todo.get("customer_id"),
                             date.today().isoformat(), "ship:%s:%s" % (tid, kind), now_str()))
            todo_id = cur.lastrowid
        except Exception as e:
            log("WARN", "建到港待办失败：%s" % e)
    c.execute("INSERT INTO ship_events(track_id, ts, kind, text, todo_id) VALUES (?,?,?,?,?)",
              (tid, now_str(), kind, text, todo_id))


def _label(c, t) -> str:
    cu = ""
    if t["customer_id"]:
        r = c.execute("SELECT company_name FROM customers WHERE id=?", (t["customer_id"],)).fetchone()
        cu = r["company_name"] if r else ""
    v = (t["vessel"] + " " + (t["voyage"] or "")).strip() or "（船名未填）"
    return "%s%s（提单 %s）" % (cu + " · " if cu else "", v, t["bl_no"] or "—")


def _pname(code):
    return earth.PORTS[code][0] if code in earth.PORTS else (code or "目的港")


def _arrive(c, t, day, how) -> None:
    c.execute("UPDATE ship_tracks SET status='arrived', arrived_at=?, progress=1, updated_at=? WHERE id=?", (day, now_str(), t["id"]))
    if not _has_event(c, t["id"], "arrived"):
        lab = _label(c, t)
        _event(c, t["id"], "arrived", "已到 %s（%s，%s）" % (_pname(t["pod"]), day, how),
               todo={"title": "货到%s：通知客户提货、寄正本单据、跟进尾款" % _pname(t["pod"]), "priority": "high",
                     "due": date.today().isoformat(), "customer_id": t["customer_id"],
                     "summary": lab, "detail": "到港 %s。提单 %s，柜号 %s。" % (day, t["bl_no"] or "—", t["containers"] or "—")})
    if t["contract_id"]:
        left = c.execute("SELECT COUNT(*) FROM ship_tracks WHERE contract_id=? AND deleted=0 AND status<>'arrived' AND id<>?",
                         (t["contract_id"], t["id"])).fetchone()[0]
        if not left:
            c.execute("UPDATE pay_contracts SET ship_status='arrived' WHERE id=? AND COALESCE(ship_status,'') IN ('','shipped','preparing','booked')",
                      (t["contract_id"],))


ARCHIVE_DAYS = 30            # 按估算过了预计到港一个月还没标到港 → 当作历史单据归档


def _close_todos(c, tid, kinds=None) -> int:
    """把这条跟踪自动建的、还没做的待办关掉。"""
    n = 0
    for r in c.execute("SELECT id, thread_key FROM todos WHERE thread_key LIKE ? AND status='open'", ("ship:%s:%%" % tid,)).fetchall():
        if kinds and r["thread_key"].split(":")[-1] not in kinds:
            continue
        c.execute("UPDATE todos SET status='done', completed_at=? WHERE id=?", (now_str(), r["id"]))
        n += 1
    return n


def _archive_old(c, t, eta) -> None:
    c.execute("UPDATE ship_tracks SET status='arrived', arrived_at=?, progress=1, updated_at=? WHERE id=?", (eta, now_str(), t["id"]))
    _close_todos(c, t["id"], ("due", "soon"))
    if not _has_event(c, t["id"], "archived"):
        _event(c, t["id"], "archived", "开船日期 %s，按航程 %s 前后就该到%s了，自动归档（只存档，不再提醒）。如果其实还没到，点「改回在途」"
               % (t["onboard_date"] or "?", eta, _pname(t["pod"])))


def _refresh_one(c, t, now: datetime | None = None) -> dict:
    """重算一条：更新进度、预计到港，按需要记事件、建待办。"""
    if not t or t["deleted"]:
        return {}
    now = now or datetime.now()
    s = settings()
    r = compute(c, t, now)
    if t["status"] == "arrived":
        return r
    lab = _label(c, t)
    tid = t["id"]
    # 开船
    if t["onboard_date"] and t["onboard_date"] <= now.date().isoformat() and not _has_event(c, tid, "departed"):
        _event(c, tid, "departed", "%s 从 %s 开船，开始跟踪" % (t["onboard_date"], _pname(t["pol"]) if t["pol"] else "起运港"))
    # 关键航道
    passed = set(filter(None, (t["passed"] or "").split(",")))
    newly = [g for g in (r.get("gates") or []) if g["passed"] and g["key"] not in passed and not _has_event(c, tid, "gate:" + g["key"])]
    first = not passed and len(newly) > 1          # 刚开始跟踪时已经过了好几个：合成一条，不刷屏
    for g in newly:
        passed.add(g["key"])
        if first:
            c.execute("INSERT INTO ship_events(track_id, ts, kind, text) VALUES (?,?,?,?)", (tid, now_str(), "gate:" + g["key"], ""))
        else:
            _event(c, tid, "gate:" + g["key"], "已过%s（%s）" % (g["name"], "AIS" if r["src"] != "est" else "估算"))
    if first:
        _event(c, tid, "gates", "开始跟踪时已过：" + "、".join(g["name"] for g in newly))
    passed |= {g["key"] for g in (r.get("gates") or []) if g["passed"]}
    # 到港：AIS 船位离目的港很近且几乎不动
    if r.get("fix_pos") and t["pod"] in earth.PORTS:
        P = earth.PORTS[t["pod"]]
        if earth._nm(tuple(r["fix_pos"]), (P[3], P[4])) <= ARRIVE_NM and (r.get("sog") or 0) < 1.5 and r.get("fix_age_h", 99) < 48:
            _arrive(c, t, (r.get("fix_at") or now_str())[:10], "AIS 船位")
            c.commit()
            return compute(c, c.execute("SELECT * FROM ship_tracks WHERE id=?", (tid,)).fetchone(), now)
    eta = r.get("eta") or ""
    if eta:
        try:
            ed = datetime.strptime(eta, "%Y-%m-%d").date()
        except ValueError:
            ed = None
        if ed:
            left = (ed - now.date()).days
            if left < -ARCHIVE_DAYS and r["src"] == "est" and not _has_event(c, tid, "unarchived"):
                # 很早以前的提单（比如补传的历史单据）：按航程早就到了，直接归档，不再提醒
                _archive_old(c, t, eta)
                c.commit()
                return compute(c, c.execute("SELECT * FROM ship_tracks WHERE id=?", (tid,)).fetchone(), now)
            if 0 <= left <= int(s.get("soon_days") or 3) and not _has_event(c, tid, "soon"):
                _event(c, tid, "soon", "预计 %s 到 %s，还有 %d 天" % (eta, _pname(t["pod"]), left),
                       todo={"title": "货 %d 天后到%s：提醒客户准备清关、安排提货" % (left, _pname(t["pod"])),
                             "due": (ed - timedelta(days=1)).isoformat(), "customer_id": t["customer_id"], "summary": lab,
                             "detail": "预计到港 %s（%s）。" % (eta, "AIS 推算" if r["src"] != "est" else "按开船日期估算")})
            if left < 0 and not _has_event(c, tid, "due"):
                _event(c, tid, "due", "按估算 %s 应已到 %s，请向船公司或货代确认后点「标记到港」" % (eta, _pname(t["pod"])),
                       todo={"title": "确认货到%s了没有" % _pname(t["pod"]), "due": now.date().isoformat(),
                             "customer_id": t["customer_id"], "summary": lab,
                             "detail": "预计到港 %s 已过。查到了就在「客户地图 → 在途货」里标记到港。" % eta})
        if t["eta"] and ed:
            try:
                old = datetime.strptime(t["eta"], "%Y-%m-%d").date()
                if (ed - old).days >= 2:
                    _event(c, tid, "eta:" + eta, "预计到港从 %s 推迟到 %s" % (t["eta"], eta))
            except ValueError:
                pass
    pos = r.get("pos") or [None, None]
    c.execute("UPDATE ship_tracks SET progress=?, eta=?, eta_first=CASE WHEN COALESCE(eta_first,'')='' THEN ? ELSE eta_first END, "
              "last_src=?, passed=?, last_lat=COALESCE(?, last_lat), last_lng=COALESCE(?, last_lng) WHERE id=?",
              (r["progress"], eta, eta, r["src"], ",".join(sorted(passed)), pos[0], pos[1], tid))
    if t["contract_id"] and eta:
        # 合同页的「预计到港」跟着走（一份合同多票货时取最晚的那票）
        last = c.execute("SELECT MAX(eta) FROM ship_tracks WHERE contract_id=? AND deleted=0 AND status='sailing'",
                         (t["contract_id"],)).fetchone()[0]
        c.execute("UPDATE pay_contracts SET eta=? WHERE id=?", (last or eta, t["contract_id"]))
    c.commit()
    return r


# ---------------------------------------------------------------- 自动发现
def sync_sources(c, files=True) -> int:
    """把已有的提单（文档中心里认成 BL 的文件、出运批次里填了提单号的）都纳入跟踪。"""
    ensure(c)
    n = 0
    since = (date.today() - timedelta(days=120)).isoformat()
    try:
        for r in c.execute("SELECT b.id, b.bl_no, b.vessel_voyage, b.bl_date, b.containers, pc.id AS cid, pc.customer_id "
                           "FROM pay_batches b JOIN pay_contracts pc ON pc.id=b.contract_id "
                           "WHERE COALESCE(b.deleted_at,'')='' AND COALESCE(b.bl_no,'')<>'' AND COALESCE(b.bl_date,'')>=?", (since,)).fetchall():
            if c.execute("SELECT 1 FROM ship_tracks WHERE (bl_no=? OR batch_id=?)", (r["bl_no"].upper(), r["id"])).fetchone():
                continue
            name, voy = _split_vessel(r["vessel_voyage"] or "")
            upsert(c, {"bl_no": r["bl_no"], "vessel": name, "voyage": voy, "onboard_date": r["bl_date"][:10],
                       "containers": str(r["containers"] or "")}, customer_id=r["customer_id"], batch_id=r["id"],
                   contract_id=r["cid"], src="batch")
            n += 1
    except Exception as e:
        log("WARN", "从出运批次同步提单失败：%s" % e)
    # 合同里已经标了「已到港 / 已交付」的，跟踪也跟着结束
    for t in c.execute("SELECT t.* FROM ship_tracks t JOIN pay_contracts pc ON pc.id=t.contract_id WHERE t.deleted=0 "
                       "AND t.status='sailing' AND COALESCE(pc.ship_status,'') IN ('arrived','delivered')").fetchall():
        c.execute("UPDATE ship_tracks SET status='arrived', arrived_at=?, progress=1, updated_at=? WHERE id=?",
                  (date.today().isoformat(), now_str(), t["id"]))
        if not _has_event(c, t["id"], "arrived"):
            _event(c, t["id"], "arrived", "合同里标了已到港")
    c.commit()
    return n


def pending_files(c) -> list:
    """文档中心里新出现、还没认过的提单（只认一次，认不出来也不反复试）。"""
    c.execute("CREATE TABLE IF NOT EXISTS ship_files_seen (file_id INTEGER PRIMARY KEY, ts TEXT)")
    since = (date.today() - timedelta(days=120)).strftime("%Y%m%d")
    try:
        return [dict(r) for r in c.execute(
            "SELECT id, rel_path, customer_id FROM file_index WHERE doc_type='BL' AND COALESCE(missing,0)=0 "
            "AND lower(COALESCE(ext,'')) IN ('pdf','jpg','jpeg','png','tif','tiff','bmp','webp','txt') "
            "AND COALESCE(dup_of,0)=0 AND REPLACE(COALESCE(doc_date,''),'-','')>=? "
            "AND id NOT IN (SELECT COALESCE(file_id,0) FROM ship_tracks) AND id NOT IN (SELECT file_id FROM ship_files_seen) "
            "ORDER BY doc_date DESC LIMIT 10", (since,))]
    except Exception:
        return []


def sync_files(locked_db) -> int:
    """在锁外读文件、OCR、AI，认出来再进库。"""
    import filing
    with locked_db() as c:
        ensure(c)
        rows = pending_files(c)
    n = 0
    for r in rows:
        f, sha, size, text = {}, "", 0, ""
        try:
            p = filing.abs_path(r["rel_path"])
            if p and Path(p).exists():
                b = Path(p).read_bytes()
                sha, size = _sha1(b), len(b)
                with locked_db() as c:
                    dup = find_dup_file(c, sha)
                if not dup:
                    text = read_file_text(Path(p))
                    f = recognize(text, r["rel_path"])
        except Exception as e:
            log("WARN", "认提单失败 %s：%s" % (r["rel_path"], e))
            dup = None
        with locked_db() as c:
            c.execute("INSERT OR REPLACE INTO ship_files_seen(file_id, ts) VALUES (?,?)", (r["id"], now_str()))
            nm = Path(r["rel_path"]).name
            if sha and dup:
                _record(c, track_id=dup["track_id"], customer_id=r["customer_id"], file_id=r["id"], file_name=nm, sha1=sha,
                        size=size, bl_no=dup["bl_no"], status="dup_file", source="folder", message="文档中心里有一份一模一样的")
            elif f.get("bl_no") or f.get("vessel"):
                same = c.execute("SELECT id FROM ship_tracks WHERE bl_no=? AND deleted=0", (f.get("bl_no") or "",)).fetchone() if f.get("bl_no") else None
                res = upsert(c, f, customer_id=r["customer_id"], file_id=r["id"], src="ai" if f.get("ai") else "rule")
                kind = doc_kind(text, nm)
                _record(c, track_id=res["id"], customer_id=r["customer_id"], file_id=r["id"], file_name=nm, sha1=sha, size=size,
                        bl_no=f.get("bl_no") or "", kind=kind, status="version" if same else "ok", source="folder",
                        message="文档中心自动认出")
                n += 1 if res.get("created") else 0
            c.commit()
    return n
    try:
        rows = c.execute("SELECT id FROM file_index WHERE doc_type='BL' AND COALESCE(missing,0)=0 AND COALESCE(dup_of,0)=0 "
                         "AND COALESCE(doc_date,'')>=? AND id NOT IN (SELECT COALESCE(file_id,0) FROM ship_tracks)", (since,)).fetchall()
        for r in rows[:20]:
            res = from_file(c, r["id"], use_ai=False)
            n += 1 if res.get("created") else 0
    except Exception as e:
        log("WARN", "从文档中心同步提单失败：%s" % e)
    return n


# ---------------------------------------------------------------- AIS（aisstream.io）
class _WS:
    """最小的 WebSocket 客户端（只够连 aisstream：发一条订阅、收文本消息）。不依赖第三方库。"""

    def __init__(self, url: str, timeout=20):
        u = urlparse(url)
        port = u.port or (443 if u.scheme == "wss" else 80)
        raw = socket.create_connection((u.hostname, port), timeout=timeout)
        if u.scheme == "wss":
            ctx = ssl.create_default_context()
            raw = ctx.wrap_socket(raw, server_hostname=u.hostname)
        self.s = raw
        key = base64.b64encode(os.urandom(16)).decode()
        req = ("GET %s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n") % (u.path or "/", u.hostname, key)
        self.s.sendall(req.encode())
        head = b""
        while b"\r\n\r\n" not in head:
            ch = self.s.recv(1)
            if not ch:
                raise ConnectionError("连接被关闭")
            head += ch
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise ConnectionError("服务器拒绝连接：" + head.split(b"\r\n")[0].decode("latin1"))
        self.buf = b""

    def send(self, text: str) -> None:
        data = text.encode()
        mask = os.urandom(4)
        n = len(data)
        hdr = bytes([0x81])
        if n < 126:
            hdr += bytes([0x80 | n])
        elif n < 65536:
            hdr += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            hdr += bytes([0x80 | 127]) + struct.pack(">Q", n)
        self.s.sendall(hdr + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def _read(self, n):
        while len(self.buf) < n:
            ch = self.s.recv(65536)
            if not ch:
                raise ConnectionError("连接被关闭")
            self.buf += ch
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def recv(self):
        """返回一条完整消息的文字；遇到 ping 自动回 pong。"""
        parts = b""
        while True:
            b1, b2 = self._read(2)
            op, n = b1 & 0x0F, b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            mask = self._read(4) if b2 & 0x80 else None
            data = self._read(n)
            if mask:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            if op == 0x9:                    # ping
                self.s.sendall(bytes([0x8A, len(data)]) + data[:125])
                continue
            if op == 0x8:
                raise ConnectionError("服务器关闭连接")
            parts += data
            if b1 & 0x80:
                return parts.decode("utf-8", "replace")

    def close(self):
        try:
            self.s.close()
        except Exception:
            pass


def _norm_name(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


def ais_session(key: str, *, mmsi=None, boxes=None, types=None, seconds=90, url=None, on_msg=None) -> int:
    """连 aisstream 收一段时间的消息，逐条交给 on_msg。返回收到的条数。"""
    sub = {"APIKey": key, "BoundingBoxes": boxes or [[[-90, -180], [90, 180]]]}
    if mmsi:
        sub["FiltersShipMMSI"] = [str(x) for x in mmsi][:50]
    if types:
        sub["FilterMessageTypes"] = types
    ws = _WS(url or AIS_URL)
    n = 0
    try:
        ws.send(json.dumps(sub))
        ws.s.settimeout(min(30, seconds))
        end = time.time() + seconds
        while time.time() < end:
            try:
                msg = ws.recv()
            except socket.timeout:
                continue
            try:
                j = json.loads(msg)
            except Exception:
                continue
            if isinstance(j, dict) and j.get("error"):
                raise PermissionError(str(j["error"]))
            n += 1
            if on_msg:
                on_msg(j)
    finally:
        ws.close()
    return n


def _ais_eta(e) -> str:
    try:
        if not e or not e.get("Month") or not e.get("Day"):
            return ""
        y = date.today().year
        d = date(y, int(e["Month"]), int(e["Day"]))
        if d < date.today() - timedelta(days=60):
            d = date(y + 1, d.month, d.day)
        return d.isoformat()
    except (ValueError, TypeError):
        return ""


def poll_ais(locked_db, *, url=None, id_seconds=400, pos_seconds=90) -> dict:
    """拉一次 AIS：先认船（缺 MMSI 的），再收船位。网络操作不占数据库锁。"""
    key = settings().get("ais_key") or ""
    if not key:
        return {"ok": False, "message": "没填 aisstream 密钥，船位用估算"}
    with locked_db() as c:
        ensure(c)
        rows = [dict(r) for r in c.execute("SELECT * FROM ship_tracks WHERE deleted=0 AND status='sailing'")]
        est = {r["id"]: compute(c, r) for r in rows}
    got = {"identified": 0, "fixes": 0}
    # 1) 认船：在估算位置附近（±3°）收静态资料，按船名或 IMO 对上
    need = [r for r in rows if not r["mmsi"] and (r["vessel"] or r["imo"]) and est[r["id"]].get("pos")]
    if need:
        boxes, want = [], {}
        for r in need[:10]:
            la, lo = est[r["id"]]["pos"]
            boxes.append([[max(-90, la - 3), max(-180, lo - 3)], [min(90, la + 3), min(180, lo + 3)]])
            want[r["id"]] = (_norm_name(r["vessel"]), r["imo"])
        found = {}

        def on_static(j):
            if j.get("MessageType") != "ShipStaticData":
                return
            sd = (j.get("Message") or {}).get("ShipStaticData") or {}
            md = j.get("MetaData") or {}
            name = _norm_name(sd.get("Name") or md.get("ShipName"))
            imo = str(sd.get("ImoNumber") or "")
            for tid, (vn, vimo) in want.items():
                if tid in found:
                    continue
                if (vimo and imo == vimo) or (vn and name == vn):
                    found[tid] = {"mmsi": str(md.get("MMSI") or sd.get("UserID") or ""), "imo": imo if imo != "0" else "",
                                  "dest": str(sd.get("Destination") or "").strip(), "eta": _ais_eta(sd.get("Eta"))}
            if len(found) == len(want):
                raise StopIteration
        try:
            ais_session(key, boxes=boxes, types=["ShipStaticData"], seconds=id_seconds, url=url, on_msg=on_static)
        except StopIteration:
            pass
        except PermissionError as e:
            return {"ok": False, "message": "aisstream 拒绝了密钥：%s" % e}
        except Exception as e:
            log("WARN", "AIS 认船失败：%s" % e)
        with locked_db() as c:
            for tid, v in found.items():
                if v["mmsi"]:
                    c.execute("UPDATE ship_tracks SET mmsi=?, imo=CASE WHEN COALESCE(imo,'')='' THEN ? ELSE imo END, ais_dest=?, ais_eta=? WHERE id=?",
                              (v["mmsi"], v["imo"], v["dest"][:40], v["eta"], tid))
                    _event(c, tid, "ais_id", "已在 AIS 上认出这条船（MMSI %s）%s" % (v["mmsi"], "，船报目的地 %s" % v["dest"] if v["dest"] else ""))
                    got["identified"] += 1
            c.commit()
            rows = [dict(r) for r in c.execute("SELECT * FROM ship_tracks WHERE deleted=0 AND status='sailing'")]
    # 2) 收船位
    by_mmsi = {r["mmsi"]: r["id"] for r in rows if r["mmsi"]}
    if by_mmsi:
        fixes = {}

        def on_pos(j):
            if j.get("MessageType") not in ("PositionReport", "StandardClassBPositionReport", "ShipStaticData"):
                return
            md = j.get("MetaData") or {}
            m = str(md.get("MMSI") or "")
            if m not in by_mmsi:
                return
            if j["MessageType"] == "ShipStaticData":
                sd = (j.get("Message") or {}).get("ShipStaticData") or {}
                fixes.setdefault(("static", m), {"dest": str(sd.get("Destination") or "").strip(), "eta": _ais_eta(sd.get("Eta"))})
                return
            pr = (j.get("Message") or {}).get(j["MessageType"]) or {}
            lat = next((v for v in (pr.get("Latitude"), md.get("Latitude"), md.get("latitude")) if v is not None), None)
            lng = next((v for v in (pr.get("Longitude"), md.get("Longitude"), md.get("longitude")) if v is not None), None)
            if lat is None or lng is None or abs(lat) > 90 or abs(lng) > 180:
                return
            ts = str(md.get("time_utc") or "")[:19].replace("T", " ")
            try:
                ts = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")
            except ValueError:
                ts = now_str()
            fixes[m] = (ts, float(lat), float(lng), float(pr.get("Sog") or 0), float(pr.get("Cog") or 0))
            if len([k for k in fixes if not isinstance(k, tuple)]) == len(by_mmsi):
                raise StopIteration
        try:
            ais_session(key, mmsi=list(by_mmsi), types=["PositionReport", "StandardClassBPositionReport", "ShipStaticData"],
                        seconds=pos_seconds, url=url, on_msg=on_pos)
        except StopIteration:
            pass
        except PermissionError as e:
            return {"ok": False, "message": "aisstream 拒绝了密钥：%s" % e}
        except Exception as e:
            log("WARN", "AIS 收船位失败：%s" % e)
        with locked_db() as c:
            for m, v in fixes.items():
                if isinstance(m, tuple):
                    c.execute("UPDATE ship_tracks SET ais_dest=?, ais_eta=? WHERE mmsi=? AND deleted=0", (v["dest"][:40], v["eta"], m[1]))
                    continue
                tid = by_mmsi[m]
                c.execute("INSERT INTO ship_fixes(track_id, ts, lat, lng, sog, cog, src) VALUES (?,?,?,?,?,?,'ais')", (tid,) + v)
                c.execute("UPDATE ship_tracks SET last_lat=?, last_lng=?, last_sog=?, last_fix_at=?, last_src='ais' WHERE id=?",
                          (v[1], v[2], v[3], v[0], tid))
                got["fixes"] += 1
            c.commit()
    return {"ok": True, "message": "认出 %d 条船，收到 %d 个船位" % (got["identified"], got["fixes"]), **got}


def add_fix(c, p: dict) -> dict:
    """手动补一个船位（从船公司网站或货代那里看到的）。"""
    tid = int(p.get("id") or 0)
    try:
        lat, lng = float(p.get("lat")), float(p.get("lng"))
    except (TypeError, ValueError):
        return {"ok": False, "message": "纬度、经度要填数字"}
    if abs(lat) > 90 or abs(lng) > 180:
        return {"ok": False, "message": "纬度、经度超出范围"}
    ts = str(p.get("ts") or now_str())[:19]
    c.execute("INSERT INTO ship_fixes(track_id, ts, lat, lng, sog, cog, src) VALUES (?,?,?,?,?,0,'manual')",
              (tid, ts, lat, lng, float(p.get("sog") or 0)))
    c.commit()
    _refresh_one(c, c.execute("SELECT * FROM ship_tracks WHERE id=?", (tid,)).fetchone())
    return {"ok": True, "message": "船位已记下"}


# ---------------------------------------------------------------- 日报
def report_text(c, day: str | None = None) -> str:
    day = day or date.today().isoformat()
    ensure(c)
    rows = c.execute("SELECT * FROM ship_tracks WHERE deleted=0 AND (status='sailing' OR arrived_at>=?) ORDER BY eta",
                     ((date.fromisoformat(day) - timedelta(days=3)).isoformat(),)).fetchall()
    sailing = [r for r in rows if r["status"] == "sailing"]
    arrived = [r for r in rows if r["status"] == "arrived"]
    lines = ["# 在途货日报 · %s" % day, ""]
    if not rows:
        lines.append("没有在海上的货。")
        return "\n".join(lines)
    lines.append("在途 %d 票，近 3 天到港 %d 票。" % (len(sailing), len(arrived)))
    since = (datetime.fromisoformat(day) - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
    for r in sailing:
        k = compute(c, r)
        left = ""
        if k.get("eta"):
            try:
                dd = (date.fromisoformat(k["eta"]) - date.fromisoformat(day)).days
                left = "，还有 %d 天" % dd if dd >= 0 else "，已超过 %d 天" % -dd
            except ValueError:
                pass
        src = {"ais": "AIS 实时", "ais_old": "AIS（%s 前）" % _age(k.get("fix_age_h")), "est": "估算"}.get(k["src"], "估算")
        gates = [g["name"] for g in (k.get("gates") or []) if g["passed"]]
        lines += ["", "## %s" % _label(c, r),
                  "- %s → %s，%s 开船，已走 %d%%（%s）" % (_pname(r["pol"]) if r["pol"] else "起运港", _pname(r["pod"]),
                                                    r["onboard_date"] or "?", round(k["progress"] * 100), src),
                  "- 预计到港 %s%s%s" % (k.get("eta") or "未知", left, "；船报 ETA %s" % r["ais_eta"] if r["ais_eta"] else "")]
        if gates:
            lines.append("- 已过：" + "、".join(gates))
        ev = c.execute("SELECT text FROM ship_events WHERE track_id=? AND ts>=? AND text<>'' AND kind NOT IN ('departed','gates') ORDER BY ts, id", (r["id"], since)).fetchall()
        for e in ev:
            lines.append("- 新动态：" + e["text"])
    for r in arrived:
        lines += ["", "## ✓ %s" % _label(c, r), "- %s 已到 %s" % (r["arrived_at"], _pname(r["pod"]))]
    return "\n".join(lines)


def _age(h):
    if h is None:
        return "?"
    return "%d 小时" % h if h < 48 else "%d 天" % (h // 24)


def build_report(locked_db, day: str | None = None, push: bool | None = None) -> dict:
    day = day or date.today().isoformat()
    with locked_db() as c:
        ensure(c)
        content = report_text(c, day)
        active = c.execute("SELECT COUNT(*) FROM ship_tracks WHERE deleted=0 AND status='sailing'").fetchone()[0]
        c.execute("INSERT INTO ship_reports(day, content, created_at) VALUES (?,?,?) "
                  "ON CONFLICT(day) DO UPDATE SET content=excluded.content, created_at=excluded.created_at", (day, content, now_str()))
        c.commit()
    pushed, note = False, ""
    s = settings()
    if (s.get("report_push") if push is None else push) and active:
        url = (load_config().get("todo", {}).get("webhook") or "").strip()
        if url:
            try:
                from todo import push_webhook
                pushed, note = push_webhook(url, content, day, {"in_transit": active})
            except Exception as e:
                note = str(e)
        else:
            note = "没填 Webhook，只存档不推送"
        with locked_db() as c:
            c.execute("UPDATE ship_reports SET pushed=?, note=? WHERE day=?", (1 if pushed else 0, note[:200], day))
            c.commit()
    return {"ok": True, "day": day, "content": content, "pushed": pushed, "note": note}


def get_report(c, day: str | None = None) -> dict:
    ensure(c)
    r = c.execute("SELECT * FROM ship_reports WHERE day=?", (day,)).fetchone() if day else \
        c.execute("SELECT * FROM ship_reports ORDER BY day DESC LIMIT 1").fetchone()
    days = [x[0] for x in c.execute("SELECT day FROM ship_reports ORDER BY day DESC LIMIT 30")]
    return {"ok": True, "report": dict(r) if r else None, "days": days}


# ---------------------------------------------------------------- 定时
def tick(locked_db, now: datetime | None = None, *, force_ais=False, ais_url=None) -> dict:
    """每小时一次：同步新提单 → （到点就）拉 AIS → 重算每条、记事件 → （到点就）出日报。"""
    if not _RUN.acquire(blocking=False):
        return {"ok": False, "message": "上一次检查还没结束"}
    try:
        _STATE["running"] = True
        now = now or datetime.now()
        s = settings()
        out = {"ok": True}
        with locked_db() as c:
            ensure(c)
            out["new"] = sync_sources(c, files=False)
        out["new"] += sync_files(locked_db)
        if s.get("ais_key"):
            last = load_config().get("tracking_state", {}).get("ais_at", "")
            due = force_ais or not last or (now - datetime.strptime(last, "%Y-%m-%d %H:%M:%S")).total_seconds() >= s["interval_hours"] * 3600
            if due:
                with locked_db() as c:
                    any_sailing = c.execute("SELECT 1 FROM ship_tracks WHERE deleted=0 AND status='sailing'").fetchone()
                if any_sailing:
                    out["ais"] = poll_ais(locked_db, url=ais_url)
                    cfg = load_config()
                    cfg.setdefault("tracking_state", {})["ais_at"] = now.strftime("%Y-%m-%d %H:%M:%S")
                    save_config(cfg)
        with locked_db() as c:
            for t in c.execute("SELECT * FROM ship_tracks WHERE deleted=0 AND status='sailing'").fetchall():
                _refresh_one(c, t, now)
            has = c.execute("SELECT 1 FROM ship_reports WHERE day=?", (now.date().isoformat(),)).fetchone()
        if not has and now.strftime("%H:%M") >= str(s.get("report_time") or "09:00"):
            out["report"] = build_report(locked_db, now.date().isoformat())["pushed"]
        _STATE.update(last=now.strftime("%Y-%m-%d %H:%M"), note=(out.get("ais") or {}).get("message", ""))
        return out
    except Exception as e:
        log("ERROR", "在途货检查出错：%s" % e)
        _STATE["note"] = str(e)[:120]
        return {"ok": False, "message": str(e)}
    finally:
        _STATE["running"] = False
        _RUN.release()


def scheduler(stop_event, locked_db) -> None:
    """后台线程：启动 2 分钟后跑一次，之后每小时一次。"""
    stop_event.wait(120)
    while not stop_event.is_set():
        if settings().get("enabled", True):
            tick(locked_db)
        stop_event.wait(3600)


# ---------------------------------------------------------------- 给地球和页面用
def list_tracks(c, include_done=True) -> dict:
    ensure(c)
    rows = c.execute("SELECT t.*, cu.company_name AS customer, pc.contract_no FROM ship_tracks t "
                     "LEFT JOIN customers cu ON cu.id=t.customer_id LEFT JOIN pay_contracts pc ON pc.id=t.contract_id "
                     "WHERE t.deleted=0 AND (t.status='sailing' OR ?) ORDER BY t.status DESC, t.eta",
                     (1 if include_done else 0,)).fetchall()
    items = []
    for r in rows:
        k = compute(c, r)
        ev = [dict(e) for e in c.execute("SELECT ts, kind, text FROM ship_events WHERE track_id=? AND text<>'' ORDER BY ts DESC, id DESC LIMIT 12", (r["id"],))]
        d = dict(r)
        d.update(k)
        d["pol_cn"], d["pod_cn"] = (_pname(r["pol"]) if r["pol"] else ""), (_pname(r["pod"]) if r["pod"] else "")
        d["events"] = ev
        d["missing"] = missing(dict(r))
        items.append(d)
    return {"ok": True, "items": items, "settings": public_settings()}


def handle_get(c, path: str, q: dict):
    if path == "/api/track":
        return list_tracks(c)
    if path == "/api/track/settings":
        return public_settings()
    if path == "/api/track/report":
        d = q.get("day")
        return get_report(c, (d[0] if isinstance(d, list) else d) or None)
    if path == "/api/track/routes":
        return {"ok": True, "ships": earth_ships(c)}
    if path == "/api/track/archive":
        return archive(c)
    if path == "/api/track/uploads":
        t = q.get("id")
        t = (t[0] if isinstance(t, list) else t) or 0
        return {"ok": True, "items": uploads(c, int(t) or None)}
    if path == "/api/track/ports":
        return {"ok": True, "ports": [{"code": k, "name": v[0], "en": v[1], "country": v[2]} for k, v in earth.PORTS.items()]}
    return None


def handle_post(c, path: str, p: dict):
    if path == "/api/track/settings":
        return save_settings(p)
    if path == "/api/track/save":
        return save(c, p)
    if path == "/api/track/manual":
        return manual(c, p)
    if path == "/api/track/arrived":
        return mark_arrived(c, p)
    if path == "/api/track/delete":
        return delete(c, p)
    if path == "/api/track/fix":
        return add_fix(c, p)
    return None


# 需要联网、不能占着数据库锁的接口（app.py 里单独处理）
NOLOCK = {"/api/track/refresh", "/api/track/report_now", "/api/track/upload", "/api/track/from_file", "/api/track/reparse"}


def handle_nolock(locked_db, path: str, p: dict):
    if path == "/api/track/refresh":
        r = tick(locked_db, force_ais=True)
        msg = (r.get("ais") or {}).get("message") or ("已重新推算" if r.get("ok") else r.get("message", ""))
        return {"ok": r.get("ok", False), "message": msg, **{k: v for k, v in r.items() if k != "message"}}
    if path == "/api/track/report_now":
        return build_report(locked_db, push=bool(p.get("push", True)))
    if path == "/api/track/upload":
        return from_upload(locked_db, p)
    if path == "/api/track/from_file":
        return from_file_nolock(locked_db, int(p.get("file_id") or 0))
    if path == "/api/track/reparse":
        return reparse(locked_db, int(p.get("id") or 0))
    return None


def earth_ships(c) -> list:
    """给地球用：所有没删的提单都画上（v6.1 起到港的也一直留在地图上，绿色显示）。"""
    ensure(c)
    try:
        sync_sources(c, files=False)
    except Exception:
        pass
    out = []
    today = date.today()
    nfiles = {r[0]: r[1] for r in c.execute("SELECT track_id, COUNT(*) FROM ship_uploads WHERE status IN ('ok','version') GROUP BY track_id")}
    for d in list_tracks(c)["items"]:
        if not d.get("pos"):
            if d["status"] == "arrived" and d.get("pod") in earth.PORTS:
                d["pos"] = list(earth.PORTS[d["pod"]][3:5]) if len(earth.PORTS[d["pod"]]) >= 5 else None
            if not d.get("pos"):
                continue
        try:
            el = (today - date.fromisoformat(d["onboard_date"][:10])).days if d.get("onboard_date") else 0
        except ValueError:
            el = 0
        batch_no = ""
        if d.get("batch_id"):
            r = c.execute("SELECT batch_no FROM pay_batches WHERE id=?", (d["batch_id"],)).fetchone()
            batch_no = r["batch_no"] if r else ""
        out.append({"id": d["id"], "batch_id": d.get("batch_id"), "contract_id": d.get("contract_id"),
                    "contract_no": d.get("contract_no") or "", "batch_no": batch_no, "customer": d.get("customer") or "",
                    "customer_id": d.get("customer_id"), "bl_no": d["bl_no"], "carrier": d["carrier"],
                    "vessel": d["vessel"], "voyage": d["voyage"], "mmsi": d["mmsi"], "imo": d["imo"],
                    "containers": d["containers"], "bl_date": d["onboard_date"], "days": d.get("days_total") or 0,
                    "elapsed": el, "progress": d.get("progress") or 0, "eta": d.get("eta") or "", "late": d.get("late"),
                    "dest": d.get("pod_cn") or "", "origin": d.get("pol_cn") or "", "pod": d["pod"], "pol": d["pol"],
                    "pos": d["pos"], "done": d.get("done") or [], "rest": d.get("rest") or [], "track": d.get("track") or [],
                    "src": d.get("src") or "est", "fix_at": d.get("fix_at") or "", "sog": d.get("sog"),
                    "status": d["status"], "arrived_at": d.get("arrived_at") or "", "ais_eta": d.get("ais_eta") or "",
                    "ais_dest": d.get("ais_dest") or "", "gates": d.get("gates") or [], "events": d.get("events") or [],
                    "missing": d.get("missing") or [], "remaining_nm": d.get("remaining_nm") or 0,
                    "has_file": bool(d.get("src_file") or d.get("file_id")), "file_id": d.get("file_id"),
                    "files": nfiles.get(d["id"], 1 if d.get("src_file") or d.get("file_id") else 0),
                    "created_at": d.get("created_at") or ""})
    return out


def uploads(c, tid: int | None = None, limit: int = 300) -> list:
    ensure(c)
    sql = ("SELECT u.*, cu.company_name AS customer FROM ship_uploads u LEFT JOIN customers cu ON cu.id=u.customer_id "
           + ("WHERE u.track_id=? " if tid else "") + "ORDER BY u.id DESC LIMIT ?")
    rows = c.execute(sql, ((tid, limit) if tid else (limit,))).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["kind_label"] = KIND_LABEL.get(d.get("kind") or "", "提单")
        d["status_label"] = {"ok": "新建跟踪", "version": "并入已有", "dup_file": "重复，已拦下", "failed": "没认出"}.get(d["status"], d["status"])
        out.append(d)
    return out


def archive(c) -> dict:
    """提单档案：按客户汇总所有提单（在途 + 到港），每票带上传过的文件。"""
    ensure(c)
    ships = earth_ships(c)
    have = {s["id"] for s in ships}
    # 没有坐标的（港口没认出）也要进档案
    for d in list_tracks(c)["items"]:
        if d["id"] not in have:
            ships.append({"id": d["id"], "customer": d.get("customer") or "", "customer_id": d.get("customer_id"),
                          "bl_no": d["bl_no"], "carrier": d["carrier"], "vessel": d["vessel"], "voyage": d["voyage"],
                          "bl_date": d["onboard_date"], "eta": d.get("eta") or "", "status": d["status"],
                          "arrived_at": d.get("arrived_at") or "", "origin": d.get("pol_cn") or "", "dest": d.get("pod_cn") or "",
                          "progress": d.get("progress") or 0, "containers": d["containers"], "missing": d.get("missing") or [],
                          "has_file": bool(d.get("src_file") or d.get("file_id")), "no_map": True, "contract_no": d.get("contract_no") or "",
                          "late": d.get("late")})
    files = {}
    for u in uploads(c, limit=5000):
        if u["track_id"] and u["status"] in ("ok", "version"):
            files.setdefault(u["track_id"], []).append(u)
    groups = {}
    for s in ships:
        key = s.get("customer_id") or 0
        g = groups.setdefault(key, {"customer_id": key or None, "customer": s.get("customer") or "未关联客户",
                                    "items": [], "sailing": 0, "arrived": 0, "containers": 0})
        s["uploads"] = sorted(files.get(s["id"], []), key=lambda u: u["id"])
        g["items"].append(s)
        g["sailing" if s["status"] == "sailing" else "arrived"] += 1
        ct = s.get("containers") or ""
        g["containers"] += len([x for x in (ct.split(",") if isinstance(ct, str) else ct) if x.strip()])
    out = sorted(groups.values(), key=lambda g: (g["customer_id"] is None, -g["sailing"], g["customer"]))
    for g in out:
        g["items"].sort(key=lambda s: (s["status"] != "sailing", s.get("eta") or "", s.get("bl_date") or ""))
    dups = c.execute("SELECT COUNT(*) FROM ship_uploads WHERE status='dup_file'").fetchone()[0]
    return {"ok": True, "groups": out, "total": len(ships), "dups_blocked": dups}


def upload_path(c, uid: int):
    from core import BASE
    r = c.execute("SELECT saved, file_id FROM ship_uploads WHERE id=?", (uid,)).fetchone()
    if not r:
        return None
    if r["saved"]:
        p = BASE / "data" / "bl" / Path(r["saved"]).name
        if p.exists():
            return p
    if r["file_id"]:
        try:
            import filing
            f = c.execute("SELECT rel_path FROM file_index WHERE id=?", (r["file_id"],)).fetchone()
            p = filing.abs_path(f["rel_path"]) if f else None
            if p and Path(p).exists():
                return Path(p)
        except Exception:
            pass
    return None


def src_path(c, tid: int):
    """这条跟踪的提单原件在哪。"""
    from core import BASE
    t = c.execute("SELECT file_id, src_file FROM ship_tracks WHERE id=?", (tid,)).fetchone()
    if not t:
        return None
    if t["src_file"]:
        p = BASE / "data" / "bl" / Path(t["src_file"]).name
        if p.exists():
            return p
    if t["file_id"]:
        try:
            import filing
            r = c.execute("SELECT rel_path FROM file_index WHERE id=?", (t["file_id"],)).fetchone()
            p = filing.abs_path(r["rel_path"]) if r else None
            if p and Path(p).exists():
                return Path(p)
        except Exception:
            pass
    return None


def reparse(locked_db, tid: int) -> dict:
    """重新识别：用规则 + AI 再读一遍原件，认出来的字段覆盖原来的（你手动改过的也会被覆盖，所以先确认）。"""
    with locked_db() as c:
        p = src_path(c, tid)
        row = c.execute("SELECT * FROM ship_tracks WHERE id=?", (tid,)).fetchone()
    if not row:
        return {"ok": False, "message": "找不到这条跟踪"}
    if not p:
        return {"ok": False, "message": "找不到提单原件（手动登记的没有原件）"}
    f = recognize(read_file_text(p), p.name)
    if not (f.get("bl_no") or f.get("vessel")):
        return {"ok": False, "message": "这次也没认出来，请直接在「改信息」里填"}
    f["bl_no"] = row["bl_no"] or f.get("bl_no")         # 提单号是这条跟踪的身份，不换
    with locked_db() as c:
        sets = {k: (",".join(v) if isinstance(v, list) else v) for k, v in f.items()
                if k in ("carrier", "vessel", "voyage", "imo", "pol", "pod", "pol_text", "pod_text", "onboard_date", "containers") and v}
        if sets:
            sets["updated_at"] = now_str()
            c.execute("UPDATE ship_tracks SET " + ",".join(k + "=?" for k in sets) + " WHERE id=?", list(sets.values()) + [tid])
            c.commit()
        _refresh_one(c, c.execute("SELECT * FROM ship_tracks WHERE id=?", (tid,)).fetchone())
    return {"ok": True, "fields": f, "missing": missing(f), "ai": bool(f.get("ai")),
            "message": "已重新识别%s" % ("（用了 AI）" if f.get("ai") else "")}
