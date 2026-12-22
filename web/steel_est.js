/* ============================================================================
   外贸工作台 v7.2 · 钢结构工程量与项目成本概算前端（对齐 4 表 Excel 成本分析模型）
   ============================================================================ */
(function () {
  'use strict';

  const st = {
    loaded: false,
    loading: false,
    presets: [],
    paintPresets: [],
    input: null,
    result: null,
    ledgerTab: 'cost',
    activeSection: 'bldg',
    timer: null,
    onImport: null,
    fxLive: null,
    fxLoading: false,
  };

  const num = (v, d = 2) => (+v || 0).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
  const esc = (s) => (typeof window.esc === 'function' ? window.esc(s) : String(s == null ? '' : s).replace(/[&<>"']/g, (m) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[m])));

  async function ensureLoaded() {
    if (st.loaded && st.input && st.result) return;
    if (st.loading) return;
    st.loading = true;
    try {
      const [d, fx] = await Promise.all([
        api('/api/quote/steel/defaults'),
        api('/api/quote/fx').catch(() => null),
      ]);
      if (d && d.ok) {
        st.presets = d.presets || [];
        st.paintPresets = d.paint_presets || [];
        st.input = JSON.parse(JSON.stringify(d.default_input));
        st.result = d.sample;
        if (fx && fx.ok && fx.rates_to_cny && +fx.rates_to_cny.USD > 0) {
          st.fxLive = fx;
          st.input.commercial.fx_rate = Math.round(+fx.rates_to_cny.USD * 10000) / 10000;
          const r2 = await api('/api/quote/steel/calc', st.input).catch(() => null);
          if (r2 && r2.ok) st.result = r2;
        }
        st.loaded = true;
      }
    } finally {
      st.loading = false;
    }
  }

  function scheduleCalc() {
    clearTimeout(st.timer);
    st.timer = setTimeout(() => runCalc(false), 180);
  }

  async function runCalc(rerenderAll) {
    if (!st.input) return;
    try {
      const r = await api('/api/quote/steel/calc', st.input);
      if (r && r.ok) {
        st.result = r;
        if (rerenderAll) {
          refreshHost();
        } else {
          const right = document.getElementById('v7SteelRight');
          if (right) right.innerHTML = renderRightHtml();
        }
      }
    } catch (e) {
      if (typeof toast === 'function') toast('概算计算失败：' + (e.message || e), true);
    }
  }

  function refreshHost() {
    const host = document.getElementById('v7SteelWrap');
    if (host) {
      host.innerHTML = renderInner();
      wireEvents(host);
    }
  }

  function renderBuildingCard(b, idx, len) {
    return '<div class="v7-st-bldg" data-bidx="' + idx + '">' +
      '<div class="v7-st-bhd">' +
        '<input type="text" class="input" data-bf="name" value="' + esc(b.name) + '" style="max-width:160px;height:30px;font-weight:600">' +
        (len > 1 ? '<button type="button" class="btn btn-sm btn-danger" data-bdel="' + idx + '">删</button>' : '') +
      '</div>' +
      '<div class="v7-st-g4">' +
        '<label class="field"><span>长 (m)</span><input type="number" step="1" class="input" data-bf="length" value="' + esc(b.length) + '"></label>' +
        '<label class="field"><span>宽 (m)</span><input type="number" step="1" class="input" data-bf="width" value="' + esc(b.width) + '"></label>' +
        '<label class="field"><span>檐高 (m)</span><input type="number" step="0.5" class="input" data-bf="wall_h" value="' + esc(b.wall_h) + '"></label>' +
        '<label class="field"><span>夹层 (㎡)</span><input type="number" step="10" class="input" data-bf="mezz_area" value="' + esc(b.mezz_area) + '"></label>' +
      '</div>' +
      '<div class="v7-st-g4">' +
        '<label class="field"><span>主钢 (kg/㎡)</span><input type="number" step="0.5" class="input" data-bf="kg_main" value="' + esc(b.kg_main) + '"></label>' +
        '<label class="field"><span>次钢 (kg/㎡)</span><input type="number" step="0.5" class="input" data-bf="kg_sec" value="' + esc(b.kg_sec) + '"></label>' +
        '<label class="field"><span>檩条 (kg/㎡)</span><input type="number" step="0.5" class="input" data-bf="kg_purlin" value="' + esc(b.kg_purlin) + '"></label>' +
        '<label class="field"><span>雨棚 (㎡)</span><input type="number" step="5" class="input" data-bf="canopy_area" value="' + esc(b.canopy_area) + '"></label>' +
      '</div>' +
    '</div>';
  }

  function renderLeftHtml() {
    const inp = st.input;
    const res = st.result;
    const sc = inp.steel;
    const cl = inp.cladding;
    const op = inp.openings;
    const com = inp.commercial;
    const sec = st.activeSection;

    const previewProf = cl.mode === 'sandwich'
      ? { code: 'SW-PU-RW-1000', name: '聚氨酯侧封岩棉板', panel_kind: 'sandwich', material: '彩钢+岩棉+PU封边', effective_width_mm: 1000, default_thickness: cl.sandwich.core_t || 75 }
      : { code: 'SS-ROOF-35', name: '屋面压型钢板 35-190-950', panel_kind: 'single', material: '彩钢板', effective_width_mm: 950, default_thickness: cl.single.thickness || 0.5 };
    const hdCladFile = cl.mode === 'sandwich' ? 'sw_pu_2side.webp' : 'dw35_914.webp';
    const cladImg = '/api/quote/render?file=' + hdCladFile;

    const secBtn = (id, title, sub) =>
      '<button type="button" class="v7-st-sec-hd' + (sec === id ? ' on' : '') + '" data-st-sec="' + id + '">' +
        '<span><b>' + title + '</b><small>' + sub + '</small></span>' +
        '<i>' + (sec === id ? '▾' : '▸') + '</i>' +
      '</button>';

    return '<div class="v7-st-left">' +
      '<div class="panel v7-st-card">' +
        '<label class="field"><span>项目概算名称</span><input class="input" id="stProjName" value="' + esc(inp.project_name) + '"></label>' +
      '</div>' +

      '<div class="panel v7-st-card">' +
        secBtn('bldg', '1. 建筑尺度与多栋概算工程量', res ? ('合计 ' + num(res.summary.build_area_sqm, 0) + ' ㎡ · 总用钢 ' + num(res.summary.total_steel_t, 2) + ' T') : '') +
        (sec === 'bldg' ? (
          '<div class="v7-st-sec-body">' +
            inp.buildings.map((b, i) => renderBuildingCard(b, i, inp.buildings.length)).join('') +
            '<div class="form-actions"><button type="button" class="btn btn-sm" id="btnStAddBldg">+ 添加一栋建筑</button></div>' +
          '</div>'
        ) : '') +
      '</div>' +

      '<div class="panel v7-st-card">' +
        secBtn('steel', '2. Part 1 钢结构吨价与 C5/C4/C3 防腐油漆', res ? ('油漆 主 ' + num(res.summary.paint_main_per_t) + ' / 次 ' + num(res.summary.paint_sec_per_t) + ' 元/t') : '') +
        (sec === 'steel' ? (
          '<div class="v7-st-sec-body">' +
            '<div class="v7-st-g3">' +
              '<label class="field"><span>主钢原材 (元/t)</span><input type="number" step="50" class="input" data-sf="main_raw" value="' + esc(sc.main_raw) + '"></label>' +
              '<label class="field"><span>主钢加工费</span><input type="number" step="50" class="input" data-sf="main_proc" value="' + esc(sc.main_proc) + '"></label>' +
              '<label class="field"><span>次钢加工费</span><input type="number" step="50" class="input" data-sf="sec_proc" value="' + esc(sc.sec_proc) + '"></label>' +
            '</div>' +
            '<div class="v7-st-g3">' +
              '<label class="field"><span>檩条原材 (元/t)</span><input type="number" step="50" class="input" data-sf="purlin_raw" value="' + esc(sc.purlin_raw) + '"></label>' +
              '<label class="field"><span>防腐涂装体系</span><select class="select" id="stPaintSel">' +
                st.paintPresets.map((p) => '<option value="' + esc(p.code) + '"' + (inp.paint_preset === p.code ? ' selected' : '') + '>' + esc(p.label) + '</option>').join('') +
              '</select></label>' +
              '<label class="field"><span>每柜装钢 (T/箱)</span><input type="number" step="1" class="input" data-sf="ton_per_box" value="' + esc(sc.ton_per_box) + '"></label>' +
            '</div>' +
            '<label class="chk" style="margin-top:4px"><input type="checkbox" id="stUsePaint"' + (inp.use_paint_calc ? ' checked' : '') + '> 按涂装公式自动联动油漆单价（主钢 20㎡/t · 损耗1.8；次钢 35㎡/t · 损耗2.2）</label>' +
          '</div>'
        ) : '') +
      '</div>' +

      '<div class="panel v7-st-card">' +
        secBtn('clad', '3. Part 2 围护板材与 Part 3 门窗天沟', cl.mode === 'sandwich' ? '聚氨酯侧封岩棉板 (1000mm)' : '单层彩涂压型板 (35-190-950)') +
        (sec === 'clad' ? (
          '<div class="v7-st-sec-body">' +
            '<div class="v7-st-clad-top">' +
              '<div class="v7-st-clad-prev">' + (cladImg ? '<img src="' + cladImg + '" alt="围护板型 3D">' : '') + '</div>' +
              '<div style="flex:1;min-width:180px">' +
                '<div class="v7-seg-mini" style="margin-bottom:8px">' +
                  '<button type="button" class="v7-seg-btn' + (cl.mode === 'single' ? ' on' : '') + '" data-cmode="single">压型单板</button>' +
                  '<button type="button" class="v7-seg-btn' + (cl.mode === 'sandwich' ? ' on' : '') + '" data-cmode="sandwich">PU 侧封岩棉板</button>' +
                '</div>' +
                (cl.mode === 'sandwich' ? (
                  '<div class="v7-st-g2">' +
                    '<label class="field"><span>芯材厚 (mm)</span><select class="select" data-sw="core_t">' + [50, 60, 75, 80, 100, 120, 150, 200].map((t) => '<option value="' + t + '"' + (+cl.sandwich.core_t === t ? ' selected' : '') + '>' + t + ' mm</option>').join('') + '</select></label>' +
                    '<label class="field"><span>岩棉价 (元/m³)</span><input type="number" step="5" class="input" data-sw="core_p" value="' + esc(cl.sandwich.core_p) + '"></label>' +
                  '</div>'
                ) : (
                  '<div class="v7-st-g2">' +
                    '<label class="field"><span>板厚 (mm)</span><input type="number" step="0.05" class="input" data-sn="thickness" value="' + esc(cl.single.thickness) + '"></label>' +
                    '<label class="field"><span>彩卷价 (元/kg)</span><input type="number" step="0.1" class="input" data-sn="steel_price_kg" value="' + esc(cl.single.steel_price_kg) + '"></label>' +
                  '</div>'
                )) +
              '</div>' +
            '</div>' +
            '<div class="v7-st-g3" style="margin-top:8px">' +
              '<label class="field"><span>天沟材质</span><select class="select" id="stGutterSel"><option value="color_steel"' + (op.gutter_type === 'color_steel' ? ' selected' : '') + '>0.6mm 彩钢天沟</option><option value="stainless"' + (op.gutter_type === 'stainless' ? ' selected' : '') + '>1.5mm 不锈钢天沟</option></select></label>' +
              '<label class="field"><span>板材包装 (箱)</span><input type="number" step="1" class="input" data-sn="panel_pack_boxes" value="' + esc(cl.single.panel_pack_boxes) + '"></label>' +
              '<label class="field"><span>门窗包装 (箱)</span><input type="number" step="1" class="input" id="stDoorBoxes" value="' + esc(op.door_pack_boxes) + '"></label>' +
            '</div>' +
            '<div class="v7-st-doors">' +
              (op.doors || []).map((dr, di) =>
                '<div class="v7-st-door-row" data-didx="' + di + '">' +
                  '<input class="input" data-df="name" value="' + esc(dr.name) + '" style="flex:1.3">' +
                  '<input type="number" step="0.5" class="input" data-df="w" value="' + esc(dr.w) + '" title="宽(m)" style="width:58px">' +
                  '<span>×</span>' +
                  '<input type="number" step="0.5" class="input" data-df="h" value="' + esc(dr.h) + '" title="高(m)" style="width:58px">' +
                  '<input type="number" step="1" class="input" data-df="qty" value="' + esc(dr.qty) + '" title="数量(樘)" style="width:56px">' +
                  '<button type="button" class="btn btn-sm btn-danger" data-ddel="' + di + '">×</button>' +
                '</div>'
              ).join('') +
              '<button type="button" class="btn btn-sm" id="btnStAddDoor" style="margin-top:6px">+ 增加推拉门条目</button>' +
            '</div>' +
          '</div>'
        ) : '') +
      '</div>' +

      '<div class="panel v7-st-card">' +
        secBtn('com', '4. 商务参数 · 系数 / 汇率 / 运费 / 退税', '系数 ' + com.markup + ' · 汇率 ' + com.fx_rate + ' · 内陆 ' + com.inland_per_box + '/箱') +
        (sec === 'com' ? (
          '<div class="v7-st-sec-body">' +
            '<div class="v7-st-g3">' +
              '<label class="field"><span>报价加价系数</span><input type="number" step="0.01" class="input" data-cf="markup" value="' + esc(com.markup) + '"></label>' +
              '<div class="field"><span class="qt-fx-head"><span>美元汇率</span><button type="button" class="qt-fx-btn" id="btnStLiveFx"' + (st.fxLoading ? ' disabled' : '') + '>' + (st.fxLoading ? '同步…' : '实时 ↻') + '</button></span><input type="number" step="0.0001" class="input" data-cf="fx_rate" value="' + esc(com.fx_rate) + '"></div>' +
              '<label class="field"><span>内陆港杂 (元/箱)</span><input type="number" step="100" class="input" data-cf="inland_per_box" value="' + esc(com.inland_per_box) + '"></label>' +
            '</div>' +
            '<div class="v7-st-g3">' +
              '<label class="field"><span>海运费 (USD/箱)</span><input type="number" step="100" class="input" data-cf="ocean_usd_per_box" value="' + esc(com.ocean_usd_per_box) + '"></label>' +
              '<label class="field"><span>安装指导 (CNY)</span><input type="number" step="500" class="input" data-cf="install_fee" value="' + esc(com.install_fee) + '"></label>' +
              '<label class="field"><span>设计费 (CNY)</span><input type="number" step="500" class="input" data-cf="design_fee" value="' + esc(com.design_fee) + '"></label>' +
            '</div>' +
          '</div>'
        ) : '') +
      '</div>' +
    '</div>';
  }

  function renderRightHtml() {
    const res = st.result;
    if (!res) return '<div class="td-empty">正在计算概算明细…</div>';
    const s = res.summary;
    const lowMargin = s.margin_with_rebate_pct < 10.0;

    const kpis =
      '<div class="v7-st-kpis">' +
        '<div class="stat"><div class="k">对外总报价 (USD)</div><div class="v">$' + num(s.quote_usd, 0) + '</div><div class="s">折合 ¥' + num(s.quote_cny, 0) + ' · 分摊系数 ' + s.dist_ratio + '</div></div>' +
        '<div class="stat"><div class="k">总用钢量 / 含钢量</div><div class="v">' + num(s.total_steel_t, 2) + '<small> T</small></div><div class="s">单方 ' + num(s.steel_kg_per_sqm, 2) + ' kg/㎡ · 面积 ' + num(s.build_area_sqm, 0) + ' ㎡</div></div>' +
        '<div class="stat ' + (lowMargin ? 'warn' : 'ok') + '"><div class="k">含退税财务毛利率</div><div class="v">' + num(s.margin_with_rebate_pct, 2) + '<small>%</small></div><div class="s">退税 ¥' + num(s.rebate_cny, 0) + ' (' + s.rebate_pct + '%) · 不含税净利率 ' + s.margin_no_rebate_pct + '%</div></div>' +
        '<div class="stat"><div class="k">预估总柜数 (40HQ)</div><div class="v">' + s.total_boxes + '<small> 箱</small></div><div class="s">钢构 ' + s.steel_boxes + ' + 板材 ' + s.panel_boxes + ' + 门窗 ' + s.door_boxes + ' · 运费 ¥' + num(s.freight_cny, 0) + '</div></div>' +
      '</div>';

    let tabBody = '';
    if (st.ledgerTab === 'cost') {
      const partLabel = { part1: 'Part 1 · 钢结构工程量与涂装', part2: 'Part 2 · 围护板材与配件', part3: 'Part 3 · 门窗、天沟与雨水管' };
      let htmlRows = '';
      ['part1', 'part2', 'part3'].forEach((pt) => {
        const grp = (res.rows || []).filter((r) => r.part === pt);
        const sub = res.part_subtotals[pt] || {};
        htmlRows += '<tr class="v7-st-grp"><td colspan="8">' + partLabel[pt] + '（含税成本小计 ¥' + num(sub.amt_inc, 2) + '）</td></tr>';
        htmlRows += grp.map((r) =>
          '<tr><td><b>' + esc(r.name) + '</b><div class="cell-sub">' + esc(r.spec) + '</div></td>' +
          '<td class="ctr">' + esc(r.unit) + '</td>' +
          '<td class="num">' + num(r.qty, 2) + '</td>' +
          '<td class="num">' + num(r.unit_inc, 2) + '</td>' +
          '<td class="num">' + num(r.amt_inc, 0) + '</td>' +
          '<td class="num">' + num(r.quote_unit_cny, 2) + '</td>' +
          '<td class="num">' + num(r.quote_unit_usd, 2) + '</td>' +
          '<td class="num"><b>$' + num(r.quote_amt_usd, 0) + '</b></td></tr>'
        ).join('');
      });
      tabBody = '<div class="table-wrap"><table class="table v7-st-tbl">' +
        '<thead><tr><th>项目名称与规格</th><th>单位</th><th class="num">数量</th><th class="num">含税单价(¥)</th><th class="num">含税合价(¥)</th><th class="num">P+单价(¥)</th><th class="num">P+单价($)</th><th class="num">P+合价($)</th></tr></thead>' +
        '<tbody>' + htmlRows + '</tbody>' +
      '</table></div>';
    } else if (st.ledgerTab === 'qty') {
      tabBody = '<div class="table-wrap"><table class="table v7-st-tbl">' +
        '<thead><tr><th>单体建筑</th><th class="num">尺寸(m)</th><th class="num">建筑面积(㎡)</th><th class="num">屋面(㎡)</th><th class="num">墙面(㎡)</th><th class="num">主钢(T)</th><th class="num">次钢(T)</th><th class="num">檩条(T)</th></tr></thead><tbody>' +
        (res.buildings || []).map((b) =>
          '<tr><td><b>' + esc(b.name) + '</b></td>' +
          '<td class="num">' + b.length + '×' + b.width + '×' + b.wall_h + '</td>' +
          '<td class="num">' + num(b.build_area, 0) + '</td>' +
          '<td class="num">' + num(b.roof_area, 0) + '</td>' +
          '<td class="num">' + num(b.wall_area, 0) + '</td>' +
          '<td class="num">' + num(b.main_t, 2) + '</td>' +
          '<td class="num">' + num(b.sec_t, 2) + '</td>' +
          '<td class="num">' + num(b.purlin_t, 2) + '</td></tr>'
        ).join('') +
        '</tbody></table></div>';
    } else {
      const pm = res.paint.main;
      const ps = res.paint.sec;
      tabBody = '<div class="table-wrap"><table class="table v7-st-tbl">' +
        '<thead><tr><th>构件</th><th>涂装产品</th><th class="num">干膜(μm)</th><th class="num">固含(%)</th><th class="num">P.S.R(㎡/L)</th><th class="num">单价(元/L)</th><th class="num">用量(L/吨)</th><th class="num">涂装费(元/吨)</th></tr></thead><tbody>' +
        pm.coats.map((c) => '<tr><td>主钢 (20㎡/t)</td><td>' + esc(c.name) + '</td><td class="num">' + c.dft_um + '</td><td class="num">' + c.solid_pct + '</td><td class="num">' + c.psr + '</td><td class="num">' + c.price_l + '</td><td class="num">' + c.liters + '</td><td class="num">' + num(c.total_cny, 2) + '</td></tr>').join('') +
        '<tr class="v7-st-grp"><td colspan="6">主钢小计（含 20% 稀释剂 ' + pm.thinner_liters + ' L · ¥' + pm.thinner_cost + '）</td><td class="num">' + pm.total_liters + ' L</td><td class="num"><b>¥' + num(pm.total_per_ton, 2) + '/T</b></td></tr>' +
        ps.coats.map((c) => '<tr><td>次钢 (35㎡/t)</td><td>' + esc(c.name) + '</td><td class="num">' + c.dft_um + '</td><td class="num">' + c.solid_pct + '</td><td class="num">' + c.psr + '</td><td class="num">' + c.price_l + '</td><td class="num">' + c.liters + '</td><td class="num">' + num(c.total_cny, 2) + '</td></tr>').join('') +
        '<tr class="v7-st-grp"><td colspan="6">次钢小计（含 20% 稀释剂 ' + ps.thinner_liters + ' L · ¥' + ps.thinner_cost + '）</td><td class="num">' + ps.total_liters + ' L</td><td class="num"><b>¥' + num(ps.total_per_ton, 2) + '/T</b></td></tr>' +
        '</tbody></table></div>';
    }

    return kpis +
      '<div class="panel v7-st-ledger">' +
        '<div class="v7-st-subtabs">' +
          '<div class="v7-seg-mini">' +
            [['cost', '成本与 P+USD 分摊'], ['qty', '建筑工程量'], ['paint', '防腐油漆精算']].map(([k, lb]) =>
              '<button type="button" class="v7-seg-btn' + (st.ledgerTab === k ? ' on' : '') + '" data-st-ltab="' + k + '">' + lb + '</button>'
            ).join('') +
          '</div>' +
          '<div class="head-actions">' +
            '<button type="button" class="btn btn-sm" id="btnStExportXlsx">导出 3 表成本 Excel</button>' +
            '<button type="button" class="btn btn-sm btn-primary" id="btnStToQuote">一键导入正式报价单 →</button>' +
          '</div>' +
        '</div>' +
        tabBody +
        '<div class="v7-st-foot-meta">' +
          '<span>直接材料总计：<b>¥' + num(s.direct_inc_cny, 0) + '</b>（不含税 ¥' + num(s.direct_ex_cny, 0) + '）</span>' +
          '<span>不退税增值税及附加：<b>¥' + num(s.vat_cny + s.vat_surcharge_cny, 0) + '</b></span>' +
          '<span>项目总成本：<b>¥' + num(s.total_cost_inc_cny, 0) + '</b></span>' +
          '<span>直接净利：<b>¥' + num(s.profit_no_rebate_cny, 0) + '</b> · 含退税总毛利：<b>¥' + num(s.profit_with_rebate_cny, 0) + '</b></span>' +
        '</div>' +
      '</div>';
  }

  function renderInner() {
    const curPreset = (st.input && st.input.preset) || 'std_factory';
    return '<div class="panel v7-st-bar">' +
      '<div class="chips" style="margin-bottom:0">' +
        st.presets.map((p) =>
          '<button type="button" class="chip' + (curPreset === p.code ? ' on' : '') + '" data-st-preset="' + esc(p.code) + '" title="' + esc(p.desc) + '">' + esc(p.label) + ' · ' + esc(p.tag) + '</button>'
        ).join('') +
      '</div>' +
      '<div class="head-actions">' +
        '<button type="button" class="btn btn-sm" id="btnStResetSample">恢复 12600㎡ 参考样例</button>' +
      '</div>' +
    '</div>' +
    '<div class="v7-st-shell">' +
      renderLeftHtml() +
      '<div class="v7-st-right" id="v7SteelRight">' + renderRightHtml() + '</div>' +
    '</div>';
  }

  function wireEvents(host) {
    host.onclick = async (e) => {
      const preBtn = e.target.closest('[data-st-preset]');
      if (preBtn) {
        const p = st.presets.find((x) => x.code === preBtn.dataset.stPreset);
        if (p && st.input) {
          st.input.preset = p.code;
          st.input.buildings.forEach((b) => {
            b.kg_main = p.kg_main;
            b.kg_sec = p.kg_sec;
            b.kg_purlin = p.kg_purlin;
            b.kg_mezz = p.kg_mezz;
          });
          await runCalc(true);
        }
        return;
      }
      if (e.target.id === 'btnStResetSample') {
        const d = await api('/api/quote/steel/defaults');
        if (d && d.ok) {
          st.input = JSON.parse(JSON.stringify(d.default_input));
          st.result = d.sample;
          refreshHost();
          if (typeof toast === 'function') toast('已载入 12,600㎡ 坦桑尼亚钢结构成本分析样例');
        }
        return;
      }
      const secBtn = e.target.closest('[data-st-sec]');
      if (secBtn) {
        st.activeSection = st.activeSection === secBtn.dataset.stSec ? '' : secBtn.dataset.stSec;
        refreshHost();
        return;
      }
      const ltab = e.target.closest('[data-st-ltab]');
      if (ltab) {
        st.ledgerTab = ltab.dataset.stLtab;
        const right = document.getElementById('v7SteelRight');
        if (right) right.innerHTML = renderRightHtml();
        return;
      }
      const cmode = e.target.closest('[data-cmode]');
      if (cmode && st.input) {
        st.input.cladding.mode = cmode.dataset.cmode;
        await runCalc(true);
        return;
      }
      if (e.target.id === 'btnStLiveFx' && st.input) {
        st.fxLoading = true;
        refreshHost();
        try {
          const fx = await api('/api/quote/fx?refresh=1');
          if (fx && fx.ok && fx.rates_to_cny && +fx.rates_to_cny.USD > 0) {
            st.fxLive = fx;
            st.input.commercial.fx_rate = Math.round(+fx.rates_to_cny.USD * 10000) / 10000;
            st.fxLoading = false;
            await runCalc(true);
            if (typeof toast === 'function') {
              toast((fx.live ? '已同步实时美元汇率：' : '离线使用参考汇率：') + st.input.commercial.fx_rate + ' CNY/USD', !fx.live);
            }
            return;
          }
        } catch (err) {
          if (typeof toast === 'function') toast('实时汇率获取失败：' + (err.message || err), true);
        }
        st.fxLoading = false;
        refreshHost();
        return;
      }
      if (e.target.id === 'btnStAddBldg' && st.input) {
        const curPre = st.presets.find((x) => x.code === st.input.preset) || st.presets[0] || { kg_main: 30, kg_sec: 4, kg_purlin: 8, kg_mezz: 0 };
        st.input.buildings.push({
          name: '副厂房 #' + (st.input.buildings.length + 1),
          length: 80, width: 40, wall_h: 8, roof_slope: 0.08, parapet_h: 1.5, mezz_area: 0, skylight_ratio: 0.08, deck_area: 0, canopy_area: 0,
          kg_main: curPre.kg_main, kg_sec: curPre.kg_sec, kg_mezz: curPre.kg_mezz, kg_purlin: curPre.kg_purlin,
        });
        await runCalc(true);
        return;
      }
      const bdel = e.target.closest('[data-bdel]');
      if (bdel && st.input && st.input.buildings.length > 1) {
        st.input.buildings.splice(+bdel.dataset.bdel, 1);
        await runCalc(true);
        return;
      }
      if (e.target.id === 'btnStAddDoor' && st.input) {
        st.input.openings.doors.push({ name: '新增推拉门', w: 4.5, h: 5.0, unit_sqm: 320, qty: 2 });
        await runCalc(true);
        return;
      }
      const ddel = e.target.closest('[data-ddel]');
      if (ddel && st.input) {
        st.input.openings.doors.splice(+ddel.dataset.ddel, 1);
        await runCalc(true);
        return;
      }
      if (e.target.id === 'btnStExportXlsx') {
        try {
          const r = await fetch('/api/quote/steel/export.xlsx', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(st.input || {}),
          });
          if (!r.ok) throw new Error('HTTP ' + r.status);
          const blob = await r.blob();
          const url = URL.createObjectURL(blob);
          const a = document.createElement('a');
          a.href = url;
          a.download = '钢结构概算成本分析表.xlsx';
          document.body.appendChild(a);
          a.click();
          a.remove();
          URL.revokeObjectURL(url);
          if (typeof toast === 'function') toast('已导出三表联动成本分析表 (.xlsx)');
        } catch (err) {
          if (typeof toast === 'function') toast('导出失败：' + (err.message || err), true);
        }
        return;
      }
      if (e.target.id === 'btnStToQuote') {
        if (typeof st.onImport === 'function' && st.result) {
          st.onImport(st.result, st.input);
        }
      }
    };

    host.oninput = (e) => {
      const t = e.target;
      if (!st.input) return;
      if (t.id === 'stProjName') { st.input.project_name = t.value; scheduleCalc(); return; }
      if (t.dataset.bf) {
        const bEl = t.closest('[data-bidx]');
        if (bEl) {
          const b = st.input.buildings[+bEl.dataset.bidx];
          if (b) b[t.dataset.bf] = t.dataset.bf === 'name' ? t.value : (+t.value || 0);
          scheduleCalc();
        }
        return;
      }
      if (t.dataset.sf) { st.input.steel[t.dataset.sf] = +t.value || 0; scheduleCalc(); return; }
      if (t.dataset.sw) { st.input.cladding.sandwich[t.dataset.sw] = +t.value || 0; scheduleCalc(); return; }
      if (t.dataset.sn) { st.input.cladding.single[t.dataset.sn] = +t.value || 0; scheduleCalc(); return; }
      if (t.dataset.cf) { st.input.commercial[t.dataset.cf] = +t.value || 0; scheduleCalc(); return; }
      if (t.id === 'stDoorBoxes') { st.input.openings.door_pack_boxes = +t.value || 0; scheduleCalc(); return; }
      if (t.dataset.df) {
        const dEl = t.closest('[data-didx]');
        if (dEl) {
          const dr = st.input.openings.doors[+dEl.dataset.didx];
          if (dr) dr[t.dataset.df] = t.dataset.df === 'name' ? t.value : (+t.value || 0);
          scheduleCalc();
        }
      }
    };

    host.onchange = (e) => {
      const t = e.target;
      if (!st.input) return;
      if (t.id === 'stPaintSel') { st.input.paint_preset = t.value; runCalc(true); return; }
      if (t.id === 'stUsePaint') { st.input.use_paint_calc = !!t.checked; runCalc(true); return; }
      if (t.id === 'stGutterSel') { st.input.openings.gutter_type = t.value; runCalc(true); return; }
      if (t.dataset.sw === 'core_t') { st.input.cladding.sandwich.core_t = +t.value || 75; runCalc(true); }
    };
  }

  window.TDSteelEst = {
    ensureLoaded,
    render: (onImport) => {
      st.onImport = onImport || st.onImport;
      if (!st.loaded) {
        return '<div class="td-empty" id="v7SteelLoading">正在初始化多维钢结构概算引擎…</div>';
      }
      return '<div id="v7SteelWrap">' + renderInner() + '</div>';
    },
    mount: async (hostEl, onImport) => {
      st.onImport = onImport || st.onImport;
      await ensureLoaded();
      const box = document.getElementById('v7SteelWrap') || document.getElementById('v7SteelLoading');
      if (box && box.parentNode) {
        const wrap = document.createElement('div');
        wrap.id = 'v7SteelWrap';
        wrap.innerHTML = renderInner();
        box.replaceWith(wrap);
        wireEvents(wrap);
      } else if (hostEl) {
        const w = hostEl.querySelector('#v7SteelWrap');
        if (w) wireEvents(w);
      }
    },
  };
})();
