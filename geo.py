"""客户地理分布聚合（服务端完成国家归一化）。

为什么不把国家名直接丢给地图：
库里存在「收件箱」「OBEIKAN 玻璃厂」「加纳国际建筑建材展」这类脏值，
直接上图会打出莫名其妙的地点。这里用白名单 + 别名匹配归一化，
认不出的单独计数并在界面提示「待补充国家」，而不是硬编一个坐标。
"""

import re

# 国家 -> (纬度, 经度, 别名)
COUNTRIES = {
    "中国": (35.86, 104.20, ["china", "cn", "中国"]),
    "沙特": (23.89, 45.08, ["saudi", "ksa", "saudi arabia", "沙特阿拉伯"]),
    "阿联酋": (23.42, 53.85, ["uae", "united arab emirates", "迪拜", "dubai", "阿布扎比"]),
    "卡塔尔": (25.35, 51.18, ["qatar"]),
    "科威特": (29.31, 47.48, ["kuwait"]),
    "阿曼": (21.51, 55.92, ["oman"]),
    "约旦": (30.59, 36.24, ["jordan"]),
    "伊拉克": (33.22, 43.68, ["iraq"]),
    "以色列": (31.05, 34.85, ["israel"]),
    "土耳其": (38.96, 35.24, ["turkey", "türkiye"]),
    "印度": (20.59, 78.96, ["india"]),
    "巴基斯坦": (30.38, 69.35, ["pakistan"]),
    "孟加拉": (23.68, 90.36, ["bangladesh", "孟加拉国"]),
    "斯里兰卡": (7.87, 80.77, ["sri lanka"]),
    "越南": (14.06, 108.28, ["vietnam", "viet nam"]),
    "泰国": (15.87, 100.99, ["thailand"]),
    "印尼": (-0.79, 113.92, ["indonesia", "印度尼西亚"]),
    "马来西亚": (4.21, 101.98, ["malaysia"]),
    "新加坡": (1.35, 103.82, ["singapore"]),
    "菲律宾": (12.88, 121.77, ["philippines"]),
    "韩国": (35.91, 127.77, ["korea", "south korea", "韩国"]),
    "日本": (36.20, 138.25, ["japan"]),
    "缅甸": (21.91, 95.96, ["myanmar", "burma"]),
    "柬埔寨": (12.57, 104.99, ["cambodia"]),
    "美国": (37.09, -95.71, ["usa", "us", "united states", "america", "美国"]),
    "加拿大": (56.13, -106.35, ["canada"]),
    "墨西哥": (23.63, -102.55, ["mexico"]),
    "巴西": (-14.24, -51.93, ["brazil", "brasil"]),
    "智利": (-35.68, -71.54, ["chile"]),
    "秘鲁": (-9.19, -75.02, ["peru"]),
    "哥伦比亚": (4.57, -74.30, ["colombia"]),
    "阿根廷": (-38.42, -63.62, ["argentina"]),
    "厄瓜多尔": (-1.83, -78.18, ["ecuador"]),
    "巴拿马": (8.54, -80.78, ["panama"]),
    "英国": (55.38, -3.44, ["uk", "united kingdom", "england", "britain", "英国"]),
    "德国": (51.17, 10.45, ["germany", "deutschland"]),
    "法国": (46.23, 2.21, ["france"]),
    "意大利": (41.87, 12.57, ["italy"]),
    "西班牙": (40.46, -3.75, ["spain"]),
    "葡萄牙": (39.40, -8.22, ["portugal"]),
    "荷兰": (52.13, 5.29, ["netherlands", "holland"]),
    "比利时": (50.50, 4.47, ["belgium"]),
    "波兰": (51.92, 19.15, ["poland"]),
    "俄罗斯": (61.52, 105.32, ["russia"]),
    "乌克兰": (48.38, 31.17, ["ukraine"]),
    "希腊": (39.07, 21.82, ["greece"]),
    "瑞典": (60.13, 18.64, ["sweden"]),
    "挪威": (60.47, 8.47, ["norway"]),
    "丹麦": (56.26, 9.50, ["denmark"]),
    "埃及": (26.82, 30.80, ["egypt"]),
    "摩洛哥": (31.79, -7.09, ["morocco"]),
    "阿尔及利亚": (28.03, 1.66, ["algeria"]),
    "突尼斯": (33.89, 9.54, ["tunisia"]),
    "利比亚": (26.34, 17.23, ["libya"]),
    "尼日利亚": (9.08, 8.68, ["nigeria"]),
    "加纳": (7.95, -1.02, ["ghana", "加纳共和国"]),
    "肯尼亚": (-0.02, 37.91, ["kenya"]),
    "坦桑尼亚": (-6.37, 34.89, ["tanzania"]),
    "乌干达": (1.37, 32.29, ["uganda"]),
    "埃塞俄比亚": (9.15, 40.49, ["ethiopia"]),
    "南非": (-30.56, 22.94, ["south africa"]),
    "津巴布韦": (-19.02, 29.15, ["zimbabwe"]),
    "赞比亚": (-13.13, 27.85, ["zambia"]),
    "莫桑比克": (-18.67, 35.53, ["mozambique"]),
    "几内亚": (9.95, -9.70, ["guinea"]),
    "塞内加尔": (14.50, -14.45, ["senegal"]),
    "科特迪瓦": (7.54, -5.55, ["ivory coast", "cote d'ivoire"]),
    "澳大利亚": (-25.27, 133.78, ["australia"]),
    "新西兰": (-40.90, 174.89, ["new zealand"]),
    "哈萨克斯坦": (48.02, 66.92, ["kazakhstan"]),
    "乌兹别克斯坦": (41.38, 64.59, ["uzbekistan"]),
}

