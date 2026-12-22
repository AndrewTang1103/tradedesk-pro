# -*- coding: utf-8 -*-
"""v5.7 客户地图 · 地球视图（借鉴 God's Eye View 的 3D 地球做法，数据换成自己的客户和货）。

- 地球上标出每家客户（落在它的目的港，没有就落在国家中心），大小按合同额，颜色按收款状态。
- 从起运港到客户目的港画海运航线：按主要航道的转折点走（台湾海峡、新加坡、马六甲、
  曼德海峡、苏伊士、直布罗陀、好望角、太平洋……），不是直线穿过大陆。
- 已开船、还没到港的出运批次画在航线上：按提单日期和航程估算现在大概走到哪、预计哪天到。
  这是估算，不是 AIS 实时船位。
- 不用 God's Eye View 里禁止商用的数据（海底光缆、OpenSky 航班、Google 3D）。
"""
from __future__ import annotations

import json
import math
import re
from datetime import date, datetime, timedelta

from core import load_config, save_config
import geo

# 港口：代码 → (中文名, 英文名, 国家（与 geo.COUNTRIES 一致）, 纬度, 经度, 航线区)
PORTS = {
    # 起运港
    "CNTAO": ("青岛", "Qingdao", "中国", 36.07, 120.32, "cn"),
    "CNTSN": ("天津新港", "Tianjin Xingang", "中国", 38.97, 117.78, "cn"),
    "CNSHA": ("上海", "Shanghai", "中国", 30.62, 122.07, "cn"),
    "CNNGB": ("宁波", "Ningbo", "中国", 29.87, 121.88, "cn"),
    "CNLYG": ("连云港", "Lianyungang", "中国", 34.75, 119.45, "cn"),
    "CNXMN": ("厦门", "Xiamen", "中国", 24.45, 118.07, "cn"),
    "CNYTN": ("深圳盐田", "Shenzhen Yantian", "中国", 22.57, 114.27, "cn"),
    "CNNSA": ("广州南沙", "Guangzhou Nansha", "中国", 22.75, 113.62, "cn"),
    # 中东
    "SAJED": ("吉达", "Jeddah", "沙特", 21.48, 39.17, "red"),
    "SADMM": ("达曼", "Dammam", "沙特", 26.50, 50.20, "gulf"),
    "AEJEA": ("杰贝阿里", "Jebel Ali", "阿联酋", 25.01, 55.06, "gulf"),
    "QAHMD": ("哈马德", "Hamad", "卡塔尔", 25.00, 51.62, "gulf"),
    "KWSWK": ("舒威赫", "Shuwaikh", "科威特", 29.35, 47.93, "gulf"),
    "OMSOH": ("苏哈尔", "Sohar", "阿曼", 24.36, 56.75, "oman"),
    "JOAQJ": ("亚喀巴", "Aqaba", "约旦", 29.50, 35.00, "red_n"),
    "IQUQR": ("乌姆盖斯尔", "Umm Qasr", "伊拉克", 30.03, 47.95, "gulf"),
    "ILHFA": ("海法", "Haifa", "以色列", 32.82, 35.00, "med_e"),
    "TRMER": ("梅尔辛", "Mersin", "土耳其", 36.80, 34.63, "med_e"),
    # 南亚、东南亚、东亚
    "INNSA": ("那瓦舍瓦", "Nhava Sheva", "印度", 18.95, 72.95, "indw"),
    "PKKHI": ("卡拉奇", "Karachi", "巴基斯坦", 24.80, 66.98, "indw"),
    "BDCGP": ("吉大港", "Chittagong", "孟加拉", 22.30, 91.80, "bay"),
    "LKCMB": ("科伦坡", "Colombo", "斯里兰卡", 6.95, 79.84, "bay"),
    "MMRGN": ("仰光", "Yangon", "缅甸", 16.77, 96.17, "bay"),
    "VNSGN": ("胡志明", "Ho Chi Minh", "越南", 10.76, 106.79, "sea"),
    "THLCH": ("林查班", "Laem Chabang", "泰国", 13.08, 100.88, "sea"),
    "IDTPP": ("丹戎不碌", "Tanjung Priok", "印尼", -6.10, 106.88, "sea"),
    "MYPKG": ("巴生港", "Port Klang", "马来西亚", 3.00, 101.39, "sea"),
    "SGSIN": ("新加坡", "Singapore", "新加坡", 1.26, 103.84, "sea"),
    "PHMNL": ("马尼拉", "Manila", "菲律宾", 14.60, 120.95, "sea"),
    "KHKOS": ("西哈努克", "Sihanoukville", "柬埔寨", 10.63, 103.50, "sea"),
    "KRPUS": ("釜山", "Busan", "韩国", 35.10, 129.04, "ne"),
    "JPTYO": ("东京", "Tokyo", "日本", 35.62, 139.78, "ne"),
    "RUVVO": ("符拉迪沃斯托克", "Vladivostok", "俄罗斯", 43.10, 131.90, "ne"),
    # 美洲
    "USLAX": ("洛杉矶", "Los Angeles", "美国", 33.74, -118.26, "pac"),
    "USNYC": ("纽约", "New York", "美国", 40.67, -74.04, "panama"),
    "USSAV": ("萨凡纳", "Savannah", "美国", 32.08, -81.09, "panama"),
    "USHOU": ("休斯敦", "Houston", "美国", 29.73, -95.27, "panama_g"),
    "CAVAN": ("温哥华", "Vancouver", "加拿大", 49.29, -123.11, "pac"),
    "MXZLO": ("曼萨尼约", "Manzanillo", "墨西哥", 19.06, -104.32, "pac"),
    "PABLB": ("巴尔博亚", "Balboa", "巴拿马", 8.95, -79.57, "pac"),
    "COBUN": ("布埃纳文图拉", "Buenaventura", "哥伦比亚", 3.88, -77.07, "pac"),
    "ECGYE": ("瓜亚基尔", "Guayaquil", "厄瓜多尔", -2.28, -79.91, "pac"),
    "PECLL": ("卡亚俄", "Callao", "秘鲁", -12.05, -77.15, "pac"),
    "CLSAI": ("圣安东尼奥", "San Antonio", "智利", -33.59, -71.62, "pac"),
    "BRSSZ": ("桑托斯", "Santos", "巴西", -23.98, -46.30, "sam"),
    "ARBUE": ("布宜诺斯艾利斯", "Buenos Aires", "阿根廷", -34.60, -58.37, "sam"),
    # 欧洲
    "GBFXT": ("费利克斯托", "Felixstowe", "英国", 51.95, 1.32, "eu_n"),
    "NLRTM": ("鹿特丹", "Rotterdam", "荷兰", 51.95, 4.13, "eu_n"),
    "BEANR": ("安特卫普", "Antwerp", "比利时", 51.27, 4.35, "eu_n"),
    "DEHAM": ("汉堡", "Hamburg", "德国", 53.54, 9.97, "eu_n"),
    "FRLEH": ("勒阿弗尔", "Le Havre", "法国", 49.48, 0.12, "eu_n"),
    "SEGOT": ("哥德堡", "Gothenburg", "瑞典", 57.69, 11.90, "eu_nordic"),
    "NOOSL": ("奥斯陆", "Oslo", "挪威", 59.90, 10.75, "eu_nordic"),
    "DKAAR": ("奥胡斯", "Aarhus", "丹麦", 56.15, 10.22, "eu_nordic"),
    "PLGDN": ("格但斯克", "Gdansk", "波兰", 54.40, 18.67, "eu_baltic"),
    "PTSIE": ("锡尼什", "Sines", "葡萄牙", 37.95, -8.87, "atl"),
    "MACAS": ("卡萨布兰卡", "Casablanca", "摩洛哥", 33.60, -7.62, "atl"),
    "ITGOA": ("热那亚", "Genoa", "意大利", 44.40, 8.92, "med_w"),
    "ESVLC": ("瓦伦西亚", "Valencia", "西班牙", 39.44, -0.32, "med_w"),
    "DZALG": ("阿尔及尔", "Algiers", "阿尔及利亚", 36.77, 3.06, "med_w"),
    "TNRAD": ("拉迪斯", "Rades", "突尼斯", 36.80, 10.27, "med_c"),
    "LYMRA": ("米苏拉塔", "Misrata", "利比亚", 32.37, 15.20, "med_c"),
    "GRPIR": ("比雷埃夫斯", "Piraeus", "希腊", 37.94, 23.63, "med_gr"),
    "UAODS": ("敖德萨", "Odesa", "乌克兰", 46.48, 30.75, "black"),
    "EGPSD": ("塞得港", "Port Said", "埃及", 31.26, 32.30, "med_e"),
    # 非洲
    "DJJIB": ("吉布提", "Djibouti", "埃塞俄比亚", 11.60, 43.14, "djib"),
    "KEMBA": ("蒙巴萨", "Mombasa", "肯尼亚", -4.06, 39.67, "eaf"),
    "TZDAR": ("达累斯萨拉姆", "Dar es Salaam", "坦桑尼亚", -6.82, 39.29, "eaf"),
    "MZBEW": ("贝拉", "Beira", "莫桑比克", -19.82, 34.84, "saf"),
    "MZMPM": ("马普托", "Maputo", "莫桑比克", -25.97, 32.57, "saf"),
    "ZADUR": ("德班", "Durban", "南非", -29.87, 31.03, "saf"),
    "NGAPP": ("拉各斯", "Lagos", "尼日利亚", 6.44, 3.37, "waf"),
    "GHTEM": ("特马", "Tema", "加纳", 5.63, 0.00, "waf"),
    "CIABJ": ("阿比让", "Abidjan", "科特迪瓦", 5.28, -4.00, "waf"),
    "GNCKY": ("科纳克里", "Conakry", "几内亚", 9.51, -13.71, "waf_n"),
    "SNDKR": ("达喀尔", "Dakar", "塞内加尔", 14.68, -17.43, "waf_n"),
    # 大洋洲
    "AUSYD": ("悉尼", "Sydney", "澳大利亚", -33.86, 151.20, "oce"),
    "NZAKL": ("奥克兰", "Auckland", "新西兰", -36.84, 174.77, "oce"),
}
# 国家 → 默认目的港（内陆国走最近的海港）
COUNTRY_PORT = {}
for _code, _p in PORTS.items():
    if _p[2] != "中国":
        COUNTRY_PORT.setdefault(_p[2], _code)
