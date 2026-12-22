/* 外贸工作台 v7.0：集装箱装箱模块 · 钢托盘包装规则与 SVG 柜位可视化 */
(function () {
  'use strict';

  const st = {
    sub: 'calculator',
    cfg: null,
    plans: [],
    activeBin: 0,
    viewMode: '3d',
    shellMode: 'xray',
    doorsOpen: true,
    loadStep: 999,
    selBundle: null,
    playTimer: null,
    rulesOpen: true,
    plan: {
      id: 0,
      plan_no: '',
      title: '外贸板材装柜方案',
      quotation_id: 0,
      container_code: '40HQ',
      weight_limit_kg: 26500,
      pallet_fee_cny: 4000,
      items: [
        { profile_code: 'SW-PU-RW-1000', name: '聚氨酯侧封岩棉板-1000mm宽', kind: 'sandwich_wall', thickness_mm: 100, width_mm: 1000, length_m: 10.0, qty_sqm: 960, weight_kg_m2: 23.67 },
        { profile_code: 'SS-01-DW-19', name: '屋面板 DW-19 (彩钢板)', kind: 'single_fixed_2200', thickness_mm: 0.5, width_mm: 468, length_m: 10.0, qty_sqm: 1800, weight_kg_m2: 5.03 },
      ],
    },
    result: null,
  };

  const num = (v, d = 2) => (+v || 0).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });

  function effStackHeight(spec) {
    if (!spec) return 2400;
    const h = +spec.inner_h_mm || 2698;
    const code = String(spec.code || '').toUpperCase();
    const clearance = code.includes('OT') ? 200 : 298;
    return Math.min(2400, Math.max(1200, h - clearance));
  }

  function estimateSandwichWeight(tMm) {
    return Math.round((8.5 + Math.max(10, +tMm || 50) * 0.12) * 100) / 100;
  }

  async function ensureConfig(force) {
    if (!force && st.cfg) return;
    const [cfg, pls] = await Promise.all([api('/api/packing/config'), api('/api/packing/plans')]);
    st.cfg = cfg;
    st.plans = pls.items || [];
    if (!st.plan.plan_no && cfg.next_plan_no) st.plan.plan_no = cfg.next_plan_no;
    if (!st.plan.id && (cfg.containers || []).length) {
      const sp = cfg.containers.find((c) => c.code === st.plan.container_code);
      if (sp) {
        st.plan.weight_limit_kg = +sp.max_weight_kg || 26500;
        st.plan.pallet_fee_cny = sp.default_pallet_fee_cny != null ? +sp.default_pallet_fee_cny : 4000;
      }
    }
  }

  let vp3d = null;
  function dispose3d() {
    if (st.playTimer) { clearInterval(st.playTimer); st.playTimer = null; }
    if (vp3d) { try { vp3d.dispose(); } catch (_) {} vp3d = null; }
  }

  async function runCalc(silent) {
    try {
      const r = await api('/api/packing/calculate', st.plan);
      if (r && r.ok) {
        st.result = r;
        if (st.activeBin >= (r.containers || []).length) st.activeBin = 0;
        const bins = r.containers || [];
        const b = bins[st.activeBin];
        st.loadStep = (b && b.placements && b.placements.length) || 999;
        st.selBundle = null;
        render();
      }
    } catch (e) { if (!silent) showError(e); }
  }

  function container3dPanel(bin, containerSpec) {
    if (!bin) return '<div class="empty">暂无装载柜体</div>';
    const pls = bin.placements || [];
    const maxStep = Math.max(1, pls.length);
    const curStep = Math.min(maxStep, Math.max(1, st.loadStep || maxStep));
    const cog = bin.cog || { balanced: true, long_offset_pct: 0, lat_offset_pct: 0 };
    const wPct = Math.min(100, +bin.weight_util_pct || 0);
    const vPct = Math.min(100, +bin.vol_util_pct || 0);
    const sel = st.selBundle;
    const hudText = sel
      ? ('选中包件 #' + sel.step + '：' + esc(sel.name) + ' · ' + sel.dx_mm + '×' + sel.dz_mm + '×' + sel.dy_mm + ' mm · ' + num(sel.qty_sqm, 1) + ' ㎡ · ' + num(sel.weight_kg, 0) + ' kg')
      : '拖拽左键 360° 旋转视角，滚轮缩放，点击柜内包件查看三维尺寸与重量';

    return '<div class="pk-3d-wrap">' +
      '<div class="pk-3d-bar">' +
        '<div class="v7-seg-mini">' +
          [['iso', '45°立体'], ['doors', '尾门正视'], ['side', '侧面剖视'], ['top', '顶视俯瞰']].map(([k, lb]) =>
            '<button type="button" class="v7-seg-btn" data-pk-cam="' + k + '">' + lb + '</button>'
          ).join('') +
        '</div>' +
        '<div class="v7-seg-mini">' +
          [['xray', '透视'], ['solid', '实体'], ['wire', '线框']].map(([k, lb]) =>
            '<button type="button" class="v7-seg-btn' + (st.shellMode === k ? ' on' : '') + '" data-pk-shell="' + k + '">' + lb + '</button>'
          ).join('') +
        '</div>' +
        '<div class="head-actions">' +
          '<button type="button" class="btn btn-sm" id="btnPkDoors">' + (st.doorsOpen ? '关闭柜门' : '打开柜门') + '</button>' +
          '<button type="button" class="btn btn-sm" id="btnPkPlay">▶ 装柜演示</button>' +
          '<button type="button" class="btn btn-sm" id="btnPkShot">截图 PNG</button>' +
        '</div>' +
      '</div>' +
      '<div class="pk-3d-stage" id="pk3dStage"></div>' +
      '<div class="pk-3d-foot">' +
        '<div class="pk-3d-hud" id="pk3dHud">' + hudText + '</div>' +
        '<div class="pk-3d-controls">' +
          '<span class="pk-cog-badge ' + (cog.balanced ? 'ok' : 'warn') + '">重心' + (cog.balanced ? '均衡' : '偏载') + ' (纵 ' + cog.long_offset_pct + '% · 横 ' + cog.lat_offset_pct + '%)</span>' +
          '<label class="pk-step-wrap"><span>装柜步序 <b>' + curStep + '/' + maxStep + '</b></span><input type="range" min="1" max="' + maxStep + '" value="' + curStep + '" id="pkStepSlider"></label>' +
        '</div>' +
      '</div>' +
      '<div class="qt-var-grid" style="margin-top:8px">' +
        '<div><div class="v7-nc-top"><span>载重利用率</span><b>' + wPct + '%</b></div><div class="pk-meter' + (wPct > 92 ? ' warn' : '') + '"><i style="width:' + wPct + '%"></i></div></div>' +
        '<div><div class="v7-nc-top"><span>容积/托盘利用率</span><b>' + vPct + '%</b></div><div class="pk-meter' + (vPct > 92 ? ' warn' : '') + '"><i style="width:' + vPct + '%"></i></div></div>' +
      '</div>' +
    '</div>';
  }

  function containerSvg(bin, containerSpec) {
    if (!bin) return '<div class="empty">暂无装载柜体</div>';
    const maxH = +(containerSpec && containerSpec.inner_h_mm) || 2698;
    const limH = Math.round(+(bin.eff_stack_h_mm || (st.result && st.result.eff_stack_h_mm) || effStackHeight(containerSpec)) || 2400);
    const wPct = Math.min(100, +bin.weight_util_pct || 0);
    const vPct = Math.min(100, +bin.vol_util_pct || 0);
    const colors = ['#0071e3', '#1a7f4b', '#b3470d', '#6a3fb0', '#2c6f78'];
    const firstIt = (bin.items || [])[0] || {};
    const bayText = (firstIt.cols || 2) + '排×' + (firstIt.len_bays || 1) + '段';
    let curY = 144;
    const layers = (bin.items || []).map((it, idx) => {
      const h = Math.max(18, Math.round((+it.share || 0.2) * 116));
      curY -= h;
      const yPos = Math.max(16, curY);
      const col = colors[idx % colors.length];
      return '<rect x="28" y="' + yPos + '" width="128" height="' + (h - 2) + '" rx="3" fill="' + col + '" opacity="0.86"/>' +
        '<rect x="174" y="' + yPos + '" width="128" height="' + (h - 2) + '" rx="3" fill="' + col + '" opacity="0.72"/>' +
        '<text x="92" y="' + (yPos + h / 2 + 4) + '" text-anchor="middle" font-size="10.5" fill="#fff">' + esc(cut(it.name, 12)) + '</text>' +
        '<text x="238" y="' + (yPos + h / 2 + 4) + '" text-anchor="middle" font-size="10.5" fill="#fff">' + num(it.qty_sqm, 0) + ' ㎡</text>';
    }).join('');

    return '<div class="pk-svg-box">' +
      '<div class="v7-nc-top" style="margin-bottom:8px"><b>柜 #' + bin.index + ' (' + esc(bin.container_code) + ') 横断面双排托盘堆垛示意</b>' +
      '<span class="hint">内净高 ' + maxH + 'mm · 限高 ' + limH + 'mm · ' + bayText + ' · 载重 ' + num(bin.used_weight_kg / 1000, 2) + ' 吨</span></div>' +
      '<svg viewBox="0 0 330 162" width="100%" height="156" aria-label="集装箱横断面装柜示意图">' +
        '<rect x="16" y="10" width="298" height="142" rx="6" fill="none" stroke="var(--muted)" stroke-width="2" opacity="0.55"/>' +
        '<line x1="16" y1="22" x2="314" y2="22" stroke="#d97706" stroke-width="1" stroke-dasharray="4 4"/>' +
        '<text x="310" y="19" text-anchor="end" font-size="9.5" fill="#d97706">' + limH + 'mm 钢托盘限高线</text>' +
        layers +
        '<rect x="24" y="146" width="136" height="5" rx="2" fill="var(--muted)"/>' +
        '<rect x="170" y="146" width="136" height="5" rx="2" fill="var(--muted)"/>' +
      '</svg>' +
      '<div class="qt-var-grid" style="margin-top:8px">' +
        '<div><div class="v7-nc-top"><span>载重利用率</span><b>' + wPct + '%</b></div><div class="pk-meter' + (wPct > 92 ? ' warn' : '') + '"><i style="width:' + wPct + '%"></i></div></div>' +
        '<div><div class="v7-nc-top"><span>容积/托盘利用率</span><b>' + vPct + '%</b></div><div class="pk-meter' + (vPct > 92 ? ' warn' : '') + '"><i style="width:' + vPct + '%"></i></div></div>' +
      '</div>' +
    '</div>';
  }

  function renderPackRulesTable() {
    const wall = (st.cfg && st.cfg.wall_table) || [];
    const roof = (st.cfg && st.cfg.roof_table) || [];
    return '<div class="grid-2">' +
      '<div class="panel"><div class="panel-head"><h2>墙板 · 钢托盘装柜标准 (无瓦楞)</h2><span class="hint">单包高2400mm · 1m宽 · 双排</span></div>' +
        '<div class="table-wrap"><table class="table"><thead><tr><th>厚度(mm)</th><th class="num">单包块数</th><th class="num">单柜面积(㎡)</th><th class="num">包装费(元/㎡)</th><th></th></tr></thead><tbody>' +
        wall.map((r) => '<tr><td class="num">' + r.thickness_mm + '</td><td class="num">' + r.pcs_per_bundle + '</td><td class="num"><b>' + r.sqm_per_container + '</b></td><td class="num">' + num(r.fee_per_sqm) + '</td>' +
          '<td><button type="button" class="btn btn-sm" data-add-pack="sandwich_wall" data-t="' + r.thickness_mm + '" data-sqm="' + r.sqm_per_container + '">加入</button></td></tr>').join('') +
        '</tbody></table></div></div>' +
      '<div class="panel"><div class="panel-head"><h2>屋面板 · 42mm瓦楞扣合装柜标准</h2><span class="hint">单包高2400mm · 扣合排布</span></div>' +
        '<div class="table-wrap"><table class="table"><thead><tr><th>厚度(mm)</th><th class="num">单包块数</th><th class="num">单柜面积(㎡)</th><th class="num">包装费(元/㎡)</th><th></th></tr></thead><tbody>' +
        roof.map((r) => '<tr><td class="num">' + r.thickness_mm + '</td><td class="num">' + r.pcs_per_bundle + '</td><td class="num"><b>' + r.sqm_per_container + '</b></td><td class="num">' + num(r.fee_per_sqm) + '</td>' +
          '<td><button type="button" class="btn btn-sm" data-add-pack="sandwich_roof" data-t="' + r.thickness_mm + '" data-sqm="' + r.sqm_per_container + '">加入</button></td></tr>').join('') +
        '</tbody></table></div></div>' +
    '</div>';
  }

  function render() {
    dispose3d();
    const host = $('pkBox');
    if (!host) return;
    const cfg = st.cfg || { containers: [], rules: [] };
    const r = st.result;
    const bins = (r && r.containers) || [];
    const curBin = bins[st.activeBin] || bins[0];

    const subBar = '<div class="v7-subnav">' +
      '<div class="v7-pill-tabs" id="pkSubBar">' +
        '<span class="v7-pill-glider" aria-hidden="true"></span>' +
        '<button type="button" class="v7-pill-btn' + (st.sub === 'calculator' ? ' on' : '') + '" data-pk-sub="calculator">智能配柜核算</button>' +
        '<button type="button" class="v7-pill-btn' + (st.sub === 'rules' ? ' on' : '') + '" data-pk-sub="rules">钢托盘包装速查表</button>' +
      '</div>' +
      '<div class="head-actions">' +
        '<button type="button" class="btn btn-sm" id="btnPkHistory">历史方案 (' + st.plans.length + ')</button>' +
        '<button type="button" class="btn btn-sm" id="btnPkImportQuote">从报价单导入</button>' +
        '<button type="button" class="btn btn-sm btn-primary" id="btnPkSave">保存装箱方案</button>' +
        (st.plan.id ? '<a class="btn btn-sm" href="/api/packing/export.xlsx?id=' + st.plan.id + '">导出 Excel 装箱单</a>' : '') +
      '</div></div>';

    if (st.sub === 'rules') {
      host.innerHTML = subBar + renderPackRulesTable();
      wireEvents(host);
      if (window.TDFramework && TDFramework.syncPillGlider) {
        requestAnimationFrame(() => TDFramework.syncPillGlider($('pkSubBar')));
      }
      return;
    }

    const specLabelMap = { '40HQ': '40HQ 高柜', '40GP': '40GP 普柜', '20GP': '20GP 小柜', '40OT': '40OT 开顶' };
    const curSpec = (cfg.containers || []).find((c) => c.code === st.plan.container_code) || (r && r.container) || null;
    const specMeta = curSpec
      ? ('<div class="pk-spec-meta">内净 ' + num(curSpec.inner_len_mm / 1000, 2) + ' × ' + num(curSpec.inner_w_mm / 1000, 2) + ' × ' + num(curSpec.inner_h_mm / 1000, 2) +
          ' m · 容积 ' + num(curSpec.volume_m3, 1) + ' m³ · 额定载重 ' + num(curSpec.max_weight_kg / 1000, 1) + 't · 托盘限高 ' + Math.round(effStackHeight(curSpec)) + 'mm</div>')
      : '';
    const specBar = '<div class="pk-spec-wrap"><span>目标柜型</span>' +
      '<div class="v7-pill-tabs" id="pkSpecBar" role="tablist">' +
        '<span class="v7-pill-glider" aria-hidden="true"></span>' +
        (cfg.containers || []).map((c) => {
          const lbl = specLabelMap[c.code] || c.name || c.code;
          return '<button type="button" class="v7-pill-btn' + (st.plan.container_code === c.code ? ' on' : '') + '" data-pk-spec="' + esc(c.code) + '" title="' + esc(c.name) + '">' + esc(lbl) + '</button>';
        }).join('') +
      '</div>' + specMeta + '</div>';

    const warnList = (r && Array.isArray(r.warnings)) ? r.warnings : [];
    const warningsHtml = warnList.length
      ? warnList.map((msg) => {
          const isDanger = String(msg).includes('超长不可装') || String(msg).includes('超宽不可装');
          const fixBtn = isDanger && st.plan.container_code === '20GP'
            ? '<button type="button" class="btn btn-sm btn-primary" id="btnPkSwitch40HQ">一键切换至 40HQ 高柜</button>'
            : '';
          return '<div class="pk-alert ' + (isDanger ? 'danger' : 'tip') + '"><span>' + esc(msg) + '</span>' + fixBtn + '</div>';
        }).join('')
      : '';

    const kpis = r ? (
      '<div class="stat-grid" style="margin-bottom:14px">' +
        '<div class="stat warn"><div class="k">需用集装箱</div><div class="v">' + r.containers_needed + '<small>个 ' + esc(r.container.code) + '</small></div><div class="s">默认单柜载重 ' + num(r.weight_limit_kg / 1000, 1) + ' 吨</div></div>' +
        '<div class="stat"><div class="k">装货总面积</div><div class="v">' + num(r.total_sqm, 0) + '<small>㎡</small></div><div class="s">共 ' + st.plan.items.length + ' 项板材</div></div>' +
        '<div class="stat"><div class="k">货物总毛重</div><div class="v">' + num(r.total_weight_tons, 2) + '<small>吨</small></div><div class="s">' + num(r.total_weight_kg, 0) + ' kg</div></div>' +
        '<div class="stat"><div class="k">平均载重利用率</div><div class="v">' + r.avg_weight_util + '<small>%</small></div><div class="s">平均容积占柜 ' + r.avg_vol_util + '%</div></div>' +
        '<div class="stat"><div class="k">钢托盘包装费</div><div class="v">¥' + num(r.total_pallet_fee_cny, 0) + '</div><div class="s">可一键回填报价单</div></div>' +
      '</div>'
    ) : '';

    host.innerHTML = subBar + kpis +
      '<div class="pk-layout">' +
        '<div class="panel">' +
          '<div class="panel-head"><h2>柜型参数与装载清单</h2><button type="button" class="btn btn-sm btn-primary" id="btnPkAddItem">+ 加板材</button></div>' +
          '<div class="form">' +
            '<label class="field"><span>方案名称</span><input class="input" id="pkTitle" value="' + esc(st.plan.title) + '"></label>' +
            specBar +
            '<div class="form-row">' +
              '<label class="field"><span>限重标准 (kg)</span><input type="number" step="500" class="input" id="pkWeightLim" value="' + esc(st.plan.weight_limit_kg) + '"></label>' +
              '<label class="field"><span>单柜钢托盘及加固费 (CNY)</span><input type="number" step="100" class="input" id="pkPalletFee" value="' + esc(st.plan.pallet_fee_cny) + '"></label>' +
            '</div>' +
          '</div>' +
          '<div class="sec-title" style="margin-top:14px">待装板材明细</div>' +
          st.plan.items.map((it, idx) => {
            const isSw = String(it.kind || '').startsWith('sandwich');
            const estW = isSw ? estimateSandwichWeight(it.thickness_mm) : 0;
            const curW = +it.weight_kg_m2 || 0;
            const wOff = isSw && estW > 0 && Math.abs(curW - estW) / estW > 0.35;
            const wHint = wOff
              ? ('<div class="pk-w-hint"><span>当前单重 ' + num(curW, 2) + ' kg/㎡ 与 ' + (+it.thickness_mm || 50) + 'mm 夹芯板常规自重（约 ' + num(estW, 1) + ' kg/㎡）偏差较大</span>' +
                  '<button type="button" class="link" data-pk-fixw="' + idx + '" data-w="' + estW + '">按厚度校准</button></div>')
              : '';
            return '<div class="pk-bin-card">' +
              '<div class="v7-nc-top" style="margin-bottom:6px"><b>' + (idx + 1) + '. ' + esc(it.name) + '</b><button type="button" class="btn btn-sm btn-danger" data-pk-del="' + idx + '">删</button></div>' +
              '<div class="qt-var-grid">' +
                '<label class="field"><span>包装口径</span><select class="select pk-it-inp" data-idx="' + idx + '" data-k="kind">' +
                  [['sandwich_wall', '夹芯墙板(钢托盘)'], ['sandwich_roof', '夹芯屋面(42mm瓦楞)'], ['single_fixed_2200', '单板2200㎡体积限'], ['single_weight_20t', '单板20t载重限']].map(([k, l]) =>
                    '<option value="' + k + '"' + (it.kind === k ? ' selected' : '') + '>' + l + '</option>'
                  ).join('') +
                '</select></label>' +
                '<label class="field"><span>厚度 (mm)</span><input type="number" step="0.1" class="input pk-it-inp" data-idx="' + idx + '" data-k="thickness_mm" value="' + esc(it.thickness_mm) + '"></label>' +
                '<label class="field"><span>单板长 (m)</span><input type="number" step="0.1" class="input pk-it-inp" data-idx="' + idx + '" data-k="length_m" value="' + esc(it.length_m) + '"></label>' +
                '<label class="field"><span>总面积 (㎡)</span><input type="number" step="1" class="input pk-it-inp" data-idx="' + idx + '" data-k="qty_sqm" value="' + esc(it.qty_sqm) + '"></label>' +
                '<label class="field"><span>单重 (kg/㎡)</span><input type="number" step="0.01" class="input pk-it-inp" data-idx="' + idx + '" data-k="weight_kg_m2" value="' + esc(it.weight_kg_m2) + '"></label>' +
                '<label class="field"><span>有效宽 (mm)</span><input type="number" step="10" class="input pk-it-inp" data-idx="' + idx + '" data-k="width_mm" value="' + esc(it.width_mm) + '"></label>' +
              '</div>' + wHint +
            '</div>';
          }).join('') +
          '<div class="form-actions"><button type="button" class="btn btn-primary" id="btnPkCalc">重新计算配柜</button></div>' +
        '</div>' +

        '<div>' +
          '<div class="panel">' +
            '<div class="panel-head"><h2>分柜明细与 3D 装柜模拟</h2>' +
              '<div class="head-actions">' +
                '<div class="v7-seg-mini">' +
                  '<button type="button" class="v7-seg-btn' + (st.viewMode === '3d' ? ' on' : '') + '" data-pk-view="3d">3D 真实集装箱</button>' +
                  '<button type="button" class="v7-seg-btn' + (st.viewMode === '2d' ? ' on' : '') + '" data-pk-view="2d">2D 横断面图</button>' +
                '</div>' +
                '<button type="button" class="btn btn-sm btn-primary" id="btnPkBlueprint"' + (r ? '' : ' disabled') + '>生成装柜蓝图</button>' +
                '<button type="button" class="btn btn-sm" id="btnPkFeeToQuote"' + (r ? '' : ' disabled') + '>将包装费回填报价单</button>' +
              '</div>' +
            '</div>' +
            warningsHtml +
            (bins.length ? (
              '<div class="pk-bin-tabs">' +
                bins.map((b, i) => '<button type="button" class="chip' + (st.activeBin === i ? ' on' : '') + '" data-pk-bin="' + i + '">柜 #' + b.index + ' (' + b.fill_pct + '%)</button>').join('') +
              '</div>' +
              (st.viewMode === '3d' ? container3dPanel(curBin, r.container) : containerSvg(curBin, r.container)) +
              '<div class="table-wrap"><table class="table"><thead><tr><th>装入物料</th><th class="num">厚度</th><th class="num">面积(㎡)</th><th class="num">毛重(kg)</th><th class="num">包装费(¥)</th></tr></thead><tbody>' +
              (curBin.items || []).map((x) =>
                '<tr><td class="cell-main">' + esc(x.name) + '</td><td class="num">' + x.thickness_mm + 'mm</td><td class="num">' + num(x.qty_sqm, 1) + '</td><td class="num">' + num(x.weight_kg, 0) + '</td><td class="num">¥' + num(x.pallet_fee_cny) + '</td></tr>'
              ).join('') +
              '</tbody></table></div>'
            ) : '<div class="td-empty"><b>' + (warnList.length ? '当前板材无法装入所选柜型' : '请添加板材并点「重新计算配柜」') + '</b>' + (warnList.length ? '请按上方提示切换更大柜型或调整板长。' : '系统将自动按载重上限与钢托盘高限输出最省柜方案。') + '</div>') +
          '</div>' +

          (r && (r.items || []).length ? (
            '<div class="panel" style="margin-top:14px">' +
              '<div class="panel-head"><h2>各品项装柜参数核算</h2><button type="button" class="link" id="btnTogglePackRef">' + (st.rulesOpen ? '收起' : '展开') + '</button></div>' +
              '<div class="v7-mask-panel' + (st.rulesOpen ? ' open' : '') + '"><div class="v7-mask-inner">' +
                '<div class="table-wrap"><table class="table"><thead><tr><th>品项</th><th>包装规格</th><th class="num">单柜上限(㎡)</th><th class="num">占柜系数</th><th>瓶颈</th><th class="num">包装费(¥/㎡)</th></tr></thead><tbody>' +
                r.items.map((x) => {
                  const tagCls = x.cannot_fit ? 'danger' : (x.bottleneck === '限重瓶颈' ? 'warn' : 'neutral');
                  return '<tr><td class="cell-main">' + esc(x.name) + '</td><td>' + esc(x.pack_desc) + '</td><td class="num">' + (x.cannot_fit ? '—' : num(x.container_cap_sqm, 0)) + '</td><td class="num">' + (x.cannot_fit ? '—' : x.container_share) + '</td><td><span class="tag ' + tagCls + '">' + esc(x.bottleneck) + '</span></td><td class="num">' + (x.cannot_fit ? '—' : num(x.fee_per_sqm)) + '</td></tr>';
                }).join('') +
                '</tbody></table></div>' +
              '</div></div>' +
            '</div>'
          ) : '') +
        '</div>' +
      '</div>';

    wireEvents(host);
    if (st.viewMode === '3d' && bins.length && window.TDContainer3D) {
      const stage = $('pk3dStage');
      if (stage) {
        vp3d = window.TDContainer3D.mount(stage, {
          bin: curBin,
          spec: r.container,
          onSelect: (pl) => {
            st.selBundle = pl;
            const hud = $('pk3dHud');
            if (hud) {
              hud.textContent = pl
                ? ('选中包件 #' + pl.step + '：' + pl.name + ' · ' + pl.dx_mm + '×' + pl.dz_mm + '×' + pl.dy_mm + ' mm · ' + num(pl.qty_sqm, 1) + ' ㎡ · ' + num(pl.weight_kg, 0) + ' kg')
                : '拖拽左键 360° 旋转视角，滚轮缩放，点击柜内包件查看三维尺寸与重量';
            }
          },
        });
        if (vp3d) {
          vp3d.setShellMode(st.shellMode);
          vp3d.setDoorsOpen(st.doorsOpen);
          vp3d.setVisibleSteps(st.loadStep);
        }
      }
    }
    if (window.TDFramework) {
      requestAnimationFrame(() => {
        if (TDFramework.syncPillGlider) {
          TDFramework.syncPillGlider($('pkSubBar'));
          TDFramework.syncPillGlider($('pkSpecBar'));
        }
        if (TDFramework.animateNumbers) {
          TDFramework.animateNumbers(host, '.stat .v');
        }
      });
    }
  }

  async function openHistoryDrawer() {
    await ensureConfig(true);
    $('drawerTitle').textContent = '历史装箱方案 (' + st.plans.length + ')';
    $('drawerFoot').hidden = true;
    $('drawerBody').innerHTML = st.plans.length ? st.plans.map((p) =>
      '<div style="padding:12px;border-radius:var(--rad-2);background:var(--panel);margin-bottom:8px;display:flex;justify-content:space-between;align-items:center">' +
        '<div><b>' + esc(p.plan_no) + ' · ' + esc(p.title) + '</b>' +
        '<div class="hint">' + p.containers_needed + 'x' + esc(p.container_code) + ' · ' + num(p.total_sqm, 0) + '㎡ · ' + num(p.total_weight_kg / 1000, 2) + 't</div></div>' +
        '<div class="head-actions"><button type="button" class="btn btn-sm btn-primary" data-pkload="' + p.id + '">打开</button>' +
        '<button type="button" class="btn btn-sm btn-danger" data-pkdel="' + p.id + '">删</button></div>' +
      '</div>'
    ).join('') : '<div class="td-empty"><b>暂无已保存的装箱方案</b></div>';
    $('drawer').classList.add('show'); $('drawerMask').classList.add('show'); document.body.classList.add('drawer-overlay');
    $('drawerBody').onclick = async (e) => {
      const ld = e.target.closest('[data-pkload]');
      if (ld) {
        const d = await api('/api/packing/plan?id=' + ld.dataset.pkload);
        if (d.ok) {
          st.plan = Object.assign({}, d.plan, { items: d.items || [] });
          st.result = d.plan.result || null;
          closeDrawer(); render();
        }
        return;
      }
      const dl = e.target.closest('[data-pkdel]');
      if (dl) {
        await api('/api/packing/plan/delete', { id: +dl.dataset.pkdel });
        openHistoryDrawer();
      }
    };
  }

  async function openQuoteImportDrawer() {
    const qlist = await api('/api/quote/list');
    const items = qlist.items || [];
    $('drawerTitle').textContent = '从自动报价单导入板材清单';
    $('drawerFoot').hidden = true;
    $('drawerBody').innerHTML = items.length ? items.map((q) =>
      '<div style="padding:12px;border-radius:var(--rad-2);background:var(--panel);margin-bottom:8px;display:flex;justify-content:space-between;align-items:center">' +
        '<div><b>' + esc(q.quote_no) + ' · ' + esc(q.title || q.customer_name || '') + '</b><div class="hint">' + esc(q.currency) + ' ' + num(q.total_fx) + '</div></div>' +
        '<button type="button" class="btn btn-sm btn-primary" data-imp-q="' + q.id + '">导入</button>' +
      '</div>'
    ).join('') : '<div class="td-empty"><b>还没有保存的报价单</b>请先在「自动报价」中保存一份报价单。</div>';
    $('drawer').classList.add('show'); $('drawerMask').classList.add('show'); document.body.classList.add('drawer-overlay');
    $('drawerBody').onclick = async (e) => {
      const b = e.target.closest('[data-imp-q]');
      if (!b) return;
      const d = await api('/api/quote/detail?id=' + b.dataset.impQ);
      if (d.ok && d.items) {
        st.plan.quotation_id = d.quotation.id;
        st.plan.title = (d.quotation.title || d.quotation.quote_no) + ' 装柜方案';
        st.plan.items = d.items.map((x) => ({
          profile_code: x.profile_code,
          name: x.profile_name,
          kind: (x.profile_name || '').includes('屋面') ? 'sandwich_roof' : (x.core_thickness_mm > 0 ? 'sandwich_wall' : 'single_weight_20t'),
          thickness_mm: x.thickness_mm || x.core_thickness_mm || 50,
          width_mm: x.width_mm || 1000,
          length_m: x.length_m || 10.0,
          qty_sqm: x.qty_sqm || 0,
          weight_kg_m2: x.weight_kg_m2 || 12,
        }));
        closeDrawer(); runCalc();
      }
    };
  }

  function openBlueprintPreview() {
    if (typeof window.tdOpenFormalQuotation !== 'function') {
      return toast('正式装柜蓝图组件尚未就绪', true);
    }
    const synthQuote = {
      quote_no: st.plan.plan_no || 'PACK-40HQ',
      title: st.plan.title || '外贸板材装柜方案',
      currency: 'USD',
      fx_rate: 7.2,
      incoterm: 'FOB',
      port: 'Tianjin',
      items: (st.plan.items || []).map((it) => ({
        profile_code: it.profile_code || 'CUSTOM',
        profile_name: it.name || '夹芯板',
        panel_kind: String(it.kind || '').startsWith('sandwich') ? 'sandwich' : 'single',
        core_thickness_mm: it.thickness_mm || 100,
        thickness_mm: it.thickness_mm || 100,
        width_mm: it.width_mm || 1000,
        length_m: it.length_m || 10.0,
        qty_sqm: it.qty_sqm || 0,
        pack_rule_code: it.kind || 'sandwich_wall',
        weight_kg_m2: it.weight_kg_m2 || 18,
      })),
    };
    window.tdOpenFormalQuotation(synthQuote, {
      onlyLoading: true,
      includeDrawings: false,
      includeLoading: true,
      drawerTitle: (st.plan.container_code || '40HQ') + ' 装柜示意图蓝图预览 · ' + (st.plan.plan_no || st.plan.title || '新方案'),
    });
  }

  function wireEvents(host) {
    host.onclick = async (e) => {
      const subBtn = e.target.closest('[data-pk-sub]');
      if (subBtn) { st.sub = subBtn.dataset.pkSub; render(); return; }
      const specBtn = e.target.closest('[data-pk-spec]');
      if (specBtn) {
        const code = specBtn.dataset.pkSpec;
        if (code && code !== st.plan.container_code) {
          st.plan.container_code = code;
          const sp = ((st.cfg && st.cfg.containers) || []).find((c) => c.code === code);
          if (sp) {
            st.plan.pallet_fee_cny = sp.default_pallet_fee_cny;
            st.plan.weight_limit_kg = +sp.max_weight_kg || 26500;
          }
          host.querySelectorAll('[data-pk-spec]').forEach((b) => b.classList.toggle('on', b.dataset.pkSpec === code));
          if (window.TDFramework && TDFramework.syncPillGlider) TDFramework.syncPillGlider($('pkSpecBar'));
          runCalc();
        }
        return;
      }
      if (e.target.id === 'btnPkSwitch40HQ') {
        st.plan.container_code = '40HQ';
        const sp = ((st.cfg && st.cfg.containers) || []).find((c) => c.code === '40HQ');
        if (sp) {
          st.plan.pallet_fee_cny = sp.default_pallet_fee_cny;
          st.plan.weight_limit_kg = +sp.max_weight_kg || 26500;
        }
        runCalc();
        return;
      }
      const fixWBtn = e.target.closest('[data-pk-fixw]');
      if (fixWBtn) {
        const it = st.plan.items[+fixWBtn.dataset.pkFixw];
        if (it) {
          it.weight_kg_m2 = +fixWBtn.dataset.w || estimateSandwichWeight(it.thickness_mm);
          toast('已将「' + it.name + '」单重校准为 ' + it.weight_kg_m2 + ' kg/㎡');
          runCalc();
        }
        return;
      }
      const binBtn = e.target.closest('[data-pk-bin]');
      if (binBtn) {
        st.activeBin = +binBtn.dataset.pkBin;
        const bins = (st.result && st.result.containers) || [];
        const b = bins[st.activeBin];
        st.loadStep = (b && b.placements && b.placements.length) || 999;
        st.selBundle = null;
        render(); return;
      }
      const viewBtn = e.target.closest('[data-pk-view]');
      if (viewBtn) { st.viewMode = viewBtn.dataset.pkView; render(); return; }
      const camBtn = e.target.closest('[data-pk-cam]');
      if (camBtn && vp3d) { vp3d.setView(camBtn.dataset.pkCam); return; }
      const shBtn = e.target.closest('[data-pk-shell]');
      if (shBtn) {
        st.shellMode = shBtn.dataset.pkShell;
        if (vp3d) vp3d.setShellMode(st.shellMode);
        host.querySelectorAll('[data-pk-shell]').forEach((b) => b.classList.toggle('on', b.dataset.pkShell === st.shellMode));
        return;
      }
      if (e.target.id === 'btnPkDoors') {
        st.doorsOpen = !st.doorsOpen;
        if (vp3d) vp3d.setDoorsOpen(st.doorsOpen);
        e.target.textContent = st.doorsOpen ? '关闭柜门' : '打开柜门';
        return;
      }
      if (e.target.id === 'btnPkPlay' && vp3d) {
        if (st.playTimer) {
          clearInterval(st.playTimer);
          st.playTimer = null;
          e.target.textContent = '▶ 装柜演示';
          return;
        }
        const slider = $('pkStepSlider');
        const maxS = slider ? +slider.max : 1;
        let cur = 0;
        e.target.textContent = '⏸ 暂停演示';
        st.playTimer = setInterval(() => {
          cur += 1;
          st.loadStep = cur;
          if (slider) slider.value = String(cur);
          const lbl = slider && slider.parentElement && slider.parentElement.querySelector('b');
          if (lbl) lbl.textContent = cur + '/' + maxS;
          if (vp3d) vp3d.setVisibleSteps(cur);
          if (cur >= maxS) {
            clearInterval(st.playTimer);
            st.playTimer = null;
            const btnP = $('btnPkPlay');
            if (btnP) btnP.textContent = '▶ 装柜演示';
          }
        }, 420);
        return;
      }
      if (e.target.id === 'btnPkShot' && vp3d) {
        vp3d.capturePngBlob(1440, 810).then((blob) => {
          if (!blob) return;
          const a = document.createElement('a');
          const u = URL.createObjectURL(blob);
          a.href = u;
          a.download = 'DUOWEI_3D_Container.png';
          document.body.appendChild(a);
          a.click();
          a.remove();
          setTimeout(() => URL.revokeObjectURL(u), 1500);
          toast('已下载 3D 集装箱装柜高清截图');
        });
        return;
      }
      if (e.target.id === 'btnPkBlueprint') return openBlueprintPreview();
      if (e.target.id === 'btnPkCalc') return runCalc();
      if (e.target.id === 'btnPkHistory') return openHistoryDrawer();
      if (e.target.id === 'btnPkImportQuote') return openQuoteImportDrawer();
      if (e.target.id === 'btnTogglePackRef') { st.rulesOpen = !st.rulesOpen; render(); return; }
      if (e.target.id === 'btnPkAddItem') {
        st.plan.items.push({ profile_code: 'CUSTOM', name: '新增夹芯墙板', kind: 'sandwich_wall', thickness_mm: 75, width_mm: 1000, length_m: 10.0, qty_sqm: 640, weight_kg_m2: 18.0 });
        runCalc(); return;
      }
      const del = e.target.closest('[data-pk-del]');
      if (del) { st.plan.items.splice(+del.dataset.pkDel, 1); runCalc(true); return; }
      const addPack = e.target.closest('[data-add-pack]');
      if (addPack) {
        const kind = addPack.dataset.addPack;
        const t = +addPack.dataset.t;
        const sqm = +addPack.dataset.sqm;
        st.plan.items.push({
          profile_code: kind + '_' + t,
          name: (kind === 'sandwich_roof' ? '夹芯屋面板 ' : '夹芯墙板 ') + t + 'mm',
          kind, thickness_mm: t, width_mm: 1000, length_m: 10.0, qty_sqm: sqm,
          weight_kg_m2: kind === 'sandwich_roof' ? 16 + t * 0.12 : 12 + t * 0.12,
        });
        st.sub = 'calculator'; runCalc(); return;
      }
      if (e.target.id === 'btnPkSave') {
        const r = await api('/api/packing/plan/save', st.plan);
        toast(r.message, !r.ok);
        if (r.ok) { st.plan.id = r.id; st.plan.plan_no = r.plan_no; st.result = r.result; await ensureConfig(true); render(); }
        return;
      }
      if (e.target.id === 'btnPkFeeToQuote' && st.result) {
        if (window.tdApplyPackingFeeToQuote) window.tdApplyPackingFeeToQuote(st.result.total_pallet_fee_cny);
      }
    };

    host.oninput = (e) => {
      if (e.target.id === 'pkStepSlider' && vp3d) {
        st.loadStep = +e.target.value || 1;
        vp3d.setVisibleSteps(st.loadStep);
        const lbl = e.target.parentElement && e.target.parentElement.querySelector('b');
        if (lbl) lbl.textContent = st.loadStep + '/' + e.target.max;
      }
    };

    host.onchange = (e) => {
      const id = e.target.id;
      if (id === 'pkTitle') { st.plan.title = e.target.value; return; }
      if (id === 'pkWeightLim') { st.plan.weight_limit_kg = +e.target.value || 20000; runCalc(); return; }
      if (id === 'pkPalletFee') { st.plan.pallet_fee_cny = +e.target.value || 0; runCalc(); return; }
      if (e.target.classList.contains('pk-it-inp')) {
        const it = st.plan.items[+e.target.dataset.idx];
        const k = e.target.dataset.k;
        if (it && k) {
          it[k] = k === 'kind' ? e.target.value : (+e.target.value || 0);
          runCalc(true);
        }
      }
    };
  }

  window.tdSendToPacking = async function (items, quoteId, title) {
    await ensureConfig();
    st.plan.quotation_id = quoteId || 0;
    st.plan.title = (title || '报价联动') + ' 装柜方案';
    st.plan.items = (items || []).map((x) => ({
      profile_code: x.profile_code || '',
      name: x.profile_name || '板材',
      kind: x.pack_rule_code || (x.core_thickness_mm > 0 ? 'sandwich_wall' : 'single_weight_20t'),
      thickness_mm: x.thickness_mm || x.core_thickness_mm || 50,
      width_mm: x.width_mm || 1000,
      length_m: x.length_m || 10.0,
      qty_sqm: x.qty_sqm || 0,
      weight_kg_m2: x.weight_kg_m2 || 12,
      pack_cap_sqm: x.pack_cap_sqm || 0,
    }));
    st.sub = 'calculator';
    if (typeof go === 'function') go('packing');
  };

  if (window.TDFramework) {
    window.TDFramework.registerModule({
      id: 'packing',
      title: '集装箱装箱与托盘核算',
      crumb: '20GP / 40GP / 40HQ 载重体积均衡 · 钢托盘包装规则 · 装箱单导出',
      subTabs: [
        { id: 'calculator', label: '智能配柜核算', desc: '多品项分柜、载重与体积平衡' },
        { id: 'rules', label: '钢托盘包装速查表', desc: '墙板与42mm屋面瓦楞装柜标准' },
      ],
      setSubTab: async (sub) => { st.sub = sub; await ensureConfig(); render(); },
      load: async (sub) => {
        if (sub) st.sub = sub;
        try { await ensureConfig(); await runCalc(true); } catch (e) { showError(e); }
      },
    });
  }
})();
