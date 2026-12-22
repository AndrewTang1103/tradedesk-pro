/* 外贸工作台 Pro · 商机管道（Deals / Opportunities）：一客多单 · 阶段拖拽 · 金额预测 · 一键转合同 */
(function () {
  'use strict';

  const STAGE_DEF_PROB = {
    lead: 15,
    contacted: 30,
    quoted: 50,
    sample: 70,
    contract: 85,
    won: 100,
    lost: 0,
  };

  const dst = {
    mode: 'kanban', // 'kanban' | 'table'
    closing: 'all', // 'all' | 'month' | 'overdue'
    stageFilter: 'all', // 'all' | 'won' | 'lost'
    owner: 'all',
    q: '',
    dragId: 0,
    data: null,
  };

  if (typeof TITLES === 'object' && TITLES) {
    TITLES.pipeline = ['商机管道', '一客多单 · 阶段拖拽推进 · 金额加权预测 · 赢单一键转合同'];
  }

  function fmtCur(amt, cur) {
    const n = Number(amt || 0);
    const sym = cur === 'CNY' || cur === 'RMB' ? '¥' : cur === 'EUR' ? '€' : cur === 'GBP' ? '£' : '$';
    return sym + n.toLocaleString('en-US', { maximumFractionDigits: 0 }) + (cur && !['USD', 'CNY', 'RMB', 'EUR', 'GBP'].includes(cur) ? ' ' + cur : '');
  }

  function fmtUsd(amt) {
    return '$' + Math.round(Number(amt || 0)).toLocaleString('en-US');
  }

  function showDealDrawer(title, html) {
    $('drawerTitle').textContent = title || '商机详情';
    $('drawerFoot').hidden = true;
    $('drawerBody').innerHTML = html;
    $('drawer').classList.remove('v7-drawer-wide');
    $('drawer').classList.add('show');
    $('drawerMask').classList.add('show');
    document.body.classList.add('drawer-overlay');
  }

  function hideDealDrawer() {
    if (typeof closeDrawer === 'function') closeDrawer();
  }

  async function ensureMetaData() {
    if (dst.data && Array.isArray(dst.data.customers) && Array.isArray(dst.data.stages_meta)) {
      return dst.data;
    }
    const d = await api('/api/deals/list');
    if (d && d.ok) dst.data = d;
    return dst.data || { customers: [], quotations: [], stages_meta: [] };
  }

  async function openDealDrawer(opts) {
    opts = opts || {};
    const meta = await ensureMetaData();
    const cur = opts.item || {};
    const custs = opts.customers || meta.customers || [];
    const quotes = opts.quotations || meta.quotations || [];
    const stagesMeta = meta.stages_meta || [];

    const selCid = +(cur.customer_id || opts.customer_id || 0);
    const selQid = +(cur.quotation_id || opts.quotation_id || 0);
    const curStg = cur.stage || opts.stage || 'quoted';
    const curProb = cur.probability != null ? cur.probability : (STAGE_DEF_PROB[curStg] ?? 50);
    const curCurrency = (cur.currency || 'USD').toUpperCase();
    const defClose = new Date(Date.now() + 21 * 864e5).toISOString().slice(0, 10);

    const custOpts = '<option value="">— 选择客户（建议关联）—</option>' +
      custs.map((c) =>
        '<option value="' + c.id + '"' + (c.id === selCid ? ' selected' : '') + '>' +
        esc(c.company_name + (c.country ? ' · ' + c.country : '')) + '</option>'
      ).join('');

    const buildQuoteOpts = (cidFilter) => '<option value="0">— 可选：关联已有报价单自动带入金额 —</option>' +
      quotes
        .filter((q) => !cidFilter || !q.customer_id || +q.customer_id === +cidFilter || q.id === selQid)
        .map((q) =>
          '<option value="' + q.id + '" data-amt="' + Number(q.total_fx || 0) + '" data-cur="' + esc(q.currency || 'USD') + '" data-qno="' + esc(q.quote_no || '') + '"' + (q.id === selQid ? ' selected' : '') + '>' +
          esc((q.quote_no || ('QT-' + q.id)) + ' · ' + (q.currency || 'USD') + ' ' + Math.round(q.total_fx || 0).toLocaleString('en-US')) + '</option>'
        ).join('');

    const stageOpts = (stagesMeta.length ? stagesMeta : [
      { key: 'lead', label: '初步线索' }, { key: 'contacted', label: '需求确认' },
      { key: 'quoted', label: '正式报价' }, { key: 'sample', label: '寄样 / 验厂' },
      { key: 'contract', label: '合同谈判' }, { key: 'won', label: '赢单成交' }, { key: 'lost', label: '输单关闭' },
    ]).map((s) => '<option value="' + esc(s.key) + '"' + (s.key === curStg ? ' selected' : '') + '>' + esc(s.label) + '</option>').join('');

    const curOpts = ['USD', 'CNY', 'EUR', 'GBP', 'AED', 'SAR'].map((c) =>
      '<option value="' + c + '"' + (c === curCurrency ? ' selected' : '') + '>' + c + '</option>'
    ).join('');

    showDealDrawer(cur.id ? ('编辑商机 · ' + (cur.deal_no || '')) : '新建商机',
      '<form id="dealForm" class="form">' +
        '<input type="hidden" name="id" value="' + (cur.id || 0) + '">' +
        '<input type="hidden" name="quotation_no" id="dlQuoteNo" value="' + esc(cur.quotation_no || '') + '">' +
        '<label class="field"><span>商机名称 *</span><input class="input" name="title" id="dlTitle" required value="' + esc(cur.title || opts.title || '') + '" placeholder="例如：Obeikan 二期 75mm 岩棉夹芯板采购"></label>' +
        '<div class="form-row">' +
          '<label class="field"><span>关联客户（一客可建多单）</span><select class="select" name="customer_id" id="dlCustSel">' + custOpts + '</select></label>' +
          '<label class="field"><span>客户名称（未建档可手填）</span><input class="input" name="customer_name" id="dlCustName" value="' + esc(cur.customer_name || opts.customer_name || '') + '" placeholder="自动带出或手工填写"></label>' +
        '</div>' +
        '<div class="form-row">' +
          '<label class="field"><span>联系代表</span><input class="input" name="contact_person" id="dlContact" value="' + esc(cur.contact_person || '') + '" placeholder="例如：Mr. Ahmad"></label>' +
          '<label class="field"><span>国家 / 地区</span><input class="input" name="country" id="dlCountry" value="' + esc(cur.country || '') + '" placeholder="例如：沙特 / UAE"></label>' +
        '</div>' +
        '<label class="field"><span>关联报价单（选择后可自动填金额）</span><select class="select" name="quotation_id" id="dlQuoteSel">' + buildQuoteOpts(selCid) + '</select></label>' +
        '<div class="form-row">' +
          '<label class="field"><span>预估金额</span><input class="input" type="number" step="0.01" min="0" name="amount" id="dlAmount" value="' + esc(cur.amount != null ? cur.amount : '') + '" placeholder="例如：45000"></label>' +
          '<label class="field"><span>币种</span><select class="select" name="currency" id="dlCurrency">' + curOpts + '</select></label>' +
        '</div>' +
        '<div class="form-row">' +
          '<label class="field"><span>当前阶段</span><select class="select" name="stage" id="dlStageSel">' + stageOpts + '</select></label>' +
          '<label class="field"><span>赢率（%）</span><input class="input" type="number" min="0" max="100" name="probability" id="dlProbInp" value="' + esc(curProb) + '"></label>' +
        '</div>' +
        '<div class="form-row">' +
          '<label class="field"><span>预计签单日</span><input class="input" type="date" name="expected_close" value="' + esc(cur.expected_close || defClose) + '"></label>' +
          '<label class="field"><span>产品与板型摘要</span><input class="input" name="product_summary" value="' + esc(cur.product_summary || '') + '" placeholder="例如：75mm PU/岩棉夹芯板 6200 sqm"></label>' +
        '</div>' +
        '<div class="form-row">' +
          '<label class="field"><span>下一步行动</span><input class="input" name="next_step" value="' + esc(cur.next_step || '') + '" placeholder="例如：跟进客户回签 PI 并安排定金"></label>' +
          '<label class="field"><span>计划行动日期</span><input class="input" type="date" name="next_step_date" value="' + esc(cur.next_step_date || '') + '"></label>' +
        '</div>' +
        '<label class="field" id="dlLostWrap"' + (curStg === 'lost' ? '' : ' hidden') + '><span>输单原因复盘</span><input class="input" name="lost_reason" value="' + esc(cur.lost_reason || '') + '" placeholder="价格竞争 / 交期不符 / 项目搁置…"></label>' +
        '<label class="field"><span>备注与竞争格局</span><textarea class="input textarea" name="notes" rows="2" placeholder="付款条件、客户痛点或决策链说明…">' + esc(cur.notes || '') + '</textarea></label>' +
        '<div class="form-actions" style="display:flex;gap:8px;flex-wrap:wrap">' +
          '<button type="submit" class="btn btn-primary">' + (cur.id ? '保存修改' : '创建商机') + '</button>' +
          (cur.id && !cur.contract_id ? '<button type="button" class="btn" id="btnDlConvert">赢单并转为合同 →</button>' : '') +
          (cur.id && cur.contract_id ? '<button type="button" class="btn" id="btnDlGoContract">查看关联合同 (' + esc(cur.contract_no || ('#' + cur.contract_id)) + ')</button>' : '') +
          (cur.id ? '<button type="button" class="btn btn-danger" id="btnDlDelete" style="margin-left:auto">移入回收站</button>' : '') +
        '</div>' +
      '</form>'
    );

    let probTouched = !!cur.id;
    $('dlProbInp').oninput = () => { probTouched = true; };
    $('dlStageSel').onchange = () => {
      const s = $('dlStageSel').value;
      if (!probTouched && s in STAGE_DEF_PROB) $('dlProbInp').value = STAGE_DEF_PROB[s];
      if ($('dlLostWrap')) $('dlLostWrap').hidden = s !== 'lost';
    };
    $('dlCustSel').onchange = () => {
      const cid = +$('dlCustSel').value;
      const cu = custs.find((x) => +x.id === cid);
      if (cu) {
        if (!$('dlCustName').value || custs.some((x) => x.company_name === $('dlCustName').value)) $('dlCustName').value = cu.company_name || '';
        if (!$('dlContact').value) $('dlContact').value = cu.contact_person || '';
        if (!$('dlCountry').value) $('dlCountry').value = cu.country || '';
      }
      $('dlQuoteSel').innerHTML = buildQuoteOpts(cid);
    };
    $('dlQuoteSel').onchange = () => {
      const opt = $('dlQuoteSel').selectedOptions[0];
      if (!opt || !+opt.value) { $('dlQuoteNo').value = ''; return; }
      $('dlQuoteNo').value = opt.dataset.qno || '';
      const amt = Number(opt.dataset.amt || 0);
      if (amt > 0) $('dlAmount').value = amt;
      if (opt.dataset.cur) $('dlCurrency').value = opt.dataset.cur;
    };

    if ($('btnDlConvert')) {
      $('btnDlConvert').onclick = async () => {
        const r = await api('/api/deals/to_contract', { id: cur.id });
        toast(r.message, !r.ok);
        if (r.ok) {
          hideDealDrawer();
          if (typeof opts.onSaved === 'function') opts.onSaved(r);
          loadPipeline();
        }
      };
    }
    if ($('btnDlGoContract')) {
      $('btnDlGoContract').onclick = () => {
        hideDealDrawer();
        if (typeof go === 'function') go('payments');
        if (typeof selectPayProject === 'function') setTimeout(() => selectPayProject(+cur.contract_id), 350);
      };
    }
    if ($('btnDlDelete')) {
      $('btnDlDelete').onclick = async () => {
        const did = cur.id;
        const r = await api('/api/deals/delete', { id: did });
        if (!r.ok) return toast(r.message, true);
        hideDealDrawer();
        if (typeof undoToast === 'function') {
          undoToast(r.message || '商机已移入回收站', async () => {
            await api('/api/deals/restore', { id: did });
            if (typeof opts.onSaved === 'function') opts.onSaved();
            loadPipeline();
          });
        } else {
          toast(r.message);
        }
        if (typeof opts.onSaved === 'function') opts.onSaved();
        loadPipeline();
      };
    }
    $('dealForm').onsubmit = async (e) => {
      e.preventDefault();
      const fd = Object.fromEntries(new FormData(e.target).entries());
      fd.id = +fd.id || 0;
      fd.customer_id = +fd.customer_id || 0;
      fd.quotation_id = +fd.quotation_id || 0;
      fd.amount = +fd.amount || 0;
      fd.probability = +fd.probability || 0;
      const r = await api('/api/deals/save', fd);
      toast(r.message, !r.ok);
      if (r.ok) {
        hideDealDrawer();
        if (typeof opts.onSaved === 'function') opts.onSaved(r);
        if (typeof S !== 'undefined' && S.view === 'pipeline') loadPipeline();
      }
    };
  }

  function renderDealsKpis(k) {
    const strip = $('dealsKpiStrip');
    if (!strip) return;
    k = k || {};
    strip.innerHTML =
      '<div class="stat-grid v7-deal-kpis">' +
        '<div class="stat"><div class="k">活跃商机总额</div><div class="v">' + fmtUsd(k.open_amount_usd) + '</div><div class="s">共 ' + (k.open_count || 0) + ' 笔推进中商机</div></div>' +
        '<div class="stat"><div class="k">加权预测成交额</div><div class="v">' + fmtUsd(k.weighted_usd) + '</div><div class="s">按各阶段赢率实时折算 USD</div></div>' +
        '<div class="stat"><div class="k">本月预计签单</div><div class="v">' + fmtUsd(k.closing_month_usd) + '</div><div class="s">' + (k.closing_month_count || 0) + ' 笔预计本月收口' + (k.overdue_count ? ' · ' + k.overdue_count + ' 笔已逾期' : '') + '</div></div>' +
        '<div class="stat"><div class="k">累计赢单与赢单率</div><div class="v">' + fmtUsd(k.won_amount_usd) + '</div><div class="s">赢单 ' + (k.won_count || 0) + ' 笔 · 胜率 ' + (k.win_rate_pct || 0) + '%</div></div>' +
      '</div>';
  }

  function renderDealsPipeline() {
    const d = dst.data || { kpis: {}, stages: [], items: [], owners: [] };
    const track = $('kanban');
    const tblWrap = $('dealsTableWrap');
    const barEl = $('pipeToolbar');
    const stgBar = $('pipeStagesBar');
    if (!track) return;

    const isMgr = typeof window.tdCan === 'function' ? window.tdCan('manager') : true;
    if ($('btnDealExport')) $('btnDealExport').hidden = !isMgr;

    renderDealsKpis(d.kpis);
    $('pipelineMeta').textContent = '共 ' + ((d.items || []).length) + ' 笔商机 · 支持拖拽卡片跨阶段推进、一客多单并发与赢单转合同';

    if (barEl) {
      const ownerOpts = '<option value="all">全部负责人</option>' +
        (d.owners || []).map((o) => '<option value="' + esc(o) + '"' + (dst.owner === o ? ' selected' : '') + '>' + esc(o) + '</option>').join('');
      barEl.innerHTML =
        '<div class="v7-pipe-toolbar">' +
          '<div class="v7-pipe-filters">' +
            '<div class="v7-pill-tabs" id="dealViewTabs" role="tablist">' +
              '<span class="v7-pill-glider" aria-hidden="true"></span>' +
              '<button type="button" class="v7-pill-btn' + (dst.mode === 'kanban' ? ' on' : '') + '" data-dmode="kanban">泳道看板</button>' +
              '<button type="button" class="v7-pill-btn' + (dst.mode === 'table' ? ' on' : '') + '" data-dmode="table">商机列表</button>' +
            '</div>' +
            '<input type="search" class="input" id="pipeSearch" value="' + esc(dst.q) + '" placeholder="搜商机名 / 客户 / 报价单 / 下一步…">' +
            '<button type="button" class="chip' + (dst.closing === 'month' ? ' on' : '') + '" id="pipeOnlyMonth">本月预计签单 (' + ((d.kpis && d.kpis.closing_month_count) || 0) + ')</button>' +
            '<button type="button" class="chip' + (dst.closing === 'overdue' ? ' on' : '') + '" id="pipeOnlyOd">已逾期 (' + ((d.kpis && d.kpis.overdue_count) || 0) + ')</button>' +
            ((d.owners || []).length > 1 ? '<select class="select" id="pipeOwnerSel" style="height:34px;min-width:120px">' + ownerOpts + '</select>' : '') +
          '</div>' +
          '<div class="head-actions">' +
            '<button type="button" class="btn btn-sm" id="pipeScrollPrev" title="向左滚动泳道" aria-label="向左滚动泳道">‹</button>' +
            '<button type="button" class="btn btn-sm" id="pipeScrollNext" title="向右滚动泳道" aria-label="向右滚动泳道">›</button>' +
          '</div>' +
        '</div>';
    }

    if (stgBar) {
      stgBar.innerHTML = '<div class="v7-pipe-stages">' + (d.stages || []).map((col) =>
        '<button type="button" class="v7-ps-chip" data-pjump="' + esc(col.key) + '">' +
          '<i style="background:' + esc(col.color || '#64748b') + '"></i>' +
          '<span>' + esc(col.label) + '</span><b>' + col.count + '</b>' +
          '<small>' + fmtUsd(col.amount_usd) + '</small>' +
        '</button>'
      ).join('') + '</div>';
    }

    if (!(d.kpis && d.kpis.total_count)) {
      track.hidden = false;
      if (tblWrap) tblWrap.hidden = true;
      track.innerHTML =
        '<div class="panel" style="width:100%"><div class="td-empty">' +
          '<b>还没有商机记录</b>商机管道用于跟踪每笔具体订单（一家客户可建多笔商机）与预计成交金额。<br>' +
          '<div style="display:flex;gap:8px;justify-content:center;margin-top:12px">' +
            '<button type="button" class="btn btn-primary btn-sm" id="btnEmptyDealNew">+ 新建第一笔商机</button>' +
            '<button type="button" class="btn btn-sm" id="btnEmptyDealSync">从现有客户与报价同步商机</button>' +
          '</div>' +
        '</div></div>';
      wirePipelineDom(track, barEl, stgBar);
      return;
    }

    const stagesMeta = d.stages_meta || [];
    const stageMenu = (curKey) => stagesMeta.map((s) =>
      '<button type="button" class="v7-hm-item' + (s.key === curKey ? ' on' : '') + '" data-dmove="' + esc(s.key) + '">' +
      '<b>' + esc(s.label) + '</b><span>' + s.default_prob + '%</span></button>'
    ).join('');

    if (dst.mode === 'table' && tblWrap) {
      track.hidden = true;
      tblWrap.hidden = false;
      tblWrap.innerHTML =
        '<div class="table-wrap"><table class="table">' +
          '<thead><tr><th>编号</th><th>商机名称</th><th>关联客户</th><th>阶段</th><th>预估金额</th><th>赢率</th><th>加权 USD</th><th>预计签单</th><th>下一步</th><th>操作</th></tr></thead>' +
          '<tbody>' + ((d.items || []).length ? d.items.map((r) =>
            '<tr>' +
              '<td><span class="hint">' + esc(r.deal_no) + '</span></td>' +
              '<td><b>' + esc(r.title) + '</b>' + (r.quotation_no ? '<div class="hint">' + esc(r.quotation_no) + '</div>' : '') + '</td>' +
              '<td>' + (r.customer_id ? '<button type="button" class="link" data-dopen-cust="' + r.customer_id + '">' + esc(r.customer_name) + '</button>' : esc(r.customer_name || '—')) + '</td>' +
              '<td><span class="tag neutral" style="border-left:3px solid ' + esc(r.stage_color) + '">' + esc(r.stage_label) + '</span></td>' +
              '<td class="v7-num">' + esc(fmtCur(r.amount, r.currency)) + '</td>' +
              '<td>' + r.probability + '%</td>' +
              '<td class="v7-num">' + fmtUsd(r.weighted_usd) + '</td>' +
              '<td class="' + (r.overdue ? 'due-t' : '') + '">' + esc(r.expected_close || '—') + '</td>' +
              '<td>' + esc(r.next_step || '—') + '</td>' +
              '<td style="white-space:nowrap">' +
                '<button type="button" class="btn btn-sm" data-dedit="' + r.id + '">编辑</button> ' +
                (!r.contract_id && ['contract', 'won'].includes(r.stage) ? '<button type="button" class="btn btn-sm btn-primary" data-dconvert="' + r.id + '">转合同</button>' : '') +
              '</td>' +
            '</tr>'
          ).join('') : '<tr><td colspan="10" style="text-align:center;padding:24px" class="hint">当前筛选条件下暂无商机</td></tr>') + '</tbody>' +
        '</table></div>';
    } else {
      track.hidden = false;
      if (tblWrap) tblWrap.hidden = true;
      track.innerHTML = (d.stages || []).map((col) =>
        '<div class="v7-pipe-col" data-pcol="' + esc(col.key) + '">' +
          '<div class="v7-pc-accent" style="background:' + esc(col.color || '#64748b') + '"></div>' +
          '<div class="v7-pc-head">' +
            '<div><h3>' + esc(col.label) + '</h3><div class="v7-pipe-col-sum">' + fmtUsd(col.amount_usd) + ' · 加权 ' + fmtUsd(col.weighted_usd) + '</div></div>' +
            '<span class="tag neutral">' + col.count + '</span>' +
          '</div>' +
          '<div class="v7-pc-body">' +
            (col.items && col.items.length ? col.items.map((r) =>
              '<article class="v7-pipe-card v7-deal-card v7-reveal" draggable="true" data-deal-id="' + r.id + '">' +
                '<div class="v7-pk-top">' +
                  '<div class="v7-pk-name" title="' + esc(r.title) + '">' + esc(r.title) + '</div>' +
                  '<span class="tag ' + (r.stage === 'won' ? 'success' : r.probability >= 70 ? 'blue' : 'neutral') + '">' + r.probability + '%</span>' +
                '</div>' +
                '<div class="v7-deal-amt-row">' +
                  '<b class="v7-deal-amt">' + esc(fmtCur(r.amount, r.currency)) + '</b>' +
                  '<span class="hint">' + esc(r.deal_no) + '</span>' +
                '</div>' +
                '<div class="v7-pk-meta">' +
                  (r.customer_id
                    ? '<button type="button" class="link v7-deal-cust" data-dopen-cust="' + r.customer_id + '">' + esc(r.customer_name) + '</button>'
                    : '<span>' + esc(r.customer_name || '未关联客户') + '</span>') +
                  (r.country ? '<span>· ' + esc(r.country) + '</span>' : '') +
                  (r.quotation_no ? '<span class="tag blue">' + esc(r.quotation_no) + '</span>' : '') +
                '</div>' +
                (r.product_summary ? '<div class="hint v7-deal-prod">' + esc(r.product_summary) + '</div>' : '') +
                (r.next_step
                  ? '<div class="v7-pk-next' + (r.overdue ? ' overdue' : '') + '">' + esc(r.next_step) + (r.expected_close ? ' · ' + esc(r.expected_close) : '') + '</div>'
                  : '<div class="hint' + (r.overdue ? ' due-t' : '') + '" style="font-size:12px">预计签单：' + esc(r.expected_close || '未定') + (r.overdue ? '（已逾期）' : '') + '</div>') +
                '<div class="v7-pk-acts">' +
                  '<button type="button" class="btn btn-sm" data-dedit="' + r.id + '">编辑</button>' +
                  (!r.contract_id && ['contract', 'won'].includes(r.stage)
                    ? '<button type="button" class="btn btn-sm btn-primary" data-dconvert="' + r.id + '">转合同</button>'
                    : (r.contract_id ? '<button type="button" class="btn btn-sm" data-dgocontract="' + r.contract_id + '">看合同</button>' : '')) +
                  '<div class="v7-stage-pop" data-dcid="' + r.id + '">' +
                    '<button type="button" class="btn btn-sm" data-ppop-btn>阶段 ▾</button>' +
                    '<div class="v7-hover-menu v7-stage-drop" role="menu">' + stageMenu(col.key) + '</div>' +
                  '</div>' +
                '</div>' +
              '</article>'
            ).join('') : '<div class="hint" style="padding:18px 8px;text-align:center">拖入或在此创建商机</div>') +
          '</div>' +
        '</div>'
      ).join('');
    }

    wirePipelineDom(track, barEl, stgBar);
    if (window.TDFramework && TDFramework.syncPillGlider && $('dealViewTabs')) {
      requestAnimationFrame(() => TDFramework.syncPillGlider($('dealViewTabs')));
    }
    if (window.TDFramework && TDFramework.observeReveals) {
      TDFramework.observeReveals(track);
    }
  }

  async function moveStageAndReload(did, newStage) {
    const r = await api('/api/deals/stage', { id: did, stage: newStage });
    toast(r.message, !r.ok);
    if (r.ok) loadPipeline();
  }

  function wirePipelineDom(track, barEl, stgBar) {
    if (barEl) {
      const vt = $('dealViewTabs');
      if (vt) {
        vt.onclick = (e) => {
          const b = e.target.closest('[data-dmode]');
          if (!b) return;
          dst.mode = b.dataset.dmode;
          renderDealsPipeline();
        };
      }
      const inp = $('pipeSearch');
      if (inp) {
        inp.oninput = () => { dst.q = inp.value; };
        inp.onkeydown = (e) => { if (e.key === 'Enter') loadPipeline(); };
      }
      if ($('pipeOnlyMonth')) $('pipeOnlyMonth').onclick = () => { dst.closing = dst.closing === 'month' ? 'all' : 'month'; loadPipeline(); };
      if ($('pipeOnlyOd')) $('pipeOnlyOd').onclick = () => { dst.closing = dst.closing === 'overdue' ? 'all' : 'overdue'; loadPipeline(); };
      if ($('pipeOwnerSel')) $('pipeOwnerSel').onchange = () => { dst.owner = $('pipeOwnerSel').value; loadPipeline(); };
      if ($('pipeScrollPrev')) $('pipeScrollPrev').onclick = () => track.scrollBy({ left: -340, behavior: 'smooth' });
      if ($('pipeScrollNext')) $('pipeScrollNext').onclick = () => track.scrollBy({ left: 340, behavior: 'smooth' });
    }
    if (stgBar) {
      stgBar.onclick = (e) => {
        const b = e.target.closest('[data-pjump]');
        if (!b) return;
        const col = track.querySelector('[data-pcol="' + b.dataset.pjump + '"]');
        if (col) {
          col.scrollIntoView({ behavior: 'smooth', inline: 'start', block: 'nearest' });
          col.classList.add('v7-col-flash');
          setTimeout(() => col.classList.remove('v7-col-flash'), 700);
        }
      };
    }

    const handleRootClick = async (e) => {
      if (e.target.id === 'btnEmptyDealNew') return openDealDrawer();
      if (e.target.id === 'btnEmptyDealSync') return $('btnDealSyncSeed') && $('btnDealSyncSeed').click();
      const custBtn = e.target.closest('[data-dopen-cust]');
      if (custBtn) {
        e.stopPropagation();
        if (typeof openCustomer === 'function') openCustomer(+custBtn.dataset.dopenCust);
        return;
      }
      const goCon = e.target.closest('[data-dgocontract]');
      if (goCon) {
        e.stopPropagation();
        if (typeof go === 'function') go('payments');
        if (typeof selectPayProject === 'function') setTimeout(() => selectPayProject(+goCon.dataset.dgocontract), 350);
        return;
      }
      const conv = e.target.closest('[data-dconvert]');
      if (conv) {
        e.stopPropagation();
        const r = await api('/api/deals/to_contract', { id: +conv.dataset.dconvert });
        toast(r.message, !r.ok);
        if (r.ok) loadPipeline();
        return;
      }
      const mv = e.target.closest('[data-dmove]');
      if (mv) {
        e.stopPropagation();
        const wrap = mv.closest('[data-dcid]');
        if (wrap) moveStageAndReload(+wrap.dataset.dcid, mv.dataset.dmove);
        return;
      }
      const pbtn = e.target.closest('[data-ppop-btn]');
      if (pbtn) {
        e.stopPropagation();
        const wrap = pbtn.closest('.v7-stage-pop');
        track.querySelectorAll('.v7-stage-pop.open').forEach((w) => { if (w !== wrap) w.classList.remove('open'); });
        if (wrap) wrap.classList.toggle('open');
        return;
      }
      const ed = e.target.closest('[data-dedit]');
      const card = e.target.closest('[data-deal-id]');
      const did = +(ed ? ed.dataset.dedit : (card && !e.target.closest('button') ? card.dataset.dealId : 0));
      if (did > 0) {
        const item = ((dst.data && dst.data.items) || []).find((x) => +x.id === did);
        if (item) openDealDrawer({ item });
      }
    };
    track.onclick = handleRootClick;
    if ($('dealsTableWrap')) $('dealsTableWrap').onclick = handleRootClick;

    // 泳道拖拽换阶段
    track.ondragstart = (e) => {
      const card = e.target.closest('[data-deal-id]');
      if (!card) return;
      dst.dragId = +card.dataset.dealId;
      card.classList.add('dragging');
      if (e.dataTransfer) {
        e.dataTransfer.effectAllowed = 'move';
        e.dataTransfer.setData('text/plain', String(dst.dragId));
      }
    };
    track.ondragend = () => {
      dst.dragId = 0;
      track.querySelectorAll('.dragging').forEach((x) => x.classList.remove('dragging'));
      track.querySelectorAll('.v7-col-drop').forEach((x) => x.classList.remove('v7-col-drop'));
    };
    track.ondragover = (e) => {
      const col = e.target.closest('[data-pcol]');
      if (!col || !dst.dragId) return;
      e.preventDefault();
      if (!col.classList.contains('v7-col-drop')) {
        track.querySelectorAll('.v7-col-drop').forEach((x) => x.classList.remove('v7-col-drop'));
        col.classList.add('v7-col-drop');
      }
    };
    track.ondragleave = (e) => {
      const col = e.target.closest('[data-pcol]');
      if (col && !col.contains(e.relatedTarget)) col.classList.remove('v7-col-drop');
    };
    track.ondrop = (e) => {
      const col = e.target.closest('[data-pcol]');
      if (!col) return;
      e.preventDefault();
      col.classList.remove('v7-col-drop');
      const did = dst.dragId || +(e.dataTransfer ? e.dataTransfer.getData('text/plain') : 0);
      dst.dragId = 0;
      if (did > 0 && col.dataset.pcol) {
        const curItem = ((dst.data && dst.data.items) || []).find((x) => +x.id === did);
        if (!curItem || curItem.stage !== col.dataset.pcol) {
          moveStageAndReload(did, col.dataset.pcol);
        }
      }
    };
  }

  async function loadPipeline() {
    try {
      const qs = new URLSearchParams();
      if (dst.closing && dst.closing !== 'all') qs.set('closing', dst.closing);
      if (dst.stageFilter && dst.stageFilter !== 'all') qs.set('stage', dst.stageFilter);
      if (dst.owner && dst.owner !== 'all') qs.set('owner', dst.owner);
      if (dst.q) qs.set('q', dst.q);
      const d = await api('/api/deals/list?' + qs.toString());
      if (d && d.ok) {
        dst.data = d;
        renderDealsPipeline();
      }
    } catch (e) {
      showError(e);
    }
  }

  window.loadPipeline = loadPipeline;
  window.tdOpenDealDrawer = openDealDrawer;

  if ($('btnPipelineRefresh')) $('btnPipelineRefresh').onclick = () => loadPipeline();
  if ($('btnDealNew')) $('btnDealNew').onclick = () => openDealDrawer();
  if ($('btnDealSyncSeed')) {
    $('btnDealSyncSeed').onclick = async () => {
      const r = await api('/api/deals/seed_from_crm', {});
      toast(r.message, !r.ok);
      if (r.ok) loadPipeline();
    };
  }

  if (window.TDFramework) {
    window.TDFramework.registerModule({
      id: 'pipeline',
      title: '商机管道',
      crumb: '一客多单 · 阶段拖拽推进 · 金额加权预测 · 赢单一键转合同',
      subTabs: [
        { id: 'kanban', label: '泳道看板', desc: '按 7 个销售阶段拖拽推进商机' },
        { id: 'table', label: '商机列表', desc: '全局商机明细表与加权金额核算' },
        { id: 'closing', label: '本月预计签单', desc: '聚焦本月收口重点商机' },
      ],
      setSubTab: async (sub) => {
        if (sub === 'table') { dst.mode = 'table'; dst.closing = 'all'; }
        else if (sub === 'closing') { dst.mode = 'kanban'; dst.closing = 'month'; }
        else { dst.mode = 'kanban'; dst.closing = 'all'; }
        await loadPipeline();
      },
      load: async (sub) => {
        if (sub === 'table') { dst.mode = 'table'; dst.closing = 'all'; }
        else if (sub === 'closing') { dst.mode = 'kanban'; dst.closing = 'month'; }
        await loadPipeline();
      },
    });
  }
})();
