/* v5.0 第三批：周历、便签、网站导航、客户分类与自定义字段、深色主题、新手引导。 */
(function () {
  'use strict';
  const post = (p, b) => api(p, b || {});
  const say = (r, okMsg) => { if (r && r.ok === false) { toast(r.message || '没有保存成功', true); return false; } if (okMsg || (r && r.message)) toast(okMsg || r.message); return true; };
  const store = { get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }, set(k, v) { try { localStorage.setItem(k, v); } catch (e) {} } };

  Object.assign(TITLES, {
    calendar: ['日程日历', '周历 / 月历自由切换 · 待办、拜访、跟进、应收款和船期'],
    notes: ['便签', '随手记：电话里说的、临时想到的'],
    links: ['网站导航', '常用的查询网站，点开即用'],
    custom: ['分类与字段', '按自己的习惯给客户分类、加字段'],
  });
  const _loadView = loadView;
  loadView = function (v) {
    if (v === 'calendar') return loadCalendar();
    if (v === 'notes') return loadNotes();
    if (v === 'links') return loadLinks();
    if (v === 'custom') return loadCustom();
    return _loadView(v);
  };

  /* ================= 日程日历（EventCalendar 月历 / 周历 / 清单 + 拖拽改期） ================= */
  let calMode = (() => {
    const saved = store.get('td_cal_mode');
    return (saved === 'week' || saved === 'list' || saved === 'month') ? saved : 'month';
  })();
  let calFilter = 'all';
  let weekStart = '';
  let monthKey = '';
  let lastCalData = null;
  let lastCalQuery = '';
  let ecInst = null;
  let ecBusy = false;
  const TYPE = {
    todo: ['待办', 'k-todo'],
    visit: ['拜访', 'k-visit'],
    follow: ['跟进', 'k-follow'],
    pay: ['应收', 'k-pay'],
    ship: ['船期', 'k-ship'],
  };
  const EC_VIEWS = {
    month: 'dayGridMonth',
    week: 'dayGridWeek',
    list: 'listMonth',
  };

  function toYmd(dt) {
    if (!dt) return '';
    if (typeof dt === 'string') return dt.slice(0, 10);
    return dt.getFullYear() + '-' + String(dt.getMonth() + 1).padStart(2, '0') + '-' + String(dt.getDate()).padStart(2, '0');
  }

  function handleCalItemClick(t, id, custId) {
    if (t === 'follow' || (t === 'todo' && custId) || (t === 'visit' && custId)) {
      openCustomer(+custId || +id);
    } else if (t === 'visit') {
      go('visits');
    } else if (t === 'todo') {
      openTodo ? openTodo(+id) : go('todos');
    } else {
      go('payments');
      setTimeout(() => selectPayProject(+id), 400);
    }
  }

  function updateCalMetaUI(data) {
    const meta = $('calMetaText');
    if (!meta || !data) return;
    const total = Number(data.total || 0);
    const over = Number(data.overdue_before || 0);
    meta.innerHTML = '当前时段共 <b>' + total + '</b> 项日程' +
      (over ? ' · 另有 <a href="#" data-goto="todos">' + over + ' 条更早待办已过期</a>' : '');
  }

  async function syncCalDataForDrawer() {
    if (lastCalQuery) {
      try { lastCalData = await api(lastCalQuery); updateCalMetaUI(lastCalData); } catch (e) {}
    }
  }

  function openDayDrawer(dateStr, focusAdd) {
    const day = ((lastCalData && lastCalData.days) || []).find((x) => x.date === dateStr) || { date: dateStr, weekday: '', items: [] };
    const dtLabel = +dateStr.slice(0, 4) + '年' + +dateStr.slice(5, 7) + '月' + +dateStr.slice(8, 10) + '日';
    $('drawerTitle').textContent = dtLabel + (day.weekday ? ' · ' + day.weekday : '');
    $('drawerFoot').hidden = true;
    $('drawer').classList.remove('v7-drawer-wide');
    const itemsHtml = (day.items || []).length
      ? '<div class="cal-day-list">' + day.items.map((x) =>
          '<div class="cal-item ' + (TYPE[x.type] || TYPE.todo)[1] + (x.done ? ' done' : '') + '" data-dctype="' + esc(x.type) + '" data-dcid="' + x.id + '" data-dccust="' + (x.customer_id || '') + '">' +
            (x.type === 'todo' ? '<input type="checkbox" data-tododone="' + x.id + '"' + (x.done ? ' checked' : '') + ' title="标记完成" aria-label="标记完成">' : '') +
            '<div style="flex:1;min-width:0"><div class="cal-t">' + (x.urgent && !x.done ? '<span class="cal-urgent">急</span>' : '') +
              '<span class="tag neutral" style="margin-right:6px">' + esc((TYPE[x.type] || TYPE.todo)[0]) + '</span>' + esc(x.title) + '</div>' +
              (x.sub ? '<div class="cal-s">' + esc(x.sub) + '</div>' : '') +
            '</div>' +
          '</div>'
        ).join('') + '</div>'
      : '<div class="td-empty" style="padding:20px 12px"><b>这一天暂无日程安排</b>直接在下方输入标题，即可快速记入当天的待办事项。</div>';

    $('drawerBody').innerHTML =
      '<div class="v7-c360-shell">' +
        '<div class="v7-c360-hero">' +
          '<div class="v7-c360-hrow">' +
            '<div><div class="v7-c360-hname">' + esc(dtLabel) + '</div>' +
            '<div class="hint">共 ' + (day.items || []).length + ' 项日程（点击任意项直达详情）</div></div>' +
            '<button type="button" class="btn btn-sm" id="btnCalJumpWeek">切到该周周历 →</button>' +
          '</div>' +
        '</div>' +
        '<div class="v7-c360-sec">' + itemsHtml + '</div>' +
        '<div class="v7-c360-sec">' +
          '<form id="calDayAddForm" class="filters" style="margin:0">' +
            '<input class="input" id="calDayAddInp" placeholder="新增 ' + esc(dateStr) + ' 待办事项…" maxlength="120" style="flex:1">' +
            '<button type="submit" class="btn btn-primary btn-sm">+ 添加到这一天</button>' +
          '</form>' +
        '</div>' +
      '</div>';

    $('drawer').classList.add('show');
    $('drawerMask').classList.add('show');
    document.body.classList.add('drawer-overlay');
    if (focusAdd && $('calDayAddInp')) $('calDayAddInp').focus();

    $('btnCalJumpWeek').onclick = () => {
      calMode = 'week';
      weekStart = dateStr;
      store.set('td_cal_mode', 'week');
      if (typeof closeDrawer === 'function') closeDrawer();
      if (ecInst) ecInst.setOption('date', dateStr);
      loadCalendar();
    };
    $('drawerBody').onclick = async (ev) => {
      const cb = ev.target.closest('[data-tododone]');
      if (cb) {
        ev.stopPropagation();
        try { say(await post('/api/todo/update', { id: +cb.dataset.tododone, status: cb.checked ? 'done' : 'open' })); } catch (err) { showError(err); }
        await loadCalendar();
        await syncCalDataForDrawer();
        openDayDrawer(dateStr, false);
        return;
      }
      const row = ev.target.closest('[data-dctype]');
      if (row) {
        if (typeof closeDrawer === 'function') closeDrawer();
        handleCalItemClick(row.dataset.dctype, row.dataset.dcid, row.dataset.dccust);
      }
    };
    $('calDayAddForm').onsubmit = async (ev) => {
      ev.preventDefault();
      const val = ($('calDayAddInp') || {}).value.trim();
      if (!val) return;
      const r = await post('/api/todo/add', { title: val, due_date: dateStr, kind: 'task', priority: 'normal' });
      if (say(r, '已添加到 ' + dateStr)) {
        await loadCalendar();
        await syncCalDataForDrawer();
        openDayDrawer(dateStr, false);
      }
    };
  }

  function ensureCalendarShell() {
    const box = $('wsCalendar');
    if (!box) return null;
    if (!$('wsCalToolbar')) {
      const modeTabs =
        '<div class="v7-pill-tabs v7-cal-modes" id="calModeTabs" role="tablist">' +
          '<span class="v7-pill-glider" aria-hidden="true"></span>' +
          '<button type="button" class="v7-pill-btn" data-cal-mode="month">月历</button>' +
          '<button type="button" class="v7-pill-btn" data-cal-mode="week">周历</button>' +
          '<button type="button" class="v7-pill-btn" data-cal-mode="list">日程清单</button>' +
        '</div>';
      const filterChips =
        '<div class="v7-cal-filters" id="calFilterChips">' +
          '<button type="button" class="v7-cal-chip on" data-cal-type="all">全部</button>' +
          Object.entries(TYPE).map(([k, info]) =>
            '<button type="button" class="v7-cal-chip" data-cal-type="' + k + '"><i class="' + info[1] + '"></i>' + info[0] + '</button>'
          ).join('') +
        '</div>';
      box.innerHTML =
        '<div class="v7-cal-bar" id="wsCalToolbar">' +
          '<div class="v7-cal-bar-l">' + modeTabs + filterChips + '</div>' +
          '<div class="v7-cal-bar-r">' +
            '<span class="hint" id="calMetaText">加载日程中…</span>' +
            '<span class="hint v7-cal-drag-hint">提示：可直接拖拽待办 / 拜访 / 跟进改期</span>' +
            '<button type="button" class="btn btn-primary btn-sm" id="btnCalAddToday">+ 新增待办</button>' +
          '</div>' +
        '</div>' +
        '<div class="v7-cal-engine" id="wsCalEngine"></div>' +
        '<div id="wsCalFallback" hidden></div>';
    }
    $('wsCalToolbar').querySelectorAll('[data-cal-mode]').forEach((b) => {
      b.classList.toggle('on', b.dataset.calMode === calMode);
    });
    $('wsCalToolbar').querySelectorAll('[data-cal-type]').forEach((b) => {
      b.classList.toggle('on', b.dataset.calType === calFilter);
    });
    if (window.TDFramework && TDFramework.syncPillGlider && $('calModeTabs')) {
      requestAnimationFrame(() => TDFramework.syncPillGlider($('calModeTabs')));
    }
    return $('wsCalEngine');
  }

  async function renderFallbackCalendar() {
    const fb = $('wsCalFallback');
    if (!fb) return;
    fb.hidden = false;
    if ($('wsCalEngine')) $('wsCalEngine').hidden = true;
    let d;
    const isMonth = calMode === 'month';
    try {
      d = await api(isMonth
        ? ('/api/ws/month' + (monthKey ? '?month=' + encodeURIComponent(monthKey) : ''))
        : ('/api/ws/week' + (weekStart ? '?start=' + encodeURIComponent(weekStart) : '')));
    } catch (e) { return showError(e); }
    lastCalData = d;
    if (isMonth) monthKey = d.month;
    else weekStart = d.start;
    updateCalMetaUI(d);
    const md = (s) => +s.slice(5, 7) + '月' + +s.slice(8, 10) + '日';
    const navBtns = isMonth
      ? '<div class="cal-nav"><button type="button" class="btn btn-sm" data-mo="' + esc(d.prev) + '">‹ 上个月</button>' +
        '<button type="button" class="btn btn-sm" data-mo=""' + (d.this_month ? ' disabled' : '') + '>回到本月</button>' +
        '<button type="button" class="btn btn-sm" data-mo="' + esc(d.next) + '">下个月 ›</button></div>'
      : '<div class="cal-nav"><button type="button" class="btn btn-sm" data-wk="' + esc(d.prev) + '">‹ 上一周</button>' +
        '<button type="button" class="btn btn-sm" data-wk=""' + (d.this_week ? ' disabled' : '') + '>回到本周</button>' +
        '<button type="button" class="btn btn-sm" data-wk="' + esc(d.next) + '">下一周 ›</button></div>';
    const rangeTxt = isMonth ? esc(d.label) : (md(d.start) + ' – ' + md(d.end));
    const headHtml = '<div class="cal-head">' + navBtns + '<div class="cal-range">' + rangeTxt + '</div></div>';
    let bodyHtml = '';
    if (isMonth) {
      const wdHeads = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'].map((w) => '<div>' + w + '</div>').join('');
      bodyHtml = '<div class="cal-month-wrap"><div class="cal-mhead">' + wdHeads + '</div><div class="cal-month-grid">' +
        d.days.map((day) => {
          const list = (day.items || []).filter((x) => calFilter === 'all' || x.type === calFilter);
          const shown = list.slice(0, 3);
          const extra = list.length - shown.length;
          return '<div class="cal-mday' + (day.is_today ? ' today' : '') + (day.past ? ' past' : '') + (!day.in_month ? ' out' : '') + '" data-mday="' + day.date + '">' +
            '<div class="cal-mdh"><span class="cal-mnum">' + day.day_num + (day.is_today ? ' <em>今</em>' : '') + '</span>' +
            '<button type="button" class="cal-madd" data-madd="' + day.date + '" title="在 ' + day.date + ' 新增待办" aria-label="在 ' + day.date + ' 新增待办">+</button></div>' +
            shown.map((x) => '<div class="cal-mpill ' + (TYPE[x.type] || TYPE.todo)[1] + (x.done ? ' done' : '') + '">' + (x.urgent && !x.done ? '<span class="cal-urgent">急</span>' : '') + esc(x.title) + '</div>').join('') +
            (extra > 0 ? '<div class="cal-mmore">+ 还有 ' + extra + ' 项</div>' : '') + '</div>';
        }).join('') + '</div></div>';
    } else {
      bodyHtml = '<div class="cal-grid">' + d.days.map((day) => {
        const list = (day.items || []).filter((x) => calFilter === 'all' || x.type === calFilter);
        return '<div class="cal-day' + (day.is_today ? ' today' : '') + (day.past ? ' past' : '') + '"><div class="cal-dh"><b>' + day.weekday + '</b><span>' + (+day.date.slice(8)) + '</span>' + (day.is_today ? '<em>今天</em>' : '') + '</div>' +
          '<div class="cal-items">' + (list.map((x) =>
            '<div class="cal-item ' + (TYPE[x.type] || TYPE.todo)[1] + (x.done ? ' done' : '') + '" tabindex="0" data-ct="' + x.type + '" data-id="' + x.id + '" data-cust="' + (x.customer_id || '') + '">' +
            (x.type === 'todo' ? '<input type="checkbox" data-tododone="' + x.id + '"' + (x.done ? ' checked' : '') + ' title="标记完成" aria-label="标记完成">' : '') +
            '<div><div class="cal-t">' + (x.urgent && !x.done ? '<span class="cal-urgent">急</span>' : '') + esc(x.title) + '</div>' + (x.sub ? '<div class="cal-s">' + esc(x.sub) + '</div>' : '') + '</div></div>').join('') || '<div class="cal-none">—</div>') + '</div>' +
          '<input class="cal-add" data-add="' + day.date + '" placeholder="＋ 加一件事，回车保存" aria-label="' + day.date + ' 新增待办" maxlength="120"></div>';
      }).join('') + '</div>';
    }
    fb.innerHTML = headHtml + bodyHtml;
  }

  async function loadCalendar() {
    const engineHost = ensureCalendarShell();
    if (!engineHost) return;
    if (document.documentElement.getAttribute('data-theme') === 'dark') {
      engineHost.classList.add('ec-dark');
    } else {
      engineHost.classList.remove('ec-dark');
    }

    if (!window.EventCalendar || typeof window.EventCalendar.create !== 'function') {
      return renderFallbackCalendar();
    }
    engineHost.hidden = false;
    if ($('wsCalFallback')) $('wsCalFallback').hidden = true;

    const targetView = EC_VIEWS[calMode] || 'dayGridMonth';
    if (!ecInst || !engineHost.querySelector('.ec')) {
      engineHost.innerHTML = '';
      ecInst = window.EventCalendar.create(engineHost, {
        view: targetView,
        firstDay: 1,
        locale: 'zh-CN',
        height: 'auto',
        dayMaxEvents: 3,
        lazyFetching: false,
        editable: true,
        eventDurationEditable: false,
        headerToolbar: { start: 'prev,next today', center: 'title', end: '' },
        buttonText: {
          today: '回到今天',
          dayGridMonth: '月历',
          dayGridWeek: '周历',
          listMonth: '日程清单',
        },
        noEventsContent: '本月暂无符合筛选条件的日程安排',
        moreLinkContent: (arg) => '+ 还有 ' + arg.num + ' 项',
        eventSources: [{
          events: async (fetchInfo) => {
            const s0 = toYmd(fetchInfo.startStr || fetchInfo.start);
            const s1 = toYmd(fetchInfo.endStr || fetchInfo.end);
            lastCalQuery = '/api/ws/calendar?start=' + encodeURIComponent(s0) + '&end=' + encodeURIComponent(s1);
            const d = await api(lastCalQuery);
            lastCalData = d;
            updateCalMetaUI(d);
            return (d.events || [])
              .filter((ev) => calFilter === 'all' || ev.type === calFilter)
              .map((ev) => ({
                id: ev.id,
                title: (ev.urgent && !ev.done ? '[急] ' : '') + ev.title + (ev.sub ? ' · ' + ev.sub : ''),
                start: ev.date,
                end: ev.date,
                allDay: true,
                startEditable: !!ev.movable,
                durationEditable: false,
                classNames: ['v7-ec-ev', 'k-' + ev.type, ev.done ? 'is-done' : '', ev.movable ? 'is-movable' : ''].filter(Boolean),
                extendedProps: ev,
              }));
          },
        }],
        dateClick: (info) => {
          const dt = toYmd(info.dateStr || info.date);
          if (dt) openDayDrawer(dt, false);
        },
        eventClick: (info) => {
          const p = (info.event && info.event.extendedProps) || {};
          if (p.type) handleCalItemClick(p.type, p.raw_id, p.customer_id);
        },
        eventDrop: async (info) => {
          if (ecBusy) { info.revert(); return; }
          const p = (info.event && info.event.extendedProps) || {};
          const newDate = toYmd(info.event.start);
          if (!p.movable || !newDate) {
            info.revert();
            toast('此日程类型不支持直接拖拽改期', true);
            return;
          }
          ecBusy = true;
          try {
            const r = await post('/api/ws/calendar/reschedule', { type: p.type, id: p.raw_id, date: newDate });
            if (!r || !r.ok) {
              info.revert();
              toast((r && r.message) || '改期失败', true);
              return;
            }
            toast(r.message || ('已调整日期至 ' + newDate));
            if (typeof loadTodoBadge === 'function') loadTodoBadge();
            ecInst.refetchEvents();
          } catch (err) {
            info.revert();
            showError(err);
          } finally {
            ecBusy = false;
          }
        },
      });
    } else {
      if (ecInst.getOption('view') !== targetView) ecInst.setOption('view', targetView);
      if (weekStart && calMode === 'week') ecInst.setOption('date', weekStart);
      ecInst.refetchEvents();
    }
  }

  $('wsCalendar').addEventListener('click', async (e) => {
    const modeBtn = e.target.closest('[data-cal-mode]');
    if (modeBtn) {
      calMode = (modeBtn.dataset.calMode === 'week' || modeBtn.dataset.calMode === 'list') ? modeBtn.dataset.calMode : 'month';
      store.set('td_cal_mode', calMode);
      return loadCalendar();
    }
    const typeChip = e.target.closest('[data-cal-type]');
    if (typeChip) {
      calFilter = typeChip.dataset.calType || 'all';
      return loadCalendar();
    }
    if (e.target.id === 'btnCalAddToday') {
      return openDayDrawer(toYmd(new Date()), true);
    }
    const wk = e.target.closest('[data-wk]');
    if (wk) { weekStart = wk.dataset.wk; return loadCalendar(); }
    const mo = e.target.closest('[data-mo]');
    if (mo) { monthKey = mo.dataset.mo; return loadCalendar(); }
    const cb = e.target.closest('[data-tododone]');
    if (cb) {
      e.stopPropagation();
      try { say(await post('/api/todo/update', { id: +cb.dataset.tododone, status: cb.checked ? 'done' : 'open' })); } catch (err) { showError(err); }
      return loadCalendar();
    }
    const madd = e.target.closest('[data-madd]');
    if (madd) {
      e.stopPropagation();
      return openDayDrawer(madd.dataset.madd, true);
    }
    const mday = e.target.closest('[data-mday]');
    if (mday) {
      return openDayDrawer(mday.dataset.mday, false);
    }
    const it = e.target.closest('.cal-item'); if (!it) return;
    handleCalItemClick(it.dataset.ct, it.dataset.id, it.dataset.cust);
  });
  $('wsCalendar').addEventListener('keydown', async (e) => {
    const inp = e.target.closest('.cal-add');
    if (!inp || e.key !== 'Enter' || !inp.value.trim()) return;
    try { if (say(await post('/api/todo/add', { title: inp.value.trim(), due_date: inp.dataset.add, kind: 'task', priority: 'normal' }), '已加到 ' + inp.dataset.add)) loadCalendar(); }
    catch (err) { showError(err); }
  });
  document.addEventListener('DOMContentLoaded', () => {
    if (window.TDFramework && TDFramework.registerModule) {
      TDFramework.registerModule({
        id: 'calendar',
        title: '日程日历',
        crumb: '月历 / 周历 / 清单三视图 · 待办、拜访、跟进、应收款和船期（支持拖拽改期）',
        subTabs: [
          { id: 'month', label: '月历视图', desc: '全月全局总览与拖拽改期' },
          { id: 'week', label: '周历视图', desc: '本周 7 日详尽排程' },
          { id: 'list', label: '日程清单', desc: '按日期顺序查看整月清单' },
        ],
        setSubTab: (sub) => {
          calMode = (sub === 'week' || sub === 'list') ? sub : 'month';
          store.set('td_cal_mode', calMode);
          return loadCalendar();
        },
        load: (sub) => {
          if (sub) {
            calMode = (sub === 'week' || sub === 'list') ? sub : 'month';
            store.set('td_cal_mode', calMode);
          }
          return loadCalendar();
        },
      });
    }
  });

  /* ================= 便签 ================= */
  const NOTE_COLORS = [['yellow', '黄'], ['blue', '蓝'], ['green', '绿'], ['pink', '粉'], ['gray', '灰']];
  let notes = [];
  async function loadNotes() {
    try { notes = (await api('/api/ws/notes')).items; } catch (e) { return showError(e); }
    $('wsNotes').innerHTML = '<div class="note-new"><textarea id="noteNew" class="input" rows="2" maxlength="4000" placeholder="记一条便签…（Ctrl + Enter 保存）"></textarea>' +
      '<div class="note-new-f"><div class="note-colors" id="noteNewColor">' + NOTE_COLORS.map((c, i) => '<button type="button" class="nc nc-' + c[0] + (i ? '' : ' on') + '" data-color="' + c[0] + '" title="' + c[1] + '色" aria-label="' + c[1] + '色"></button>').join('') + '</div>' +
      '<button class="btn btn-primary" id="noteAdd">保存便签</button></div></div>' +
      (notes.length ? '<div class="note-grid">' + notes.map((n) =>
        '<div class="note nc-' + esc(n.color) + (n.pinned ? ' pinned' : '') + '" data-note="' + n.id + '"><div class="note-body" contenteditable="plaintext-only" spellcheck="false" data-edit="' + n.id + '">' + esc(n.content) + '</div>' +
        '<div class="note-foot"><span>' + esc((n.updated_at || '').slice(5, 16)) + '</span><span class="note-act"><button type="button" data-pin="' + n.id + '" title="' + (n.pinned ? '取消置顶' : '置顶') + '">' + (n.pinned ? '★' : '☆') + '</button>' +
        '<button type="button" data-ntodo="' + n.id + '" title="转成待办">✓</button><button type="button" data-ndel="' + n.id + '" title="删除">×</button></span></div></div>').join('') + '</div>'
        : '<div class="td-empty"><b>还没有便签</b>电话里客户说的要求、临时想到的事，先记在这里，回头再整理成待办或跟进。</div>');
  }
  const noteById = (id) => notes.find((n) => n.id === +id);
  async function saveNote(n, patch) {
    try { if (say(await post('/api/ws/note/save', Object.assign({ id: n.id, content: n.content, color: n.color, pinned: n.pinned }, patch)))) loadNotes(); }
    catch (e) { showError(e); }
  }
  $('wsNotes').addEventListener('click', async (e) => {
    const col = e.target.closest('#noteNewColor .nc');
    if (col) { col.parentNode.querySelectorAll('.nc').forEach((b) => b.classList.toggle('on', b === col)); return; }
    if (e.target.id === 'noteAdd') return addNote();
    const pin = e.target.closest('[data-pin]'); if (pin) { const n = noteById(pin.dataset.pin); return saveNote(n, { pinned: !n.pinned }); }
    const del = e.target.closest('[data-ndel]');
    if (del) { if (!(await tdConfirm('删除这条便签？删除后不能恢复。', { title: '删除便签', danger: true }))) return; await post('/api/ws/note/delete', { id: +del.dataset.ndel }); return loadNotes(); }
    const td = e.target.closest('[data-ntodo]');
    if (td) {
      const n = noteById(td.dataset.ntodo);
      try { if (say(await post('/api/todo/add', { title: n.content.split('\n')[0].slice(0, 80), summary: n.content, kind: 'task', priority: 'normal' }), '已转成待办，便签仍保留')) { if (typeof loadTodoBadge === 'function') loadTodoBadge(); } }
      catch (err) { showError(err); }
    }
  });
  async function addNote() {
    const ta = $('noteNew'), v = ta.value.trim(); if (!v) { ta.focus(); return; }
    const on = document.querySelector('#noteNewColor .nc.on');
    try { if (say(await post('/api/ws/note/save', { content: v, color: on ? on.dataset.color : 'yellow' }))) loadNotes(); } catch (e) { showError(e); }
  }
  $('wsNotes').addEventListener('keydown', (e) => { if (e.target.id === 'noteNew' && e.key === 'Enter' && (e.ctrlKey || e.metaKey)) addNote(); });
  $('wsNotes').addEventListener('focusout', (e) => {           // 直接在便签上改字，离开时自动保存
    const el = e.target.closest('[data-edit]'); if (!el) return;
    const n = noteById(el.dataset.edit), v = el.innerText.trim();
    if (!n || v === n.content) return;
    if (!v) { el.innerText = n.content; return toast('便签内容不能为空，要删除请点 ×', true); }
    saveNote(n, { content: v });
  });

  /* ================= 网站导航 ================= */
  let links = [];
  async function loadLinks() {
    try { links = (await api('/api/ws/links')).items; } catch (e) { return showError(e); }
    const groups = {};
    links.forEach((l) => (groups[l.grp || '未分组'] = groups[l.grp || '未分组'] || []).push(l));
    const host = (u) => { try { return new URL(u).hostname.replace(/^www\./, ''); } catch (e) { return u; } };
    $('wsLinks').innerHTML = '<div class="panel"><div class="panel-head"><h2>添加网站</h2>' + '<button class="btn btn-sm" id="linkSeed">添加一组常用网站</button></div>' +
      '<form class="link-form" id="linkForm"><input type="hidden" name="id"><input class="input" name="title" placeholder="名称，例如：船公司查询" maxlength="40" required>' +
      '<input class="input" name="url" placeholder="网址，例如 www.example.com" required><input class="input" name="grp" placeholder="分组（可不填）" maxlength="30" list="linkGroups">' +
      '<datalist id="linkGroups">' + Object.keys(groups).map((g) => '<option value="' + esc(g) + '">').join('') + '</datalist>' +
      '<input class="input" name="note" placeholder="备注（可不填）" maxlength="200"><button class="btn btn-primary" type="submit" id="linkSave">添加</button><button class="btn" type="reset" id="linkCancel" hidden>取消</button></form></div>' +
      (links.length ? Object.keys(groups).map((g) => '<div class="link-group"><div class="sec-title">' + esc(g) + '</div><div class="link-grid">' + groups[g].map((l) =>
        '<div class="link-card"><a href="' + esc(l.url) + '" target="_blank" rel="noopener noreferrer"><span class="link-ico">' + esc((l.title || '?').slice(0, 1)) + '</span><span class="link-main"><b>' + esc(l.title) + '</b><span>' + esc(l.note || host(l.url)) + '</span></span></a>' +
        '<span class="link-act"><button type="button" data-ledit="' + l.id + '" title="修改">✎</button><button type="button" data-ldel="' + l.id + '" title="删除">×</button></span></div>').join('') + '</div></div>').join('')
        : '<div class="td-empty"><b>还没有网站</b>把每天都要查的网站放这里：汇率、船期、海关编码、客户的官网后台……<br>也可以点上面的「添加一组常用网站」先放几个，之后随便改。</div>');
  }
  $('wsLinks').addEventListener('submit', async (e) => {
    e.preventDefault();
    const f = e.target, body = Object.fromEntries(new FormData(f).entries());
    try { if (say(await post('/api/ws/link/save', body), body.id ? '已修改' : '已添加')) loadLinks(); } catch (err) { showError(err); }
  });
  $('wsLinks').addEventListener('reset', () => setTimeout(() => { const f = $('linkForm'); f.elements.id.value = ''; $('linkSave').textContent = '添加'; $('linkCancel').hidden = true; }));
  $('wsLinks').addEventListener('click', async (e) => {
    if (e.target.id === 'linkSeed') { try { say(await post('/api/ws/link/seed')); } catch (err) { showError(err); } return loadLinks(); }
    const ed = e.target.closest('[data-ledit]');
    if (ed) {
      const l = links.find((x) => x.id === +ed.dataset.ledit), f = $('linkForm');
      ['id', 'title', 'url', 'grp', 'note'].forEach((k) => { f.elements[k].value = l[k] || ''; });
      $('linkSave').textContent = '保存修改'; $('linkCancel').hidden = false; f.elements.title.focus(); f.scrollIntoView({ block: 'center' });
      return;
    }
    const del = e.target.closest('[data-ldel]');
    if (del) { if (!(await tdConfirm('从导航里删掉这个网站？', { title: '删除导航链接', danger: true }))) return; await post('/api/ws/link/delete', { id: +del.dataset.ldel }); loadLinks(); }
  });

  /* ================= 分类与字段（管理页） ================= */
  let cus = { categories: [], fields: [], kinds: {}, colors: [] };
  const catTag = (name, color) => '<span class="tag cat cat-' + esc(color || 'gray') + '">' + esc(name) + '</span>';
  async function fetchCustom() { cus = await api('/api/ws/custom'); fillCatFilter(); return cus; }
  function fillCatFilter() {
    const sel = $('cCat'); if (!sel) return;
    const cur = sel.value;
    sel.innerHTML = '<option value="">全部分类</option>' + cus.categories.map((c) => '<option value="' + esc(c.name) + '">' + esc(c.name) + '（' + c.count + '）</option>').join('') + '<option value="__none__">未分类（' + (cus.uncategorized || 0) + '）</option>';
    sel.value = cur; if (sel.value !== cur) sel.value = '';
  }
  async function loadCustom() {
    try { await fetchCustom(); } catch (e) { return showError(e); }
    $('wsCustom').innerHTML = '<div class="cus-cols"><div class="panel"><div class="panel-head"><h2>客户分类 <span class="hint">一家客户归一个分类；客户列表可按分类筛选</span></h2></div>' +
      '<form class="cus-form" id="catForm"><input type="hidden" name="id"><input class="input" name="name" placeholder="分类名称，例如：商超渠道" maxlength="20" required>' +
      '<select class="select" name="color">' + cus.colors.map((c) => '<option value="' + c + '">' + ({ blue: '蓝', green: '绿', orange: '橙', red: '红', purple: '紫', gray: '灰' }[c] || c) + '</option>').join('') + '</select>' +
      '<button class="btn btn-primary" type="submit" id="catSave">添加分类</button><button class="btn" type="reset" id="catCancel" hidden>取消</button></form>' +
      (cus.categories.length ? '<div class="cus-list">' + cus.categories.map((c) => '<div class="cus-row">' + catTag(c.name, c.color) + '<span class="hint">' + c.count + ' 家客户' + (c.id ? '' : ' · 来自旧数据') + '</span><span class="cus-sp"></span>' +
        (c.id ? '<button class="btn btn-sm" data-cedit="' + c.id + '">修改</button>' : '<button class="btn btn-sm" data-cadopt="' + esc(c.name) + '">登记为正式分类</button>') +
        '<button class="btn btn-sm" data-cdel="' + c.id + '" data-name="' + esc(c.name) + '">删除</button></div>').join('') + '</div>'
        : '<div class="hint cus-empty">还没有分类。可以按渠道（商超 / 电商 / 批发）、按产品线、或按合作深度来分。</div>') +
      '<div class="hint cus-foot">未分类的客户：' + cus.uncategorized + ' 家</div></div>' +
      '<div class="panel"><div class="panel-head"><h2>客户自定义字段 <span class="hint">系统里没有、但你想记的信息；会出现在每家客户的档案里</span></h2></div>' +
      '<form class="cus-form" id="fieldForm"><input type="hidden" name="id"><input class="input" name="label" placeholder="字段名称，例如：付款习惯" maxlength="20" required>' +
      '<select class="select" name="kind">' + Object.keys(cus.kinds).map((k) => '<option value="' + k + '">' + cus.kinds[k] + '</option>').join('') + '</select>' +
      '<input class="input" name="options" placeholder="下拉选项，用逗号隔开：TT, LC, OA" hidden>' +
      '<button class="btn btn-primary" type="submit" id="fieldSave">添加字段</button><button class="btn" type="reset" id="fieldCancel" hidden>取消</button></form>' +
      (cus.fields.length ? '<div class="cus-list">' + cus.fields.map((f) => '<div class="cus-row"><b>' + esc(f.label) + '</b><span class="tag neutral">' + esc(f.kind_label) + '</span>' +
        '<span class="hint">' + (f.option_list.length ? esc(f.option_list.join(' / ')) + ' · ' : '') + f.used + ' 家已填</span><span class="cus-sp"></span>' +
        '<button class="btn btn-sm" data-fedit="' + f.id + '">修改</button><button class="btn btn-sm" data-fdel="' + f.id + '">删除</button></div>').join('') + '</div>'
        : '<div class="hint cus-empty">还没有自定义字段。常见的有：主营品类、年采购额、付款习惯、认证要求、下次展会日期。</div>') + '</div></div>';
  }
  const resetForm = (f, btn, cancel, text) => { f.reset(); f.elements.id.value = ''; $(btn).textContent = text; $(cancel).hidden = true; if (f.elements.options) f.elements.options.hidden = f.elements.kind.value !== 'select'; };
  $('wsCustom').addEventListener('change', (e) => { if (e.target.name === 'kind') e.target.form.elements.options.hidden = e.target.value !== 'select'; });
  $('wsCustom').addEventListener('reset', (e) => setTimeout(() => e.target.getAttribute('id') === 'catForm' ? resetForm(e.target, 'catSave', 'catCancel', '添加分类') : resetForm(e.target, 'fieldSave', 'fieldCancel', '添加字段')));
  $('wsCustom').addEventListener('submit', async (e) => {
    e.preventDefault();
    const body = Object.fromEntries(new FormData(e.target).entries());
    try { if (say(await post(e.target.getAttribute('id') === 'catForm' ? '/api/ws/category/save' : '/api/ws/field/save', body), '已保存')) loadCustom(); } catch (err) { showError(err); }
  });
  $('wsCustom').addEventListener('click', async (e) => {
    const b = e.target.closest('button'); if (!b) return;
    try {
      if (b.dataset.cedit) { const c = cus.categories.find((x) => x.id === +b.dataset.cedit), f = $('catForm'); f.elements.id.value = c.id; f.elements.name.value = c.name; f.elements.color.value = c.color; $('catSave').textContent = '保存修改'; $('catCancel').hidden = false; f.elements.name.focus(); }
      else if (b.dataset.cadopt) { if (say(await post('/api/ws/category/save', { name: b.dataset.cadopt, color: 'gray' }), '已登记')) loadCustom(); }
      else if ('cdel' in b.dataset) { if (!(await tdConfirm('删除分类「' + b.dataset.name + '」？\n这个分类下的客户会变回「未分类」，客户本身不受影响。', { title: '删除客户分类', danger: true }))) return; say(await post('/api/ws/category/delete', { id: +b.dataset.cdel, name: b.dataset.name })); loadCustom(); }
      else if (b.dataset.fedit) { const x = cus.fields.find((y) => y.id === +b.dataset.fedit), f = $('fieldForm'); f.elements.id.value = x.id; f.elements.label.value = x.label; f.elements.kind.value = x.kind; f.elements.options.value = x.option_list.join(', '); f.elements.options.hidden = x.kind !== 'select'; $('fieldSave').textContent = '保存修改'; $('fieldCancel').hidden = false; f.elements.label.focus(); }
      else if (b.dataset.fdel) {
        let r = await post('/api/ws/field/delete', { id: +b.dataset.fdel });
        if (r.need_confirm) { if (!(await tdConfirm(r.message + '。\n确定删除吗？', { title: '删除自定义字段', danger: true }))) return; r = await post('/api/ws/field/delete', { id: +b.dataset.fdel, confirm: true }); }
        else if (r.ok === false) return say(r);
        say(r, '字段已删除'); loadCustom();
      }
    } catch (err) { showError(err); }
  });

  /* ---- 客户列表：按分类筛选 ---- */
  const _cq = customerQuery;
  customerQuery = function () { const v = $('cCat') ? $('cCat').value : ''; return _cq() + (v ? '&category=' + encodeURIComponent(v) : ''); };
  if ($('cCat')) $('cCat').onchange = () => loadCustomers();
  const _lc = loadCustomers;
  loadCustomers = async function () { await _lc(); fetchCustom().catch(() => {}); };

  /* ---- 客户档案：分类与自定义字段 ---- */
  let seq = 0;
  const _open = openCustomer;
  openCustomer = async function (id) {
    const my = ++seq;
    await _open(id);
    let d;
    try { d = await api('/api/ws/customer?id=' + id); } catch (e) { return; }
    if (my !== seq || !d || !d.ok) return;
    const body = $('drawerBody'); if (!body) return;
    const anchor = body.querySelector('.cust-pay') || body.querySelector('.sec-title'); if (!anchor) return;
    const old = body.querySelector('.cust-custom'); if (old) old.remove();
    const box = document.createElement('div'); box.className = 'cust-custom';
    const input = (f) => f.kind === 'select'
      ? '<select class="select" data-f="' + f.id + '"><option value="">—</option>' + f.option_list.map((o) => '<option' + (o === f.value ? ' selected' : '') + '>' + esc(o) + '</option>').join('') + '</select>'
      : '<input class="input" data-f="' + f.id + '" type="' + (f.kind === 'date' ? 'date' : 'text') + '"' + (f.kind === 'number' ? ' inputmode="decimal"' : '') + ' value="' + esc(f.value) + '" maxlength="500">';
    box.innerHTML = '<div class="sec-title">分类与自定义字段 <a href="#" class="hint" data-goto="custom" data-closedrawer>管理分类和字段</a></div>' +
      '<div class="cc-cats" role="group" aria-label="客户分类"><button type="button" class="cc-cat' + (d.category ? '' : ' on') + '" data-cat="">未分类</button>' +
      d.categories.map((c) => '<button type="button" class="cc-cat cat-' + esc(c.color) + (c.name === d.category ? ' on' : '') + '" data-cat="' + esc(c.name) + '">' + esc(c.name) + '</button>').join('') + '</div>' +
      (d.fields.length ? '<div class="cc-fields">' + d.fields.map((f) => '<label class="cc-f"><span>' + esc(f.label) + '</span>' + input(f) + '</label>').join('') + '</div><div class="hint">改完自动保存</div>'
        : '<div class="hint">还没有自定义字段。想给客户多记几项信息（例如付款习惯、年采购额），到「分类与字段」里加。</div>');
    anchor.parentNode.insertBefore(box, anchor);
    box.addEventListener('click', async (e) => {
      if (e.target.closest('[data-closedrawer]')) { if (typeof closeDrawer === 'function') closeDrawer(); return; }
      const b = e.target.closest('[data-cat]'); if (!b) return;
      try { if (say(await post('/api/ws/customer/save', { customer_id: +id, category: b.dataset.cat }), b.dataset.cat ? '已归到「' + b.dataset.cat + '」' : '已设为未分类')) { box.querySelectorAll('.cc-cat').forEach((x) => x.classList.toggle('on', x === b)); if (S.view === 'customers') loadCustomers(); } }
      catch (err) { showError(err); }
    });
    box.addEventListener('change', async (e) => {
      const el = e.target.closest('[data-f]'); if (!el) return;
      try { const r = await post('/api/ws/customer/save', { customer_id: +id, values: { [el.dataset.f]: el.value } }); el.classList.toggle('bad', r.ok === false); say(r, '已保存'); }
      catch (err) { showError(err); }
    });
  };

  /* ================= 深色主题 ================= */
  function applyTheme(t) {
    const root = document.documentElement;
    root.classList.add('v7-no-trans');
    if (t === 'dark') root.setAttribute('data-theme', 'dark'); else root.removeAttribute('data-theme');
    if (document.body) document.body.classList.toggle('ec-dark', t === 'dark');
    if ($('wsCalEngine')) $('wsCalEngine').classList.toggle('ec-dark', t === 'dark');
    void root.offsetWidth;
    requestAnimationFrame(() => root.classList.remove('v7-no-trans'));
    const b = $('topTheme'); if (b) { b.textContent = t === 'dark' ? '☀' : '◐'; b.title = t === 'dark' ? '切换到浅色' : '切换到深色'; }
  }
  applyTheme(store.get('td_theme') === 'dark' ? 'dark' : 'light');
  $('topTheme').onclick = () => { const t = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark'; store.set('td_theme', t); applyTheme(t); };

  /* ================= 新手引导 ================= */
  const STEPS = [
    [null, '欢迎使用外贸工作台', '两分钟带你认一遍：每天从哪开始、询盘和客户在哪、合同和回款在哪。随时可以按 Esc 或点「跳过」，以后点右上角的 ? 还能再看。'],
    ['.nav-item[data-view="today"]', '① 每天从这里开始', '今日工作台把今天该回的询盘、该做的事、快到期和已逾期的款、好久没联系的客户列在一页上。按从上到下的顺序处理就行。'],
    ['.nav-item[data-view="inquiries"]', '② 询盘收件箱', '在「系统设置」里填好邮箱后，系统会自动把询盘邮件抓进来、识别客户并建档。在这里写回复、看附件。'],
    ['.nav-item[data-view="customers"]', '③ 客户 360', '每家客户一份档案：联系人、往来邮件、跟进记录、合同与收款、你自己加的分类和字段，都在这里。'],
    ['.nav-item[data-view="payments"]', '④ 合同与收款', '签了合同就在这里建一份，登记分批收款和出运进度。到期和逾期的款会自动出现在今日工作台，并生成催款待办。'],
    ['.nav-item[data-view="calendar"]', '⑤ 日程日历和便签', '日程日历支持月历、周历、清单三视图与拖拽改期；便签用来随手记，之后可以一键转成待办。'],
    ['#globalSearch', '⑥ 找东西用搜索', '记不清在哪就搜：客户名、邮件主题、附件名、待办都能搜到。快捷键 Ctrl + K。'],
    ['.nav-item[data-view="settings"]', '⑦ 最后去设置邮箱', '第一次使用请到「系统设置」填写邮箱账号和授权码，然后点左下角「立即同步邮箱」。想先看看效果，可以用演示数据。'],
  ];
  let tour = null;
  function endTour() { if (!tour) return; tour.mask.remove(); tour.card.remove(); document.removeEventListener('keydown', tour.key); window.removeEventListener('resize', tour.place); tour = null; store.set('td_tour_done', '1'); }
  function startTour() {
    if (tour) return;
    const mask = document.createElement('div'); mask.className = 'tour-mask';
    const card = document.createElement('div'); card.className = 'tour-card'; card.setAttribute('role', 'dialog'); card.setAttribute('aria-modal', 'true'); card.setAttribute('aria-label', '新手引导');
    document.body.append(mask, card);
    let i = 0;
    const place = () => {
      const [sel] = STEPS[i], el = sel && document.querySelector(sel), r = el && el.getBoundingClientRect();
      if (r && r.width) {
        el.scrollIntoView({ block: 'nearest' });
        const q = el.getBoundingClientRect();
        mask.style.cssText = 'left:' + (q.left - 6) + 'px;top:' + (q.top - 6) + 'px;width:' + (q.width + 12) + 'px;height:' + (q.height + 12) + 'px';
        const w = card.offsetWidth, h = card.offsetHeight;
        let left = q.right + 18, top = q.top - 8;
        if (left + w > innerWidth - 12) { left = Math.max(12, Math.min(q.left, innerWidth - w - 12)); top = q.bottom + 16; }
        card.style.left = left + 'px'; card.style.top = Math.max(12, Math.min(top, innerHeight - h - 12)) + 'px'; card.style.transform = '';
      } else {
        mask.style.cssText = 'left:50%;top:50%;width:0;height:0';
        card.style.left = '50%'; card.style.top = '50%'; card.style.transform = 'translate(-50%,-50%)';
      }
    };
    const show = () => {
      const s = STEPS[i];
      card.innerHTML = '<div class="tour-t">' + s[1] + '</div><div class="tour-b">' + s[2] + '</div><div class="tour-f"><span class="tour-n">' + (i + 1) + ' / ' + STEPS.length + '</span>' +
        '<button class="btn btn-sm" data-tour="skip">跳过</button>' + (i ? '<button class="btn btn-sm" data-tour="prev">上一步</button>' : '') +
        '<button class="btn btn-sm btn-primary" data-tour="next">' + (i === STEPS.length - 1 ? '开始使用' : '下一步') + '</button></div>';
      place(); card.querySelector('[data-tour="next"]').focus();
    };
    card.addEventListener('click', (e) => {
      const b = e.target.closest('[data-tour]'); if (!b) return;
      if (b.dataset.tour === 'skip') return endTour();
      if (b.dataset.tour === 'prev') i--; else if (i === STEPS.length - 1) return endTour(); else i++;
      show();
    });
    const key = (e) => { if (e.key === 'Escape') endTour(); };
    document.addEventListener('keydown', key); window.addEventListener('resize', place);
    tour = { mask, card, key, place };
    show();
  }
  $('topTour').onclick = startTour;
  window.startSpotlightTour = startTour;
  window.startTour = startTour;
  // v7.1：首次自动新手引导统一由 web/guide.js 在登录进入主页后接管
})();
