/* v5.3.2 · 流程顺手（整体走查后改的）
   1 询盘详情：最常用的「回复 / 报价单 / 建合同 / 加待办」放到要点下面一排，「回复」是主按钮
   2 报价单：品名、数量用要点里读出的；打印后记住这份报价，询盘状态改成「已报价」
   3 合同草稿：合同号按已有编号自动接下一个；金额、币种、标题用刚做的报价；建好后询盘改成「已成交」
   4 登记到账：类型、批次、金额按「下一笔该收的钱」预填
   5 登记出运批次：货值按合同剩余金额预填；最后一批默认扣预付款 */
(function () {
  const $id = (x) => document.getElementById(x);
  const QKEY = (id) => 'td_quote_' + id;
  const store = {
    get(k) { try { return JSON.parse(localStorage.getItem(k) || 'null'); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* 存不了就算了 */ } }
  };
  const factOf = (id, key) => {
    const d = (window.tdFacts || {})[id];
    const f = d && (d.facts || []).find((x) => x.k === key);
    return f && !f.warn ? String(f.v || '') : '';
  };
  const setInquiryStatus = (id, status) => api('/api/inquiry/update', { id, status }).catch(() => null);

  /* ---------- 1 询盘详情的主操作 ---------- */
  const _oi = openInquiry;
  openInquiry = async function (id) {
    await _oi(id);
    const body = $id('drawerBody');
    if (!body || body.querySelector('.inq-acts')) return;
    const anchor = body.querySelector('.facts') || body.querySelector('.detail-title');
    if (!anchor) return;
    const bar = document.createElement('div');
    bar.className = 'inq-acts';
    const q = store.get(QKEY(id));
    bar.innerHTML = '<button class="btn btn-primary" data-ia="reply">回复</button>' +
      '<span class="inq-acts-hint">' + (q ? '已报价 ' + esc(q.cur) + ' ' + Number(q.total).toLocaleString('en-US', { minimumFractionDigits: 2 }) : '') + '</span>';
    ['dQuote', 'dContract', 'dAddTodo'].forEach((k) => {
      const b = $id(k);
      if (!b) return;
      b.classList.remove('btn-sm', 'btn-primary');
      b.textContent = { dQuote: q ? '改报价单' : '做报价单', dContract: '建合同', dAddTodo: '加待办' }[k];
      bar.insertBefore(b, bar.querySelector('.inq-acts-hint'));
    });
    anchor.after(bar);
    bar.querySelector('[data-ia="reply"]').onclick = () => openCompose(id);
  };

  /* ---------- 2 报价单 ---------- */
  const _rows = m7QuoteRows;
  m7QuoteRows = function (d) {
    const saved = store.get(QKEY(d.id));
    if (saved && saved.rows && saved.rows.length) return saved.rows.map((r) => Object.assign({}, r));
    const rows = _rows(d);
    const prod = factOf(d.id, '产品'), qty = factOf(d.id, '数量');
    const mm = String(qty).replace(/,/g, '').match(/\d+(?:\.\d+)?/);
    const n = mm && !/HQ|GP|柜/i.test(qty) ? parseFloat(mm[0]) : 0;    // 40HQ 是柜型，不是数量
    if (rows.length === 1 && !rows[0].desc && prod) rows[0].desc = prod;
    if (rows.length === 1 && n > 0) rows[0].qty = n;
    return rows;
  };
  const _print = m7PrintQuote;
  m7PrintQuote = function (d) {
    const st = (S.m7Quote && S.m7Quote.state) || { rows: [] };
    const total = st.rows.reduce((a, r) => a + (+r.qty || 0) * (+r.price || 0), 0);
    if (total > 0) {
      store.set(QKEY(d.id), { total, cur: ($id('qCur') || {}).value || 'USD', rows: st.rows,
        desc: (st.rows[0] && st.rows[0].desc) || '', at: Date.now() });
      if (!d.status || d.status === 'new' || d.status === 'processing') { setInquiryStatus(d.id, 'quoted'); d.status = 'quoted'; }
    }
    _print(d);
    if (total > 0) toast('报价已记下，询盘标为「已报价」。建合同时会自动带上金额');
  };

  /* ---------- 3 合同草稿 ---------- */
  async function nextContractNo() {
    let items = S.payItems;
    if (!items || !items.length) { try { items = (await api('/api/payments')).items || []; } catch (e) { items = []; } }
    const year = String(new Date().getFullYear());
    let best = null;
    items.forEach((x) => {
      const m = /^(.*?)(\d{4})([-_/]?)(\d+)$/.exec(String(x.contract_no || '').trim());
      if (!m || m[2] !== year) return;
      const n = parseInt(m[4], 10);
      if (!best || n > best.n) best = { pre: m[1], sep: m[3], n, w: m[4].length };
    });
    if (!best) return 'SC-' + year + '-001';
    return best.pre + year + best.sep + String(best.n + 1).padStart(best.w, '0');
  }
  const _cd = openContractDraft;
  openContractDraft = function (d) {
    _cd(d);
    const q = store.get(QKEY(d.id));
    const prod = (q && q.desc) || factOf(d.id, '产品');
    const qty = factOf(d.id, '数量');
    if (prod && $id('cdTitle')) $id('cdTitle').value = (prod + (qty ? ' ' + qty : '')).slice(0, 60);
    if (q && $id('cdValue')) { $id('cdValue').value = Math.round(q.total * 100) / 100; if ($id('cdCur')) $id('cdCur').value = q.cur; }
    nextContractNo().then((no) => { const el = $id('cdNo'); if (el && !el.value) { el.value = no; el.title = '按已有合同号自动接的下一个，可以改'; } });
    const hint = $id('drawerBody').querySelector('.hint');
    if (hint) hint.textContent = q ? '客户、金额、付款条款按询盘和报价带入；合同号已接好，核对后创建。'
      : '客户与付款条款已按询盘带入；合同号已接好，补上金额后创建。';
    const ok = $id('sheetOk'), _click = ok.onclick;
    ok.onclick = async function () {
      const before = S.view;
      await _click.call(this);
      if (S.view === 'payments' && before !== 'payments') {
        setInquiryStatus(d.id, 'closed');
        toast('合同已建好，已打开这份合同；询盘标为「已成交」');
      }
    };
  };

  /* ---------- 4 登记到账：按下一笔该收的钱预填 ---------- */
  const KIND = { bl: 'B/L payment', retention: 'Retention', ret: 'Retention', adv: 'Advance' };
  function expected() {
    const p = S.pay || {}, s = p.summary || {}, c = p.contract || {};
    const advDue = Math.round(((+c.advance_pct || 0) * (+s.contract_total || 0) - (+s.advance_received || 0)) * 100) / 100;
    if (advDue > 0.005 && !(p.batches || []).length) return { type: 'Advance', amount: advDue, why: '预付款还差' };
    const n = s.next_due;
    if (n && n.amount > 0) return { type: KIND[n.kind] || 'Other', batch: n.batch, amount: n.amount, why: '第 ' + n.batch + ' 批' + (/^ret/.test(n.kind) ? '尾款' : '见提单款') };
    if (s.outstanding > 0.005) return { type: (p.batches || []).length ? 'B/L payment' : 'Advance', amount: s.outstanding, why: '合同余款' };
    return null;
  }
  const _pr = openPayReceipt;
  openPayReceipt = function () {
    _pr();
    const e = expected();
    if (!e) return;
    if ($id('prType')) $id('prType').value = e.type;
    if (e.batch && $id('prBatch')) $id('prBatch').value = String(e.batch);
    if ($id('prAmount')) { $id('prAmount').value = e.amount.toFixed(2); $id('prAmount').select && setTimeout(() => $id('prAmount').select(), 50); }
    const f = $id('prAmount') && $id('prAmount').closest('.field');
    if (f && !f.querySelector('.pr-why')) f.insertAdjacentHTML('beforeend', '<small class="pr-why">按「' + esc(e.why) + '」预填，实收多少就改成多少</small>');
  };

  /* ---------- 5 登记出运批次：货值按剩余合同额预填 ---------- */
  const _pb = openPayBatch;
  openPayBatch = function (b) {
    _pb(b);
    if (b) return;                                   // 编辑已有批次不动
    const p = S.pay || {}, s = p.summary || {}, c = p.contract || {};
    const shipped = (p.batches || []).reduce((a, x) => a + (+x.goods_value || 0), 0);
    const left = Math.round(((+s.contract_total || 0) - shipped) * 100) / 100;
    if (left > 0 && $id('pbGoods') && $id('pbGoods').value === '') {
      $id('pbGoods').value = left.toFixed(2);
      const f = $id('pbGoods').closest('.field');
      if (f) f.insertAdjacentHTML('beforeend', '<small class="pr-why">按合同还没出运的金额预填；分几批走就改成这一批的货值</small>');
      if ((c.advance_offset_mode || 'final_batches') !== 'pro_rata' && (+s.advance_balance || 0) > 0 && $id('pbDeduct')) $id('pbDeduct').checked = true;
    }
  };
})();
