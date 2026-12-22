/* 外贸工作台 Pro · 全局 Linear/Twenty 侧栏与顶栏精简 + Ctrl+K 命令面板 + 询盘/设置视图现代化 */
(function () {
  'use strict';

  const store = {
    get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch (e) {} },
  };

  /* ================= 1. 29 项侧栏线性 SVG 图标库 ================= */
  const ICON_PATHS = {
    today: '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3"/>',
    todos: '<polyline points="9 11 12 14 20 6"/><path d="M20 12v6a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h9"/>',
    calendar: '<rect x="3" y="4" width="18" height="17" rx="2"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/>',
    notes: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>',
    skills: '<path d="M12 3l1.9 5.3L19 10l-5.1 1.7L12 17l-1.9-5.3L5 10l5.1-1.7z"/>',
    quotation: '<rect x="4" y="3" width="16" height="18" rx="2"/><line x1="8" y1="7" x2="16" y2="7"/><line x1="8" y1="12" x2="16" y2="12"/><line x1="8" y1="16" x2="13" y2="16"/>',
    approvals: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><polyline points="9 12 11 14 15 10"/>',
    profiles: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
    packing: '<path d="M21 8l-9-5-9 5v8l9 5 9-5z"/><polyline points="3.3 8.2 12 13 20.7 8.2"/><line x1="12" y1="22" x2="12" y2="13"/>',
    inquiries: '<rect x="3" y="5" width="18" height="14" rx="2"/><polyline points="3 7 12 13 21 7"/>',
    maildigest: '<line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/><line x1="8" y1="18" x2="21" y2="18"/><circle cx="4" cy="6" r="1"/><circle cx="4" cy="12" r="1"/><circle cx="4" cy="18" r="1"/>',
    customers: '<circle cx="9" cy="8" r="3.5"/><path d="M3 20c0-3.3 2.7-5 6-5s6 1.7 6 5"/><path d="M17 11a2.5 2.5 0 1 0 0-5"/><path d="M18 15c2 .5 3.5 2 3.5 5"/>',
    sea: '<path d="M2 15c2 0 3-1.5 5-1.5s3 1.5 5 1.5 3-1.5 5-1.5 3 1.5 5 1.5"/><path d="M2 19c2 0 3-1.5 5-1.5s3 1.5 5 1.5 3-1.5 5-1.5 3 1.5 5 1.5"/><path d="M7 11l5-7 5 7"/>',
    visits: '<path d="M21 10c0 7-9 12-9 12S3 17 3 10a9 9 0 1 1 18 0z"/><circle cx="12" cy="10" r="3"/>',
    samples: '<rect x="2" y="7" width="14" height="10" rx="2"/><path d="M16 10h4l2 3v4h-6z"/><circle cx="6.5" cy="18.5" r="1.5"/><circle cx="18.5" cy="18.5" r="1.5"/>',
    pipeline: '<rect x="3" y="4" width="5" height="14" rx="1.5"/><rect x="10" y="4" width="5" height="10" rx="1.5"/><rect x="17" y="4" width="4" height="16" rx="1.5"/>',
    dedupe: '<circle cx="9" cy="9" r="5"/><circle cx="15" cy="15" r="5"/>',
    dashboard: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><path d="M12 3a14 14 0 0 1 0 18"/><path d="M12 3a14 14 0 0 0 0 18"/>',
    payments: '<rect x="2" y="5" width="20" height="14" rx="2"/><line x1="2" y1="10" x2="22" y2="10"/><line x1="6" y1="15" x2="10" y2="15"/>',
    bi: '<line x1="18" y1="20" x2="18" y2="10"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="6" y1="20" x2="6" y2="14"/>',
    records: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="16" y2="17"/>',
    documents: '<path d="M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    knowledge: '<circle cx="6" cy="12" r="2.5"/><circle cx="18" cy="6" r="2.5"/><circle cx="18" cy="18" r="2.5"/><line x1="8.3" y1="11" x2="15.7" y2="7"/><line x1="8.3" y1="13" x2="15.7" y2="17"/>',
    links: '<path d="M10 13a5 5 0 0 0 7.5.5l2.5-2.5a5 5 0 0 0-7.1-7.1L11.5 5.3"/><path d="M14 11a5 5 0 0 0-7.5-.5L4 13a5 5 0 0 0 7.1 7.1l1.4-1.4"/>',
    custom: '<line x1="4" y1="6" x2="20" y2="6"/><line x1="4" y1="12" x2="20" y2="12"/><line x1="4" y1="18" x2="14" y2="18"/>',
    accounts: '<circle cx="12" cy="8" r="4"/><path d="M4 20c0-4 3.6-6 8-6s8 2 8 6"/>',
    commercial: '<polygon points="12 2 19 6 19 14 12 18 5 14 5 6"/>',
    settings: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.6 1.6 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.6 1.6 0 0 0-1.8-.3 1.6 1.6 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.2a1.6 1.6 0 0 0-1-1.5 1.6 1.6 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.6 1.6 0 0 0 .3-1.8 1.6 1.6 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.2a1.6 1.6 0 0 0 1.5-1 1.6 1.6 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.6 1.6 0 0 0 1.8.3h.1a1.6 1.6 0 0 0 .9-1.4V3a2 2 0 1 1 4 0v.2a1.6 1.6 0 0 0 1 1.5 1.6 1.6 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.6 1.6 0 0 0-.3 1.8v.1a1.6 1.6 0 0 0 1.4.9H21a2 2 0 1 1 0 4h-.2a1.6 1.6 0 0 0-1.4 1z"/>',
    logs: '<polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/>',
  };

  function svgIcon(name) {
    const p = ICON_PATHS[name] || '<circle cx="12" cy="12" r="5"/>';
    return '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + p + '</svg>';
  }

  function injectSidebarIconsAndCollapse() {
    const nav = document.getElementById('nav');
    if (!nav || nav.dataset.v7ShellReady) return;
    nav.dataset.v7ShellReady = '1';

    nav.querySelectorAll('.nav-item').forEach((btn) => {
      const v = btn.dataset.view || '';
      const txt = btn.textContent.replace(/\s+/g, ' ').trim();
      if (!btn.title) btn.title = txt;
      let ni = btn.querySelector('.ni');
      if (!ni) {
        ni = document.createElement('span');
        ni.className = 'ni';
        btn.prepend(ni);
      }
      ni.innerHTML = svgIcon(v);
    });

    // 把 .nav-group 及其后续成员折成可折叠组；默认折叠「资料」「系统」
    const LOW_FREQ = new Set(['资料', '系统']);
    const kids = Array.from(nav.children);
    let curGrp = null;
    kids.forEach((el) => {
      if (el.classList.contains('nav-group')) {
        const name = el.textContent.trim();
        const pref = store.get('td_nav_grp_' + name);
        const collapsed = pref ? pref === '1' : LOW_FREQ.has(name);
        const wrap = document.createElement('div');
        wrap.className = 'v7-nav-grp' + (collapsed ? ' is-collapsed' : '');
        wrap.dataset.grpName = name;

        const hdr = document.createElement('button');
        hdr.type = 'button';
        hdr.className = 'v7-nav-grp-btn';
        hdr.setAttribute('aria-expanded', String(!collapsed));
        hdr.innerHTML = '<span>' + esc(name) + '</span><i class="v7-nav-chev" aria-hidden="true">›</i>';
        hdr.onclick = () => {
          const next = !wrap.classList.contains('is-collapsed');
          wrap.classList.toggle('is-collapsed', next);
          hdr.setAttribute('aria-expanded', String(!next));
          store.set('td_nav_grp_' + name, next ? '1' : '0');
        };

        const body = document.createElement('div');
        body.className = 'v7-nav-grp-body';
        wrap.append(hdr, body);
        nav.insertBefore(wrap, el);
        el.remove();
        curGrp = { wrap, hdr, body };
      } else if (curGrp) {
        curGrp.body.appendChild(el);
        if (el.querySelector && el.querySelector('.nav-item.active') || el.classList.contains('active')) {
          curGrp.wrap.classList.remove('is-collapsed');
          curGrp.hdr.setAttribute('aria-expanded', 'true');
        }
      }
    });

    // 侧栏顶部一键收起为图标条
    const brand = document.querySelector('.sidebar .brand');
    if (brand && !document.getElementById('btnSideCollapse')) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.id = 'btnSideCollapse';
      btn.className = 'v7-side-toggle';
      btn.title = '收起 / 展开侧边栏';
      btn.setAttribute('aria-label', '收起或展开侧边栏');
      btn.innerHTML = '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2"/><line x1="9" y1="4" x2="9" y2="20"/></svg>';
      brand.appendChild(btn);
      const applyMini = (mini) => {
        document.body.classList.toggle('v7-side-mini', !!mini);
        btn.setAttribute('aria-pressed', String(!!mini));
      };
      applyMini(store.get('td_side_mini') === '1');
      btn.onclick = (e) => {
        e.stopPropagation();
        const next = !document.body.classList.contains('v7-side-mini');
        store.set('td_side_mini', next ? '1' : '0');
        applyMini(next);
      };
    }

    // 切到某个视图时，如所属分组正处于折叠状态则自动展开
    const _go = window.go;
    if (typeof _go === 'function') {
      window.go = go = function (v) {
        const r = _go(v);
        const activeBtn = nav.querySelector('.nav-item[data-view="' + v + '"]');
        const grp = activeBtn ? activeBtn.closest('.v7-nav-grp') : null;
        if (grp && grp.classList.contains('is-collapsed')) {
          grp.classList.remove('is-collapsed');
          const hb = grp.querySelector('.v7-nav-grp-btn');
          if (hb) hb.setAttribute('aria-expanded', 'true');
        }
        return r;
      };
    }
  }

  /* ================= 2. 顶栏减负（命令触发胶囊 + 更多工具浮层） ================= */
  function declutterTopbar() {
    const actions = document.querySelector('.top-actions');
    if (!actions || actions.dataset.v7Decluttered) return;
    actions.dataset.v7Decluttered = '1';

    // 1) 把原窄搜索框替换为居中命令面板触发胶囊（保留原 DOM 防兼容性问题）
    const oldGs = document.querySelector('.global-search');
    if (oldGs && !document.getElementById('btnCmdTrigger')) {
      oldGs.hidden = true;
      const trig = document.createElement('button');
      trig.type = 'button';
      trig.id = 'btnCmdTrigger';
      trig.className = 'v7-cmd-trigger';
      trig.title = '全局搜索与快捷命令 (Ctrl + K)';
      trig.setAttribute('aria-label', '打开全局命令面板 (Ctrl + K)');
      trig.innerHTML =
        '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>' +
        '<span>搜索或执行命令…</span><kbd class="v7-kbd">Ctrl K</kbd>';
      oldGs.after(trig);
    }

    // 2) 把次要工具（缩放全屏 .win-ctl、刷新、同步、引导）收纳进「⋯ 更多工具」菜单
    const utilWrap = document.createElement('div');
    utilWrap.className = 'v7-util-menu';
    utilWrap.id = 'topUtilityMenu';

    const utilBtn = document.createElement('button');
    utilBtn.type = 'button';
    utilBtn.className = 'btn btn-icon';
    utilBtn.id = 'btnTopUtil';
    utilBtn.title = '界面缩放、同步与引导';
    utilBtn.setAttribute('aria-label', '更多工具与界面选项');
    utilBtn.setAttribute('aria-expanded', 'false');
    utilBtn.innerHTML = '<svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor" aria-hidden="true"><circle cx="5" cy="12" r="1.8"/><circle cx="12" cy="12" r="1.8"/><circle cx="19" cy="12" r="1.8"/></svg>';

    const drop = document.createElement('div');
    drop.className = 'v7-util-drop';
    drop.setAttribute('role', 'menu');

    const winCtl = actions.querySelector('.win-ctl');
    const topRefresh = document.getElementById('topRefresh');
    const topSync = document.getElementById('topSync');
    const topTour = document.getElementById('topTour');

    if (winCtl) {
      const zRow = document.createElement('div');
      zRow.className = 'v7-util-row';
      zRow.innerHTML = '<span class="v7-util-lbl">界面缩放与全屏</span>';
      zRow.appendChild(winCtl);
      drop.appendChild(zRow);
    }
    const actList = document.createElement('div');
    actList.className = 'v7-util-acts';
    [
      [topRefresh, '刷新当前页面'],
      [topSync, '立即同步邮箱'],
    ].forEach(([el, label]) => {
      if (!el) return;
      el.classList.remove('btn-icon');
      el.classList.add('v7-qm-item');
      el.textContent = label;
      el.addEventListener('click', () => utilWrap.classList.remove('open'));
      actList.appendChild(el);
    });
    if (actList.childElementCount) drop.appendChild(actList);

    utilWrap.append(utilBtn, drop);
    const upBtn = document.getElementById('topUpload');
    if (topTour) {
      topTour.classList.remove('btn-icon');
      topTour.classList.add('btn-sm', 'v7-guide-pill');
      topTour.textContent = '? 新手引导';
      topTour.title = '打开新手引导与配置手册（邮箱 IMAP / 商业部署 / 授权激活）';
      if (upBtn) actions.insertBefore(topTour, upBtn);
      else actions.appendChild(topTour);
    }
    if (upBtn) actions.insertBefore(utilWrap, upBtn);
    else actions.appendChild(utilWrap);

    let ut = null;
    const openU = () => { clearTimeout(ut); utilWrap.classList.add('open'); utilBtn.setAttribute('aria-expanded', 'true'); };
    const closeU = () => { clearTimeout(ut); ut = setTimeout(() => { utilWrap.classList.remove('open'); utilBtn.setAttribute('aria-expanded', 'false'); }, 160); };
    utilWrap.addEventListener('mouseenter', openU);
    utilWrap.addEventListener('mouseleave', closeU);
    utilBtn.onclick = (e) => {
      e.stopPropagation();
      const on = utilWrap.classList.toggle('open');
      utilBtn.setAttribute('aria-expanded', String(on));
    };
    document.addEventListener('click', (e) => {
      if (!utilWrap.contains(e.target)) {
        utilWrap.classList.remove('open');
        utilBtn.setAttribute('aria-expanded', 'false');
      }
    });
  }

  /* ================= 3. 居中 Ctrl + K 命令面板 ================= */
  function initCommandPalette() {
    if (document.getElementById('v7CmdPalette')) return;

    const mask = document.createElement('div');
    mask.className = 'v7-cmd-mask';
    mask.id = 'v7CmdPalette';
    mask.innerHTML =
      '<div class="v7-cmd-box" role="dialog" aria-modal="true" aria-label="全局命令与搜索">' +
        '<div class="v7-cmd-top">' +
          '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>' +
          '<input type="search" id="v7CmdInp" class="v7-cmd-inp" placeholder="输入命令、页面名称，或搜索客户 / 商机 / 询盘 / 待办…" autocomplete="off">' +
          '<kbd class="v7-kbd">Esc</kbd>' +
        '</div>' +
        '<div class="v7-cmd-list" id="v7CmdList"></div>' +
        '<div class="v7-cmd-foot"><span>↑ ↓ 选择</span><span>Enter 执行 / 直达</span><span>Esc 关闭</span></div>' +
      '</div>';
    document.body.appendChild(mask);

    const inp = mask.querySelector('#v7CmdInp');
    const listBox = mask.querySelector('#v7CmdList');
    let timer = null;
    let activeIdx = 0;
    let prevFocus = null;
    let actionMap = [];

    const QUICK_CMDS = [
      { grp: '快捷操作', title: '+ 新建商机项目', sub: '在商机管道中创建一笔新商机', kw: 'deal xinjian shangji', run: () => window.tdOpenDealDrawer ? window.tdOpenDealDrawer() : go('pipeline') },
      { grp: '快捷操作', title: '+ 登记客户拜访', sub: '记录现场拜访、验厂或展会面谈', kw: 'visit baifang', run: () => window.tdOpenVisitDrawer ? window.tdOpenVisitDrawer() : go('visits') },
      { grp: '快捷操作', title: '+ 新建自动报价', sub: '板材算价并导出报价单', kw: 'quote baojia', run: () => window.TDFramework ? TDFramework.openSubView('quotation', 'builder') : go('quotation') },
      { grp: '快捷操作', title: '打开月历视图', sub: '查看全月待办、拜访、回款与船期', kw: 'month calendar yueli rili', run: () => window.TDFramework ? TDFramework.openSubView('calendar', 'month') : go('calendar') },
      { grp: '快捷操作', title: '切换浅色 / 深色主题', sub: '快捷键 Alt + D', kw: 'theme dark light shense qianse', run: () => document.getElementById('topTheme') && document.getElementById('topTheme').click() },
      { grp: '快捷操作', title: '立即同步邮箱', sub: '抓取最新 IMAP / 本地客户邮件', kw: 'sync email tongbu', run: () => document.getElementById('sideSync') && document.getElementById('sideSync').click() },
      { grp: '新手引导与教程', title: '新手引导与配置手册', sub: '7 大章节：从初始化、邮箱、报价到商业部署', kw: 'guide tour xinshou yindao jiaocheng', run: () => window.openOnboardingGuide && window.openOnboardingGuide('overview') },
      { grp: '新手引导与教程', title: '邮箱 IMAP 与授权码设置教程', sub: '7 大主流邮箱服务器参数一键填入', kw: 'imap smtp email youxiang shouquanma', run: () => window.openOnboardingGuide && window.openOnboardingGuide('imap') },
      { grp: '新手引导与教程', title: '商业部署、白标与授权激活指南', sub: '机器码签发、局域网共享与远程穿透', kw: 'commercial license deploy keygen shouquan bushu', run: () => window.openOnboardingGuide && window.openOnboardingGuide('commercial') },
    ];

    function collectNavViews() {
      return Array.from(document.querySelectorAll('#nav .nav-item')).map((b) => {
        const v = b.dataset.view || '';
        const name = (b.title || b.textContent || v).trim();
        const grpEl = b.closest('.v7-nav-grp');
        const grp = grpEl ? grpEl.dataset.grpName : '常用';
        return { grp: '页面直达', title: name, sub: grp + ' · 切换到此页面', kw: name + ' ' + v + ' ' + grp, run: () => go(v) };
      });
    }

    function setActive(n) {
      const items = Array.from(listBox.querySelectorAll('.v7-cmd-item'));
      if (!items.length) { activeIdx = -1; return; }
      activeIdx = (n + items.length) % items.length;
      items.forEach((el, i) => el.classList.toggle('on', i === activeIdx));
      if (items[activeIdx]) items[activeIdx].scrollIntoView({ block: 'nearest' });
    }

    function renderEntries(groups) {
      actionMap = [];
      if (!groups.length) {
        listBox.innerHTML = '<div class="v7-cmd-empty">没有找到匹配的页面、命令或业务记录</div>';
        return;
      }
      listBox.innerHTML = groups.map((g) =>
        '<div class="v7-cmd-grp"><div class="v7-cmd-glabel">' + esc(g.label) + '</div>' +
        g.items.map((it) => {
          const idx = actionMap.length;
          actionMap.push(it.run);
          return '<button type="button" class="v7-cmd-item' + (idx === 0 ? ' on' : '') + '" data-cmd-idx="' + idx + '">' +
            '<span class="v7-cmd-t">' + esc(it.title) + '</span>' +
            (it.sub ? '<span class="v7-cmd-s">' + esc(it.sub) + '</span>' : '') +
          '</button>';
        }).join('') + '</div>'
      ).join('');
      activeIdx = 0;
    }

    async function refreshResults() {
      const q = inp.value.trim();
      const ql = q.toLowerCase();
      const views = collectNavViews();
      if (!q) {
        renderEntries([
          { label: '快捷操作', items: QUICK_CMDS },
          { label: '页面直达', items: views.slice(0, 12) },
        ]);
        return;
      }

      const localCmds = QUICK_CMDS.filter((c) => (c.title + ' ' + c.sub + ' ' + c.kw).toLowerCase().includes(ql));
      const localViews = views.filter((v) => v.kw.toLowerCase().includes(ql));
      const localGroups = [];
      if (localCmds.length) localGroups.push({ label: '快捷操作', items: localCmds });
      if (localViews.length) localGroups.push({ label: '页面直达', items: localViews.slice(0, 8) });
      renderEntries(localGroups);

      try {
        const [srch, deals] = await Promise.all([
          api('/api/search?q=' + encodeURIComponent(q)).catch(() => null),
          api('/api/deals/list?q=' + encodeURIComponent(q)).catch(() => null),
        ]);
        if (inp.value.trim() !== q || !mask.classList.contains('show')) return;
        const groups = localGroups.slice();
        if (deals && deals.ok && Array.isArray(deals.items) && deals.items.length) {
          groups.push({
            label: '商机管道 (' + deals.items.length + ')',
            items: deals.items.slice(0, 6).map((dl) => ({
              title: dl.title + ' · ' + (dl.currency || 'USD') + ' ' + Math.round(dl.amount || 0).toLocaleString('en-US'),
              sub: (dl.customer_name || '') + ' · ' + (dl.stage_label || ''),
              run: () => { go('pipeline'); if (window.tdOpenDealDrawer) setTimeout(() => window.tdOpenDealDrawer({ item: dl }), 80); },
            })),
          });
        }
        if (srch && Array.isArray(srch.groups)) {
          srch.groups.forEach((g) => {
            if (!g.items || !g.items.length) return;
            groups.push({
              label: g.label,
              items: g.items.slice(0, 6).map((it) => ({
                title: it.title || '',
                sub: it.sub || it.extra || '',
                run: () => {
                  const iid = parseInt(it.id, 10);
                  const sub = it.sub || '';
                  if (typeof closeDrawer === 'function') closeDrawer();
                  if (g.kind === 'mail') { go('inquiries'); openInquiry(iid); }
                  else if (g.kind === 'customer') { go('customers'); openCustomer(iid); }
                  else if (g.kind === 'todo') { go('todos'); if (typeof openTodo === 'function') openTodo(iid); }
                  else if (g.kind === 'attachment') { go('inquiries'); if (parseInt(sub, 10)) openInquiry(parseInt(sub, 10)); }
                  else if (g.kind === 'project') { go('knowledge'); S.project = iid; if (typeof selectProject === 'function') selectProject(iid); }
                },
              })),
            });
          });
        }
        renderEntries(groups);
      } catch (e) {}
    }

    function openPalette() {
      prevFocus = document.activeElement;
      mask.classList.add('show');
      inp.value = '';
      refreshResults();
      setTimeout(() => inp.focus(), 20);
    }

    function closePalette() {
      mask.classList.remove('show');
      if (prevFocus && typeof prevFocus.focus === 'function' && document.contains(prevFocus)) {
        try { prevFocus.focus(); } catch (e) {}
      }
    }

    if (document.getElementById('btnCmdTrigger')) {
      document.getElementById('btnCmdTrigger').onclick = openPalette;
    }

    inp.oninput = () => {
      clearTimeout(timer);
      timer = setTimeout(refreshResults, 160);
    };
    listBox.onclick = (e) => {
      const b = e.target.closest('[data-cmd-idx]');
      if (!b) return;
      const fn = actionMap[+b.dataset.cmdIdx];
      closePalette();
      if (typeof fn === 'function') fn();
    };
    mask.onclick = (e) => { if (e.target === mask) closePalette(); };

    document.addEventListener('keydown', (e) => {
      const k = (e.key || '').toLowerCase();
      if ((e.ctrlKey || e.metaKey) && k === 'k') {
        e.preventDefault();
        e.stopImmediatePropagation();
        if (mask.classList.contains('show')) closePalette(); else openPalette();
        return;
      }
      if (!mask.classList.contains('show')) return;
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopImmediatePropagation();
        closePalette();
      } else if (e.key === 'ArrowDown') {
        e.preventDefault();
        setActive(activeIdx + 1);
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        setActive(activeIdx - 1);
      } else if (e.key === 'Enter') {
        e.preventDefault();
        const items = listBox.querySelectorAll('.v7-cmd-item');
        if (items[activeIdx]) items[activeIdx].click();
      }
    }, true);
  }

  /* ================= 4. 询盘收件箱 v7 工具栏对齐（不改原 ID） ================= */
  function modernizeInquiriesView() {
    const view = document.getElementById('view-inquiries');
    if (!view || view.dataset.v7InqReady) return;
    const oldFilters = view.querySelector('.filters');
    const fStatus = document.getElementById('fStatus');
    const fQuery = document.getElementById('fQuery');
    const btnSearch = document.getElementById('btnSearch');
    const btnExport = document.getElementById('btnExport');
    if (!oldFilters || !fStatus || !fQuery || !btnSearch) return;
    view.dataset.v7InqReady = '1';

    const STATUS_TABS = [
      ['', '全部'],
      ['new', '待处理'],
      ['processing', '跟进中'],
      ['quoted', '已报价'],
      ['closed', '已成交'],
      ['archived', '归档'],
    ];

    const bar = document.createElement('div');
    bar.className = 'v7-cust-bar v7-inq-bar';
    bar.innerHTML =
      '<div class="v7-pill-tabs" id="inqStatusTabs" role="tablist">' +
        '<span class="v7-pill-glider" aria-hidden="true"></span>' +
        STATUS_TABS.map(([v, l]) =>
          '<button type="button" class="v7-pill-btn' + (fStatus.value === v ? ' on' : '') + '" data-iq-st="' + esc(v) + '">' + esc(l) + '</button>'
        ).join('') +
      '</div>' +
      '<div class="v7-todo-search" id="inqSearchSlot"></div>' +
      '<div class="v7-cust-tools" id="inqToolsSlot">' +
        '<div class="v7-seg-mini" id="inqViewToggle" role="tablist" aria-label="收件箱视图切换">' +
          '<button type="button" class="v7-seg-btn" data-iq-view="feed">阅读列表</button>' +
          '<button type="button" class="v7-seg-btn" data-iq-view="table">表格视图</button>' +
        '</div>' +
        '<button type="button" class="btn btn-sm" id="btnInqAdv" aria-expanded="false">高级筛选 <span class="badge" id="inqAdvBadge"></span>▾</button>' +
      '</div>';

    const advMask = document.createElement('div');
    advMask.className = 'v7-mask-panel';
    advMask.id = 'inqAdvPanel';
    const advInner = document.createElement('div');
    advInner.className = 'v7-mask-inner';
    const advGrid = document.createElement('div');
    advGrid.className = 'v7-adv-filters';

    oldFilters.before(bar, advMask);
    bar.querySelector('#inqSearchSlot').append(fQuery, btnSearch);
    if (btnExport) { btnExport.classList.add('btn-sm'); bar.querySelector('#inqToolsSlot').appendChild(btnExport); }

    ['fSource', 'fCountry', 'fDays', 'fOnly', 'fAtt'].forEach((id) => {
      const el = document.getElementById(id);
      if (!el) return;
      const node = el.closest('label') || el;
      advGrid.appendChild(node);
    });
    advGrid.appendChild(fStatus);
    fStatus.hidden = true;
    const rst = document.createElement('button');
    rst.type = 'button';
    rst.className = 'btn btn-sm';
    rst.textContent = '重置筛选';
    advGrid.appendChild(rst);
    advInner.appendChild(advGrid);
    advMask.appendChild(advInner);
    oldFilters.hidden = true;

    function syncInqUI() {
      const v = fStatus.value || '';
      bar.querySelectorAll('[data-iq-st]').forEach((b) => b.classList.toggle('on', b.dataset.iqSt === v));
      if (window.TDFramework && TDFramework.syncPillGlider) {
        requestAnimationFrame(() => TDFramework.syncPillGlider(bar.querySelector('#inqStatusTabs')));
      }
      const cnt = ['fSource', 'fCountry', 'fDays'].filter((id) => document.getElementById(id) && document.getElementById(id).value).length +
        (document.getElementById('fAtt') && document.getElementById('fAtt').checked ? 1 : 0) +
        (document.getElementById('fOnly') && document.getElementById('fOnly').value === 'all' ? 1 : 0);
      const bd = document.getElementById('inqAdvBadge');
      if (bd) bd.textContent = cnt ? String(cnt) : '';
    }

    bar.querySelector('#inqStatusTabs').onclick = (e) => {
      const b = e.target.closest('[data-iq-st]');
      if (!b) return;
      fStatus.value = b.dataset.iqSt;
      syncInqUI();
      if (typeof loadInquiries === 'function') loadInquiries(1);
    };
    bar.querySelector('#btnInqAdv').onclick = () => {
      const open = advMask.classList.toggle('open');
      bar.querySelector('#btnInqAdv').setAttribute('aria-expanded', String(open));
    };
    rst.onclick = () => {
      fQuery.value = '';
      fStatus.value = '';
      ['fSource', 'fCountry', 'fDays'].forEach((id) => { const el = document.getElementById(id); if (el) el.value = ''; });
      if (document.getElementById('fAtt')) document.getElementById('fAtt').checked = false;
      if (document.getElementById('fOnly')) document.getElementById('fOnly').value = 'inquiry';
      syncInqUI();
      if (typeof loadInquiries === 'function') loadInquiries(1);
    };
    ['fSource', 'fCountry', 'fDays', 'fOnly', 'fAtt'].forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.addEventListener('change', syncInqUI);
    });

    function applyInqViewMode(mode) {
      const m = mode === 'table' ? 'table' : 'feed';
      store.set('td_inq_view', m);
      view.dataset.inqMode = m;
      bar.querySelectorAll('[data-iq-view]').forEach((b) => b.classList.toggle('on', b.dataset.iqView === m));
      const feed = document.getElementById('inqFeed');
      const tblWrap = document.getElementById('inqTableWrap');
      if (feed) feed.hidden = m !== 'feed';
      if (tblWrap) tblWrap.hidden = m !== 'table';
      view.querySelectorAll('.grid-bar').forEach((gb) => { gb.hidden = m !== 'table'; });
    }
    bar.querySelector('#inqViewToggle').onclick = (e) => {
      const b = e.target.closest('[data-iq-view]');
      if (b) applyInqViewMode(b.dataset.iqView);
    };
    window.TDApplyInqView = () => applyInqViewMode(store.get('td_inq_view', 'feed'));

    syncInqUI();
    applyInqViewMode(store.get('td_inq_view', 'feed'));
  }

  /* ================= 5. 系统设置 4 分组标签页（零改动原有表单 ID） ================= */
  function modernizeSettingsView() {
    const view = document.getElementById('view-settings');
    if (!view || view.dataset.v7SetReady) return;
    const panels = Array.from(view.querySelectorAll('.panel'));
    if (!panels.length) return;
    view.dataset.v7SetReady = '1';

    const TABS = [
      ['mail', '邮箱与同步'],
      ['backup', '备份与存储'],
      ['ui', '界面与网络'],
      ['ops', '数据操作'],
      ['all', '全部展开'],
    ];

    function classifyPanel(p) {
      if (p.classList.contains('bk-panel') || p.querySelector('#stRoot')) return 'backup';
      if (p.querySelector('#sHost') || p.querySelector('#sLocalEnabled') || p.querySelector('#sTodoEnabled') || p.querySelector('#sSmtpHost')) return 'mail';
      if (p.id === 'notifSettingsPanel' || p.querySelector('#sMotion') || p.querySelector('#sVoiceEnabled') || p.querySelector('#sNotifAutostart') || p.querySelector('#sNetBind') || p.querySelector('#sAmapKey')) return 'ui';
      if (p.querySelector('#btnSyncAll')) return 'ops';
      return 'ui';
    }
    panels.forEach((p) => { p.dataset.setCat = classifyPanel(p); });

    const navBar = document.createElement('div');
    navBar.className = 'v7-set-bar';
    navBar.innerHTML =
      '<div class="v7-pill-tabs" id="settingsTabs" role="tablist">' +
        '<span class="v7-pill-glider" aria-hidden="true"></span>' +
        TABS.map(([k, lbl], i) =>
          '<button type="button" class="v7-pill-btn' + (i === 0 ? ' on' : '') + '" data-set-tab="' + k + '">' + esc(lbl) + '</button>'
        ).join('') +
      '</div>' +
      '<span class="hint">配置分组浏览 · 保存后即时生效</span>';

    view.prepend(navBar);
    const grids = Array.from(view.querySelectorAll('.grid-2'));

    function applyTab(cat) {
      navBar.querySelectorAll('[data-set-tab]').forEach((b) => b.classList.toggle('on', b.dataset.setTab === cat));
      panels.forEach((p) => {
        p.hidden = cat !== 'all' && p.dataset.setCat !== cat;
      });
      grids.forEach((g) => {
        const anyVis = Array.from(g.querySelectorAll(':scope > .panel')).some((p) => !p.hidden);
        g.hidden = !anyVis;
      });
      if (window.TDFramework && TDFramework.syncPillGlider) {
        requestAnimationFrame(() => TDFramework.syncPillGlider(navBar.querySelector('#settingsTabs')));
      }
    }

    navBar.querySelector('#settingsTabs').onclick = (e) => {
      const b = e.target.closest('[data-set-tab]');
      if (b) applyTab(b.dataset.setTab);
    };
    window.TDSetSettingsTab = applyTab;
    applyTab('mail');
  }

  async function mountSidebarVersion() {
    const note = document.querySelector('.side-foot .side-note');
    if (!note || note.dataset.v7VerReady) return;
    note.dataset.v7VerReady = '1';
    try {
      const r = await api('/api/system/version');
      if (r && r.version) {
        window.__TD_VERSION__ = r.version;
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'v7-ver-link';
        btn.textContent = 'v' + r.version + ' · 检查更新';
        btn.title = '查看版本说明、在线检查或上传离线补丁包';
        btn.onclick = () => {
          if (typeof go === 'function') go('commercial');
          setTimeout(() => {
            if (typeof window.TDSetCommercialTab === 'function') window.TDSetCommercialTab('update');
          }, 80);
        };
        note.innerHTML = '';
        note.appendChild(btn);

        const markNewVersion = (remoteVer) => {
          if (!remoteVer) return;
          btn.classList.add('has-upd');
          btn.textContent = 'v' + r.version + ' → v' + remoteVer + ' 新版可用';
          btn.title = '发现新版本 v' + remoteVer + '，点击一键在线升级';
        };

        try {
          const ust = await api('/api/system/update/status');
          if (ust && ust.has_update && ust.last_remote_version) {
            markNewVersion(ust.last_remote_version);
          } else if (ust && ust.auto_check && ust.manifest_url && !sessionStorage.getItem('td_upd_autochk')) {
            sessionStorage.setItem('td_upd_autochk', '1');
            setTimeout(async () => {
              try {
                const chk = await api('/api/system/update/check', {});
                if (chk && chk.ok && chk.has_update && chk.remote_version) {
                  markNewVersion(chk.remote_version);
                  if (typeof toast === 'function') {
                    toast('发现新版本 v' + chk.remote_version + '，点击左下角版本号即可一键升级');
                  }
                }
              } catch (_) {}
            }, 2500);
          }
        } catch (_) {}
      }
    } catch (e) {}
  }

  function boot() {
    injectSidebarIconsAndCollapse();
    declutterTopbar();
    initCommandPalette();
    modernizeInquiriesView();
    modernizeSettingsView();
    mountSidebarVersion();
  }

  if (document.readyState === 'complete') {
    setTimeout(boot, 0);
  } else {
    window.addEventListener('load', () => setTimeout(boot, 0));
  }
})();