_ALIAS_INDEX = {}
for _name, (_lat, _lng, _aliases) in COUNTRIES.items():
    _ALIAS_INDEX[_name] = _name
    for _a in _aliases:
        _ALIAS_INDEX[_a.lower()] = _name
        _ALIAS_INDEX[_a] = _name

# 明显不是国家的脏值（收件箱、展会名、公司名等）直接判为未识别
_NOISE = re.compile(r"(收件箱|发件箱|已发送|未知|无|test|展览|展会|博览|"
                    r"玻璃厂|公司|集团|工厂|expo|fair|unknown)", re.I)


def normalize_country(raw: str) -> tuple:
    """返回 (标准国家名, 纬度, 经度)；认不出时返回 ("", 0, 0)。"""
    s = (raw or "").strip()
    if not s:
        return ("", 0.0, 0.0)
    if s in COUNTRIES:
        lat, lng, _ = COUNTRIES[s]
        return (s, lat, lng)
    low = s.lower()
    if low in _ALIAS_INDEX:
        name = _ALIAS_INDEX[low]
        lat, lng, _ = COUNTRIES[name]
        return (name, lat, lng)
    # 包含匹配：如「沙特阿拉伯利雅得」「China (Shenzhen)」
    for alias, name in _ALIAS_INDEX.items():
        if len(alias) >= 3 and (alias in low or alias in s):
            lat, lng, _ = COUNTRIES[name]
            return (name, lat, lng)
    if _NOISE.search(s):
        return ("", 0.0, 0.0)
    return ("", 0.0, 0.0)


def aggregate(rows) -> dict:
    """rows: [{country, count, a_count, buyer, logistics, supplier, names}]"""
    buckets, unknown, unknown_samples = {}, 0, []
    for r in rows:
        name, lat, lng = normalize_country(r["country"])
        if not name:
            unknown += r["count"]
            if len(unknown_samples) < 6:
                unknown_samples.append(r["country"])
            continue
        b = buckets.setdefault(name, {"country": name, "lat": lat, "lng": lng,
                                      "count": 0, "a_count": 0, "buyer": 0,
                                      "logistics": 0, "supplier": 0, "names": []})
        b["count"] += r["count"]
        b["a_count"] += r["a_count"] or 0
        b["buyer"] += r["buyer"] or 0
        b["logistics"] += r["logistics"] or 0
        b["supplier"] += r["supplier"] or 0
        b["names"] = (b["names"] + [x for x in r["names"] if x])[:8]
    items = sorted(buckets.values(), key=lambda x: -x["count"])
    return {"items": items, "plotted": sum(x["count"] for x in items),
            "unknown": unknown, "unknown_samples": unknown_samples,
            "countries": len(items)}
