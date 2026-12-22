/* v5.1：理顺操作链路。
   · 合同与收款：直接新建合同；每份合同一条「航线」——走到哪一步、下一步做什么；重复合同提示；合同/项目可删除
   · 客户：档案里可删除；列表多选后可删除、可合并
   · 文档：多选删除；项目文档可删除
   · 首次进入的门面页 */
(function () {
  'use strict';
  const post = (p, b) => api(p, b || {});
  const money = (v, cur) => (cur ? cur + ' ' : '') + (+v || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const canManage = () => !window.tdCan || window.tdCan('manager');
  TITLES.payments = ['合同与收款', '建合同、排付款、出运、收款，一份合同一条线走到结清'];

  /* ================= 合同与收款：重排页面 ================= */
  const view = $('view-payments');
  const zone = (title, sub, id) => { const d = document.createElement('div'); d.className = 'flow-zone'; d.innerHTML = '<h2>' + title + '<small id="' + id + 'Sub">' + (sub || '') + '</small></h2><div class="fz-act" id="' + id + 'Act"></div>'; return d; };
  const z1 = zone('全部合同', '', 'fzAll'), z2 = zone('当前合同', '', 'fzCur');
  const voyage = document.createElement('div'); voyage.className = 'voyage'; voyage.id = 'voyage'; voyage.hidden = true;
  const projPanel = $('payProjPanel'), aging = $('agingPanel'), ship = $('shipBar'), kpis = $('payKpis'), ai = $('aiPanel');
  view.insertBefore(z1, view.firstChild);
  z1.after(projPanel); if (aging) projPanel.after(aging);
  (aging || projPanel).after(z2); z2.after(voyage); if (ship) voyage.after(ship); (ship || voyage).after(kpis);
  const fold = document.createElement('details'); fold.className = 'fold'; fold.id = 'aiFold';
  fold.innerHTML = '<summary>上传水单，自动识别到账 <span class="hint">Excel / PDF / 图片都行；识别结果要你核对后才入账</span></summary>';
  kpis.after(fold); fold.appendChild(ai);
  const h = projPanel.querySelector('.panel-head h2'); if (h) h.firstChild.textContent = '合同列表 ';
  $('fzAllAct').innerHTML = '<button class="btn btn-primary" id="btnNewContract">新建合同</button>';
  const bB = $('btnPayAddBatch'), bR = $('btnPayAddReceipt'), bE = $('btnPayExport');
  bB.textContent = '登记出运批次'; bR.textContent = '登记到账'; bE.textContent = '导出明细';
  [bR, bB, bE].forEach((b) => { b.classList.remove('btn-sm'); $('fzCurAct').appendChild(b); });

  let dups = {};
  async function renderVoyage() {
    const id = S.payId, ct = S.pay && S.pay.contract;
    const has = !!(id && ct);
    [z2, kpis, fold].forEach((e) => { e.hidden = !has; });
    view.querySelectorAll('#aiFold ~ .panel, #aiFold ~ div').forEach((e) => { e.hidden = !has; });
    if (!has) { voyage.hidden = true; return; }
    let f; try { f = await api('/api/ops/contract/flow?id=' + id); } catch (e) { return; }
    if (!f.ok || id !== S.payId) return;
    $('fzCurSub').textContent = (ct.contract_no ? ct.contract_no + '　' : '') + (ct.title || '');
    const n = f.next, cls = n.key === 'settled' ? ' settled' : f.overdue ? ' overdue' : '';
    const label = { receipt: '登记到账', batch: '登记出运批次', plan: '排付款计划' }[n.action];
    voyage.hidden = false;
    voyage.innerHTML = '<div class="voy-line"><ol class="voy-track" aria-label="合同进度">' + f.steps.map((s) =>
      '<li class="voy-step' + (s.done ? ' done' : '') + (s.key === f.current ? ' cur' : '') + '"' + (s.key === f.current ? ' aria-current="step"' : '') + '>' + s.label + '</li>').join('') + '</ol>' +
      '<div class="voy-figs"><div>合同额<b>' + money(f.total, f.currency) + '</b></div><div>已收<b>' + money(f.received) + '</b></div><div class="' + (f.outstanding > 0.005 ? 'out' : '') + '">未收<b>' + money(f.outstanding) + '</b></div></div></div>' +
      '<div class="voy-next' + cls + '"><b>' + esc(n.title) + '</b><p>' + esc(n.hint) + '</p>' + (label ? '<button class="btn btn-primary" data-next="' + n.action + '">' + label + '</button>' : '') + '</div>';
  }
  voyage.addEventListener('click', (e) => {
    const b = e.target.closest('[data-next]'); if (!b) return;
    if (b.dataset.next === 'receipt') openPayReceipt();
    else if (b.dataset.next === 'batch') openPayBatch(null);
    else contractForm(S.pay.contract);
  });

  /* 合同列表：重复提示 + 删除；项目分组：删除 / 合并 */
  function decorateRows() {
    const tbl = $('payProjTable'); if (!tbl) return;
    tbl.querySelectorAll('tr[data-payproj]').forEach((tr) => {
      const id = +tr.dataset.payproj, act = tr.querySelector('.pay-row-act'); if (!act || act.querySelector('.row-del')) return;
      if (dups[id]) { const t = document.createElement('span'); t.className = 'tag warn dup-flag'; t.textContent = '可能重复'; t.title = '有另一份合同的合同号相同，或客户、标题、金额都相同。确认是重复录入的话，删掉其中一份。'; tr.querySelector('.cell-main').appendChild(t); }
      const b = document.createElement('button'); b.className = 'btn btn-sm btn-danger row-del'; b.textContent = '删除'; b.dataset.delContract = id; b.hidden = !canManage(); act.appendChild(b);
    });
    tbl.querySelectorAll('tr.pay-group').forEach((tr) => {
      const m = /^p(\d+)$/.exec(tr.dataset.paygroup || ''); if (!m || tr.querySelector('[data-del-project]') || !canManage()) return;
      const box = tr.querySelector('.pay-group-in'); if (!box) return;
      const others = (S.payProjectOpts || []).filter((o) => o.id !== +m[1]);
      box.insertAdjacentHTML('beforeend', '<span style="flex:1"></span>' + (others.length ? '<select class="pay-assign" data-merge-project="' + m[1] + '" aria-label="并入另一个项目"><option value="">并入其他项目…</option>' + others.map((o) => '<option value="' + o.id + '">' + esc(o.name) + '</option>').join('') + '</select>' : '') +
        '<button class="btn btn-sm btn-danger" data-del-project="' + m[1] + '">删除项目</button>');
    });
    if (!S.payItems || !S.payItems.length) {
      $('payProjTable').innerHTML = '<tbody><tr><td class="empty"><b style="display:block;color:var(--ink);font-size:14px;margin-bottom:6px">还没有合同</b>签了合同就在这里建一份：选客户、填金额和付款方式，之后每一笔到账、每一次出运都记在它下面。<br><button class="btn btn-primary" style="margin-top:14px" data-new-contract>新建合同</button></td></tr></tbody>';
    }
  }
  async function deleteProject(id) {
    let r = await post('/api/ops/project/delete', { id });
    if (r.need_confirm) { if (!(await tdConfirm(r.message + '\n\n确定删除吗？', { title: '删除项目', danger: true }))) return; r = await post('/api/ops/project/delete', { id, confirm: true }); }
    toast(r.message, r.ok === false); if (r.ok) { if (S.project === id) S.project = null; loadView(S.view); }
  }
  view.addEventListener('click', async (e) => {
    try {
      if (e.target.closest('#btnNewContract,[data-new-contract]')) return contractForm(null);
      const dc = e.target.closest('[data-del-contract]');
      if (dc) {
        e.stopPropagation(); const id = +dc.dataset.delContract, it = (S.payItems || []).find((x) => x.id === id) || {};
        const r = await post('/api/payments/delete', { kind: 'contract', id });
        if (r.ok === false) return toast(r.message, true);
        if (S.payId === id) { S.payId = null; S.pay = null; }
        await loadPayments();
        undoToast('合同「' + (it.contract_no || it.title || id) + '」已移入回收站，批次和收款记录一起保留在那里', { kind: 'contract', id }, () => loadPayments());
        return;
      }
      const dp = e.target.closest('[data-del-project]'); if (dp) { e.stopPropagation(); return deleteProject(+dp.dataset.delProject); }
    } catch (err) { showError(err); }
  }, true);
  view.addEventListener('change', async (e) => {
    const s = e.target.closest('[data-merge-project]'); if (!s || !s.value) return;
    const name = s.options[s.selectedIndex].text;
    if (!(await tdConfirm('把这个项目并入「' + name + '」？\n合同、文档和知识树都会搬过去，这个项目本身会消失。', { title: '合并项目', danger: true }))) { s.value = ''; return; }
    try { const r = await post('/api/ops/project/merge', { keep_id: +s.value, merge_id: +s.dataset.mergeProject }); toast(r.message, r.ok === false); loadPayments(); } catch (err) { showError(err); }
  });

  /* 新建合同 / 修改付款方式 */
  const PRESETS = [['30 / 70 / 0', 30, 70, 0], ['50 / 50 / 0', 50, 50, 0], ['100 / 0 / 0', 100, 0, 0], ['30 / 60 / 10', 30, 60, 10], ['0 / 100 / 0', 0, 100, 0]];
  async function contractForm(ct) {
    let custs = [];
    try { custs = (await api('/api/customers')).items || []; } catch (e) { /* 列表取不到时仍可打开 */ }
    const pct = (v, d) => ct ? Math.round((+v || 0) * 1000) / 10 : d;
    openDrawer(ct ? '修改付款方式' : '新建合同', '<form class="flow-form" id="ctForm">' +
      (ct ? '' : '<label class="wide">客户<select class="select" name="customer_id" required><option value="">选择客户…</option>' + custs.map((c) => '<option value="' + c.id + '">' + esc(c.company_name) + '</option>').join('') + '</select></label>' +
        '<label>合同号<input class="input" name="contract_no" maxlength="60" placeholder="例如 SC-2026-041"></label><label>币种<select class="select" name="currency">' + ['USD', 'EUR', 'CNY', 'GBP', 'JPY', 'AUD', 'CAD', 'HKD'].map((c) => '<option>' + c + '</option>').join('') + '</select></label>' +
        '<label class="wide">合同标题<input class="input" name="title" maxlength="120" required placeholder="卖的是什么，例如：保温杯 5000 只"></label>' +
        '<label class="wide">合同金额<input class="input fig" name="original_value" inputmode="decimal" required placeholder="例如 32,000"></label>') +
      '<div class="wide"><div class="flow-sum" style="margin-bottom:6px">付款方式：三段加起来要等于 100%</div><div class="flow-presets">' + PRESETS.map((p, i) => '<button type="button" class="btn btn-sm" data-preset="' + i + '">' + p[0] + '</button>').join('') + '</div></div>' +
      '<div class="wide terms"><label>预付款 %<input class="input" name="advance_pct" inputmode="decimal" value="' + pct(ct && ct.advance_pct, 30) + '"></label><label>见提单付 %<input class="input" name="bl_pct" inputmode="decimal" value="' + pct(ct && ct.bl_pct, 70) + '"></label><label>尾款 / 质保金 %<input class="input" name="retention_pct" inputmode="decimal" value="' + pct(ct && ct.retention_pct, 0) + '"></label></div>' +
      '<label>尾款在提单日后多少天付<input class="input" name="retention_days" inputmode="numeric" value="' + (ct ? ct.retention_days || 0 : 0) + '"></label><div class="flow-sum" id="ctSum" style="align-self:end"></div>' +
      (ct ? '' : '<label class="wide">备注（可不填）<input class="input" name="remark" maxlength="300"></label>') +
      '<div class="wide flow-foot"><button type="button" class="btn" data-cancel>取消</button><button class="btn btn-primary" type="submit">' + (ct ? '保存付款方式' : '建立合同') + '</button></div></form>');
    const f = $('ctForm'), sum = () => { const t = ['advance_pct', 'bl_pct', 'retention_pct'].reduce((a, k) => a + (+f.elements[k].value || 0), 0); const el = $('ctSum'); el.textContent = '合计 ' + t + '%'; el.classList.toggle('bad', Math.abs(t - 100) > 0.01); return t; };
    sum();
    f.addEventListener('input', sum);
    f.addEventListener('click', (e) => {
      if (e.target.closest('[data-cancel]')) return closeDrawer();
      const p = e.target.closest('[data-preset]'); if (!p) return;
      const v = PRESETS[+p.dataset.preset]; f.elements.advance_pct.value = v[1]; f.elements.bl_pct.value = v[2]; f.elements.retention_pct.value = v[3]; sum();
    });
    f.addEventListener('submit', async (e) => {
      e.preventDefault();
      const b = Object.fromEntries(new FormData(f).entries());
      try {
        if (ct) {
          if (Math.abs(sum() - 100) > 0.01) return toast('三段付款比例加起来应该是 100%', true);
          const r = await post('/api/payments/contract', { id: ct.id, advance_pct: b.advance_pct / 100, bl_pct: b.bl_pct / 100, retention_pct: b.retention_pct / 100, retention_days: b.retention_days });
          toast(r.message || '已保存', r.ok === false); if (r.ok !== false) { closeDrawer(); loadPaymentDetail(ct.id); }
          return;
        }
        let r = await post('/api/ops/contract/new', b);
        if (r.duplicate) {
          if (await tdConfirm(r.message, { title: '检测到重复合同', okText: '打开已有合同', cancelText: '仍然新建一份', danger: false })) { closeDrawer(); return selectPayProject(r.duplicate_id); }
          r = await post('/api/ops/contract/new', Object.assign(b, { allow_duplicate: true }));
        }
        if (r.ok === false) return toast(r.message, true);
        closeDrawer(); toast('合同已建立'); S.payId = r.id; await loadPayments(); selectPayProject(r.id);
      } catch (err) { showError(err); }
    });
  }
  window.tdNewContract = () => { go('payments'); setTimeout(() => contractForm(null), 300); };

  const _list = loadPayments;
  loadPayments = async function () {
    try { dups = (await api('/api/ops/contract/duplicates')).duplicates || {}; } catch (e) { dups = {}; }
    await _list(); decorateRows(); renderVoyage();
    $('fzAllSub').textContent = (S.payItems || []).length ? '共 ' + S.payItems.length + ' 份' + (Object.keys(dups).length ? '，其中 ' + Object.keys(dups).length + ' 份可能重复' : '') : '';
  };
  const _detail = loadPaymentDetail;
  loadPaymentDetail = async function (cid) { await _detail(cid); decorateRows(); renderVoyage(); };
  const _rpp = renderPayProjects;
  renderPayProjects = function (items) { const r = _rpp(items); decorateRows(); return r; };

  /* ================= 客户：删除 / 合并 ================= */
  async function deleteCustomers(ids, after) {
    const p = await post('/api/customer/cleanup', { action: 'preview', ids });
    if (!p.ok) return toast(p.message, true);
    const t = p.total, names = p.items.slice(0, 5).map((x) => '· ' + x.name).join('\n') + (p.items.length > 5 ? '\n· 等 ' + p.items.length + ' 家' : '');
    const hang = [['询盘', t.inquiries], ['合同', t.contracts], ['文档', t.documents], ['待办', t.todos], ['跟进', t.follow_ups]].filter((x) => x[1]).map((x) => x[1] + ' ' + x[0]).join('、');
    if (!(await tdConfirm('删除 ' + p.count + ' 家客户？\n' + names + '\n\n' + (hang ? '名下还有：' + hang + '。这些记录不会被删，只是客户档案进回收站。' : '名下没有任何往来记录。') + '\n删除后可以在回收站恢复。', { title: '移入回收站', danger: true }))) return;
    const r = await post('/api/customer/cleanup', { action: 'delete', ids, confirm: true, reason: 'manual' });
    if (r.ok === false) return toast(r.message, true);
    if (after) after();
    if (ids.length === 1) undoToast('客户已移入回收站', { kind: 'customer', id: ids[0] }, () => loadView(S.view));
    else toast(r.message || '已删除 ' + ids.length + ' 家客户，可在回收站恢复');
    loadView(S.view);
  }
  const _open = openCustomer;
  openCustomer = async function (id) {
    await _open(id);
    const body = $('drawerBody'); if (!body || body.querySelector('.cust-danger') || !canManage()) return;
    const box = document.createElement('div'); box.className = 'cust-danger';
    box.innerHTML = '<div class="sec-title" style="margin-top:20px">删除这家客户</div><div class="hint" style="margin-bottom:8px">录重了、录错了的客户可以删掉。删除后进回收站，名下的询盘、合同不受影响，随时能恢复。重复的客户建议用上面的「合并」。</div><button class="btn btn-danger" id="btnCustDelete">删除客户</button>';
    body.appendChild(box);
    $('btnCustDelete').onclick = () => deleteCustomers([+id], closeDrawer).catch(showError);
  };
  if (typeof GRID_DEFS !== 'undefined' && GRID_DEFS.custTable) {
    GRID_DEFS.custTable.bulk.splice(2, 0,
      { t: 'custom', label: '合并所选', run: async (ids) => {
        if (ids.length !== 2) return toast('合并请正好勾选两家客户', true);
        const name = (i) => { const tr = document.querySelector('#custTable tr[data-cust="' + i + '"] .cell-main'); return tr ? tr.textContent : '#' + i; };
        const keepFirst = await tdConfirm('把这两家合并成一家：\n\nA：' + name(ids[0]) + '\nB：' + name(ids[1]) + '\n\n合并后可在「客户查重与合并」里撤销。', { title: '选择保留的客户档案', okText: '保留 A 档案', cancelText: '保留 B 档案', danger: false });
        const r = await post('/api/customer/merge', { keep_id: keepFirst ? ids[0] : ids[1], merge_id: keepFirst ? ids[1] : ids[0], reason: '列表多选合并' });
        toast(r.message || '已合并', r.ok === false);
      } },
      { t: 'custom', label: '删除所选', run: (ids) => deleteCustomers(ids) });
    const _run = gridRunBulk;
    gridRunBulk = async function (tid, idx, value) {
      const def = GRID_DEFS[tid], a = def && (def.bulk || [])[idx];
      if (!a || a.t !== 'custom') return _run(tid, idx, value);
      const ids = gridSelSet(def.key).map(Number); if (!ids.length) return toast('请先勾选记录', true);
      try { await a.run(ids); S.grid.sel[def.key] = []; await loadView(S.view); } catch (e) { showError(e); }
    };
  }

  /* ================= 文档：多选删除 ================= */
  const docSel = new Set();
  function docBar() {
    let bar = $('docBulk');
    if (!bar) { bar = document.createElement('div'); bar.id = 'docBulk'; bar.className = 'doc-bulk'; $('docTable').closest('.table-wrap').before(bar); }
    bar.hidden = !docSel.size;
    bar.innerHTML = '已选 <b class="fig">' + docSel.size + '</b> 个文档 <button class="btn btn-sm btn-danger" id="docBulkDel">删除所选</button><button class="btn btn-sm" id="docBulkClear">取消选择</button>';
  }
  function decorateDocs() {
    const tbl = $('docTable'); if (!tbl || !canManage()) return;
    const hr = tbl.querySelector('thead tr'); if (!hr || hr.querySelector('.doc-chk')) return;
    hr.insertAdjacentHTML('afterbegin', '<th class="doc-chk"><input type="checkbox" id="docAll" aria-label="全选"></th>');
    const seen = new Set();
    tbl.querySelectorAll('tbody tr').forEach((tr) => {
      const d = tr.querySelector('[data-docdel]'); if (!d) { const td = tr.querySelector('td[colspan]'); if (td) td.colSpan = 8; return; }
      seen.add(+d.dataset.docdel);
      tr.insertAdjacentHTML('afterbegin', '<td class="doc-chk"><input type="checkbox" data-docsel="' + d.dataset.docdel + '"' + (docSel.has(+d.dataset.docdel) ? ' checked' : '') + ' aria-label="选择这个文档"></td>');
      d.classList.add('btn-danger');
    });
    [...docSel].forEach((i) => { if (!seen.has(i)) docSel.delete(i); });
    docBar();
  }
  const _docs = loadDocuments;
  loadDocuments = async function () { await _docs.apply(this, arguments); decorateDocs(); };
  $('view-documents').addEventListener('change', (e) => {
    if (e.target.id === 'docAll') { $('docTable').querySelectorAll('[data-docsel]').forEach((c) => { c.checked = e.target.checked; e.target.checked ? docSel.add(+c.dataset.docsel) : docSel.delete(+c.dataset.docsel); }); return docBar(); }
    const c = e.target.closest('[data-docsel]'); if (!c) return;
    c.checked ? docSel.add(+c.dataset.docsel) : docSel.delete(+c.dataset.docsel); docBar();
  });
  $('view-documents').addEventListener('click', async (e) => {
    if (e.target.id === 'docBulkClear') { docSel.clear(); return loadDocuments(); }
    if (e.target.id !== 'docBulkDel') return;
    const ids = [...docSel]; if (!(await tdConfirm('删除所选的 ' + ids.length + ' 个文档？\n会先进回收站，可以恢复。', { title: '批量删除文档', danger: true }))) return;
    let ok = 0;
    for (const id of ids) { try { const r = await post('/api/documents/delete', { id }); if (r.ok !== false) ok++; } catch (err) { /* 继续删其余的 */ } }
    docSel.clear(); toast('已把 ' + ok + ' 个文档移入回收站' + (ok < ids.length ? '，' + (ids.length - ok) + ' 个没删成' : ''), ok < ids.length); loadDocuments();
  });

  /* ================= 项目知识树：删除项目、删除项目文档 ================= */
  const _rdl = renderDocList;
  renderDocList = function () {
    _rdl();
    const docs = (S.tree && S.tree.docs) || [], box = $('docList'); if (!box || !canManage()) return;
    box.querySelectorAll('.doc-item').forEach((el, i) => { if (docs[i]) el.insertAdjacentHTML('beforeend', ' <button class="btn btn-sm btn-danger" data-del-pdoc="' + docs[i].id + '" style="float:right">删除</button>'); });
  };
  const _kn = loadKnowledge;
  loadKnowledge = async function () {
    await _kn();
    if (!canManage()) return;
    $('projectList').querySelectorAll('[data-proj]').forEach((el) => { if (!el.querySelector('[data-del-project]')) el.insertAdjacentHTML('beforeend', '<button class="btn btn-sm btn-danger proj-del" data-del-project="' + el.dataset.proj + '" title="删除这个项目">删除</button>'); });
  };
  $('view-knowledge').addEventListener('click', async (e) => {
    try {
      const dp = e.target.closest('[data-del-project]'); if (dp) { e.stopPropagation(); return deleteProject(+dp.dataset.delProject); }
      const dd = e.target.closest('[data-del-pdoc]'); if (!dd) return;
      let r = await post('/api/ops/projectdoc/delete', { id: +dd.dataset.delPdoc });
      if (r.need_confirm) { if (!(await tdConfirm(r.message, { title: '删除项目文档', danger: true }))) return; r = await post('/api/ops/projectdoc/delete', { id: +dd.dataset.delPdoc, confirm: true }); }
      toast(r.message, r.ok === false); if (r.ok && S.project) selectProject(S.project);
    } catch (err) { showError(err); }
  }, true);

  /* 门面页移到 v53.js（方向 D：首次 A，每天第一次 B） */
})();
