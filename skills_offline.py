# -*- coding: utf-8 -*-
"""技能的「内置模板」做法（v5.2）：不联网、不需要任何模型，每个内置技能都能直接出结果。

模板稿不如 AI 灵活，但有三个好处：马上能用、不花钱、内容全部来自你填的和系统里已有的数据
（合同号、金额、逾期天数直接取自合同与收款，不用再抄一遍）。
配置了模型之后，仍然可以选「用模板生成」。
"""
from __future__ import annotations

import re
from datetime import datetime

CJK = re.compile(r"[一-鿿]")


def _cust(c, cid):
    r = c.execute("SELECT * FROM customers WHERE id=?", (cid,)).fetchone() if cid else None
    return dict(r) if r else {}


def _hi(cu):
    name = (cu.get("contact_person") or "").strip()
    first = name.split()[0] if name and not CJK.search(name) else ""
    return "Hi %s," % first if first else "Hello,"


def _me():
    try:
        from core import load_config
        cfg = load_config()
        co = cfg.get("company") or {}
        return (co.get("name_en") or co.get("name") or "").strip()
    except Exception:
        return ""


def _sign():
    me = _me()
    return "Best regards,\n[你的名字]" + ("\n" + me if me else "")


def _lines(text):
    return [x.strip(" \t-•·*0123456789.、)）") for x in re.split(r"[\n；;]", text or "") if x.strip(" \t-•·*")]


def _zh_note(*texts):
    return "\n\n（提示：你填的内容里有中文，已原样放进邮件。发出前请把这些地方改成英文。）" if any(CJK.search(t or "") for t in texts) else ""


def _money(cur, v):
    return "%s %s" % (cur, format(v or 0, ",.2f"))


def _open_items(c, cid):
    try:
        import receivable
        return [x for x in receivable.aging(c)["items"] if x.get("customer_id") == cid] if cid else []
    except Exception:
        return []


# ---------------- 写邮件 ----------------
def cold_email(c, v, cid):
    cu = _cust(c, cid)
    company = cu.get("company_name") or "[客户公司名]"
    product = (v.get("product") or "").strip()
    about = (v.get("about") or "").strip()
    first = _lines(product)[0] if _lines(product) else "[产品]"
    why = about if about else "[一句话说明为什么找他们：他们在卖什么、和你的产品有什么关系]"
    me = _me() or "[你的公司]"
    body = ("Subject: %s for %s\n\n%s\n\n"
            "I'm writing because %s.\n\n"
            "We are %s, and we make %s. %s\n\n"
            "Would it be useful if I sent a price list and two or three reference photos? "
            "If someone else handles sourcing for this category, I'd appreciate a pointer to the right person.\n\n%s"
            % (first[:40], company, _hi(cu), why.rstrip("。. "), me, first,
               ("Key points: " + "; ".join(_lines(product)[1:4]) + ".") if len(_lines(product)) > 1 else "", _sign()))
    alt = "\n\n——\n备选主题行：\n· Quick question about %s's %s range\n· %s — supplier introduction" % (company, first[:30], first[:40])
    return body + alt + _zh_note(product, about), {}


NEED = [("数量", r"qty|quantity|pcs|pieces|数量|\d+\s*(只|个|台|套|箱)", "the quantity you have in mind"),
        ("目的港", r"port|destination|目的港|到.*港|CIF|CFR|DDP|DAP", "the destination port"),
        ("价格", r"price|usd|\$|eur|报价|单价|价格", ""),
        ("交期", r"lead time|delivery|days|交期|交货|天", ""),
        ("付款方式", r"payment|T/?T|L/?C|deposit|付款|预付|定金", ""),
        ("包装/定制", r"pack|logo|oem|custom|包装|定制|印", "any packaging or logo requirements"),
        ("样品", r"sample|样品|打样", "")]