COUNTRY_PORT.update({"沙特": "SAJED", "美国": "USLAX", "俄罗斯": "RUVVO", "埃及": "EGPSD", "莫桑比克": "MZMPM",
                     "乌干达": "KEMBA", "赞比亚": "TZDAR", "津巴布韦": "MZBEW", "埃塞俄比亚": "DJJIB"})
LANDLOCKED = {"哈萨克斯坦", "乌兹别克斯坦"}

# 航道转折点（纬度, 经度）
W = {
    "BOHAI": (38.3, 121.0), "YELLOW": (35.0, 123.6), "ECS": (30.6, 124.0), "TWN": (24.4, 119.9),
    "BASHI": (20.8, 121.2), "SCS": (12.5, 112.5), "SG": (1.15, 104.1), "MAL1": (2.6, 101.2), "MAL2": (4.6, 98.9),
    "MAL3": (6.1, 95.3), "DONDRA": (5.6, 80.6), "ARAB_E": (12.0, 72.5), "ARAB": (14.5, 62.0),
    "GULF_OMAN": (22.9, 60.0), "HORMUZ": (26.45, 56.45), "GULF_IN": (26.9, 52.8), "SOCOTRA": (12.8, 52.5),
    "ADEN": (12.5, 45.6), "BAB": (12.75, 43.3), "RED1": (17.0, 41.0), "RED2": (21.0, 38.2), "RED3": (25.5, 35.6),
    "SUEZ_S": (27.8, 33.75), "SUEZ": (30.3, 32.55), "PSAID": (31.45, 32.35), "CRETE": (34.4, 24.2),
    "AEGEAN": (37.6, 25.0), "DARD": (40.2, 26.35), "MARMARA": (40.75, 28.2), "BOSP": (41.2, 29.1), "BLACK": (43.5, 31.0),
    "MALTA": (36.3, 14.2), "SARD": (37.8, 8.5), "ALBORAN": (36.1, -2.5), "GIB": (35.95, -5.65), "CSV": (36.8, -9.7),
    "FIN": (43.4, -9.9), "USH": (48.5, -5.9), "DOVER": (51.0, 1.6), "NSEA": (53.6, 4.8), "SKAG": (57.9, 10.9),
    "BALT": (55.3, 14.6), "EAF": (-1.5, 50.0), "IND_S": (-10.0, 58.0), "MOZ_N": (-12.5, 43.5), "MAD_S": (-27.5, 47.0),
    "CAPE": (-35.4, 20.0), "SAT": (-22.0, 6.0), "GOG": (1.0, 3.0), "GUI": (5.0, -10.5), "SAT_W": (-28.0, -20.0),
    "JP": (33.3, 140.0), "KOREA": (34.6, 129.3), "PANAMA_P": (7.5, -79.9), "COLON": (9.4, -79.95), "CARIB": (15.5, -76.0),
    "WINDWARD": (20.2, -73.9), "YUCATAN": (21.8, -85.6), "PH_E": (18.0, 124.5), "NG": (3.0, 136.0), "SOL": (-9.5, 157.0),
    "CORAL": (-25.0, 156.0), "TASMAN": (-32.0, 165.0),
}
_SOUTH = ["TWN", "SCS"]
_MALACCA = _SOUTH + ["SG", "MAL1", "MAL2", "MAL3"]
_RED = _MALACCA + ["DONDRA", "SOCOTRA", "ADEN", "BAB"]
_SUEZ = _RED + ["RED1", "RED2", "RED3", "SUEZ_S", "SUEZ", "PSAID"]
_MED_W = _SUEZ + ["CRETE", "MALTA", "SARD"]
_GIB = _MED_W + ["ALBORAN", "GIB"]
_CAPE = _MALACCA + ["DONDRA", "IND_S", "MAD_S", "CAPE"]
_PANAMA = ["JP", "PANAMA_P", "COLON", "CARIB"]
ROUTES = {
    "ne": [], "sea": _SOUTH, "bay": _MALACCA, "indw": _MALACCA + ["DONDRA", "ARAB_E"],
    "gulf": _MALACCA + ["DONDRA", "ARAB", "GULF_OMAN", "HORMUZ", "GULF_IN"], "oman": _MALACCA + ["DONDRA", "ARAB", "GULF_OMAN"],
    "red": _RED + ["RED1"], "red_n": _RED + ["RED1", "RED2", "RED3"], "djib": _MALACCA + ["DONDRA", "SOCOTRA", "ADEN"],
    "med_e": _SUEZ, "med_gr": _SUEZ + ["CRETE"], "black": _SUEZ + ["CRETE", "AEGEAN", "DARD", "MARMARA", "BOSP", "BLACK"],
    "med_c": _SUEZ + ["CRETE", "MALTA"], "med_w": _MED_W, "atl": _GIB + ["CSV"],
    "eu_n": _GIB + ["CSV", "FIN", "USH", "DOVER"], "eu_nordic": _GIB + ["CSV", "FIN", "USH", "DOVER", "NSEA", "SKAG"],
    "eu_baltic": _GIB + ["CSV", "FIN", "USH", "DOVER", "NSEA", "SKAG", "BALT"],
    "eaf": _MALACCA + ["DONDRA", "EAF"], "saf": _MALACCA + ["DONDRA", "IND_S", "MOZ_N"],
    "waf": _CAPE + ["SAT", "GOG"], "waf_n": _CAPE + ["SAT", "GOG", "GUI"], "sam": _CAPE + ["SAT_W"],
    "pac": ["JP"], "panama": _PANAMA + ["WINDWARD"], "panama_g": _PANAMA + ["YUCATAN"],
    "oce": ["PH_E", "NG", "SOL", "CORAL"],
}
KNOTS = 13.0          # 集装箱船平均航速（含减速航行），粗估
PORT_DAYS = 4         # 中途靠港、进出港的余量


