/* 外贸工作台 Pro v7.0 · 完整交互式新手引导与配置手册（邮箱 IMAP / 系统设置 / 报价装箱 / 商业部署授权 / 双平台安装） */
(function () {
  'use strict';

  const MAIL_PRESETS = [
    {
      key: 'qiye163',
      name: '网易企业邮（QiYe 163）',
      imapHost: 'imap.qiye.163.com',
      imapPort: 993,
      smtpHost: 'smtp.qiye.163.com',
      smtpPort: 465,
      smtpSsl: '1',
      authGuide: '登录网页版网易企业邮 → 设置 → 客户端设置 → 开启 IMAP/SMTP 服务 → 生成「客户端授权密码」，将其填入本系统授权码栏。',
    },
    {
      key: 'exmail',
      name: '腾讯企业邮（Exmail QQ）',
      imapHost: 'imap.exmail.qq.com',
      imapPort: 993,
      smtpHost: 'smtp.exmail.qq.com',
      smtpPort: 465,
      smtpSsl: '1',
      authGuide: '登录网页版腾讯企业邮 → 设置 → 邮箱绑定/微信安全登录 → 开启安全登录 → 生成「客户端专用密码」填入本系统。',
    },
    {
      key: 'aliyun',
      name: '阿里企业邮（Aliyun）',
      imapHost: 'imap.qiye.aliyun.com',
      imapPort: 993,
      smtpHost: 'smtp.qiye.aliyun.com',
      smtpPort: 465,
      smtpSsl: '1',
      authGuide: '登录网页版阿里企业邮 → 设置 → 账户与安全 → 第三方客户端安全密码 → 开启并生成专用密码。',
    },
    {
      key: 'qq',
      name: 'QQ 个人邮箱',
      imapHost: 'imap.qq.com',
      imapPort: 993,
      smtpHost: 'smtp.qq.com',
      smtpPort: 465,
      smtpSsl: '1',
      authGuide: '登录网页版 QQ 邮箱 → 设置 → 账户 → 下拉找到「POP3/IMAP/SMTP服务」→ 开启 IMAP 并按提示发短信获取 16 位授权码。',
    },
    {
      key: '163',
      name: '网易 163 个人邮箱',
      imapHost: 'imap.163.com',
      imapPort: 993,
      smtpHost: 'smtp.163.com',
      smtpPort: 465,
      smtpSsl: '1',
      authGuide: '登录网页版 163 邮箱 → 设置 → POP3/SMTP/IMAP → 开启 IMAP/SMTP 服务 → 新增客户端授权密码。',
    },
    {
      key: 'gmail',
      name: 'Gmail / Google Workspace',
      imapHost: 'imap.gmail.com',
      imapPort: 993,
      smtpHost: 'smtp.gmail.com',
      smtpPort: 465,
      smtpSsl: '1',
      authGuide: 'Google 账号 → 安全性 → 开启「两步验证」→ 搜索「应用专用密码」生成 16 位密码；国内网络请同时在「界面与网络」填写代理地址（如 http://127.0.0.1:7890）。',
    },
    {
      key: 'outlook',
      name: 'Outlook / Office 365',
      imapHost: 'outlook.office365.com',
      imapPort: 993,
      smtpHost: 'smtp.office365.com',
      smtpPort: 587,
      smtpSsl: '0',
      authGuide: 'Microsoft 账户安全设置 → 开启两步验证并创建应用密码；企业租户需管理员在 Exchange 后台允许认证 IMAP/SMTP。',
    },
  ];

  const CHAPTERS = [
    { id: 'overview', num: '01', label: '快速上手与体检', title: '快速上手与配置体检', sub: '先看当前电脑哪些基础配置已就绪，按顺序 5 分钟即可投入正式业务' },
    { id: 'imap', num: '02', label: '邮箱 IMAP 与授权码', title: '邮箱 IMAP / SMTP 与授权码设置', sub: '支持 7 大主流外贸邮箱参数一键填入，全程本机加密存储、只读收取不改已读状态' },
    { id: 'settings', num: '03', label: '提醒、语音与备份', title: '后台提醒、离线语音与备份设置', sub: '关闭窗口仍可后台守护收信弹窗；本地语音听写与 NAS 共享存储一步到位' },
    { id: 'quotation', num: '04', label: '报价、汇率与装柜', title: '自动报价、实时汇率与 40HQ 装箱', sub: '钢厂/芯材速选固定、涂层镀层加价、实时牌价、可编辑毛利、40HQ 单箱海运费与钢托盘预填' },
    { id: 'crm', num: '05', label: '每日外贸业务流程', title: '每日外贸业务全链路', sub: '从询盘进线、客户 360 跟进、商机推进、合同回款到每日行业播客资讯' },
    { id: 'commercial', num: '06', label: '商业部署与授权', title: '商业部署、白标定制与授权激活', sub: '换企业 Logo/抬头、开关行业插件、签发 TDPRO 离线授权码、局域网共享与外网穿透' },
    { id: 'install', num: '07', label: 'Windows / Mac 安装', title: 'Windows 与 MacBook M 系列安装升级', sub: '单文件安装、Apple Silicon 原生应用打包、数据目录与无损升级说明' },
  ];

  const st = {
    open: false,
    chapter: 'overview',
    checks: null,
    machineCode: '',
    loadingChecks: false,
  };

  const escH = (s) => (typeof window.esc === 'function' ? window.esc(s) : String(s == null ? '' : s).replace(/[&<>"']/g, (m) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[m])));

  function copyText(txt, msg) {
    if (!txt) return;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(txt).then(() => {
        if (typeof toast === 'function') toast(msg || '已复制到剪贴板');
      }).catch(() => {
        if (typeof toast === 'function') toast('复制失败，请手动选中复制', true);
      });
    } else if (typeof toast === 'function') {
      toast('请手动选中复制', true);
    }
  }

  function jumpTo(view, sub) {
    closeGuide();
    if (typeof go === 'function') go(view);
    if (view === 'settings') {
      setTimeout(() => {
        const targetTab = sub === 'ui-notif' ? 'ui' : (sub || 'mail');
        if (typeof window.TDSetSettingsTab === 'function') window.TDSetSettingsTab(targetTab);
        const scrollEl = sub === 'ui-notif'
          ? document.getElementById('notifSettingsPanel')
          : (sub === 'mail' ? document.getElementById('sHost') : null);
        if (scrollEl && scrollEl.scrollIntoView) scrollEl.scrollIntoView({ behavior: 'smooth', block: 'center' });
      }, 120);
    } else if (view === 'commercial') {
      setTimeout(() => {
        if (typeof window.TDSetCommercialTab === 'function') window.TDSetCommercialTab(sub || 'brand');
      }, 120);
    } else if (view === 'quotation' && sub) {
      setTimeout(() => {
        if (window.TDFramework && TDFramework.openSubView) TDFramework.openSubView('quotation', sub);
      }, 80);
    }
  }

  function applyMailPreset(key, jumpSettings) {
    const p = MAIL_PRESETS.find((x) => x.key === key);
    if (!p) return;
    const fill = () => {
      const setVal = (id, v) => { const el = document.getElementById(id); if (el) el.value = String(v); };
      const en = document.getElementById('sImapEnabled');
      if (en) en.checked = true;
      setVal('sHost', p.imapHost);
      setVal('sPort', p.imapPort);
      setVal('sFolder', 'INBOX');
      setVal('sSmtpHost', p.smtpHost);
      setVal('sSmtpPort', p.smtpPort);
      setVal('sSmtpSsl', p.smtpSsl);
      const presetSel = document.getElementById('sImapPreset');
      if (presetSel) presetSel.value = p.key;
      const tip = document.getElementById('sImapPresetTip');
      if (tip) tip.textContent = p.name + ' 授权码获取：' + p.authGuide;
      const userEl = document.getElementById('sUser');
      if (userEl) { userEl.focus(); userEl.scrollIntoView({ behavior: 'smooth', block: 'center' }); }
      if (typeof toast === 'function') toast('已填入 ' + p.name + ' 的 IMAP/SMTP 参数，请继续填写邮箱账号与授权码');
    };
    if (jumpSettings) {
      jumpTo('settings', 'mail');
      setTimeout(fill, 240);
    } else {
      fill();
    }
  }

  async function fetchChecklistStatus() {
    st.loadingChecks = true;
    let s = null;
    let ov = null;
    try { s = await api('/api/settings'); } catch (e) {}
    try { ov = await api('/api/commercial/overview'); } catch (e) {}
    st.loadingChecks = false;
    const cfg = (s && (s.config || s)) || {};
    const imap = cfg.imap || {};
    const smtp = cfg.smtp || {};
    const notif = cfg.notifications || {};
    const brand = (ov && ov.brand) || {};
    const lic = (ov && ov.license) || {};
    const net = (ov && ov.network) || {};
    if (ov && ov.machine_code) st.machineCode = ov.machine_code;

    st.checks = [
      {
        title: '邮箱 IMAP 实时收信',
        desc: imap.enabled && cfg._password_set ? ('已启用：' + (imap.user || imap.host)) : '填写服务器、账号与客户端授权码，开启自动抓询盘',
        ok: !!(imap.enabled && imap.host && imap.user && cfg._password_set),
        actionLabel: '去配置邮箱',
        goView: 'settings',
        goSub: 'mail',
      },
      {
        title: '系统内一键发信（SMTP）',
        desc: smtp.enabled && smtp.host ? ('已启用：' + smtp.host) : '可选；开启后可在询盘详情直接发信回复客户',
        ok: !!(smtp.enabled && smtp.host),
        actionLabel: '去设置 SMTP',
        goView: 'settings',
        goSub: 'mail',
      },
      {
        title: '后台常驻与弹窗提醒',
        desc: (notif.desktop_popup || notif.browser_popup) ? '已开启新邮件 / 到期代办弹窗提醒' : '建议开启桌面弹窗提醒，关掉窗口也不漏询盘',
        ok: !!(notif.desktop_popup || notif.browser_popup),
        actionLabel: '去开启提醒',
        goView: 'settings',
        goSub: 'ui-notif',
      },
      {
        title: '企业白标与报价单抬头',
        desc: (brand.company_cn || brand.company_en) ? ('当前抬头：' + (brand.company_cn || brand.company_en)) : '更换为贵司中英文名称、地址与 Logo，同步到报价单与登录页',
        ok: !!(brand.company_cn || brand.company_en),
        actionLabel: '去设置白标',
        goView: 'commercial',
        goSub: 'brand',
      },
      {
        title: '商业授权或团队共享就绪',
        desc: lic.activated ? ('正版已激活：' + (lic.edition_label || '商业版')) : (net.lan_enabled ? ('局域网共享已开启：' + (net.lan_url || '')) : '试用期可正常使用全部功能；正式交付可激活离线授权码'),
        ok: !!(lic.activated || net.lan_enabled),
        actionLabel: '查看授权部署',
        goView: 'commercial',
        goSub: 'license',
      },
    ];
    if (st.open) renderModal();
  }

  function renderChapterHtml(id) {
    if (id === 'overview') {
      const checks = st.checks || [];
      const doneCnt = checks.filter((x) => x.ok).length;
      return (
        '<div class="v7-guide-note"><b>欢迎使用外贸工作台 Pro v7.2</b>：原生桌面客户端开箱即用，打通邮箱抓询盘、客户 360 跟进、自动算价（含出口退税与双口径毛利）与 40HQ 装箱、合同回款与商业部署授权。</div>' +
        '<div class="sec-title" style="margin:2px 0 0">当前电脑配置体检（已完成 ' + doneCnt + ' / ' + (checks.length || 5) + '）</div>' +
        (checks.length ? checks.map((c) =>
          '<div class="v7-guide-check">' +
            '<div class="v7-guide-check-main">' +
              '<span class="v7-guide-dot' + (c.ok ? ' ok' : '') + '">' + (c.ok ? '✓' : '·') + '</span>' +
              '<div><b>' + escH(c.title) + '</b><div class="hint">' + escH(c.desc) + '</div></div>' +
            '</div>' +
            '<button type="button" class="btn btn-sm' + (c.ok ? '' : ' btn-primary') + '" data-gd-go="' + escH(c.goView) + '" data-gd-sub="' + escH(c.goSub) + '">' + escH(c.actionLabel) + '</button>' +
          '</div>'
        ).join('') : '<div class="hint">正在读取当前配置状态…</div>') +
        '<div class="v7-guide-grid">' +
          '<div class="v7-guide-card"><b>① 接通邮箱</b><p>在「邮箱 IMAP 与授权码」一键填入 7 大主流邮箱参数，输入授权码并点「测试连接」验证通过。</p></div>' +
          '<div class="v7-guide-card"><b>② 开启提醒与备份</b><p>开启后台常驻托盘弹窗，确保新询盘与到期代办不漏看；设置自动备份目录防止换机丢失。</p></div>' +
          '<div class="v7-guide-card"><b>③ 报价与装箱</b><p>利用实时汇率、涂层加价表、40HQ 海运费与预填钢托盘费一键出 PDF / 可编辑 Excel。</p></div>' +
          '<div class="v7-guide-card"><b>④ 商业交付部署</b><p>替换企业 Logo 与抬头、配置局域网团队账号或内网穿透、用机器码激活离线正版授权。</p></div>' +
        '</div>' +
        '<div class="v7-guide-kbd">' +
          '<span><kbd>Ctrl + K</kbd> 全局搜索与快捷命令</span>' +
          '<span><kbd>Alt + V</kbd> 任意输入框离线语音听写</span>' +
          '<span><kbd>Alt + D</kbd> 浅色 / 深色主题切换</span>' +
          '<span><kbd>Esc</kbd> 关闭当前弹窗或抽屉</span>' +
        '</div>'
      );
    }

    if (id === 'imap') {
      const rows = MAIL_PRESETS.map((p) =>
        '<tr>' +
          '<td><b>' + escH(p.name) + '</b><div class="hint">' + escH(p.authGuide) + '</div></td>' +
          '<td><code>' + escH(p.imapHost) + '</code><div class="hint">端口 ' + p.imapPort + ' (SSL)</div></td>' +
          '<td><code>' + escH(p.smtpHost) + '</code><div class="hint">端口 ' + p.smtpPort + ' (' + (p.smtpSsl === '1' ? 'SSL' : 'STARTTLS') + ')</div></td>' +
          '<td><button type="button" class="btn btn-sm btn-primary" data-gd-preset="' + escH(p.key) + '">一键填入</button></td>' +
        '</tr>'
      ).join('');
      return (
        '<div class="v7-guide-note warn"><b>重要提示：授权码 ≠ 邮箱登录密码！</b> 几乎所有企业邮箱与个人邮箱都要求填写「客户端授权码 / 应用专用密码」，直接填网页登录密码会被服务器拒绝。本系统使用<b>只读 IMAP 方式收信</b>，不会把您邮箱里的未读邮件标记为已读。</div>' +
        '<div class="table-wrap"><table class="v7-guide-table">' +
          '<thead><tr><th>邮箱服务商与授权码获取路径</th><th>IMAP 收信服务器</th><th>SMTP 发信服务器</th><th>快捷操作</th></tr></thead>' +
          '<tbody>' + rows + '</tbody>' +
        '</table></div>' +
        '<div class="v7-guide-card"><b>五步完成邮箱接入</b>' +
          '<ol class="v7-guide-steps">' +
            '<li>点击上表对应邮箱的 <b>「一键填入」</b>（或前往「系统设置 → 邮箱与同步」在下拉框选择邮箱服务商），系统会自动填好 IMAP/SMTP 地址与端口；</li>' +
            '<li>登录该邮箱网页版，按提示开启 IMAP 服务并生成<b>客户端授权密码</b>；</li>' +
            '<li>回到工作台填写完整<b>邮箱账号</b>，将授权码粘贴到「客户端授权码 / 专用密码」栏（仅加密保存在本机）；</li>' +
            '<li>点击 <b>「测试连接」</b>，确认提示连接成功后点击 <b>「保存设置」</b>；</li>' +
            '<li>点击侧边栏左下角 <b>「立即同步邮箱」</b> 即可开始抓取询盘并自动识别建档。如需系统内直接回信，同时打开下方「邮件发送（SMTP）」开关并复用同一授权码即可。</li>' +
          '</ol>' +
        '</div>' +
        '<div class="v7-guide-grid">' +
          '<div class="v7-guide-card"><b>报错排查：认证失败 / Login failed</b><p>90% 是误填了网页登录密码，或网页版未打开 IMAP 开关。重新生成授权码并确认账号是完整邮箱地址。</p></div>' +
          '<div class="v7-guide-card"><b>报错排查：连接超时（Gmail / Outlook）</b><p>国内访问海外邮局请在「系统设置 → 界面与网络 → 连外网」填写代理地址（如 <code>http://127.0.0.1:7890</code>），点「网络诊断」确认畅通。</p></div>' +
          '<div class="v7-guide-card"><b>免密码备选：网易邮箱大师本地缓存</b><p>如果暂未申请授权码且电脑装有网易邮箱大师，可开启「本地缓存通道」回溯历史邮件，无需输入密码。</p></div>' +
        '</div>' +
        '<div class="form-actions"><button type="button" class="btn btn-primary" data-gd-go="settings" data-gd-sub="mail">立即前往邮箱设置 →</button></div>'
      );
    }

    if (id === 'settings') {
      return (
        '<div class="v7-guide-grid">' +
          '<div class="v7-guide-card"><b>后台常驻与弹窗提醒</b><p>开启「开机静默后台运行」与「系统桌面弹窗」，关闭浏览器窗口后主程序仍驻留系统托盘守护收信，有新询盘或到期代办会立即弹窗提醒并可设置免打扰时段。</p><div><button type="button" class="btn btn-sm btn-primary" data-gd-go="settings" data-gd-sub="ui-notif">打开提醒设置 →</button></div></div>' +
          '<div class="v7-guide-card"><b>SenseVoice 离线语音输入</b><p>全程在本地 CPU 完成转写，不上传第三方接口。在任意输入框获得焦点后按 <code>Alt + V</code> 或点右下角语音胶囊即可中英混合听写。</p><div><button type="button" class="btn btn-sm" data-gd-go="settings" data-gd-sub="ui">查看语音设置 →</button></div></div>' +
          '<div class="v7-guide-card"><b>自动备份与极空间 / NAS</b><p>支持定时轻量库备份与含附件完整备份，可设置移动硬盘/OneDrive 副目录。附件可迁往极空间 SMB 共享盘，但 SQLite 数据库始终留在本机保证安全。</p><div><button type="button" class="btn btn-sm" data-gd-go="settings" data-gd-sub="backup">打开备份与存储 →</button></div></div>' +
          '<div class="v7-guide-card"><b>每日待办整理与 Webhook</b><p>每天定时扫描近 N 天未回复的客户邮件自动生成跟进待办，并支持填入企业微信 / 钉钉群机器人 Webhook 推送今日简报。</p><div><button type="button" class="btn btn-sm" data-gd-go="settings" data-gd-sub="mail">打开待办联动 →</button></div></div>' +
          '<div class="v7-guide-card"><b>局域网代理与高德地图 Key</b><p>连外网可自动跟随系统代理或手动填写 Clash/v2rayN HTTP 端口；客户分布地图可选填高德 Web 端 JS API Key（留空仍展示国家清单）。</p><div><button type="button" class="btn btn-sm" data-gd-go="settings" data-gd-sub="ui">打开网络与地图 →</button></div></div>' +
          '<div class="v7-guide-card"><b>账号与角色权限</b><p>支持管理员、主管、业务员多角色分工；普通业务员仅查看与操作授权范围内的功能，保障团队协作与报价红线管控。</p><div><button type="button" class="btn btn-sm" data-gd-go="accounts">管理账号与权限 →</button></div></div>' +
        '</div>'
      );
    }

    if (id === 'quotation') {
      return (
        '<div class="v7-guide-note"><b>报价与装柜闭环</b>：在左侧填报参数与涂层体系 → 点选中间实时报价矩阵卡片加入清单 → 在「3. 正式报价单」确认汇率、毛利、40HQ 海运费与钢托盘包装 → 一键导出同版式 PDF / 可编辑 Excel / Word 合同。</div>' +
        '<div class="v7-guide-card"><b>核心新功能速查</b>' +
          '<ol class="v7-guide-steps">' +
            '<li><b>钢厂彩涂价速选 & 芯材指导价速选</b>：选中后会自动固定在下拉框内显示，并带出对应吨价/立方价与悬停完整规格。</li>' +
            '<li><b>涂层与基板镀层加价表</b>：点击 6 档涂层卡片（PE/SMP/HDP/PVDF 等）即可直切并按当前外板厚度分档算价；下方实时显示基础价 + 涂层 + 镀层 = 有效外板价。</li>' +
            '<li><b>实时汇率联动</b>：点击「实时汇率 ↻」可联网刷新最新 USD/EUR/GBP/AUD/AED 牌价（30 分钟本地缓存，断网自动回退），切换币种自动重算全部明细。</li>' +
            '<li><b>整单 & 单行毛利率可编辑</b>：加入报价明细后，仍可随时修改顶部「目标毛利率 (%)」重算全表，也可直接编辑每一行的「实际毛利」百分比。</li>' +
            '<li><b>40HQ 海运费 & 钢托盘固定预填</b>：海运费按 <code>单箱价 × 40HQ 柜数</code> 计价；钢托盘包装默认预填 <code>¥4,500 / 40HQ</code>，修改后点右上角「设为默认」可永久更新预填值。</li>' +
            '<li><b>Excel / PDF 1:1 同版式导出</b>：导出的 4-Sheet <code>.xlsx</code> 包含深海军蓝抬头、官方 Logo、3D 板型图、40HQ 装柜表及完整 <code>ROUND/SUM</code> 动态公式。</li>' +
          '</ol>' +
        '</div>' +
        '<div class="form-actions">' +
          '<button type="button" class="btn btn-primary" data-gd-go="quotation" data-gd-sub="builder">前往自动报价 →</button>' +
          '<button type="button" class="btn" data-gd-go="packing">前往 3D 装箱核算 →</button>' +
          '<button type="button" class="btn" data-gd-go="profiles">查看 2026 版型库 →</button>' +
        '</div>'
      );
    }

    if (id === 'crm') {
      return (
        '<div class="v7-guide-grid">' +
          '<div class="v7-guide-card"><b>① 今日工作台</b><p>三幕聚焦设计：晨间最要紧的一件事、关键数字卡、逾期回款与今日待办，底部汇聚全球财经热点、海外播客与 YouTube 视频每日定时抓取。</p></div>' +
          '<div class="v7-guide-card"><b>② 询盘收件箱</b><p>自动聚合 IMAP 与本地缓存询盘，内置智能分类与客户关联，点开即可一键回信、转建商机或直接点击「自动算价」。</p></div>' +
          '<div class="v7-guide-card"><b>③ 客户 360 / 公海池 / 拜访</b><p>一客一档聚合联系人、邮件、报价、拜访记录与合同；支持公海池领取回收规则与客户查重合并，避免撞单。</p></div>' +
          '<div class="v7-guide-card"><b>④ 商机管道与特价审批</b><p>按阶段推进在谈商机（Deals）；报价低于公司毛利红线时自动提交主管审批，放行后才可导出正式 PDF 与合同。</p></div>' +
          '<div class="v7-guide-card"><b>⑤ 合同收款与经营 BI</b><p>分批登记定金/进度款/尾款与出运节点，逾期款自动生成催款待办，并在 BI 报表统计回款趋势与业务员业绩。</p></div>' +
          '<div class="v7-guide-card"><b>⑥ 日程日历与技能中心</b><p>支持月历/周历/清单三视图与拖拽改期；技能中心内置多套外贸开发信、报价话术与催款模板，离线可用。</p></div>' +
        '</div>' +
        '<div class="form-actions"><button type="button" class="btn btn-primary" data-gd-go="today">回到今日工作台 →</button><button type="button" class="btn" data-gd-go="inquiries">查看询盘收件箱 →</button></div>'
      );
    }

    if (id === 'commercial') {
      const mc = st.machineCode || '（在「软件授权激活」页复制机器码）';
      const cmd = 'python tools/keygen.py --machine ' + mc + ' --edition enterprise --seats 50 --days 365 --customer "客户公司名"';
      return (
        '<div class="v7-guide-grid">' +
          '<div class="v7-guide-card"><b>1. 品牌白标与行业插件</b><p>在「品牌白标与插件」上传买方透明底 PNG/SVG Logo，修改软件名称、中英文企业全称、地址与品牌主色。给通用外贸客户交付时可关闭「建筑板材垂直插件」，立刻变为轻量通用 CRM。</p><div><button type="button" class="btn btn-sm btn-primary" data-gd-go="commercial" data-gd-sub="brand">打开品牌白标 →</button></div></div>' +
          '<div class="v7-guide-card"><b>2. 多业务员防撞单隔离</b><p>同一页面可开启「私海数据隔离」，设定未跟进自动回收天数与单业务员私海容量上限，保障公司客户资产不流失。</p><div><button type="button" class="btn btn-sm" data-gd-go="commercial" data-gd-sub="brand">配置隔离规则 →</button></div></div>' +
          '<div class="v7-guide-card"><b>3. 局域网团队协作</b><p>在「局域网与远程联网」打开团队共享开关（监听 <code>0.0.0.0:8765</code>），复制局域网网址发给同事，用各自账号登录即可协同办公。</p><div><button type="button" class="btn btn-sm" data-gd-go="commercial" data-gd-sub="network">打开联网设置 →</button></div></div>' +
          '<div class="v7-guide-card"><b>4. 外网远程访问（出差/居家）</b><p>无公网 IP 也能访问办公室主机：页内已备好 <b>Cloudflare Tunnel</b>（免费 HTTPS）与 <b>FRP 内网穿透</b> 配置片段，直接复制部署并点「立即联网检测」验证。</p><div><button type="button" class="btn btn-sm" data-gd-go="commercial" data-gd-sub="network">查看穿透方案 →</button></div></div>' +
        '</div>' +
        '<div class="v7-guide-card"><b>离线正版授权码（TDPRO-）签发与激活流程</b>' +
          '<ol class="v7-guide-steps">' +
            '<li>客户打开 <b>「商业部署与授权 → 软件授权激活」</b>，点击「复制机器码」发给开发者；</li>' +
            '<li>开发者在本机源码目录运行下方命令签发离线签名授权码（全程无需连接授权服务器）：</li>' +
          '</ol>' +
          '<div class="v7-guide-code"><code id="gdKeygenCmd">' + escH(cmd) + '</code><button type="button" class="btn btn-sm" data-gd-copy="gdKeygenCmd">复制命令</button></div>' +
          '<ol class="v7-guide-steps" start="3">' +
            '<li>将生成的 <code>TDPRO-xxxx.yyyy</code> 发回给客户，客户粘贴进输入框并点 <b>「立即验证并激活授权」</b> 即可解锁对应版本与坐席数。</li>' +
          '</ol>' +
          '<div class="head-actions"><button type="button" class="btn btn-sm btn-primary" data-gd-go="commercial" data-gd-sub="license">前往软件授权激活 →</button><button type="button" class="btn btn-sm" data-gd-go="commercial" data-gd-sub="update">前往版本与在线更新 →</button></div>' +
        '</div>'
      );
    }

    return (
      '<div class="v7-guide-grid">' +
        '<div class="v7-guide-card"><b>Windows (x64) 安装与升级</b>' +
          '<ol class="v7-guide-steps">' +
            '<li>解压 <code>外贸工作台-Pro-v7.2.0-Windows-x64.zip</code>；</li>' +
            '<li>双击 <b>「一键安装到本机.bat」</b>（免管理员、免装 Python）；</li>' +
            '<li>自动安装到 <code>%LOCALAPPDATA%\\TradeDeskCRM</code> 并生成桌面快捷方式；</li>' +
            '<li><b>无损升级</b>：先关闭托盘中的旧版，再运行新版安装脚本，客户 <code>data\\</code> 目录会完整保留。</li>' +
          '</ol>' +
        '</div>' +
        '<div class="v7-guide-card"><b>MacBook M 系列 (M1–M4) 安装</b>' +
          '<ol class="v7-guide-steps">' +
            '<li>解压 <code>外贸工作台-Pro-v7.2.0-macOS-AppleSilicon.zip</code>；</li>' +
            '<li>若提示“<b>Apple 无法验证</b>”（macOS 15 Sequoia 默认拦截）：弹窗点「完成」，去 <b>系统设置 → 隐私与安全性 → 拉到底部点「仍要打开」</b>；</li>' +
            '<li><b>零弹窗备选</b>：打开「终端」输入 <code>bash </code>（末尾带空格），把「双击安装-外贸工作台Pro.command」拖入终端后回车；</li>' +
            '<li>脚本自动生成 <b>外贸工作台 Pro.app</b>；需要免 Python 安装包可运行包内 <b>「打包成独立DMG分发版.command」</b>。</li>' +
          '</ol>' +
        '</div>' +
      '</div>' +
      '<div class="v7-guide-card"><b>重要数据目录位置（备份 / 换机只需复制此目录）</b>' +
        '<ul class="v7-guide-steps">' +
          '<li><b>Windows 安装版</b>：<code>%LOCALAPPDATA%\\TradeDeskCRM\\data\\</code>（含 SQLite 数据库、邮件附件、报价单与配置文件）</li>' +
          '<li><b>Windows 绿色便携版</b>：与 <code>外贸工作台.exe</code> 同级的 <code>data\\</code> 目录</li>' +
          '<li><b>macOS .app 版</b>：<code>~/Library/Application Support/TradeDeskCRM/data/</code></li>' +
        '</ul>' +
      '</div>' +
      '<div class="form-actions"><button type="button" class="btn btn-primary" data-gd-go="commercial" data-gd-sub="update">检查新版本 / 上传补丁 →</button><button type="button" class="btn" data-gd-go="commercial" data-gd-sub="install">查看本机安装路径与自启 →</button><button type="button" class="btn" data-gd-go="settings" data-gd-sub="backup">前往备份与恢复 →</button></div>'
    );
  }

  let modalEl = null;

  function ensureModal() {
    if (modalEl) return modalEl;
    const mask = document.createElement('div');
    mask.className = 'v7-guide-mask';
    mask.id = 'v7GuideModal';
    mask.innerHTML =
      '<div class="v7-guide-box" role="dialog" aria-modal="true" aria-label="新手引导与配置手册">' +
        '<aside class="v7-guide-side">' +
          '<div class="v7-guide-brand"><b>新手引导与配置手册</b><span>外贸工作台 Pro v' + escH(window.__TD_VERSION__ || '7.1.0') + '</span></div>' +
          '<div class="v7-guide-prog" id="gdProgBox"></div>' +
          '<nav class="v7-guide-nav" id="gdNav"></nav>' +
          '<div class="v7-guide-side-foot">' +
            '<button type="button" class="btn btn-sm" id="gdSpotlightBtn">查看界面聚光灯导览</button>' +
            '<button type="button" class="btn btn-sm" id="gdRefreshCheck">刷新配置体检</button>' +
          '</div>' +
        '</aside>' +
        '<div class="v7-guide-right">' +
          '<div class="v7-guide-head">' +
            '<div><h2 id="gdTitle"></h2><p id="gdSub"></p></div>' +
            '<button type="button" class="icon-btn" id="gdCloseBtn" aria-label="关闭新手引导">✕</button>' +
          '</div>' +
          '<div class="v7-guide-main" id="gdMain"></div>' +
          '<div class="v7-guide-foot">' +
            '<div class="v7-guide-foot-l">' +
              '<label class="v7-guide-dont"><input type="checkbox" id="gdDontAuto"> 关闭后不再自动弹出</label>' +
              '<span class="hint" id="gdStepIdx"></span>' +
            '</div>' +
            '<div class="head-actions">' +
              '<button type="button" class="btn btn-sm" id="gdPrevBtn">上一章</button>' +
              '<button type="button" class="btn btn-sm btn-primary" id="gdNextBtn">下一章</button>' +
            '</div>' +
          '</div>' +
        '</div>' +
      '</div>';
    document.body.appendChild(mask);

    mask.addEventListener('click', (e) => {
      if (e.target === mask || e.target.id === 'gdCloseBtn') return closeGuide();
      const tb = e.target.closest('[data-gd-ch]');
      if (tb) { st.chapter = tb.dataset.gdCh; renderModal(); return; }
      const goBtn = e.target.closest('[data-gd-go]');
      if (goBtn) return jumpTo(goBtn.dataset.gdGo, goBtn.dataset.gdSub || '');
      const preBtn = e.target.closest('[data-gd-preset]');
      if (preBtn) return applyMailPreset(preBtn.dataset.gdPreset, true);
      const cpBtn = e.target.closest('[data-gd-copy]');
      if (cpBtn) {
        const node = document.getElementById(cpBtn.dataset.gdCopy);
        if (node) copyText(node.textContent, '已复制开发者签发命令');
        return;
      }
      if (e.target.id === 'gdRefreshCheck') { fetchChecklistStatus(); return; }
      if (e.target.id === 'gdSpotlightBtn') {
        closeGuide();
        if (typeof window.startSpotlightTour === 'function') window.startSpotlightTour();
        return;
      }
      if (e.target.id === 'gdPrevBtn') {
        const idx = CHAPTERS.findIndex((c) => c.id === st.chapter);
        if (idx > 0) { st.chapter = CHAPTERS[idx - 1].id; renderModal(); }
        return;
      }
      if (e.target.id === 'gdNextBtn') {
        const idx = CHAPTERS.findIndex((c) => c.id === st.chapter);
        if (idx < CHAPTERS.length - 1) { st.chapter = CHAPTERS[idx + 1].id; renderModal(); }
        else closeGuide();
      }
    });

    document.addEventListener('keydown', (e) => {
      if (st.open && e.key === 'Escape') closeGuide();
    });

    modalEl = mask;
    return mask;
  }

  function renderModal() {
    const el = ensureModal();
    const idx = Math.max(0, CHAPTERS.findIndex((c) => c.id === st.chapter));
    const cur = CHAPTERS[idx];
    const checks = st.checks || [];
    const doneCnt = checks.filter((x) => x.ok).length;
    const pct = checks.length ? Math.round((doneCnt / checks.length) * 100) : 0;

    el.querySelector('#gdProgBox').innerHTML =
      '<div class="v7-guide-prog-top"><span>初始配置进度</span><b>' + doneCnt + ' / ' + (checks.length || 5) + '</b></div>' +
      '<div class="pk-meter"><i style="width:' + pct + '%"></i></div>';

    el.querySelector('#gdNav').innerHTML = CHAPTERS.map((c) =>
      '<button type="button" class="v7-guide-tab' + (c.id === cur.id ? ' on' : '') + '" data-gd-ch="' + c.id + '">' +
        '<em>' + c.num + '</em><span>' + escH(c.label) + '</span>' +
      '</button>'
    ).join('');

    el.querySelector('#gdTitle').textContent = cur.title;
    el.querySelector('#gdSub').textContent = cur.sub;
    el.querySelector('#gdMain').innerHTML = renderChapterHtml(cur.id);
    el.querySelector('#gdMain').scrollTop = 0;
    el.querySelector('#gdStepIdx').textContent = '第 ' + (idx + 1) + ' / ' + CHAPTERS.length + ' 章 · 随时可点右上角「? 新手引导」重开';
    const cb = el.querySelector('#gdDontAuto');
    if (cb) {
      try { cb.checked = localStorage.getItem('td_guide_completed') === '1'; } catch (e) {}
    }
    el.querySelector('#gdPrevBtn').disabled = idx === 0;
    el.querySelector('#gdNextBtn').textContent = idx === CHAPTERS.length - 1 ? '完成并关闭' : '下一章 →';
  }

  function openOnboardingGuide(chapterId) {
    if (chapterId && CHAPTERS.some((c) => c.id === chapterId)) st.chapter = chapterId;
    else st.chapter = 'overview';
    st.open = true;
    const el = ensureModal();
    el.classList.add('show');
    renderModal();
    fetchChecklistStatus();
  }

  function closeGuide() {
    st.open = false;
    try {
      const cb = modalEl && modalEl.querySelector('#gdDontAuto');
      if (cb && cb.checked) {
        localStorage.setItem('td_guide_completed', '1');
        localStorage.setItem('td_tour_done', '1');
      }
      localStorage.removeItem('td_onboarding_pending');
    } catch (e) {}
    if (modalEl) modalEl.classList.remove('show');
  }

  function injectSettingsImapPresetBar() {
    const sHost = document.getElementById('sHost');
    if (!sHost || document.getElementById('sImapPreset')) return;
    const form = sHost.closest('.form');
    if (!form) return;
    const bar = document.createElement('div');
    bar.className = 'v7-imap-preset-bar';
    bar.innerHTML =
      '<label class="field"><span>快速填入主流邮箱 IMAP/SMTP 参数</span>' +
        '<select class="select" id="sImapPreset">' +
          '<option value="">选择邮箱服务商（自动填服务器与端口）…</option>' +
          MAIL_PRESETS.map((p) => '<option value="' + escH(p.key) + '">' + escH(p.name) + ' · ' + escH(p.imapHost) + '</option>').join('') +
        '</select>' +
      '</label>' +
      '<button type="button" class="btn btn-sm" id="btnOpenImapGuide">IMAP 授权码教程</button>' +
      '<div class="v7-imap-preset-tip" id="sImapPresetTip">提示：先选邮箱服务商自动填充，再填完整邮箱账号与「客户端授权码」即可测试连接。</div>';
    form.prepend(bar);
    bar.querySelector('#sImapPreset').onchange = (e) => {
      if (e.target.value) applyMailPreset(e.target.value, false);
    };
    bar.querySelector('#btnOpenImapGuide').onclick = () => openOnboardingGuide('imap');
  }

  function initGuide() {
    injectSettingsImapPresetBar();
    if (typeof window.startTour === 'function' && !window.startSpotlightTour) {
      window.startSpotlightTour = window.startTour;
    }
    window.openOnboardingGuide = openOnboardingGuide;
    window.startTour = (ch) => openOnboardingGuide(ch || 'overview');
    const topTour = document.getElementById('topTour');
    if (topTour) topTour.onclick = () => openOnboardingGuide('overview');

    // 标准入口链路：登录后直达「今日工作台」，首次进入自动弹出交互式新手引导
    if (!/[?&]notour/.test(location.search)) {
      let isWelcome = /[?&]welcome=1/.test(location.search);
      let pending = false;
      let completed = false;
      try {
        pending = localStorage.getItem('td_onboarding_pending') === '1';
        completed = localStorage.getItem('td_guide_completed') === '1';
      } catch (e) {}
      if (isWelcome || pending || !completed) {
        if (isWelcome && window.history && window.history.replaceState) {
          try {
            const cleanUrl = location.pathname + location.hash;
            window.history.replaceState({}, '', cleanUrl);
          } catch (e) {}
        }
        setTimeout(() => {
          if (st.open || document.querySelector('.cover')) return;
          if (typeof go === 'function') go('today');
          openOnboardingGuide('overview');
        }, 550);
      }
    }
  }

  if (document.readyState === 'complete') setTimeout(initGuide, 0);
  else window.addEventListener('load', () => setTimeout(initGuide, 0));
})();