def inquiry_reply(c, v, cid):
    cu = _cust(c, cid)
    inq, pts = v.get("inquiry") or "", v.get("points") or ""
    have = {k for k, pat, _ in NEED if re.search(pat, pts, re.I)}
    asked = {k for k, pat, _ in NEED if re.search(pat, inq, re.I)}
    bullets = "\n".join("- " + x for x in _lines(pts)) or "- [在这里写价格、MOQ、交期、付款方式]"
    ask = [q for k, pat, q in NEED if q and not re.search(pat, inq + pts, re.I)]
    body = ("Subject: Re: your inquiry\n\n%s\n\nThank you for your inquiry. Here is what I can confirm now:\n\n%s\n\n" % (_hi(cu), bullets))
    if ask:
        body += "To give you an exact quotation, could you let me know %s?\n\n" % (
            ask[0] if len(ask) == 1 else ", ".join(ask[:-1]) + " and " + ask[-1])
    body += "I can send a formal quotation sheet as soon as I have these details.\n\n" + _sign()
    todo = ["客户问到了、但你的要点里还没回应：" + "、".join(sorted(asked - have))] if asked - have else []
    miss = [k for k in ("价格", "交期", "付款方式") if k not in have]
    if miss:
        todo.append("报价常规三项里还没写：" + "、".join(miss))
    note = "\n\n——\n回复前请核对：\n" + "\n".join("· " + t for t in todo) if todo else "\n\n——\n要点齐全：价格、交期、付款方式都写了。"
    return body + note + _zh_note(pts), {}


def follow_up(c, v, cid):
    cu = _cust(c, cid)
    ctx, nth, val = (v.get("context") or "").strip(), v.get("nth") or "第 1 次", (v.get("value") or "").strip()
    hook = ("One update since my last email: %s." % val.rstrip("。. ")) if val else \
        "[给对方一个回复的理由：新价格、新认证、库存、展会——或一个具体的问题]"
    if nth.startswith("第 1"):
        body = "%s\n\n%s\n\nIs the quotation still under review on your side? If the price, quantity or delivery time is the sticking point, tell me which one and I'll see what we can do." % (_hi(cu), hook)
    elif nth.startswith("第 2"):
        body = "%s\n\n%s\n\nI understand priorities shift. Would it help if I revised the offer — for example a smaller trial quantity, or a different payment split?" % (_hi(cu), hook)
    else:
        body = ("%s\n\n%s\n\nI don't want to keep filling your inbox. If this project is on hold or you've gone with another supplier, "
                "a one-line reply is perfectly fine and I'll close the file on my side. If it's simply a matter of timing, let me know when to check back." % (_hi(cu), hook))
    return "Subject: Re: quotation follow-up\n\n" + body + "\n\n" + _sign() + \
        "\n\n——\n上次沟通：%s" % (ctx or "（未填）") + _zh_note(val), {}


def dunning(c, v, cid):
    cu = _cust(c, cid)
    level, detail, hist = v.get("level") or "友好提醒", (v.get("detail") or "").strip(), (v.get("history") or "").strip()
    today = datetime.now().strftime("%Y-%m-%d")
    items = [x for x in _open_items(c, cid) if (x.get("date") or "9999") < today]
    if items:
        lines = "\n".join("- %s, %s: %s, due %s (%d days overdue)" % (x["contract_no"] or x["title"], x["kind_label"] if not CJK.search(x["kind_label"]) else {"预付款": "advance payment", "见提单款": "payment against B/L", "尾款": "balance"}.get(x["kind_label"], "payment"),
                                                                    _money(x["currency"], x["amount"]), x["date"], x["days"]) for x in items)
        src = "（以下欠款明细取自「合同与收款」，共 %d 笔逾期）" % len(items)
    else:
        lines = "- " + (detail or "[合同号、金额、约定付款日、逾期天数]")
        src = "（这家客户在系统里没有逾期记录，用的是你填的内容）" if cid else "（没有选客户，用的是你填的内容）"
    if level == "友好提醒":
        body = ("%s\n\nA quick reminder that the following payment appears to be outstanding on our side:\n\n%s\n\n"
                "It may simply have crossed with this email. If it has already been sent, could you share the bank slip so we can trace it? "
                "If not, please let me know the date you expect to remit." % (_hi(cu), lines))
    elif level == "正式催收":
        body = ("%s\n\nOur records show the following payment is now overdue:\n\n%s\n\n"
                "Please arrange the remittance and send us the bank slip, or confirm a firm payment date by reply. "
                "We need the payment settled before we can release the next shipment or documents." % (_hi(cu), lines))
    else:
        body = ("%s\n\nDespite our earlier reminders, the following payment remains unpaid:\n\n%s\n\n"
                "Please settle the amount by [截止日期]. If we have not received payment or a confirmed schedule by then, "
                "we will have to suspend further shipments and hand the matter to our credit insurer. "
                "I would much prefer to resolve this directly with you, so please get in touch." % (_hi(cu), lines))
    return "Subject: Payment reminder" + (" — " + items[0]["contract_no"] if items and items[0]["contract_no"] else "") + "\n\n" + body + "\n\n" + _sign() + \
        "\n\n——\n" + src + ("\n之前的催款：" + hist if hist else ""), {}