def _prefix(origin: str, region: str) -> list:
    lat = PORTS[origin][3]
    if region == "ne":
        return ["KOREA"] if PORTS[origin][4] < 125 and lat < 37 else []
    pre = []
    if origin == "CNTSN":
        pre.append("BOHAI")
    if lat > 33:
        pre += ["YELLOW", "ECS"]
    elif lat > 28:
        pre.append("ECS")
    if region in ("pac", "panama", "panama_g", "oce") and lat < 25.5:
        pre.append("BASHI")
    if region not in ("pac", "panama", "panama_g", "oce") and lat < 25.5:
        pre = []             # 华南港口直接下南海
    return pre


def route(origin: str, dest: str) -> list:
    """起运港 → 目的港的航线折点 [(lat, lng), ...]，相邻两点之间按大圆连线。"""
    if origin not in PORTS or dest not in PORTS:
        return []
    region = PORTS[dest][5]
    seq = _prefix(origin, region) + list(ROUTES.get(region, []))
    if PORTS[origin][3] < 25.5 and region not in ("pac", "panama", "panama_g", "oce", "ne") and seq[:1] == ["TWN"]:
        seq = seq[1:]
    pts = [(PORTS[origin][3], PORTS[origin][4])] + [W[k] for k in seq] + [(PORTS[dest][3], PORTS[dest][4])]
    return pts


