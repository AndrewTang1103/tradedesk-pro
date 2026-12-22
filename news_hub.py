# -*- coding: utf-8 -*-
"""国内外主流媒体 RSS 聚合与站内全文阅读引擎（v7.1）。

特性：
1. 6 大频道（时政 / 外贸 / 财经 / 科技 / 销售 / 管理）× 20 路国内外主流 RSS/Atom 订阅源。
2. 修复网络层调用，基于 netfix.urlopen 支持 gzip/deflate 解压、多线程并发抓取与 XML 容错清洗。
3. 内置零依赖 HTML 安全清洗器与 Readability 正文抽取器：优先写入/按需抓取完整正文，提供站内无干扰阅读。
"""
from __future__ import annotations

import gzip
import hashlib
import html as html_lib
import io
import json
import re
import threading
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser

from core import load_config, log, now_str, save_config
import netfix

CATEGORIES = {
    "politics": "时政要闻",
    "trade": "外贸出海",
    "finance": "财经商业",
    "tech": "前沿科技",
    "sales": "销售实战",
    "management": "企业管理",
    "podcast": "国外播客",
    "video": "热点视频",
    "x_hot": "X 热点",
}

LEGACY_CAT_MAP = {
    "macro": "trade",
    "steel": "trade",
    "shipping": "trade",
    "fx_tariff": "trade",
    "overseas": "trade",
}

# (name, category, url, region[cn/global], lang[zh/en])
DEFAULT_SOURCES = [
    # 时政要闻
    ("中新网 · 时政要闻", "politics", "https://www.chinanews.com.cn/rss/importnews.xml", "cn", "zh"),
    ("Google News · 全球时政中文", "politics", "https://news.google.com/rss/headlines/section/topic/WORLD?hl=zh-CN&gl=CN&ceid=CN:zh-Hans", "cn", "zh"),
    ("BBC中文 · 国际时政", "politics", "https://feeds.bbci.co.uk/zhongwen/simp/rss.xml", "global", "zh"),
    ("The Guardian · 全球时政", "politics", "https://www.theguardian.com/world/rss", "global", "en"),
    # 外贸出海
    ("外贸出口与航运关税(中文)", "trade", "https://news.google.com/rss/search?q=%E4%B8%AD%E5%9B%BD+%E5%A4%96%E8%B4%B8+%E5%87%BA%E5%8F%A3+%E6%B5%B7%E8%BF%90&hl=zh-CN&gl=CN&ceid=CN:zh-Hans", "cn", "zh"),
    ("钢材建材与海外工程(中文)", "trade", "https://news.google.com/rss/search?q=%E9%92%A2%E6%9D%90+%E5%BD%A9%E6%B6%82+%E5%BB%BA%E6%9D%90+%E5%87%BA%E5%8F%A3&hl=zh-CN&gl=CN&ceid=CN:zh-Hans", "cn", "zh"),
    ("Supply Chain Dive · 国际物流", "trade", "https://www.supplychaindive.com/feeds/news/", "global", "en"),
    # 财经商业
    ("中新网 · 财经频道", "finance", "https://www.chinanews.com.cn/rss/finance.xml", "cn", "zh"),
    ("Google News · 财经商业中文", "finance", "https://news.google.com/rss/headlines/section/topic/BUSINESS?hl=zh-CN&gl=CN&ceid=CN:zh-Hans", "cn", "zh"),
    ("FT中文网 · 财经商业", "finance", "https://www.ftchinese.com/rss/news", "global", "zh"),
    ("CNBC · 全球宏观经济", "finance", "https://www.cnbc.com/id/20910258/device/rss/rss.html", "global", "en"),
    # 前沿科技
    ("爱范儿 · 前沿科技", "tech", "https://www.ifanr.com/feed", "cn", "zh"),
    ("The Verge · 全球科技", "tech", "https://www.theverge.com/rss/index.xml", "global", "en"),
    ("TechCrunch · 科技创投", "tech", "https://techcrunch.com/feed/", "global", "en"),
    # 销售实战
    ("B2B销售与大客户谈判(中文)", "sales", "https://news.google.com/rss/search?q=B2B%E9%94%80%E5%94%AE+OR+%E5%A4%A7%E5%AE%A2%E6%88%B7%E8%B0%88%E5%88%A4+OR+%E5%AE%A2%E6%88%B7%E5%BC%80%E5%8F%91&hl=zh-CN&gl=CN&ceid=CN:zh-Hans", "cn", "zh"),
    ("HubSpot Sales · B2B销售实战", "sales", "https://blog.hubspot.com/sales/rss.xml", "global", "en"),
    ("Salesforce Blog · 增长与成交", "sales", "https://www.salesforce.com/blog/feed/", "global", "en"),
    # 企业管理
    ("企业管理与商业战略(中文)", "management", "https://news.google.com/rss/search?q=%E4%BC%81%E4%B8%9A%E7%AE%A1%E7%90%86+OR+%E7%BB%84%E7%BB%87%E6%95%88%E8%83%BD+OR+%E5%95%86%E4%B8%9A%E6%88%98%E7%95%A5&hl=zh-CN&gl=CN&ceid=CN:zh-Hans", "cn", "zh"),
    ("MIT Sloan · 麻省理工管理评论", "management", "https://sloanreview.mit.edu/feed/", "global", "en"),
    ("Fast Company · 创新与领导力", "management", "https://www.fastcompany.com/latest/rss", "global", "en"),
    # 国外播客（YouTube 视频播客 + 音频深聊）
    ("All-In Podcast · 硅谷顶级政商播客", "podcast", "https://www.youtube.com/feeds/videos.xml?channel_id=UCESLZhusAkFfsNsApnjF_Cg", "global", "en"),
    ("Lex Fridman · 全球顶流深度访谈", "podcast", "https://www.youtube.com/feeds/videos.xml?channel_id=UCSHZKyawb77ixDdsGog4iWA", "global", "en"),
    ("The Diary Of A CEO · 商业领导力播客", "podcast", "https://www.youtube.com/feeds/videos.xml?channel_id=UCGq-a57w-aPwyi3pW7XLiHw", "global", "en"),
    ("Dwarkesh Patel · AI与科技深度对谈", "podcast", "https://www.youtube.com/feeds/videos.xml?channel_id=UCXl4i9dYBrFOabk0xGmbkRA", "global", "en"),
    ("Y Combinator · 硅谷创业与商业访谈", "podcast", "https://www.youtube.com/feeds/videos.xml?channel_id=UCcefcZRL2oaA_uBNeo5UOWg", "global", "en"),
    ("Acquired · 顶级商业史深度播客 (音频)", "podcast", "https://feeds.transistor.fm/acquired", "global", "en"),
    ("The Daily · 纽约时报每日深度播客 (音频)", "podcast", "https://feeds.simplecast.com/Sl5CSM3S", "global", "en"),
    # 热点视频（YouTube 国际政经与科技视频）
    ("Bloomberg Originals · 彭博深度视频", "video", "https://www.youtube.com/feeds/videos.xml?channel_id=UCUMZ7gohGI9HcU9VNsr2FJQ", "global", "en"),
    ("Financial Times · 金融时报热点视频", "video", "https://www.youtube.com/feeds/videos.xml?channel_id=UCoUxsWakJucWg46KW5RsvPw", "global", "en"),
    ("The Economist · 经济学人政经视频", "video", "https://www.youtube.com/feeds/videos.xml?channel_id=UC0p5jTq6Xx_DosDFxVXnWaQ", "global", "en"),
    ("CNBC · 全球财经与关税热点视频", "video", "https://www.youtube.com/feeds/videos.xml?channel_id=UCvJJ_dzjViJCoLf5uKUTwoA", "global", "en"),
    ("TED · 全球前沿思想与趋势演讲", "video", "https://www.youtube.com/feeds/videos.xml?channel_id=UCAuUUnT6oDeKwE6v1NGQxug", "global", "en"),
    ("MKBHD · 全球顶流科技产品热点", "video", "https://www.youtube.com/feeds/videos.xml?channel_id=UCBJycsmduvYEL83R_U4JriQ", "global", "en"),
    # X (Twitter) 热点聚合
    ("X (Twitter) · 全球AI与科技焦点热议", "x_hot", "https://news.google.com/rss/search?q=(%22on+X%22+OR+%22X+post%22+OR+%22posted+on+X%22)+(AI+OR+OpenAI+OR+Nvidia+OR+Tesla+OR+Elon+Musk)&hl=en-US&gl=US&ceid=US:en", "global", "en"),
    ("X (Twitter) · 全球商业财经与贸易热点", "x_hot", "https://news.google.com/rss/search?q=(%22on+X%22+OR+Twitter+viral+OR+trending)+(trade+OR+tariff+OR+markets+OR+economy+OR+business)&hl=en-US&gl=US&ceid=US:en", "global", "en"),
    ("X 平台 · 热门科技与海外视频中文速递", "x_hot", "https://news.google.com/rss/search?q=(%E6%8E%A8%E7%89%B9+OR+%22X%E5%B9%B3%E5%8F%B0%22+OR+%E9%A9%AC%E6%96%AF%E5%85%8B)+(AI+OR+%E7%A7%91%E6%8A%80+OR+%E7%83%AD%E8%AE%AE+OR+%E8%A7%86%E9%A2%91)&hl=zh-CN&gl=CN&ceid=CN:zh-Hans", "cn", "zh"),
]

