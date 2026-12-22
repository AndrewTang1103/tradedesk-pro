/* 外贸工作台 Pro · 低毛利报价审批中心（红线规则 + 审批队列 + 放行/驳回日志） */
(function () {
  'use strict';

  const st = {
    status: 'pending', // 'pending' | 'approved' | 'rejected' | 'all'
    data: null,
  };

  const num = (v, d = 2) => (+v || 0).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });

  const STATUS_TAG = {
    pending: ['待主管审批', 'warn'],
    approved: ['已特批放行', 'success'],
    rejected: ['已驳回调价', 'danger'],
  };

  async function refreshBadge() {
    try {
      const d = await api('/api/approvals/list?status=pending');
      const cnt = (d && d.counts && d.counts.pending) || 0;
      const b = $('navApprovals');
      if (b) b.textContent = cnt ? String(cnt) : '';
    } catch (e) {}
  }
  window.tdRefreshApprovalBadge = refreshBadge;

  async function loadApprovals(silent) {
    try {
      const d = await api('/api/approvals/list?status=' + encodeURIComponent(st.status));
      if (d && d.ok) {
        st.data = d;
        const b = $('navApprovals');
        if (b) b.textContent = (d.counts && d.counts.pending) ? String(d.counts.pending) : '';
        render();
      }
    } catch (e) {
      if (!silent) showError(e);
    }
  }

  function render() {
    const host = $('aprBox');
    if (!host) return;
    const d = st.data || { config: { approval_enabled: true, min_margin_pct: 10 }, counts: {}, items: [], logs: [] };
    const cfg = d.config || { approval_enabled: true, min_margin_pct: 10 };
    const cnt = d.counts || {};
    const isMgr = typeof window.tdCan === 'function' ? window.tdCan('manager') : true;

    const ruleBar = isMgr ? (
      '<div class="panel" style="margin-bottom:14px">' +
        '<div class="v7-pf-toolbar" style="margin-bottom:0">' +
          '<div style="display:flex;align-items:center;gap:14px;flex-wrap:wrap">' +
            '<label class="v7-check-row" style="margin:0"><input type="checkbox" id="aprRuleEnabled"' + (cfg.approval_enabled ? ' checked' : '') + '><span><b>开启低毛利强制审批锁</b></span></label>' +
            '<label class="v7-check-row" style="margin:0"><span>公司毛利红线 (%)：</span><input type="number" step="0.5" min="0" max="60" class="input" id="aprRedline" value="' + esc(cfg.min_margin_pct) + '" style="width:86px;height:32px"></label>' +
            '<button type="button" class="btn btn-sm btn-primary" id="btnAprSaveRule">保存红线规则</button>' +
          '</div>' +
          '<span class="hint">业务员保存低于 ' + cfg.min_margin_pct + '% 的报价单时自动锁定导出，需主管放行后才能打正式 PDF 或签合同。</span>' +
        '</div>' +
      '</div>'
    ) : '';

    const tabs =
      '<div class="v7-subnav">' +
        '<div class="v7-pill-tabs" id="aprTabBar">' +
          '<span class="v7-pill-glider" aria-hidden="true"></span>' +
          [['pending', '待我审批'], ['approved', '已特批放行'], ['rejected', '已驳回'], ['all', '全部记录']].map(([k, lbl]) =>
            '<button type="button" class="v7-pill-btn' + (st.status === k ? ' on' : '') + '" data-apr-st="' + k + '">' + esc(lbl) + ' (' + (cnt[k] || 0) + ')</button>'
          ).join('') +
        '</div>' +
      '</div>';

    const rows = (d.items || []).length ? (
      '<div class="table-wrap"><table class="table"><thead><tr><th>报价编号</th><th>客户 / 项目</th><th>申请人</th><th class="num">报价金额</th><th class="num">实测毛利</th><th>审批状态</th><th>说明 / 批注</th><th>操作</th></tr></thead><tbody>' +
      d.items.map((x) => {
        const [tLbl, tCls] = STATUS_TAG[x.approval_status] || ['已提交', 'neutral'];
        return '<tr>' +
          '<td><b>' + esc(x.quote_no) + '</b><div class="cell-sub">' + esc((x.updated_at || '').slice(0, 16)) + '</div></td>' +
          '<td><div class="cell-main">' + esc(x.customer_name || '未关联客户') + '</div><div class="cell-sub">' + esc(x.title) + '</div></td>' +
          '<td>' + esc(x.created_by || '本机') + '</td>' +
          '<td class="num"><b>' + esc(x.currency) + ' ' + num(x.total_fx) + '</b></td>' +
          '<td class="num"><span class="qt-margin-badge ' + (x.margin_pct < cfg.min_margin_pct ? 'low' : 'ok') + '">' + num(x.margin_pct, 1) + '%</span></td>' +
          '<td><span class="tag ' + tCls + '">' + tLbl + '</span>' + (x.approved_by ? '<div class="cell-sub">' + esc(x.approved_by) + '</div>' : '') + '</td>' +
          '<td style="max-width:220px"><span class="hint">' + esc(x.approval_note || '') + '</span></td>' +
          '<td class="nowrap"><div class="head-actions">' +
            (isMgr && x.approval_status === 'pending'
              ? '<button type="button" class="btn btn-sm btn-primary" data-apr-ok="' + x.id + '">批准放行</button>' +
                '<button type="button" class="btn btn-sm btn-danger" data-apr-no="' + x.id + '">驳回</button>'
              : '') +
            '<button type="button" class="btn btn-sm" data-apr-view="' + x.id + '">打开报价单</button>' +
          '</div></td>' +
        '</tr>';
      }).join('') +
      '</tbody></table></div>'
    ) : '<div class="td-empty"><b>当前列表没有低毛利审批单</b>当业务员保存低于 ' + cfg.min_margin_pct + '% 红线的报价时会自动进入这里。</div>';

    const logHtml = (d.logs || []).length ? (
      '<div class="panel" style="margin-top:14px"><div class="panel-head"><h2>审批审计台账</h2><span class="hint">最近 80 条红线触发与特批记录</span></div>' +
        '<div class="table-wrap"><table class="table"><thead><tr><th>时间</th><th>报价单号</th><th>动作</th><th class="num">实测毛利</th><th class="num">当时红线</th><th>操作人</th><th>审批意见</th></tr></thead><tbody>' +
        d.logs.map((l) =>
          '<tr><td class="nowrap">' + esc(l.ts) + '</td><td><b>' + esc(l.quote_no) + '</b></td><td><span class="tag neutral">' + esc(l.action) + '</span></td><td class="num">' + num(l.margin_pct, 1) + '%</td><td class="num">' + num(l.redline_pct, 1) + '%</td><td>' + esc(l.actor) + '</td><td class="hint">' + esc(l.note) + '</td></tr>'
        ).join('') +
        '</tbody></table></div></div>'
    ) : '';

    host.innerHTML = ruleBar + tabs + '<div class="panel">' + rows + '</div>' + logHtml;
    wireEvents(host);
    if (window.TDFramework) {
      requestAnimationFrame(() => {
        if (TDFramework.syncPillGlider) TDFramework.syncPillGlider($('aprTabBar'));
      });
    }
  }

  function wireEvents(host) {
    host.onclick = async (e) => {
      const tb = e.target.closest('[data-apr-st]');
      if (tb) { st.status = tb.dataset.aprSt; await loadApprovals(); return; }
      if (e.target.id === 'btnAprSaveRule') {
        const r = await api('/api/approvals/config', {
          approval_enabled: !!($('aprRuleEnabled') && $('aprRuleEnabled').checked),
          min_margin_pct: +($('aprRedline') || {}).value || 10.0,
        });
        toast(r.message, !r.ok);
        await loadApprovals();
        return;
      }
      const okBtn = e.target.closest('[data-apr-ok]');
      if (okBtn) {
        const note = (await tdPrompt('审批意见（可选，如：战略大客户首单特批放行）：', '同意特价放行', { title: '特批放行报价单' }));
        if (note === null) return;
        const r = await api('/api/approvals/decide', { quotation_id: +okBtn.dataset.aprOk, decision: 'approved', note: note || '' });
        toast(r.message, !r.ok);
        await loadApprovals();
        return;
      }
      const noBtn = e.target.closest('[data-apr-no]');
      if (noBtn) {
        const note = await tdPrompt('请输入驳回原因与建议调整幅度：', '毛利过低，请上调单价或核算海运', { title: '驳回低毛利报价单' });
        if (note === null) return;
        const r = await api('/api/approvals/decide', { quotation_id: +noBtn.dataset.aprNo, decision: 'rejected', note });
        toast(r.message, !r.ok);
        await loadApprovals();
        return;
      }
      const vw = e.target.closest('[data-apr-view]');
      if (vw && window.tdOpenQuotationById) {
        window.tdOpenQuotationById(+vw.dataset.aprView);
      }
    };
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', refreshBadge);
  else setTimeout(refreshBadge, 600);

  if (window.TDFramework) {
    window.TDFramework.registerModule({
      id: 'approvals',
      title: '低毛利报价审批',
      crumb: '公司毛利红线管控 · 自动锁定导出 · 主管特批放行与日志审计',
      subTabs: [
        { id: 'pending', label: '待审批队列', desc: '急需主管审批放行的特价报价' },
        { id: 'all', label: '全部审批台账', desc: '含已特批、已驳回与完整审计' },
      ],
      setSubTab: async (sub) => { st.status = sub; await loadApprovals(); },
      load: async (sub) => {
        if (sub) st.status = sub;
        await loadApprovals();
      },
    });
  }
})();