def _nm(a, b) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 3440.065 * math.asin(min(1.0, math.sqrt(h)))


def _gc_point(a, b, f: float):
    """大圆上 a→b 走了 f 比例的位置。"""
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    d = 2 * math.asin(math.sqrt(math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2))
    if d < 1e-9:
        return a
    A, B = math.sin((1 - f) * d) / math.sin(d), math.sin(f * d) / math.sin(d)
    x = A * math.cos(la1) * math.cos(lo1) + B * math.cos(la2) * math.cos(lo2)
    y = A * math.cos(la1) * math.sin(lo1) + B * math.cos(la2) * math.sin(lo2)
    z = A * math.sin(la1) + B * math.sin(la2)
    return (round(math.degrees(math.atan2(z, math.sqrt(x * x + y * y))), 4), round(math.degrees(math.atan2(y, x)), 4))


def route_length(pts: list) -> float:
    return sum(_nm(pts[i], pts[i + 1]) for i in range(len(pts) - 1))


def position_on(pts: list, frac: float):
    total = route_length(pts)
    goal, run = max(0.0, min(1.0, frac)) * total, 0.0
    for i in range(len(pts) - 1):
        seg = _nm(pts[i], pts[i + 1])
        if run + seg >= goal:
            return _gc_point(pts[i], pts[i + 1], (goal - run) / seg if seg else 0)
        run += seg
    return pts[-1]