SEED_NEWS = [
    {
        "title": "区域贸易协定与通关便利化持续推进：多口岸实行出口单证智能核验与绿色通道",
        "summary": "随着多边贸易便利化协议落地与数字口岸建设提速，机电与建筑围护结构出口企业在报关单证一致性、原产地证书申领及退税周期上迎来明显改善。",
        "content_html": (
            "<p>近期多地口岸与海关部门围绕“高效通关、精准监管”持续推进便利化改革。针对钢结构、金属围护板材及成套工程物资等大宗工业品出口，重点口岸进一步简化了装柜清单与报关单的数据比对流程，实现了箱号规范核验与原产地证明在线签发。</p>"
            "<h3>对外贸业务团队的实际影响</h3>"
            "<p>单证审核周期的压缩意味着从工厂装货到结汇收款的整体周转加快。对于采用分批出运或信用证结算的海外工程项目，提前保持报价单、商业发票、装箱单与提单毛净重一致，能够显著降低目的港清关延误风险。</p>"
            "<blockquote>建议在每次发运前对照装箱模块生成的配载清单核对集装箱号与封条号，确保单单一致、一次性放行。</blockquote>"
        ),
        "category": "politics",
        "source": "时政与经贸观察",
        "region": "cn",
        "lang": "zh",
        "impact_tag": "政策与通关",
        "action_tip": "关注重点目标国原产地证与关税减免清单更新，在合同谈判中优先列明对应海关编码与标准条款。",
        "hours_ago": 2,
    },
    {
        "title": "全球多边基建投资重点转向能源站、数据中心与工业园区配套建设",
        "summary": "来自多边开发银行与各国能源基础设施规划的最新简报显示，新兴市场电网升级、算力园区厂房及冷链枢纽仍是未来三年公共采购重点。",
        "content_html": (
            "<p>在能源转型与区域制造业升级双重推动下，中东、东非及东南亚多国政府近期陆续公布了新一轮工业园区与公共基础设施预算。与以往单一交通项目不同，新建产能园区、物流冷库和大型数据中心对防火隔热金属围护系统的需求显著上升。</p>"
            "<p>这类项目普遍在招标文件中明确要求供应商具备中英双语技术标书、阻燃等级检测文件以及成套集装箱出运与现场安装指导方案。</p>"
        ),
        "category": "politics",
        "source": "国际政经简报",
        "region": "global",
        "lang": "zh",
        "impact_tag": "海外基建风向",
        "action_tip": "跟进海外总包客户时可主动提供 25DWBXT-1 版型手册选型建议及安装指导费预算模板，提升成套中标率。",
        "hours_ago": 5,
    },
    {
        "title": "镀锌与彩涂钢卷出厂价企稳微调，高锌层 AZ150/AM150 排产维持 15-30 天",
        "summary": "主流钢厂镀铝锌及锌铝镁彩涂卷出厂价整体平稳，薄规格及 PVDF/HDP 高耐候涂层排产紧凑，常规 PE 涂层 10-15 天交货。",
        "content_html": (
            "<p>华北与华东主要钢厂最新彩涂价格矩阵显示，常规 PE 彩涂板与镀锌基板报价整体处于平稳区间，但受高耐候 PVDF 氟碳漆及 AZ150 高镀层卷材排产排期影响，特殊颜色与小批量订单的交期普遍延长至 15 至 30 天。</p>"
            "<h3>报价与锁价实操建议</h3>"
            "<p>对于有效宽度非标准（如 800mm/700mm/500mm）的聚氨酯侧封夹芯板或单板低于 1000 ㎡的补货订单，务必在正式报价单中计入开机费或小单损耗调整系数，避免交期与成本双双被动。</p>"
        ),
        "category": "trade",
        "source": "钢铁建材行情",
        "region": "cn",
        "lang": "zh",
        "impact_tag": "成本锁价提醒",
        "action_tip": "打开「自动报价单」即可对照各钢厂吨价矩阵快速试算，并设定 7-15 天报价有效期。",
        "hours_ago": 3,
    },
    {
        "title": "亚非与中东航线 40HQ 舱位阶段性趋紧，钢托盘防潮打包与限重配载成关键",
        "summary": "受船公司并班与目的港周转影响，东非及红海航线 40HQ 运价出现阶段性波动，建议出运前同步核算 20t 限重与钢托盘分摊费。",
        "content_html": (
            "<p>远洋集装箱班轮近期在部分亚非及中东航线上调整挂靠港，40HQ 重柜舱位在截关前一周趋于紧张。建材类出口货物通常单件重量大且怕海运高湿盐雾腐蚀，若未能合理控制单柜货重与包数，既容易被船东甩柜，也可能在目的港开箱时引发索赔。</p>"
            "<p>按照标准出口打包规范，墙面夹芯板与 42mm 瓦楞屋面板采用钢托盘 + 缠绕膜加固时，单柜包装成本可按实际用托盘数分摊回报价总价中。</p>"
        ),
        "category": "trade",
        "source": "国际航运与包装",
        "region": "global",
        "lang": "zh",
        "impact_tag": "装箱与运费",
        "action_tip": "在「装箱核算」测算所需 40HQ 柜数后，点击回填钢托盘包装费至当前报价单。",
        "hours_ago": 7,
    },
    {
        "title": "人民币汇率双向震荡与结汇窗口管理：大宗制造业如何守住合同净毛利",
        "summary": "汇率在签约至发运收汇的 45-90 天周期内若波动超 2%，将直接侵蚀出口订单利润，合同中增设 ±3% 调价阈值渐成行业标配。",
        "content_html": (
            "<p>在外贸大宗工程供货中，从报价、签约、收预付款到出厂收余款往往横跨两个月以上。一旦美元兑人民币汇率在此期间出现明显回撤，原本测算好的 12%-15% 毛利率很可能被汇兑差额吞噬。</p>"
            "<h3>法务合同风控要点</h3>"
            "<p>在法务审定版外贸销售合同第二条中，明确签约当日基准汇率并约定“汇率、原材料或海运费波动超过 ±3% 时双方协商调整”，再配合分批 T/T（30% 预付 + 70% 装前结清），可在源头大幅压降财务风险。</p>"
        ),
        "category": "finance",
        "source": "财经与外汇观察",
        "region": "cn",
        "lang": "zh",
        "impact_tag": "汇率与毛利",
        "action_tip": "试算报价单时可测试保守汇率，并在生成的 Word 合同中核对基准汇率与银行收款条款。",
        "hours_ago": 4,
    },
    {
        "title": "全球制造业 PMI 与资本开支跟踪：利率路径变化如何影响海外私人工业投资",
        "summary": "欧美主要经济体通胀放缓推动工业再融资成本回落，中小型冷链仓储、装配式厂房项目融资审批速度出现边际改善。",
        "content_html": (
            "<p>全球财经机构近期发布的制造业采购经理人指数跟踪表明，随着主要经济体融资环境逐步企稳，此前被高利率延后的私人工业厂房与物流冷库投资计划正重新启动。</p>"
            "<p>对于中国围护板材与钢筋桁架楼承板供应商而言，预算敏感型业主更青睐“标准版型 + 可靠交期 + 透明运费”的高性价比组合，在初次报价阶段就给出分规格单价与整柜最优装量，往往比单纯压价更能打动决策层。</p>"
        ),
        "category": "finance",
        "source": "宏观财经评论",
        "region": "global",
        "lang": "zh",
        "impact_tag": "海外融资需求",
        "action_tip": "回复客户预算阶段询盘时，可同时给出一份标配版型与一份优化厚度配筋替代方案。",
        "hours_ago": 9,
    },
    {
        "title": "AI 智能体与垂直工作流进入企业日常经营：从表格手工算价走向系统级协同",
        "summary": "越来越多实体制造与贸易企业将复杂 Excel 计价模型、图集资料与客户跟进流整合到统一工作台，大幅减少跨部门查表与返工成本。",
        "content_html": (
            "<p>过去一年，企业级软件与 AI 工具最明显的变化是从“单点聊天问答”转向“贴近真实表单与规则的工作流重构”。业务员每天花费最多时间的往往不是写一封邮件，而是在四五个 Excel 表、PDF 图集和微信聊天记录之间来回翻找参数。</p>"
            "<p>将板材算价公式、钢筋桁架型号矩阵、图集断面以及合同条款直接融进一线工具中，让每个数字都有来源可查、一键导出可用，已经成为外贸数字化提效的核心路径。</p>"
        ),
        "category": "tech",
        "source": "商业科技观察",
        "region": "cn",
        "lang": "zh",
        "impact_tag": "数字化提效",
        "action_tip": "善用工作台内置的询盘要点抽取与自动报价联动，减少重复手工录入。",
        "hours_ago": 6,
    },
    {
        "title": "建筑工业化与装配式钢结构数字化标准演进：BIM 深化清单如何加速工厂排产",
        "summary": "国际总包项目越来越普及从设计模型直接导出 BOQ 物料清单，标准化板型编码体系成为承接国际总包订单的关键接口。",
        "content_html": (
            "<p>在海外大型厂房与商业综合体项目中，设计院与总包商愈发依赖结构化的 BOQ（工程量清单）向材料供应商发盘。清单中不仅包含面积与厚度，更会细化到有效覆盖宽度、无支撑跨度、表面波纹与装饰缝宽度。</p>"
            "<p>采用企业级统一板型编码（如 25DWBXT-1 编码规范）并在报价单上直接附带清晰断面图，能够让海外工程师第一时间确认匹配度，缩短技术澄清轮次。</p>"
        ),
        "category": "tech",
        "source": "工程科技前沿",
        "region": "global",
        "lang": "zh",
        "impact_tag": "技术标准协同",
        "action_tip": "发送技术报价时附带对应板型的断面尺寸图，帮助客户工程师一次拍板。",
        "hours_ago": 11,
    },
    {
        "title": "B2B 大客户外贸成交实战：为什么“方案对比 + 风险兜底”比一味降价更有说服力",
        "summary": "海外工程买手在评估供应商时最担心隐性漏项与交期失控；主动帮客户算清装柜损耗、短板加价和现场安装方案能迅速建立专业信任。",
        "content_html": (
            "<p>在面对多个供应商竞争同一份工程标书时，只给一张干巴巴的“元/平米”单价表很容易把谈判拖入纯价格战。顶尖的外贸销售往往会在第一轮回复中就展示三种增值动作：</p>"
            "<ul>"
            "<li><strong>帮客户预判隐性成本：</strong>明确指出长度小于 5 米的短板加价、小批量开机费或特殊屈服强度要求，防止后期扯皮；</li>"
            "<li><strong>帮客户优化集装箱利用率：</strong>告诉对方多配几十平米刚好凑满一柜，把海运平摊成本拉到最低；</li>"
            "<li><strong>明确交付与质保边界：</strong>用规范的中英双语条款提前对齐验收标准，让甲方感到专业且可控。</li>"
            "</ul>"
        ),
        "category": "sales",
        "source": "B2B 大客户销售参考",
        "region": "cn",
        "lang": "zh",
        "impact_tag": "谈判成交技巧",
        "action_tip": "回复高价值询盘前，先用装箱模块试算整柜利用率，写进推荐话术中。",
        "hours_ago": 8,
    },
    {
        "title": "高转化跟进邮件与客户分级管理：如何在 7 天沉默期后重新激活高意向买家",
        "summary": "发完报价后石沉大海是外贸常态；围绕原料价格窗口、排产档期或新版型补充资料切入跟进，比空问“Have you checked”有效三倍。",
        "content_html": (
            "<p>客户拿到报价后不回复，绝大多数时候并非拒绝合作，而是正在等待业主预算批复、图纸定稿或比对交期。此时若反复追问“请给出反馈”，很容易引起反感。</p>"
            "<p>更有效的二次触达方式是提供“新的决策信息”：例如本周钢厂排产档期提醒、近期同类海外工地的板型实景图、或者帮对方把原先估算的 3 柜方案重新优化成 2 柜 40HQ 的降本建议。</p>"
        ),
        "category": "sales",
        "source": "销售实战方法论",
        "region": "global",
        "lang": "zh",
        "impact_tag": "客户跟进策略",
        "action_tip": "结合「行业资讯」中的行情或工艺卡片内容，在「待办与日程」设置下周跟进触发点。",
        "hours_ago": 14,
    },
    {
        "title": "制造业销售团队与生产/法务的跨部门协同：把隐性经验沉淀为组织资产",
        "summary": "外贸企业最怕骨干业务员脑中的非标加价规则和合同避坑经验随人员流动而流失；将规则工具化是管理升级的第一步。",
        "content_html": (
            "<p>很多成长型工业制造企业都有共同痛点：每到报价阶段，销售要不断找工艺问“914 咬口和 920 不咬口差在哪”、找生产问“哪个厂能压 140 厚冷库板”、找法务反复核对汇率和索赔上限条款。</p>"
            "<p>当把《版型手册》《报价计算规则》和《法务合同标准版》全部结构化地放进统一工作台后，新入职业务员也能在第一周按标准口径对外报价，管理者也能把精力从“救火纠错”转向高价值客户攻坚。</p>"
        ),
        "category": "management",
        "source": "企业管理与组织观察",
        "region": "cn",
        "lang": "zh",
        "impact_tag": "组织流程提效",
        "action_tip": "团队新成员可通过工作台标准版型库与公式库快速熟悉多维全系工艺边界。",
        "hours_ago": 16,
    },
    {
        "title": "不确定环境下的商业韧性管理：建立“多场景预案 + 高频小步复盘”的团队节奏",
        "summary": "面对汇率、地缘政治与海运成本的同时波动，优秀管理团队更强调每周 15 分钟流水线瓶颈复盘，而非年终事后追责。",
        "content_html": (
            "<p>在外部环境变化加速的周期里，传统季度复盘往往滞后。越来越多外贸与制造业管理者采用“周度管道健康度检查”：只盯三组核心指标——新增有效询盘响应时长、卡在报价审核环节的金额、以及超过 30 天未动弹的高意向单。</p>"
            "<p>通过短平快的晨会清除跨部门卡点（如技术图纸确认、特殊卷材采购周期确认），往往能在不额外增加广告预算的情况下提升 15% 以上的订单转化率。</p>"
        ),
        "category": "management",
        "source": "商业管理评论",
        "region": "global",
        "lang": "zh",
        "impact_tag": "管理节奏",
        "action_tip": "搭配首页「停滞客户与逾期催款」卡片开展每周例行管道梳理。",
        "hours_ago": 20,
    },
    {
        "title": "All-In Podcast：全球关税博弈、AI 算力基建与跨国供应链重塑深度对谈",
        "summary": "硅谷知名投资人与企业创始人围绕全球制造业回流、东南亚/中东工业园区投资潮与美元资本流向展开 90 分钟深度圆桌讨论。",
        "content_html": (
            "<p>本期国外顶流商业播客聚焦实体制造业与跨国工程项目在近两年面临的三大结构性变量：关税成本传导、能源与数据中心基建扩张，以及企业采用数字化报价与自动化供应链工具的回报率。</p>"
            "<blockquote>可点击「立即刷新实时源」同步 YouTube 与官方播客最新期次，并在站内直接观看或一键生成中文核心要点。</blockquote>"
        ),
        "category": "podcast",
        "source": "All-In Podcast · 硅谷顶级政商播客",
        "region": "global",
        "lang": "zh",
        "media_type": "podcast",
        "platform": "podcast",
        "media_url": "",
        "duration": "约 68 分钟",
        "impact_tag": "海外商业播客",
        "action_tip": "适合通勤或午休时了解欧美买方与投资人的真实商业关注点。",
        "hours_ago": 5,
    },
    {
        "title": "Bloomberg / FT 热点视频精选：全球数据中心、绿色厂房与海上物流通道观察",
        "summary": "聚焦中东与非洲大型工业基地建设、港口集装箱周转效率以及装配式金属建筑在全球工业基建中的渗透率提升。",
        "content_html": (
            "<p>已内置 Bloomberg Originals、Financial Times、The Economist、CNBC、TED 与 MKBHD 官方 YouTube 频道订阅，点击「立即刷新实时源」后即可在站内抽屉直接播放 16:9 原版 YouTube 视频。</p>"
        ),
        "category": "video",
        "source": "Bloomberg Originals · 彭博深度视频",
        "region": "global",
        "lang": "zh",
        "media_type": "video",
        "platform": "youtube",
        "media_url": "",
        "duration": "专题视频",
        "impact_tag": "YouTube 热点视频",
        "action_tip": "支持站内 16:9 播放与节目说明一键中文翻译，快速捕捉海外高热度行业议题。",
        "hours_ago": 6,
    },
    {
        "title": "X (Twitter) 热点风向：海外工程师与科技领袖热议 AI 供应链与跨国贸易新动态",
        "summary": "聚合 X 平台上围绕 AI 芯片、新能源厂房、大宗商品与全球贸易趋势的高互动讨论与热点视频速递。",
        "content_html": (
            "<p>工作台每日自动汇总 X (Twitter) 上科技与商业决策圈的高赞帖文、行业领袖观点及病毒式传播的热门视频报道，支持点击卡片生成 3 条中文摘要或跳转原热议帖。</p>"
        ),
        "category": "x_hot",
        "source": "X (Twitter) · 全球AI与科技焦点热议",
        "region": "global",
        "lang": "zh",
        "media_type": "social",
        "platform": "x",
        "media_url": "",
        "duration": "X 热点",
        "impact_tag": "X 平台热议",
        "action_tip": "点击「订阅源管理」可调整每日自动抓取时间，或添加您关注的 X/YouTube 专属订阅源。",
        "hours_ago": 4,
    },
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS trade_news (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hash TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    summary TEXT DEFAULT '',
    content_html TEXT DEFAULT '',
    cover_image TEXT DEFAULT '',
    author TEXT DEFAULT '',
    read_minutes INTEGER DEFAULT 1,
    full_fetched INTEGER DEFAULT 0,
    category TEXT DEFAULT 'trade',
    region TEXT DEFAULT 'cn',
    lang TEXT DEFAULT 'zh',
    source TEXT DEFAULT '',
    url TEXT DEFAULT '',
    published_at TEXT DEFAULT '',
    impact_tag TEXT DEFAULT '',
    action_tip TEXT DEFAULT '',
    media_type TEXT DEFAULT 'article',
    platform TEXT DEFAULT 'rss',
    media_url TEXT DEFAULT '',
    duration TEXT DEFAULT '',
    is_live INTEGER DEFAULT 0,
    bookmarked INTEGER DEFAULT 0,
    fetched_at TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_news_cat ON trade_news(category, published_at DESC);
CREATE INDEX IF NOT EXISTS idx_news_pub ON trade_news(published_at DESC);
CREATE TABLE IF NOT EXISTS settings (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS trade_news_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    category TEXT DEFAULT 'trade',
    region TEXT DEFAULT 'cn',
    lang TEXT DEFAULT 'zh',
    url TEXT NOT NULL UNIQUE,
    enabled INTEGER DEFAULT 1,
    last_ok_at TEXT DEFAULT '',
    last_error TEXT DEFAULT '',
    created_at TEXT DEFAULT ''
);
"""

_refresh_lock = threading.Lock()
_refreshing = False
_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"


def _ensure_columns(c) -> None:
    cols_news = {r[1] for r in c.execute("PRAGMA table_info(trade_news)").fetchall()}
    add_news = [
        ("content_html", "TEXT DEFAULT ''"),
        ("cover_image", "TEXT DEFAULT ''"),
        ("author", "TEXT DEFAULT ''"),
        ("read_minutes", "INTEGER DEFAULT 1"),
        ("full_fetched", "INTEGER DEFAULT 0"),
        ("region", "TEXT DEFAULT 'cn'"),
        ("lang", "TEXT DEFAULT 'zh'"),
        ("ai_summary", "TEXT DEFAULT ''"),
        ("translated_html", "TEXT DEFAULT ''"),
        ("media_type", "TEXT DEFAULT 'article'"),
        ("platform", "TEXT DEFAULT 'rss'"),
        ("media_url", "TEXT DEFAULT ''"),
        ("duration", "TEXT DEFAULT ''"),
    ]
    for name, ddl in add_news:
        if name not in cols_news:
            c.execute(f"ALTER TABLE trade_news ADD COLUMN {name} {ddl}")

    cols_src = {r[1] for r in c.execute("PRAGMA table_info(trade_news_sources)").fetchall()}
    for name, ddl in (("region", "TEXT DEFAULT 'cn'"), ("lang", "TEXT DEFAULT 'zh'")):
        if name not in cols_src:
            c.execute(f"ALTER TABLE trade_news_sources ADD COLUMN {name} {ddl}")


def ensure(c) -> None:
    c.executescript(SCHEMA)
    _ensure_columns(c)
    # 迁移旧版 5 类外贸子分类到新 6 大综合频道（先查后改，避免无谓写锁）
    old_cats = tuple(LEGACY_CAT_MAP.keys())
    ph = ",".join("?" * len(old_cats))
    if c.execute(f"SELECT 1 FROM trade_news WHERE category IN ({ph}) LIMIT 1", old_cats).fetchone():
        for old_cat, new_cat in LEGACY_CAT_MAP.items():
            c.execute("UPDATE trade_news SET category=? WHERE category=?", (new_cat, old_cat))
    if c.execute(f"SELECT 1 FROM trade_news_sources WHERE category IN ({ph}) LIMIT 1", old_cats).fetchone():
        for old_cat, new_cat in LEGACY_CAT_MAP.items():
            c.execute("UPDATE trade_news_sources SET category=? WHERE category=?", (new_cat, old_cat))
    now = now_str()
    existing_urls = {r[0]: (r[1], r[2]) for r in c.execute("SELECT url, region, category FROM trade_news_sources").fetchall()}
    for name, cat, url, reg, lang in DEFAULT_SOURCES:
        if url not in existing_urls:
            c.execute(
                "INSERT OR IGNORE INTO trade_news_sources(name,category,region,lang,url,enabled,created_at) VALUES(?,?,?,?,?,1,?)",
                (name, cat, reg, lang, url, now),
            )
        elif not existing_urls[url][0] or existing_urls[url][1] in LEGACY_CAT_MAP:
            c.execute("UPDATE trade_news_sources SET region=?, lang=?, category=? WHERE url=?", (reg, lang, cat, url))
    # 若新闻库为空或缺少新品类（国外播客/热点视频/X 热点）种子，按分类补齐示例全文
    existing_cnt = c.execute("SELECT COUNT(*) FROM trade_news").fetchone()[0]
    new_cat_empty = {
        cat for cat in ("podcast", "video", "x_hot")
        if c.execute("SELECT COUNT(*) FROM trade_news WHERE category=?", (cat,)).fetchone()[0] == 0
    }
    if existing_cnt < 10 or new_cat_empty:
        now_dt = datetime.now()
        for item in SEED_NEWS:
            if existing_cnt >= 10 and item["category"] not in new_cat_empty:
                continue
            pub = (now_dt - timedelta(hours=int(item.get("hours_ago") or 2))).strftime("%Y-%m-%d %H:%M:%S")
            h = hashlib.sha1((item["title"] + "|" + item["source"]).encode("utf-8")).hexdigest()[:24]
            plain = _strip_tags(item["content_html"])
            mins = _estimate_read_minutes(plain)
            c.execute(
                "INSERT OR IGNORE INTO trade_news(hash,title,summary,content_html,cover_image,author,"
                "read_minutes,full_fetched,category,region,lang,source,url,published_at,impact_tag,"
                "action_tip,media_type,platform,media_url,duration,is_live,bookmarked,fetched_at) "
                "VALUES(?,?,?,?,?,?,?,1,?,?,?,?,?,?,?,?,?,?,?,?,0,0,?)",
                (h, item["title"], item["summary"], item["content_html"], "", item["source"],
                 mins, item["category"], item.get("region", "cn"), item.get("lang", "zh"),
                 item["source"], "", pub, item["impact_tag"], item["action_tip"],
                 item.get("media_type", "article"), item.get("platform", "rss"),
                 item.get("media_url", ""), item.get("duration", ""), now),
            )


def _strip_tags(text: str) -> str:
    txt = html_lib.unescape(text or "")
    txt = re.sub(r"<[^>]+>", " ", txt)
    return re.sub(r"\s+", " ", txt).strip()


def _estimate_read_minutes(plain_text: str) -> int:
    if not plain_text:
        return 1
    cjk = len(re.findall(r"[\u4e00-\u9fff]", plain_text))
    latin = len(re.findall(r"[A-Za-z0-9_'-]+", plain_text))
    mins = round(cjk / 360.0 + latin / 220.0)
    return max(1, min(30, int(mins or 1)))


def _http_fetch(url: str, timeout: float = 8.0, max_bytes: int = 2_000_000) -> tuple[bytes, str, str]:
    """使用 netfix.urlopen 获取网页/RSS，自动处理 gzip/deflate 与重定向后的终态 URL。"""
    headers = {
        "User-Agent": _USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Accept-Encoding": "gzip, deflate",
    }
    req = urllib.request.Request(url, headers=headers)
    with netfix.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(max_bytes)
        final_url = resp.geturl() or url
        ctype = resp.headers.get("Content-Type", "") or ""
        enc = (resp.headers.get("Content-Encoding", "") or "").lower()
    if "gzip" in enc or raw[:2] == b"\x1f\x8b":
        try:
            raw = gzip.GzipFile(fileobj=io.BytesIO(raw)).read()
        except Exception:
            pass
    elif "deflate" in enc:
        try:
            raw = zlib.decompress(raw, -zlib.MAX_WBITS)
        except Exception:
            try:
                raw = zlib.decompress(raw)
            except Exception:
                pass
    return raw, final_url, ctype


# ---------------- HTML 安全清洗器 & Readability 正文抽取器 ----------------

_ALLOWED_TAGS = {
    "p", "h2", "h3", "h4", "blockquote", "ul", "ol", "li",
    "strong", "b", "em", "br", "figure", "figcaption", "img", "pre", "code", "hr",
}
_VOID_TAGS = {"br", "hr", "img"}
_DROP_SUBTREE_TAGS = {"script", "style", "noscript", "iframe", "svg", "form", "button", "input", "select", "textarea", "nav", "aside", "footer", "header"}


class _SafeArticleSanitizer(HTMLParser):
    def __init__(self, base_url: str = ""):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.out: list[str] = []
        self.plain: list[str] = []
        self.first_img = ""
        self._drop_depth = 0
        self._open_stack: list[str] = []

    def handle_starttag(self, tag: str, attrs):
        t = tag.lower()
        if t in _DROP_SUBTREE_TAGS:
            self._drop_depth += 1
            return
        if self._drop_depth > 0:
            return
        if t == "h1":
            t = "h2"
        if t not in _ALLOWED_TAGS:
            return
        attr_map = dict(attrs or [])
        if t == "img":
            src = (attr_map.get("src") or attr_map.get("data-src") or attr_map.get("data-original") or "").strip()
            if not src or src.startswith("data:"):
                return
            full_src = urllib.parse.urljoin(self.base_url, src) if self.base_url else src
            if not full_src.startswith(("http://", "https://")):
                return
            low = full_src.lower()
            if any(bad in low for bad in ("pixel", "1x1", "spacer", "avatar", "logo", "favicon", "badge", ".svg")):
                return
            if attr_map.get("width") in ("1", "2") or attr_map.get("height") in ("1", "2"):
                return
            if not self.first_img:
                self.first_img = full_src
            alt = html_lib.escape((attr_map.get("alt") or "")[:120], quote=True)
            self.out.append(f'<img src="{html_lib.escape(full_src, quote=True)}" alt="{alt}" loading="lazy" referrerpolicy="no-referrer">')
            return
        if t in _VOID_TAGS:
            self.out.append(f"<{t}>")
            return
        self._open_stack.append(t)
        self.out.append(f"<{t}>")

    def handle_endtag(self, tag: str):
        t = tag.lower()
        if t in _DROP_SUBTREE_TAGS:
            if self._drop_depth > 0:
                self._drop_depth -= 1
            return
        if self._drop_depth > 0:
            return
        if t == "h1":
            t = "h2"
        if t in _ALLOWED_TAGS and t not in _VOID_TAGS and t in self._open_stack:
            while self._open_stack:
                top = self._open_stack.pop()
                self.out.append(f"</{top}>")
                if top == t:
                    break

    def handle_data(self, data: str):
        if self._drop_depth > 0 or not data:
            return
        self.out.append(html_lib.escape(data))
        self.plain.append(data)

    def result(self) -> tuple[str, str, str]:
        while self._open_stack:
            self.out.append(f"</{self._open_stack.pop()}>")
        html_out = "".join(self.out).strip()
        # 若 RSS 原文只有纯文本换行没有 <p>，包装段落提升阅读质感
        if html_out and "<p" not in html_out and "<h" not in html_out and "<li" not in html_out:
            paras = [f"<p>{p.strip()}</p>" for p in re.split(r"\n{2,}", html_out) if p.strip()]
            if paras:
                html_out = "".join(paras)
        plain_out = re.sub(r"\s+", " ", "".join(self.plain)).strip()
        return html_out, plain_out, self.first_img


def _sanitize_article_html(raw_html: str, base_url: str = "") -> tuple[str, str, str]:
    p = _SafeArticleSanitizer(base_url=base_url)
    p.feed(raw_html or "")
    p.close()
    return p.result()


class _DomNode:
    __slots__ = ("tag", "attrs", "children", "text")

    def __init__(self, tag: str, attrs: dict | None = None):
        self.tag = tag
        self.attrs = attrs or {}
        self.children: list[_DomNode] = []
        self.text: list[str] = []


class _TreeBuilder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _DomNode("root")
        self.stack = [self.root]
        self.metas: dict[str, str] = {}
        self._skip = {"meta", "link", "br", "hr", "img", "input", "source", "param", "area", "base", "col"}

    def handle_starttag(self, tag: str, attrs):
        t = tag.lower()
        ad = {k.lower(): (v or "") for k, v in (attrs or []) if k}
        if t == "meta":
            key = (ad.get("property") or ad.get("name") or "").lower()
            if key and ad.get("content"):
                self.metas[key] = ad["content"].strip()
            return
        node = _DomNode(t, ad)
        self.stack[-1].children.append(node)
        if t not in self._skip:
            self.stack.append(node)

    def handle_endtag(self, tag: str):
        t = tag.lower()
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == t:
                del self.stack[i:]
                break

    def handle_data(self, data: str):
        if data:
            self.stack[-1].text.append(data)


_NOISE_RE = re.compile(r"sidebar|comment|related|recommend|share|social|footer|header|nav|menu|cookie|subscribe|paywall|promo|advert|ad-wrap|breadcrumb", re.I)
_GOOD_RE = re.compile(r"article|content|post-body|story|entry-content|detail|main-text|left_zw|article_zw|rich_media", re.I)


def _node_text(node: _DomNode, in_link: bool = False) -> tuple[int, int, int]:
    """返回 (total_chars, link_chars, p_chars)。"""
    if node.tag in _DROP_SUBTREE_TAGS:
        return 0, 0, 0
    cls_id = f"{node.attrs.get('class', '')} {node.attrs.get('id', '')}"
    if cls_id.strip() and _NOISE_RE.search(cls_id) and not _GOOD_RE.search(cls_id):
        return 0, 0, 0
    tot = sum(len(x.strip()) for x in node.text)
    lnk = tot if (in_link or node.tag == "a") else 0
    p_tot = tot if node.tag == "p" else 0
    for ch in node.children:
        ct, cl, cp = _node_text(ch, in_link or node.tag == "a")
        tot += ct
        lnk += cl
        if node.tag == "p":
            p_tot += ct
        else:
            p_tot += cp
    return tot, lnk, p_tot


def _serialize_node(node: _DomNode) -> str:
    if node.tag in _DROP_SUBTREE_TAGS:
        return ""
    cls_id = f"{node.attrs.get('class', '')} {node.attrs.get('id', '')}"
    if cls_id.strip() and _NOISE_RE.search(cls_id) and not _GOOD_RE.search(cls_id):
        return ""
    parts = []
    if node.tag in _ALLOWED_TAGS or node.tag in ("div", "section", "article", "main"):
        tag = node.tag if node.tag in _ALLOWED_TAGS else "div"
        if tag == "img":
            src = node.attrs.get("src") or node.attrs.get("data-src") or node.attrs.get("data-original") or ""
            alt = html_lib.escape(node.attrs.get("alt") or "", quote=True)
            return f'<img src="{html_lib.escape(src, quote=True)}" alt="{alt}">' if src else ""
        parts.append(f"<{tag}>")
        if node.text:
            parts.append(html_lib.escape(" ".join(node.text)))
        for ch in node.children:
            parts.append(_serialize_node(ch))
        if tag not in _VOID_TAGS:
            parts.append(f"</{tag}>")
        return "".join(parts)
    if node.text:
        parts.append(html_lib.escape(" ".join(node.text)))
    for ch in node.children:
        parts.append(_serialize_node(ch))
    return "".join(parts)


def _decode_html_bytes(raw: bytes, content_type: str) -> str:
    charset = ""
    m = re.search(r"charset=([A-Za-z0-9_-]+)", content_type or "", re.I)
    if m:
        charset = m.group(1)
    if not charset:
        head = raw[:4096].decode("latin-1", "ignore")
        m2 = re.search(r"<meta[^>]+charset=[\"']?([A-Za-z0-9_-]+)", head, re.I)
        if m2:
            charset = m2.group(1)
    for enc in ([charset] if charset else []) + ["utf-8", "gb18030", "latin-1"]:
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", "replace")


def _extract_article_from_html(html_bytes: bytes, content_type: str, url: str) -> dict:
    """从新闻网页 HTML 中零依赖提取干净正文、首图与作者。"""
    text = _decode_html_bytes(html_bytes, content_type)
    tb = _TreeBuilder()
    tb.feed(text)
    tb.close()

    candidates: list[tuple[float, _DomNode]] = []
    def walk(n: _DomNode):
        if n.tag in ("article", "main", "div", "section"):
            tot, lnk, p_tot = _node_text(n)
            if p_tot >= 120:
                link_ratio = lnk / max(1, tot)
                if link_ratio <= 0.45:
                    cls_id = f"{n.attrs.get('class', '')} {n.attrs.get('id', '')}"
                    bonus = 1.35 if n.tag in ("article", "main") else 1.0
                    if _GOOD_RE.search(cls_id):
                        bonus *= 1.35
                    candidates.append((p_tot * bonus * (1.0 - link_ratio), n))
        for ch in n.children:
            if ch.tag not in _DROP_SUBTREE_TAGS:
                walk(ch)

    walk(tb.root)
    raw_fragment = ""
    if candidates:
        candidates.sort(key=lambda x: -x[0])
        raw_fragment = _serialize_node(candidates[0][1])

    safe_html, plain, first_img = _sanitize_article_html(raw_fragment, base_url=url)
    # 兜底收集所有有效段落与小标题
    if len(plain) < 90:
        p_nodes = []
        def collect_p(n: _DomNode):
            if n.tag in _DROP_SUBTREE_TAGS:
                return
            if n.tag in ("p", "h2", "h3", "blockquote"):
                s = _strip_tags(_serialize_node(n))
                if len(s) >= (6 if n.tag.startswith("h") else 24):
                    tag = n.tag
                    p_nodes.append(f"<{tag}>{html_lib.escape(s)}</{tag}>")
                return
            for ch in n.children:
                collect_p(ch)
        collect_p(tb.root)
        if p_nodes:
            safe_html, plain, first_img2 = _sanitize_article_html("".join(p_nodes), base_url=url)
            first_img = first_img or first_img2

    og_img = tb.metas.get("og:image") or tb.metas.get("twitter:image") or ""
    if og_img and not og_img.startswith(("http://", "https://")):
        og_img = urllib.parse.urljoin(url, og_img)
    cover = og_img or first_img
    author = tb.metas.get("author") or tb.metas.get("article:author") or ""
    return {
        "content_html": safe_html,
        "plain_text": plain,
        "cover_image": cover[:500] if cover.startswith(("http://", "https://")) else "",
        "author": author[:80],
        "read_minutes": _estimate_read_minutes(plain),
    }


def _clean_xml_bytes(raw: bytes) -> bytes:
    s = raw.decode("utf-8", "replace").lstrip("\ufeff \r\n\t")
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", s)
    s = re.sub(r"&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)", "&amp;", s)
    return s.encode("utf-8")


def _classify(title: str, summary: str, default_cat: str) -> tuple[str, str, str]:
    blob = (title + " " + summary).lower()
    if default_cat in ("podcast", "video", "x_hot"):
        preset = {
            "podcast": ("国外播客", "可直接在站内播放原声或视频，并一键生成 3 条中文商业摘要。"),
            "video": ("热点视频", "点击直接观看 16:9 原版视频与 AI 中文摘要翻译，把握海外前沿趋势。"),
            "x_hot": ("X 热点", "跟踪 X 平台高热议科技、AI 与商业话题，快速提炼谈资与市场信号。"),
        }
        tag, tip = preset[default_cat]
        return default_cat, tag, tip
    if any(k in blob for k in ("外贸", "出口", "海运", "集装箱", "钢材", "彩涂", "镀锌", "岩棉", "关税", "shipping", "freight", "tariff", "steel")):
        cat = "trade" if default_cat == "trade" else (default_cat if default_cat in CATEGORIES else "trade")
        return cat, "外贸与供应链", "可对照自动报价单、彩涂价目与装箱限重规则评估订单影响。"
    tips = {
        "politics": ("时政要闻", "关注区域贸易政策、关税与基建投资方向对重点海外客户的影响。"),
        "trade": ("外贸出海", "结合原料吨价、海运舱位与装箱配载优化本期对外报价策略。"),
        "finance": ("财经商业", "关注汇率双向波动与海外买家融资成本变化，注意锁汇条款。"),
        "tech": ("前沿科技", "跟踪 AI 与工业数字化工具升级，优化客户开发与内部报价效率。"),
        "sales": ("销售实战", "提炼实用沟通思路，用于回复或激活沉睡高意向海外买家。"),
        "management": ("企业管理", "借鉴组织提效与跨部门协同经验，沉淀团队标准化能力。"),
    }
    cat = default_cat if default_cat in CATEGORIES else "trade"
    tag, tip = tips.get(cat, ("行业动态", "站内阅读全文后可一键转存便签或待办跟进。"))
    return cat, tag, tip


def _fmt_duration(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    if ":" in s:
        parts = [p for p in s.split(":") if p.isdigit()]
        if len(parts) == 3:
            mins = int(parts[0]) * 60 + int(parts[1])
            return f"{mins} 分钟"
        if len(parts) == 2:
            return f"{max(1, int(parts[0]))} 分钟"
    if s.isdigit():
        mins = max(1, round(int(s) / 60.0))
        return f"{mins} 分钟"
    return s[:24]


def _fmt_views(raw: str) -> str:
    s = (raw or "").strip()
    if not s.isdigit():
        return ""
    n = int(s)
    if n >= 10000:
        return f"{n / 10000.0:.1f}万播放"
    if n > 0:
        return f"{n:,}次播放"
    return ""


def _yt_video_id(el, link: str) -> str:
    yt_ns = "{http://www.youtube.com/xml/schemas/2015}"
    vid = (el.findtext(f"{yt_ns}videoId") or "").strip()
    if not vid and link:
        m = re.search(r"(?:v=|/shorts/|youtu\.be/|/embed/)([A-Za-z0-9_-]{6,20})", link)
        if m:
            vid = m.group(1)
    return vid if re.fullmatch(r"[A-Za-z0-9_-]{6,20}", vid or "") else ""


def _normalize_source_url(url: str) -> str:
    u = (url or "").strip()
    m = re.match(r"^https?://(?:www\.)?youtube\.com/channel/(UC[A-Za-z0-9_-]{10,40})", u)
    if m:
        return f"https://www.youtube.com/feeds/videos.xml?channel_id={m.group(1)}"
    return u


def _parse_pub(raw: str) -> str:
    if not raw:
        return now_str()
    try:
        dt = parsedate_to_datetime(raw.strip())
        if dt.tzinfo is not None:
            dt = dt.astimezone().replace(tzinfo=None)
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        s = raw.strip()[:19].replace("T", " ")
        return s if re.match(r"^\d{4}-\d{2}-\d{2}", s) else now_str()


def _extract_media_image(el, fallback_img: str = "") -> str:
    itunes_ns = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"
    mrss_ns = "{http://search.yahoo.com/mrss/}"
    it_img = el.find(f"{itunes_ns}image")
    if it_img is not None:
        u = (it_img.attrib.get("href") or "").strip()
        if u.startswith(("http://", "https://")):
            return u[:500]
    for path in (f"{mrss_ns}thumbnail", f"{mrss_ns}group/{mrss_ns}thumbnail", f"{mrss_ns}content", "enclosure"):
        m = el.find(path)
        if m is not None:
            u = (m.attrib.get("url") or "").strip()
            tp = (m.attrib.get("type") or "").lower()
            if u.startswith(("http://", "https://")) and (not tp or "image" in tp) and not any(u.lower().endswith(ext) for ext in (".mp3", ".m4a", ".aac", ".ogg")):
                return u[:500]
    return fallback_img[:500] if fallback_img.startswith(("http://", "https://")) else ""


def _parse_feed_xml(
    xml_bytes: bytes,
    source_name: str,
    default_cat: str,
    region: str = "cn",
    lang: str = "zh",
    source_url: str = "",
) -> list[dict]:
    root = ET.fromstring(_clean_xml_bytes(xml_bytes))
    items = []
    itunes_ns = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"
    mrss_ns = "{http://search.yahoo.com/mrss/}"
    is_x_src = default_cat == "x_hot" or any(k in (source_url or "").lower() for k in ("x.com", "twitter.com", "%22on+x%22", "%e6%8e%a8%e7%89%b9"))

    rss_items = root.findall(".//item")
    if rss_items:
        ch_itunes = root.find(f"./channel/{itunes_ns}image")
        ch_cover = (ch_itunes.attrib.get("href") if ch_itunes is not None else "") or (root.findtext("./channel/image/url") or "")
        ch_cover = ch_cover.strip()
        for el in rss_items[:10]:
            title = _strip_tags(el.findtext("title") or "")
            if not title:
                continue
            link = (el.findtext("link") or "").strip()
            raw_content = (
                el.findtext("{http://purl.org/rss/1.0/modules/content/}encoded")
                or el.findtext("description")
                or el.findtext(f"{itunes_ns}summary")
                or ""
            )
            safe_html, plain, img1 = _sanitize_article_html(raw_content, base_url=link)
            cover = _extract_media_image(el, fallback_img=img1 or ch_cover)
            author = _strip_tags(
                el.findtext(f"{itunes_ns}author")
                or el.findtext("{http://purl.org/dc/elements/1.1/}creator")
                or el.findtext("author")
                or ""
            )
            pub = _parse_pub(el.findtext("pubDate") or el.findtext("{http://purl.org/dc/elements/1.1/}date") or "")
            src_el = el.find("source")
            src = (src_el.text.strip() if src_el is not None and src_el.text else "") or source_name
            summary = (plain or title)[:360]
            cat, tag, tip = _classify(title, summary, default_cat)

            audio_url = ""
            for enc in el.findall("enclosure"):
                eu = (enc.attrib.get("url") or "").strip()
                etp = (enc.attrib.get("type") or "").lower()
                if eu.startswith(("http://", "https://")) and ("audio" in etp or any(eu.lower().split("?")[0].endswith(ext) for ext in (".mp3", ".m4a", ".aac", ".ogg", ".wav"))):
                    audio_url = eu[:700]
                    break
            dur = _fmt_duration(el.findtext(f"{itunes_ns}duration") or "")
            if audio_url or default_cat == "podcast":
                media_type, platform, media_url = "podcast", "podcast", audio_url
                has_full = 1
                notes_html = safe_html or f"<p>{html_lib.escape(plain or title)}</p>"
            elif is_x_src or "x.com/" in link.lower() or "twitter.com/" in link.lower():
                media_type, platform, media_url = "social", "x", ""
                has_full = 1 if len(plain) >= 380 else 0
                notes_html = safe_html if has_full else ""
                dur = dur or "X 热点"
            else:
                media_type, platform, media_url = "article", "rss", ""
                has_full = 1 if len(plain) >= 380 else 0
                notes_html = safe_html if has_full else ""

            items.append({
                "title": title[:220], "summary": summary,
                "content_html": notes_html,
                "cover_image": cover, "author": author[:80],
                "read_minutes": _estimate_read_minutes(plain or title),
                "full_fetched": has_full,
                "category": cat, "region": region, "lang": lang,
                "source": src[:60], "url": link,
                "published_at": pub, "impact_tag": tag, "action_tip": tip,
                "media_type": media_type, "platform": platform, "media_url": media_url, "duration": dur,
            })
        return items

    ns = "{http://www.w3.org/2005/Atom}"
    for el in root.findall(f".//{ns}entry")[:10]:
        title = _strip_tags(el.findtext(f"{ns}title") or "")
        if not title:
            continue
        link = ""
        lk = el.find(f"{ns}link")
        if lk is not None:
            link = (lk.attrib.get("href") or "").strip()
        vid = _yt_video_id(el, link)
        raw_content = (
            el.findtext(f"{mrss_ns}group/{mrss_ns}description")
            or el.findtext(f"{ns}content")
            or el.findtext(f"{ns}summary")
            or ""
        )
        safe_html, plain, img1 = _sanitize_article_html(raw_content, base_url=link)
        if vid:
            yt_thumb = _extract_media_image(el) or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
            cover = yt_thumb
            media_type = "video"
            platform = "youtube"
            media_url = f"https://www.youtube-nocookie.com/embed/{vid}?rel=0"
            stat_el = el.find(f"{mrss_ns}group/{mrss_ns}community/{mrss_ns}statistics")
            dur = _fmt_views(stat_el.attrib.get("views") if stat_el is not None else "") or "YouTube"
            has_full = 1
            if not safe_html:
                safe_html = f"<p>{html_lib.escape(plain or title)}</p>"
        else:
            cover = _extract_media_image(el, fallback_img=img1)
            media_type = "social" if is_x_src else "article"
            platform = "x" if is_x_src else "rss"
            media_url = ""
            dur = "X 热点" if is_x_src else ""
            has_full = 1 if len(plain) >= 380 else 0
        author_el = el.find(f"{ns}author/{ns}name")
        author = author_el.text.strip() if author_el is not None and author_el.text else ""
        pub = _parse_pub(el.findtext(f"{ns}published") or el.findtext(f"{ns}updated") or "")
        summary = (plain or title)[:360]
        cat, tag, tip = _classify(title, summary, default_cat)
        items.append({
            "title": title[:220], "summary": summary,
            "content_html": safe_html if has_full else "",
            "cover_image": cover, "author": author[:80],
            "read_minutes": _estimate_read_minutes(plain or title),
            "full_fetched": has_full,
            "category": cat, "region": region, "lang": lang,
            "source": source_name[:60], "url": link,
            "published_at": pub, "impact_tag": tag, "action_tip": tip,
            "media_type": media_type, "platform": platform, "media_url": media_url, "duration": dur,
        })
    return items


def refresh_sources(locked_db, force: bool = True) -> dict:
    """并发抓取已启用的国内外主流媒体 / YouTube / 播客 / X 热点订阅源；失败时优雅降级。"""
    global _refreshing
    with _refresh_lock:
        if _refreshing and not force:
            return {"ok": True, "skipped": True, "message": "正在后台刷新"}
        _refreshing = True
    try:
        with locked_db() as c:
            ensure(c)
            sources = [dict(r) for r in c.execute(
                "SELECT * FROM trade_news_sources WHERE enabled=1 ORDER BY id"
            ).fetchall()]
        added = 0
        ok_count = 0
        errors = []
        now = now_str()

        def _fetch_one(src: dict):
            raw, _, _ = _http_fetch(src["url"], timeout=8.5, max_bytes=4_000_000)
            parsed = _parse_feed_xml(
                raw, src["name"], src["category"],
                src.get("region") or "cn", src.get("lang") or "zh",
                source_url=src.get("url") or "",
            )
            return src, parsed

        results = []
        with ThreadPoolExecutor(max_workers=min(10, max(1, len(sources)))) as ex:
            futs = {ex.submit(_fetch_one, s): s for s in sources}
            for fut in as_completed(futs):
                src = futs[fut]
                try:
                    results.append((src, fut.result()[1], ""))
                except Exception as e:
                    results.append((src, None, str(e)[:160]))

        with locked_db() as c:
            for src, parsed, err in results:
                if err or parsed is None:
                    errors.append(f"{src['name']}: {err}")
                    c.execute("UPDATE trade_news_sources SET last_error=? WHERE id=?", (err, src["id"]))
                    continue
                for it in parsed:
                    h = hashlib.sha1((it["title"] + "|" + it["url"]).encode("utf-8")).hexdigest()[:24]
                    cur = c.execute(
                        "INSERT OR IGNORE INTO trade_news(hash,title,summary,content_html,cover_image,author,"
                        "read_minutes,full_fetched,category,region,lang,source,url,published_at,"
                        "impact_tag,action_tip,media_type,platform,media_url,duration,is_live,bookmarked,fetched_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,0,?)",
                        (h, it["title"], it["summary"], it["content_html"], it["cover_image"], it["author"],
                         it["read_minutes"], it["full_fetched"], it["category"], it["region"], it["lang"],
                         it["source"], it["url"], it["published_at"], it["impact_tag"], it["action_tip"],
                         it.get("media_type", "article"), it.get("platform", "rss"),
                         it.get("media_url", ""), it.get("duration", ""), now),
                    )
                    if cur.rowcount:
                        added += 1
                c.execute("UPDATE trade_news_sources SET last_ok_at=?, last_error='' WHERE id=?", (now, src["id"]))
                ok_count += 1
            c.commit()

        return {
            "ok": True,
            "added": added,
            "sources_ok": ok_count,
            "sources_total": len(sources),
            "live": ok_count > 0,
            "errors": errors,
            "message": ("已同步 %d/%d 个全媒体与视频播客订阅源，新增 %d 条内容" % (ok_count, len(sources), added))
            if ok_count else "当前网络暂不可达外部媒体，已展示站内预置精选全文",
        }
    finally:
        with _refresh_lock:
            _refreshing = False


def get_article(locked_db, q: dict) -> dict:
    """获取文章完整正文；若仅含摘要且有外链，则免锁实时抓取并清洗正文入库缓存。"""
    nid = int(q.get("id") or 0)
    force = q.get("force") == "1"
    with locked_db() as c:
        ensure(c)
        row = c.execute("SELECT * FROM trade_news WHERE id=?", (nid,)).fetchone()
        if not row:
            return {"ok": False, "message": "文章不存在"}
        art = dict(row)
        ordered = [r[0] for r in c.execute(
            "SELECT id FROM trade_news ORDER BY is_live DESC, published_at DESC, id DESC LIMIT 120"
        ).fetchall()]

    prev_id = next_id = None
    if nid in ordered:
        idx = ordered.index(nid)
        if idx > 0:
            prev_id = ordered[idx - 1]
        if idx + 1 < len(ordered):
            next_id = ordered[idx + 1]

    url = (art.get("url") or "").strip()
    is_media_entry = art.get("media_type") in ("video", "podcast")
    need_fetch = (not is_media_entry) and (
        force or (int(art.get("full_fetched") or 0) != 1 and url.startswith(("http://", "https://")) and "example.com" not in url)
    )
    if need_fetch and url.startswith(("http://", "https://")):
        # Google News RSS 跳转链接是加密包装页，常规 urlopen 难以解密跳转；其他主流媒体直接抓取原文正文
        try:
            raw, final_url, ctype = _http_fetch(url, timeout=5.0, max_bytes=2_000_000)
            extracted = _extract_article_from_html(raw, ctype, final_url)
            if len(extracted["plain_text"]) >= 220:
                art["content_html"] = extracted["content_html"]
                art["cover_image"] = art.get("cover_image") or extracted["cover_image"]
                art["author"] = art.get("author") or extracted["author"]
                art["read_minutes"] = extracted["read_minutes"]
                art["full_fetched"] = 1
            else:
                art["full_fetched"] = -1
            with locked_db() as c:
                c.execute(
                    "UPDATE trade_news SET content_html=?, cover_image=?, author=?, read_minutes=?, full_fetched=? WHERE id=?",
                    (art["content_html"], art["cover_image"], art["author"], art["read_minutes"], art["full_fetched"], nid),
                )
                c.commit()
        except Exception:
            art["full_fetched"] = -1
            with locked_db() as c:
                c.execute("UPDATE trade_news SET full_fetched=-1 WHERE id=?", (nid,))
                c.commit()

    if not art.get("content_html"):
        art["content_html"] = "<p>" + html_lib.escape(art.get("summary") or art.get("title") or "") + "</p>"
    art["category_label"] = CATEGORIES.get(art.get("category"), art.get("category") or "")
    art["ai_summary_list"] = _parse_ai_summary(art.get("ai_summary") or "")
    art["translated_html"] = art.get("translated_html") or ""
    art["prev_id"] = prev_id
    art["next_id"] = next_id
    return {"ok": True, "article": art}


def _parse_ai_summary(raw: str) -> list[str]:
    if not raw:
        return []
    try:
        v = json.loads(raw)
        if isinstance(v, list):
            return [str(x).strip() for x in v if str(x).strip()][:5]
    except Exception:
        pass
    return [ln.strip("-•*0123456789. \t") for ln in raw.splitlines() if ln.strip()][:5]


def _html_to_paragraphs(raw_html: str) -> list[str]:
    txt = re.sub(r"</(?:p|div|h[1-6]|li|blockquote|br)\b[^>]*>", "\n", raw_html or "", flags=re.I)
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = html_lib.unescape(txt)
    paras = []
    for ln in re.split(r"\n+", txt):
        clean = re.sub(r"\s+", " ", ln).strip()
        if len(clean) >= 12:
            paras.append(clean)
    return paras


def _cjk_ratio(text: str) -> float:
    if not text:
        return 0.0
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    return cjk / max(1, len(text))


def _extractive_bullets(text: str, title: str = "", limit: int = 3) -> list[str]:
    cleaned = re.sub(r"\s+", " ", (text or "")).strip()
    if not cleaned:
        return [title] if title else []
    sents = [s.strip() for s in re.split(r"(?<=[。！？!?\.])\s+|\n+", cleaned) if len(s.strip()) >= 16]
    if not sents:
        return [cleaned[:110] + ("…" if len(cleaned) > 110 else "")]
    kw_re = re.compile(r"关税|汇率|增长|下降|出口|进口|市场|客户|战略|订单|政策|技术|AI|供应链|价格|成本|利润|协议|投资|%|亿|万")
    scored = []
    for idx, s in enumerate(sents[:30]):
        score = min(len(s), 110) * 0.35 + (25 if idx == 0 else 0) + len(kw_re.findall(s)) * 18
        if re.search(r"\d", s):
            score += 12
        scored.append((score, idx, s))
    top = sorted(scored, key=lambda x: (-x[0], x[1]))[:limit]
    top.sort(key=lambda x: x[1])
    out = []
    for _, _, s in top:
        out.append(s[:140] + ("…" if len(s) > 140 else ""))
    return out[:limit]


def _gtx_translate_chunks(paras: list[str]) -> tuple[list[str], bool]:
    """免费 Google Translate 免密接口降级翻译，网络不通时优雅返回 False。"""
    if not paras:
        return [], True
    chunks: list[str] = []
    cur = ""
    for p in paras[:28]:
        if len(cur) + len(p) + 2 > 1800 and cur:
            chunks.append(cur)
            cur = p
        else:
            cur = (cur + "\n\n" + p) if cur else p
    if cur:
        chunks.append(cur)

    out_paras: list[str] = []
    for ch in chunks[:4]:
        q_url = "https://translate.googleapis.com/translate_a/single?client=gtx&sl=auto&tl=zh-CN&dt=t&q=" + urllib.parse.quote(ch)
        req = urllib.request.Request(q_url, headers={"User-Agent": _USER_AGENT})
        try:
            with netfix.urlopen(req, timeout=5.5) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
            translated = "".join(seg[0] for seg in (data[0] or []) if seg and seg[0])
            for p in re.split(r"\n{2,}", translated):
                p = re.sub(r"\s+", " ", p).strip()
                if p:
                    out_paras.append(p)
        except Exception:
            return [], False
    return out_paras, bool(out_paras)


def ai_assist(locked_db, b: dict) -> dict:
    """为站内阅读文章生成「3 条核心摘要 + 中文翻译正文」并持久化缓存。"""
    nid = int(b.get("id") or 0)
    force = bool(b.get("force"))
    if not nid:
        return {"ok": False, "message": "缺少文章 ID"}

    with locked_db() as c:
        ensure(c)
        row = c.execute("SELECT * FROM trade_news WHERE id=?", (nid,)).fetchone()
        if not row:
            return {"ok": False, "message": "文章不存在"}
        art = dict(row)

    cached_bullets = _parse_ai_summary(art.get("ai_summary") or "")
    cached_tr = (art.get("translated_html") or "").strip()
    if not force and cached_bullets and cached_tr:
        return {
            "ok": True,
            "id": nid,
            "bullets": cached_bullets,
            "translated_html": cached_tr,
            "engine": "cache",
            "message": "已加载缓存摘要与译文",
        }

    paras = _html_to_paragraphs(art.get("content_html") or "")
    if not paras:
        paras = [art.get("summary") or art.get("title") or ""]
    title = (art.get("title") or "").strip()
    source_text = title + "\n\n" + "\n\n".join(paras)
    is_zh = _cjk_ratio(source_text[:1200]) >= 0.25

    bullets: list[str] = []
    tr_html = ""
    engine = "local"

    # 1. 若用户已配置 AI 大模型，优先走模型提炼 + 流畅商务翻译
    try:
        import skills
        st = skills.settings()
        if st.get("ready"):
            trimmed_body = "\n\n".join(paras)[:6000]
            prompt = (
                "请阅读下面这篇商业/外贸/时政资讯，输出两部分内容，严格使用以下分隔符：\n"
                "===BULLETS===\n"
                "提炼恰好 3 条最关键的中文摘要要点（每条 1 句话，不超过 55 字，用 1. / 2. / 3. 开头，突出政策/市场/商业影响）。\n"
                "===TRANSLATION===\n"
                + ("文章本身已是中文，请直接输出“原文已是中文，无需重复翻译”。" if is_zh else
                   "将标题和正文完整、自然地翻译为简体中文商业报道，按原段落分段返回，保留信息完整不省略。")
                + f"\n\n标题：{title}\n\n正文：\n{trimmed_body}"
            )
            reply = skills.call_model([
                {"role": "system", "content": "你是资深外贸商业情报编辑，擅长提炼高价值商业摘要与准确商务翻译。"},
                {"role": "user", "content": prompt},
            ], timeout=25)
            m_b = re.search(r"===BULLETS===\s*(.*?)(?:===TRANSLATION===|$)", reply, re.S)
            m_t = re.search(r"===TRANSLATION===\s*(.*)$", reply, re.S)
            if m_b:
                bullets = [
                    re.sub(r"^\d+[\.、\)\s]+", "", ln.strip("-•* \t"))
                    for ln in m_b.group(1).splitlines()
                    if ln.strip()
                ][:3]
            if is_zh:
                tr_html = art.get("content_html") or "".join(f"<p>{html_lib.escape(p)}</p>" for p in paras)
            elif m_t and len(m_t.group(1).strip()) > 30:
                tr_paras = [f"<p>{html_lib.escape(p.strip())}</p>" for p in re.split(r"\n{2,}", m_t.group(1).strip()) if p.strip()]
                tr_html = "".join(tr_paras)
            if bullets:
                engine = "ai"
    except Exception:
        pass

    # 2. 未配置大模型或调用失败时的优雅降级（免费翻译接口 + 本地关键句提炼）
    if is_zh:
        if not tr_html:
            tr_html = art.get("content_html") or "".join(f"<p>{html_lib.escape(p)}</p>" for p in paras)
        if not bullets:
            bullets = _extractive_bullets("\n".join(paras), title, limit=3)
    else:
        tr_paras: list[str] = []
        if not tr_html:
            tr_paras, tr_ok = _gtx_translate_chunks([title] + paras)
            if tr_ok and tr_paras:
                tr_title = tr_paras[0]
                rest = tr_paras[1:] or tr_paras
                tr_html = f"<h3>{html_lib.escape(tr_title)}</h3>" + "".join(f"<p>{html_lib.escape(p)}</p>" for p in rest)
                if engine == "local":
                    engine = "translate+local"
            else:
                tr_html = (
                    "<p><strong>提示：</strong>暂未配置大模型 API 密钥且在线翻译接口当前不可达，"
                    "为您保留英文原文与要点。</p>"
                    + "".join(f"<p>{html_lib.escape(p)}</p>" for p in paras)
                )
        if not bullets:
            bullet_src = " ".join(tr_paras[1:] if tr_paras else paras)
            bullets = _extractive_bullets(bullet_src, tr_paras[0] if tr_paras else title, limit=3)

    safe_tr, _, _ = _sanitize_article_html(tr_html)
    if not safe_tr:
        safe_tr = "<p>" + html_lib.escape(art.get("summary") or title) + "</p>"
    bullets = bullets[:3]

    with locked_db() as c:
        c.execute(
            "UPDATE trade_news SET ai_summary=?, translated_html=? WHERE id=?",
            (json.dumps(bullets, ensure_ascii=False), safe_tr, nid),
        )
        c.commit()

    return {
        "ok": True,
        "id": nid,
        "bullets": bullets,
        "translated_html": safe_tr,
        "is_zh": is_zh,
        "engine": engine,
        "message": "已提炼 3 条核心摘要" + ("" if is_zh else "并翻译成中文"),
    }


def _read_daily_state(c) -> tuple[str, str]:
    try:
        rows = {
            r[0]: r[1]
            for r in c.execute(
                "SELECT k, v FROM settings WHERE k IN ('news_last_daily_day', 'news_last_daily_at')"
            ).fetchall()
        }
        return rows.get("news_last_daily_day", ""), rows.get("news_last_daily_at", "")
    except Exception:
        return "", ""


def get_schedule_config(c=None) -> dict:
    n = dict((load_config().get("news") or {}))
    daily_time = str(n.get("daily_time") or "08:00").strip()
    if not re.fullmatch(r"\d{2}:\d{2}", daily_time):
        daily_time = "08:00"
    last_day, last_at = _read_daily_state(c) if c is not None else ("", "")
    return {
        "ok": True,
        "enabled": bool(n.get("enabled", True)),
        "daily_time": daily_time,
        "auto_fetch_on_start": bool(n.get("auto_fetch_on_start", True)),
        "last_daily_day": last_day,
        "last_daily_at": last_at,
    }


def save_schedule_config(payload: dict, c=None) -> dict:
    cfg = load_config()
    n = cfg.setdefault("news", {})
    if "enabled" in payload:
        en = payload.get("enabled")
        n["enabled"] = bool(en) if not isinstance(en, str) else en.lower() not in ("0", "false", "off")
    if "daily_time" in payload:
        dt_str = str(payload.get("daily_time") or "").strip()
        if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", dt_str):
            return {"ok": False, "message": "每日抓取时间格式应为 HH:MM（例如 08:00）"}
        n["daily_time"] = dt_str
    if "auto_fetch_on_start" in payload:
        af = payload.get("auto_fetch_on_start")
        n["auto_fetch_on_start"] = bool(af) if not isinstance(af, str) else af.lower() not in ("0", "false", "off")
    save_config(cfg)
    st = get_schedule_config(c)
    st["message"] = "每日自动抓取计划已保存（%s · 每天 %s）" % (
        "已开启" if st["enabled"] else "已暂停", st["daily_time"]
    )
    return st


def run_daily_if_due(locked_db, now_dt: datetime | None = None, is_startup: bool = False) -> bool:
    """检查是否达到每日抓取时间（或启动补抓当天），是则执行抓取并记录当天状态。"""
    now_dt = now_dt or datetime.now()
    day = now_dt.strftime("%Y-%m-%d")
    hhmm = now_dt.strftime("%H:%M")
    with locked_db() as c:
        ensure(c)
        sc = get_schedule_config(c)
    if not sc["enabled"]:
        return False
    if sc["last_daily_day"] == day:
        return False
    if is_startup and not sc["auto_fetch_on_start"] and hhmm < sc["daily_time"]:
        return False
    if (not is_startup) and hhmm < sc["daily_time"]:
        return False

    res = refresh_sources(locked_db, force=False)
    if res.get("skipped"):
        return False
    ts = now_dt.strftime("%Y-%m-%d %H:%M:%S")
    with locked_db() as c:
        c.execute(
            "INSERT INTO settings(k,v) VALUES('news_last_daily_day',?) "
            "ON CONFLICT(k) DO UPDATE SET v=excluded.v",
            (day,),
        )
        c.execute(
            "INSERT INTO settings(k,v) VALUES('news_last_daily_at',?) "
            "ON CONFLICT(k) DO UPDATE SET v=excluded.v",
            (ts,),
        )
        c.commit()
    try:
        log("INFO", "每日资讯/播客/视频定时抓取完成：成功 %d/%d 源，新增 %d 条" % (
            res.get("sources_ok", 0), res.get("sources_total", 0), res.get("added", 0)))
    except Exception:
        pass
    return True


def daily_scheduler(stop_event: threading.Event, locked_db) -> None:
    """后台每日全媒体定时抓取线程：开机补抓一次，此后每分钟检查到点抓取。"""
    if stop_event.wait(6.0):
        return
    try:
        run_daily_if_due(locked_db, is_startup=True)
    except Exception as e:
        try:
            log("ERROR", "每日资讯首次补抓出错：%s" % e)
        except Exception:
            pass
    while not stop_event.is_set():
        try:
            run_daily_if_due(locked_db, is_startup=False)
        except Exception as e:
            try:
                log("ERROR", "每日资讯定时抓取出错：%s" % e)
            except Exception:
                pass
        stop_event.wait(60.0)


def feed(c, q: dict) -> dict:
    ensure(c)
    cat = (q.get("category") or "").strip()
    if cat in LEGACY_CAT_MAP:
        cat = LEGACY_CAT_MAP[cat]
    region = (q.get("region") or "").strip()
    kw = (q.get("q") or "").strip()
    bm = q.get("bookmarked") == "1"
    limit = min(80, max(5, int(q.get("limit") or 30)))
    where, args = [], []
    if cat and cat in CATEGORIES:
        where.append("category=?"); args.append(cat)
    if region in ("cn", "global"):
        where.append("region=?"); args.append(region)
    if bm:
        where.append("bookmarked=1")
    if kw:
        lk = "%" + kw + "%"
        where.append("(title LIKE ? OR summary LIKE ? OR source LIKE ? OR impact_tag LIKE ?)")
        args += [lk] * 4
    wsql = (" WHERE " + " AND ".join(where)) if where else ""
    items = [dict(r) for r in c.execute(
        "SELECT id,title,summary,cover_image,author,read_minutes,full_fetched,category,region,lang,"
        "source,url,published_at,impact_tag,action_tip,media_type,platform,media_url,duration,"
        "is_live,bookmarked FROM trade_news"
        f"{wsql} ORDER BY is_live DESC, published_at DESC, id DESC LIMIT ?",
        args + [limit],
    ).fetchall()]
    for it in items:
        it["category_label"] = CATEGORIES.get(it["category"], it["category"])
        it["has_full"] = int(it.get("full_fetched") or 0) == 1
    ticker = [dict(r) for r in c.execute(
        "SELECT id,title,category,source,published_at,impact_tag,media_type,platform,is_live,region FROM trade_news "
        "ORDER BY is_live DESC, published_at DESC, id DESC LIMIT 12"
    ).fetchall()]
    for t in ticker:
        t["category_label"] = CATEGORIES.get(t["category"], t["category"])
    counts = {r["category"]: r["n"] for r in c.execute(
        "SELECT category, COUNT(*) n FROM trade_news GROUP BY category"
    ).fetchall()}
    live_n = c.execute("SELECT COUNT(*) FROM trade_news WHERE is_live=1").fetchone()[0]
    src_ok = c.execute("SELECT COUNT(*) FROM trade_news_sources WHERE enabled=1 AND last_ok_at<>''").fetchone()[0]
    last_fetch = c.execute("SELECT MAX(fetched_at) FROM trade_news").fetchone()[0] or ""
    sc = get_schedule_config(c)
    return {
        "ok": True,
        "items": items,
        "ticker": ticker,
        "categories": CATEGORIES,
        "counts": counts,
        "total": sum(counts.values()),
        "meta": {
            "live_count": live_n,
            "sources_ok": src_ok,
            "last_fetch": last_fetch,
            "mode": "live" if live_n > 0 else "offline_cache",
            "daily_enabled": sc["enabled"],
            "daily_time": sc["daily_time"],
            "last_daily_day": sc["last_daily_day"],
            "last_daily_at": sc["last_daily_at"],
        },
    }


def _handle_get(c, path: str, q: dict):
    if path == "/api/news/feed":
        return feed(c, q)
    if path == "/api/news/sources":
        ensure(c)
        rows = [dict(r) for r in c.execute("SELECT * FROM trade_news_sources ORDER BY category, id").fetchall()]
        return {"ok": True, "items": rows, "categories": CATEGORIES, "schedule": get_schedule_config(c)}
    if path == "/api/news/schedule":
        ensure(c)
        return get_schedule_config(c)
    return None


def _handle_post(c, path: str, b: dict, user=None):
    ensure(c)
    if path == "/api/news/schedule":
        return save_schedule_config(b, c)
    if path == "/api/news/bookmark":
        nid = int(b.get("id") or 0)
        bm = 1 if b.get("bookmarked", True) else 0
        c.execute("UPDATE trade_news SET bookmarked=? WHERE id=?", (bm, nid))
        return {"ok": True, "bookmarked": bool(bm), "message": "已收藏" if bm else "已取消收藏"}
    if path == "/api/news/source/save":
        sid = int(b.get("id") or 0)
        name = (b.get("name") or "").strip()[:80]
        url = _normalize_source_url(b.get("url") or "")
        cat = b.get("category")
        if cat in LEGACY_CAT_MAP:
            cat = LEGACY_CAT_MAP[cat]
        if cat not in CATEGORIES:
            cat = "trade"
        region = b.get("region") if b.get("region") in ("cn", "global") else "cn"
        lang = b.get("lang") if b.get("lang") in ("zh", "en") else "zh"
        en = 1 if b.get("enabled", True) else 0
        if not name or not url.startswith(("http://", "https://")):
            return {"ok": False, "message": "请填写订阅名称和有效的 http/https RSS 链接"}
        if sid:
            c.execute("UPDATE trade_news_sources SET name=?, category=?, region=?, lang=?, url=?, enabled=? WHERE id=?",
                      (name, cat, region, lang, url, en, sid))
        else:
            c.execute("INSERT OR REPLACE INTO trade_news_sources(name,category,region,lang,url,enabled,created_at) VALUES(?,?,?,?,?,?,?)",
                      (name, cat, region, lang, url, en, now_str()))
        return {"ok": True, "message": "RSS 订阅源已保存"}
    if path == "/api/news/source/toggle":
        sid = int(b.get("id") or 0)
        en = 1 if b.get("enabled", True) else 0
        c.execute("UPDATE trade_news_sources SET enabled=? WHERE id=?", (en, sid))
        return {"ok": True, "message": "订阅源已启用" if en else "订阅源已停用"}
    if path == "/api/news/sources/reset":
        now = now_str()
        for name, cat, url, reg, lang in DEFAULT_SOURCES:
            c.execute(
                "INSERT INTO trade_news_sources(name,category,region,lang,url,enabled,created_at) VALUES(?,?,?,?,?,1,?) "
                "ON CONFLICT(url) DO UPDATE SET name=excluded.name, category=excluded.category, region=excluded.region, lang=excluded.lang, enabled=1",
                (name, cat, reg, lang, url, now),
            )
        return {"ok": True, "message": "已恢复全部 %d 个媒体与视频播客订阅源" % len(DEFAULT_SOURCES)}
    if path == "/api/news/source/delete":
        sid = int(b.get("id") or 0)
        c.execute("DELETE FROM trade_news_sources WHERE id=?", (sid,))
        return {"ok": True, "message": "订阅源已删除"}
    return None


def get_module_spec():
    from framework import ModuleSpec
    return ModuleSpec(
        id="news",
        name="全媒体资讯与站内阅读",
        version="7.1.0",
        prefix="/api/news/",
        description="覆盖时政、外贸、财经、科技、销售、管理 6 大频道的国内外主流 RSS 聚合与站内全文提取阅读器",
        ensure_schema=ensure,
        handle_get=_handle_get,
        handle_post=_handle_post,
        nolock_get={
            "/api/news/article": get_article,
        },
        nolock_post={
            "/api/news/refresh": lambda locked_db, b: refresh_sources(locked_db, force=True),
            "/api/news/ai-assist": ai_assist,
        },
        audit_names={
            "/api/news/source/save": "保存新闻订阅源",
            "/api/news/source/delete": "删除新闻订阅源",
            "/api/news/sources/reset": "重置默认媒体源",
        },
        sub_entries=[
            {"id": "feed", "label": "实时新闻中心"},
            {"id": "sources", "label": "订阅源管理"},
        ],
    )
