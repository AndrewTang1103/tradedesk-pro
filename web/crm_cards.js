/* 外贸工作台 Pro · 客户拜访台账 + 客户 360 / 销售管道卡片抽屉化重构 */
(function () {
  'use strict';

  const STAGE_LABEL = {
    lead: '初步线索',
    contacted: '已建联沟通',
    quoted: '已发正式报价',
    sample: '寄样验证中',
    contract: '合同推进中',
    won: '已签单成交',
    lost: '已关闭 / 流失',
  };
  const STAGE_COLOR = {
    lead: '#64748b',
    contacted: '#2563eb',
    quoted: '#7c3aed',
    sample: '#d97706',
    contract: '#0891b2',
    won: '#16a34a',
    lost: '#9ca3af',
  };
  const VISIT_TYPES = {
    onsite: '上门拜访',
    factory: '客户验厂',
    exhibition: '展会面谈',
    video: '视频会议',
    phone: '电话深访',
  };
  const VISIT_OUTCOMES = {
    positive: '意向积极',
    quoted: '现场报价',
    sample: '确认寄样',
    neutral: '持续跟进',
    blocker: '存在阻力',
  };
  const OUTCOME_TAG = {
    positive: 'success',
    quoted: 'blue',
    sample: 'warn',
    neutral: 'neutral',
    blocker: 'danger',
  };

  function agoLabel(t) {
    if (!t) return '尚无记录';
    const d0 = new Date(String(t).slice(0, 10));
    if (Number.isNaN(d0.getTime())) return String(t).slice(0, 10);
    const n = Math.floor((Date.now() - d0.getTime()) / 864e5);
    return n <= 0 ? '今天' : n === 1 ? '昨天' : n + ' 天前';
  }

  function showDrawer(title, html, wide) {
    $('drawerTitle').textContent = title || '详情';
    $('drawerFoot').hidden = true;
    $('drawerBody').innerHTML = html;
    $('drawer').classList.toggle('v7-drawer-wide', !!wide);
    $('drawer').classList.add('show');
    $('drawerMask').classList.add('show');
    document.body.classList.add('drawer-overlay');
  }

  function hideDrawer() {
    if (typeof closeDrawer === 'function') closeDrawer();
  }

  function levelBadge(lv) {
    const v = lv || 'B';
    const cls = v === 'A' ? 'warn' : v === 'C' ? 'neutral' : 'blue';
    return '<span class="tag ' + cls + '">' + esc(v) + ' 级</span>';
  }

  /* ============================================================================
     一、客户拜访与回访台账模块（visits）
     ============================================================================ */
  const vst = {
    sub: 'all', // 'all' | 'onsite_all' | 'exhibition' | 'remote_all' | 'upcoming'
    q: '',
    data: null,
  };

  async function loadVisits(force) {
    try {
      const qs = new URLSearchParams();
      if (vst.sub === 'upcoming') {
        qs.set('upcoming', '1');
      } else if (vst.sub && vst.sub !== 'all') {
        qs.set('visit_type', vst.sub);
      }
      if (vst.q) qs.set('q', vst.q);
      const d = await api('/api/visits/list?' + qs.toString());
      if (d && d.ok) {
        vst.data = d;
        renderVisits();
      }
    } catch (e) {
      if (!force) showError(e);
    }
  }

  function openVisitDrawer(opts) {
    opts = opts || {};
    const cur = opts.item || {};
    const custs = (opts.customers || (vst.data && vst.data.customers) || []);
    const selCid = +(cur.customer_id || opts.customer_id || 0);
    const today = new Date().toISOString().slice(0, 10);
    const curType = cur.visit_type || 'onsite';
    const curOut = cur.outcome || 'positive';

    const cOpts = '<option value="">— 选择已建档客户（推荐）—</option>' +
      custs.map((c) =>
        '<option value="' + c.id + '"' + (c.id === selCid ? ' selected' : '') + '>' +
        esc(c.company_name + (c.country ? ' · ' + c.country : '')) + '</option>'
      ).join('');

    const typePills = Object.entries(VISIT_TYPES).map(([k, lbl]) =>
      '<button type="button" class="v7-pill-btn' + (k === curType ? ' on' : '') + '" data-vt="' + k + '">' + esc(lbl) + '</button>'
    ).join('');

    const outPills = Object.entries(VISIT_OUTCOMES).map(([k, lbl]) =>
      '<button type="button" class="v7-pill-btn' + (k === curOut ? ' on' : '') + '" data-vo="' + k + '">' + esc(lbl) + '</button>'
    ).join('');

    showDrawer(cur.id ? '编辑拜访记录 · ' + (cur.visit_no || '') : '登记客户拜访',
      '<form id="vstForm" class="form">' +
        '<input type="hidden" name="id" value="' + (cur.id || 0) + '">' +
        '<input type="hidden" name="visit_type" id="vstTypeVal" value="' + esc(curType) + '">' +
        '<input type="hidden" name="outcome" id="vstOutVal" value="' + esc(curOut) + '">' +
        '<div class="form-row">' +
          '<label class="field"><span>关联客户（自动同步时间线）</span><select class="select" name="customer_id" id="vstCustSel">' + cOpts + '</select></label>' +
          '<label class="field"><span>客户公司名称</span><input class="input" name="customer_name" id="vstCustName" value="' + esc(cur.customer_name || opts.customer_name || '') + '" placeholder="未建档可直接填写"></label>' +
        '</div>' +
        '<div class="field"><span>拜访方式</span><div class="v7-pill-tabs" id="vstTypeBar">' + typePills + '</div></div>' +
        '<div class="form-row">' +
          '<label class="field"><span>拜访日期</span><input class="input" type="date" name="visit_date" value="' + esc(cur.visit_date || today) + '"></label>' +
          '<label class="field"><span>对接联系人</span><input class="input" name="contact_person" id="vstContact" value="' + esc(cur.contact_person || '') + '" placeholder="例如：Mr. Omar"></label>' +
        '</div>' +
        '<div class="form-row">' +
          '<label class="field"><span>拜访地点 / 展会摊位</span><input class="input" name="location" value="' + esc(cur.location || '') + '" placeholder="例如：迪拜展馆 S3-B12 / 南通工厂"></label>' +
          '<label class="field"><span>双方参会人员</span><input class="input" name="participants" value="' + esc(cur.participants || '') + '" placeholder="我方与客户参与人"></label>' +
        '</div>' +
        '<div class="field"><span>洽谈结果 / 意向结论</span><div class="v7-pill-tabs" id="vstOutBar">' + outPills + '</div></div>' +
        '<label class="field"><span>拜访纪要与核心诉求 *</span><textarea class="input textarea" name="summary" rows="3" required placeholder="记录客户关心的板型、厚度、交期、目标价格或技术痛点…">' + esc(cur.summary || '') + '</textarea></label>' +
        '<div class="form-row">' +
          '<label class="field"><span>下一步跟进计划</span><input class="input" name="next_plan" value="' + esc(cur.next_plan || '') + '" placeholder="例如：发送 75mm 岩棉板报价单与样品"></label>' +
          '<label class="field"><span>计划回访日期</span><input class="input" type="date" name="next_date" value="' + esc(cur.next_date || '') + '"></label>' +
        '</div>' +
        (!cur.id ? '<label class="chk" style="margin:4px 0 12px"><input type="checkbox" name="create_todo" value="1" checked> 同步在「待办中心」生成一条回访提醒</label>' : '') +
        '<div class="form-actions"><button type="submit" class="btn btn-primary">' + (cur.id ? '保存修改' : '确认登记拜访') + '</button></div>' +
      '</form>', false);

    $('vstCustSel').onchange = () => {
      const c = custs.find((x) => String(x.id) === String($('vstCustSel').value));
      if (c) {
        if (!$('vstCustName').value) $('vstCustName').value = c.company_name || '';
        if (!$('vstContact').value && c.contact_person) $('vstContact').value = c.contact_person;
      }
    };
    $('vstTypeBar').onclick = (e) => {
      const b = e.target.closest('[data-vt]');
      if (!b) return;
      $('vstTypeVal').value = b.dataset.vt;
      $('vstTypeBar').querySelectorAll('.v7-pill-btn').forEach((x) => x.classList.toggle('on', x === b));
    };
    $('vstOutBar').onclick = (e) => {
      const b = e.target.closest('[data-vo]');
      if (!b) return;
      $('vstOutVal').value = b.dataset.vo;
      $('vstOutBar').querySelectorAll('.v7-pill-btn').forEach((x) => x.classList.toggle('on', x === b));
    };
    $('vstForm').onsubmit = async (e) => {
      e.preventDefault();
      const fd = Object.fromEntries(new FormData(e.target).entries());
      fd.id = +fd.id || 0;
      fd.customer_id = +fd.customer_id || 0;
      fd.create_todo = !!e.target.querySelector('[name="create_todo"]:checked');
      const r = await api('/api/visits/save', fd);
      toast(r.message, !r.ok);
      if (r.ok) {
        hideDrawer();
        if (typeof opts.onSaved === 'function') opts.onSaved(r);
        if (S && S.view === 'visits') loadVisits(true);
        if (S && S.view === 'customers' && typeof loadCustomers === 'function') loadCustomers();
        if (S && S.view === 'pipeline' && typeof loadPipeline === 'function') loadPipeline();
      }
    };
  }

  function renderVisits() {
    const host = $('visitsBox');
    if (!host) return;
    const d = vst.data || { kpis: {}, items: [], customers: [] };
    const k = d.kpis || {};
    const isMgr = typeof window.tdCan === 'function' ? window.tdCan('manager') : true;

    const topBar =
      '<div class="v7-subnav">' +
        '<div class="v7-pill-tabs" id="vstSubBar">' +
          '<span class="v7-pill-glider" aria-hidden="true"></span>' +
          '<button type="button" class="v7-pill-btn' + (vst.sub === 'all' ? ' on' : '') + '" data-vst-sub="all">全部拜访 (' + (k.total || 0) + ')</button>' +
          '<button type="button" class="v7-pill-btn' + (vst.sub === 'onsite_all' ? ' on' : '') + '" data-vst-sub="onsite_all">上门 / 验厂</button>' +
          '<button type="button" class="v7-pill-btn' + (vst.sub === 'exhibition' ? ' on' : '') + '" data-vst-sub="exhibition">展会面谈</button>' +
          '<button type="button" class="v7-pill-btn' + (vst.sub === 'remote_all' ? ' on' : '') + '" data-vst-sub="remote_all">视频 / 电话</button>' +
          '<button type="button" class="v7-pill-btn' + (vst.sub === 'upcoming' ? ' on' : '') + '" data-vst-sub="upcoming">待回访 (' + (k.upcoming_count || 0) + ')</button>' +
        '</div>' +
        '<div class="head-actions">' +
          '<input type="search" class="input" id="vstQuery" value="' + esc(vst.q) + '" placeholder="搜拜访单号 / 客户 / 地点 / 纪要…" style="height:34px;min-width:220px">' +
          '<button type="button" class="btn btn-sm" id="btnVstSearch">查询</button>' +
          '<button type="button" class="btn btn-sm btn-primary" id="btnVstNew">+ 登记拜访</button>' +
          (isMgr ? '<a class="btn btn-sm" href="/api/visits/export.xlsx">导出台账 (.xlsx)</a>' : '') +
        '</div>' +
      '</div>';

    const kpis =
      '<div class="stat-grid" style="margin-bottom:14px">' +
        '<div class="stat"><div class="k">累计拜访记录</div><div class="v">' + (k.total || 0) + '<small>次</small></div><div class="s">已自动沉淀至客户 360</div></div>' +
        '<div class="stat"><div class="k">本月新增拜访</div><div class="v">' + (k.month_count || 0) + '<small>次</small></div><div class="s">线下走访与线上深访合计</div></div>' +
        '<div class="stat"><div class="k">高意向 / 推进成果</div><div class="v">' + (k.positive_count || 0) + '<small>次</small></div><div class="s">含意向积极、现场报价与寄样</div></div>' +
        '<div class="stat warn"><div class="k">待执行回访计划</div><div class="v">' + (k.upcoming_count || 0) + '<small>项</small></div><div class="s">按约定回访日期跟踪提醒</div></div>' +
      '</div>';

    const cards = (d.items || []).length
      ? '<div class="v7-visit-list">' + d.items.map((x) =>
          '<article class="v7-visit-card v7-reveal" data-vid="' + x.id + '">' +
            '<div class="v7-vc-side">' +
              '<div class="v7-vc-date">' + esc(x.visit_date || (x.created_at || '').slice(0, 10) || '—') + '</div>' +
              '<span class="tag blue">' + esc(x.type_label || '上门拜访') + '</span>' +
              '<span class="hint">' + esc(x.visit_no || '') + '</span>' +
            '</div>' +
            '<div class="v7-vc-main">' +
              '<div class="v7-vc-head">' +
                '<div>' +
                  '<button type="button" class="link v7-vc-comp" data-vcust="' + (x.customer_id || 0) + '">' + esc(x.customer_name) + '</button>' +
                  '<span class="hint">' + esc([x.country, x.contact_person, x.location].filter(Boolean).join(' · ') || '现场沟通') + '</span>' +
                '</div>' +
                '<div class="v7-vc-tags">' +
                  '<span class="tag ' + (OUTCOME_TAG[x.outcome] || 'neutral') + '">' + esc(x.outcome_label || '意向积极') + '</span>' +
                  (x.next_date ? '<span class="tag warn">回访 ' + esc(x.next_date) + '</span>' : '') +
                '</div>' +
              '</div>' +
              '<p class="v7-vc-sum">' + esc(x.summary || '暂无纪要') + '</p>' +
              '<div class="v7-mask-panel" id="vstMask_' + x.id + '"><div class="v7-mask-inner">' +
                '<div class="v7-vc-detail">' +
                  (x.participants ? '<div><b>参会人员：</b>' + esc(x.participants) + '</div>' : '') +
                  (x.next_plan ? '<div><b>下步计划：</b>' + esc(x.next_plan) + '</div>' : '') +
                  '<div><b>完整纪要：</b>' + esc(x.summary || '—') + '</div>' +
                '</div>' +
              '</div></div>' +
              '<div class="v7-vc-foot">' +
                '<span class="hint">' + (x.next_plan ? '下一步：' + esc(x.next_plan) : '负责人：' + esc(x.owner || '管理员')) + '</span>' +
                '<div class="v7-card-acts-inline">' +
                  '<button type="button" class="btn btn-sm" data-vfold="' + x.id + '">展开细节 ▾</button>' +
                  '<button type="button" class="btn btn-sm" data-vedit="' + x.id + '">编辑</button>' +
                  '<button type="button" class="btn btn-sm btn-danger" data-vdel="' + x.id + '">删</button>' +
                '</div>' +
              '</div>' +
            '</div>' +
          '</article>'
        ).join('') + '</div>'
      : '<div class="panel"><div class="td-empty"><b>当前筛选下暂无拜访记录</b>点击右上角「+ 登记拜访」，随时记录客户面谈、验厂或展会沟通要点。</div></div>';

    host.innerHTML = topBar + kpis + cards;
    wireVisitsEvents(host);
    if (window.TDFramework) {
      requestAnimationFrame(() => {
        if (TDFramework.syncPillGlider) TDFramework.syncPillGlider($('vstSubBar'));
        if (TDFramework.observeReveals) TDFramework.observeReveals(host);
        if (TDFramework.animateNumbers) TDFramework.animateNumbers(host, '.stat .v');
      });
    }
  }

  function wireVisitsEvents(host) {
    host.onclick = async (e) => {
      const subBtn = e.target.closest('[data-vst-sub]');
      if (subBtn) { vst.sub = subBtn.dataset.vstSub; return loadVisits(); }
      if (e.target.id === 'btnVstSearch') { vst.q = ($('vstQuery') || {}).value || ''; return loadVisits(); }
      if (e.target.id === 'btnVstNew') return openVisitDrawer({ customers: (vst.data && vst.data.customers) || [] });

      const custBtn = e.target.closest('[data-vcust]');
      if (custBtn) {
        const cid = +custBtn.dataset.vcust;
        if (cid > 0 && typeof openCustomer === 'function') openCustomer(cid);
        else toast('该记录暂未关联正式客户档案');
        return;
      }
      const fld = e.target.closest('[data-vfold]');
      if (fld) {
        const m = $('vstMask_' + fld.dataset.vfold);
        if (m) {
          const open = m.classList.toggle('open');
          fld.textContent = open ? '收起细节 ▴' : '展开细节 ▾';
        }
        return;
      }
      const ed = e.target.closest('[data-vedit]');
      if (ed) {
        const item = ((vst.data && vst.data.items) || []).find((x) => x.id === +ed.dataset.vedit);
        if (item) openVisitDrawer({ item, customers: (vst.data && vst.data.customers) || [] });
        return;
      }
      const dl = e.target.closest('[data-vdel]');
      if (dl) {
        const id = +dl.dataset.vdel;
        const r = await api('/api/visits/delete', { id });
        if (!r.ok) return toast(r.message, true);
        if (typeof undoToast === 'function') {
          undoToast(r.message || '拜访记录已移入回收站', async () => {
            await api('/api/visits/restore', { id });
            loadVisits(true);
          });
        } else {
          toast(r.message);
        }
        loadVisits(true);
      }
    };
    host.onkeydown = (e) => {
      if (e.target.id === 'vstQuery' && e.key === 'Enter') {
        vst.q = e.target.value || '';
        loadVisits();
      }
    };
  }

  window.tdOpenVisitDrawer = function (opts) {
    openVisitDrawer(opts);
  };

  if (window.TDFramework) {
    window.TDFramework.registerModule({
      id: 'visits',
      title: '客户拜访记录',
      crumb: '上门拜访 · 客户验厂 · 展会面谈 · 下次回访自动建待办',
      subTabs: [
        { id: 'all', label: '全部拜访', desc: '全部客户面谈与深访台账' },
        { id: 'onsite_all', label: '上门与验厂', desc: '工厂接待与线下实地拜访' },
        { id: 'exhibition', label: '展会面谈', desc: '广交会与海外行业展会线索' },
        { id: 'upcoming', label: '待回访计划', desc: '即将到期的后续跟进节点' },
      ],
      setSubTab: async (sub) => { vst.sub = sub; await loadVisits(); },
      load: async (sub) => {
        if (sub) vst.sub = sub;
        await loadVisits();
      },
    });
  }

  /* ============================================================================
     二、客户 360 卡片化改造（保留原过滤控件与表格多选批量操作）
     ============================================================================ */
  const custSt = {
    mode: 'cards', // 'cards' | 'table'
    visitedOnly: false,
    advOpen: false,
  };

  function initCustomerCardUI() {
    const view = $('view-customers');
    if (!view || view.dataset.v7CardsReady) return;
    view.dataset.v7CardsReady = '1';

    // 悬停/点击「更多操作」菜单
    const moreMenu = $('custMoreMenu');
    if (moreMenu) {
      let t = null;
      const openM = () => { clearTimeout(t); moreMenu.classList.add('open'); };
      const closeM = () => { clearTimeout(t); t = setTimeout(() => moreMenu.classList.remove('open'), 150); };
      moreMenu.addEventListener('mouseenter', openM);
      moreMenu.addEventListener('mouseleave', closeM);
      $('btnCustMoreTrigger').onclick = (e) => {
        e.stopPropagation();
        moreMenu.classList.toggle('open');
      };
      moreMenu.querySelectorAll('.v7-qm-item').forEach((b) => {
        b.addEventListener('click', () => moreMenu.classList.remove('open'));
      });
    }

    // 卡片 / 表格视图切换
    const viewTabs = $('custViewTabs');
    if (viewTabs) {
      viewTabs.onclick = (e) => {
        const b = e.target.closest('[data-cust-mode]');
        if (!b) return;
        custSt.mode = b.dataset.custMode;
        viewTabs.querySelectorAll('.v7-pill-btn').forEach((x) => x.classList.toggle('on', x === b));
        $('custCardGrid').hidden = custSt.mode !== 'cards';
        $('custTableWrap').hidden = custSt.mode !== 'table';
        if (window.TDFramework && TDFramework.syncPillGlider) TDFramework.syncPillGlider(viewTabs);
      };
    }

    // 仅看有过拜访的客户
    const vstBtn = $('btnCustVisited');
    if (vstBtn) {
      vstBtn.onclick = () => {
        custSt.visitedOnly = !custSt.visitedOnly;
        vstBtn.classList.toggle('btn-primary', custSt.visitedOnly);
        loadCustomers();
      };
    }

    // 高级筛选遮罩展开
    const advBtn = $('btnCustAdv');
    const advPanel = $('custAdvPanel');
    if (advBtn && advPanel) {
      advBtn.onclick = () => {
        custSt.advOpen = !custSt.advOpen;
        advPanel.classList.toggle('open', custSt.advOpen);
        advBtn.setAttribute('aria-expanded', String(custSt.advOpen));
      };
    }
    const rstBtn = $('btnCustAdvReset');
    if (rstBtn) {
      rstBtn.onclick = () => {
        ['cLevel', 'cType', 'cStage', 'cCat', 'cCountry'].forEach((id) => { if ($(id)) $(id).value = ''; });
        custSt.visitedOnly = false;
        if ($('btnCustVisited')) $('btnCustVisited').classList.remove('btn-primary');
        updateAdvBadge();
        loadCustomers();
      };
    }

    // 重新绑定到增强后的全局 loadCustomers
    if ($('btnCSearch')) $('btnCSearch').onclick = () => loadCustomers();
    ['cLevel', 'cType', 'cStage', 'cCat', 'cCountry'].forEach((id) => {
      if ($(id)) $(id).onchange = () => { updateAdvBadge(); loadCustomers(); };
    });

    // 把 v53.js 插入的 #custChips 挪到工具栏下面
    const relocateChips = () => {
      const chips = $('custChips');
      const bar = view.querySelector('.v7-cust-bar');
      if (chips && bar && chips.previousElementSibling !== bar) {
        bar.after(chips);
      }
    };
    setTimeout(relocateChips, 0);
  }

  function updateAdvBadge() {
    const cnt = ['cLevel', 'cType', 'cStage', 'cCat', 'cCountry']
      .filter((id) => $(id) && $(id).value).length;
    const b = $('custAdvBadge');
    if (b) b.textContent = cnt ? String(cnt) : '';
  }

  function renderCustomerCards(items) {
    const grid = $('custCardGrid');
    if (!grid) return;
    if (!items || !items.length) {
      grid.innerHTML = '<div class="panel" style="grid-column:1/-1"><div class="td-empty"><b>当前条件下暂无客户</b>试试放宽筛选条件，或点右上角「+ 新建客户」。</div></div>';
      return;
    }
    grid.innerHTML = items.map((r) => {
      const last = [r.last_act, r.last_at, r.last_inquiry_at].filter(Boolean).sort().pop() || '';
      const days = last ? Math.floor((Date.now() - new Date(last.slice(0, 10)).getTime()) / 864e5) : 0;
      const stale = days >= 10 && !['won', 'lost'].includes(r.stage);
      const stg = r.stage || 'lead';
      const owingTxt = r.owing > 0.005 ? ((r.owing_cur || '') + ' ' + Math.round(r.owing).toLocaleString('en-US')) : '';
      const contactTxt = (r.contact_person || r.email || '暂无联系人') + ((r.contact_count && r.contact_count > 1) ? (' 等 ' + r.contact_count + ' 位联系人') : '');
      return '<article class="v7-cust-card v7-reveal" data-ccard="' + r.id + '">' +
        '<div class="v7-cc-top">' +
          '<div class="v7-cc-title">' +
            '<b>' + esc(r.company_name) + '</b>' +
            '<span>' + esc([r.country || '未标国家', contactTxt].join(' · ')) + '</span>' +
          '</div>' +
          '<div class="v7-cc-badges">' + levelBadge(r.level || r.importance) +
            '<span class="stage-t st-' + esc(stg) + '">' + esc(STAGE_LABEL[stg] || '线索') + '</span>' +
          '</div>' +
        '</div>' +
        '<div class="v7-cc-mid">' +
          '<span class="' + (stale ? 'due-t' : '') + '">往来 ' + esc(agoLabel(last)) + '</span>' +
          (r.inquiry_count_real ? '<span>询盘 ' + r.inquiry_count_real + '</span>' : '') +
          (r.visit_count ? '<span class="tag blue">拜访 ' + r.visit_count + ' 次</span>' : '') +
          (r.todo_open ? '<span class="tag warn">' + r.todo_open + ' 待办</span>' : '') +
          (owingTxt ? '<span class="tag danger">未收 ' + esc(owingTxt) + '</span>' : '') +
        '</div>' +
        '<div class="v7-cc-foot">' +
          '<span class="v7-cc-next">' + esc(r.next_action ? ('下一步：' + r.next_action) : (r.category || '点击打开客户 360 抽屉')) + '</span>' +
          '<div class="v7-card-acts">' +
            '<button type="button" class="btn btn-sm btn-primary" data-cc-open="' + r.id + '">360 详情</button>' +
            '<button type="button" class="btn btn-sm" data-cc-visit="' + r.id + '">记拜访</button>' +
            '<button type="button" class="btn btn-sm" data-cc-quote="' + r.id + '">算价</button>' +
            '<button type="button" class="btn btn-sm" data-cc-merge="' + r.id + '" title="与重复客户合并，双方联系人与往来记录全部保留">合并</button>' +
            '<button type="button" class="btn btn-sm v7-btn-soft-danger" data-cc-del="' + r.id + '" title="删除客户档案（移入回收站，随时可恢复）">删除</button>' +
          '</div>' +
        '</div>' +
      '</article>';
    }).join('');

    grid.onclick = (e) => {
      const mb = e.target.closest('[data-cc-merge]');
      if (mb) {
        e.stopPropagation();
        const cu = items.find((x) => x.id === +mb.dataset.ccMerge);
        if (cu && typeof openMergePicker === 'function') openMergePicker(cu.id, cu.company_name);
        return;
      }
      const db = e.target.closest('[data-cc-del]');
      if (db) {
        e.stopPropagation();
        const cu = items.find((x) => x.id === +db.dataset.ccDel);
        if (cu && typeof custArchive === 'function') custArchive([cu.id], 'manual');
        return;
      }
      const vb = e.target.closest('[data-cc-visit]');
      if (vb) {
        e.stopPropagation();
        const cu = items.find((x) => x.id === +vb.dataset.ccVisit);
        openVisitDrawer({
          customer_id: +vb.dataset.ccVisit,
          customer_name: cu ? cu.company_name : '',
          customers: items,
        });
        return;
      }
      const qb = e.target.closest('[data-cc-quote]');
      if (qb) {
        e.stopPropagation();
        const cu = items.find((x) => x.id === +qb.dataset.ccQuote);
        if (window.tdOpenQuotationFor && cu) {
          window.tdOpenQuotationFor({ customer_id: cu.id, customer_name: cu.company_name });
        }
        return;
      }
      const ob = e.target.closest('[data-cc-open]');
      const card = e.target.closest('[data-ccard]');
      const cid = +(ob ? ob.dataset.ccOpen : card ? card.dataset.ccard : 0);
      if (cid > 0 && typeof openCustomer === 'function') openCustomer(cid);
    };

    if (window.TDFramework && TDFramework.observeReveals) {
      TDFramework.observeReveals(grid);
    }
  }

  if (typeof window.customerQuery === 'function') {
    const _prevCQ = window.customerQuery;
    window.customerQuery = customerQuery = function () {
      return _prevCQ() + (custSt.visitedOnly ? '&visited=1' : '');
    };
  }

  if (typeof window.loadCustomers === 'function') {
    const _prevLC = window.loadCustomers;
    window.loadCustomers = loadCustomers = async function () {
      initCustomerCardUI();
      updateAdvBadge();
      const qStr = typeof customerQuery === 'function' ? customerQuery() : '';
      try {
        const [, d] = await Promise.all([
          _prevLC(),
          api('/api/customers?' + qStr),
        ]);
        const chips = $('custChips');
        const bar = document.querySelector('#view-customers .v7-cust-bar');
        if (chips && bar && chips.previousElementSibling !== bar) bar.after(chips);
        if ($('btnCustVisited')) $('btnCustVisited').classList.toggle('btn-primary', custSt.visitedOnly);
        renderCustomerCards((d && d.items) || []);
        if (window.TDFramework && TDFramework.syncPillGlider && $('custViewTabs')) {
          requestAnimationFrame(() => TDFramework.syncPillGlider($('custViewTabs')));
        }
      } catch (e) {
        showError(e);
      }
    };
  }

  /* ============================================================================
     三、客户 360 滚动叙事宽抽屉（无损重排原节点 + 拜访与折叠表单卡）
     ============================================================================ */
  let c360Seq = 0;

  function makeFoldCard(title, subtitle, openDefault) {
    const wrap = document.createElement('div');
    wrap.className = 'v7-c360-fold';
    wrap.innerHTML =
      '<button type="button" class="v7-fold-head" aria-expanded="' + (openDefault ? 'true' : 'false') + '">' +
        '<div><b>' + esc(title) + '</b><span>' + esc(subtitle) + '</span></div>' +
        '<span class="v7-fold-arrow">' + (openDefault ? '收起 ▴' : '展开 ▾') + '</span>' +
      '</button>' +
      '<div class="v7-mask-panel' + (openDefault ? ' open' : '') + '"><div class="v7-mask-inner v7-fold-body"></div></div>';
    const btn = wrap.querySelector('.v7-fold-head');
    const panel = wrap.querySelector('.v7-mask-panel');
    const arrow = wrap.querySelector('.v7-fold-arrow');
    btn.onclick = () => {
      const on = panel.classList.toggle('open');
      btn.setAttribute('aria-expanded', String(on));
      arrow.textContent = on ? '收起 ▴' : '展开 ▾';
    };
    return { wrap, body: wrap.querySelector('.v7-fold-body') };
  }

  function renderC360VisitsList(visits) {
    if (!visits || !visits.length) {
      return '<div class="hint" style="padding:8px 0">暂无客户拜访记录，点击上方「+ 登记拜访」随时记入现场面谈与回访计划。</div>';
    }
    return '<div class="v7-c360-vlist">' + visits.map((v) =>
      '<div class="v7-c360-vitem">' +
        '<div class="v7-c360-vh"><b>' + esc(v.visit_date || '') + ' · ' + esc(v.type_label || '拜访') + '</b>' +
        '<span class="tag ' + (OUTCOME_TAG[v.outcome] || 'neutral') + '">' + esc(v.outcome_label || '') + '</span></div>' +
        '<div class="v7-c360-vs">' + esc(v.summary || '') + '</div>' +
        '<div class="hint">' + esc([v.location, v.next_plan ? ('下一步：' + v.next_plan) : ''].filter(Boolean).join(' · ')) + '</div>' +
      '</div>'
    ).join('') + '</div>';
  }

  function renderC360DealsList(deals) {
    if (!deals || !deals.length) {
      return '<div class="hint" style="padding:8px 0">该客户名下暂无在跟商机，支持为同一客户建立多个复购 / 分期商机项目。</div>';
    }
    return '<div class="v7-c360-vlist v7-c360-deals">' + deals.map((dl) => {
      const amtStr = (dl.currency || 'USD') + ' ' + Math.round(dl.amount || 0).toLocaleString('en-US');
      return '<div class="v7-c360-vitem v7-c360-deal-row" data-c360-deal="' + dl.id + '">' +
        '<div class="v7-c360-vh"><b>' + esc(dl.title) + '</b>' +
        '<span class="tag neutral" style="border-left:3px solid ' + esc(dl.stage_color || '#2563eb') + '">' + esc(dl.stage_label || dl.stage) + ' · ' + (dl.probability || 0) + '%</span></div>' +
        '<div class="v7-c360-vs"><b>' + esc(amtStr) + '</b>' + (dl.quotation_no ? ' · ' + esc(dl.quotation_no) : '') + (dl.expected_close ? ' · 预计签单 ' + esc(dl.expected_close) : '') + '</div>' +
        (dl.next_step ? '<div class="hint">下一步：' + esc(dl.next_step) + '</div>' : '') +
      '</div>';
    }).join('') + '</div>';
  }

  if (typeof window.openCustomer === 'function') {
    const _prevOpenCust = window.openCustomer;
    window.openCustomer = openCustomer = async function (id) {
      const seq = ++c360Seq;
      const [_, det] = await Promise.all([
        _prevOpenCust(id),
        api('/api/customers/' + id).catch(() => null),
      ]);
      if (seq !== c360Seq) return;
      const body = $('drawerBody');
      if (!body || !det || !det.ok || !det.item) return;

      const d = det.item;
      $('drawer').classList.add('v7-drawer-wide');

      // 按标题切分原有平铺子节点并无损迁移进 5 幕卡片容器（保留全部事件绑定）
      const buckets = { top: [], follow: [], biz: [], profile: [], timeline: [] };
      let curKey = 'profile';
      Array.from(body.childNodes).forEach((node) => {
        if (node.nodeType !== 1) return;
        if (node.classList.contains('detail-title') || node.classList.contains('merged-alias') || node.classList.contains('doc-inline-actions')) {
          buckets.top.push(node);
          return;
        }
        if (node.classList.contains('cust-skills')) { buckets.top.push(node); return; }
        if (node.classList.contains('cust-pay')) { buckets.biz.push(node); return; }
        if (node.classList.contains('cust-danger')) { buckets.profile.push(node); return; }
        if (node.classList.contains('sec-title')) {
          const txt = node.textContent || '';
          if (txt.includes('添加跟进') || txt.includes('跟进历史')) curKey = 'follow';
          else if (txt.includes('关联询盘') || txt.includes('合同') || txt.includes('关联待办') || txt.includes('关联项目')) curKey = 'biz';
          else if (txt.includes('客户时间线') || txt.includes('实体识别证据')) curKey = 'timeline';
          else curKey = 'profile';
        }
        if (node.classList.contains('ik-contacts') || node.querySelector && node.querySelector('.ik-contacts')) {
          return;
        }
        buckets[curKey].push(node);
      });

      const visits = d.visits || [];
      const deals = d.deals || [];
      const contacts = d.contacts || [];
      const contactSrcLbl = { primary: '主联系人', merged_contact: '合并保留', mail: '邮件发现', excel: '导入' };
      const shell = document.createElement('div');
      shell.className = 'v7-c360-shell';

      const hero = document.createElement('div');
      hero.className = 'v7-c360-hero';
      hero.innerHTML =
        '<div class="v7-c360-hrow">' +
          '<div>' +
            '<div class="v7-c360-hname">' + esc(d.company_name) + '</div>' +
            '<div class="hint">' + esc([d.country || '未标注国家', d.contact_person || '未设主联系人', d.email || ''].filter(Boolean).join(' · ')) +
              (contacts.length > 1 ? (' · 共 ' + contacts.length + ' 位联系人') : '') + '</div>' +
          '</div>' +
          '<div class="v7-c360-hacts">' +
            '<button type="button" class="btn btn-sm btn-primary" id="c360BtnVisit">+ 记拜访</button>' +
            '<button type="button" class="btn btn-sm" id="c360BtnDeal">+ 建商机</button>' +
            '<button type="button" class="btn btn-sm" id="c360BtnQuote">自动算价</button>' +
            '<button type="button" class="btn btn-sm" id="c360BtnFolder">客户文件夹</button>' +
            '<button type="button" class="btn btn-sm" id="c360BtnMerge">合并重复</button>' +
            '<button type="button" class="btn btn-sm" id="c360BtnSea">退回公海</button>' +
            '<button type="button" class="btn btn-sm v7-btn-soft-danger" id="c360BtnDel">删除客户</button>' +
          '</div>' +
        '</div>' +
        '<div class="v7-c360-kpis">' +
          '<div class="v7-c360-kpi"><small>询盘往来</small><b>' + (d.inquiries ? d.inquiries.length : 0) + '</b></div>' +
          '<div class="v7-c360-kpi"><small>拜访记录</small><b>' + visits.length + '</b></div>' +
          '<div class="v7-c360-kpi"><small>商机 / 合同</small><b>' + deals.length + ' / ' + (d.contracts ? d.contracts.length : 0) + '</b></div>' +
          '<div class="v7-c360-kpi"><small>未完成待办</small><b>' + (d.todos ? d.todos.filter((t) => t.status === 'open').length : 0) + '</b></div>' +
        '</div>';

      const nav = document.createElement('div');
      nav.className = 'v7-story-nav';
      nav.innerHTML =
        '<div class="v7-pill-tabs" id="c360StoryTabs" role="tablist">' +
          '<span class="v7-pill-glider" aria-hidden="true"></span>' +
          '<button type="button" class="v7-pill-btn on" data-c360-sec="overview">1. 概览</button>' +
          '<button type="button" class="v7-pill-btn" data-c360-sec="visits">2. 拜访与跟进</button>' +
          '<button type="button" class="v7-pill-btn" data-c360-sec="biz">3. 商机往来</button>' +
          '<button type="button" class="v7-pill-btn" data-c360-sec="profile">4. 档案画像</button>' +
          '<button type="button" class="v7-pill-btn" data-c360-sec="timeline">5. 时间线</button>' +
        '</div>';

      const secOverview = document.createElement('section');
      secOverview.className = 'v7-c360-sec';
      secOverview.dataset.c360Id = 'overview';
      buckets.top.forEach((n) => secOverview.appendChild(n));
      if (contacts.length) {
        const ccBox = document.createElement('div');
        ccBox.className = 'v7-c360-contacts-wrap';
        ccBox.innerHTML =
          '<div class="sec-title">对接联系人 <span class="hint">' + contacts.length + ' 人 · 合并重复客户自动保留全部对接人</span></div>' +
          '<div class="ik-contacts">' + contacts.map((ct) =>
            '<div class="v7-c360-ct-item">' +
              '<div><b>' + esc(ct.name || '—') + '</b>' +
              (ct.position ? ' <span class="hint">' + esc(ct.position) + '</span>' : '') +
              (ct.source && contactSrcLbl[ct.source] ? ' <span class="tag neutral">' + esc(contactSrcLbl[ct.source]) + '</span>' : '') + '</div>' +
              '<div class="hint">' + esc([ct.email, ct.phone].filter(Boolean).join(' · ') || '—') +
              (ct.mails_in || ct.mails_out ? (' · 收 ' + (ct.mails_in || 0) + ' 发 ' + (ct.mails_out || 0)) : '') + '</div>' +
            '</div>'
          ).join('') + '</div>';
        secOverview.appendChild(ccBox);
      }

      const secVisits = document.createElement('section');
      secVisits.className = 'v7-c360-sec';
      secVisits.dataset.c360Id = 'visits';
      const vstBox = document.createElement('div');
      vstBox.className = 'v7-visit-inline';
      vstBox.innerHTML =
        '<div class="panel-head"><h3>客户拜访记录 (' + visits.length + ')</h3>' +
        '<button type="button" class="btn btn-sm btn-primary" id="c360AddVisitInline">+ 登记一次拜访</button></div>' +
        '<div id="c360VisitCards">' + renderC360VisitsList(visits) + '</div>';
      secVisits.appendChild(vstBox);
      buckets.follow.forEach((n) => secVisits.appendChild(n));

      const secBiz = document.createElement('section');
      secBiz.className = 'v7-c360-sec';
      secBiz.dataset.c360Id = 'biz';
      const dealBox = document.createElement('div');
      dealBox.className = 'v7-visit-inline';
      dealBox.innerHTML =
        '<div class="panel-head"><h3>关联商机项目 (' + deals.length + ')</h3>' +
        '<button type="button" class="btn btn-sm btn-primary" id="c360AddDealInline">+ 新建商机</button></div>' +
        '<div id="c360DealCards">' + renderC360DealsList(deals) + '</div>';
      secBiz.appendChild(dealBox);
      buckets.biz.forEach((n) => secBiz.appendChild(n));

      const secProfile = document.createElement('section');
      secProfile.className = 'v7-c360-sec';
      secProfile.dataset.c360Id = 'profile';
      const foldBasic = makeFoldCard('客户级别、类型与基本联系资料', '点击展开编辑公司名称、联系人、常用邮箱与重点级别', false);
      const foldBg = makeFoldCard('背景画像与联网核验', '补充官网、行业规模、采购特点与风险等级', false);
      const foldDanger = makeFoldCard('查重合并与归档操作', '同名合并与软删除进回收站', false);

      let pTarget = 'basic';
      buckets.profile.forEach((n) => {
        if (n.classList && (n.classList.contains('ik-contacts') || (n.querySelector && n.querySelector('.ik-contacts')))) {
          secProfile.appendChild(n);
          return;
        }
        const txt = n.textContent || '';
        if (n.classList && n.classList.contains('sec-title')) {
          if (txt.includes('背景画像')) pTarget = 'bg';
          else if (txt.includes('重复') || txt.includes('删除')) pTarget = 'danger';
          else pTarget = 'basic';
        }
        if (pTarget === 'bg') foldBg.body.appendChild(n);
        else if (pTarget === 'danger' || (n.classList && n.classList.contains('cust-danger'))) foldDanger.body.appendChild(n);
        else foldBasic.body.appendChild(n);
      });
      secProfile.appendChild(foldBasic.wrap);
      secProfile.appendChild(foldBg.wrap);
      if (foldDanger.body.childElementCount) secProfile.appendChild(foldDanger.wrap);

      const secTimeline = document.createElement('section');
      secTimeline.className = 'v7-c360-sec';
      secTimeline.dataset.c360Id = 'timeline';
      buckets.timeline.forEach((n) => secTimeline.appendChild(n));

      shell.appendChild(hero);
      shell.appendChild(nav);
      shell.appendChild(secOverview);
      shell.appendChild(secVisits);
      shell.appendChild(secBiz);
      shell.appendChild(secProfile);
      shell.appendChild(secTimeline);
      body.innerHTML = '';
      body.appendChild(shell);

      // 快捷动作按钮
      const openVisitForThis = () => openVisitDrawer({
        customer_id: d.id,
        customer_name: d.company_name,
        customers: [{ id: d.id, company_name: d.company_name, contact_person: d.contact_person || '', country: d.country || '' }],
        onSaved: () => openCustomer(d.id),
      });
      const openDealForThis = (item) => {
        if (window.tdOpenDealDrawer) {
          window.tdOpenDealDrawer({
            item: item || undefined,
            customer_id: d.id,
            customer_name: d.company_name,
            onSaved: () => openCustomer(d.id),
          });
        }
      };
      $('c360BtnVisit').onclick = openVisitForThis;
      $('c360AddVisitInline').onclick = openVisitForThis;
      if ($('c360BtnDeal')) $('c360BtnDeal').onclick = () => openDealForThis(null);
      if ($('c360AddDealInline')) $('c360AddDealInline').onclick = () => openDealForThis(null);
      if ($('c360DealCards')) {
        $('c360DealCards').onclick = (e) => {
          const row = e.target.closest('[data-c360-deal]');
          if (!row) return;
          const dl = deals.find((x) => +x.id === +row.dataset.c360Deal);
          if (dl) openDealForThis(dl);
        };
      }
      $('c360BtnQuote').onclick = () => {
        hideDrawer();
        if (window.tdOpenQuotationFor) window.tdOpenQuotationFor({ customer_id: d.id, customer_name: d.company_name });
      };
      $('c360BtnFolder').onclick = () => {
        hideDrawer();
        if (typeof openFilingFor === 'function') openFilingFor({ customer_id: d.id });
      };
      if ($('c360BtnMerge')) {
        $('c360BtnMerge').onclick = () => {
          if (typeof openMergePicker === 'function') openMergePicker(d.id, d.company_name);
        };
      }
      if ($('c360BtnDel')) {
        $('c360BtnDel').onclick = () => {
          if (typeof custArchive === 'function') custArchive([d.id], 'manual', 0, () => hideDrawer());
        };
      }
      $('c360BtnSea').onclick = async () => {
        const reason = await tdPrompt('请输入退回公海原因（可选）：', '阶段整理释放公海', { title: '退回客户公海池' });
        if (reason === null) return;
        const r = await api('/api/sea/release', { customer_id: d.id, reason });
        toast(r.message, !r.ok);
        if (r.ok) {
          hideDrawer();
          if (typeof loadCustomers === 'function') loadCustomers();
        }
      };

      // 滚动叙事：点击跳转 + 滚动高亮胶囊滑块
      const storyTabs = $('c360StoryTabs');
      const secs = [secOverview, secVisits, secBiz, secProfile, secTimeline];
      const setActiveTab = (secId) => {
        storyTabs.querySelectorAll('.v7-pill-btn').forEach((b) => b.classList.toggle('on', b.dataset.c360Sec === secId));
        if (window.TDFramework && TDFramework.syncPillGlider) TDFramework.syncPillGlider(storyTabs);
      };
      storyTabs.onclick = (e) => {
        const b = e.target.closest('[data-c360-sec]');
        if (!b) return;
        const target = secs.find((s) => s.dataset.c360Id === b.dataset.c360Sec);
        if (target) target.scrollIntoView({ behavior: 'smooth', block: 'start' });
        setActiveTab(b.dataset.c360Sec);
      };
      let scrollRaf = 0;
      body.onscroll = () => {
        if (scrollRaf) return;
        scrollRaf = requestAnimationFrame(() => {
          scrollRaf = 0;
          const topRef = body.getBoundingClientRect().top + 130;
          let active = secs[0].dataset.c360Id;
          secs.forEach((s) => {
            if (s.getBoundingClientRect().top <= topRef) active = s.dataset.c360Id;
          });
          setActiveTab(active);
        });
      };
      requestAnimationFrame(() => {
        if (window.TDFramework && TDFramework.syncPillGlider) TDFramework.syncPillGlider(storyTabs);
      });
    };
  }

})();
