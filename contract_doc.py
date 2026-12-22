# -*- coding: utf-8 -*-
"""法务审定《外贸销售合同模板》中英双语 Word (.docx) 零依赖生成器。

支持：
1. 从「自动报价模块」导出的完整法务合同 + 附件一《报价单》(Annex I: Quotation List)。
2. 兼容「回款跟踪」模块现有 `receivable.contract_docx(...)` 调用及单测断言（全文仅保留 1 张 5 列表格）。
"""
from __future__ import annotations

import io
import zipfile
from datetime import datetime
from xml.sax.saxutils import escape

DEFAULT_SELLER = "Beijing Duowei EISPT International Project Technology Co., Ltd"
DEFAULT_SELLER_CN = "北京多维艾斯特国际工程技术有限公司"
DEFAULT_SELLER_ADDR = "Building No.14, Block 16,188 West Road, South 4th Ring Road, Fengtai District, Beijing, P.R. China"
DEFAULT_ALTER_MAILBOX = "sales@duowei.net.cn"


def _p(text: str, bold: bool = False, size: int = 20, align: str = "", space: int = 70, indent: int = 0) -> str:
    rpr = (
        "<w:rPr><w:rFonts w:ascii=\"Calibri\" w:hAnsi=\"Calibri\" w:eastAsia=\"Microsoft YaHei\"/>"
        "%s<w:sz w:val=\"%d\"/><w:szCs w:val=\"%d\"/></w:rPr>" % ("<w:b/>" if bold else "", size, size)
    )
    ind = "<w:ind w:firstLine=\"%d\"/>" % indent if indent else ""
    jc = "<w:jc w:val=\"%s\"/>" % align if align else ""
    ppr = "<w:pPr>%s%s<w:spacing w:after=\"%d\" w:line=\"276\" w:lineRule=\"auto\"/></w:pPr>" % (jc, ind, space)
    return "<w:p>%s<w:r>%s<w:t xml:space=\"preserve\">%s</w:t></w:r></w:p>" % (ppr, rpr, escape(str(text)))


def _h(cn: str, en: str) -> list[str]:
    return [
        _p(cn, bold=True, size=22, space=40),
        _p(en, bold=True, size=20, space=70),
    ]


def _table(rows: list, widths: list) -> str:
    border = "".join(
        "<w:%s w:val=\"single\" w:sz=\"4\" w:space=\"0\" w:color=\"808080\"/>" % k
        for k in ("top", "left", "bottom", "right", "insideH", "insideV")
    )
    out = [
        "<w:tbl><w:tblPr><w:tblW w:w=\"%d\" w:type=\"dxa\"/><w:tblBorders>%s</w:tblBorders></w:tblPr><w:tblGrid>%s</w:tblGrid>"
        % (sum(widths), border, "".join("<w:gridCol w:w=\"%d\"/>" % w for w in widths))
    ]
    for ri, row in enumerate(rows):
        out.append("<w:tr>")
        for ci, cell in enumerate(row):
            align = "right" if ci >= 2 and ri > 0 else ("center" if ci == 0 else "")
            out.append(
                "<w:tc><w:tcPr><w:tcW w:w=\"%d\" w:type=\"dxa\"/></w:tcPr>%s</w:tc>"
                % (widths[ci], _p(str(cell), bold=(ri == 0 or ri == len(rows) - 1), size=18, align=align, space=40))
            )
        out.append("</w:tr>")
    out.append("</w:tbl>")
    return "".join(out)


def _money(v) -> str:
    return "{:,.2f}".format(float(v or 0))


def _pct_str(v: float) -> str:
    val = float(v or 0) * 100.0
    if abs(val - round(val)) < 1e-6:
        return f"{int(round(val))}%"
    return f"{val:.1f}%"


