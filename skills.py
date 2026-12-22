# -*- coding: utf-8 -*-
"""技能中心（v5.0 第四批）。

一个「技能」= 一段写给 AI 模型的做事说明 + 几个要你填的空。运行时把说明、你填的内容、
（可选的）客户资料拼成一次请求，发给你在「模型设置」里配置的接口，结果显示出来由你决定用不用。

  · 默认关闭。不配置模型也能用：每个技能都可以「复制提示词」，贴到任何 AI 对话里。
  · 模型接口沿用收款识别那一套设置（OpenAI 兼容的 chat/completions 地址 + 模型名 + 密钥）。
  · 内置技能的说明文字是为这个工作台写的；从 GitHub 找到的技能可以用「导入 SKILL.md」加进来，
    导入前请自己确认对方的许可证允许你使用。
  · 运行技能会把你填的内容和所选客户的资料发到模型服务商，界面上有明确提示。
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from datetime import datetime

import payment_ai
from core import load_config, save_config

SCHEMA = """
CREATE TABLE IF NOT EXISTS skills_custom (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, description TEXT DEFAULT '',
    instructions TEXT NOT NULL, source TEXT DEFAULT '', created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS skill_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, username TEXT DEFAULT '', skill TEXT, customer_id INTEGER,
    ok INTEGER, chars_in INTEGER DEFAULT 0, chars_out INTEGER DEFAULT 0, error TEXT DEFAULT '');
