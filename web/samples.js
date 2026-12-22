/* 外贸工作台 Pro · 客户寄样与国际快递追踪台账 */
(function () {
  'use strict';

  const st = {
    status: 'all',
    q: '',
    data: null,
  };

  const num = (v, d = 2) => (+v || 0).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });

  const TAG_CLS = {
    preparing: 'neutral',
    shipped: 'blue',
    delivered: 'warn',
    feedback_ok: 'success',
    rejected: 'danger',
  };

  async function loadSamples(silent) {
    try {
      const qs = '?status=' + encodeURIComponent(st.status) + '&q=' + encodeURIComponent(st.q);
      const d = await api('/api/samples/list' + qs);
      if (d && d.ok) {
        st.data = d;
        render();
      }
    } catch (e) {
      if (!silent) showError(e);
    }
  }

  function openSampleDrawer(item) {
    const x = item || {
      id: 0, customer_id: '', customer_name: '', contact_person: '', country: '',
      product_desc: '', qty_desc: '2 张 300×300mm 样板', carrier: 'DHL', tracking_no: '',
      sample_fee_usd: 0, courier_fee_cny: 0, fee_payer: '我方承担', shipped_at: '', status: 'preparing', feedback: '',
    };
    const customers = (st.data && st.data.customers) || [];
    const custOpts = '<option value="">手动输入或选择已有客户…</option>' +
      customers.map((c) => '<option value="' + c.id + '"' + (String(x.customer_id) === String(c.id) ? ' selected' : '') + '>' + esc(c.company_name) + (c.country ? ' (' + esc(c.country) + ')' : '') + '</option>').join('');

    const dr = $('drawer');
    if (dr) dr.classList.remove('v7-reader-wide', 'v7-reader-full', 'v7-drawer-wide');
    $('drawerTitle').textContent = x.id ? ('编辑寄样记录 · ' + x.sample_no) : '登记新客户寄样';
    $('drawerFoot').hidden = true;
    $('drawerBody').innerHTML =
      '<form id="smpForm" class="form">' +
        '<label class="field"><span>关联客户档案</span><select class="select" id="smpCustSel" name="customer_id">' + custOpts + '</select></label>' +
        '<div class="form-row">' +
          '<label class="field"><span>客户名称</span><input class="input" id="smpCustName" name="customer_name" value="' + esc(x.customer_name) + '" placeholder="如未选档案请手动填"></label>' +
          '<label class="field"><span>目的国家</span><input class="input" id="smpCountry" name="country" value="' + esc(x.country) + '" placeholder="例如 UAE / Saudi"></label>' +
        '</div>' +
        '<label class="field"><span>样品名称与规格 *</span><input class="input" name="product_desc" value="' + esc(x.product_desc) + '" placeholder="例如 100mm 聚氨酯封边岩棉板 + 暗钉墙板样块" required></label>' +
        '<div class="form-row">' +
          '<label class="field"><span>寄样数量/包装</span><input class="input" name="qty_desc" value="' + esc(x.qty_desc) + '"></label>' +
          '<label class="field"><span>收件联系人</span><input class="input" id="smpContact" name="contact_person" value="' + esc(x.contact_person) + '"></label>' +
        '</div>' +
        '<div class="form-row">' +
          '<label class="field"><span>国际快递商</span><select class="select" name="carrier">' +
            ['DHL', 'FedEx', 'UPS', 'TNT', 'SF', 'EMS', '其他'].map((c) => '<option' + (x.carrier === c ? ' selected' : '') + '>' + c + '</option>').join('') +
          '</select></label>' +
          '<label class="field"><span>快递单号 (AWB)</span><input class="input" name="tracking_no" value="' + esc(x.tracking_no) + '" placeholder="填入后自动生成追踪链接"></label>' +
        '</div>' +
        '<div class="form-row">' +
          '<label class="field"><span>收取样品费 (USD)</span><input type="number" step="0.01" class="input" name="sample_fee_usd" value="' + esc(x.sample_fee_usd) + '"></label>' +
          '<label class="field"><span>国际快递运费 (CNY)</span><input type="number" step="1" class="input" name="courier_fee_cny" value="' + esc(x.courier_fee_cny) + '"></label>' +
        '</div>' +
        '<div class="form-row">' +
          '<label class="field"><span>费用承担方式</span><select class="select" name="fee_payer">' +
            ['我方承担', '客户到付', '客户已付样品/运费', '抵扣首单货款'].map((fp) => '<option' + (x.fee_payer === fp ? ' selected' : '') + '>' + fp + '</option>').join('') +
          '</select></label>' +
          '<label class="field"><span>当前进度</span><select class="select" name="status">' +
            [['preparing', '备样中'], ['shipped', '已寄出'], ['delivered', '已签收'], ['feedback_ok', '客户认可'], ['rejected', '未通过']].map(([k, v]) => '<option value="' + k + '"' + (x.status === k ? ' selected' : '') + '>' + v + '</option>').join('') +
          '</select></label>' +
        '</div>' +
        '<label class="field"><span>客户试样反馈 / 备注</span><textarea class="input" rows="2" name="feedback">' + esc(x.feedback) + '</textarea></label>' +
        '<div class="form-actions"><button type="submit" class="btn btn-primary">保存寄样记录</button></div>' +
      '</form>';

    $('drawer').classList.add('show');
    $('drawerMask').classList.add('show');
    document.body.classList.add('drawer-overlay');

    $('smpCustSel').onchange = () => {
      const cu = customers.find((c) => String(c.id) === String($('smpCustSel').value));
      if (cu) {
        if (!$('smpCustName').value) $('smpCustName').value = cu.company_name || '';
        if (!$('smpCountry').value) $('smpCountry').value = cu.country || '';
        if (!$('smpContact').value) $('smpContact').value = cu.contact_person || '';
      }
    };

    $('smpForm').onsubmit = async (e) => {
      e.preventDefault();
      const body = Object.fromEntries(new FormData(e.target).entries());
      body.id = x.id || 0;
      const r = await api('/api/samples/save', body);
      toast(r.message, !r.ok);
      if (r.ok) { closeDrawer(); await loadSamples(); }
    };
  }

  function render() {
    const host = $('smpBox');
    if (!host) return;
    const d = st.data || { items: [], kpis: {}, statuses: {} };
    const k = d.kpis || {};
    const isMgr = typeof window.tdCan === 'function' ? window.tdCan('manager') : true;

    const topBar =
      '<div class="v7-subnav">' +
        '<div class="v7-pill-tabs" id="smpSubBar">' +
          '<span class="v7-pill-glider" aria-hidden="true"></span>' +
          [['all', '全部寄样'], ['preparing', '备样中'], ['shipped', '在途配送'], ['delivered', '已签收'], ['feedback_ok', '客户认可']].map(([sk, sl]) =>
            '<button type="button" class="v7-pill-btn' + (st.status === sk ? ' on' : '') + '" data-smp-st="' + sk + '">' + esc(sl) + '</button>'
          ).join('') +
        '</div>' +
        '<div class="head-actions">' +
          '<input type="search" class="input" id="smpQuery" value="' + esc(st.q) + '" placeholder="搜单号 / 客户 / 快递号…" style="height:34px;min-width:200px">' +
          '<button type="button" class="btn btn-sm" id="btnSmpSearch">筛选</button>' +
          '<button type="button" class="btn btn-sm btn-primary" id="btnSmpAdd">+ 登记寄样</button>' +
          (isMgr ? '<a class="btn btn-sm" href="/api/samples/export.xlsx">导出台账 (.xlsx)</a>' : '') +
        '</div>' +
      '</div>';

    const kpis =
      '<div class="stat-grid" style="margin-bottom:14px">' +
        '<div class="stat"><div class="k">寄样总批次</div><div class="v">' + (k.total || 0) + '<small>单</small></div><div class="s">已自动关联客户时间线</div></div>' +
        '<div class="stat warn"><div class="k">备样及在途</div><div class="v">' + (k.in_transit || 0) + '<small>单</small></div><div class="s">已签收待确认 ' + (k.delivered || 0) + ' 单</div></div>' +
        '<div class="stat ok"><div class="k">样品已获认可</div><div class="v">' + (k.approved_ok || 0) + '<small>单</small></div><div class="s">可顺势推进大货报价合同</div></div>' +
        '<div class="stat"><div class="k">快递运费支出</div><div class="v">¥' + num(k.total_courier_cny, 0) + '</div><div class="s">实收样品费 $' + num(k.total_fee_usd, 0) + '</div></div>' +
      '</div>';

    const table = (d.items || []).length ? (
      '<div class="table-wrap"><table class="table"><thead><tr><th>寄样单号</th><th>客户与国家</th><th>样品名称 / 数量</th><th>快递单号追踪</th><th class="num">运费(¥) / 收费($)</th><th>状态</th><th>推进与操作</th></tr></thead><tbody>' +
      d.items.map((x) => {
        const cls = TAG_CLS[x.status] || 'neutral';
        const nextBtn = x.status === 'preparing'
          ? '<button type="button" class="btn btn-sm btn-primary" data-smp-go="' + x.id + '" data-next="shipped">标记寄出</button>'
          : x.status === 'shipped'
            ? '<button type="button" class="btn btn-sm btn-primary" data-smp-go="' + x.id + '" data-next="delivered">已签收</button>'
            : x.status === 'delivered'
              ? '<button type="button" class="btn btn-sm btn-primary" data-smp-go="' + x.id + '" data-next="feedback_ok">客户认可</button>'
              : '';
        return '<tr>' +
          '<td><b>' + esc(x.sample_no) + '</b><div class="cell-sub">' + esc(x.shipped_at || (x.created_at || '').slice(0, 10)) + '</div></td>' +
          '<td><div class="cell-main">' + esc(x.customer_name) + '</div><div class="cell-sub">' + esc(x.country || '—') + (x.contact_person ? ' · ' + esc(x.contact_person) : '') + '</div></td>' +
          '<td><div class="cell-main">' + esc(x.product_desc) + '</div><div class="cell-sub">' + esc(x.qty_desc || '') + '</div></td>' +
          '<td><b>' + esc(x.carrier) + '</b> ' + (x.track_url ? '<a class="link smp-track-link" href="' + esc(x.track_url) + '" target="_blank" rel="noopener">' + esc(x.tracking_no) + ' ↗</a>' : '<span class="hint">' + esc(x.tracking_no || '待填单号') + '</span>') +
            '<div class="cell-sub">' + esc(x.fee_payer) + '</div></td>' +
          '<td class="num">¥' + num(x.courier_fee_cny, 0) + '<div class="cell-sub">$' + num(x.sample_fee_usd, 0) + '</div></td>' +
          '<td><span class="tag ' + cls + '">' + esc(x.status_label) + '</span>' + (x.feedback ? '<div class="cell-sub">' + esc(x.feedback) + '</div>' : '') + '</td>' +
          '<td class="nowrap"><div class="head-actions">' + nextBtn +
            '<button type="button" class="btn btn-sm" data-smp-edit="' + x.id + '">编辑</button>' +
            '<button type="button" class="btn btn-sm btn-danger" data-smp-del="' + x.id + '">删</button>' +
          '</div></td>' +
        '</tr>';
      }).join('') +
      '</tbody></table></div>'
    ) : '<div class="td-empty"><b>还没有客户寄样记录</b>点右上角「+ 登记寄样」即可记录快递单号并自动推进客户阶段至「样品/打样」。</div>';

    host.innerHTML = topBar + kpis + '<div class="panel">' + table + '</div>';
    wireEvents(host);
    if (window.TDFramework) {
      requestAnimationFrame(() => {
        if (TDFramework.syncPillGlider) TDFramework.syncPillGlider($('smpSubBar'));
        if (TDFramework.animateNumbers) TDFramework.animateNumbers(host, '.stat .v');
      });
    }
  }

  function wireEvents(host) {
    host.onclick = async (e) => {
      const sb = e.target.closest('[data-smp-st]');
      if (sb) { st.status = sb.dataset.smpSt; await loadSamples(); return; }
      if (e.target.id === 'btnSmpSearch') { st.q = ($('smpQuery') || {}).value || ''; await loadSamples(); return; }
      if (e.target.id === 'btnSmpAdd') return openSampleDrawer(null);
      const ed = e.target.closest('[data-smp-edit]');
      if (ed && st.data) {
        const it = (st.data.items || []).find((r) => String(r.id) === String(ed.dataset.smpEdit));
        if (it) openSampleDrawer(it);
        return;
      }
      const goBtn = e.target.closest('[data-smp-go]');
      if (goBtn) {
        const nextSt = goBtn.dataset.next;
        const fb = nextSt === 'feedback_ok' ? ((await tdPrompt('可顺便登记客户试样反馈：', '板型和颜色确认无误，准备签合同', { title: '登记客户认可反馈' })) ?? '') : '';
        const r = await api('/api/samples/status', { id: +goBtn.dataset.smpGo, status: nextSt, feedback: fb });
        toast(r.message, !r.ok);
        await loadSamples();
        return;
      }
      const dl = e.target.closest('[data-smp-del]');
      if (dl) {
        const sid = +dl.dataset.smpDel;
        const r = await api('/api/samples/delete', { id: sid });
        if (r.ok && typeof undoToast === 'function') {
          undoToast(r.message, null, null, null, {
            onClick: async () => { await api('/api/samples/restore', { id: sid }); toast('已撤销删除'); loadSamples(); },
          });
        } else {
          toast(r.message, !r.ok);
        }
        await loadSamples();
      }
    };
    host.onkeydown = (e) => {
      if (e.target.id === 'smpQuery' && e.key === 'Enter') { st.q = e.target.value || ''; loadSamples(); }
    };
  }

  if (window.TDFramework) {
    window.TDFramework.registerModule({
      id: 'samples',
      title: '客户寄样与快递台账',
      crumb: '国际快递单号追踪 · 样品收费与运费核算 · 自动联动客户打样阶段',
      subTabs: [
        { id: 'all', label: '全部寄样', desc: '全周期客户寄样记录' },
        { id: 'shipped', label: '在途快递', desc: '跟踪 DHL/FedEx/UPS 在途快递' },
        { id: 'feedback_ok', label: '已获认可', desc: '客户试样确认通过可推进签单' },
      ],
      setSubTab: async (sub) => { st.status = sub; await loadSamples(); },
      load: async (sub) => {
        if (sub) st.status = sub;
        await loadSamples();
      },
    });
  }
})();
