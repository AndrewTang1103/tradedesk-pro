/* v5.0 第二批：未收款账龄、出运进度、合同导出 Word、客户档案里的合同与收款。
   通过包一层现有函数接入，不改 app.js 里的原有逻辑。 */
(function () {
  'use strict';
  const amt = (v, cur) => esc(cur || '') + ' ' + (+v || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const SHIP = [['', '未安排'], ['preparing', '备货中'], ['booked', '已订舱'], ['shipped', '已出运'], ['arrived', '已到港'], ['delivered', '已签收']];
  const shipTag = (k, label) => '<span class="tag ' + (k === 'delivered' || k === 'arrived' ? 'success' : k ? 'progress' : 'neutral') + '">' + esc(label || '未安排') + '</span>';

  /* ---------- 合同与收款页：账龄面板 + 出运进度条 ---------- */
  const view = document.getElementById('view-payments');
  const head = view.querySelector('.pay-head');
  const ship = document.createElement('div');
  ship.className = 'ship-bar'; ship.id = 'shipBar'; ship.hidden = true;
  head.insertAdjacentElement('afterend', ship);
  const aging = document.createElement('div');
  aging.className = 'panel aging-panel'; aging.id = 'agingPanel';
  ship.insertAdjacentElement('afterend', aging);

  async function loadAging() {
    let d;
    try { d = await api('/api/receivable/aging'); } catch (e) { return; }
    if (!d || !d.ok) return;
    if (!d.items.length) { aging.innerHTML = '<div class="panel-head"><h2>未收款账龄</h2></div><div class="td-empty"><b>没有未收的款</b>所有合同都已收齐，或还没有建合同。</div>'; return; }
    const bars = d.totals.map((t) => {
      const seg = t.buckets.filter((b) => b.amount > 0).map((b) => '<i class="ag-' + b.key + '" style="flex:' + b.amount + '" title="' + esc(b.label) + ' ' + amt(b.amount, t.currency) + '"></i>').join('');
      const leg = t.buckets.filter((b) => b.amount > 0).map((b) => '<span><i class="ag-' + b.key + '"></i>' + esc(b.label) + ' <b>' + amt(b.amount, '') + '</b></span>').join('');
      return '<div class="ag-row"><div class="ag-sum"><b>' + amt(t.total, t.currency) + '</b><span class="hint">' + (t.overdue > 0 ? '其中已逾期 ' + amt(t.overdue, '') : '没有逾期') + '</span></div>' +
        '<div class="ag-bar">' + seg + '</div><div class="ag-leg">' + leg + '</div></div>';
    }).join('');
    const rows = d.items.slice(0, 8).map((x) => '<tr data-aging="' + x.contract_id + '"><td>' + esc(x.contract_no) + '</td><td>' + esc(x.customer || '—') + '</td><td>' + esc(x.kind_label) +
      '</td><td class="num">' + amt(x.amount, x.currency) + '</td><td>' + esc(x.date || '—') + '</td><td>' +
      (x.bucket === 'unscheduled' ? '<span class="tag neutral">未排期</span>' : x.days > 0 ? '<span class="tag ' + (x.days > 30 ? 'danger' : 'warn') + '">逾期 ' + x.days + ' 天</span>' : '<span class="tag neutral">未到期</span>') +
      '</td><td>' + shipTag(x.ship_status, x.ship_label) + '</td></tr>').join('');
    aging.innerHTML = '<div class="panel-head"><h2>未收款账龄 <span class="hint">按约定付款日计算，逾期越久越靠前</span></h2>' +
      (d.overdue_count ? '<button class="btn btn-sm" id="btnDun">为 ' + d.overdue_count + ' 笔逾期款建催款待办</button>' : '') + '</div>' + bars +
      '<div class="table-wrap"><table class="table ag-table"><thead><tr><th>合同</th><th>客户</th><th>款项</th><th class="num">未收金额</th><th>约定日期</th><th>状态</th><th>出运</th></tr></thead><tbody>' + rows + '</tbody></table></div>' +
      (d.items.length > 8 ? '<div class="hint" style="margin-top:8px">另有 ' + (d.items.length - 8) + ' 笔未显示</div>' : '');
  }
  aging.addEventListener('click', async (e) => {
    if (e.target.id === 'btnDun') {
      try { const r = await api('/api/receivable/dun', {}); toast(r.message || '已处理', r.ok === false); if (r.created && typeof loadTodoBadge === 'function') loadTodoBadge(); }
      catch (err) { showError(err); }
      return;
    }
    const tr = e.target.closest('[data-aging]');
    if (tr) { selectPayProject(+tr.dataset.aging); view.querySelector('.pay-head').scrollIntoView({ behavior: 'smooth', block: 'start' }); }
  });

  function renderShip() {
    const c = S.pay && S.pay.contract;
    if (!c) { ship.hidden = true; return; }
    ship.hidden = false;
    ship.innerHTML = '<span class="ship-l">出运进度</span>' +
      '<div class="ship-steps">' + SHIP.slice(1).map(([k, t], i) => {
        const cur = SHIP.findIndex((x) => x[0] === (c.ship_status || ''));
        return '<button type="button" class="ship-step' + (i + 1 <= cur ? ' done' : '') + (i + 1 === cur ? ' cur' : '') + '" data-ship="' + k + '">' + t + '</button>';
      }).join('') + '</div>' +
      '<label class="ship-f">预计开船 <input type="date" id="shipEtd" value="' + esc(c.etd || '') + '"></label>' +
      '<label class="ship-f">预计到港 <input type="date" id="shipEta" value="' + esc(c.eta || '') + '"></label>' +
      '<span class="ship-sp"></span>' +
      '<a class="btn btn-sm" id="btnContractDocx" href="/api/payments/contract.docx?id=' + c.id + '">导出合同 Word</a>';
  }
  async function saveShip(status) {
    const c = S.pay && S.pay.contract; if (!c) return;
    const body = { id: c.id, ship_status: status === undefined ? (c.ship_status || '') : status, etd: $('shipEtd').value, eta: $('shipEta').value, ship_note: c.ship_note || '' };
    try {
      const r = await api('/api/payments/shipping', body);
      if (!r.ok) { toast(r.message || '没有保存成功', true); return; }
      Object.assign(c, body); renderShip(); toast('出运进度：' + (r.ship_label || '已保存')); loadAging();
    } catch (e) { showError(e); }
  }
  ship.addEventListener('click', (e) => {
    const b = e.target.closest('[data-ship]'); if (!b) return;
    const c = S.pay.contract;
    saveShip(c.ship_status === b.dataset.ship ? '' : b.dataset.ship);      // 再点一次当前步骤 = 取消
  });
  ship.addEventListener('change', (e) => { if (e.target.id === 'shipEtd' || e.target.id === 'shipEta') saveShip(); });

  const _detail = loadPaymentDetail;
  loadPaymentDetail = async function (cid) { await _detail(cid); renderShip(); };
  const _list = loadPayments;
  loadPayments = async function () { await _list(); loadAging(); if (!S.payItems || !S.payItems.length) ship.hidden = true; };

  /* ---------- 客户档案：合同与收款 ---------- */
  let seq = 0;
  const _cust = openCustomer;
  openCustomer = async function (id) {
    const my = ++seq;
    await _cust(id);
    let d;
    try { d = await api('/api/customer/contracts?id=' + id); } catch (e) { return; }
    if (my !== seq || !d || !d.ok) return;
    const body = $('drawerBody'); if (!body) return;
    const first = body.querySelector('.sec-title'); if (!first) return;
    const box = document.createElement('div');
    box.className = 'cust-pay';
    box.innerHTML = '<div class="sec-title">合同与收款</div>' + (d.items.length ? d.items.map((x) =>
      '<div class="cp-row" data-cp="' + x.id + '" tabindex="0"><div class="cp-main"><div class="cp-t">' + esc(x.contract_no || x.title) + ' <span class="hint">' + esc(x.contract_no ? x.title : '') + '</span></div>' +
      '<div class="cp-bar"><i style="width:' + Math.min(100, Math.round((x.received_pct || 0) * 100)) + '%"></i></div>' +
      '<div class="cp-s">合同额 ' + amt(x.contract_total, x.currency) + ' · 已收 ' + amt(x.received_total, '') + ' · <b class="' + (x.outstanding > 0 ? 'cp-out' : '') + '">未收 ' + amt(x.outstanding, '') + '</b>' +
      (x.next_due_date ? ' · 下一期 ' + esc(x.next_due_date) : '') + '</div></div>' + shipTag(x.ship_status, x.ship_label) + '</div>').join('') +
      (d.receipts.length ? '<div class="cp-rc">最近到账：' + d.receipts.slice(0, 3).map((r) => esc(r.date) + ' ' + amt(r.amount, r.currency)).join('；') + '</div>' : '')
      : '<div class="hint">这家客户还没有合同。在「合同与收款」里新建合同并选择这家客户后，会显示在这里。</div>');
    first.parentNode.insertBefore(box, first);
    box.addEventListener('click', (e) => {
      const r = e.target.closest('[data-cp]'); if (!r) return;
      if (typeof closeDrawer === 'function') closeDrawer();
      go('payments'); setTimeout(() => selectPayProject(+r.dataset.cp), 400);
    });
  };
})();