PHRASES = [(r"\bdear friend\b", "「Dear friend」显得群发，换成对方的名字"), (r"\bkindly please\b", "「kindly please」重复，留一个"),
           (r"\bas soon as possible\b|\basap\b", "「as soon as possible」太含糊，写一个具体日期"), (r"\bplease be noted\b|\bpls\b|\bthx\b", "缩写和套话（pls / thx / please be noted）换成完整、自然的说法"),
           (r"\bhope this (e)?mail finds you well\b", "开头的客套话可以删掉，直接说事"), (r"\bdo not hesitate\b", "「do not hesitate to contact」是套话，可删"),
           (r"\bcheap(est)?\b", "「cheap」有廉价的意思，改用 competitive / affordable"), (r"\byou must\b|\byou should\b", "「you must / you should」语气生硬，改成 could you / please"),
           (r"!{2,}", "连续的感叹号去掉"), (r"\b\d{1,2}/\d{1,2}(/\d{2,4})?\b", "「11/12」这种日期各国读法不同，写成 12 Nov 或 2026-11-12")]


def polish(c, v, cid):
    d = (v.get("draft") or "").strip()
    out = []
    if CJK.search(d):
        out.append("草稿里有中文。**内置模板做不了翻译**——翻译需要 AI：点「复制提示词」贴到任意 AI 对话里，或请管理员配置模型。下面只检查格式。")
    words = len(re.findall(r"[A-Za-z']+", d))
    if words > 220:
        out.append("正文约 %d 词，偏长。商务邮件 150 词以内更容易被读完，把背景交代压缩成一句。" % words)
    if not re.match(r"\s*(subject:|hi\b|hello\b|dear\b)", d, re.I):
        out.append("开头没有称呼（Hi + 名字）。")
    if not re.search(r"(regards|sincerely|thanks|thank you|cheers)[,\s]*\n?.{0,60}$", d, re.I | re.S):
        out.append("结尾没有落款。")
    if not re.search(r"\?", d) and not re.search(r"\bplease\b|\bcould you\b|\blet me know\b", d, re.I):
        out.append("全文没有一个问题或请求——对方看完不知道要做什么。结尾加一个具体的下一步。")
    caps = re.findall(r"\b[A-Z]{5,}\b", d)
    if caps:
        out.append("全大写的词（%s）像在喊，改成正常大小写。" % "、".join(sorted(set(caps))[:4]))
    for pat, tip in PHRASES:
        if re.search(pat, d, re.I):
            out.append(tip + "。")
    long_s = [s for s in re.split(r"(?<=[.!?])\s+", d) if len(s.split()) > 35]
    if long_s:
        out.append("有 %d 句超过 35 个词，拆成两句更好读。第一句是：「%s…」" % (len(long_s), long_s[0][:60]))
    if not out:
        out.append("格式上没有发现问题：有称呼、有落款、有明确的下一步，长度合适。")
    return "检查结果（%d 条）\n\n" % len(out) + "\n".join("%d. %s" % (i + 1, t) for i, t in enumerate(out)) + \
        "\n\n——\n这是按规则做的格式检查，看不出语法错误和用词是否地道；那需要 AI。", {}