def build_sales_contract_docx(meta: dict, items: list[dict]) -> bytes:
    """生成完整 19 条中英双语外贸销售合同 + 附件一《报价单》的 OOXML .docx 字节。"""
    blank = "[To Be Confirmed]"
    cur = str(meta.get("currency") or "USD")
    cur_label = "US DOLLAR" if cur.upper() == "USD" else cur.upper()
    total_val = float(meta.get("contract_total") or 0)
    total_str = _money(total_val)
    fx_val = meta.get("fx_rate")
    fx_str = f"{float(fx_val):.4f}".rstrip("0").rstrip(".") if fx_val else "XXX"

    cno = meta.get("contract_no") or "XXX"
    po_no = meta.get("po_no") or ""
    signed_at = meta.get("signed_at") or "Beijing"
    date_str = meta.get("date") or datetime.now().strftime("%Y-%m-%d")

    buyer_name = meta.get("buyer_name") or blank
    buyer_addr = meta.get("buyer_address") or meta.get("buyer_country") or blank
    buyer_contact = meta.get("buyer_contact") or ""

    seller_name = (meta.get("seller_name") or "").strip() or DEFAULT_SELLER
    seller_addr = (meta.get("seller_address") or "").strip() or DEFAULT_SELLER_ADDR
    beneficiary_cn = (meta.get("beneficiary_cn") or "").strip() or DEFAULT_SELLER_CN
    beneficiary_en = (meta.get("beneficiary_en") or "").strip() or seller_name.upper()

    incoterm = meta.get("incoterm") or "FOB Tianjin"
    port = meta.get("port") or ""
    trade_term = f"{incoterm} {port}".strip() if port and port.lower() not in incoterm.lower() else incoterm
    lead_days = int(meta.get("lead_days") or 30)
    etd = meta.get("etd") or ""
    eta = meta.get("eta") or ""

    adv_pct = float(meta.get("advance_pct") if meta.get("advance_pct") is not None else 0.30)
    bal_pct = float(meta.get("balance_pct") or 0.0)
    bl_pct = float(meta.get("bl_pct") or 0.0)
    ret_pct = float(meta.get("retention_pct") or 0.0)
    ret_days = int(meta.get("retention_days") or 0)
    if bal_pct <= 0 and bl_pct <= 0 and ret_pct <= 0:
        bal_pct = max(0.0, round(1.0 - adv_pct, 4))

    bank_name = meta.get("bank_name") or "XXX"
    swift_code = meta.get("swift_code") or "XXX"
    account_no = meta.get("account_no") or "XXX"
    remark = (meta.get("remark") or "").strip()

    body = [
        _p("销售合同", bold=True, size=34, align="center", space=20),
        _p("SALES CONTRACT", bold=True, size=26, align="center", space=180),
        _p(f"合同号(Contract No.): {cno}" + (f"    PO No.: {po_no}" if po_no else ""), bold=True),
        _p(f"地点(Signed at): {signed_at}        日期(Date): {date_str}", space=110),
        _p(f"买方(Buyer): {buyer_name}", bold=True),
        _p(f"地址(Address): {buyer_addr}" + (f"    联系人(Contact): {buyer_contact}" if buyer_contact else ""), space=90),
        _p(f"卖方(Seller): {seller_name}", bold=True),
        _p(f"地址(Address): {seller_addr}", space=120),
        _p("本合同经买卖双方商订，同意按照下列条款签署本合同，并承诺严格按照约定履行合同。"),
        _p("本合同未经特别说明，合同范围内的所有产品及服务原产国均为中国，均按照中国标准执行。"),
        _p(
            "Following terms are negotiated by the Buyers and the Sellers, both parties agree to sign and execute the contract "
            "in strict accordance with the clauses. Without special declaration, all goods and services within the scope of the "
            "contract are originated from China by following the standards of China.",
            space=120,
        ),
    ]

    # Article 1
    body += _h("第一条 供货要求", "ARTICLE ONE: SCOPE OF WORK")
    body.append(_p("1.1 材料供应：卖方根据双方共同确认的图纸、BOQ清单、技术规格书等文件，按照相关文件的要求组织生产、包装、发运等，并按照合同约定完成交付。"))
    body.append(_p("1.1 Supply of Material: The Seller shall organize the production, packaging, and loading at the factory in accordance with drawings, BOQ lists, and technical specifications jointly confirmed by both parties.", space=100))

    # Article 2
    body += _h("第二条 计价方式", "ARTICLE TWO: PRICING OF THE CONTRACT")
    body.append(_p(f"2.1 本合同金额为：{cur} {total_str}，计价币种为：{cur_label}。本合同签订之日美元对人民币汇率为：{fx_str}。"))
    body.append(_p("2.2 合同数量以双方确认的深化图纸或清单为依据，并以附件一《产品报价单》单价作为计价依据（固定单价合同，可按最终确认数量调整总价）。"))
    body.append(_p("2.3 在合同有效期内，若美元兑人民币汇率、原材料价格或海运费较签订之日波动幅度超过 ±3%，或发生双方确认的范围变更/不可抗力变更，双方协商调整合同价格。"))
    body.append(_p(f"2.1 The contract amount is {cur} {total_str}; Currency in {cur_label}. The exchange rate of USD to CNY on the date of signing is {fx_str}."))
    body.append(_p("2.2 Fixed Unit Price contract: The quantity shall be subject to confirmed shop drawings/BOQ and valued at unit prices in Annex I Quotation List."))
    body.append(_p("2.3 Price adjustment applies if USD/CNY rate, raw material price, or sea freight fluctuates by more than ±3%, or upon mutually confirmed scope variation or force majeure.", space=100))

    # Article 3
    body += _h("第三条 产品的基本信息", "ARTICLE THREE: BASIC INFORMATION OF CONTRACT GOODS")
    body.append(_p("本合同包含的产品品名、规格、计量单位、数量与单价等信息详见附件一《产品报价单》。"))
    body.append(_p("Details of the goods' name, specifications, measurement units, quantities and unit prices are specified in Annex I: Quotation List.", space=100))

    # Article 4
    body += _h("第四条 交付计划", "ARTICLE FOUR: DELIVERY SCHEDULE")
    ship_sched = (f"（预计开船 ETD: {etd}  预计到港 ETA: {eta}）" if (etd or eta) else "")
    body.append(_p(f"4.1 卖方收到预付款及双方确认图纸具备生产条件后的 {lead_days} 日（不含中国春节假期）内在卖方工厂开始装货{ship_sched}。"))
    body.append(_p("4.2 本合同货物允许转运和分批装运。完成生产后免费保管期不超过 30 日，买方逾期提货或卖方自身原因逾期交货，每日按逾期货值的 0.5% 计付保管费或违约金，累计不超过合同总额 3%。"))
    body.append(_p(f"4.1 Upon receipt of advance payment and approval of shop drawings, the Seller shall start loading within {lead_days} days (excluding Chinese New Year Holiday)."))
    body.append(_p("4.2 Transshipment and partial shipment are permitted. Storage free up to 30 calendar days; delay liquidated damages/storage fee is 0.5%/day, capped at 3% of total contract value.", space=100))

    # Article 5
    body += _h("第五条 交付与包装", "ARTICLE FIVE: DELIVERY & PACKAGING")
    body.append(_p(f"5.1 本合同适用的贸易术语为：{trade_term}。"))
    body.append(_p("5.2 包装：捆装，木箱包装，铁托架包装（钢托盘），部分货物允许裸装。唛头按照多维标准化唛头执行。"))
    body.append(_p(f"5.1 Trade terms under the contract: {trade_term}."))
    body.append(_p("5.2 Packaging: Bundle, plywood box, steel pallet packaging; some goods without packaging acceptable. Shipping mark per Seller's standard.", space=100))

    # Article 6
    body += _h("第六条 保险", "ARTICLE SIX: INSURANCE")
    body.append(_p("6.1 按照《2020年国际贸易术语解释通则》（INCOTERMS 2020）执行。 / Implementation in accordance with INCOTERMS 2020.", space=100))

    # Article 7
    body += _h("第七条 付款方式", "ARTICLE SEVEN: PAYMENT (T/T)")
    pay_idx = 1
    if adv_pct > 0:
        adv_amt = _money(total_val * adv_pct)
        body.append(_p(f"7.{pay_idx} 买方在合同签订后 7 日内以电汇支付合同金额的 {_pct_str(adv_pct)}（{cur} {adv_amt}）作为预付款。"))
        body.append(_p(f"7.{pay_idx} The Buyer shall pay {_pct_str(adv_pct)} of contract value ({cur} {adv_amt}) as advance payment by T/T within 7 calendar days after signing."))
        pay_idx += 1
    if bal_pct > 0:
        bal_amt = _money(total_val * bal_pct)
        body.append(_p(f"7.{pay_idx} 发运前 7 日，买方以电汇支付合同金额的 {_pct_str(bal_pct)}（{cur} {bal_amt}）作为余款。"))
        body.append(_p(f"7.{pay_idx} Within 7 calendar days before factory loading, the Buyer shall pay {_pct_str(bal_pct)} ({cur} {bal_amt}) as balance by T/T."))
        pay_idx += 1
    if bl_pct > 0:
        bl_amt = _money(total_val * bl_pct)
        body.append(_p(f"7.{pay_idx} 见提单副本支付合同金额的 {_pct_str(bl_pct)}（{cur} {bl_amt}）。 / {_pct_str(bl_pct)} ({cur} {bl_amt}) against copy of B/L."))
        pay_idx += 1
    if ret_pct > 0:
        ret_amt = _money(total_val * ret_pct)
        body.append(_p(f"7.{pay_idx} 质保金 {_pct_str(ret_pct)}（{cur} {ret_amt}），提单日后 {ret_days} 天支付。 / {_pct_str(ret_pct)} retention payable {ret_days} days after B/L date."))
    body.append(_p("", space=40))

    # Article 8
    body += _h("第八条 收款账户银行信息", "ARTICLE EIGHT: BANK INFORMATION")
    body.append(_p(f"8.1 卖方银行名称(BANK NAME): {bank_name}    银行代码(SWIFT CODE): {swift_code}"))
    body.append(_p(f"    账号(A/C NO.): {account_no}    受益人(BENEFICIARY): {beneficiary_cn} / {beneficiary_en}"))
    body.append(_p(f"8.2 账户变更唯一指定发布及确认邮箱：{DEFAULT_ALTER_MAILBOX}，未经前述邮箱确认的账户变更视为无效。"))
    body.append(_p(f"8.2 The sole mailbox for issuing and confirmation of Seller bank account alteration is: {DEFAULT_ALTER_MAILBOX}. Any change unconfirmed by this mailbox is invalid.", space=100))

    # Article 9 - 18 condensed cleanly in bilingual form retaining every legal clause & cap
    clauses_9_18 = [
        ("第九条 质量责任", "ARTICLE NINE: QUALITY RESPONSIBILITY",
         "9.1 卖方保证产品质量满足双方确认的标准；质保期自最后一批次出厂起算，仅对产品自身质量缺陷负责。运输损坏（由保险理赔）、目的国掏箱卸货损坏、未按要求存储或安装及非正常使用/环境导致的损坏不属于卖方质保范围。",
         "9.1 The Seller warrants product compliance with agreed standards from last batch factory exit for material defects only. Transit damage, unstuffing/unloading damage, improper storage/installation, and abnormal use are excluded."),
        ("第十条 技术文件", "ARTICLE TEN: TECHNICAL DOCUMENTS",
         "本合同涉及的技术文件包括但不限于报价单、图纸、规格说明、BOQ清单等经双方确认的文件。",
         "Technical documents include quotations, drawings, specifications, BOQ lists and other mutually confirmed documents."),
        ("第十一条 货物检验", "ARTICLE ELEVEN: INSPECTION",
         "11.1 卖方出厂前全面检验并签发合格证；买方有权提前 5 日通知委派人员到卖方工厂终验，逾期验收视为合格。11.2 本合同不含第三方权威机构检测费，如需检测费用由买方承担。",
         "11.1 The Seller conducts pre-shipment inspection and issues quality certificate; Buyer may inspect at Seller's factory with 5 days' prior notice. 11.2 Third-party inspection fees are borne by the Buyer."),
        ("第十二条 违约责任", "ARTICLE TWELVE: BREACH OF CONTRACT",
         "12.1 任何一方无故提前终止合同应赔偿守约方全部损失。12.2 定制产品不具通用性，买方不得以任何理由拒付或拖延付款；质量异议须在收货后 15 个日历日内书面提出，逾期视为合格。12.3 买方延期付款每日按逾期金额 0.5% 支付违约金（上限合同总额 3%），达上限时卖方有权单方解除合同且不退已收款项，违约期遇原料涨价卖方有权调价。",
         "12.1 Early termination without cause entitles compensation for all losses. 12.2 Goods are customized; quality claims must be submitted within 15 calendar days after receipt. 12.3 Buyer payment delay incurs 0.5%/day fine (capped at 3%), upon which Seller may terminate without refund and adjust prices if raw material costs rise."),
        ("第十三条 免责条款", "ARTICLE THIRTEEN: DISCLAIMER & FORCE MAJEURE",
         "13.1 受 CISG 约定不可抗力影响的一方应在 2 个日历日内通知对方并在 14 个日历日内提供官方证明，顺延履约或协商终止。13.2 非不可抗力且非对方责任导致的第三方检验、运输、保险等事项，另一方仅协助处理而不承担连带赔偿责任。",
         "13.1 CISG Force Majeure shall be notified within 2 calendar days with official proof within 14 calendar days. 13.2 Non-responsible party bears no joint liability for third-party transit, insurance or inspection."),
        ("第十四条 合同争议", "ARTICLE FOURTEEN: CONTRACTUAL DISPUTES",
         "14.1 履约争议须在 5 个日历日内书面提交影像等证明，接收方 5 个日历日内给出合理方案；处理期间可暂停履约，相应延期及损失由责任方承担。",
         "14.1 Disputes require written evidence within 5 calendar days and response within 5 calendar days; losses/delays are borne by the responsible party."),
        ("第十五条 仲裁", "ARTICLE FIFTEEN: ARBITRATION",
         "15.1 协商不成则提交新加坡国际仲裁中心（SIAC），仲裁文件为英语，适用中国大陆法律，裁决终局有效，费用由败诉方承担；仲裁期间非争议条款继续执行。",
         "15.1 Unresolved disputes shall be submitted to Singapore International Arbitration Center (SIAC) in English under the laws of Chinese mainland; arbitral award is final and non-disputed clauses remain effective."),
        ("第十六条 索赔", "ARTICLE SIXTEEN: CLAIMS",
         "16.1 书面索赔提出即生效，逾期 1 个月未正式答复视为接受；质量索赔卖方需于收到证明后 5 个工作日内答复，重大分歧由双方共同委托第三方权威机构检测为准。16.2 本合同项下累计索赔与罚款总额不超过合同总金额的 3%。",
         "16.1 Written claims unanswered within 1 month are deemed accepted; quality claims answered within 5 working days. 16.2 Cumulative claims and fines under this contract shall not exceed 3% of the total contract value."),
        ("第十七条 合同生效及有效期", "ARTICLE SEVENTEEN: EFFECTIVENESS & VALIDITY",
         "17.1 本合同经双方签字且卖方收到首期款项之日起生效至履约完毕止；一式两份各执一份。17.2 采用中英双语，如有歧义以英文解释为准。",
         "17.1 Effective upon signature by both parties and receipt of first payment, in two original copies. 17.2 Bilingual Chinese/English; the English version shall prevail for any ambiguity."),
        ("第十八条 合同变更", "ARTICLE EIGHTEEN: ALTERATION OF CONTRACT",
         "18.1 未经双方签署书面变更协议的变更无效；买方发起设计、运输、交货地或数量等变更须提前至少 30 个日历日书面通知，所增成本与工期由买方承担，卖方于 30 个日历日内提出价格或交期调整方案并签署补充协议。",
         "18.1 Modifications require signed written agreement. Buyer-initiated variations require 30 calendar days' advance written notice, with cost and lead time borne by Buyer."),
    ]
    for cn_h, en_h, cn_p, en_p in clauses_9_18:
        body += _h(cn_h, en_h)
        body.append(_p(cn_p))
        body.append(_p(en_p, space=85))

    # Article 19 + Sole Annex I Quotation Table + Signatures
    body += _h("第十九条 合同附件", "ARTICLE NINTEEN: ANNEXES OF CONTRACT")
    body.append(_p("附件为本合同不可分割的组成部分，具有同等法律效力；若合同条款与附件不一致，以附件为准。"))
    body.append(_p("Annexes are integral parts of this Contract with equal legal force; in case of inconsistency, the Annex shall prevail.", space=90))

    body.append(_p("附件一：《产品报价单》 / Annex I: Quotation List", bold=True, size=24, align="center", space=90))
    goods = [["No.", "品名与规格 Description & Spec", "数量 Qty", f"单价 Unit Price ({cur})", f"金额 Amount ({cur})"]]
    for n, it in enumerate(items or [], 1):
        name = (it.get("name") or it.get("profile_name") or it.get("item") or "").strip()
        spec = (it.get("spec_summary") or "").strip()
        desc = f"{name} ({spec})" if spec and spec not in name else (name or "Building Materials")
        qty = float(it.get("qty") or it.get("qty_sqm") or 0)
        unit = str(it.get("unit") or ("㎡" if it.get("qty_sqm") is not None else ""))
        qty_str = ("%s %s" % ("{:,.2f}".format(qty).rstrip("0").rstrip("."), unit)).strip() if qty else ""
        up = float(it.get("unit_price") if it.get("unit_price") is not None else (it.get("unit_price_fx") or 0))
        sub = float(it.get("amount") if it.get("amount") is not None else (it.get("subtotal_fx") or qty * up))
        goods.append([n, desc, qty_str, _money(up), _money(sub)])

    # Optional ancillary fee rows (only included when positive, so receivable tests with no extra fees stay exact 3 rows)
    for fee_lbl, fee_val in (meta.get("extra_rows") or []):
        fv = float(fee_val or 0)
        if fv > 0.005:
            goods.append([len(goods), fee_lbl, "1 Lot", _money(fv), _money(fv)])

    if len(goods) == 1:
        goods.append([1, meta.get("title") or "Metal Envelope System Materials", "", "", total_str])
    goods.append(["", "合计 Total", "", "", total_str])
    body.append(_table(goods, [700, 3900, 1500, 1700, 1700]))
    if remark:
        body.append(_p(f"备注 Remark: {remark}", space=100))
    body.append(_p("", space=140))
    body.append(_p("买方签章 (Buyer's Signature): ____________________        卖方签章 (Seller's Signature): ____________________"))
    body.append(_p(f"日期 (Date): ____________________                           日期 (Date): {date_str}"))

    doc = (
        "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>"
        "<w:document xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\"><w:body>%s"
        "<w:sectPr><w:pgSz w:w=\"11906\" w:h=\"16838\"/><w:pgMar w:top=\"1200\" w:right=\"1150\" w:bottom=\"1200\""
        " w:left=\"1150\" w:header=\"700\" w:footer=\"700\" w:gutter=\"0\"/></w:sectPr></w:body></w:document>"
    ) % "".join(body)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(
            "[Content_Types].xml",
            "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>"
            "<Types xmlns=\"http://schemas.openxmlformats.org/package/2006/content-types\">"
            "<Default Extension=\"rels\" ContentType=\"application/vnd.openxmlformats-package.relationships+xml\"/>"
            "<Default Extension=\"xml\" ContentType=\"application/xml\"/>"
            "<Override PartName=\"/word/document.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml\"/>"
            "</Types>",
        )
        z.writestr(
            "_rels/.rels",
            "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>"
            "<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\">"
            "<Relationship Id=\"rId1\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument\" Target=\"word/document.xml\"/>"
            "</Relationships>",
        )
        z.writestr("word/document.xml", doc)
    return buf.getvalue()
