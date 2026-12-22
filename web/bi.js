/* 外贸工作台 Pro · 老板 BI 业绩驾驶舱（商机加权漏斗、交互趋势图、国家贡献、业务员龙虎榜） */
(function () {
  'use strict';

  const st = {
    period: 'all', // 'month' | 'quarter' | 'year' | 'all'
    data: null,
  };

  const PERIODS = [
    ['month', '本月'],
    ['quarter', '本季度'],
    ['year', '今年'],
    ['all', '全部累计'],
  ];

  const usd = (v) => '$' + (+v || 0).toLocaleString('en-US', { maximumFractionDigits: 0 });
  const num = (v, d = 1) => (+v || 0).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });

  async function loadBi(silent) {
    try {
      const d = await api('/api/bi/overview?period=' + encodeURIComponent(st.period));
      if (d && d.ok) {
        st.data = d;
        render();
      }
    } catch (e) {
      if (!silent) showError(e);
    }
  }

  function buildTrendSvg(rows) {
    if (!rows || !rows.length) return '<div class="empty">暂无趋势数据</div>';
    const W = 560, H = 205, padL = 48, padR = 20, padT = 20, padB = 30;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;
    const maxUsd = Math.max(1000, ...rows.map((r) => Math.max(r.quotes_usd || 0, r.receipts_usd || 0)));
    const maxInq = Math.max(5, ...rows.map((r) => r.inquiries || 0));
    const step = plotW / rows.length;

    const grids = [0, 0.5, 1].map((t) => {
      const y = padT + plotH * (1 - t);
      const val = Math.round(maxUsd * t);
      return '<line x1="' + padL + '" y1="' + y.toFixed(1) + '" x2="' + (W - padR) + '" y2="' + y.toFixed(1) + '" stroke="var(--line)" stroke-dasharray="' + (t ? '3 3' : 'none') + '"/>' +
        '<text x="' + (padL - 6) + '" y="' + (y + 3).toFixed(1) + '" text-anchor="end" font-size="10" fill="var(--muted)">$' + (val >= 1000 ? Math.round(val / 1000) + 'k' : val) + '</text>';
    }).join('');

    let linePts = '';
    const hits = [];
    const bars = rows.map((r, i) => {
      const cx = padL + step * i + step * 0.5;
      const bw = Math.max(10, Math.min(20, step * 0.28));
      const hQ = Math.max(2, ((r.quotes_usd || 0) / maxUsd) * plotH);
      const hR = Math.max(2, ((r.receipts_usd || 0) / maxUsd) * plotH);
      const yQ = padT + plotH - hQ;
      const yR = padT + plotH - hR;
      const yInq = padT + plotH - ((r.inquiries || 0) / maxInq) * plotH;
      linePts += (i ? ' L' : 'M') + cx.toFixed(1) + ',' + yInq.toFixed(1);
      hits.push(
        '<rect class="bi-hit" data-bi-mi="' + i + '" x="' + (padL + step * i).toFixed(1) + '" y="' + padT + '" width="' + step.toFixed(1) + '" height="' + plotH + '" fill="transparent"/>'
      );
      return '<rect x="' + (cx - bw - 2).toFixed(1) + '" y="' + yQ.toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + hQ.toFixed(1) + '" rx="3" fill="var(--brand)" opacity="0.86"/>' +
        '<rect x="' + (cx + 2).toFixed(1) + '" y="' + yR.toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + hR.toFixed(1) + '" rx="3" fill="var(--green)" opacity="0.88"/>' +
        '<circle cx="' + cx.toFixed(1) + '" cy="' + yInq.toFixed(1) + '" r="3.5" fill="var(--accent)"/>' +
        '<text x="' + cx.toFixed(1) + '" y="' + (H - 8) + '" text-anchor="middle" font-size="10.5" fill="var(--muted)">' + esc(r.month.slice(2)) + '</text>';
    }).join('');

    return '<div class="bi-chart-box bi-trend-wrap" id="biTrendWrap">' +
      '<div class="bi-legend">' +
        '<span><i style="background:var(--brand)"></i>报价总额 (USD)</span>' +
        '<span><i style="background:var(--green)"></i>实际回款 (USD)</span>' +
        '<span><i style="background:var(--accent)"></i>月度询盘数</span>' +
      '</div>' +
      '<svg viewBox="0 0 ' + W + ' ' + H + '" width="100%" height="210" aria-label="近6月报价回款与询盘趋势图">' +
        grids +
        '<rect id="biHoverBand" x="0" y="' + padT + '" width="' + step.toFixed(1) + '" height="' + plotH + '" fill="var(--brand)" opacity="0" pointer-events="none"/>' +
        '<line id="biCrosshair" x1="0" y1="' + padT + '" x2="0" y2="' + (padT + plotH) + '" stroke="var(--brand)" stroke-dasharray="3 3" stroke-width="1.2" opacity="0" pointer-events="none"/>' +
        bars +
        '<path d="' + linePts + '" fill="none" stroke="var(--accent)" stroke-width="2" stroke-linejoin="round" pointer-events="none"/>' +
        hits.join('') +
      '</svg>' +
      '<div class="bi-tip" id="biTrendTip" hidden></div>' +
    '</div>';
  }

  function wireTrendInteractions(rows) {
    const wrap = $('biTrendWrap');
    const tip = $('biTrendTip');
    const band = $('biHoverBand');
    const cross = $('biCrosshair');
    if (!wrap || !tip || !rows || !rows.length) return;
    const svg = wrap.querySelector('svg');
    if (!svg) return;
    const padL = 48, padR = 20, W = 560;
    const step = (W - padL - padR) / rows.length;

    wrap.addEventListener('mousemove', (e) => {
      const hit = e.target.closest('[data-bi-mi]');
      if (!hit) return;
      const i = +hit.dataset.biMi;
      const r = rows[i];
      if (!r) return;
      const cx = padL + step * i + step * 0.5;
      if (band) { band.setAttribute('x', (padL + step * i).toFixed(1)); band.setAttribute('opacity', '0.07'); }
      if (cross) { cross.setAttribute('x1', cx.toFixed(1)); cross.setAttribute('x2', cx.toFixed(1)); cross.setAttribute('opacity', '0.75'); }
      tip.innerHTML =
        '<div class="bi-tip-m">' + esc(r.month) + '</div>' +
        '<div><i style="background:var(--brand)"></i>报价总额：<b>' + usd(r.quotes_usd) + '</b></div>' +
        '<div><i style="background:var(--green)"></i>实际回款：<b>' + usd(r.receipts_usd) + '</b></div>' +
        '<div><i style="background:var(--accent)"></i>新增询盘：<b>' + (r.inquiries || 0) + ' 封</b></div>';
      tip.hidden = false;
      const rect = wrap.getBoundingClientRect();
      const leftPct = ((e.clientX - rect.left) / Math.max(rect.width, 1));
      tip.style.left = leftPct > 0.62 ? 'auto' : Math.min(rect.width - 175, Math.max(8, e.clientX - rect.left + 12)) + 'px';
      tip.style.right = leftPct > 0.62 ? Math.max(8, rect.right - e.clientX + 12) + 'px' : 'auto';
    });

    wrap.addEventListener('mouseleave', () => {
      tip.hidden = true;
      if (band) band.setAttribute('opacity', '0');
      if (cross) cross.setAttribute('opacity', '0');
    });
  }

  function render() {
    const host = $('biBox');
    if (!host) return;
    const d = st.data || { kpis: {}, funnel: [], monthly_trend: [], countries: [], leaderboard: [], funnel_source: 'customers' };
    const k = d.kpis || {};
    const isDeals = d.funnel_source === 'deals';
    const unitTxt = isDeals ? '笔商机' : '家';
    const isMgr = typeof window.tdCan === 'function' ? window.tdCan('manager') : true;

    const convPct = Math.max(0, Math.min(100, Number(k.inquiry_conv_pct || 0)));
    const colPct = Math.max(0, Math.min(100, Number(k.collection_pct || 0)));
    const avgMargin = Number(k.avg_margin_pct || 0);
    const marginTag = avgMargin >= 15
      ? '<span class="tag success">健康 ≥15%</span>'
      : avgMargin >= 10
        ? '<span class="tag blue">达标</span>'
        : '<span class="tag warn">偏低</span>';

    const topBar =
      '<div class="v7-subnav">' +
        '<div class="v7-pill-tabs" id="biPeriodBar">' +
          '<span class="v7-pill-glider" aria-hidden="true"></span>' +
          PERIODS.map(([id, lbl]) =>
            '<button type="button" class="v7-pill-btn' + (st.period === id ? ' on' : '') + '" data-bi-per="' + id + '">' + esc(lbl) + '</button>'
          ).join('') +
        '</div>' +
        '<div class="head-actions">' +
          '<span class="tag ' + (d.scoped ? 'neutral' : 'blue') + '">' + (d.scoped ? '个人业绩视图（已启用私海隔离）' : '全公司经营视图') + '</span>' +
          (isMgr ? '<a class="btn btn-sm btn-primary" href="/api/bi/export.xlsx?period=' + encodeURIComponent(st.period) + '">导出 BI 经营报表 (.xlsx)</a>' : '') +
        '</div>' +
      '</div>';

    const kpis =
      '<div class="stat-grid" style="margin-bottom:14px">' +
        '<div class="stat"><div class="k">询盘总转化率</div><div class="v">' + num(convPct, 1) + '<small>%</small></div>' +
          '<div class="bi-kpi-bar"><i style="width:' + convPct + '%"></i></div>' +
          '<div class="s">' + (k.inquiries_quoted || 0) + ' / ' + (k.inquiries_total || 0) + ' 封已报价成交</div></div>' +
        '<div class="stat"><div class="k" style="display:flex;align-items:center;justify-content:space-between;gap:6px"><span>累计报价总额</span>' + marginTag + '</div>' +
          '<div class="v">' + usd(k.quotes_usd) + '</div><div class="s">' + (k.quotes_count || 0) + ' 份 · 均值毛利 ' + num(avgMargin, 1) + '%</div></div>' +
        '<div class="stat"><div class="k">加权预测商机</div><div class="v">' + usd(k.weighted_pipeline_usd) + '</div>' +
          '<div class="s">' + (isDeals ? '基于真实商机金额与赢率折算' : '按客户阶段赢单概率折算') + '</div></div>' +
        '<div class="stat"><div class="k">合同签约总额</div><div class="v">' + usd(k.contracts_usd) + '</div><div class="s">共 ' + (k.contracts_count || 0) + ' 份有效合同</div></div>' +
        '<div class="stat ok"><div class="k">累计实收回款</div><div class="v">' + usd(k.receipts_usd) + '</div>' +
          '<div class="bi-kpi-bar ok"><i style="width:' + colPct + '%"></i></div>' +
          '<div class="s">回款率 ' + num(colPct, 1) + '% · 未收 ' + usd(k.outstanding_usd) + '</div></div>' +
        '<div class="stat ' + (k.pending_approvals ? 'warn' : '') + '"><div class="k">寄样与低毛利审批</div><div class="v">' + (k.samples_count || 0) + '<small>次</small></div><div class="s">待特批报价 ' + (k.pending_approvals || 0) + ' 份</div></div>' +
      '</div>';

    const funnelArr = d.funnel || [];
    const funnelRows = funnelArr.map((f, idx) => {
      const prevCnt = idx > 0 ? Number(funnelArr[idx - 1].count || 0) : 0;
      const stepPct = idx > 0 && prevCnt > 0 ? Math.round((Number(f.count || 0) / prevCnt) * 100) : null;
      return '<button type="button" class="bi-fn-row bi-fn-btn" data-bi-stage="' + esc(f.stage) + '" title="点击查看「' + esc(f.label) + '」阶段商机">' +
        '<div class="bi-fn-lbl"><b>' + esc(f.label) + '</b><span>' + f.count + ' ' + unitTxt + ' · 权重 ' + f.weight_pct + '%' + (stepPct != null ? ' · 环比 ' + stepPct + '%' : '') + '</span></div>' +
        '<div class="bi-fn-track"><i style="width:' + Math.max(4, f.pct_bar || 0) + '%"></i></div>' +
        '<div class="bi-fn-val">' + usd(f.est_usd) + '</div>' +
      '</button>';
    }).join('');

    const countryRows = (d.countries || []).length ? (d.countries || []).map((co, idx) => {
      const maxC = Math.max(1, ...(d.countries || []).map((x) => x.customers || 0));
      const tier = idx === 0 ? ' is-top1' : (idx <= 2 ? ' is-top3' : '');
      const w = Math.max(6, (co.customers / maxC) * 100);
      return '<div class="ed-rank-row is-static' + tier + '">' +
        '<span class="ed-rank-idx">' + String(idx + 1).padStart(2, '0') + '</span>' +
        '<span class="ed-rank-name">' + esc(co.country) + '</span>' +
        '<span class="ed-rank-track"><i style="width:' + w.toFixed(1) + '%"></i></span>' +
        '<span class="ed-rank-val" style="min-width:86px">' + co.customers + ' 家 / ' + usd(co.contracts_usd) + '</span>' +
      '</div>';
    }).join('') : '<div class="hint">暂无国家分布数据</div>';

    const lbRows = (d.leaderboard || []).length ? (
      '<div class="table-wrap"><table class="table"><thead><tr><th>排名</th><th>业务员</th><th class="num">负责客户</th><th class="num">询盘</th><th class="num">转化率</th><th class="num">报价数</th><th class="num">报价总额(USD)</th><th class="num">平均毛利</th><th class="num">合同签约(USD)</th><th class="num">累计回款(USD)</th></tr></thead><tbody>' +
      d.leaderboard.map((r, i) =>
        '<tr><td><span class="tag ' + (i === 0 ? 'blue' : 'neutral') + '">#' + (i + 1) + '</span></td>' +
          '<td class="cell-main">' + esc(r.owner) + '</td>' +
          '<td class="num">' + r.customers + '</td>' +
          '<td class="num">' + r.inquiries + '</td>' +
          '<td class="num">' + num(r.conv_pct, 1) + '%</td>' +
          '<td class="num">' + r.quotes_count + '</td>' +
          '<td class="num">' + usd(r.quotes_usd) + '</td>' +
          '<td class="num">' + num(r.avg_margin_pct, 1) + '%</td>' +
          '<td class="num"><b>' + usd(r.contracts_usd) + '</b></td>' +
          '<td class="num" style="color:var(--green)"><b>' + usd(r.receipts_usd) + '</b></td></tr>'
      ).join('') +
      '</tbody></table></div>'
    ) : '<div class="td-empty"><b>暂无业务员业绩记录</b>新建客户、保存报价或登记收款后会自动汇总到此榜。</div>';

    host.innerHTML = topBar + kpis +
      '<div class="grid-2">' +
        '<div class="panel"><div class="panel-head"><h2>6 阶段商机加权漏斗</h2><span class="hint">' + (isDeals ? '真实商机驱动 · 点击任意阶段直达看板' : '由初步线索向成交回款逐层推进') + '</span></div><div class="bi-funnel">' + funnelRows + '</div></div>' +
        '<div class="panel"><div class="panel-head"><h2>近 6 个月报价 / 回款与询盘趋势</h2><span class="hint">悬停查看单月明细 · 已折算 USD</span></div>' + buildTrendSvg(d.monthly_trend) + '</div>' +
      '</div>' +
      '<div class="pk-layout" style="grid-template-columns:minmax(0,1.65fr) minmax(0,1fr);margin-top:14px">' +
        '<div class="panel"><div class="panel-head"><h2>业务员业绩龙虎榜</h2><span class="hint">按合同签约额与报价总额实时排序</span></div>' + lbRows + '</div>' +
        '<div class="panel"><div class="panel-head"><h2>重点国家市场贡献 Top 8</h2></div><div class="rank-list">' + countryRows + '</div></div>' +
      '</div>';

    wireTrendInteractions(d.monthly_trend);

    host.onclick = (e) => {
      const pb = e.target.closest('[data-bi-per]');
      if (pb && pb.dataset.biPer !== st.period) {
        st.period = pb.dataset.biPer;
        loadBi();
        return;
      }
      const stgBtn = e.target.closest('[data-bi-stage]');
      if (stgBtn) {
        const stg = stgBtn.dataset.biStage;
        if (typeof go === 'function') go('pipeline');
        setTimeout(() => {
          const col = document.querySelector('#kanban [data-pcol="' + stg + '"]');
          if (col) {
            col.scrollIntoView({ behavior: 'smooth', inline: 'start', block: 'nearest' });
            col.classList.add('v7-col-flash');
            setTimeout(() => col.classList.remove('v7-col-flash'), 800);
          }
        }, 280);
      }
    };

    if (window.TDFramework) {
      requestAnimationFrame(() => {
        if (TDFramework.syncPillGlider) TDFramework.syncPillGlider($('biPeriodBar'));
        if (TDFramework.animateNumbers) TDFramework.animateNumbers(host, '.stat .v');
      });
    }
  }

  if (window.TDFramework) {
    window.TDFramework.registerModule({
      id: 'bi',
      title: '经营 BI 业绩驾驶舱',
      crumb: '商机加权漏斗 · 6 月交互趋势 · 业务员龙虎榜 · Excel 经营报表导出',
      subTabs: [
        { id: 'all', label: '全周期总览', desc: '全部历史经营指标汇总' },
        { id: 'month', label: '本月冲刺看板', desc: '当月询盘、报价与回款实绩' },
        { id: 'year', label: '年度经营大盘', desc: '年度累计合同与商机预测' },
      ],
      setSubTab: async (sub) => { st.period = sub; await loadBi(); },
      load: async (sub) => {
        if (sub && ['month', 'quarter', 'year', 'all'].includes(sub)) st.period = sub;
        await loadBi();
      },
    });
  }
})();