"""

COMMON = ("你是一名有十年经验的外贸业务员的写作助手。输出要能直接使用：不要解释你做了什么，不要客套开场白。"
          "不要编造事实——价格、交期、认证、公司资质等，只能使用用户给出的信息；缺少的信息用方括号占位，例如 [交期]。"
          "除非另有要求，邮件正文用英文，简洁、礼貌、具体，避免空话和夸张的营销腔。")

F = lambda key, label, kind="text", ph="", req=False, opts=None: {  # noqa: E731
    "key": key, "label": label, "kind": kind, "placeholder": ph, "required": req, "options": opts or []}

BUILTIN = [
    {"id": "cold_email", "name": "开发信", "group": "写邮件", "use_customer": True,
     "description": "给没合作过的客户写第一封信：短、具体、有一个明确的下一步。",
     "inputs": [F("product", "要推的产品和卖点", "textarea", "例如：不锈钢保温杯，500ml，可定制 logo，MOQ 1000", True),
                F("about", "对这家客户的了解（可不填）", "textarea", "他们卖什么、在哪个市场、为什么可能需要你"),
                F("tone", "语气", "select", opts=["专业简洁", "轻松友好", "正式"])],
     "instructions": "写一封英文开发信。要求：主题行不超过 8 个词，不用全大写和感叹号；正文 90–130 词；"
                     "第一句说明为什么写给对方（结合对方的业务），而不是自我介绍；只讲一个最相关的卖点；"
                     "结尾只提一个容易回答的问题或一个小的下一步。再另外给出 2 个可替换的主题行。"},
    {"id": "inquiry_reply", "name": "询盘回复", "group": "写邮件", "use_customer": True,
     "description": "把客户的询盘和你的报价要点变成一封完整回复，并列出还需要向客户确认的问题。",
     "inputs": [F("inquiry", "客户的询盘原文", "textarea", "把邮件正文贴进来", True),
                F("points", "你要回复的要点", "textarea", "价格、MOQ、交期、付款方式、样品……知道多少写多少", True)],
     "instructions": "根据询盘原文和回复要点写英文回复。逐条回应客户问到的每一点；用户没给的信息不要编，"
                     "用方括号占位。正文之后另起一段，用中文列出「还需要向客户确认的问题」和「回复前请核对的内容」。"},
    {"id": "follow_up", "name": "跟进邮件", "group": "写邮件", "use_customer": True,
     "description": "报价或寄样之后没回音，写一封不招人烦的跟进。",
     "inputs": [F("context", "上次沟通到哪了", "textarea", "例如：11 月 3 日发了报价，客户说内部讨论，之后没回", True),
                F("nth", "这是第几次跟进", "select", opts=["第 1 次", "第 2 次", "第 3 次或更多"]),
                F("value", "这次能提供的新信息（可不填）", "text", "新价格、新认证、库存、展会……")],
     "instructions": "写一封英文跟进邮件，60–100 词。不要用「just following up」「gentle reminder」这类空话开头；"
                     "给对方一个回复的理由（新信息或一个具体问题）。第 3 次及以上时，礼貌地提供「暂时不需要也请告知」的台阶。"},
    {"id": "dunning", "name": "催款邮件", "group": "写邮件", "use_customer": True,
     "description": "按逾期天数把握分寸：提醒、正式催收、最后通知。",
     "inputs": [F("detail", "欠款情况（选了客户可不填）", "textarea", "选了客户会自动从「合同与收款」带出；没选客户时写合同号、金额、约定付款日、逾期天数"),
                F("level", "力度", "select", opts=["友好提醒", "正式催收", "最后通知"]),
                F("history", "之前催过吗（可不填）", "text", "例如：11 月 10 日邮件提醒过一次，对方说下周付")],
     "instructions": "写一封英文催款邮件。写明合同号、金额、约定付款日和逾期天数；请对方给出具体付款日期并回传水单。"
                     "「友好提醒」假定对方只是疏忽；「正式催收」语气坚定、说明对后续发货的影响；"
                     "「最后通知」给出明确截止日期和将采取的措施，但不要威胁或使用法律术语下结论。"},
    {"id": "polish", "name": "邮件润色与翻译", "group": "写邮件", "use_customer": False,
     "description": "中文草稿变成地道的英文邮件，或把写好的英文改得更清楚。",
     "inputs": [F("draft", "你的草稿（中文或英文）", "textarea", "", True),
                F("target", "目标语言", "select", opts=["英文", "中文", "西班牙文", "法文", "德文", "俄文", "阿拉伯文", "葡萄牙文"])],
     "instructions": "把草稿改写成目标语言的商务邮件，保持原意和所有事实、数字不变，不要添加草稿里没有的内容。"
                     "之后用中文列出你改动的 2–4 处要点；如果草稿里有可能引起误解或不礼貌的表达，单独指出。"},
    {"id": "customer_brief", "name": "客户背景摘要", "group": "整理信息", "use_customer": True,
     "description": "把这家客户在系统里的资料整理成一页：是谁、谈到哪了、下一步该做什么。",
     "inputs": [F("extra", "补充信息（可不填）", "textarea", "系统里没有、但你知道的情况")],
     "instructions": "只根据提供的客户资料，用中文写一份简报：① 客户是谁（一两句）② 目前进展和关键时间点 "
                     "③ 未收款或风险点 ④ 建议的下一步（最多 3 条，每条写明具体动作）。资料里没有的不要猜测，"
                     "信息不足的地方直接写「资料不足」。"},
    {"id": "quote_check", "name": "报价单检查", "group": "整理信息", "use_customer": False,
     "description": "发报价前过一遍：贸易术语、有效期、付款方式、包装、交期有没有漏写或互相矛盾。",
     "inputs": [F("quote", "报价内容", "textarea", "把报价单或报价邮件的文字贴进来", True)],
     "instructions": "用中文检查这份报价。按清单逐项判断是否写明：品名规格、数量、单价与币种、贸易术语及港口、"
                     "付款方式、交期、报价有效期、包装与唛头、MOQ、样品政策、认证/检测要求。"
                     "输出三部分：「缺少的」「含糊或前后矛盾的」「建议补充的一句话」。不要评价价格高低。"},
    {"id": "call_notes", "name": "通话/会议纪要转待办", "group": "整理信息", "use_customer": True,
     "description": "把电话里、展会上随手记的几句话整理成纪要和一条条待办。",
     "inputs": [F("notes", "你的原始记录", "textarea", "想到什么写什么，不用整理", True)],
     "instructions": "用中文整理：① 纪要（3–6 条要点，保留所有数字和日期）② 待办清单，每条一行，格式为"
                     "「- [负责人] 做什么（截止日期）」，原始记录里没有的负责人或日期写「待定」。不要添加记录里没有的承诺。"},
]


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def ensure(c) -> None:
    c.executescript(SCHEMA)


def _custom(c):
    out = []
    for r in c.execute("SELECT * FROM skills_custom ORDER BY id"):
        out.append({"id": "c%d" % r["id"], "name": r["name"], "group": "我的技能", "custom": True,
                    "description": r["description"] or "", "instructions": r["instructions"], "source": r["source"] or "",
                    "use_customer": True, "inputs": [F("input", "要处理的内容", "textarea", "", True)]})
    return out


def settings() -> dict:
    st = payment_ai.ai_status()
    on = st["enabled"]
    return {"enabled": on, "endpoint": st["endpoint"], "model": st["model"], "key_set": st["key_set"],
            "ready": bool(on and st["key_set"] and st["endpoint"] and st["model"])}


def catalog(c, can_edit=True) -> dict:
    ensure(c)
    items = [dict(s) for s in BUILTIN] + _custom(c)
    for s in items:
        if not s.get("custom"):
            s.pop("instructions", None)             # 内置技能的说明不需要发到浏览器
        s["offline"] = not s.get("custom")           # 内置技能都有不需要模型的模板做法
    runs = c.execute("SELECT COUNT(*), COALESCE(SUM(ok),0) FROM skill_runs").fetchone()
    return {"ok": True, "skills": items, "model": settings(), "can_edit": can_edit,
            "runs": {"total": runs[0], "ok": runs[1]}}


def save_model(p: dict) -> dict:
    """保存模型设置。密钥、地址、模型名与「AI 收款识别」共用一份，这里只多一个技能中心自己的开关。"""
    endpoint = (p.get("endpoint") or "").strip()
    if endpoint and not re.match(r"^https?://\S+$", endpoint):
        return {"ok": False, "message": "接口地址应该是 http:// 或 https:// 开头的完整地址"}
    payload = {k: p[k] for k in ("endpoint", "model", "api_key", "clear_key") if k in p}
    if "endpoint" in payload:
        payload["endpoint"] = endpoint
    payload["enabled"] = bool(p.get("enabled"))      # 总开关，收款识别、询盘要点等一起用
    r = payment_ai.save_ai_settings(payload)
    if not r.get("ok"):
        return r
    cfg = load_config()
    cfg.setdefault("skills", {})["enabled"] = bool(p.get("enabled"))
    save_config(cfg)
    return {"ok": True, "message": "模型设置已保存", "model": settings()}


def _find(c, sid: str):
    for s in BUILTIN:
        if s["id"] == sid:
            return s
    for s in _custom(c):
        if s["id"] == sid:
            return s
    return None


def customer_context(c, customer_id) -> str:
    """给模型看的客户资料：只取业务上用得着的几项，不带附件、不带邮件正文全文。"""
    cu = c.execute("SELECT * FROM customers WHERE id=?", (customer_id,)).fetchone()
    if not cu:
        return ""
    cu = dict(cu)
    lines = ["客户：%s" % (cu.get("company_name") or "")]
    for k, label in (("country", "国家"), ("contact_person", "联系人"), ("stage", "阶段"), ("importance", "级别"),
                     ("category", "分类"), ("products", "关注产品"), ("next_action", "下一步"), ("notes", "备注")):
        if cu.get(k):
            lines.append("%s：%s" % (label, str(cu[k])[:300]))
    try:
        for r in c.execute("SELECT f.label, v.value FROM ws_field_values v JOIN ws_fields f ON f.id=v.field_id "
                           "WHERE v.customer_id=? AND v.value<>''", (customer_id,)):
            lines.append("%s：%s" % (r[0], r[1]))
    except Exception:
        pass
    try:
        rows = c.execute("SELECT ts, kind, title, summary FROM activities WHERE customer_id=? "
                         "ORDER BY ts DESC LIMIT 8", (customer_id,)).fetchall()
        if rows:
            lines.append("最近往来：")
            lines += ["  %s %s %s" % ((r["ts"] or "")[:10], r["title"] or r["kind"], (r["summary"] or "")[:120]) for r in rows]
    except Exception:
        pass
    try:
        import receivable
        cc = receivable.customer_contracts(c, customer_id)
        for x in cc.get("items", [])[:5]:
            lines.append("合同 %s：总额 %s %s，已收 %s，未收 %s，出运：%s" % (
                x["contract_no"] or x["title"], x["currency"], x["contract_total"], x["received_total"],
                x["outstanding"], x["ship_label"]))
    except Exception:
        pass
    return "\n".join(lines)[:4000]


def build(c, p: dict):
    """返回 (skill, messages, error)。"""
    ensure(c)
    s = _find(c, str(p.get("skill") or ""))
    if not s:
        return None, None, "没有找到这个技能"
    vals = p.get("inputs") or {}
    parts = []
    for f in s["inputs"]:
        v = str(vals.get(f["key"]) or "").strip()
        if f["required"] and not v:
            return s, None, "请先填写「%s」" % f["label"]
        if f["kind"] == "select" and v and v not in f["options"]:
            v = f["options"][0]
        if v:
            parts.append("【%s】\n%s" % (f["label"], v[:6000]))
    cid = int(p.get("customer_id") or 0)
    if cid and s.get("use_customer"):
        ctx = customer_context(c, cid)
        if ctx:
            parts.append("【客户资料（来自工作台）】\n" + ctx)
    company = (load_config().get("company") or {})
    me = company.get("name_en") or company.get("name") or ""
    if me:
        parts.append("【我方公司】\n" + str(me)[:200])
    system = COMMON + "\n\n本次任务：" + s["instructions"]
    return s, [{"role": "system", "content": system}, {"role": "user", "content": "\n\n".join(parts)}], None


def prompt_text(c, p: dict) -> dict:
    s, msgs, err = build(c, p)
    if err:
        return {"ok": False, "message": err}
    return {"ok": True, "prompt": msgs[0]["content"] + "\n\n" + msgs[1]["content"]}


def call_model(messages, timeout=None) -> str:
    st = payment_ai.ai_settings()
    key = payment_ai.ai_key()
    body = {"model": st.get("model"), "temperature": 0.4, "messages": messages}
    req = urllib.request.Request(st.get("endpoint"), data=json.dumps(body).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + key})
    try:
        with __import__("netfix").urlopen(req, timeout=timeout or int(st.get("timeout") or 60)) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        hint = {401: "密钥不对或已失效", 403: "这个密钥没有权限用这个模型", 404: "接口地址或模型名不对",
                429: "调用太频繁或额度用完了"}.get(e.code, "")
        raise RuntimeError("模型接口返回 %d%s" % (e.code, "：" + hint if hint else "")) from None
    except urllib.error.URLError as e:
        raise RuntimeError("连不上模型接口：%s。到「系统设置 → 网络与访问 → 网络诊断」看看是哪一步不通" % str(e.reason)[:200]) from None
    except TimeoutError:
        raise RuntimeError("模型接口超时没有回应") from None
    try:
        text = data["choices"][0]["message"]["content"]
    except Exception:
        raise RuntimeError("模型接口返回的格式不认识（需要 OpenAI 兼容的 chat/completions 接口）") from None
    if isinstance(text, list):                       # 少数接口把内容拆成分段
        text = "".join(x.get("text", "") for x in text if isinstance(x, dict))
    return str(text or "").strip()


def test_model() -> dict:
    st = settings()
    if not (st["key_set"] and st["endpoint"] and st["model"]):
        return {"ok": False, "message": "请先填写接口地址、模型名和密钥并保存"}
    try:
        out = call_model([{"role": "user", "content": "只回复两个字母：OK"}], timeout=25)
        return {"ok": True, "message": "接口连通正常，模型回复：%s" % out[:30]}
    except RuntimeError as e:
        return {"ok": False, "message": str(e)}


def run(db, p: dict, username="") -> dict:
    """db 是一个「打开数据库」的函数（with db() as c）。调用模型可能要等几十秒，
    这段时间不占着数据库，别人照常能用。"""
    st = settings()
    if p.get("offline") or not st["ready"]:
        # 没有模型（或用户选了模板）：用内置模板直接出结果，不联网
        import skills_offline
        with db() as c:
            ensure(c)
            sk = _find(c, str(p.get("skill") or ""))
            if not sk:
                return {"ok": False, "message": "没有找到这个技能"}
            for f in sk["inputs"]:
                if f["required"] and not str((p.get("inputs") or {}).get(f["key"]) or "").strip():
                    return {"ok": False, "message": "请先填写「%s」" % f["label"]}
            r = skills_offline.draft(c, sk["id"], p.get("inputs") or {}, p.get("customer_id"))
            c.execute("INSERT INTO skill_runs(ts,username,skill,customer_id,ok,chars_in,chars_out,error) VALUES(?,?,?,?,?,?,?,?)",
                      (_now(), username, sk["name"] + "（模板）", int(p.get("customer_id") or 0) or None,
                       1 if r.get("ok") else 0, 0, len(r.get("text") or ""), "" if r.get("ok") else r.get("message", "")[:200]))
        if r.get("ok"):
            r["skill"] = sk["name"]
        return r
    with db() as c:
        s, msgs, err = build(c, p)
    if err:
        return {"ok": False, "message": err}
    chars_in = sum(len(m["content"]) for m in msgs)
    cid = int(p.get("customer_id") or 0) or None
    text, error = "", ""
    try:
        text = call_model(msgs)
        if not text:
            error = "模型没有返回内容"
    except RuntimeError as e:
        error = str(e)
    with db() as c:
        c.execute("INSERT INTO skill_runs(ts,username,skill,customer_id,ok,chars_in,chars_out,error) VALUES(?,?,?,?,?,?,?,?)",
                  (_now(), username, s["name"], cid, 0 if error else 1, chars_in, len(text), error[:200]))
    if error:
        # 模型连不上（断网、密钥失效、余额不足）时不让人干等：先用内置模板写一份，并说明原因
        fb = run(db, dict(p, offline=True), username)
        if fb.get("ok"):
            fb["fallback"] = error
            return fb
        return {"ok": False, "message": error}
    return {"ok": True, "text": text, "skill": s["name"], "model": st["model"], "mode": "model"}


# ---------------- 自己的技能 / 导入 SKILL.md ----------------
def parse_skill_md(text: str) -> dict:
    """解析 Claude 技能常见的 SKILL.md：开头 --- 之间的 name / description，其余是正文。"""
    text = (text or "").replace("\r\n", "\n").strip()
    name = desc = ""
    body = text
    m = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.S)
    if m:
        head, body = m.group(1), m.group(2).strip()
        mm = re.search(r"^name:\s*(.+)$", head, re.M)
        name = mm.group(1).strip().strip("\"'") if mm else ""
        mm = re.search(r"^description:\s*(.+(?:\n[ \t]+.+)*)", head, re.M)
        desc = re.sub(r"\s+", " ", mm.group(1)).strip().strip("\"'>|") .strip() if mm else ""
    if not name:
        mm = re.search(r"^#\s+(.+)$", body, re.M)
        name = mm.group(1).strip() if mm else ""
    return {"name": name[:40], "description": desc[:200], "instructions": body}


def save_custom(c, p: dict) -> dict:
    ensure(c)
    if p.get("skill_md"):
        parsed = parse_skill_md(p["skill_md"])
        p = dict(parsed, id=p.get("id"), source=(p.get("source") or "").strip(),
                 name=(p.get("name") or "").strip() or parsed["name"])
    name = (p.get("name") or "").strip()
    ins = (p.get("instructions") or "").strip()
    if not name:
        return {"ok": False, "message": "请给技能起个名字"}
    if len(ins) < 10:
        return {"ok": False, "message": "技能说明太短了：写清楚要它做什么、输出什么样"}
    if len(ins) > 20000:
        return {"ok": False, "message": "技能说明超过 2 万字，太长了。只保留核心的做事步骤即可"}
    desc = (p.get("description") or "").strip()[:200]
    src = (p.get("source") or "").strip()[:200]
    sid = int(str(p.get("id") or "0").lstrip("c") or 0)
    if sid:
        c.execute("UPDATE skills_custom SET name=?,description=?,instructions=?,source=?,updated_at=? WHERE id=?",
                  (name[:40], desc, ins, src, _now(), sid))
    else:
        if c.execute("SELECT COUNT(*) FROM skills_custom").fetchone()[0] >= 50:
            return {"ok": False, "message": "自己的技能最多 50 个"}
        sid = c.execute("INSERT INTO skills_custom(name,description,instructions,source,created_at,updated_at) "
                        "VALUES(?,?,?,?,?,?)", (name[:40], desc, ins, src, _now(), _now())).lastrowid
    return {"ok": True, "id": "c%d" % sid, "message": "技能已保存"}


def delete_custom(c, p: dict) -> dict:
    ensure(c)
    c.execute("DELETE FROM skills_custom WHERE id=?", (int(str(p.get("id") or "0").lstrip("c") or 0),))
    return {"ok": True}
