"""把资料库里的文档解析成项目知识树节点。

两个引擎：
- **规则引擎（默认，离线）**：识别标题层级 + 关键事实（合同号 / 金额 / 交期 /
  付款条款 / 双方），生成「文档 → 章节 → 要点」三级结构。
- **AI 引擎（可选）**：复用「识别引擎设置」里已配置的兼容 OpenAI 接口，
  让模型输出结构化大纲；失败自动退回规则引擎。

设计取舍：规则先行。合同与报价单的版式高度重复，规则能稳定抽出章节与关键字段，
且完全离线、可解释；AI 只在版式很乱或需要语义概括时补位。
"""

import json
import re

import payment_ai

# ---------------------------------------------------------------- 文档类型
DOC_KINDS = [
    ("contract", "合同", re.compile(r"(合同|contract|agreement|协议)", re.I)),
    ("quotation", "报价单", re.compile(r"(报价|quotation|quote|offer|价格表|price\s*list)", re.I)),
    ("invoice", "发票", re.compile(r"(发票|invoice|commercial\s*invoice)", re.I)),
    ("packing", "装箱单", re.compile(r"(装箱|packing\s*list)", re.I)),
    ("spec", "规格书", re.compile(r"(规格|spec|datasheet|图纸|drawing)", re.I)),
    ("statement", "对账单", re.compile(r"(对账|statement|流水)", re.I)),
]


def classify_doc(name: str, text: str = "") -> dict:
    hay = "%s\n%s" % (name or "", (text or "")[:1200])
    for key, label, rx in DOC_KINDS:
        if rx.search(hay):
            return {"kind": key, "label": label}
    return {"kind": "other", "label": "文档"}


# ---------------------------------------------------------------- 关键事实
FACT_RULES = [
    ("合同号", re.compile(r"(?:合同编号|合同号|contract\s*(?:no|number)|po\s*(?:no|number))"
                          r"[：:\s]*([A-Za-z0-9一\-/\.]{3,40})", re.I)),
    ("总金额", re.compile(r"(?:合同总金额|合同总额|总金额|total\s*(?:amount|value|price)|"
                          r"grand\s*total)[：:\s]*([A-Z]{0,3}\s?[$¥￥€£]?\s?[\d,，\.]{3,20})", re.I)),
    ("交期", re.compile(r"(?:交货期|交期|装运期|delivery\s*(?:time|date)|shipment\s*date)"
                        r"[：:\s]*([^\n，,。；;]{2,30})", re.I)),
    ("付款条款", re.compile(r"(?:付款方式|付款条件|payment\s*terms?)[：:\s]*([^\n。]{2,60})", re.I)),
    ("有效期", re.compile(r"(?:有效期|validity|valid\s*until)[：:\s]*([^\n，,。；;]{2,30})", re.I)),
]


def extract_facts(text: str) -> list:
    out, seen = [], set()
    t = text or ""
    for label, rx in FACT_RULES:
        m = rx.search(t)
        if not m:
            continue
        val = re.sub(r"\s+", " ", m.group(1) or "").strip(" :：,，.。")
        if not val or len(val) < 2 or (label, val) in seen:
            continue
        seen.add((label, val))
        out.append({"label": label, "value": val[:80]})
    return out


# ---------------------------------------------------------------- 标题识别
HEAD_PATTERNS = [
    (re.compile(r"^\s{0,3}#{1,4}\s+(.{2,80})$"), 1),                    # markdown
    (re.compile(r"^\s*(第[一二三四五六七八九十百]+[章节部分条])\s*[、\.：:]?\s*(.{0,60})$"), 1),
    (re.compile(r"^\s*([一二三四五六七八九十]+)[、\.]\s*(.{2,60})$"), 2),  # 一、xxx
    (re.compile(r"^\s*(\d{1,2}(?:\.\d{1,2}){0,3})[、\.\s]\s*(.{2,70})$"), 2),  # 1 / 1.1
    (re.compile(r"^\s*([A-Z][A-Z \-/&]{3,40})\s*[:：]?\s*$"), 1),        # 全大写条款
]
NOISE = re.compile(r"^(页|第\s*\d+\s*页|共\s*\d+\s*页|签字|盖章|日期：|附件[:：]?$)", re.I)


def _clean(line: str) -> str:
    return re.sub(r"\s+", " ", line or "").strip()


