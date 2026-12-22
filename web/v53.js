/* v5.3 · 方向 D 落地（2026-11-17 用户逐步确认的五步设计）
   1 抽屉：一律浮起来从右边滑入，不再停靠在宽屏右侧
   2 门面页：第一次打开用 A（五段路），以后每天第一次打开用 B（今天三件事）
   3 今日工作台：六个数字、三栏、深色「最要紧的一件事」、这一周
   4 合同页右栏：付款计划、文件、最近动态
   5 客户：筛选药丸；询盘：四格要点；技能：写成邮件 */
(function () {
  'use strict';
  const store = { get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }, set(k, v) { try { localStorage.setItem(k, v); } catch (e) {} } };
  const money = (v, cur) => (cur ? cur + ' ' : '') + (+v || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const CN = ['零', '一', '两', '三', '四', '五', '六', '七', '八', '九', '十'];
  const ymd = (d) => d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');

  /* ---------- 1 抽屉 ---------- */
  try { drawerDocked = function () { return false; }; } catch (e) { /* 旧版没有这个函数时忽略 */ }
  const mask = document.getElementById('drawerMask');
  if (mask) mask.addEventListener('click', () => { if (typeof closeDrawer === 'function') closeDrawer(); });

  /* ---------- 2 门面页 ---------- */
  const LEGS = [['询盘', '邮件自动抓进来，认出是哪家客户'], ['报价', '用技能起草回复，往来都留在客户档案里'], ['合同', '选客户、填金额，付款方式点一下就排好'],
    ['出运', '备货、订舱、开船、到港，一步一点'], ['收款', '每笔到账登记一次，过了日期自动出催款']];
  function closeCover(el, then) {
    el.style.transition = 'opacity 260ms ease'; el.style.opacity = '0';
    setTimeout(() => { el.remove(); if (then) then(); }, 260);
  }
  function mount(el) {
    document.body.appendChild(el);
    const onKey = (e) => { if (e.key === 'Escape' && document.body.contains(el)) { document.removeEventListener('keydown', onKey); closeCover(el); } };
    document.addEventListener('keydown', onKey);
  }
  function coverA(d) {
    const c = (d && d.cards) || {};
    const late = ((d && d.due_items) || []).filter((x) => x.late).length;
    const metas = [[c.pending ? c.pending + ' 封待回' : '没有待回的', c.pending_overdue], [c.pending_overdue ? c.pending_overdue + ' 封等了超过 1 天' : '都在 24 小时内', c.pending_overdue],
      [c.contracts_open ? c.contracts_open + ' 份在执行' : '还没有合同', 0], ['在合同页登记', 0], [late ? late + ' 笔已过约定日期' : '没有逾期', late]];
    const el = document.createElement('div');
    el.className = 'cover cover-a'; el.setAttribute('role', 'dialog'); el.setAttribute('aria-label', '外贸工作台');
    el.innerHTML = '<div class="cv-top"><b>外贸工作台</b><span>本机运行，数据存在这台电脑上</span></div>' +
      '<div class="cv-main"><h1 class="cv-up">从一封询盘，<br>到最后一笔尾款。</h1>' +
      '<p class="cv-lede cv-up" style="animation-delay:140ms">一单生意的五段路放在一条线上。每天打开，先看今天该回谁、该催谁、哪批货该走了。</p>' +
      '<div class="cv-act cv-up" style="animation-delay:260ms"><button class="btn btn-primary" data-cv="enter">进入工作台</button><button class="btn btn-text" data-cv="tour">先花两分钟认一遍</button></div>' +
      '<div class="cv-legs">' + LEGS.map((l, i) => '<div class="cv-leg cv-up" style="animation-delay:' + (520 + i * 80) + 'ms"><b>' + l[0] + '</b><span>' + l[1] + '</span><em class="' + (metas[i][1] ? 'due' : '') + '">' + esc(metas[i][0]) + '</em></div>').join('') + '</div>' +
      '<div class="cv-line" aria-hidden="true"><i></i></div></div>' +
      '<div class="cv-foot"><span><b>不联网也能用</b>技能用内置模板直接出稿</span><span><b>局域网多人</b>按角色限制操作</span><span><b>AI 是可选的</b>接了模型写法更灵活</span></div>';
    el.addEventListener('click', (e) => {
      const b = e.target.closest('[data-cv]'); if (!b) return;
      store.set('td_cover_seen', '1'); store.set('td_cover_day', ymd(new Date())); store.set('td_tour_done', '1');
      closeCover(el, b.dataset.cv === 'tour' && window.startTour ? window.startTour : null);
    });
    mount(el);
  }
  function coverB(d) {
    const c = d.cards || {};
    const lateTodos = (d.todos || []).filter((x) => x.late).map((x) => x.title).concat((d.followups || []).filter((x) => x.late).map((x) => (x.next_action || '跟进') + '：' + x.company_name));
    const latePay = (d.due_items || []).filter((x) => x.late);
    const oldest = (d.inquiries || [])[0];
    const waited = (h) => h == null ? '' : h < 24 ? h + ' 小时' : Math.floor(h / 24) + ' 天' + (h % 24 ? ' ' + (h % 24) + ' 小时' : '');
    const three = [
      { n: c.pending || 0, t: '封询盘在等你回', s: oldest ? '最久的一封等了 ' + waited(oldest.hours) : '新询盘同步进来后会出现在这里', due: c.pending_overdue > 0, go: 'inquiries' },
      { n: c.follow_late || 0, t: '件事已经逾期', s: lateTodos.length ? lateTodos.slice(0, 2).join('；') : '今天要做的事都还没过期', due: c.follow_late > 0, go: 'todos' },
      { n: latePay.length, t: '笔回款过了约定日期', s: latePay.length ? money(latePay[0].amount, latePay[0].currency) + '　' + (latePay[0].customer || latePay[0].contract_no || '') : '没有逾期的款', due: latePay.length > 0, go: 'payments' }];
    const k = three.filter((x) => x.n > 0).length;
    const h = new Date().getHours(), hello = h < 11 ? '早上好。' : h < 14 ? '中午好。' : h < 18 ? '下午好。' : '晚上好。';
    const wd = '日一二三四五六'[new Date().getDay()];
    const el = document.createElement('div');
    el.className = 'cover cover-b'; el.setAttribute('role', 'dialog'); el.setAttribute('aria-label', '今天的事');
    el.innerHTML = '<div class="cv-top"><b>外贸工作台</b><span>' + (new Date().getMonth() + 1) + ' 月 ' + new Date().getDate() + ' 日　星期' + wd + '</span></div>' +
      '<div class="cv-split"><div class="cv-left"><p class="cv-hi cv-up">' + hello + '</p>' +
      '<h1 class="cv-up" style="animation-delay:120ms">' + (k ? '今天有' + CN[k] + '件事，<br>要先做。' : '今天没有<br>着急的事。') + '</h1>' +
      '<p class="cv-lede cv-up" style="animation-delay:240ms">' + (k ? '点右边任意一项直接过去处理；做完一件，工作台里就少一件。' : '可以去看看需要推一把的客户，或者跟进一下在谈的报价。') + '</p>' +
      '<div class="cv-act cv-up" style="animation-delay:360ms"><button class="btn btn-primary" data-cv="enter">进入工作台</button><button class="btn btn-text" data-cv="tour">先花两分钟认一遍</button></div></div>' +
      '<div class="cv-right">' + three.map((x, i) => '<button type="button" class="cv-three cv-up" data-cv="go" data-go="' + x.go + '" style="animation-delay:' + (480 + i * 100) + 'ms"><b class="' + (x.due ? 'due' : '') + '">' + x.n + '</b><span><i>' + x.t + '</i><small>' + esc(x.s) + '</small></span></button>').join('') + '</div></div>' +
      '<div class="cv-foot"><span><b>本机运行</b>数据存在这台电脑上</span><span><b>不联网也能用</b>技能用内置模板直接出稿</span><span><b>局域网多人</b>按角色限制操作</span></div>';
    el.addEventListener('click', (e) => {
      const b = e.target.closest('[data-cv]'); if (!b) return;
      store.set('td_cover_day', ymd(new Date()));
      const goto = b.dataset.go;
      closeCover(el, goto ? () => go(goto) : b.dataset.cv === 'tour' && window.startTour ? window.startTour : null);
    });
    mount(el);
  }
  async function cover(kind) {
    let d = null;
    try { d = await api('/api/today'); } catch (e) { /* 取不到数据时门面页照常显示 */ }
    if (kind === 'A' || !d) coverA(d); else coverB(d);
  }
  window.showCover = (kind) => cover(kind || 'A');
  const brand = document.querySelector('.brand');
  if (brand) { brand.style.cursor = 'pointer'; brand.title = '查看门面页'; brand.addEventListener('click', () => cover('A')); }
  // v7.1：标准软件启动链路为「登录页 → 今日工作台主页 → 交互式新手引导」，不再自动弹出全屏门面页劫持主页

  /* ---------- 3 今日工作台（仅在旧版 .td-grid 存在时生效，v7 三幕式由 today.js 接管） ---------- */
  const tv = document.getElementById('view-today');
  const grid = tv && tv.querySelector('.td-grid');
  if (grid) {
    const panels = [...grid.children];
    const row3 = document.createElement('div'); row3.className = 'td-row3';
    panels.slice(0, 3).forEach((p) => row3.appendChild(p));
    const row2 = document.createElement('div'); row2.className = 'td-row2';
    row2.innerHTML = '<button type="button" class="td-urgent" id="tdUrgent" hidden></button>';
    row2.appendChild(panels[3]);
    const week = document.createElement('div'); week.className = 'panel td-week'; week.id = 'tdWeek';
    grid.replaceWith(row3); row3.after(row2); row2.after(week);
    tv.querySelectorAll('.panel-head .link').forEach((b) => { b.textContent = b.textContent.replace(/\s*→\s*$/, ''); });

    async function decorateToday() {
      let d, w;
      try { [d, w] = await Promise.all([api('/api/today'), api('/api/ws/week')]); } catch (e) { return; }
      const u = document.getElementById('tdUrgent');
      if (u && d && d.ok) {
        const lp = (d.due_items || []).filter((x) => x.late)[0];
        const lt = (d.todos || []).filter((x) => x.late)[0];
        const li = (d.inquiries || []).filter((x) => x.overdue)[0];
        let html = '', act = null;
        if (lp) { html = '<small>最要紧的一件事　' + esc(lp.contract_no || '') + '　' + esc(lp.customer || '') + '</small><b>' + esc(lp.kind || '款项') + ' ' + money(lp.amount) + ' 已过约定日期</b>'; act = ['写催款邮件', () => window.tdSkillFor && window.tdSkillFor(lp.customer_id, 'dunning')]; }
        else if (li) { html = '<small>最要紧的一件事　' + esc(li.customer || li.company || li.from_email || '') + '</small><b>' + esc(li.subject || '询盘') + ' 等了超过 1 天</b>'; act = ['回复', () => openCompose(li.id)]; }
        else if (lt) { html = '<small>最要紧的一件事　' + esc(lt.customer || '') + '</small><b>' + esc(lt.title) + '</b>'; act = ['去待办', () => go('todos')]; }
        u.hidden = !html;
        if (html) { u.innerHTML = '<span>' + html + '</span><em>' + act[0] + '</em>'; u.onclick = act[1]; }
      }
      const wk = document.getElementById('tdWeek');
      if (wk && w && w.ok) {
        wk.innerHTML = '<div class="panel-head"><h2>这一周 <span class="hint">' + w.start.slice(5).replace('-', ' 月 ') + ' 日 – ' + w.end.slice(5).replace('-', ' 月 ') + ' 日</span></h2><button class="link" data-goto="calendar">打开周历 / 月历</button></div>' +
          '<div class="wk-strip">' + w.days.map((x) => '<button type="button" class="wk-day' + (x.is_today ? ' today' : '') + '" data-goto="calendar"><span class="wk-h">' + x.weekday + '<b>' + (+x.date.slice(8)) + '</b></span><span class="wk-i">' +
            (x.items.length ? x.items.slice(0, 2).map((i) => esc(i.title)).join('<br>') + (x.items.length > 2 ? '<br>另有 ' + (x.items.length - 2) + ' 件' : '') : '没有安排') + '</span></button>').join('') + '</div>';
      }
    }
    const _lt = window.loadToday;
    window.loadToday = async function (silent) { await _lt(silent); decorateToday(); };
    if (typeof S !== 'undefined' && S.view === 'today') decorateToday();
  }

  /* ---------- 4 合同页右栏 ---------- */
  const pv = document.getElementById('view-payments');
  const voyage = document.getElementById('voyage');
  let rail = null;
  if (pv && voyage) {
    const wrap = document.createElement('div'); wrap.className = 'pay-split';
    const left = document.createElement('div'); left.className = 'pay-left';
    rail = document.createElement('div'); rail.className = 'pay-rail'; rail.id = 'payRail';
    voyage.before(wrap);
    // 从航线卡开始、到页面末尾的「当前合同」部分放进左栏
    let n = voyage;
    const move = [];
    while (n) { move.push(n); n = n.nextElementSibling; }
    move.forEach((x) => left.appendChild(x));
    wrap.appendChild(left); wrap.appendChild(rail);
    // 「全部合同」整段（标题、列表、账龄）挪到当前合同下面
    const zAll = pv.querySelector('.flow-zone'), zCur = [...pv.querySelectorAll('.flow-zone')][1];
    if (zAll && zCur && zAll !== zCur) {
      const block = [];
      let x = zAll;
      while (x && x !== zCur) { block.push(x); x = x.nextElementSibling; }
      wrap.after(...block);
      zAll.classList.add('pay-zone-all');
    }
  }
  async function renderRail() {
    if (!rail) return;
    const id = S.payId;
    rail.hidden = !id;
    if (!id) return;
    let d; try { d = await api('/api/ops/contract/side?id=' + id); } catch (e) { return; }
    if (!d.ok || id !== S.payId) return;
    rail.innerHTML = '<section class="panel"><div class="panel-head"><h2>付款计划</h2></div>' + d.plan.map((p) =>
      '<div class="rail-row"><div><b>' + p.label + '</b><span class="hint">' + p.pct + '%</span><div class="rail-st ' + p.tone + '">' + esc(p.status) + '</div></div><span class="rail-amt">' + money(p.amount) + '</span></div>').join('') + '</section>' +
      '<section class="panel"><div class="panel-head"><h2>文件</h2><button class="link" data-rail-up>上传</button></div>' +
      (d.files.length ? d.files.map((f) => '<a class="rail-row rail-file" href="' + esc(f.url || '#') + '" target="_blank" rel="noopener">' + (f.code ? '<span class="fil-code">' + esc(f.code) + '</span>' : '') + '<span class="rail-fn">' + esc(f.file_name) + '</span><span class="hint">' + esc((f.uploaded_at || '').slice(5, 10)) + '</span></a>').join('')
        : '<div class="hint rail-empty">还没有这份合同的文件。点右上角「上传」会打开这份合同所在项目的抽屉（客户文件夹 › PURCHASE ORDER）。</div>') + '</section>' +
      '<section class="panel"><div class="panel-head"><h2>最近动态</h2></div>' + (d.log.length ? d.log.map((x) => '<div class="rail-log"><span>' + esc(x.ts.slice(5)) + '</span>' + esc(x.text) + '</div>').join('') : '<div class="hint rail-empty">还没有动态</div>') + '</section>';
    const up = rail.querySelector('[data-rail-up]');
    if (up) up.onclick = () => {
      const c = (S.pay && S.pay.contract) || {};
      if (window.openFilingFor && c.customer_id) {      // v5.4：直接打开这份合同所在项目的抽屉
        return window.openFilingFor({ customer_id: c.customer_id, project_id: c.project_id || null, area: c.project_id ? 'PURCHASE ORDER' : '' });
      }
      if (S.docQueue && S.docQueue.length) S.docQueue = [];
      openDocUpload({ contract_id: id, customer_id: c.customer_id || 0, category: 'contract_original',
        note: '合同 ' + (c.contract_no || c.title || ('#' + id)) });
      toast('传上来的文件会挂到合同 ' + (c.contract_no || ('#' + id)));
    };
  }
  const _lpd = loadPaymentDetail;
  loadPaymentDetail = async function (cid) { await _lpd(cid); renderRail(); };
  const _lp = loadPayments;
  loadPayments = async function () { await _lp(); renderRail(); };

  /* ---------- 5a 客户：筛选药丸 ---------- */
  const cv = document.getElementById('view-customers');
  if (cv) {
    const chips = document.createElement('div'); chips.className = 'chips'; chips.id = 'custChips'; chips.setAttribute('role', 'group'); chips.setAttribute('aria-label', '快速筛选');
    cv.insertBefore(chips, cv.firstChild);
    let quick = '';
    async function renderChips() {
      let cats = [];
      try { cats = (await api('/api/ws/custom')).categories || []; } catch (e) { /* 没有分类也照常显示 */ }
      const cur = (document.getElementById('cCat') || {}).value || '';
      const list = [['', '全部'], ['owing', '有未收款'], ['stale', '该跟进了']].concat(cats.map((c) => ['cat:' + c.name, c.name + '　' + c.count]));
      const on = quick || (cur ? 'cat:' + cur : '');
      chips.innerHTML = list.map((x) => '<button type="button" class="chip' + (x[0] === on ? ' on' : '') + '" data-chip="' + esc(x[0]) + '" aria-pressed="' + (x[0] === on) + '">' + esc(x[1]) + '</button>').join('');
    }
    chips.addEventListener('click', (e) => {
      const b = e.target.closest('[data-chip]'); if (!b) return;
      const v = b.dataset.chip, sel = document.getElementById('cCat');
      quick = v === 'owing' || v === 'stale' ? v : '';
      if (sel) sel.value = v.startsWith('cat:') ? v.slice(4) : '';
      loadCustomers();
    });
    const _cq = customerQuery;
    customerQuery = function () { return _cq() + (quick ? '&' + quick + '=1' : ''); };
    const _lc = loadCustomers;
    loadCustomers = async function () { await _lc(); renderChips(); };
  }

  /* ---------- 5b 询盘：四格要点（本地规则先出，接了 DeepSeek 等模型就让模型再读一遍） ---------- */
  function factsHtml(d) {
    const cells = d.facts.map((f) => '<div class="fact"><span>' + esc(f.k) + '</span><b class="' + (f.warn ? 'due-t' : '') + '" title="' + esc(f.v) + '">' + esc(f.v) + '</b></div>').join('');
    const extra = (d.extra || []).map((x) => '<span>' + esc(x.k) + '：' + esc(x.v) + '</span>').join('');
    let foot;
    if (d.engine === 'ai') foot = '<span class="facts-src">' + esc(d.provider || 'AI') + ' 读的</span>' + extra +
      '<button class="link" data-facts-redo>重新读</button>';
    else if (d.ai_ready) foot = '<span class="facts-src">按规则识别</span><button class="link" data-facts-redo>让 ' + esc(d.provider || 'AI') + ' 读</button>';
    else foot = '<span class="facts-src">按规则识别 · 在技能中心接入 DeepSeek 后会更准</span>';
    return (d.summary ? '<p class="facts-sum">' + esc(d.summary) + '</p>' : '') +
      '<div class="facts-grid">' + cells + '</div><div class="facts-foot">' + foot + '</div>';
  }
  async function factsAi(id, box) {
    const foot = box.querySelector('.facts-foot');
    if (foot) foot.innerHTML = '<span class="facts-src facts-busy">正在读这封询盘…</span>';
    let r; try { r = await api('/api/ops/inquiry/facts_ai', { id }); } catch (e) { r = { ok: false, message: e.message || String(e) }; }
    if (!box.isConnected || S.factsId !== id) return;
    if (r && r.ok) { (window.tdFacts = window.tdFacts || {})[id] = r; box.innerHTML = factsHtml(r); bindFacts(id, box); }
    else { if (foot) foot.innerHTML = '<span class="facts-src due-t">' + esc((r && r.message) || '模型没有回应') + '</span><button class="link" data-facts-redo>再试一次</button>'; bindFacts(id, box); }
  }
  function bindFacts(id, box) {
    const b = box.querySelector('[data-facts-redo]'); if (b) b.onclick = () => factsAi(id, box);
  }
  const _oi = openInquiry;
  openInquiry = async function (id) {
    await _oi(id);
    S.factsId = id;
    let d; try { d = await api('/api/ops/inquiry/facts?id=' + id); } catch (e) { return; }
    const body = document.getElementById('drawerBody'); if (!d || !d.ok || !body || body.querySelector('.facts')) return;
    const t = body.querySelector('.detail-title'); if (!t) return;
    (window.tdFacts = window.tdFacts || {})[id] = d;
    const box = document.createElement('div'); box.className = 'facts';
    box.innerHTML = factsHtml(d);
    t.after(box);
    bindFacts(id, box);
    if (window.tdAfterFacts) window.tdAfterFacts(id, box);
    if (d.engine !== 'ai' && d.ai_ready) factsAi(id, box);    // 第一次打开自动读，结果存下来，下次直接用
  };

  /* ---------- 5c 技能结果写成邮件 ---------- */
  window.tdWriteMail = async function (cid, text) {
    text = (text || '').trim(); if (!text) return toast('还没有生成内容', true);
    let subject = '', body = text;
    const m = /^subject\s*[:：]\s*(.+)\n+/i.exec(text);
    if (m) { subject = m[1].trim(); body = text.slice(m[0].length); }
    if (!cid) { location.href = 'mailto:?subject=' + encodeURIComponent(subject) + '&body=' + encodeURIComponent(body); return; }
    let c; try { c = (await api('/api/customers/' + cid)).item; } catch (e) { return showError(e); }
    const inq = (c && c.inquiries || [])[0];
    if (inq) {
      await openCompose(inq.id);
      const b = document.getElementById('cpBody'), s = document.getElementById('cpSubject');
      if (b) { const q = document.getElementById('cpQuote'); b.value = body + (q && q.checked && S.compose && S.compose.quote_block ? S.compose.quote_block : ''); }
      if (s && subject) s.value = subject;
      toast('已放进回复窗口，检查后再发送');
    } else if (c && c.email) {
      location.href = 'mailto:' + encodeURIComponent(c.email) + '?subject=' + encodeURIComponent(subject) + '&body=' + encodeURIComponent(body);
    } else toast('这家客户还没有邮箱，已复制内容，请贴到你的邮箱里', true);
  };
})();