# ---------------- 整理信息 ----------------
def customer_brief(c, v, cid):
    if not cid:
        return None, {"message": "请先在上面选一家客户"}
    import skills
    ctx = skills.customer_context(c, cid)
    cu = _cust(c, cid)
    today = datetime.now().strftime("%Y-%m-%d")
    steps = []
    try:
        n = c.execute("SELECT COUNT(*) FROM inquiries WHERE customer_id=? AND status='pending'", (cid,)).fetchone()[0]
        if n:
            steps.append("有 %d 封询盘还没回——先回询盘。" % n)
    except Exception:
        pass
    items = _open_items(c, cid)
    over = [x for x in items if (x.get("date") or "9999") < today]
    if over:
        steps.append("有 %d 笔款已逾期，合计 %s——发催款邮件（可用「催款邮件」技能）。" % (len(over), _money(over[0]["currency"], sum(x["amount"] for x in over))))
    elif items:
        steps.append("还有 %d 笔款未收，最近一笔约定 %s。" % (len(items), min((x["date"] for x in items if x["date"]), default="未排期")))
    if cu.get("next_action"):
        steps.append("已记下的下一步：%s%s" % (cu["next_action"], "（%s）" % cu["next_action_at"][:10] if cu.get("next_action_at") else ""))
    last = (cu.get("last_contact_at") or cu.get("updated_at") or "")[:10]
    if last:
        try:
            days = (datetime.now() - datetime.strptime(last, "%Y-%m-%d")).days
            if days >= 10 and not steps:
                steps.append("已经 %d 天没有往来——发一封跟进（可用「跟进邮件」技能）。" % days)
        except ValueError:
            pass
    if not steps:
        steps.append("目前没有待处理的事项。")
    extra = (v.get("extra") or "").strip()
    return "%s\n\n【建议的下一步】\n%s%s" % (ctx, "\n".join("%d. %s" % (i + 1, s) for i, s in enumerate(steps)),
                                      "\n\n【你的补充】\n" + extra if extra else ""), {}


QUOTE = [("品名规格", r"model|spec|size|material|规格|型号|材质|尺寸"), ("数量", r"qty|quantity|pcs|数量|\d+\s*(只|个|台|套)"),
         ("单价与币种", r"(usd|eur|cny|rmb|gbp|\$|€|¥)\s*[\d.]+|[\d.]+\s*(usd|eur|cny|rmb)|单价"),
         ("贸易术语及港口", r"\b(fob|cif|cfr|exw|ddp|dap|fca)\b"), ("付款方式", r"t/?t|l/?c|deposit|balance|付款|预付|定金|尾款"),
         ("交期", r"lead time|delivery|within \d+|\d+\s*(days|天)|交期|交货"), ("报价有效期", r"valid|validity|有效期"),
         ("包装", r"pack|carton|ctn|包装|外箱|唛头"), ("最小起订量", r"moq|minimum order|起订"), ("样品政策", r"sample|样品"),
         ("认证/检测", r"\b(ce|fda|rohs|lfgb|reach|iso|sgs|bsci)\b|认证|检测")]