def rule_outline(text: str, name: str = "") -> dict:
    """按标题层级切章节；再按段落补充要点。返回 {nodes, facts, kind}。"""
    lines = [ln.rstrip() for ln in (text or "").splitlines()]
    facts = extract_facts(text)
    kind = classify_doc(name, text)

    sections = []           # [{title, level, bullets:[]}]
    for raw in lines:
        line = _clean(raw)
        if not line or len(line) > 160 or NOISE.match(line):
            continue
        hit = None
        for rx, gi in HEAD_PATTERNS:
            m = rx.match(line)
            if m:
                title = _clean(m.group(gi) if m.lastindex else m.group(0))
                title = re.sub(r"^[#\s]+", "", title)
                if 2 <= len(title) <= 70:
                    hit = (title, gi)
                break
        if hit:
            sections.append({"title": hit[0], "level": hit[1], "bullets": []})
        elif sections and len(line) >= 8:
            # 章节下的正文，取较短的一行当要点（长段落截断）
            if len(sections[-1]["bullets"]) < 6 and len(line) <= 90:
                sections[-1]["bullets"].append(line[:80])

    nodes = []
    if sections:
        # 只保留前 24 个章节，避免一页页的条款把树撑爆
        for sec in sections[:24]:
            child = [{"title": b, "node_type": "note", "children": []}
                     for b in sec["bullets"][:4]]
            nodes.append({"title": sec["title"][:70],
                          "node_type": "stage" if sec["level"] <= 1 else "task",
                          "children": child})
    else:
        # 没有可识别标题：抽前 8 个像「要点」的句子
        picked = [s for s in re.split(r"[。\n；;\.]", text or "")
                  if 8 <= len(_clean(s)) <= 90][:8]
        nodes = [{"title": _clean(s)[:70], "node_type": "note", "children": []}
                 for s in picked]
        if not nodes:
            nodes = [{"title": "（未识别到可用结构，请打开原件查看）",
                      "node_type": "note", "children": []}]

    if facts:
        nodes.insert(0, {"title": "关键信息", "node_type": "note",
                         "children": [{"title": "%s：%s" % (f["label"], f["value"]),
                                       "node_type": "note", "children": []}
                                      for f in facts]})
    return {"nodes": nodes, "facts": facts, "kind": kind,
            "engine": "rule", "sections": len(sections)}


# ---------------------------------------------------------------- AI 引擎
AI_PROMPT = """你是外贸单证结构化助手。请把下面的文档整理成项目知识树大纲。

只输出 JSON，不要任何解释，格式：
{"kind":"contract|quotation|spec|packing|invoice|other",
 "facts":{"合同号":"","总金额":"","交期":"","付款条款":"","有效期":""},
 "nodes":[{"title":"章节或要点","level":1,"children":[{"title":"子要点","level":2}]}]}

要求：
1. nodes 最多 24 个一级节点，每个一级节点最多 4 个子节点；
2. title 用文档自己的措辞，不要编造；
3. 金额、日期、比例原样保留；
4. 不要把页眉页脚、签字栏当节点。

文档名：%s
正文：
%s"""


def ai_outline(text: str, name: str = "", max_chars: int = 12000) -> dict:
    st = payment_ai.ai_status()
    if not st.get("ready"):
        return {"ok": False, "code": "ai_not_ready",
                "message": "AI 未启用或缺少密钥"}
    s = payment_ai.ai_settings()
    body = {
        "model": s.get("model") or "gpt-4o-mini",
        "temperature": 0,
        "messages": [{"role": "user",
                      "content": AI_PROMPT % (name or "", (text or "")[:max_chars])}],
    }
    try:
        data = payment_ai._post_json(s.get("endpoint"), body,
                                     {"Authorization": "Bearer " + payment_ai.ai_key()},
                                     int(s.get("timeout") or 60))
        raw = data["choices"][0]["message"]["content"]
    except Exception as e:
        return {"ok": False, "code": "ai_failed", "message": str(e)[:160]}
    txt = str(raw or "").strip()
    txt = re.sub(r"^```(?:json)?|```$", "", txt, flags=re.M).strip()
    i, j = txt.find("{"), txt.rfind("}")
    if i >= 0 and j > i:
        txt = txt[i:j + 1]
    try:
        obj = json.loads(txt)
    except Exception:
        return {"ok": False, "code": "ai_bad_json", "message": "模型返回的不是合法 JSON"}

    def norm(items, depth=1):
        out = []
        for it in (items or [])[:24]:
            if not isinstance(it, dict):
                continue
            title = _clean(str(it.get("title") or ""))[:70]
            if not title:
                continue
            out.append({"title": title,
                        "node_type": "stage" if depth == 1 else "note",
                        "children": norm(it.get("children"), depth + 1)
                        if depth < 3 else []})
        return out

    labels = {"contract": "合同", "quotation": "报价单", "spec": "规格书",
              "packing": "装箱单", "invoice": "发票", "other": "文档"}
    kind_key = str(obj.get("kind") or "other").lower()
    kind = {"kind": kind_key, "label": labels.get(kind_key, "文档")}
    facts = []
    for k, v in (obj.get("facts") or {}).items():
        if isinstance(v, str) and v.strip():
            facts.append({"label": str(k)[:20], "value": v.strip()[:80]})
    nodes = norm(obj.get("nodes"), 1)
    if facts:
        nodes.insert(0, {"title": "关键信息", "node_type": "note",
                         "children": [{"title": "%s：%s" % (f["label"], f["value"]),
                                       "node_type": "note", "children": []}
                                      for f in facts]})
    if not nodes:
        return {"ok": False, "code": "ai_empty", "message": "模型没有给出可用节点"}
    return {"ok": True, "nodes": nodes, "facts": facts, "kind": kind,
            "engine": "ai"}


def build(text: str, name: str = "", prefer_ai: bool = False) -> dict:
    """先按配置决定是否用 AI，失败一律回退规则引擎。"""
    if prefer_ai:
        r = ai_outline(text, name)
        if r.get("ok"):
            return r
        base = rule_outline(text, name)
        base["ai_error"] = r.get("message")
        return base
    return rule_outline(text, name)
