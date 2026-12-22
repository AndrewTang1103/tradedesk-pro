/* 今日工作台 v7.3 · P0/P1/P2 三幕式聚焦工作流（晨间焦点 -> 马上处理 -> 全球资讯） */
(function () {
  'use strict';

  const st = {
    activeTab: 'inq',
    expanded: { inq: false, do: false, stall: false, pay: false, more: false },
    storyWired: false,
    heroAction: null,
    calMiniMode: 'week',
    calWeekData: null,
    calMonthData: null,
  };

  const TAB_META = {
    inq: { goto: 'inquiries', label: '全部询盘 →' },
    do: { goto: 'todos', label: '全部待办 →' },
    stall: { goto: 'pipeline', label: '销售管道 →' },
  };

  const WF_MENUS = [
    {
      label: '自动报价 ▾',
      items: [
        ['quotation', 'builder', '新建报价单', '8大板材实时矩阵算价'],
        ['quotation', 'formulas', '报价公式配置', '14套公式参数与沙盒验证'],
        ['quotation', 'guide', '安装指导费', '海外派遣与人天测算'],
      ],
    },
    {
      label: '版型库 ▾',
      items: [
        ['profiles', 'catalog', '全系 64 版型检索', '可编辑 / 复制 CAD 断面图'],
        ['profiles', 'manual', '原版手册图集', '26DWBXT-1 100页原图浏览'],
      ],
    },
    {
      label: '装箱核算 ▾',
      items: [
        ['packing', 'calculator', '智能配柜核算', '20GP / 40HQ 与装柜蓝图'],
        ['packing', 'rules', '钢托盘包装速查表', '墙板与 42mm 屋面装柜标准'],
      ],
    },
  ];

  const money = (m) => {
    const ks = Object.keys(m || {});
    if (!ks.length) return ['0', ''];
    const k = ks.sort((a, b) => m[b] - m[a])[0];
    const more = ks.length > 1 ? ' 等 ' + ks.length + ' 种货币' : '';
    return [(m[k] || 0).toLocaleString('en-US', { maximumFractionDigits: 0 }), k + more];
  };
  const amt = (v, cur) => esc(cur || '') + ' ' + (+v || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const waited = (h) => h == null ? '' : h < 1 ? '刚到' : h < 24 ? h + ' 小时' : Math.floor(h / 24) + ' 天 ' + (h % 24 ? (h % 24) + ' 小时' : '');
  const empty = (title, hint) => '<div class="td-empty"><b>' + esc(title) + '</b>' + esc(hint) + '</div>';
  const hello = () => { const h = new Date().getHours(); return h < 11 ? '早上好' : h < 14 ? '中午好' : h < 18 ? '下午好' : '晚上好'; };

  function renderListWithMask(rows, key, limit, emptyHtml) {
    if (!rows.length) return emptyHtml;
    if (rows.length <= limit) return rows.join('');
    const isOpen = !!st.expanded[key];
    const rest = rows.length - limit;
    return rows.slice(0, limit).join('') +
      '<div class="v7-mask-panel' + (isOpen ? ' open' : '') + '" data-td-mask="' + key + '">' +
        '<div class="v7-mask-inner">' + rows.slice(limit).join('') + '</div>' +
      '</div>' +
      '<button type="button" class="v7-mask-toggle" data-td-expand="' + key + '">' +
        (isOpen ? '收起其余 ' + rest + ' 条 ▴' : '展开其余 ' + rest + ' 条 ▾') +
      '</button>';
  }

  function renderHeroFocus(d) {
    const c = d.cards || {};
    const latePay = (d.due_items || []).filter((x) => x.late)[0];
    const lateTodo = (d.todos || []).filter((x) => x.late)[0] || (d.followups || []).filter((x) => x.late)[0];
    const overInq = (d.inquiries || []).filter((x) => x.overdue)[0];
    const firstInq = (d.inquiries || [])[0];

    const bits = [];
    if (c.pending_overdue) bits.push(c.pending_overdue + ' 封询盘超 24h');
    if (c.follow_late) bits.push(c.follow_late + ' 件事逾期');
    const latePayN = (d.due_items || []).filter((x) => x.late).length;
    if (latePayN) bits.push(latePayN + ' 笔回款超期');

    if ($('tdHello')) {
      $('tdHello').innerHTML = '<b>' + hello() + '。</b>' + esc(bits.length ? '今日首重：' + bits.join('，') + '。' : '今日节奏平稳，暂无逾期事项。');
    }

    let badge = '', title = '', sub = '', btnText = '', actFn = null, calm = false;
    if (latePay) {
      badge = '头等优先 · 回款已过约定日';
      title = (latePay.kind || '应收款') + ' ' + amt(latePay.amount, latePay.currency);
      sub = (latePay.contract_no || '') + (latePay.customer ? ' · ' + latePay.customer : '') + (latePay.date ? ' · 约定 ' + latePay.date : '');
      btnText = '写催款邮件 →';
      actFn = () => (window.tdSkillFor && latePay.customer_id ? window.tdSkillFor(latePay.customer_id, 'dunning') : go('payments'));
    } else if (overInq) {
      badge = '头等优先 · 询盘等待超 24 小时';
      title = overInq.subject || '待回复客户询盘';
      sub = (overInq.customer || overInq.company || overInq.from_email || '') + ' · 已等待 ' + waited(overInq.hours);
      btnText = '立即回复询盘 →';
      actFn = () => openCompose(overInq.id);
    } else if (lateTodo) {
      badge = '头等优先 · 今日待办已逾期';
      title = lateTodo.title || lateTodo.next_action || '逾期客户跟进';
      sub = (lateTodo.customer || lateTodo.company_name || '跟进事项') + (lateTodo.due ? ' · 原定 ' + lateTodo.due : '');
      btnText = '去处理待办 →';
      actFn = () => (lateTodo.company_name ? openCustomer(lateTodo.id) : go('todos'));
    } else if (firstInq) {
      calm = true;
      badge = '今日首件 · 待回新询盘';
      title = firstInq.subject || '（无主题）';
      sub = (firstInq.customer || firstInq.company || firstInq.from_email || '') + ' · 到达 ' + waited(firstInq.hours);
      btnText = '立即回复 →';
      actFn = () => openCompose(firstInq.id);
    } else {
      calm = true;
      badge = '节奏良好 · 无逾期压力';
      title = '暂无紧急卡点，适合推进精准报价与老客户回访';
      sub = '点击上方快捷业务流可直达 8 大产品组自动报价或全系 CAD 版型库';
      btnText = '新建自动报价 →';
      actFn = () => (window.TDFramework ? TDFramework.openSubView('quotation', 'builder') : go('quotation'));
    }

    st.heroAction = actFn;
    const card = $('tdFocusCard');
    if (card) card.classList.toggle('calm', calm);

    if ($('tdFocusMain')) {
      $('tdFocusMain').innerHTML =
        '<span class="v7-td-focus-badge' + (calm ? ' calm' : '') + '">' + esc(badge) + '</span>' +
        '<h2 class="v7-td-focus-title">' + esc(title) + '</h2>' +
        '<p class="v7-td-focus-sub">' + esc(sub) + '</p>' +
        '<div class="v7-td-focus-acts">' +
          '<button type="button" class="btn btn-primary" id="btnTdHeroDo">' + esc(btnText) + '</button>' +
          '<button type="button" class="btn btn-sm v7-td-sec-btn" data-dock-jump="work">处理今日列表</button>' +
        '</div>';
    }

    if ($('tdQuickFlow') && !$('tdQuickFlow').dataset.wired) {
      const qf = $('tdQuickFlow');
      qf.dataset.wired = '1';
      qf.innerHTML = '<span class="v7-wf-lbl">快捷业务流</span>' + WF_MENUS.map((g) =>
        '<div class="v7-wf-drop-wrap">' +
          '<button type="button" class="v7-wf-btn" aria-haspopup="menu" aria-expanded="false">' + esc(g.label) + '</button>' +
          '<div class="v7-wf-menu" role="menu">' +
            g.items.map(([v, subTab, lbl, desc]) =>
              '<button type="button" class="v7-hm-item" role="menuitem" data-wf-view="' + v + '" data-wf-sub="' + subTab + '">' +
                '<b>' + esc(lbl) + '</b><span>' + esc(desc) + '</span>' +
              '</button>'
            ).join('') +
          '</div>' +
        '</div>'
      ).join('');
      const closeAllWf = (except) => {
        qf.querySelectorAll('.v7-wf-drop-wrap.open').forEach((w) => {
          if (w !== except) {
            w.classList.remove('open');
            const b = w.querySelector('.v7-wf-btn');
            if (b) b.setAttribute('aria-expanded', 'false');
          }
        });
      };
      qf.querySelectorAll('.v7-wf-drop-wrap').forEach((wrap) => {
        let timer = null;
        const btn = wrap.querySelector('.v7-wf-btn');
        const setOpen = (on) => {
          clearTimeout(timer);
          if (on) closeAllWf(wrap);
          wrap.classList.toggle('open', on);
          if (btn) btn.setAttribute('aria-expanded', String(on));
        };
        wrap.addEventListener('mouseenter', () => setOpen(true));
        wrap.addEventListener('mouseleave', () => { clearTimeout(timer); timer = setTimeout(() => setOpen(false), 160); });
        if (btn) {
          btn.addEventListener('click', (ev) => {
            ev.stopPropagation();
            setOpen(!wrap.classList.contains('open'));
          });
        }
      });
      if (!document.documentElement.dataset.wfDocWired) {
        document.documentElement.dataset.wfDocWired = '1';
        document.addEventListener('click', (ev) => {
          if (!ev.target.closest('#tdQuickFlow')) closeAllWf(null);
        });
      }
    }
  }

  function switchWorkTab(tabKey) {
    if (!TAB_META[tabKey]) return;
    st.activeTab = tabKey;
    const bar = $('tdWorkTabs');
    if (bar) {
      bar.querySelectorAll('[data-td-tab]').forEach((b) => b.classList.toggle('on', b.dataset.tdTab === tabKey));
      if (window.TDFramework && TDFramework.syncPillGlider) TDFramework.syncPillGlider(bar);
    }
    const panes = { inq: $('tdPaneInq'), do: $('tdPaneDo'), stall: $('tdPaneStall') };
    Object.keys(panes).forEach((k) => {
      if (panes[k]) panes[k].classList.toggle('on', k === tabKey);
    });
    const more = $('tdWorkMoreLink');
    if (more) {
      more.dataset.goto = TAB_META[tabKey].goto;
      more.textContent = TAB_META[tabKey].label;
    }
  }

  function setMorePanelOpen(nextOpen) {
    st.expanded.more = !!nextOpen;
    const mask = $('tdMoreMask');
    if (mask) mask.classList.toggle('open', st.expanded.more);
    const btn1 = $('btnTdWeekToggle');
    if (btn1) btn1.textContent = st.expanded.more ? '收起 ▴' : '展开 ▾';
    const btn2 = $('btnTdToggleMore');
    if (btn2) btn2.textContent = st.expanded.more ? '收起本周日程 ▴' : '展开本周日程与指标 ▾';
  }

  function renderMiniCalendar(w, m) {
    const wk = $('tdWeek');
    const brief = $('tdWeekBrief');
    if (!wk) return;
    if (w && w.ok) st.calWeekData = w;
    if (m && m.ok) st.calMonthData = m;
    w = w || st.calWeekData;
    m = m || st.calMonthData;

    const isMonth = st.calMiniMode === 'month';
    const switchHtml =
      '<div class="v7-nc-top" style="margin-bottom:8px">' +
        '<div class="v7-td-cal-sw">' +
          '<span class="hint">' + (isMonth && m && m.ok ? esc(m.label) + ' · 月历概览' : '本周 7 日排程') + '</span>' +
          '<div class="v7-td-mini-sw" role="tablist">' +
            '<button type="button" class="v7-msw-btn' + (!isMonth ? ' on' : '') + '" data-td-calmode="week">周历</button>' +
            '<button type="button" class="v7-msw-btn' + (isMonth ? ' on' : '') + '" data-td-calmode="month">月历</button>' +
          '</div>' +
        '</div>' +
        '<button type="button" class="link" id="btnTdOpenCal">' + (isMonth ? '打开完整月历 →' : '打开周历 / 月历 →') + '</button>' +
      '</div>';

    if (isMonth) {
      if (!m || !m.ok) {
        wk.innerHTML = switchHtml + '<div class="hint" style="padding:12px 0">正在加载月历概览…</div>';
        return;
      }
      if (brief) {
        brief.textContent = esc(m.label) + ' · 本月共 ' + (m.total || 0) + ' 项安排';
      }
      const heads = ['一', '二', '三', '四', '五', '六', '日'].map((x) => '<span>' + x + '</span>').join('');
      wk.innerHTML = switchHtml +
        '<div class="v7-mini-month">' +
          '<div class="v7-mm-head">' + heads + '</div>' +
          '<div class="v7-mm-grid">' + m.days.map((x) => {
            const n = (x.items || []).length;
            return '<button type="button" class="v7-mm-cell' + (x.is_today ? ' today' : '') + (!x.in_month ? ' out' : '') + (n ? ' has' : '') + '" data-td-open-cal="month" title="' + esc(x.date + (n ? (' · ' + n + ' 项日程') : '')) + '">' +
              '<b>' + x.day_num + '</b>' +
              (n ? '<i>' + n + '</i>' : '') +
            '</button>';
          }).join('') + '</div>' +
        '</div>';
      return;
    }

    if (!w || !w.ok) {
      wk.innerHTML = '';
      return;
    }
    const totalEvents = (w.days || []).reduce((acc, x) => acc + ((x.items || []).length), 0);
    if (brief) {
      brief.textContent = w.start.slice(5).replace('-', '/') + ' – ' + w.end.slice(5).replace('-', '/') + ' · 共 ' + totalEvents + ' 项安排';
    }
    wk.innerHTML = switchHtml +
      '<div class="wk-strip">' + w.days.map((x) =>
        '<button type="button" class="wk-day' + (x.is_today ? ' today' : '') + '" data-goto="calendar">' +
          '<span class="wk-h">' + esc(x.weekday) + '<b>' + (+x.date.slice(8)) + '</b></span>' +
          '<span class="wk-i">' +
            (x.items.length ? x.items.slice(0, 2).map((i) => esc(i.title)).join('<br>') + (x.items.length > 2 ? '<br>另有 ' + (x.items.length - 2) + ' 件' : '') : '暂无安排') +
          '</span>' +
        '</button>'
      ).join('') + '</div>';
  }
  const renderWeekStrip = renderMiniCalendar;

  function syncDockActive(actId) {
    const dockTabs = $('tdDockTabs');
    if (!dockTabs) return;
    const btn = dockTabs.querySelector('[data-act="' + actId + '"]');
    if (!btn || btn.classList.contains('on')) return;
    dockTabs.querySelectorAll('.v7-pill-btn').forEach((b) => b.classList.toggle('on', b === btn));
    if (window.TDFramework && TDFramework.syncPillGlider) TDFramework.syncPillGlider(dockTabs);
  }

  function initStoryScroll() {
    if (st.storyWired) return;
    st.storyWired = true;
    const acts = ['hero', 'work', 'news'].map((id) => document.querySelector('#view-today [data-td-act="' + id + '"]')).filter(Boolean);
    if (!acts.length || typeof IntersectionObserver === 'undefined') return;
    const obs = new IntersectionObserver((entries) => {
      let best = null;
      entries.forEach((ent) => {
        if (ent.isIntersecting && (!best || ent.intersectionRatio > best.intersectionRatio)) {
          best = ent;
        }
      });
      if (best && best.target && best.target.dataset.tdAct) {
        syncDockActive(best.target.dataset.tdAct);
      }
    }, { rootMargin: '-24% 0px -56% 0px', threshold: [0.02, 0.25] });
    acts.forEach((el) => obs.observe(el));
  }

  window.loadToday = async function (silent) {
    let d, w = null;
    try {
      [d, w] = await Promise.all([api('/api/today'), api('/api/ws/week').catch(() => null)]);
    } catch (e) {
      if (!silent) showError(e);
      return;
    }
    st.calMonthData = null;
    if (!d || !d.ok) return;

    const c = d.cards || {};
    const late = (d.due_items || []).filter((x) => x.late).length;
    const [dw, dwCur] = money(c.due_week), [os, osCur] = money(c.outstanding);

    renderHeroFocus(d);

    // P0: 仅保留 3 张核心日脉搏 KPI 卡，彻底消除 6 卡堆砌感
    $('tdCards').innerHTML = [
      ['待回询盘', fmt(c.pending), '封', c.pending_overdue ? c.pending_overdue + ' 封超 24h 未回' : '都在 24 小时内', c.pending_overdue ? 'warn' : '', 'tab:inq'],
      ['今日待办与跟进', fmt(c.follow), '件', c.follow_late ? c.follow_late + ' 件已逾期' : '跟进与待办事项', c.follow_late ? 'warn' : '', 'tab:do'],
      ['7 天内到期收款', dw, dwCur, c.due_week_n ? c.due_week_n + ' 笔即将到期' : '本周没有到期的款', late ? 'warn' : '', 'goto:payments'],
    ].map(([k, v, u, s, cls, act]) =>
      '<button type="button" class="stat td-stat ' + cls + '" data-kpi-act="' + act + '">' +
        '<div class="k">' + k + '</div>' +
        '<div class="v">' + v + '<small>' + esc(u) + '</small></div>' +
        '<div class="s">' + esc(s) + '</div>' +
      '</button>'
    ).join('');

    if ($('tdMetaText')) {
      $('tdMetaText').textContent = '未收合计 ' + os + (osCur ? ' ' + osCur : '') + ' · 停滞客户 ' + fmt(c.stalled) + ' 家 · 疑似重复 ' + fmt(c.dedupe) + ' 组';
    }
    if ($('tdSecondaryCards')) {
      $('tdSecondaryCards').innerHTML = [
        ['未收款合计', os + (osCur ? ' ' + osCur : ''), c.contracts_open + ' 份合同执行中', 'payments'],
        ['停滞的客户', fmt(c.stalled) + ' 家', '超 ' + d.stale_days + ' 天无往来', 'pipeline'],
        ['待确认重复', fmt(c.dedupe) + ' 组', '客户查重与合并', 'dedupe'],
      ].map(([k, v, s, to]) =>
        '<button type="button" class="v7-td-mini-stat" data-goto="' + to + '">' +
          '<span>' + k + '</span><b>' + esc(v) + '</b><small>' + esc(s) + '</small>' +
        '</button>'
      ).join('');
    }
    $('navPending').textContent = c.pending || '';

    // P1: 马上处理三合一标签列表（默认显示 5 条，超出用遮罩展开）
    const inqRows = (d.inquiries || []).map((x) =>
      '<div class="td-row" data-inq="' + x.id + '" tabindex="0"><div class="td-main"><div class="td-t">' + esc(x.subject || '（无主题）') + '</div>' +
      '<div class="td-s">' + esc(x.customer || x.company || x.from_name || x.from_email) + (x.country ? ' · ' + esc(x.country) : '') + (x.importance ? ' · ' + esc(x.importance) + ' 级' : '') + '</div></div>' +
      '<span class="tag ' + (x.overdue ? 'warn' : 'neutral') + '">' + esc(waited(x.hours)) + '</span>' +
      '<button type="button" class="btn btn-primary btn-sm" data-reply="' + x.id + '">回复</button></div>'
    );
    $('tdInq').innerHTML = renderListWithMask(inqRows, 'inq', 5, empty('没有待回的询盘', '新询盘同步进来后会出现在这里。'));

    const todoRows = (d.todos || []).map((x) =>
      '<div class="td-row" ' + (x.inquiry_id ? 'data-inq="' + x.inquiry_id + '"' : x.customer_id ? 'data-cust="' + x.customer_id + '"' : 'data-goto="todos"') + ' tabindex="0">' +
      '<button type="button" class="td-check" data-done="' + x.id + '" title="标记完成" aria-label="标记完成"></button>' +
      '<div class="td-main"><div class="td-t">' + esc(x.title) + '</div><div class="td-s">待办' + (x.customer ? ' · ' + esc(x.customer) : '') + '</div></div>' +
      '<span class="tag ' + (x.late ? 'warn' : 'neutral') + '">' + (x.late ? '逾期 ' + esc(x.due) : '今天') + '</span></div>'
    );
    const fuRows = (d.followups || []).map((x) =>
      '<div class="td-row" data-cust="' + x.id + '" tabindex="0"><span class="td-dot"></span><div class="td-main"><div class="td-t">' + esc(x.next_action || '跟进') + '</div>' +
      '<div class="td-s">跟进 · ' + esc(x.company_name) + ' · ' + esc(STAGE[x.stage] || x.stage || '') + '</div></div>' +
      '<span class="tag ' + (x.late ? 'warn' : 'neutral') + '">' + (x.late ? '逾期 ' + esc(x.due) : '今天') + '</span></div>'
    );
    const doRows = todoRows.concat(fuRows);
    $('tdDo').innerHTML = renderListWithMask(doRows, 'do', 5, empty('今天没有到期的事', '给客户设「下一步行动」日期或新建待办后会出现在这里。'));

    const stallRows = (d.stalled || []).map((x) =>
      '<div class="td-row" data-cust="' + x.id + '" tabindex="0"><div class="td-main"><div class="td-t">' + esc(x.company_name) + '</div>' +
      '<div class="td-s">' + esc(x.stage_label) + (x.importance ? ' · ' + esc(x.importance) + ' 级' : '') + '</div></div>' +
      '<span class="tag warn">' + (x.days != null ? x.days + ' 天没动' : '很久没动') + '</span></div>'
    );
    if ($('tdStallHint')) $('tdStallHint').textContent = '超过 ' + d.stale_days + ' 天没有往来的跟进客户';
    $('tdStall').innerHTML = renderListWithMask(stallRows, 'stall', 5, empty('没有停滞的客户', '推进中的客户最近都有往来。'));

    if ($('tdCntInq')) $('tdCntInq').textContent = inqRows.length || '';
    if ($('tdCntDo')) $('tdCntDo').textContent = doRows.length || '';
    if ($('tdCntStall')) $('tdCntStall').textContent = stallRows.length || '';

    const due = (d.due_items || []).map((x) =>
      '<div class="td-row" data-goto="payments" tabindex="0"><div class="td-main"><div class="td-t">' + amt(x.amount, x.currency) + '　' + esc(x.kind) + '</div>' +
      '<div class="td-s">' + esc(x.contract_no) + (x.customer ? ' · ' + esc(x.customer) : '') + '</div></div>' +
      '<span class="tag ' + (x.late ? 'warn' : 'neutral') + '">' + (x.late ? '已过 ' : '') + esc(x.date) + '</span></div>'
    );
    const rc = (d.receipts || []).slice(0, 3).map((x) =>
      '<div class="td-row" data-goto="payments" tabindex="0"><div class="td-main"><div class="td-t">' + amt(x.amount, x.currency) + '　已到账</div>' +
      '<div class="td-s">' + esc(x.contract_no || x.title) + (x.customer ? ' · ' + esc(x.customer) : '') + '</div></div>' +
      '<span class="tag success">' + esc(x.date) + '</span></div>'
    );
    $('tdPay').innerHTML = renderListWithMask(due.concat(rc), 'pay', 4, empty('还没有合同收款数据', '在「合同与收款」建合同登记收款后，到期和到账会出现在这里。'));

    renderWeekStrip(w);
    if (st.calMiniMode === 'month') {
      api('/api/ws/month').then((m) => { if (m && m.ok) renderMiniCalendar(w, m); }).catch(() => {});
    }
    setMorePanelOpen(st.expanded.more);
    switchWorkTab(st.activeTab);
    initStoryScroll();

    const viewEl = $('view-today');
    if (window.TDFramework && viewEl) {
      requestAnimationFrame(() => {
        if (TDFramework.syncPillGlider) {
          TDFramework.syncPillGlider($('tdDockTabs'));
          TDFramework.syncPillGlider($('tdWorkTabs'));
        }
        if (TDFramework.animateNumbers) {
          TDFramework.animateNumbers(viewEl, '.v7-td-kpi3 .stat .v');
        }
        if (TDFramework.observeReveals) TDFramework.observeReveals(viewEl);
      });
    }
  };

  const view = document.getElementById('view-today');
  if (view) {
    view.addEventListener('click', async (e) => {
      if (e.target.id === 'btnTdHeroDo' && typeof st.heroAction === 'function') {
        st.heroAction();
        return;
      }
      const wf = e.target.closest('[data-wf-view]');
      if (wf) {
        document.querySelectorAll('#tdQuickFlow .v7-wf-drop-wrap.open').forEach((w) => w.classList.remove('open'));
        if (window.TDFramework) TDFramework.openSubView(wf.dataset.wfView, wf.dataset.wfSub || '');
        else if (typeof go === 'function') go(wf.dataset.wfView);
        return;
      }
      if (e.target.closest('[data-dock-quote]')) {
        if (window.TDFramework) TDFramework.openSubView('quotation', 'builder');
        else if (typeof go === 'function') go('quotation');
        return;
      }
      const dockAct = e.target.closest('#tdDockTabs [data-act]');
      if (dockAct) {
        const target = document.querySelector('#view-today [data-td-act="' + dockAct.dataset.act + '"]');
        syncDockActive(dockAct.dataset.act);
        if (target) target.scrollIntoView({ behavior: 'smooth', block: 'start' });
        return;
      }
      const jump = e.target.closest('[data-dock-jump]');
      if (jump) {
        const target = document.querySelector('#view-today [data-td-act="' + jump.dataset.dockJump + '"]');
        if (target) target.scrollIntoView({ behavior: 'smooth', block: 'start' });
        return;
      }
      if (e.target.id === 'btnTdToggleMore' || e.target.id === 'btnTdDockWeek') {
        setMorePanelOpen(!st.expanded.more);
        if (st.expanded.more && $('tdMorePanel')) {
          $('tdMorePanel').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        }
        return;
      }
      if (e.target.id === 'btnTdWeekToggle') {
        setMorePanelOpen(!st.expanded.more);
        return;
      }
      const calModeBtn = e.target.closest('[data-td-calmode]');
      if (calModeBtn) {
        st.calMiniMode = calModeBtn.dataset.tdCalmode === 'month' ? 'month' : 'week';
        renderMiniCalendar();
        if (st.calMiniMode === 'month' && !st.calMonthData) {
          api('/api/ws/month').then((m) => { if (m && m.ok) renderMiniCalendar(null, m); }).catch(() => {});
        }
        return;
      }
      if (e.target.id === 'btnTdOpenCal' || e.target.closest('[data-td-open-cal]')) {
        const tgtMode = (e.target.closest('[data-td-open-cal]') || {}).dataset && e.target.closest('[data-td-open-cal]').dataset.tdOpenCal
          ? e.target.closest('[data-td-open-cal]').dataset.tdOpenCal
          : st.calMiniMode;
        if (window.TDFramework && TDFramework.openSubView) TDFramework.openSubView('calendar', tgtMode || 'month');
        else { try { localStorage.setItem('td_cal_mode', tgtMode || 'month'); } catch (err) {} if (typeof go === 'function') go('calendar'); }
        return;
      }
      const kpi = e.target.closest('[data-kpi-act]');
      if (kpi) {
        const act = kpi.dataset.kpiAct || '';
        if (act.startsWith('tab:')) {
          switchWorkTab(act.slice(4));
          if ($('tdActWork')) $('tdActWork').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        } else if (act.startsWith('goto:')) {
          if (typeof go === 'function') go(act.slice(5));
        }
        return;
      }
      const tabBtn = e.target.closest('[data-td-tab]');
      if (tabBtn) {
        switchWorkTab(tabBtn.dataset.tdTab);
        return;
      }
      const exp = e.target.closest('[data-td-expand]');
      if (exp) {
        const key = exp.dataset.tdExpand;
        st.expanded[key] = !st.expanded[key];
        const mask = view.querySelector('[data-td-mask="' + key + '"]');
        if (mask) mask.classList.toggle('open', st.expanded[key]);
        const rest = mask ? mask.querySelectorAll('.td-row').length : 0;
        exp.textContent = st.expanded[key] ? '收起其余 ' + rest + ' 条 ▴' : '展开其余 ' + rest + ' 条 ▾';
        return;
      }
      const done = e.target.closest('[data-done]');
      if (done) {
        e.stopPropagation();
        try {
          const r = await api('/api/todo/update', { id: +done.dataset.done, status: 'done' });
          if (r && r.ok === false) { toast(r.message || '没有保存成功', true); return; }
          toast('已完成'); loadToday(true);
        } catch (err) { showError(err); }
        return;
      }
      const reply = e.target.closest('[data-reply]');
      if (reply) { e.stopPropagation(); openCompose(+reply.dataset.reply); return; }
      const row = e.target.closest('.td-row');
      if (!row) return;
      if (row.dataset.inq) openInquiry(+row.dataset.inq);
      else if (row.dataset.cust) openCustomer(+row.dataset.cust);
    });
    view.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && e.target.classList.contains('td-row')) e.target.click();
    });
  }
})();