def transit_days(pts: list) -> int:
    return int(round(route_length(pts) / (KNOTS * 24) + PORT_DAYS))


# ---------------------------------------------------------------- 设置与数据
def settings() -> dict:
    e = load_config().get("earth") or {}
    return {"origin": e.get("origin") if e.get("origin") in PORTS else "CNTAO"}


def save_settings(p: dict) -> dict:
    cfg = load_config()
    e = cfg.setdefault("earth", {})
    if p.get("origin") in PORTS and PORTS[p["origin"]][2] == "中国":
        e["origin"] = p["origin"]
    save_config(cfg)
    return {"ok": True, "message": "起运港已改为 %s" % PORTS[settings()["origin"]][0]}


def ensure(c) -> None:
    have = {r[1] for r in c.execute("PRAGMA table_info(customers)")}
    if "dest_port" not in have:
        c.execute("ALTER TABLE customers ADD COLUMN dest_port TEXT DEFAULT ''")


def set_customer_port(c, p: dict) -> dict:
    ensure(c)
    code = str(p.get("port") or "")
    if code and code not in PORTS:
        return {"ok": False, "message": "不认识的港口"}
    c.execute("UPDATE customers SET dest_port=? WHERE id=?", (code, int(p.get("customer_id") or 0)))
    c.commit()
    return {"ok": True, "message": ("目的港改为 %s" % PORTS[code][0]) if code else "已改回按国家默认"}