def quote_check(c, v, cid):
    q = v.get("quote") or ""
    ok = [k for k, pat in QUOTE if re.search(pat, q, re.I)]
    miss = [k for k, _ in QUOTE if k not in ok]
    warn = []
    terms = set(t.upper() for t in re.findall(r"\b(fob|cif|cfr|exw|ddp|dap|fca)\b", q, re.I))
    if len(terms) > 1:
        warn.append("出现了多个贸易术语（%s），确认每个价格对应哪一个。" % "、".join(sorted(terms)))
    if terms and not re.search(r"\b(fob|cif|cfr|ddp|dap|fca)\s+[A-Z][a-z]+", q):
        warn.append("贸易术语后面没有写港口或地点（例如 FOB Ningbo）。")
    curs = set(x.upper() for x in re.findall(r"\b(usd|eur|cny|rmb|gbp)\b", q, re.I))
    if len(curs) > 1:
        warn.append("出现了多种币种（%s）。" % "、".join(sorted(curs)))
    if re.search(r"t/?t", q, re.I) and not re.search(r"\d+\s*%", q):
        warn.append("写了 T/T 但没有写比例（例如 30% 预付、70% 见提单）。")
    sug = {"报价有效期": "This quotation is valid for 30 days from the date above.", "最小起订量": "MOQ: [数量] pcs per model.",
           "样品政策": "Samples: [免费/收费]，freight collect; sample lead time [天数] days.", "交期": "Lead time: [天数] days after receipt of deposit.",
           "付款方式": "Payment: 30% T/T deposit, 70% against copy of B/L.", "贸易术语及港口": "Price term: FOB [港口].",
           "包装": "Packing: [内盒/外箱规格]，[数量] pcs per carton."}
    out = "已写明（%d/%d）：%s\n\n缺少的（%d）：%s" % (len(ok), len(QUOTE), "、".join(ok) or "无", len(miss), "、".join(miss) or "无")
    if warn:
        out += "\n\n含糊或矛盾的：\n" + "\n".join("· " + w for w in warn)
    lines = [sug[k] for k in miss if k in sug]
    if lines:
        out += "\n\n可以直接补上的句子：\n" + "\n".join("· " + x for x in lines)
    return out + "\n\n——\n这是按关键词做的检查：能看出有没有写，看不出写得对不对；也不评价价格高低。", {}


ACT = re.compile(r"要|需|请|得|记得|安排|发|寄|报|确认|回复|跟进|准备|催|订|改|问|send|confirm|quote|follow|check|prepare|ship|reply", re.I)
DATE = re.compile(r"(\d{1,2}\s*月\s*\d{1,2}\s*[日号]?|周[一二三四五六日天]|星期[一二三四五六日天]|下周[一二三四五六日天]?|明天|后天|今天|月底|本周|下周|\d{4}-\d{2}-\d{2})")


def call_notes(c, v, cid):
    ls = _lines(v.get("notes") or "")
    if not ls:
        return None, {"message": "请先填写原始记录"}
    cu = _cust(c, cid)
    todos = []
    for x in ls:
        if ACT.search(x):
            m = DATE.search(x)
            todos.append({"title": x[:80], "when": m.group(1) if m else "待定"})
    out = "【纪要】%s\n%s\n\n【待办】\n%s" % (
        "　" + cu["company_name"] if cu.get("company_name") else "", "\n".join("· " + x for x in ls),
        "\n".join("- [待定] %s（%s）" % (t["title"], t["when"]) for t in todos) or "（没有识别出需要做的事）")
    return out + "\n\n——\n按规则整理：含有「要、请、发、寄、确认、报价」等动作词的句子算作待办。负责人请自己填。", \
        {"todos": [{"title": t["title"], "customer_id": cid or None} for t in todos]}


OFFLINE = {"cold_email": cold_email, "inquiry_reply": inquiry_reply, "follow_up": follow_up, "dunning": dunning,
           "polish": polish, "customer_brief": customer_brief, "quote_check": quote_check, "call_notes": call_notes}
KIND = {"cold_email": "邮件模板", "inquiry_reply": "邮件模板", "follow_up": "邮件模板", "dunning": "邮件模板",
        "polish": "格式检查", "customer_brief": "资料汇总", "quote_check": "逐项检查", "call_notes": "规则整理"}


def draft(c, skill_id, inputs, customer_id):
    fn = OFFLINE.get(skill_id)
    if not fn:
        return {"ok": False, "no_offline": True,
                "message": "自己建的和导入的技能只有一段给 AI 的说明，没有模板可用。请点「复制提示词」贴到任意 AI 对话里，或请管理员配置模型。"}
    text, extra = fn(c, inputs or {}, int(customer_id or 0))
    if text is None:
        return {"ok": False, "message": extra.get("message", "生成不了")}
    return dict({"ok": True, "text": text, "mode": "offline", "kind": KIND.get(skill_id, "模板")}, **extra)
