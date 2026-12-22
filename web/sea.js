/* 外贸工作台 Pro · 客户公海池（卡片抽屉式重构 + 横向容量条 + 审计时间线） */
(function () {
  'use strict';

  const STAGE_LABEL = {
    lead: '线索',
    contacted: '已联系',
    quoted: '已报价',
    sample: '寄样中',
    contract: '合同推进',
    won: '已成交',
    lost: '已流失',
  };

  const st = {
    sub: 'pool', // 'pool' | 'overdue' | 'logs'
    q: '',
    data: null,
  };

  async function loadSea(force) {
    try {
      const qs = st.q ? ('?q=' + encodeURIComponent(st.q)) : '';
      const d = await api('/api/sea/list' + qs);
      if (d && d.ok) {
        st.data = d;
        render();
      }
    } catch (e) {
      if (!force) showError(e);
    }
  }

  function openSeaPreviewDrawer(item, users, isMgr) {
    if (!item) return;
    const opts = (users || []).map((u) => '<option value="' + u.id + '">' + esc(u.name || u.username) + '</option>').join('');
    $('drawerTitle').textContent = '公海客户档案 · ' + item.company_name;
    $('drawerFoot').hidden = true;
    $('drawer').classList.remove('v7-drawer-wide');
    $('drawerBody').innerHTML =
      '<div class="v7-c360-hero">' +
        '<div class="v7-c360-hname">' + esc(item.company_name) + '</div>' +
        '<div class="hint">' + esc([item.country || '未标注国家', item.contact_person || '无主联系人', item.email || ''].filter(Boolean).join(' · ')) + '</div>' +
        '<div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px">' +
          '<span class="tag neutral">' + esc(item.importance || 'B') + ' 级</span>' +
          '<span class="tag blue">' + esc(STAGE_LABEL[item.stage] || item.stage || '线索') + '</span>' +
          '<span class="tag warn">询盘 ' + (item.inquiry_count || 0) + ' 封</span>' +
        '</div>' +
      '</div>' +
      '<div class="panel" style="margin-top:14px">' +
        '<div class="panel-head"><h2>进入公海原因与跟进记录</h2></div>' +
        '<div class="v7-vc-detail">' +
          '<div><b>退回/释放说明：</b>' + esc(item.pool_reason || '长期无主动跟进 / 管理员释放公海') + '</div>' +
          '<div><b>最近活动日期：</b>' + esc((item.last_act || '').slice(0, 16) || '尚无近期活动') + '</div>' +
        '</div>' +
        '<div class="form-actions" style="margin-top:14px">' +
          '<button type="button" class="btn btn-primary" id="seaDrvClaim">立即认领到我名下</button>' +
          (isMgr && opts ? '<select class="select" id="seaDrvUser" style="min-width:120px">' + opts + '</select><button type="button" class="btn" id="seaDrvAssign">指派给业务员</button>' : '') +
        '</div>' +
      '</div>';
    $('drawer').classList.add('show');
    $('drawerMask').classList.add('show');
    document.body.classList.add('drawer-overlay');

    $('seaDrvClaim').onclick = async () => {
      const r = await api('/api/sea/claim', { customer_id: item.id });
      toast(r.message, !r.ok);
      if (r.ok) {
        if (typeof closeDrawer === 'function') closeDrawer();
        loadSea(true);
      }
    };
    if ($('seaDrvAssign')) {
      $('seaDrvAssign').onclick = async () => {
        const uid = +($('seaDrvUser') || {}).value || 0;
        if (!uid) return toast('请先选择目标业务员', true);
        const r = await api('/api/sea/assign', { customer_id: item.id, owner_id: uid });
        toast(r.message, !r.ok);
        if (r.ok) {
          if (typeof closeDrawer === 'function') closeDrawer();
          loadSea(true);
        }
      };
    }
  }

  function render() {
    const host = $('seaBox');
    if (!host) return;
    const d = st.data || {
      isolation_enabled: true,
      sea_inactive_days: 30,
      sea_max_private: 200,
      sea_count: 0,
      overdue_count: 0,
      private_total: 0,
      sea_items: [],
      overdue_items: [],
      team_stats: [],
      users: [],
      logs: [],
    };
    const isMgr = typeof window.tdCan === 'function' ? window.tdCan('manager') : true;

    const topBar =
      '<div class="v7-subnav">' +
        '<div class="v7-pill-tabs" id="seaSubBar">' +
          '<span class="v7-pill-glider" aria-hidden="true"></span>' +
          '<button type="button" class="v7-pill-btn' + (st.sub === 'pool' ? ' on' : '') + '" data-sea-sub="pool">公海待认领 (' + d.sea_count + ')</button>' +
          '<button type="button" class="v7-pill-btn' + (st.sub === 'overdue' ? ' on' : '') + '" data-sea-sub="overdue">超期预警 (' + d.overdue_count + ')</button>' +
          '<button type="button" class="v7-pill-btn' + (st.sub === 'logs' ? ' on' : '') + '" data-sea-sub="logs">流转记录 (' + (d.logs || []).length + ')</button>' +
        '</div>' +
        '<div class="head-actions">' +
          '<input type="search" class="input" id="seaQuery" value="' + esc(st.q) + '" placeholder="搜公海客户 / 国家 / 邮箱…" style="height:34px;min-width:220px">' +
          '<button type="button" class="btn btn-sm" id="btnSeaSearch">筛选</button>' +
          (isMgr ? '<button type="button" class="btn btn-sm btn-primary" id="btnSeaSweep">一键回收超期客户</button>' : '') +
        '</div>' +
      '</div>';

    const kpis =
      '<div class="stat-grid" style="margin-bottom:14px">' +
        '<div class="stat"><div class="k">公海可认领</div><div class="v">' + d.sea_count + '<small>家</small></div><div class="s">任意业务员可一键认领</div></div>' +
        '<div class="stat warn"><div class="k">超期未跟进</div><div class="v">' + d.overdue_count + '<small>家</small></div><div class="s">超 ' + d.sea_inactive_days + ' 天无记录将回收</div></div>' +
        '<div class="stat"><div class="k">私海跟进中</div><div class="v">' + d.private_total + '<small>家</small></div><div class="s">单人上限 ' + d.sea_max_private + ' 家</div></div>' +
        '<div class="stat"><div class="k">数据隔离保护</div><div class="v">' + (d.isolation_enabled ? '已开启' : '未开启') + '</div><div class="s">防业务员撞单、防飞单</div></div>' +
      '</div>';

    const teamStrip = (d.team_stats || []).length
      ? '<div class="panel v7-hscroll-wrap" id="seaTeamStrip" style="margin-bottom:14px">' +
          '<div class="v7-hscroll-head">' +
            '<span><b>团队私海容量分布</b> · 单人私海配额上限 ' + d.sea_max_private + ' 家</span>' +
            '<div class="head-actions"><button type="button" class="btn btn-sm" data-hdir="prev" aria-label="向左滚动">‹</button><button type="button" class="btn btn-sm" data-hdir="next" aria-label="向右滚动">›</button></div>' +
          '</div>' +
          '<div class="v7-hscroll-track">' + d.team_stats.map((t) => {
            const pct = Math.min(100, Math.round(((t.n || 0) / Math.max(1, d.sea_max_private)) * 100));
            return '<div class="v7-team-card">' +
              '<div class="v7-tc-top"><b>' + esc(t.owner_name) + '</b><span>' + t.n + ' / ' + d.sea_max_private + '</span></div>' +
              '<div class="bi-fn-track" style="height:8px"><i style="width:' + Math.max(6, pct) + '%"></i></div>' +
            '</div>';
          }).join('') + '</div>' +
        '</div>'
      : '';

    let body = '';
    const userMenu = (d.users || []).map((u) =>
      '<button type="button" class="v7-hm-item" data-sea-assign-uid="' + u.id + '"><b>指派给 ' + esc(u.name || u.username) + '</b></button>'
    ).join('');

    if (st.sub === 'pool') {
      body = teamStrip + (d.sea_items.length
        ? '<div class="v7-card-grid">' + d.sea_items.map((x) =>
            '<article class="v7-sea-card v7-reveal" data-scard="' + x.id + '">' +
              '<div class="v7-cc-top">' +
                '<div class="v7-cc-title">' +
                  '<b>' + esc(x.company_name) + '</b>' +
                  '<span>' + esc([x.country || '未标国家', x.contact_person || '暂无联系人', x.email || ''].filter(Boolean).join(' · ')) + '</span>' +
                '</div>' +
                '<div class="v7-cc-badges">' +
                  '<span class="tag neutral">' + esc(x.importance || 'B') + ' 级</span>' +
                  '<span class="tag blue">' + esc(STAGE_LABEL[x.stage] || x.stage || '线索') + '</span>' +
                '</div>' +
              '</div>' +
              '<div class="v7-cc-mid">' +
                '<span>历史询盘 ' + (x.inquiry_count || 0) + '</span>' +
                '<span class="tag warn">' + esc(x.pool_reason || '公海待分配') + '</span>' +
              '</div>' +
              '<div class="v7-cc-foot">' +
                '<button type="button" class="btn btn-sm btn-primary" data-sea-claim="' + x.id + '">认领到我名下</button>' +
                '<div class="v7-card-acts">' +
                  '<button type="button" class="btn btn-sm" data-sea-open="' + x.id + '">查看档案</button>' +
                  (isMgr && userMenu
                    ? '<div class="v7-stage-pop" data-sea-pop="' + x.id + '">' +
                        '<button type="button" class="btn btn-sm" data-sea-popbtn>指派 ▾</button>' +
                        '<div class="v7-hover-menu v7-stage-drop" role="menu">' + userMenu + '</div>' +
                      '</div>'
                    : '') +
                '</div>' +
              '</div>' +
            '</article>'
          ).join('') + '</div>'
        : '<div class="panel"><div class="td-empty"><b>当前公海池为空</b>所有活跃客户均已在业务员私海中跟进。</div></div>');
    } else if (st.sub === 'overdue') {
      body = d.overdue_items.length
        ? '<div class="v7-card-grid">' + d.overdue_items.map((x) =>
            '<article class="v7-sea-card v7-reveal">' +
              '<div class="v7-cc-top">' +
                '<div class="v7-cc-title">' +
                  '<b>' + esc(x.company_name) + '</b>' +
                  '<span>' + esc([x.country || '未标国家', '原归属：' + (x.owner || '未分配')].join(' · ')) + '</span>' +
                '</div>' +
                '<span class="tag danger">超期未跟进</span>' +
              '</div>' +
              '<div class="v7-cc-mid">' +
                '<span class="tag neutral">' + esc(x.importance || 'B') + ' 级</span>' +
                '<span class="due-t">最近活动：' + esc((x.last_act || '').slice(0, 10) || '很久前') + '</span>' +
              '</div>' +
              '<div class="v7-cc-foot">' +
                '<span class="hint">超 ' + d.sea_inactive_days + ' 天无跟进将回收</span>' +
                '<button type="button" class="btn btn-sm btn-danger" data-sea-release="' + x.id + '">退回公海</button>' +
              '</div>' +
            '</article>'
          ).join('') + '</div>'
        : '<div class="panel"><div class="td-empty"><b>暂无超期未跟进客户</b>团队全部私海客户都在规则周期内持续跟进中。</div></div>';
    } else {
      body = (d.logs || []).length
        ? '<div class="v7-visit-list">' + d.logs.map((l) =>
            '<div class="v7-visit-card v7-reveal" style="grid-template-columns:160px minmax(0,1fr)">' +
              '<div class="v7-vc-side">' +
                '<div class="v7-vc-date">' + esc((l.ts || '').slice(0, 16)) + '</div>' +
                '<span class="tag blue">' + esc(l.action) + '</span>' +
              '</div>' +
              '<div class="v7-vc-main">' +
                '<div class="v7-vc-head"><b>' + esc(l.company_name) + '</b><span class="hint">操作人：' + esc(l.actor) + '</span></div>' +
                '<div class="v7-cc-mid" style="margin-top:4px"><span>原归属：' + esc(l.from_owner || '公海') + '</span><span>→</span><b>新归属：' + esc(l.to_owner || '公海') + '</b></div>' +
                (l.reason ? '<div class="hint" style="margin-top:4px">说明：' + esc(l.reason) + '</div>' : '') +
              '</div>' +
            '</div>'
          ).join('') + '</div>'
        : '<div class="panel"><div class="td-empty"><b>暂无流转日志</b>客户认领或释放后会在此留下可追溯记录。</div></div>';
    }

    host.innerHTML = topBar + kpis + body;
    wireEvents(host, d);
    if (window.TDFramework) {
      requestAnimationFrame(() => {
        if (TDFramework.syncPillGlider) TDFramework.syncPillGlider($('seaSubBar'));
        if (TDFramework.observeReveals) TDFramework.observeReveals(host);
        if (TDFramework.wireHScroll && $('seaTeamStrip')) TDFramework.wireHScroll($('seaTeamStrip'));
        if (TDFramework.animateNumbers) TDFramework.animateNumbers(host, '.stat .v');
      });
    }
  }

  function wireEvents(host, d) {
    host.onclick = async (e) => {
      const subBtn = e.target.closest('[data-sea-sub]');
      if (subBtn) { st.sub = subBtn.dataset.seaSub; render(); return; }
      if (e.target.id === 'btnSeaSearch') {
        st.q = ($('seaQuery') || {}).value || '';
        return loadSea();
      }
      if (e.target.id === 'btnSeaSweep') {
        const r = await api('/api/sea/sweep', {});
        toast(r.message, !r.ok);
        return loadSea();
      }
      const cl = e.target.closest('[data-sea-claim]');
      if (cl) {
        e.stopPropagation();
        const r = await api('/api/sea/claim', { customer_id: +cl.dataset.seaClaim });
        toast(r.message, !r.ok);
        return loadSea();
      }
      const rel = e.target.closest('[data-sea-release]');
      if (rel) {
        e.stopPropagation();
        const r = await api('/api/sea/release', { customer_id: +rel.dataset.seaRelease, reason: '手动退回公海池' });
        toast(r.message, !r.ok);
        return loadSea();
      }
      const asgU = e.target.closest('[data-sea-assign-uid]');
      if (asgU) {
        e.stopPropagation();
        const wrap = asgU.closest('[data-sea-pop]');
        const cid = wrap ? +wrap.dataset.seaPop : 0;
        const uid = +asgU.dataset.seaAssignUid;
        if (cid && uid) {
          const r = await api('/api/sea/assign', { customer_id: cid, owner_id: uid });
          toast(r.message, !r.ok);
          loadSea();
        }
        return;
      }
      const pbtn = e.target.closest('[data-sea-popbtn]');
      if (pbtn) {
        e.stopPropagation();
        const wrap = pbtn.closest('.v7-stage-pop');
        host.querySelectorAll('.v7-stage-pop.open').forEach((w) => { if (w !== wrap) w.classList.remove('open'); });
        if (wrap) wrap.classList.toggle('open');
        return;
      }
      const ob = e.target.closest('[data-sea-open]');
      const card = e.target.closest('[data-scard]');
      const cid = +(ob ? ob.dataset.seaOpen : card ? card.dataset.scard : 0);
      if (cid > 0) {
        const item = (d.sea_items || []).find((x) => x.id === cid);
        if (item) openSeaPreviewDrawer(item, d.users || [], typeof window.tdCan === 'function' ? window.tdCan('manager') : true);
      }
    };
    host.onkeydown = (e) => {
      if (e.target.id === 'seaQuery' && e.key === 'Enter') {
        st.q = e.target.value || '';
        loadSea();
      }
    };
  }

  if (window.TDFramework) {
    window.TDFramework.registerModule({
      id: 'sea',
      title: '客户公海池',
      crumb: '公海待认领 · 卡片预览抽屉 · 私海防撞单 · 超期自动回收',
      subTabs: [
        { id: 'pool', label: '公海待认领', desc: '认领无归属或退回的客户' },
        { id: 'overdue', label: '超期预警', desc: '即将超期回收的私海客户' },
        { id: 'logs', label: '流转记录', desc: '公私海认领与指派审计台账' },
      ],
      setSubTab: async (sub) => { st.sub = sub; await loadSea(); },
      load: async (sub) => {
        if (sub) st.sub = sub;
        await loadSea();
      },
    });
  }
})();