def _port_from_docs(c, cid: int) -> str:
    """客户文件夹里读出的贸易术语（如 CIF Jeddah）里提到的港口。"""
    try:
        rows = c.execute("SELECT t.fields FROM file_text t JOIN file_index f ON f.id=t.file_id "
                         "WHERE f.customer_id=? AND t.fields LIKE '%贸易术语%' LIMIT 80", (cid,)).fetchall()
    except Exception:
        return ""
    words = {}
    for r in rows:
        for v in (json.loads(r[0] or "{}").get("贸易术语") or []):
            for code, p in PORTS.items():
                if p[2] != "中国" and p[1].split()[0].lower() in v.lower():
                    words[code] = words.get(code, 0) + 1
    return max(words, key=words.get) if words else ""


def overview(c, today: date | None = None) -> dict:
    ensure(c)
    today = today or date.today()
    origin = settings()["origin"]
    money = {}
    try:
        import payment
        for it in payment.list_contracts(c)["items"]:
            cid = it.get("customer_id")
            if not cid:
                continue
            m = money.setdefault(cid, {"total": 0.0, "outstanding": 0.0, "currency": it.get("currency") or "USD", "contracts": 0})
            m["total"] += float(it.get("contract_total") or 0)
            m["outstanding"] += float(it.get("outstanding") or 0)
            m["contracts"] += 1
    except Exception:
        pass
    rows = c.execute("SELECT id, company_name, country, COALESCE(importance,'B') AS lv, COALESCE(dest_port,'') AS dp "
                     "FROM customers WHERE (merged_into IS NULL OR merged_into=0) AND COALESCE(deleted_at,'')=''").fetchall()
    customers, unplaced = [], 0
    for r in rows:
        name, lat, lng = geo.normalize_country(r["country"] or "")
        port = r["dp"] if r["dp"] in PORTS else ""
        src = "手动" if port else ""
        if not port and r["id"] in money:
            port = _port_from_docs(c, r["id"])
            src = "单据" if port else ""
        if not port and name in COUNTRY_PORT:
            port, src = COUNTRY_PORT[name], "国家默认"
        if port:
            lat, lng = PORTS[port][3], PORTS[port][4]
        if lat is None:
            unplaced += 1
            continue
        m = money.get(r["id"], {})
        customers.append({"id": r["id"], "name": r["company_name"], "country": name, "lat": lat, "lng": lng,
                          "port": port, "port_cn": PORTS[port][0] if port else "", "port_src": src, "level": r["lv"],
                          "total": round(m.get("total", 0), 2), "outstanding": round(m.get("outstanding", 0), 2),
                          "currency": m.get("currency", ""), "contracts": m.get("contracts", 0),
                          "landlocked": name in LANDLOCKED})
    by_id = {x["id"]: x for x in customers}
    # v5.9 在途货改由提单跟踪提供（tracking.py）：上传提单或登记出运批次都会进来
    try:
        import tracking
        ships = tracking.earth_ships(c)
    except Exception as e:
        from core import log
        log("ERROR", "在途货读取失败：%s" % e)
        ships = []
    routes = {}
    for cu in customers:
        if cu["port"] and cu["contracts"]:
            routes[cu["port"]] = route(origin, cu["port"])
    from core import WEB_DIR
    vendor = (WEB_DIR / "vendor" / "cesium" / "Cesium.js").exists()
    return {"ok": True, "vendor": vendor, "origin": {"code": origin, "name": PORTS[origin][0], "lat": PORTS[origin][3], "lng": PORTS[origin][4]},
            "customers": customers, "ships": ships, "track": __import__("tracking").public_settings(),
            "routes": [{"port": k, "name": PORTS[k][0], "points": v, "days": transit_days(v)} for k, v in routes.items() if v],
            "unplaced": unplaced,
            "origins": [{"code": k, "name": v[0]} for k, v in PORTS.items() if v[2] == "中国"],
            "ports": [{"code": k, "name": v[0], "en": v[1], "country": v[2]} for k, v in PORTS.items() if v[2] != "中国"]}


def handle(c, method: str, path: str, data: dict):
    if method == "GET" and path == "/api/earth":
        return overview(c)
    if method == "POST" and path == "/api/earth/settings":
        return save_settings(data)
    if method == "POST" and path == "/api/earth/port":
        return set_customer_port(c, data)
    return None
