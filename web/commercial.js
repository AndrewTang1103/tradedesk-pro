/* 外贸工作台 Pro · 商业白标定制、行业插件开关、硬件授权激活、本地安装与远程联网中心 */
(function () {
  'use strict';

  const st = {
    sub: 'brand', // 'brand' | 'license' | 'network' | 'install' | 'update'
    ov: null,
    conn: null,
    upd: null,
    updCheck: null,
  };

  const BRAND_COLORS = [
    ['#0071e3', '苹果蓝'],
    ['#0b5c6e', '深海青'],
    ['#1a7f4b', '商务绿'],
    ['#5b46e8', '科技紫'],
    ['#1d1d1f', '曜石黑'],
  ];

  function applyPublicBrand(b) {
    if (!b) return;
    window.tdBrand = b;
    if (b.app_name) {
      const bn = document.querySelector('.brand-name');
      if (bn) bn.textContent = b.app_name;
      document.title = b.app_name;
    }
    if (b.app_sub) {
      const bs = document.querySelector('.brand-sub');
      if (bs) bs.textContent = b.app_sub;
    }
    if (b.logo_url) {
      const bm = document.querySelector('.brand-mark img');
      if (bm) bm.src = b.logo_url;
    }
    if (b.brand_color) {
      document.documentElement.style.setProperty('--brand', b.brand_color);
    }
    const pl = b.plugins || {};
    const showBm = pl.building_materials_suite !== false;
    ['quotation', 'profiles', 'packing'].forEach((vid) => {
      const btn = document.querySelector('.nav-item[data-view="' + vid + '"]');
      if (btn) btn.hidden = !showBm;
    });
    const bmGroup = [...document.querySelectorAll('.nav .nav-group')].find((g) => (g.textContent || '').includes('报价与装箱'));
    if (bmGroup) bmGroup.hidden = !showBm;
    const showNews = pl.news_hub !== false;
    if ($('tdActNews')) $('tdActNews').hidden = !showNews;
    if ($('tdNewsTicker')) $('tdNewsTicker').hidden = !showNews;
  }

  async function bootBrand() {
    try {
      const r = await fetch('/api/brand/public');
      if (r.ok) applyPublicBrand(await r.json());
    } catch (e) {}
  }

  async function loadOverview(silent) {
    try {
      const [d, u] = await Promise.all([
        api('/api/commercial/overview'),
        api('/api/system/update/status').catch(() => null),
      ]);
      if (d && d.ok) {
        st.ov = d;
        if (u && u.ok) st.upd = u;
        applyPublicBrand(d.public_brand);
        render();
      }
    } catch (e) {
      if (!silent) showError(e);
    }
  }

  function renderBrandPane(ov) {
    const b = ov.brand || {};
    const pl = ov.plugins || {};
    const swatches = BRAND_COLORS.map(([hex, lbl]) =>
      '<button type="button" class="v7-swatch' + (b.brand_color === hex ? ' on' : '') + '" data-brand-col="' + hex + '" title="' + lbl + '">' +
        '<i style="background:' + hex + '"></i><span>' + lbl + '</span>' +
      '</button>'
    ).join('');

    return '<div class="grid-2">' +
      '<div class="panel"><div class="panel-head"><h2>企业白标与品牌抬头</h2><span class="hint">客户购买后可一键换成贵司名称、Logo 与报价单抬头</span></div>' +
        '<div class="form">' +
          '<div class="v7-logo-row">' +
            '<img id="comLogoPreview" src="' + esc((ov.public_brand || {}).logo_url || '/api/brand/logo') + '" alt="企业 Logo">' +
            '<div><b>企业 Logo</b><div class="hint">建议 240×240 PNG/SVG 透明底，将自动同步到登录页与侧栏</div>' +
              '<input type="file" id="comLogoFile" accept=".png,.jpg,.jpeg,.webp,.svg" style="margin-top:6px;font-size:12px">' +
            '</div>' +
          '</div>' +
          '<div class="form-row">' +
            '<label class="field"><span>软件展示名称</span><input class="input" id="comAppName" value="' + esc(b.app_name) + '"></label>' +
            '<label class="field"><span>副标题定位语</span><input class="input" id="comAppSub" value="' + esc(b.app_sub) + '"></label>' +
          '</div>' +
          '<label class="field"><span>企业中文全称（用于报价单 / 合同抬头）</span><input class="input" id="comCoCn" value="' + esc(b.company_cn) + '"></label>' +
          '<label class="field"><span>企业英文全称</span><input class="input" id="comCoEn" value="' + esc(b.company_en) + '"></label>' +
          '<label class="field"><span>公司英文地址</span><input class="input" id="comCoAddr" value="' + esc(b.company_addr) + '"></label>' +
          '<div class="form-row">' +
            '<label class="field"><span>公司电话与邮箱</span><input class="input" id="comCoContact" value="' + esc(b.company_contact) + '"></label>' +
            '<label class="field"><span>默认报价联系人</span><input class="input" id="comContactPerson" value="' + esc(b.contact_person) + '"></label>' +
          '</div>' +
          '<div class="field"><span>主题品牌主色</span><div class="v7-swatch-row">' + swatches + '</div></div>' +
          '<div class="form-actions"><button type="button" class="btn btn-primary" id="btnComSaveBrand">保存品牌与白标配置</button></div>' +
        '</div>' +
      '</div>' +

      '<div class="panel"><div class="panel-head"><h2>行业插件与多业务员规则</h2><span class="hint">同一套软件可卖给通用外贸或建材工程客户</span></div>' +
        '<div class="form">' +
          '<div class="ac-policy"><div><b>启用建筑板材垂直插件（自动报价 / 版型库 / 装箱核算）</b><div class="hint">卖给通用外贸客户时可关闭此项，工作台立即变为轻量通用外贸 CRM。</div></div><label class="switch"><input type="checkbox" id="plBmSuite"' + (pl.building_materials_suite ? ' checked' : '') + '><i></i></label></div>' +
          '<div class="ac-policy"><div><b>首页展示全球贸易实时资讯区</b><div class="hint">提供国内外主流财经、时政、销售与管理 RSS 站内精读。</div></div><label class="switch"><input type="checkbox" id="plNewsHub"' + (pl.news_hub ? ' checked' : '') + '><i></i></label></div>' +
          '<div class="ac-policy"><div><b>多业务员私海数据隔离（防撞单 / 防飞单）</b><div class="hint">开启后，普通「业务员」角色仅能查看和编辑自己名下客户及公海客户。</div></div><label class="switch"><input type="checkbox" id="plIsolation"' + (pl.data_isolation ? ' checked' : '') + '><i></i></label></div>' +
          '<div class="form-row">' +
            '<label class="field"><span>超过多少天未跟进预警回收 (天)</span><input type="number" min="1" max="365" class="input" id="plSeaDays" value="' + esc(pl.sea_inactive_days) + '"></label>' +
            '<label class="field"><span>单业务员私海容量上限 (家)</span><input type="number" min="5" max="5000" class="input" id="plSeaMax" value="' + esc(pl.sea_max_private) + '"></label>' +
          '</div>' +
          '<div class="form-actions"><button type="button" class="btn btn-primary" id="btnComSavePlugins">保存插件与隔离规则</button></div>' +
        '</div>' +
      '</div>' +
    '</div>';
  }

  function renderLicensePane(ov) {
    const lic = ov.license || {};
    const pct = Math.min(100, Math.round(((lic.active_users || 0) / Math.max(1, lic.max_seats || 5)) * 100));
    return '<div class="grid-2">' +
      '<div class="panel"><div class="panel-head"><h2>软件授权状态</h2><span class="tag ' + (lic.activated ? 'success' : 'warn') + '">' + esc(lic.activated ? '正版已激活' : '试用评估期') + '</span></div>' +
        '<div class="v7-lic-hero">' +
          '<div><small>当前版本</small><b>' + esc(lic.edition_label || '商业版') + '</b></div>' +
          '<div><small>授权单位</small><b>' + esc(lic.customer || '未激活试用单位') + '</b></div>' +
          '<div><small>有效期 / 剩余天数</small><b>' + esc(lic.expires_at) + (lic.activated && lic.days_left >= 9000 ? '' : '（剩 ' + lic.days_left + ' 天）') + '</b></div>' +
          '<div><small>本机硬件指纹（发给开发者签发授权码）</small>' +
            '<div class="v7-mc-row"><code id="comMcText">' + esc(ov.machine_code) + '</code><button type="button" class="btn btn-sm" id="btnCopyMc">复制机器码</button></div>' +
          '</div>' +
          '<div><div class="v7-nc-top"><span>账号坐席用量</span><b>' + (lic.active_users || 0) + ' / ' + (lic.max_seats || 5) + ' 人</b></div>' +
            '<div class="pk-meter' + (pct >= 90 ? ' warn' : '') + '"><i style="width:' + pct + '%"></i></div>' +
          '</div>' +
        '</div>' +
      '</div>' +

      '<div class="panel"><div class="panel-head"><h2>离线授权码激活</h2><span class="hint">全程离线密码学签名校验，无需连接授权服务器</span></div>' +
        '<div class="form">' +
          '<label class="field"><span>粘贴商业授权码（TDPRO- 开头）</span><textarea rows="4" class="input v7-code-area" id="comLicKey" placeholder="TDPRO-xxxx.yyyy"></textarea></label>' +
          (lic.key_preview ? '<div class="hint">当前已激活凭证：<code>' + esc(lic.key_preview) + '</code></div>' : '') +
          '<div class="form-actions"><button type="button" class="btn btn-primary" id="btnActivateLic">立即验证并激活授权</button></div>' +
          '<div class="tip">开发者签发授权码命令示例：<code>python tools/keygen.py --machine ' + esc(ov.machine_code) + ' --edition enterprise --seats 50 --days 365 --customer "客户公司名"</code></div>' +
        '</div>' +
      '</div>' +
    '</div>';
  }

  function renderNetworkPane(ov) {
    const net = ov.network || {};
    const connRows = st.conn ? (st.conn.rows || []).map((r) =>
      '<tr><td><b>' + esc(r.label) + '</b></td><td><span class="tag ' + (r.ok ? 'success' : 'danger') + '">' + (r.ok ? '畅通' : '异常') + '</span></td><td class="num">' + r.ms + ' ms</td><td class="hint">' + esc(r.detail) + '</td></tr>'
    ).join('') : '';

    return '<div class="grid-2">' +
      '<div class="panel"><div class="panel-head"><h2>局域网团队共享与远程访问</h2><span class="tag ' + (net.lan_enabled ? 'success' : 'neutral') + '">' + (net.lan_enabled ? '团队共享已开启' : '仅本机访问') + '</span></div>' +
        '<div class="form">' +
          '<div class="ac-policy"><div><b>允许同一公司局域网 / 团队成员通过浏览器访问</b><div class="hint">开启后监听 0.0.0.0，同事输入下方局域网地址并使用各自账号密码登录。</div></div><label class="switch"><input type="checkbox" id="netLanEn"' + (net.lan_enabled ? ' checked' : '') + '><i></i></label></div>' +
          '<div class="form-row">' +
            '<label class="field"><span>服务端口（默认 8765）</span><input type="number" min="1024" max="65535" class="input" id="netPort" value="' + esc(net.port) + '"></label>' +
            '<label class="field"><span>本机访问地址</span><input class="input" readonly value="' + esc(net.local_url) + '"></label>' +
          '</div>' +
          '<label class="field"><span>局域网协作网址（点右侧复制发给同事）</span>' +
            '<div class="v7-mc-row"><input class="input" readonly id="netLanUrl" value="' + esc(net.lan_url) + '"><button type="button" class="btn btn-sm" id="btnCopyLan">复制局域网网址</button></div>' +
          '</label>' +
          '<label class="field"><span>公网远程访问域名 / 穿透地址（可选）</span><input class="input" id="netRemoteUrl" value="' + esc(net.remote_url) + '" placeholder="例如 https://crm.yourcompany.com"></label>' +
          '<div class="form-actions"><button type="button" class="btn btn-primary" id="btnSaveNet">保存联网配置</button></div>' +
        '</div>' +
      '</div>' +

      '<div class="panel"><div class="panel-head"><h2>一键联网健康体检 & 远程穿透方案</h2><button type="button" class="btn btn-sm btn-primary" id="btnComConnCheck">立即联网检测</button></div>' +
        (st.conn ? (
          '<div class="table-wrap" style="margin-bottom:12px"><table class="table"><thead><tr><th>检查项</th><th>状态</th><th class="num">耗时</th><th>说明</th></tr></thead><tbody>' + connRows + '</tbody></table></div>'
        ) : '<div class="hint" style="margin-bottom:12px">点击右上角「立即联网检测」，可同步验证公网连通、国际资讯代理通道、企业邮箱 IMAP 与本机端口状态。</div>') +
        '<div class="sec-title">外网远程访问（出差 / 居家连回办公室电脑）命令速查</div>' +
        '<div class="v7-tunnel-cards">' +
          '<div class="v7-tunnel-card"><b>方案 A：Cloudflare Tunnel（免费 HTTPS，无需公网 IP）</b><pre>' + esc((net.snippets || {}).cloudflare || '') + '</pre></div>' +
          '<div class="v7-tunnel-card"><b>方案 B：FRP 内网穿透配置（frpc.toml）</b><pre>' + esc((net.snippets || {}).frp || '') + '</pre></div>' +
        '</div>' +
      '</div>' +
    '</div>';
  }

  function renderInstallPane(ov) {
    const net = ov.network || {};
    return '<div class="grid-2">' +
      '<div class="panel"><div class="panel-head"><h2>本机安装与桌面整合</h2><span class="tag success">本地私有数据</span></div>' +
        '<div class="form">' +
          '<div class="v7-lic-hero">' +
            '<div><small>程序安装目录</small><code>' + esc(net.base_dir) + '</code></div>' +
            '<div><small>客户与附件数据目录（已用数据库 ' + net.db_size_mb + ' MB）</small><code>' + esc(net.data_dir) + '</code></div>' +
          '</div>' +
          '<div class="ac-policy"><div><b>开机静默后台运行工作台（Windows / macOS）</b><div class="hint">开启后电脑开机即自动后台常驻托盘，持续同步邮箱并弹窗提醒新邮件与待办。</div></div><label class="switch"><input type="checkbox" id="insAutoStart"' + (net.autostart_enabled ? ' checked' : '') + '><i></i></label></div>' +
          '<div class="form-actions">' +
            '<button type="button" class="btn btn-primary" id="btnMkShortcut">' + (net.desktop_shortcut_exists ? '重新生成桌面图标' : '一键创建桌面快捷方式') + '</button>' +
            '<button type="button" class="btn" id="btnRestartHint" data-goto="settings">前往数据备份与恢复 →</button>' +
          '</div>' +
        '</div>' +
      '</div>' +

      '<div class="panel"><div class="panel-head"><h2>标准商业安装包制作（交付给买方）</h2></div>' +
        '<div class="v7-bi-col" style="background:var(--panel-2)">' +
          '<p style="margin-top:0">项目根目录已为您备好企业级商业安装打包脚本：</p>' +
          '<ol style="margin:0;padding-left:18px;line-height:1.8">' +
            '<li>双击 <b>打包安装包.bat</b> 自动打包独立单文件 <code>外贸工作台.exe</code> 并校验运行库；</li>' +
            '<li>若本机装有 Inno Setup 6，将自动生成标准下一步向导安装包 <code>dist/外贸工作台_Pro_Setup.exe</code>（脚本位于 <code>deploy/installer/TradeDeskCRM.iss</code>）；</li>' +
            '<li>未安装 Inno Setup 时，也会同步输出「绿色可安装文件夹 + 安装到桌面.bat」，发给客户双击即可完成安装、建桌面图标并开启强制登录保护。</li>' +
          '</ol>' +
        '</div>' +
      '</div>' +
    '</div>';
  }

  function renderUpdatePane() {
    const u = st.upd || {};
    const chk = st.updCheck;
    const notes = (u.notes || []).map((n) => '<li>' + esc(n) + '</li>').join('');
    const histRows = (u.history || []).map((h) =>
      '<tr>' +
        '<td>' + esc(h.timestamp || '') + '</td>' +
        '<td><code>v' + esc(h.from_version || '') + ' → v' + esc(h.to_version || '') + '</code></td>' +
        '<td>' + esc(h.source || '') + '</td>' +
        '<td class="num">' + (+h.files_updated || 0) + '</td>' +
        '<td class="hint">' + esc(h.filename || '') + '</td>' +
      '</tr>'
    ).join('');
    const migRows = (u.migrations || []).map((m) =>
      '<tr><td><code>v' + esc(m.version) + '</code></td><td>' + esc(m.applied_at) + '</td><td class="hint">' + esc(m.note || '') + '</td></tr>'
    ).join('');

    let checkBox = '';
    if (chk) {
      const tone = chk.ok ? (chk.has_update ? 'warn' : 'success') : 'danger';
      checkBox =
        '<div class="v7-upd-result">' +
          '<div class="v7-upd-rhead"><span class="tag ' + tone + '">' + esc(chk.message || (chk.ok ? '检查完成' : '检查失败')) + '</span>' +
          (chk.checked_at ? '<span class="hint">检测时间：' + esc(chk.checked_at) + '</span>' : '') + '</div>' +
          (chk.has_update && (chk.notes || []).length
            ? '<ul class="v7-upd-notes">' + chk.notes.map((n) => '<li>' + esc(n) + '</li>').join('') + '</ul>'
            : '') +
          (chk.has_update ? '<div class="form-actions"><button type="button" class="btn btn-primary btn-sm" id="btnUpdApplyRemote">一键下载并应用更新 v' + esc(chk.remote_version) + '</button></div>' : '') +
        '</div>';
    }

    return '<div class="grid-2">' +
      '<div class="panel"><div class="panel-head"><h2>当前系统版本</h2><span class="tag success">v' + esc(u.version || '7.1.0') + ' · ' + esc(u.channel || 'stable') + '</span></div>' +
        '<div class="v7-lic-hero">' +
          '<div><small>运行版本 / 构建日期</small><b>v' + esc(u.version || '7.1.0') + (u.build_date ? '（' + esc(u.build_date) + '）' : '') + '</b></div>' +
          '<div><small>运行形态 / 兼容最低库版本</small><b>' + (u.is_frozen ? '独立可执行发行版' : '源码 / macOS App 版') + ' · DB ≥ v' + esc(u.min_compatible_db || '7.0.0') + '</b></div>' +
          '<div><small>程序目录</small><code>' + esc(u.base_dir || '') + '</code></div>' +
          '<div><small>客户数据目录（更新时严格保护不覆盖）</small><code>' + esc(u.data_dir || '') + '</code></div>' +
        '</div>' +
        (notes ? '<div class="v7-upd-notes-wrap"><div class="sec-title">本版本更新说明</div><ul class="v7-upd-notes">' + notes + '</ul></div>' : '') +
      '</div>' +

      '<div class="panel"><div class="panel-head"><h2>在线检查更新与离线补丁升级</h2><span class="hint">升级前自动备份数据库，零数据丢失</span></div>' +
        '<div class="form">' +
          '<label class="field"><span>远程更新清单地址（release-manifest.json）</span>' +
            '<input class="input" id="updManifestUrl" value="' + esc(u.manifest_url || '') + '" placeholder="https://github.com/AndrewTang1103/tradedesk-pro-releases/releases/latest/download/release-manifest.json">' +
          '</label>' +
          '<label class="v7-check-row"><input type="checkbox" id="updAutoCheck"' + (u.auto_check !== false ? ' checked' : '') + '><span>启动软件时自动静默检查新版本</span></label>' +
          '<div class="form-actions">' +
            '<button type="button" class="btn btn-sm" id="btnUpdSaveCfg">保存更新源</button>' +
            '<button type="button" class="btn btn-sm" id="btnUpdResetUrl">恢复官方更新源</button>' +
            '<button type="button" class="btn btn-primary btn-sm" id="btnUpdCheckNow">立即检查更新</button>' +
          '</div>' +
          checkBox +
          '<div class="v7-upd-divider"></div>' +
          '<label class="field"><span>离线更新包安装（支持 UpdatePatch.zip 补丁或完整发行包 .zip）</span>' +
            '<input type="file" class="input" id="updZipFile" accept=".zip">' +
          '</label>' +
          '<div class="hint">系统将自动校验 Zip 安全性、拦截路径穿越、将数据库备份至 <code>data/backups/pre_update_*.db</code>，并跳过 <code>data/</code> 与 <code>config.json</code>。</div>' +
          '<div class="form-actions"><button type="button" class="btn btn-primary" id="btnUpdUpload">上传并安装离线更新包</button></div>' +
        '</div>' +
      '</div>' +
    '</div>' +
    '<div class="grid-2" style="margin-top:14px">' +
      '<div class="panel"><div class="panel-head"><h2>升级历史记录</h2><span class="hint">最近 ' + (u.history || []).length + ' 次</span></div>' +
        ((u.history || []).length
          ? '<div class="table-wrap"><table class="table"><thead><tr><th>时间</th><th>版本变更</th><th>来源</th><th class="num">文件数</th><th>文件名</th></tr></thead><tbody>' + histRows + '</tbody></table></div>'
          : '<div class="hint">暂无更新记录，后续通过在线或离线包升级后会在此保留审计记录。</div>') +
      '</div>' +
      '<div class="panel"><div class="panel-head"><h2>数据库结构迁移台账（schema_migrations）</h2><span class="hint">SQLite 自动无损升级</span></div>' +
        ((u.migrations || []).length
          ? '<div class="table-wrap"><table class="table"><thead><tr><th>版本</th><th>应用时间</th><th>说明</th></tr></thead><tbody>' + migRows + '</tbody></table></div>'
          : '<div class="hint">启动时将自动记录当前数据库架构版本。</div>') +
      '</div>' +
    '</div>';
  }

  function render() {
    const host = $('comBox');
    if (!host || !st.ov) return;
    const ov = st.ov;
    const subBar =
      '<div class="v7-subnav">' +
        '<div class="v7-pill-tabs" id="comSubBar">' +
          '<span class="v7-pill-glider" aria-hidden="true"></span>' +
          '<button type="button" class="v7-pill-btn' + (st.sub === 'brand' ? ' on' : '') + '" data-com-sub="brand">品牌白标与插件</button>' +
          '<button type="button" class="v7-pill-btn' + (st.sub === 'license' ? ' on' : '') + '" data-com-sub="license">软件授权激活</button>' +
          '<button type="button" class="v7-pill-btn' + (st.sub === 'network' ? ' on' : '') + '" data-com-sub="network">局域网与远程联网</button>' +
          '<button type="button" class="v7-pill-btn' + (st.sub === 'install' ? ' on' : '') + '" data-com-sub="install">本地安装与部署</button>' +
          '<button type="button" class="v7-pill-btn' + (st.sub === 'update' ? ' on' : '') + '" data-com-sub="update">版本与在线更新</button>' +
        '</div>' +
        '<button type="button" class="btn btn-sm" id="btnComGuide">部署与授权教程</button>' +
      '</div>';

    let body = '';
    if (st.sub === 'brand') body = renderBrandPane(ov);
    else if (st.sub === 'license') body = renderLicensePane(ov);
    else if (st.sub === 'network') body = renderNetworkPane(ov);
    else if (st.sub === 'update') body = renderUpdatePane();
    else body = renderInstallPane(ov);

    host.innerHTML = subBar + body;
    wireEvents(host);
    if (window.TDFramework) {
      requestAnimationFrame(() => {
        if (TDFramework.syncPillGlider) TDFramework.syncPillGlider($('comSubBar'));
      });
    }
  }

  function copyStr(txt, okMsg) {
    if (!txt) return;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(txt).then(() => toast(okMsg || '已复制')).catch(() => toast('复制失败', true));
    }
  }

  function wireEvents(host) {
    host.onclick = async (e) => {
      const sb = e.target.closest('[data-com-sub]');
      if (sb) { st.sub = sb.dataset.comSub; render(); return; }
      if (e.target.id === 'btnComGuide') {
        if (window.openOnboardingGuide) window.openOnboardingGuide('commercial');
        return;
      }
      const sw = e.target.closest('[data-brand-col]');
      if (sw && st.ov) {
        st.ov.brand.brand_color = sw.dataset.brandCol;
        host.querySelectorAll('[data-brand-col]').forEach((b) => b.classList.toggle('on', b === sw));
        return;
      }
      if (e.target.id === 'btnComSaveBrand') {
        const r = await api('/api/commercial/brand', {
          app_name: ($('comAppName') || {}).value || '',
          app_sub: ($('comAppSub') || {}).value || '',
          company_cn: ($('comCoCn') || {}).value || '',
          company_en: ($('comCoEn') || {}).value || '',
          company_addr: ($('comCoAddr') || {}).value || '',
          company_contact: ($('comCoContact') || {}).value || '',
          contact_person: ($('comContactPerson') || {}).value || '',
          brand_color: (st.ov && st.ov.brand && st.ov.brand.brand_color) || '#0071e3',
        });
        toast(r.message, !r.ok);
        if (r.ok && r.brand) applyPublicBrand(r.brand);
        await loadOverview(true);
        return;
      }
      if (e.target.id === 'btnComSavePlugins') {
        const r = await api('/api/commercial/plugins', {
          building_materials_suite: !!($('plBmSuite') && $('plBmSuite').checked),
          news_hub: !!($('plNewsHub') && $('plNewsHub').checked),
          data_isolation: !!($('plIsolation') && $('plIsolation').checked),
          sea_inactive_days: +($('plSeaDays') || {}).value || 30,
          sea_max_private: +($('plSeaMax') || {}).value || 200,
        });
        toast(r.message, !r.ok);
        await loadOverview(true);
        return;
      }
      if (e.target.id === 'btnCopyMc') return copyStr(($('comMcText') || {}).textContent, '机器码已复制');
      if (e.target.id === 'btnCopyLan') return copyStr(($('netLanUrl') || {}).value, '局域网地址已复制');
      if (e.target.id === 'btnActivateLic') {
        const r = await api('/api/commercial/license/activate', { key: ($('comLicKey') || {}).value || '' });
        toast(r.message, !r.ok);
        if (r.ok) await loadOverview(true);
        return;
      }
      if (e.target.id === 'btnSaveNet') {
        const r = await api('/api/commercial/network', {
          lan_enabled: !!($('netLanEn') && $('netLanEn').checked),
          port: +($('netPort') || {}).value || 8765,
          remote_url: ($('netRemoteUrl') || {}).value || '',
        });
        toast(r.message, !r.ok);
        await loadOverview(true);
        return;
      }
      if (e.target.id === 'btnComConnCheck') {
        e.target.disabled = true;
        e.target.textContent = '探测中…';
        try {
          st.conn = await api('/api/commercial/connectivity', {});
          render();
        } finally {
          e.target.disabled = false;
        }
        return;
      }
      if (e.target.id === 'btnMkShortcut') {
        const r = await api('/api/commercial/desktop', { action: 'shortcut' });
        toast(r.message, !r.ok);
        await loadOverview(true);
        return;
      }
      if (e.target.id === 'btnUpdSaveCfg') {
        const url = (($('updManifestUrl') || {}).value || '').trim();
        const autoChk = !!(($('updAutoCheck') || {}).checked);
        const r = await api('/api/system/update/config', { manifest_url: url, auto_check: autoChk });
        toast(r.message, !r.ok);
        await loadOverview(true);
        return;
      }
      if (e.target.id === 'btnUpdResetUrl') {
        const defUrl = (st.upd && st.upd.default_manifest_url) || 'https://github.com/AndrewTang1103/tradedesk-pro-releases/releases/latest/download/release-manifest.json';
        const inp = $('updManifestUrl');
        if (inp) inp.value = defUrl;
        const r = await api('/api/system/update/config', { manifest_url: defUrl, auto_check: true });
        toast(r.ok ? '已恢复官方公开更新源' : r.message, !r.ok);
        await loadOverview(true);
        return;
      }
      if (e.target.id === 'btnUpdCheckNow') {
        const url = (($('updManifestUrl') || {}).value || '').trim();
        e.target.disabled = true;
        e.target.textContent = '检查中…';
        try {
          st.updCheck = await api('/api/system/update/check', { manifest_url: url || null });
          toast(st.updCheck.message || '检查完成', !st.updCheck.ok);
          await loadOverview(true);
        } finally {
          e.target.disabled = false;
        }
        return;
      }
      if (e.target.id === 'btnUpdApplyRemote') {
        const url = (($('updManifestUrl') || {}).value || '').trim();
        e.target.disabled = true;
        e.target.textContent = '正在下载并安装…';
        try {
          const r = await api('/api/system/update/apply_remote', { manifest_url: url || null });
          const tip = (r && r.ok && r.auto_restarting) ? '新版已就绪，软件将在 2 秒后自动重启完成替换，请稍候…' : r.message;
          toast(tip, !r.ok);
          st.updCheck = r;
          await loadOverview(true);
        } finally {
          e.target.disabled = false;
        }
        return;
      }
      if (e.target.id === 'btnUpdUpload') {
        const fInput = $('updZipFile');
        const file = fInput && fInput.files && fInput.files[0];
        if (!file) { toast('请先选择一个 .zip 更新包', true); return; }
        e.target.disabled = true;
        e.target.textContent = '正在校验并安装…';
        const reader = new FileReader();
        reader.onload = async () => {
          try {
            const r = await api('/api/system/update/upload', { filename: file.name, data_base64: reader.result });
            const tip = (r && r.ok && r.auto_restarting) ? '新版已就绪，软件将在 2 秒后自动重启完成替换，请稍候…' : r.message;
            toast(tip, !r.ok);
            await loadOverview(true);
          } catch (err) {
            showError(err);
          } finally {
            e.target.disabled = false;
            e.target.textContent = '上传并安装离线更新包';
          }
        };
        reader.readAsDataURL(file);
      }
    };

    host.onchange = async (e) => {
      if (e.target.id === 'comLogoFile' && e.target.files && e.target.files[0]) {
        const f = e.target.files[0];
        const reader = new FileReader();
        reader.onload = async () => {
          const r = await api('/api/commercial/logo', { filename: f.name, data_base64: reader.result });
          toast(r.message, !r.ok);
          if (r.ok) await loadOverview(true);
        };
        reader.readAsDataURL(f);
        return;
      }
      if (e.target.id === 'insAutoStart') {
        const r = await api('/api/commercial/desktop', { action: e.target.checked ? 'autostart_on' : 'autostart_off' });
        toast(r.message, !r.ok);
        return;
      }
      if (e.target.id === 'updAutoCheck') {
        const r = await api('/api/system/update/config', { auto_check: !!e.target.checked });
        toast(r.message, !r.ok);
        if (st.upd) st.upd.auto_check = !!e.target.checked;
      }
    };
  }

  window.TDSetCommercialTab = (sub) => {
    st.sub = sub || 'brand';
    loadOverview();
  };

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bootBrand);
  else bootBrand();

  if (window.TDFramework) {
    window.TDFramework.registerModule({
      id: 'commercial',
      title: '商业部署与授权',
      crumb: '企业白标与行业插件 · 硬件授权码 · 局域网与远程联网 · 本地桌面安装',
      subTabs: [
        { id: 'brand', label: '品牌白标与插件', desc: '企业名称、Logo、主色与行业插件' },
        { id: 'license', label: '软件授权激活', desc: '机器码指纹与离线正版授权' },
        { id: 'network', label: '局域网与远程联网', desc: '团队共享、内网穿透与联网体检' },
        { id: 'install', label: '本地安装与部署', desc: '桌面快捷方式、自启与商业打包' },
        { id: 'update', label: '版本与在线更新', desc: '在线清单检测、离线补丁与升级历史' },
      ],
      setSubTab: async (sub) => { st.sub = sub; await loadOverview(); },
      load: async (sub) => {
        if (sub) st.sub = sub;
        await loadOverview();
      },
    });
  }
})();
