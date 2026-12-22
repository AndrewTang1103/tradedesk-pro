/* ============================================================
   外贸工作台 v7.0 · 实时提醒中心、桌面/浏览器弹窗与后台设置
   ============================================================ */
(function () {
  'use strict';

  const st = {
    cursor: 0,
    initialized: false,
    pollTimer: null,
    pollSeconds: 20,
    items: [],
    unreadCount: 0,
    settings: null,
    autostart: false,
    platform: '',
    bellTab: 'live',
    bellWired: false,
    seenToastIds: new Set(),
  };

  function el(id) {
    return document.getElementById(id);
  }

  function escHtml(v) {
    if (typeof window.esc === 'function') return window.esc(v);
    return String(v == null ? '' : v)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function say(msg, isErr) {
    if (typeof window.toast === 'function') window.toast(msg, !!isErr);
  }

  async function req(url, body) {
    if (typeof window.api === 'function') return await window.api(url, body);
    const opt = body !== undefined
      ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
      : { method: 'GET' };
    const r = await fetch(url, opt);
    return await r.json();
  }

  function ensureStack() {
    let stack = el('v7NotifStack');
    if (stack) return stack;
    stack = document.createElement('div');
    stack.id = 'v7NotifStack';
    stack.className = 'v7-notif-stack';
    stack.setAttribute('role', 'region');
    stack.setAttribute('aria-label', '实时消息与待办提醒');
    stack.setAttribute('aria-live', 'polite');
    document.body.appendChild(stack);
    return stack;
  }

  function playChime() {
    try {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return;
      const ctx = new AC();
      const now = ctx.currentTime;
      [660, 880].forEach((freq, idx) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = 'sine';
        osc.frequency.setValueAtTime(freq, now + idx * 0.11);
        gain.gain.setValueAtTime(0.001, now + idx * 0.11);
        gain.gain.exponentialRampToValueAtTime(0.055, now + idx * 0.11 + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.0001, now + idx * 0.11 + 0.24);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(now + idx * 0.11);
        osc.stop(now + idx * 0.11 + 0.26);
      });
      setTimeout(() => { try { ctx.close(); } catch (e) {} }, 700);
    } catch (e) { /* 忽略自动播放策略限制 */ }
  }

  function kindMeta(kind) {
    if (kind === 'email') return { label: '新邮件', tone: 'info' };
    if (kind === 'todo_due') return { label: '到期待办', tone: 'warn' };
    if (kind === 'todo_new') return { label: '新待办', tone: 'success' };
    return { label: '系统提醒', tone: 'neutral' };
  }

  async function markRead(id, markAll) {
    try {
      const r = await req('/api/notifications/read', markAll ? { all: true } : { id: +id || 0 });
      if (r && r.ok) {
        if (markAll) st.items.forEach(x => { x.read = 1; });
        else st.items.forEach(x => { if (+x.id === +id) x.read = 1; });
        st.unreadCount = +r.unread_count || 0;
        renderBellLive();
        syncBellBadge();
      }
    } catch (e) { /* 忽略网络波动 */ }
  }

  function openItem(item) {
    if (!item) return;
    if (item.id) markRead(item.id, false);
    const pop = el('bellPop');
    const btn = el('bellBtn');
    if (pop) pop.hidden = true;
    if (btn) {
      btn.setAttribute('aria-expanded', 'false');
      btn.classList.remove('on');
    }
    const rtype = item.ref_type || '';
    const rid = +item.ref_id || 0;
    if (rtype === 'inquiry' && rid && typeof window.go === 'function') {
      window.go('inquiries');
      setTimeout(() => { try { if (typeof window.openInquiry === 'function') window.openInquiry(rid); } catch (e) {} }, 220);
      return;
    }
    if (rtype === 'todo' && rid && typeof window.go === 'function') {
      window.go('todos');
      setTimeout(() => { try { if (typeof window.openTodo === 'function') window.openTodo(rid); } catch (e) {} }, 220);
      return;
    }
    if (typeof window.go === 'function') {
      window.go('settings');
      setTimeout(() => {
        try {
          if (typeof window.TDSetSettingsTab === 'function') window.TDSetSettingsTab('ui');
        } catch (e) {}
        const panel = el('notifSettingsPanel');
        if (panel) panel.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }, 220);
    }
  }

  function fireBrowserNative(item) {
    if (!st.settings || !st.settings.browser_popup) return;
    if (!('Notification' in window) || Notification.permission !== 'granted') return;
    try {
      const n = new Notification(item.title || '外贸工作台提醒', {
        body: item.body || '',
        icon: '/static/logo.png',
        tag: item.dedup_key || ('td-' + item.id),
      });
      n.onclick = () => {
        try { window.focus(); } catch (e) {}
        openItem(item);
        try { n.close(); } catch (e) {}
      };
    } catch (e) { /* 部分嵌入 WebView 不支持 Notification 构造器 */ }
  }

  function showFloatingCard(item) {
    if (!item || (item.id && st.seenToastIds.has(item.id))) return;
    if (item.id) st.seenToastIds.add(item.id);
    const stack = ensureStack();
    while (stack.children.length >= 4) {
      stack.removeChild(stack.firstElementChild);
    }
    const km = kindMeta(item.kind);
    const card = document.createElement('div');
    card.className = 'v7-npop-card tone-' + (item.level === 'urgent' ? 'danger' : km.tone);
    card.dataset.notifId = String(item.id || 0);
    const hasAction = !!(item.ref_type && +item.ref_id > 0);
    card.innerHTML =
      '<div class="v7-npop-head">' +
        '<span class="tag ' + (item.level === 'urgent' ? 'danger' : km.tone) + '">' + escHtml(km.label) + '</span>' +
        '<b class="v7-npop-title">' + escHtml(item.title || '新提醒') + '</b>' +
        '<button type="button" class="v7-npop-close" aria-label="关闭提醒">✕</button>' +
      '</div>' +
      '<div class="v7-npop-body">' + escHtml(item.body || '') + '</div>' +
      '<div class="v7-npop-foot">' +
        '<span class="hint">' + escHtml((item.created_at || '').slice(11, 16) || '刚刚') + '</span>' +
        (hasAction
          ? '<button type="button" class="btn btn-sm btn-primary v7-npop-go">立即查看</button>'
          : '<button type="button" class="btn btn-sm v7-npop-ok">知道了</button>') +
      '</div>';

    let timer = null;
    const dismiss = () => {
      if (timer) clearTimeout(timer);
      card.classList.add('leaving');
      setTimeout(() => { if (card.parentNode) card.parentNode.removeChild(card); }, 240);
    };
    const arm = () => {
      if (timer) clearTimeout(timer);
      timer = setTimeout(dismiss, 10000);
    };
    card.addEventListener('mouseenter', () => { if (timer) clearTimeout(timer); });
    card.addEventListener('mouseleave', arm);

    card.querySelector('.v7-npop-close').onclick = (e) => {
      e.stopPropagation();
      if (item.id) markRead(item.id, false);
      dismiss();
    };
    const goBtn = card.querySelector('.v7-npop-go');
    if (goBtn) {
      goBtn.onclick = (e) => {
        e.stopPropagation();
        dismiss();
        openItem(item);
      };
    }
    const okBtn = card.querySelector('.v7-npop-ok');
    if (okBtn) {
      okBtn.onclick = (e) => {
        e.stopPropagation();
        if (item.id) markRead(item.id, false);
        dismiss();
      };
    }
    stack.appendChild(card);
    arm();
  }

  function syncBellBadge() {
    const badge = el('bellBadge');
    const btn = el('bellBtn');
    const meta = el('bellMeta');
    if (!badge) return;
    const todoUrgent = (window.S && window.S.bell) ? ((+window.S.bell.overdue || 0) + (+window.S.bell.today || 0)) : 0;
    const liveUnread = +st.unreadCount || 0;
    const total = liveUnread > 0 ? liveUnread + todoUrgent : todoUrgent;
    badge.hidden = total <= 0;
    badge.textContent = total > 99 ? '99+' : String(total);
    const hasOverdue = (window.S && window.S.bell && window.S.bell.overdue > 0) ||
      st.items.some(x => !x.read && x.level === 'urgent');
    badge.className = 'bell-badge' + (hasOverdue ? ' danger' : ' warn');
    if (btn) {
      btn.title = total > 0
        ? (liveUnread + ' 条未读实时提醒 · ' + todoUrgent + ' 条到期/逾期待办')
        : '实时消息与待办提醒（暂无新提醒）';
    }
    if (meta && st.bellTab === 'live') {
      meta.textContent = liveUnread > 0 ? (liveUnread + ' 条未读消息') : '实时提醒运行中';
    }
  }

  function renderBellLive() {
    const feedEl = el('bellLiveList');
    if (!feedEl) return;
    if (!st.items.length) {
      feedEl.innerHTML = '<div class="bell-empty">暂无实时提醒。后台会每 ' + (st.pollSeconds || 20) + ' 秒自动检查新邮件、新待办与当日到期任务。</div>';
      return;
    }
    feedEl.innerHTML = st.items.slice(0, 15).map(x => {
      const km = kindMeta(x.kind);
      const tone = x.level === 'urgent' ? 'danger' : km.tone;
      return '<div class="bell-row' + (x.read ? ' is-read' : ' is-unread') + '" data-notif-id="' + x.id + '" role="button" tabindex="0">' +
        '<span class="tag ' + tone + '">' + escHtml(km.label) + '</span>' +
        '<div class="v7-bell-txt"><div class="v7-bell-t">' + escHtml(x.title || '') + '</div>' +
        '<div class="v7-bell-b">' + escHtml(x.body || '') + '</div></div>' +
        '<span class="bell-c">' + escHtml((x.created_at || '').slice(11, 16)) + '</span>' +
      '</div>';
    }).join('');
  }

  function setBellTab(tab) {
    st.bellTab = tab === 'todos' ? 'todos' : 'live';
    const liveBox = el('bellLiveList');
    const todoBox = el('bellList');
    const tabBtns = document.querySelectorAll('.v7-bell-tab');
    tabBtns.forEach(b => b.classList.toggle('on', b.dataset.bellTab === st.bellTab));
    if (liveBox) liveBox.hidden = st.bellTab !== 'live';
    if (todoBox) todoBox.hidden = st.bellTab !== 'todos';
    const meta = el('bellMeta');
    if (meta) {
      if (st.bellTab === 'live') {
        meta.textContent = st.unreadCount > 0 ? (st.unreadCount + ' 条未读消息') : '实时提醒运行中';
      } else if (window.S && window.S.bell) {
        const n = (+window.S.bell.overdue || 0) + (+window.S.bell.today || 0);
        meta.textContent = n > 0 ? ('逾期 ' + window.S.bell.overdue + ' · 今日 ' + window.S.bell.today) : '暂无紧急待办';
      }
    }
  }

  function enhanceBell() {
    if (st.bellWired) return true;
    const pop = el('bellPop');
    const todoList = el('bellList');
    const foot = pop ? pop.querySelector('.bell-foot') : null;
    const head = pop ? pop.querySelector('.bell-head') : null;
    if (!pop || !todoList || !foot || !head) return false;

    st.bellWired = true;
    head.innerHTML =
      '<div class="v7-bell-tabs">' +
        '<button type="button" class="v7-bell-tab on" data-bell-tab="live">实时通知</button>' +
        '<button type="button" class="v7-bell-tab" data-bell-tab="todos">待办清单</button>' +
      '</div>' +
      '<span class="hint" id="bellMeta">实时提醒运行中</span>';

    const liveBox = document.createElement('div');
    liveBox.id = 'bellLiveList';
    liveBox.className = 'bell-list v7-bell-feed';
    pop.insertBefore(liveBox, todoList);

    const quick = document.createElement('div');
    quick.className = 'v7-bell-quick';
    quick.innerHTML =
      '<button type="button" class="link" id="bellReadAll">全部已读</button>' +
      '<button type="button" class="link" id="bellTestNow">测试弹窗</button>' +
      '<button type="button" class="link" id="bellGoSet">后台与提醒设置</button>';
    pop.insertBefore(quick, foot);

    head.addEventListener('click', (e) => {
      const tb = e.target.closest('[data-bell-tab]');
      if (tb) setBellTab(tb.dataset.bellTab);
    });

    liveBox.addEventListener('click', (e) => {
      const row = e.target.closest('[data-notif-id]');
      if (!row) return;
      const nid = +row.dataset.notifId;
      const item = st.items.find(x => +x.id === nid);
      if (item) openItem(item);
    });

    el('bellReadAll').onclick = () => markRead(0, true);
    el('bellTestNow').onclick = () => {
      pop.hidden = true;
      const btn = el('bellBtn');
      if (btn) { btn.setAttribute('aria-expanded', 'false'); btn.classList.remove('on'); }
      sendTest();
    };
    el('bellGoSet').onclick = () => {
      pop.hidden = true;
      const btn = el('bellBtn');
      if (btn) { btn.setAttribute('aria-expanded', 'false'); btn.classList.remove('on'); }
      if (typeof window.go === 'function') {
        window.go('settings');
        setTimeout(() => {
          try {
            if (typeof window.TDSetSettingsTab === 'function') window.TDSetSettingsTab('ui');
          } catch (e) {}
          const p = el('notifSettingsPanel');
          if (p) p.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }, 220);
      }
    };

    const btn = el('bellBtn');
    if (btn) {
      btn.addEventListener('click', () => {
        setTimeout(() => { if (!pop.hidden) poll(true); }, 30);
      });
    }

    if (typeof window.bellPaint === 'function' && !window.bellPaint.__v7Wrapped) {
      const origBellPaint = window.bellPaint;
      const wrapped = function () {
        origBellPaint.apply(this, arguments);
        syncBellBadge();
        setBellTab(st.bellTab);
      };
      wrapped.__v7Wrapped = true;
      window.bellPaint = wrapped;
    }

    renderBellLive();
    setBellTab(st.unreadCount > 0 ? 'live' : 'todos');
    syncBellBadge();
    return true;
  }

  function permSummary() {
    if (!('Notification' in window)) return '当前桌面应用内弹窗可用（浏览器通知由系统桌面托盘接管）';
    if (Notification.permission === 'granted') return '浏览器弹窗通知：已授权 · 系统桌面托盘通知：已就绪';
    if (Notification.permission === 'denied') return '浏览器通知被拦截（系统桌面托盘弹窗仍正常生效）';
    return '浏览器通知未授权（可点下方「开启浏览器通知权限」或直接使用桌面弹窗）';
  }

  function paintSettings() {
    const panel = el('notifSettingsPanel');
    if (!panel || !st.settings) return;
    const s = st.settings;
    if (el('sNotifAutostart')) el('sNotifAutostart').checked = !!st.autostart;
    if (el('sNotifDesktop')) el('sNotifDesktop').checked = s.desktop_popup !== false;
    if (el('sNotifBrowser')) el('sNotifBrowser').checked = s.browser_popup !== false;
    if (el('sNotifEmail')) el('sNotifEmail').checked = s.notify_email !== false;
    if (el('sNotifInqOnly')) el('sNotifInqOnly').checked = !!s.email_inquiries_only;
    if (el('sNotifTodo')) el('sNotifTodo').checked = s.notify_todo_new !== false || s.notify_todo_due !== false;
    if (el('sNotifSound')) el('sNotifSound').checked = s.sound !== false;
    if (el('sNotifPoll')) el('sNotifPoll').value = String(s.poll_seconds || 20);
    if (el('sNotifQuietStart')) el('sNotifQuietStart').value = s.quiet_start || '';
    if (el('sNotifQuietEnd')) el('sNotifQuietEnd').value = s.quiet_end || '';
    if (el('notifPermHint')) el('notifPermHint').textContent = permSummary();
    if (el('notifStatusBox')) {
      const plat = st.platform === 'darwin' ? 'macOS 通知中心' : 'Windows 系统托盘与原生弹窗';
      el('notifStatusBox').textContent =
        '后台守护服务运行中 · 弹窗通道：' + plat +
        ' · 开机后台自启：' + (st.autostart ? '已开启' : '未开启') +
        ' · 检测频率：每 ' + (s.poll_seconds || 20) + ' 秒';
    }
  }

  async function loadSettings() {
    try {
      const r = await req('/api/notifications/settings');
      if (r && r.ok) {
        st.settings = r.settings || st.settings;
        st.autostart = !!r.autostart_enabled;
        st.platform = r.platform || st.platform;
        if (st.settings && st.settings.poll_seconds) {
          schedulePoll(st.settings.poll_seconds);
        }
        paintSettings();
      }
    } catch (e) { /* 忽略首次未就绪 */ }
  }

  async function saveSettingsFromForm() {
    const todoOn = el('sNotifTodo') ? !!el('sNotifTodo').checked : true;
    const payload = {
      enabled: true,
      autostart: el('sNotifAutostart') ? !!el('sNotifAutostart').checked : st.autostart,
      desktop_popup: el('sNotifDesktop') ? !!el('sNotifDesktop').checked : true,
      browser_popup: el('sNotifBrowser') ? !!el('sNotifBrowser').checked : true,
      notify_email: el('sNotifEmail') ? !!el('sNotifEmail').checked : true,
      email_inquiries_only: el('sNotifInqOnly') ? !!el('sNotifInqOnly').checked : false,
      notify_todo_new: todoOn,
      notify_todo_due: todoOn,
      sound: el('sNotifSound') ? !!el('sNotifSound').checked : true,
      poll_seconds: +(el('sNotifPoll') ? el('sNotifPoll').value : 20) || 20,
      quiet_start: (el('sNotifQuietStart') ? el('sNotifQuietStart').value : '').trim(),
      quiet_end: (el('sNotifQuietEnd') ? el('sNotifQuietEnd').value : '').trim(),
    };
    const r = await req('/api/notifications/settings', payload);
    if (r && r.ok) {
      st.settings = r.settings || st.settings;
      st.autostart = !!r.autostart_enabled;
      schedulePoll((st.settings && st.settings.poll_seconds) || 20);
      paintSettings();
      say(r.message || '后台提醒设置已保存');
    } else {
      say((r && r.message) || '保存提醒设置失败', true);
    }
  }

  async function sendTest() {
    try {
      const r = await req('/api/notifications/test', {});
      if (r && r.ok && r.item) {
        st.cursor = Math.max(st.cursor, +r.item.id || 0);
        st.items = [r.item].concat(st.items.filter(x => +x.id !== +r.item.id)).slice(0, 30);
        st.unreadCount = +r.unread_count || st.unreadCount + 1;
        renderBellLive();
        syncBellBadge();
        showFloatingCard(r.item);
        fireBrowserNative(r.item);
        if (!st.settings || st.settings.sound !== false) playChime();
        say(r.message || '已发送测试弹窗提醒');
      } else {
        say((r && r.message) || '测试弹窗发送失败', true);
      }
    } catch (e) {
      say('测试弹窗请求失败：' + (e && e.message ? e.message : e), true);
    }
  }

  async function requestBrowserPermission() {
    if (!('Notification' in window)) {
      say('当前内嵌窗口不支持网页 Notification API，请使用系统桌面弹窗与页面提醒卡片');
      return;
    }
    try {
      const res = await Notification.requestPermission();
      paintSettings();
      if (res === 'granted') {
        say('浏览器通知权限已开启');
      } else {
        say('未能开启浏览器通知（您可在地址栏左侧权限设置中允许，桌面托盘弹窗仍正常可用）', true);
      }
    } catch (e) {
      say('请求通知权限失败', true);
    }
  }

  function wireSettingsPanel() {
    const btnSave = el('btnNotifSave');
    const btnTest = el('btnNotifTest');
    const btnPerm = el('btnNotifBrowserPerm');
    if (btnSave && !btnSave.dataset.wired) {
      btnSave.dataset.wired = '1';
      btnSave.onclick = saveSettingsFromForm;
    }
    if (btnTest && !btnTest.dataset.wired) {
      btnTest.dataset.wired = '1';
      btnTest.onclick = sendTest;
    }
    if (btnPerm && !btnPerm.dataset.wired) {
      btnPerm.dataset.wired = '1';
      btnPerm.onclick = requestBrowserPermission;
    }
    if (typeof window.loadSettings === 'function' && !window.loadSettings.__v7NotifWrapped) {
      const origLoad = window.loadSettings;
      const wrappedLoad = async function () {
        const res = await origLoad.apply(this, arguments);
        await loadSettings();
        return res;
      };
      wrappedLoad.__v7NotifWrapped = true;
      window.loadSettings = wrappedLoad;
    }
  }

  async function poll(silentOnly) {
    try {
      const url = '/api/notifications/feed?since_id=' + (st.initialized ? st.cursor : 0) + '&limit=25';
      const r = await req(url);
      if (!r || !r.ok) return;
      st.items = r.items || [];
      st.unreadCount = +r.unread_count || 0;
      st.settings = r.settings || st.settings;
      st.autostart = !!r.autostart_enabled;
      st.platform = r.platform || st.platform;
      if (+r.max_id > st.cursor) st.cursor = +r.max_id;

      if (!st.initialized) {
        st.initialized = true;
      } else if (!silentOnly && Array.isArray(r.new_items) && r.new_items.length) {
        const showPopup = !st.settings || st.settings.browser_popup !== false;
        if (showPopup) {
          r.new_items.slice(-3).forEach(it => {
            showFloatingCard(it);
            fireBrowserNative(it);
          });
          if (!st.settings || st.settings.sound !== false) playChime();
        }
      }

      const nextSec = (st.settings && st.settings.poll_seconds) || 20;
      if (nextSec !== st.pollSeconds) schedulePoll(nextSec);

      renderBellLive();
      syncBellBadge();
      paintSettings();
    } catch (e) { /* 静默重试 */ }
  }

  function schedulePoll(sec) {
    st.pollSeconds = Math.max(10, Math.min(300, +sec || 20));
    if (st.pollTimer) clearInterval(st.pollTimer);
    st.pollTimer = setInterval(() => poll(false), st.pollSeconds * 1000);
  }

  function init() {
    ensureStack();
    wireSettingsPanel();
    let tries = 0;
    const waitBell = setInterval(() => {
      tries += 1;
      if (enhanceBell() || tries > 25) clearInterval(waitBell);
    }, 250);
    loadSettings();
    setTimeout(() => poll(true), 900);
    schedulePoll(st.pollSeconds);
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden && st.initialized) poll(false);
    });
  }

  window.TDNotifier = {
    init,
    poll,
    sendTest,
    loadSettings,
    openItem,
    requestBrowserPermission,
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
