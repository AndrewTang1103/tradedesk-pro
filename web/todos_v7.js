/* 外贸工作台 Pro · 待办与日程引导式聚焦工作流 */
(function () {
  'use strict';

  const st = {
    mode: 'cards', // 'cards' | 'table'
    quick: 'open', // 'open' | 'today' | 'week' | 'done' | 'all'
    advOpen: false,
    digestOpen: false,
    laterOpen: false,
    focusOffset: 0,
    stats: null,
  };

  function ymdOffset(days) {
    const d = new Date();
    d.setDate(d.getDate() + (days || 0));
    return d.toLocaleDateString('sv-SE');
  }

  function daysBetween(aStr, bStr) {
    if (!aStr || !bStr) return 0;
    const a = new Date(aStr.slice(0, 10) + 'T00:00:00');
    const b = new Date(bStr.slice(0, 10) + 'T00:00:00');
    return Math.round((b - a) / 864e5);
  }

  function prioRank(p) {
    return p === 'urgent' ? 0 : p === 'high' ? 1 : p === 'normal' ? 2 : 3;
  }

  function levelRank(lv) {
    return lv === 'A' ? 0 : lv === 'B' ? 1 : 2;
  }

  function sortOpenTasks(list, today) {
    return list.slice().sort((a, b) => {
      const da = (a.due_date || '').slice(0, 10);
      const db = (b.due_date || '').slice(0, 10);
      const oa = da && da < today ? 0 : (da === today ? 1 : 2);
      const ob = db && db < today ? 0 : (db === today ? 1 : 2);
      if (oa !== ob) return oa - ob;
      const pa = prioRank(a.priority), pb = prioRank(b.priority);
      if (pa !== pb) return pa - pb;
      const la = levelRank(a.importance), lb = levelRank(b.importance);
      if (la !== lb) return la - lb;
      return String(da || '9999').localeCompare(String(db || '9999'));
    });
  }

  function updateAdvBadge() {
    const cnt = ['tPriority', 'tLevel', 'tDue']
      .filter((id) => $(id) && $(id).value).length + ($('tStatus') && $('tStatus').value !== 'open' ? 1 : 0);
    const b = $('todoAdvBadge');
    if (b) b.textContent = cnt ? String(cnt) : '';
  }

  function syncQuickTabsUI() {
    const bar = $('todoQuickTabs');
    if (!bar) return;
    bar.querySelectorAll('.v7-pill-btn').forEach((b) => b.classList.toggle('on', b.dataset.tq === st.quick));
    if (window.TDFramework && TDFramework.syncPillGlider) {
      requestAnimationFrame(() => TDFramework.syncPillGlider(bar));
    }
  }

  function applyQuickFilter(key) {
    st.quick = key;
    if (key === 'open') {
      if ($('tStatus')) $('tStatus').value = 'open';
      if ($('tDue')) $('tDue').value = '';
    } else if (key === 'today') {
      if ($('tStatus')) $('tStatus').value = 'open';
      if ($('tDue')) $('tDue').value = 'today';
    } else if (key === 'week') {
      if ($('tStatus')) $('tStatus').value = 'open';
      if ($('tDue')) $('tDue').value = 'week';
    } else if (key === 'done') {
      if ($('tStatus')) $('tStatus').value = 'done';
      if ($('tDue')) $('tDue').value = '';
    } else {
      if ($('tStatus')) $('tStatus').value = '';
      if ($('tDue')) $('tDue').value = '';
    }
    st.focusOffset = 0;
    syncQuickTabsUI();
    loadTodos();
  }

  async function quickUpdateTodo(item, patch, undoMsg) {
    const prev = {};
    Object.keys(patch).forEach((k) => { if (k !== 'id') prev[k] = item[k] || ''; });
    try {
      const r = await api('/api/todo/update', Object.assign({ id: item.id }, patch));
      if (!r.ok) return toast(r.message || '更新失败', true);
      if (typeof refreshTodoBadge === 'function') refreshTodoBadge();
      if (undoMsg && typeof undoToast === 'function') {
        undoToast(undoMsg, Object.assign({ id: item.id }, prev), () => {
          if (typeof refreshTodoBadge === 'function') refreshTodoBadge();
          loadTodos();
        }, '/api/todo/update');
      } else {
        toast(r.message || '已更新');
      }
      loadTodos();
    } catch (e) {
      showError(e);
    }
  }

  function initTodoUI() {
    const view = $('view-todos');
    if (!view || view.dataset.v7TodoReady) return;
    view.dataset.v7TodoReady = '1';

    const qt = $('todoQuickTabs');
    if (qt) {
      qt.onclick = (e) => {
        const b = e.target.closest('[data-tq]');
        if (!b) return;
        applyQuickFilter(b.dataset.tq);
      };
    }

    const vt = $('todoViewTabs');
    if (vt) {
      vt.onclick = (e) => {
        const b = e.target.closest('[data-tmode]');
        if (!b) return;
        st.mode = b.dataset.tmode;
        vt.querySelectorAll('.v7-pill-btn').forEach((x) => x.classList.toggle('on', x === b));
        if ($('todoGuidedBox')) $('todoGuidedBox').hidden = st.mode !== 'cards';
        if ($('todoTableWrap')) $('todoTableWrap').hidden = st.mode !== 'table';
        if (window.TDFramework && TDFramework.syncPillGlider) TDFramework.syncPillGlider(vt);
      };
    }

    const menu = $('todoMoreMenu');
    if (menu) {
      let timer = null;
      const openM = () => { clearTimeout(timer); menu.classList.add('open'); };
      const closeM = () => { clearTimeout(timer); timer = setTimeout(() => menu.classList.remove('open'), 150); };
      menu.addEventListener('mouseenter', openM);
      menu.addEventListener('mouseleave', closeM);
      $('btnTodoMoreTrigger').onclick = (e) => {
        e.stopPropagation();
        menu.classList.toggle('open');
      };
      menu.querySelectorAll('.v7-qm-item').forEach((el) => {
        el.addEventListener('click', () => menu.classList.remove('open'));
      });
    }

    const advBtn = $('btnTodoAdv');
    const advPanel = $('todoAdvPanel');
    if ($('btnTodoGoMonth')) {
      $('btnTodoGoMonth').onclick = () => {
        if (window.TDFramework && TDFramework.openSubView) TDFramework.openSubView('calendar', 'month');
        else { try { localStorage.setItem('td_cal_mode', 'month'); } catch (e) {} if (typeof go === 'function') go('calendar'); }
      };
    }
    if (advBtn && advPanel) {
      advBtn.onclick = () => {
        st.advOpen = !st.advOpen;
        advPanel.classList.toggle('open', st.advOpen);
        advBtn.setAttribute('aria-expanded', String(st.advOpen));
      };
    }
    if ($('btnTodoAdvReset')) {
      $('btnTodoAdvReset').onclick = () => {
        if ($('tQuery')) $('tQuery').value = '';
        if ($('tPriority')) $('tPriority').value = '';
        if ($('tLevel')) $('tLevel').value = '';
        applyQuickFilter('open');
      };
    }

    if ($('btnDigestToggle') && $('todoDigestMask')) {
      $('btnDigestToggle').onclick = () => {
        st.digestOpen = !st.digestOpen;
        $('todoDigestMask').classList.toggle('open', st.digestOpen);
        $('btnDigestToggle').setAttribute('aria-expanded', String(st.digestOpen));
        $('btnDigestToggle').textContent = st.digestOpen ? '收起全文 ▴' : '展开全文 ▾';
      };
    }
    if ($('btnDigestQuickRun')) $('btnDigestQuickRun').onclick = () => $('btnDailyRun') && $('btnDailyRun').click();
    if ($('btnDigestQuickCopy')) $('btnDigestQuickCopy').onclick = () => $('btnCopyDigest') && $('btnCopyDigest').click();

    // 重新绑定到增强后的全局 loadTodos
    if ($('btnTSearch')) $('btnTSearch').onclick = () => loadTodos();
    if ($('tQuery')) $('tQuery').onkeydown = (e) => { if (e.key === 'Enter') loadTodos(); };
    ['tStatus', 'tPriority', 'tLevel', 'tDue'].forEach((id) => {
      if ($(id)) $(id).onchange = () => {
        const s = $('tStatus') ? $('tStatus').value : 'open';
        const d = $('tDue') ? $('tDue').value : '';
        st.quick = s === 'open' && !d ? 'open' : (s === 'open' && d === 'today' ? 'today' : (s === 'open' && d === 'week' ? 'week' : (s === 'done' && !d ? 'done' : 'all')));
        syncQuickTabsUI();
        loadTodos();
      };
    });
  }

  function renderFocusDeck(items, stats) {
    const deck = $('todoFocusDeck');
    if (!deck) return;
    const today = ymdOffset(0);
    const weekEnd = ymdOffset(7);
    const statObj = stats || {};
    const bySt = statObj.by_status || [];
    const openTotal = bySt.filter((x) => x.status === 'open').reduce((a, b) => a + b.n, 0);
    const doneTotal = bySt.filter((x) => x.status === 'done').reduce((a, b) => a + b.n, 0);

    const openList = sortOpenTasks(items.filter((x) => x.status === 'open'), today);
    const overdueList = openList.filter((x) => x.due_date && x.due_date.slice(0, 10) < today);
    const todayList = openList.filter((x) => (x.due_date || '').slice(0, 10) === today);
    const weekList = openList.filter((x) => {
      const dd = (x.due_date || '').slice(0, 10);
      return dd > today && dd <= weekEnd;
    });

    const curIdx = openList.length ? (st.focusOffset % openList.length) : 0;
    const focus = openList[curIdx] || null;

    let heroHtml = '';
    if (focus) {
      const dd = (focus.due_date || '').slice(0, 10);
      const ovDays = dd && dd < today ? daysBetween(dd, today) : 0;
      const badgeCls = ovDays > 0 ? 'danger' : (dd === today ? 'warn' : 'blue');
      const badgeTxt = ovDays > 0
        ? ('最优先焦点 · 已逾期 ' + ovDays + ' 天')
        : (dd === today ? '今日焦点 · 今天到期' : ('优先排期 · ' + (dd || '待安排')));
      heroHtml =
        '<div class="v7-todo-hero' + (ovDays > 0 ? ' is-urgent' : '') + '">' +
          '<div class="v7-th-top">' +
            '<span class="tag ' + badgeCls + '">' + esc(badgeTxt) + '</span>' +
            '<span class="hint">建议先完成这一件 · 共 ' + openList.length + ' 项待处理</span>' +
          '</div>' +
          '<div class="v7-th-title">' + esc(focus.title) + '</div>' +
          '<div class="v7-th-meta">' +
            (focus.customer ? '<b>' + esc(focus.customer) + '</b> · ' : '') +
            esc(focus.summary || focus.subject || '点击立即处理查看详细邮件内容与历史往来') +
          '</div>' +
          '<div class="v7-th-acts">' +
            '<button type="button" class="btn btn-primary" data-tf-open="' + focus.id + '">立即处理 →</button>' +
            '<button type="button" class="btn" data-tf-done="' + focus.id + '">✓ 标记完成</button>' +
            '<button type="button" class="btn" data-tf-defer="' + focus.id + '">顺延一天</button>' +
            (openList.length > 1 ? '<button type="button" class="link" id="btnFocusNext" style="margin-left:auto">换下一条 ›</button>' : '') +
          '</div>' +
        '</div>';
    } else {
      heroHtml =
        '<div class="v7-todo-hero is-calm">' +
          '<div class="v7-th-top"><span class="tag ' + (openTotal > 0 ? 'blue' : 'success') + '">' + (openTotal > 0 ? '正在查看筛选视图' : '今日已清零') + '</span><span class="hint">当前筛选结果中没有未完成待办</span></div>' +
          '<div class="v7-th-title">' + (openTotal > 0 ? ('尚有 ' + openTotal + ' 项待处理事项等你跟进') : '干得漂亮！紧要待办已全部跟进完毕') + '</div>' +
          '<div class="v7-th-meta">' + (openTotal > 0 ? '可一键切回「待处理」队列继续推进客户跟进，或点击下方 KPI 卡片直达逾期事项。' : '可点击「整理今日邮件」扫描最新客户来信，或切换到「全部」回顾历史已完成事项。') + '</div>' +
          '<div class="v7-th-acts">' +
            (openTotal > 0 ? '<button type="button" class="btn btn-primary" data-tkpi-go="open">返回待处理队列 →</button>' : '<button type="button" class="btn btn-primary" id="btnFocusRunDaily">整理今日邮件</button>') +
            '<button type="button" class="btn" id="btnFocusAddNew">+ 新建日程</button>' +
          '</div>' +
        '</div>';
    }

    const kpisHtml =
      '<div class="v7-todo-kpis">' +
        '<button type="button" class="v7-tkpi' + ((statObj.overdue || overdueList.length) ? ' is-warn' : '') + '" data-tkpi-go="today">' +
          '<div class="k">已逾期提醒</div><div class="v">' + (statObj.overdue != null ? statObj.overdue : overdueList.length) + '</div><div class="s">点此聚焦处理</div>' +
        '</button>' +
        '<button type="button" class="v7-tkpi" data-tkpi-go="today">' +
          '<div class="k">今日到期日程</div><div class="v">' + todayList.length + '</div><div class="s">今天内完成更佳</div>' +
        '</button>' +
        '<button type="button" class="v7-tkpi" data-tkpi-go="week">' +
          '<div class="k">未来 7 天排期</div><div class="v">' + weekList.length + '</div><div class="s">提前备料与报价</div>' +
        '</button>' +
        '<button type="button" class="v7-tkpi" data-tkpi-go="done">' +
          '<div class="k">总待办 / 已完成</div><div class="v">' + openTotal + ' <small>/ ' + doneTotal + '</small></div><div class="s">今日新增 ' + (statObj.today_created || 0) + ' 条</div>' +
        '</button>' +
      '</div>';

    deck.innerHTML = '<div class="v7-todo-deck">' + heroHtml + kpisHtml + '</div>';

    deck.onclick = (e) => {
      if (e.target.id === 'btnFocusNext') { st.focusOffset++; renderFocusDeck(items, stats); return; }
      if (e.target.id === 'btnFocusRunDaily') { $('btnDailyRun') && $('btnDailyRun').click(); return; }
      if (e.target.id === 'btnFocusAddNew') { $('btnAddTodo') && $('btnAddTodo').click(); return; }
      const goBtn = e.target.closest('[data-tkpi-go]');
      if (goBtn) { applyQuickFilter(goBtn.dataset.tkpiGo); return; }
      const op = e.target.closest('[data-tf-open]');
      if (op && typeof openTodo === 'function') { openTodo(+op.dataset.tfOpen); return; }
      const dn = e.target.closest('[data-tf-done]');
      if (dn) {
        const it = items.find((x) => x.id === +dn.dataset.tfDone);
        if (it) quickUpdateTodo(it, { status: 'done' }, '已完成「' + it.title.slice(0, 18) + '」');
        return;
      }
      const df = e.target.closest('[data-tf-defer]');
      if (df) {
        const it = items.find((x) => x.id === +df.dataset.tfDefer);
        if (it) {
          const nextD = ymdOffset(1);
          quickUpdateTodo(it, { due_date: nextD }, '已将「' + it.title.slice(0, 16) + '」顺延至 ' + nextD);
        }
      }
    };
  }

  function buildTaskCard(r, bucketKey, today) {
    const dd = (r.due_date || '').slice(0, 10);
    const ov = r.status === 'open' && dd && dd < today ? daysBetween(dd, today) : 0;
    const isDone = r.status === 'done';
    const isIgn = r.status === 'ignored';
    const dueTxt = ov > 0 ? ('逾期 ' + ov + ' 天') : (dd === today ? '今天到期' : (dd || '待定日期'));
    const dueCls = ov > 0 ? 'due-t' : '';
    return '<article class="v7-todo-card v7-reveal is-' + bucketKey + (isDone ? ' is-done' : '') + '" data-tcard="' + r.id + '">' +
      '<button type="button" class="v7-td-chk' + (isDone ? ' on' : '') + '" data-tchk="' + r.id + '" title="' + (isDone ? '重新打开' : '一键完成') + '" aria-label="' + (isDone ? '重新打开任务' : '标记任务已完成') + '">' + (isDone ? '✓' : '') + '</button>' +
      '<div class="v7-tc-body">' +
        '<div class="v7-tc-row1">' +
          '<b class="v7-tc-title">' + esc(r.title) + '</b>' +
          '<div class="v7-tc-tags">' +
            (r.status !== 'open' ? tagTodoStatus(r.status) : '') +
            tagPrio(r.priority) +
            tagLevel(r.importance) +
          '</div>' +
        '</div>' +
        (r.summary || r.detail ? '<div class="v7-tc-sum">' + esc(r.summary || String(r.detail || '').slice(0, 120)) + '</div>' : '') +
        '<div class="v7-tc-meta">' +
          (r.customer ? (r.customer_id
            ? '<button type="button" class="link v7-tc-cust" data-tcust="' + r.customer_id + '">' + esc(r.customer) + '</button>'
            : '<span>' + esc(r.customer) + '</span>') : '') +
          '<span class="' + dueCls + '">' + esc(dueTxt) + '</span>' +
          (r.att_count ? '<span>附件 ' + r.att_count + '</span>' : '') +
          '<span class="hint">' + (r.auto ? '邮件自动' : '手动日程') + '</span>' +
        '</div>' +
      '</div>' +
      '<div class="v7-card-acts">' +
        '<button type="button" class="btn btn-sm btn-primary" data-topen="' + r.id + '">处理</button>' +
        (r.status === 'open'
          ? '<button type="button" class="btn btn-sm" data-tdefer="' + r.id + '">顺延</button><button type="button" class="btn btn-sm" data-tign="' + r.id + '">忽略</button>'
          : '<button type="button" class="btn btn-sm" data-treopen="' + r.id + '">' + (isIgn ? '恢复' : '重开') + '</button>') +
      '</div>' +
    '</article>';
  }

  function renderGuidedBuckets(items) {
    const box = $('todoGuidedBox');
    if (!box) return;
    if (!items || !items.length) {
      box.innerHTML = '<div class="panel"><div class="td-empty"><b>当前筛选下没有待办事项</b>可点顶部「+ 手动待办」新建，或点「整理与导出 ▾ → 立即整理今日邮件」扫描客户来信。</div></div>';
      return;
    }

    const today = ymdOffset(0);
    const weekEnd = ymdOffset(7);
    const showStatus = ($('tStatus') || {}).value || '';

    if (showStatus === 'done' || showStatus === 'ignored') {
      box.innerHTML =
        '<div class="v7-todo-bucket is-later">' +
          '<div class="v7-tb-head"><div class="v7-tb-title"><i style="background:var(--muted)"></i><b>' + (showStatus === 'done' ? '已完成记录' : '已忽略记录') + '</b><span class="tag neutral">' + items.length + ' 项</span></div></div>' +
          '<div class="v7-todo-list">' + items.map((r) => buildTaskCard(r, 'later', today)).join('') + '</div>' +
        '</div>';
    } else {
      const bOverdue = [];
      const bToday = [];
      const bWeek = [];
      const bLater = [];
      const bClosed = [];

      items.forEach((r) => {
        if (r.status !== 'open') { bClosed.push(r); return; }
        const dd = (r.due_date || '').slice(0, 10);
        if (dd && dd < today) bOverdue.push(r);
        else if (dd === today) bToday.push(r);
        else if (dd > today && dd <= weekEnd) bWeek.push(r);
        else bLater.push(r);
      });

      const sections = [
        { key: 'overdue', title: '1. 立即处理 · 已逾期', color: '#dc2626', desc: '建议最先回应，避免客户久等流失', list: sortOpenTasks(bOverdue, today) },
        { key: 'today', title: '2. 今日日程 · 今天到期', color: '#0071e3', desc: '今天收工前完成', list: sortOpenTasks(bToday, today) },
        { key: 'week', title: '3. 近期排期 · 未来 7 天', color: '#0891b2', desc: '可先准备报价表或样品资料', list: sortOpenTasks(bWeek, today) },
        { key: 'later', title: '4. 后续排期 / 待定日程', color: '#64748b', desc: '7 天之后或尚未设定具体日期', list: sortOpenTasks(bLater, today), fold: (bOverdue.length + bToday.length + bWeek.length) > 0 && bLater.length > 6 },
      ];
      if (bClosed.length) {
        sections.push({ key: 'done', title: '已处理 / 已忽略记录', color: '#9ca3af', desc: '保留供追溯', list: bClosed, fold: true });
      }

      box.innerHTML = sections.filter((s) => s.list.length > 0).map((s) => {
        const listHtml = '<div class="v7-todo-list">' + s.list.map((r) => buildTaskCard(r, s.key, today)).join('') + '</div>';
        if (s.fold) {
          return '<div class="v7-todo-bucket is-' + s.key + '">' +
            '<div class="v7-tb-head">' +
              '<div class="v7-tb-title"><i style="background:' + s.color + '"></i><b>' + esc(s.title) + '</b><span class="tag neutral">' + s.list.length + ' 项</span><span class="hint">' + esc(s.desc) + '</span></div>' +
              '<button type="button" class="btn btn-sm" data-tfold="' + s.key + '">' + (st.laterOpen ? '收起列表 ▴' : '展开全部 (' + s.list.length + ') ▾') + '</button>' +
            '</div>' +
            '<div class="v7-mask-panel' + (st.laterOpen ? ' open' : '') + '" id="todoFold_' + s.key + '"><div class="v7-mask-inner">' + listHtml + '</div></div>' +
          '</div>';
        }
        return '<div class="v7-todo-bucket is-' + s.key + '">' +
          '<div class="v7-tb-head"><div class="v7-tb-title"><i style="background:' + s.color + '"></i><b>' + esc(s.title) + '</b><span class="tag neutral">' + s.list.length + ' 项</span><span class="hint">' + esc(s.desc) + '</span></div></div>' +
          listHtml +
        '</div>';
      }).join('');
    }

    box.onclick = (e) => {
      const fbtn = e.target.closest('[data-tfold]');
      if (fbtn) {
        st.laterOpen = !st.laterOpen;
        const p = $('todoFold_' + fbtn.dataset.tfold);
        if (p) p.classList.toggle('open', st.laterOpen);
        fbtn.textContent = st.laterOpen ? '收起列表 ▴' : '展开全部 ▾';
        return;
      }
      const cbtn = e.target.closest('[data-tcust]');
      if (cbtn) {
        e.stopPropagation();
        if (typeof openCustomer === 'function') openCustomer(+cbtn.dataset.tcust);
        return;
      }
      const chk = e.target.closest('[data-tchk]');
      if (chk) {
        e.stopPropagation();
        const it = items.find((x) => x.id === +chk.dataset.tchk);
        if (it) {
          const nextS = it.status === 'done' ? 'open' : 'done';
          quickUpdateTodo(it, { status: nextS }, nextS === 'done' ? '已完成「' + it.title.slice(0, 18) + '」' : '已重新打开待办');
        }
        return;
      }
      const df = e.target.closest('[data-tdefer]');
      if (df) {
        e.stopPropagation();
        const it = items.find((x) => x.id === +df.dataset.tdefer);
        if (it) {
          const nextD = ymdOffset(1);
          quickUpdateTodo(it, { due_date: nextD }, '已将到期日顺延至 ' + nextD);
        }
        return;
      }
      const ign = e.target.closest('[data-tign]');
      if (ign) {
        e.stopPropagation();
        const it = items.find((x) => x.id === +ign.dataset.tign);
        if (it) quickUpdateTodo(it, { status: 'ignored' }, '已忽略「' + it.title.slice(0, 16) + '」');
        return;
      }
      const rop = e.target.closest('[data-treopen]');
      if (rop) {
        e.stopPropagation();
        const it = items.find((x) => x.id === +rop.dataset.treopen);
        if (it) quickUpdateTodo(it, { status: 'open' }, '已恢复待办');
        return;
      }
      const op = e.target.closest('[data-topen]');
      const card = e.target.closest('[data-tcard]');
      const tid = +(op ? op.dataset.topen : card ? card.dataset.tcard : 0);
      if (tid > 0 && typeof openTodo === 'function') openTodo(tid);
    };

    if (window.TDFramework && TDFramework.observeReveals) {
      TDFramework.observeReveals(box);
    }
  }

  if (typeof window.loadTodos === 'function') {
    const _prevLoadTodos = window.loadTodos;
    window.loadTodos = loadTodos = async function () {
      initTodoUI();
      updateAdvBadge();
      const [, statsRes] = await Promise.all([
        _prevLoadTodos(),
        api('/api/todo/stats').catch(() => null),
      ]);
      if (statsRes) st.stats = statsRes;
      const items = (typeof S !== 'undefined' && S.todoItems) ? S.todoItems : [];
      renderFocusDeck(items, st.stats);
      renderGuidedBuckets(items);
      syncQuickTabsUI();
      if (window.TDFramework) {
        requestAnimationFrame(() => {
          if (TDFramework.syncPillGlider && $('todoViewTabs')) TDFramework.syncPillGlider($('todoViewTabs'));
          if (TDFramework.animateNumbers && $('todoFocusDeck')) TDFramework.animateNumbers($('todoFocusDeck'), '.v');
        });
      }
    };
  }

  /* ============================================================================
     待办详情抽屉（信息分层 + 一键完成 + 折叠原始正文）
     ============================================================================ */
  function makeDrawerFold(title, subtitle) {
    const wrap = document.createElement('div');
    wrap.className = 'v7-c360-fold';
    wrap.innerHTML =
      '<button type="button" class="v7-fold-head" aria-expanded="false">' +
        '<div><b>' + esc(title) + '</b><span>' + esc(subtitle) + '</span></div>' +
        '<span class="v7-fold-arrow">展开 ▾</span>' +
      '</button>' +
      '<div class="v7-mask-panel"><div class="v7-mask-inner v7-fold-body"></div></div>';
    const btn = wrap.querySelector('.v7-fold-head');
    const panel = wrap.querySelector('.v7-mask-panel');
    const arrow = wrap.querySelector('.v7-fold-arrow');
    btn.onclick = () => {
      const on = panel.classList.toggle('open');
      btn.setAttribute('aria-expanded', String(on));
      arrow.textContent = on ? '收起 ▴' : '展开 ▾';
    };
    return { wrap, body: wrap.querySelector('.v7-fold-body') };
  }

  if (typeof window.openTodo === 'function') {
    const _prevOpenTodo = window.openTodo;
    window.openTodo = openTodo = async function (id) {
      await _prevOpenTodo(id);
      const body = $('drawerBody');
      if (!body || !$('tdSave')) return;

      const item = ((typeof S !== 'undefined' && S.todoItems) || []).find((x) => String(x.id) === String(id));
      const nodes = Array.from(body.childNodes).filter((n) => n.nodeType === 1);
      if (!nodes.length) return;

      const titleEl = body.querySelector('.detail-title');
      const tagsEl = titleEl ? titleEl.nextElementSibling : null;
      const metaGrid = body.querySelector('.meta-grid');
      const mailBtn = $('tdMail');
      const custBtn = $('tdCust');
      const delBtn = $('tdDel');
      const filtersBar = body.querySelector('.filters');
      const notesField = $('tdNotes') ? $('tdNotes').closest('label.field') : null;
      const rawPre = body.querySelector('pre.digest-pre');

      const summaryNodes = [];
      let inSummary = false;
      nodes.forEach((n) => {
        if (n.classList.contains('sec-title')) {
          const t = n.textContent || '';
          inSummary = t.includes('简述') || t.includes('要点');
        }
        if (inSummary) summaryNodes.push(n);
      });

      const shell = document.createElement('div');
      shell.className = 'v7-c360-shell';

      const hero = document.createElement('div');
      hero.className = 'v7-c360-hero';
      if (titleEl) { titleEl.classList.add('v7-c360-hname'); hero.appendChild(titleEl); }
      if (tagsEl) { tagsEl.style.marginTop = '8px'; hero.appendChild(tagsEl); }

      const hActs = document.createElement('div');
      hActs.className = 'v7-c360-hacts';
      hActs.style.marginTop = '12px';
      const quickDone = document.createElement('button');
      quickDone.type = 'button';
      quickDone.className = 'btn btn-sm btn-primary';
      const isDone = item && item.status === 'done';
      quickDone.textContent = isDone ? '重新打开待办' : '✓ 一键完成';
      quickDone.onclick = () => {
        if ($('tdStatus')) $('tdStatus').value = isDone ? 'open' : 'done';
        $('tdSave').click();
      };
      hActs.appendChild(quickDone);
      if (custBtn) hActs.appendChild(custBtn);
      if (mailBtn) hActs.appendChild(mailBtn);
      if (delBtn) hActs.appendChild(delBtn);
      hero.appendChild(hActs);

      const secSum = document.createElement('div');
      secSum.className = 'v7-c360-sec';
      summaryNodes.forEach((n) => secSum.appendChild(n));

      const secEdit = document.createElement('div');
      secEdit.className = 'v7-c360-sec';
      const editTitle = document.createElement('div');
      editTitle.className = 'sec-title';
      editTitle.style.marginTop = '0';
      editTitle.textContent = '调度状态与处理备注';
      secEdit.appendChild(editTitle);
      if (filtersBar) secEdit.appendChild(filtersBar);
      if (notesField) secEdit.appendChild(notesField);

      shell.appendChild(hero);
      if (secSum.childElementCount) shell.appendChild(secSum);
      shell.appendChild(secEdit);

      if (metaGrid) {
        const foldMeta = makeDrawerFold('任务元信息与生成批次', '查看客户邮箱、生成时间与附件数量');
        foldMeta.body.appendChild(metaGrid);
        shell.appendChild(foldMeta.wrap);
      }
      if (rawPre) {
        const foldRaw = makeDrawerFold('原始完整邮件 / 正文内容', '点击展开查看完整沟通文本');
        foldRaw.body.appendChild(rawPre);
        shell.appendChild(foldRaw.wrap);
      }

      body.innerHTML = '';
      body.appendChild(shell);
    };
  }
})();
