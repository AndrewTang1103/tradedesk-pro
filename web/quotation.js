/* 外贸工作台 v7.0：自动报价模块 + 报价公式配置 + 版型库管理 + 原料价目与安装指导费 */
(function () {
  'use strict';

  const GROUPS = [
    { id: 'pu_edge', label: '聚氨酯侧封板', formula: 'pu_edge_rockwool_1000', desc: '1000mm 岩棉/玻璃丝棉 B3 侧封' },
    { id: 'single', label: '单板压型板', formula: 'single_sheet_std', desc: '39 款屋面/墙面/持力/楼承单板' },
    { id: 'pure_core', label: '纯芯材板', formula: 'pure_core_panel', desc: '全断面纯岩棉/玻璃丝棉' },
    { id: 'pir', label: 'PIR 夹芯板', formula: 'pir_1000', desc: 'PIR 硬泡冷库保温复合板' },
    { id: 'nonstd', label: '非标多产线', formula: 'pu_edge_nonstd', desc: '500-1000mm · 天津1/2线/南通' },
    { id: 'sy_pu_pir', label: '沈阳 PU/PIR', formula: 'sy_pu_panel', desc: '隐钉/明钉冷库板（含税+1.03）' },
    { id: 'earl', label: '伯爵幕墙板', formula: 'earl_straight', desc: '直板企口 + L/U转角 + 菱形系统' },
    { id: 'truss', label: '钢筋桁架板', formula: 'rebar_truss_std', desc: '576V/576M/590V/590M/600V/TDD' },
  ];

  const DEFAULT_PALLET_PER_40HQ_CNY = 4500;
  function loadDefaultPalletPerBox() {
    try {
      const p = JSON.parse(localStorage.getItem('td_qt_tpl_prefs') || '{}') || {};
      if (p.packFeeCny !== undefined && p.packFeeCny !== null && p.packFeeCny !== '' && !isNaN(+p.packFeeCny)) {
        return Math.max(0, +p.packFeeCny);
      }
    } catch (e) {}
    return DEFAULT_PALLET_PER_40HQ_CNY;
  }
  function saveDefaultPalletPerBox(val) {
    try {
      const p = JSON.parse(localStorage.getItem('td_qt_tpl_prefs') || '{}') || {};
      p.packFeeCny = Math.max(0, +val || 0);
      localStorage.setItem('td_qt_tpl_prefs', JSON.stringify(p));
    } catch (e) {}
  }

  const st = {
    sub: 'builder',
    group: 'pu_edge',
    subKind: 'rockwool',
    overview: null,
    profiles: [],
    formulas: [],
    materials: [],
    coilList: [],
    coreList: [],
    mills: [],
    matKind: 'coil',
    matMill: '',
    matQ: '',
    coatingCode: 'PE_STD',
    substrateCode: 'AZ100',
    coatingPresets: [],
    substratePresets: [],
    substrateOptions: ['AZ100', 'AZ150', 'AZ180', 'AZ60', 'Z180', 'Z275', '3003H44 铝镁锰'],
    profCat: '',
    profQ: '',
    profView: 'cards',
    profFloat3d: true,
    quotes: [],
    selProfileCode: '',
    selFormulaCode: '',
    selCoilIdx: '',
    selCoreIdx: '',
    varOverrides: {},
    calcParams: { qty_sqm: 1000, length_m: 6.0, finish_surcharge: 0 },
    lastMatrix: null,
    lastCalc: null,
    calcTraceOpen: false,
    includeCadInQuote: true,
    editFormulaCode: '',
    sandboxOut: null,
    truss: {
      systems: [],
      system: '576V',
      series: 'TD1',
      model: 'TD1-70',
      models: [],
      defaults: {},
      autoSurcharge: false,
      overrides: {},
      loadedSys: '',
    },
    manual: {
      loaded: false,
      available: false,
      total_pages: 100,
      revisions_2025: [],
      units: [],
      page: 1,
      rot: 0,
      zoom: false,
      q: '',
    },
    quote: {
      id: 0,
      quote_no: '',
      title: '',
      customer_id: '',
      customer_name: '',
      inquiry_id: 0,
      incoterm: 'FOB',
      port: 'Tianjin / Xingang',
      currency: 'USD',
      fx_rate: 7.1,
      target_margin: 0.14,
      valid_days: 15,
      freight_per_box: 0,
      freight_containers: 0,
      freight_containers_manual: false,
      freight_container_type: '40HQ',
      freight_total: 0,
      pallet_per_box: loadDefaultPalletPerBox(),
      pallet_fee_total: 0,
      install_fee_usd: 0,
      install_meta: {},
      tax_rebate: {
        enabled: true,
        enterprise_type: 'trade',
        vat_rate: 0.13,
        surcharge_rate: 0.12,
        rate_mode: 'auto',
        pass_to_price: false,
      },
      remark: '',
      items: [],
    },
    fxLive: null,
    fxLoading: false,
    fxUserEdited: false,
  };

  const num = (v, d = 2) => (+v || 0).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });

  function profileSvg(kind, cat) {
    if (kind === 'truss') {
      return '<svg viewBox="0 0 180 42" width="160" height="36" aria-hidden="true">' +
        '<line x1="10" y1="34" x2="170" y2="34" stroke="currentColor" stroke-width="2.5"/>' +
        '<line x1="22" y1="10" x2="158" y2="10" stroke="currentColor" stroke-width="2"/>' +
        '<polyline points="18,34 36,10 54,34 72,10 90,34 108,10 126,34 144,10 162,34" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/></svg>';
    }
    if (kind === 'sandwich') {
      return '<svg viewBox="0 0 180 42" width="160" height="36" aria-hidden="true">' +
        '<rect x="10" y="6" width="160" height="5" rx="1" fill="currentColor"/>' +
        '<rect x="10" y="11" width="160" height="20" fill="currentColor" opacity="0.2"/>' +
        '<rect x="10" y="11" width="14" height="20" fill="currentColor" opacity="0.55"/>' +
        '<rect x="156" y="11" width="14" height="20" fill="currentColor" opacity="0.55"/>' +
        '<rect x="10" y="31" width="160" height="5" rx="1" fill="currentColor"/></svg>';
    }
    if ((cat || '').includes('屋面') || (cat || '').includes('立边')) {
      return '<svg viewBox="0 0 180 42" width="160" height="36" aria-hidden="true">' +
        '<path d="M10 32 L10 10 L18 10 L18 32 L70 32 L70 10 L78 10 L78 32 L130 32 L130 10 L138 10 L138 32 L170 32" fill="none" stroke="currentColor" stroke-width="3" stroke-linejoin="round"/></svg>';
    }
    return '<svg viewBox="0 0 180 42" width="160" height="36" aria-hidden="true">' +
      '<path d="M10 30 L28 30 L36 12 L58 12 L66 30 L96 30 L104 12 L126 12 L134 30 L170 30" fill="none" stroke="currentColor" stroke-width="3" stroke-linejoin="round"/></svg>';
  }

  async function ensureData(force) {
    if (!force && st.overview) return;
    const [ov, pr, fm, ql, co, cr] = await Promise.all([
      api('/api/quote/overview'),
      api('/api/quote/profiles'),
      api('/api/quote/formulas'),
      api('/api/quote/list'),
      api('/api/quote/materials?kind=coil'),
      api('/api/quote/materials?kind=core'),
    ]);
    st.overview = ov;
    if (ov && ov.coating_presets) st.coatingPresets = ov.coating_presets;
    if (ov && ov.substrate_presets) st.substratePresets = ov.substrate_presets;
    if (ov && ov.substrate_options) st.substrateOptions = ov.substrate_options;
    if (ov && ov.fx_cache && ov.fx_cache.rates_to_cny) {
      st.fxLive = ov.fx_cache;
      if (!st.fxUserEdited && !st.quote.id && st.quote.currency !== 'CNY' && ov.fx_cache.rates_to_cny[st.quote.currency]) {
        st.quote.fx_rate = liveRateFor(st.quote.currency);
      }
    }
    st.profiles = pr.items || [];
    st.formulas = fm.items || [];
    st.quotes = ql.items || [];
    st.coilList = (co && co.items) || [];
    st.coreList = (cr && cr.items) || [];
    if (!st.quote.quote_no && ov.next_quote_no) st.quote.quote_no = ov.next_quote_no;
    if (!st.selProfileCode && st.profiles.length) {
      selectProfile(st.profiles[0].code);
    }
    if (!st.editFormulaCode && st.formulas.length) {
      st.editFormulaCode = st.formulas[0].code;
    }
    syncLiveFx(false, true).catch(() => {});
  }

  async function ensureTrussCatalog(sysCode) {
    const code = (sysCode || st.truss.system || '576V').toUpperCase();
    if (st.truss.loadedSys === code && st.truss.models.length) return;
    const d = await api('/api/quote/truss/catalog?system=' + encodeURIComponent(code));
    if (d && d.ok) {
      st.truss.systems = d.systems || [];
      st.truss.system = d.active_system || code;
      st.truss.models = d.models || [];
      st.truss.defaults = d.defaults || {};
      st.truss.loadedSys = st.truss.system;
      st.truss.overrides = {};
      if (!st.truss.models.some((m) => m.code === st.truss.model)) {
        const first = st.truss.models[0];
        if (first) { st.truss.model = first.code; st.truss.series = first.series; }
      }
    }
  }

  function mapProfileToGroup(p) {
    if (!p) return 'single';
    if (p.panel_kind === 'truss') return 'truss';
    if (p.formula_code === 'earl_straight' || p.formula_code === 'earl_diamond') return 'earl';
    if (p.formula_code === 'sy_pu_panel' || p.formula_code === 'sy_pir_panel') return 'sy_pu_pir';
    if (p.formula_code === 'pu_edge_nonstd') return 'nonstd';
    if (p.formula_code === 'pir_1000') return 'pir';
    if (p.formula_code === 'pure_core_panel') return 'pure_core';
    if (p.panel_kind === 'sandwich') return 'pu_edge';
    return 'single';
  }

  function selectProfile(code) {
    st.selProfileCode = code;
    const p = st.profiles.find((x) => x.code === code);
    if (!p) return;
    st.selFormulaCode = p.formula_code || 'single_sheet_std';
    st.group = mapProfileToGroup(p);
    if (p.formula_code === 'pu_edge_glasswool_1000') st.subKind = 'glasswool';
    else if (p.formula_code === 'sy_pir_panel') st.subKind = 'pir';
    else if (p.formula_code === 'earl_diamond') st.subKind = 'diamond';
    else if (st.group === 'earl') st.subKind = 'straight';
    else if (st.group === 'sy_pu_pir') st.subKind = 'pu';
    else st.subKind = 'rockwool';

    st.varOverrides = {};
    st.selCoilIdx = '';
    st.selCoreIdx = '';
    if (p.panel_kind === 'single') {
      st.varOverrides.thickness = p.default_thickness;
      st.varOverrides.uncoiled_width = p.uncoiled_width_mm / 1000;
      st.varOverrides.effective_width = p.effective_width_mm / 1000;
      st.varOverrides.density = p.density;
      st.varOverrides.steel_price = p.default_steel_price;
      st.varOverrides.process_fee = p.default_process_fee;
    } else if (p.panel_kind === 'sandwich') {
      st.varOverrides.core_t = p.default_thickness;
      st.varOverrides.core_density = p.density;
    } else if (p.panel_kind === 'truss') {
      const sysCode = (p.custom && p.custom.truss_system) || code.replace(/^TD-/, '') || '576V';
      st.truss.system = sysCode;
      ensureTrussCatalog(sysCode).then(() => render());
    }
    st.lastCalc = null;
  }

  function setGroup(grp) {
    st.group = grp;
    st.profCat = '';
    st.varOverrides = {};
    st.selCoilIdx = '';
    st.selCoreIdx = '';
    if (grp === 'pu_edge') { st.subKind = 'rockwool'; st.selFormulaCode = 'pu_edge_rockwool_1000'; st.selProfileCode = 'SW-PU-RW-1000'; }
    else if (grp === 'single') {
      const sp = st.profiles.find((x) => x.panel_kind === 'single');
      if (sp) selectProfile(sp.code);
      st.group = 'single';
    } else if (grp === 'pure_core') { st.subKind = 'rockwool'; st.selFormulaCode = 'pure_core_panel'; st.selProfileCode = 'SW-PURE-RW-1000'; }
    else if (grp === 'pir') { st.subKind = 'pir'; st.selFormulaCode = 'pir_1000'; st.selProfileCode = 'SW-PIR-1000'; }
    else if (grp === 'nonstd') { st.subKind = 'nonstd'; st.selFormulaCode = 'pu_edge_nonstd'; st.selProfileCode = 'SW-PU-NONSTD'; }
    else if (grp === 'sy_pu_pir') { st.subKind = 'pu'; st.selFormulaCode = 'sy_pu_panel'; st.selProfileCode = 'SW-SY-PU'; }
    else if (grp === 'earl') { st.subKind = 'straight'; st.selFormulaCode = 'earl_straight'; st.selProfileCode = 'MU-EARL-STR'; }
    else if (grp === 'truss') {
      st.subKind = 'truss';
      const tp = st.profiles.find((x) => x.panel_kind === 'truss');
      if (tp) st.selProfileCode = tp.code;
      ensureTrussCatalog(st.truss.system);
    }
    st.lastCalc = null;
  }

  function currentProfile() {
    return st.profiles.find((x) => x.code === st.selProfileCode) || st.profiles[0] || null;
  }

  function currentFormula() {
    if (st.group === 'pu_edge') {
      const fc = st.subKind === 'glasswool' ? 'pu_edge_glasswool_1000' : 'pu_edge_rockwool_1000';
      return st.formulas.find((x) => x.code === fc) || st.formulas[0];
    }
    if (st.group === 'sy_pu_pir') {
      const fc = st.subKind === 'pir' ? 'sy_pir_panel' : 'sy_pu_panel';
      return st.formulas.find((x) => x.code === fc) || st.formulas[0];
    }
    if (st.group === 'earl') {
      const fc = st.subKind === 'diamond' ? 'earl_diamond' : 'earl_straight';
      return st.formulas.find((x) => x.code === fc) || st.formulas[0];
    }
    const gObj = GROUPS.find((g) => g.id === st.group);
    return st.formulas.find((x) => x.code === (gObj ? gObj.formula : st.selFormulaCode)) || st.formulas[0] || null;
  }

  let _matrixTimer = null;
  function scheduleMatrixCalc() {
    clearTimeout(_matrixTimer);
    _matrixTimer = setTimeout(() => runMatrix(true, true), 160);
  }

  async function runMatrix(silent, matrixOnly) {
    const p = currentProfile();
    if (st.group === 'truss') await ensureTrussCatalog(st.truss.system);
    const body = Object.assign({
      group: st.group,
      sub_kind: st.subKind,
      profile_code: p ? p.code : '',
      qty_sqm: +st.calcParams.qty_sqm || 1000,
      length_m: +st.calcParams.length_m || 6.0,
      fx_rate: +st.quote.fx_rate || 7.1,
      target_margin: +st.quote.target_margin || 0.14,
      coating_code: st.coatingCode,
      substrate_code: st.substrateCode,
      params: Object.assign({}, st.varOverrides),
    }, st.group === 'truss' ? Object.assign({
      system: st.truss.system,
      model: st.truss.model,
      auto_surcharge: !!st.truss.autoSurcharge,
    }, st.truss.overrides) : {});
    try {
      const r = await api('/api/quote/matrix', body);
      if (!r || !r.ok) { if (!silent) toast((r && r.message) || '算价失败', true); return; }
      st.lastMatrix = r;
      const firstCell = (r.cells || []).find((c) => c.is_active) || (r.cells || [])[0] || null;
      if (firstCell) {
        st.lastCalc = { ...firstCell, qty_sqm: r.qty_sqm, small_order_fee_cny: r.small_order_fee_cny, warnings: r.warnings || [] };
      }
      const mBox = $('qtMatrixBox');
      if (matrixOnly && mBox) {
        mBox.innerHTML = renderMatrixArea();
        if (window.TDPanel3D) window.TDPanel3D.hydrateThumbs(mBox, st.profiles);
      } else {
        render();
      }
    } catch (e) {
      if (!silent) {
        const msg = String((e && e.message) || e);
        if (/failed to fetch|networkerror/i.test(msg)) {
          toast('连接本地报价服务失败，请按 Ctrl+F5 刷新或确认工作台服务正在运行', true);
        } else {
          showError(e);
        }
      }
    }
  }

  function addMatrixCell(cellKey) {
    const m = st.lastMatrix;
    if (!m || !m.cells) return;
    const cell = m.cells.find((x) => x.key === cellKey) || m.cells[0];
    if (!cell) return;
    const pr = cell.params || {};
    const thk = pr.core_t || pr.thickness || pr.height_mm || 0.5;
    const wMm = pr.panel_width || (pr.effective_width ? pr.effective_width * 1000 : pr.effective_width) || 1000;
    const lenM = +st.calcParams.length_m || 6.0;
    const qty = +m.qty_sqm || +st.calcParams.qty_sqm || 1000;
    const fx = Math.max(0.01, +st.quote.fx_rate || 7.1);
    const unitPriceFx = +cell.unit_price_fx || 0;
    const unitSaleCny = unitPriceFx * fx;
    const unitCostCny = +cell.unit_cost_cny || 0;
    const actualMargin = unitSaleCny > 0 ? (unitSaleCny - unitCostCny) / unitSaleCny : 0;
    const profObj = st.profiles.find((x) => x.code === cell.profile_code) || currentProfile();
    const coatSpec = cell.coating_spec || ((st.substrateCode || 'AZ100') + ' · PE');
    const rRateDft = defaultItemRebateRate(cell.formula_code, cell.panel_kind);
    st.quote.items.push({
      profile_code: cell.profile_code,
      profile_name: cell.profile_name,
      formula_code: cell.formula_code,
      panel_kind: cell.panel_kind,
      rebate_rate: rRateDft,
      pack_rule_code: profObj ? profObj.pack_rule_code : 'sandwich_wall',
      pack_cap_sqm: profObj ? profObj.pack_cap_sqm : 0,
      coating_code: cell.coating_code || st.coatingCode,
      coating_label: cell.coating_label || '',
      substrate_code: cell.substrate_code || st.substrateCode,
      coating_spec: coatSpec,
      coating_surcharge_ton: +(cell.coating_surcharge_ton || 0),
      spec_summary: cell.label + ' · 厚 ' + thk + 'mm · 有效宽 ' + wMm + 'mm · 长 ' + lenM + 'm · ' + coatSpec,
      thickness_mm: +thk || 50,
      core_thickness_mm: +(pr.core_t || 0),
      width_mm: +wMm || 1000,
      length_m: lenM,
      qty_sqm: qty,
      unit_cost_cny: unitCostCny,
      unit_price_fx: unitPriceFx,
      actual_margin: actualMargin,
      weight_kg_m2: cell.weight_kg_m2,
      total_weight_kg: Math.round(cell.weight_kg_m2 * qty * 100) / 100,
      subtotal_fx: Math.round(unitPriceFx * qty * 100) / 100,
      subtotal_cny: Math.round(unitSaleCny * qty * 100) / 100,
      params: Object.assign({}, pr, {
        coating_code: cell.coating_code || st.coatingCode,
        substrate_code: cell.substrate_code || st.substrateCode,
        coating_spec: coatSpec,
        coating_surcharge_ton: +(cell.coating_surcharge_ton || 0),
        rebate_rate: rRateDft,
      }),
      trace: cell.trace || [],
    });
    toast('已加入报价明细：' + cell.profile_name);
    render();
  }

  function positionQtGlider(animate) {
    const bar = $('qtGroupBar');
    if (!bar) return;
    const glider = bar.querySelector('.v7-pill-glider');
    const active = bar.querySelector('.v7-pill-btn.on');
    if (!glider || !active) return;
    if (!animate) glider.style.transition = 'none';
    glider.style.width = active.offsetWidth + 'px';
    glider.style.transform = 'translateX(' + active.offsetLeft + 'px)';
    if (!animate) {
      glider.offsetHeight;
      glider.style.transition = '';
    }
  }

  function defaultItemRebateRate(formulaCode, panelKind) {
    const fc = String(formulaCode || '').toLowerCase();
    const pk = String(panelKind || '').toLowerCase();
    if (fc === 'manual_fee') return 0;
    if (fc === 'single_sheet_std' || pk === 'single') return 0;
    return 0.13;
  }

  function ensureTaxCfg(q) {
    if (!q.tax_rebate || typeof q.tax_rebate !== 'object') {
      q.tax_rebate = {
        enabled: true,
        enterprise_type: 'trade',
        vat_rate: 0.13,
        surcharge_rate: 0.12,
        rate_mode: 'auto',
        pass_to_price: false,
      };
    }
    if (q.tax_rebate.enabled === undefined) q.tax_rebate.enabled = true;
    if (!q.tax_rebate.enterprise_type) q.tax_rebate.enterprise_type = 'trade';
    if (!q.tax_rebate.vat_rate) q.tax_rebate.vat_rate = 0.13;
    if (q.tax_rebate.surcharge_rate === undefined) q.tax_rebate.surcharge_rate = 0.12;
    if (!q.tax_rebate.rate_mode) q.tax_rebate.rate_mode = 'auto';
    q.tax_rebate.pass_to_price = !!q.tax_rebate.pass_to_price;
    return q.tax_rebate;
  }

  function resolveItemRebateRate(it, q) {
    const tc = ensureTaxCfg(q || st.quote);
    const cur = String((q || st.quote).currency || 'USD').toUpperCase();
    if (cur === 'CNY' || !tc.enabled || (it && it.formula_code === 'manual_fee')) return 0;
    if (tc.rate_mode !== 'auto') {
      const v = parseFloat(tc.rate_mode);
      return isNaN(v) ? defaultItemRebateRate(it.formula_code, it.panel_kind) : Math.max(0, Math.min(0.25, v / 100));
    }
    if (it && it.rebate_rate !== undefined && it.rebate_rate !== null && it.rebate_rate !== '') {
      return Math.max(0, Math.min(0.25, +it.rebate_rate || 0));
    }
    if (it && it.params && it.params.rebate_rate !== undefined && it.params.rebate_rate !== '') {
      return Math.max(0, Math.min(0.25, +it.params.rebate_rate || 0));
    }
    return defaultItemRebateRate(it && it.formula_code, it && it.panel_kind);
  }

  function calcQuoteTaxRebate(q) {
    const target = q || st.quote;
    const tc = ensureTaxCfg(target);
    const cur = String(target.currency || 'USD').toUpperCase();
    const isExport = cur !== 'CNY';
    const enabled = isExport && !!tc.enabled;
    const ent = tc.enterprise_type === 'factory' ? 'factory' : 'trade';
    const vat = Math.max(0.01, Math.min(0.25, +tc.vat_rate || 0.13));
    const surRate = Math.max(0, Math.min(0.3, tc.surcharge_rate !== undefined ? +tc.surcharge_rate : 0.12));
    const fx = Math.max(0.01, +target.fx_rate || 7.1);

    let costInc = 0, saleCny = 0, rebateTotal = 0, vatTotal = 0, surTotal = 0, taxDiff = 0;
    const lines = (target.items || []).map((it) => {
      const qty = +it.qty_sqm || 0;
      const lc = Math.round(qty * (+it.unit_cost_cny || 0) * 100) / 100;
      const ls = Math.round(qty * (+it.unit_price_fx || 0) * fx * 100) / 100;
      costInc += lc;
      saleCny += ls;
      const rRate = resolveItemRebateRate(it, target);
      let lr = 0, lv = 0, lsur = 0, ld = 0;
      if (enabled && it.formula_code !== 'manual_fee') {
        if (rRate > 0) {
          if (ent === 'factory') {
            lr = Math.round(ls * rRate * 100) / 100;
            ld = Math.round(ls * Math.max(0, vat - rRate) * 100) / 100;
          } else {
            const costEx = lc / (1 + vat);
            lr = Math.round(costEx * rRate * 100) / 100;
            ld = Math.round(costEx * Math.max(0, vat - rRate) * 100) / 100;
          }
        } else {
          lv = Math.round(Math.max(0, (ls - lc) / (1 + vat) * vat) * 100) / 100;
          lsur = Math.round(lv * surRate * 100) / 100;
        }
      }
      rebateTotal += lr;
      vatTotal += lv;
      surTotal += lsur;
      taxDiff += ld;
      const lpNo = ls - lc - lv - lsur;
      const lpWith = lpNo + lr;
      return {
        rebateRate: rRate,
        rebateCny: lr,
        vatCny: lv,
        surchargeCny: lsur,
        marginNoPct: ls > 0 ? (lpNo / ls * 100) : 0,
        marginWithPct: ls > 0 ? (lpWith / ls * 100) : 0,
      };
    });

    const vatAndSur = Math.round((vatTotal + surTotal) * 100) / 100;
    const profitNo = Math.round((saleCny - costInc - vatAndSur) * 100) / 100;
    const profitWith = Math.round((profitNo + rebateTotal) * 100) / 100;
    return {
      enabled,
      isExport,
      enterpriseType: ent,
      vatRate: vat,
      surchargeRate: surRate,
      rateMode: tc.rate_mode,
      passToPrice: !!tc.pass_to_price,
      costIncCny: Math.round(costInc * 100) / 100,
      saleCny: Math.round(saleCny * 100) / 100,
      rebateTotalCny: Math.round(rebateTotal * 100) / 100,
      rebatePct: saleCny > 0 ? (rebateTotal / saleCny * 100) : 0,
      vatTotalCny: Math.round(vatTotal * 100) / 100,
      surchargeTotalCny: Math.round(surTotal * 100) / 100,
      vatAndSurchargeCny: vatAndSur,
      taxDiffCny: Math.round(taxDiff * 100) / 100,
      profitNoRebateCny: profitNo,
      marginNoRebatePct: saleCny > 0 ? (profitNo / saleCny * 100) : 0,
      profitWithRebateCny: profitWith,
      marginWithRebatePct: saleCny > 0 ? (profitWith / saleCny * 100) : 0,
      lines,
    };
  }

  function repriceQuoteLinesByMargin(marginVal) {
    const m = Math.min(0.95, Math.max(-0.5, +marginVal || 0));
    st.quote.target_margin = m;
    const fx = Math.max(0.01, +st.quote.fx_rate || 7.1);
    const tc = ensureTaxCfg(st.quote);
    const vat = Math.max(0.01, +tc.vat_rate || 0.13);
    const isExport = String(st.quote.currency || 'USD').toUpperCase() !== 'CNY';
    let cnt = 0;
    (st.quote.items || []).forEach((it) => {
      const costCny = +it.unit_cost_cny || 0;
      if (it.formula_code === 'manual_fee' || costCny <= 0) return;
      const rRate = resolveItemRebateRate(it, st.quote);
      let saleCny = costCny / (1 - m);
      if (isExport && tc.enabled && tc.pass_to_price && rRate > 0) {
        if (tc.enterprise_type === 'factory') {
          const denom = Math.max(0.05, 1 + rRate - m);
          saleCny = costCny / denom;
        } else {
          const netCost = costCny - (costCny / (1 + vat)) * rRate;
          saleCny = netCost / (1 - m);
        }
      }
      const unitFx = Math.round((saleCny / fx) * 100) / 100;
      const realSaleCny = unitFx * fx;
      it.unit_price_fx = unitFx;
      it.actual_margin = realSaleCny > 0 ? (realSaleCny - costCny) / realSaleCny : m;
      it.subtotal_fx = Math.round(unitFx * (+it.qty_sqm || 0) * 100) / 100;
      it.subtotal_cny = Math.round(realSaleCny * (+it.qty_sqm || 0) * 100) / 100;
      cnt += 1;
    });
    return cnt;
  }

  function repriceQuoteLinesByFx(oldFx, newFx) {
    const oFx = Math.max(0.01, +oldFx || 7.1);
    const nFx = Math.max(0.01, +newFx || 7.1);
    (st.quote.items || []).forEach((it) => {
      const costCny = +it.unit_cost_cny || 0;
      const prevFx = +it.unit_price_fx || 0;
      const saleCny = prevFx > 0 ? (prevFx * oFx) : (costCny > 0 ? costCny / (1 - (+it.actual_margin || st.quote.target_margin || 0)) : 0);
      const unitFx = Math.round((saleCny / nFx) * 100) / 100;
      const realSaleCny = unitFx * nFx;
      it.unit_price_fx = unitFx;
      it.actual_margin = (realSaleCny > 0 && costCny > 0) ? (realSaleCny - costCny) / realSaleCny : (+it.actual_margin || 0);
      it.subtotal_fx = Math.round(unitFx * (+it.qty_sqm || 0) * 100) / 100;
      it.subtotal_cny = Math.round(realSaleCny * (+it.qty_sqm || 0) * 100) / 100;
    });
  }

  const FX_FALLBACK = { CNY: 1, USD: 7.1, EUR: 7.7, GBP: 9.0, AUD: 4.65, AED: 1.93, SAR: 1.89 };

  function liveRateFor(cur) {
    const k = String(cur || 'USD').toUpperCase();
    if (k === 'CNY') return 1;
    const raw = +(st.fxLive && st.fxLive.rates_to_cny && st.fxLive.rates_to_cny[k]);
    const v = raw > 0 ? raw : (FX_FALLBACK[k] || 7.1);
    return Math.round(v * 10000) / 10000;
  }

  async function syncLiveFx(force, silent) {
    if (st.fxLoading) return;
    st.fxLoading = true;
    if (force) render();
    try {
      const url = force ? '/api/quote/fx?refresh=1' : '/api/quote/fx';
      const d = await api(url);
      if (d && d.ok && d.rates_to_cny) {
        st.fxLive = d;
        const oldFx = Math.max(0.01, +st.quote.fx_rate || 7.1);
        const cur = String(st.quote.currency || 'USD').toUpperCase();
        const shouldApply = force || (!st.fxUserEdited && !st.quote.id && cur !== 'CNY');
        if (shouldApply) {
          const newFx = liveRateFor(cur);
          st.quote.fx_rate = newFx;
          if (force) st.fxUserEdited = false;
          if (Math.abs(newFx - oldFx) > 1e-6 && (st.quote.items || []).length) {
            repriceQuoteLinesByFx(oldFx, newFx);
          }
          if (force) {
            const label = d.live ? '已同步实时汇率' : (d.cached ? '离线使用缓存汇率' : '离线使用参考汇率');
            toast(label + '：1 ' + cur + ' = ' + newFx + ' CNY' + (d.source ? '（' + d.source + '）' : ''), !d.live);
          }
          st.fxLoading = false;
          render();
          runMatrix(force ? false : true, true);
          return;
        }
      } else if (force && !silent) {
        toast((d && d.message) || '实时汇率获取失败', true);
      }
    } catch (e) {
      if (force && !silent) toast('实时汇率获取失败：' + (e.message || e), true);
    }
    st.fxLoading = false;
    if (force || st.sub === 'builder') render();
  }

  function estimateQuote40HQ(items) {
    const panelItems = (items || []).filter((x) => x.profile_code !== 'SMALL-ORDER-FEE' && (+x.qty_sqm || 0) > 0);
    if (!panelItems.length) return 0;
    if (typeof window.tdEstimate40HQCount === 'function') {
      const cnt = +window.tdEstimate40HQCount(items) || 0;
      if (cnt > 0) return cnt;
    }
    const wt = panelItems.reduce((a, x) => a + (+x.total_weight_kg || 0), 0);
    return Math.max(1, Math.ceil(wt / 20000));
  }

  function resolveFreight(q) {
    const autoCnt = estimateQuote40HQ(q.items);
    const manual = !!q.freight_containers_manual;
    const cnt = manual ? Math.max(0, Math.round(+q.freight_containers || 0)) : autoCnt;
    const perBox = Math.max(0, +q.freight_per_box || 0);
    const total = perBox > 0 ? Math.round(perBox * cnt * 100) / 100 : Math.max(0, +q.freight_total || 0);
    return { autoCnt, cnt, perBox, total, manual };
  }

  function syncQuoteFreight(q) {
    const fr = resolveFreight(q);
    const palletPerBox = Math.max(
      0,
      (q.pallet_per_box !== undefined && q.pallet_per_box !== null)
        ? (+q.pallet_per_box || 0)
        : loadDefaultPalletPerBox()
    );
    const palletCnt = fr.cnt;
    const palletTotal = Math.round(palletPerBox * palletCnt * 100) / 100;
    q.freight_containers = fr.cnt;
    q.freight_total = fr.total;
    q.freight_container_type = '40HQ';
    q.pallet_per_box = palletPerBox;
    q.pallet_fee_total = palletTotal;
    q.install_meta = Object.assign({}, q.install_meta || {}, {
      freight_per_box: fr.perBox,
      freight_containers: fr.cnt,
      freight_containers_manual: fr.manual,
      freight_container_type: '40HQ',
      pallet_per_box: palletPerBox,
      pallet_containers: palletCnt,
      tax_rebate: ensureTaxCfg(q),
    });
    return Object.assign({}, fr, { palletPerBox, palletCnt, palletTotal });
  }

  function hydrateQuoteFreight(q) {
    const im = (q.install_meta && typeof q.install_meta === 'object') ? q.install_meta : {};
    if (im.tax_rebate && typeof im.tax_rebate === 'object') {
      q.tax_rebate = Object.assign({
        enabled: true,
        enterprise_type: 'trade',
        vat_rate: 0.13,
        surcharge_rate: 0.12,
        rate_mode: 'auto',
        pass_to_price: false,
      }, im.tax_rebate);
    } else {
      ensureTaxCfg(q);
    }
    if (im.freight_per_box !== undefined && im.freight_per_box !== null) {
      q.freight_per_box = Math.max(0, +im.freight_per_box || 0);
      q.freight_containers = Math.max(0, Math.round(+im.freight_containers || 0));
      q.freight_containers_manual = !!im.freight_containers_manual;
      q.freight_container_type = im.freight_container_type || '40HQ';
    } else if ((+q.freight_total || 0) > 0) {
      const cnt = Math.max(1, estimateQuote40HQ(q.items));
      q.freight_per_box = Math.round(((+q.freight_total) / cnt) * 100) / 100;
      q.freight_containers = cnt;
      q.freight_containers_manual = false;
      q.freight_container_type = '40HQ';
    } else {
      q.freight_per_box = 0;
      q.freight_containers = 0;
      q.freight_containers_manual = false;
      q.freight_container_type = '40HQ';
    }
    if (im.pallet_per_box !== undefined && im.pallet_per_box !== null) {
      q.pallet_per_box = Math.max(0, +im.pallet_per_box || 0);
    } else if ((+q.pallet_fee_total || 0) > 0) {
      const pCnt = Math.max(1, estimateQuote40HQ(q.items));
      q.pallet_per_box = Math.round(((+q.pallet_fee_total) / pCnt) * 100) / 100;
    } else {
      q.pallet_per_box = 0;
    }
    syncQuoteFreight(q);
  }

  function quoteTotals() {
    const q = st.quote;
    const fr = syncQuoteFreight(q);
    const fx = Math.max(0.01, +q.fx_rate || 7.1);
    const itemsCny = q.items.reduce((a, x) => a + (+x.subtotal_cny || 0), 0);
    const itemsCostCny = q.items.reduce((a, x) => a + ((+x.unit_cost_cny || 0) * (+x.qty_sqm || 0)), 0);
    const itemsFx = q.items.reduce((a, x) => a + (+x.subtotal_fx || 0), 0);
    const itemsSqm = q.items.reduce((a, x) => a + (+x.qty_sqm || 0), 0);
    const itemsWt = q.items.reduce((a, x) => a + (+x.total_weight_kg || 0), 0);
    const pallet = fr.palletTotal;
    const freight = fr.total;
    const install = +q.install_fee_usd || 0;
    const totalCny = itemsCny + pallet + freight * fx + install * fx;
    const totalFx = itemsFx + pallet / fx + freight + install;
    const blendedMargin = itemsCny > 0 ? (itemsCny - itemsCostCny) / itemsCny : (+q.target_margin || 0);
    return {
      itemsSqm, itemsWt, itemsCny, itemsCostCny, itemsFx, totalCny, totalFx, blendedMargin,
      est40hq: fr.autoCnt, freightContainers: fr.cnt, freightPerBox: fr.perBox, freightTotal: fr.total,
      palletPerBox: fr.palletPerBox, palletContainers: fr.palletCnt, palletTotal: fr.palletTotal,
    };
  }

  function gv(key, dft) {
    if (st.varOverrides[key] !== undefined && st.varOverrides[key] !== '') return st.varOverrides[key];
    const f = currentFormula();
    const v = ((f && f.vars) || []).find((x) => x.key === key);
    return v !== undefined ? v.default : dft;
  }

  function coilQuickSelectHtml() {
    if (!st.coilList.length) return '';
    const selVal = st.selCoilIdx === undefined || st.selCoilIdx === null ? '' : String(st.selCoilIdx);
    const selObj = selVal !== '' ? st.coilList[+selVal] : null;
    const selTitle = selObj
      ? (selObj.mill + ' · ' + selObj.spec + ' ' + selObj.coating + ' (¥' + num(selObj.price_ton, 0) + '/t)')
      : '选择钢厂与规格…';
    return '<label class="field"><span>钢厂彩涂价速选 (一键带入吨价)</span><select class="select" id="qtCoilQuick" title="' + esc(selTitle) + '"><option value=""' + (selVal === '' ? ' selected' : '') + '>选择钢厂与规格…</option>' +
      st.coilList.slice(0, 60).map((m, idx) =>
        '<option value="' + idx + '"' + (selVal === String(idx) ? ' selected' : '') + '>' + esc(m.mill) + ' · ' + esc(m.spec) + ' ' + esc(m.coating) + ' (¥' + num(m.price_ton, 0) + '/t)</option>'
      ).join('') +
    '</select></label>';
  }

  function coreQuickSelectHtml() {
    if (!st.coreList.length) return '';
    const selVal = st.selCoreIdx === undefined || st.selCoreIdx === null ? '' : String(st.selCoreIdx);
    const selObj = selVal !== '' ? st.coreList[+selVal] : null;
    const selTitle = selObj
      ? (selObj.mill + ' ' + selObj.density + 'kg (50mm ¥' + num(selObj.price_50mm, 0) + ' / 60+ ¥' + num(selObj.price_60plus, 0) + ')')
      : '选择芯材品牌与容重…';
    return '<label class="field"><span>芯材指导价速选 (按厚度自动选档)</span><select class="select" id="qtCoreQuick" title="' + esc(selTitle) + '"><option value=""' + (selVal === '' ? ' selected' : '') + '>选择芯材品牌与容重…</option>' +
      st.coreList.map((m, idx) =>
        '<option value="' + idx + '"' + (selVal === String(idx) ? ' selected' : '') + '>' + esc(m.mill) + ' ' + esc(m.density) + 'kg (50mm ¥' + num(m.price_50mm, 0) + ' / 60+ ¥' + num(m.price_60plus, 0) + ')</option>'
      ).join('') +
    '</select></label>';
  }

  function defaultCoatingPresets() {
    return [
      { code: 'PE_STD', label: 'PE 普通聚酯 (20/5μm)', short: 'PE 普通', surcharge_by_t: { 0.4: 0, 0.5: 0, 0.6: 0, 0.7: 0, 0.8: 0 } },
      { code: 'PE_25', label: 'PE 加厚聚酯 (25/5μm)', short: 'PE 加厚', surcharge_by_t: { 0.4: 140, 0.5: 120, 0.6: 100, 0.7: 80, 0.8: 70 } },
      { code: 'SMP', label: 'SMP 硅改性聚酯 (23-25/5-7μm)', short: 'SMP 硅改', surcharge_by_t: { 0.4: 350, 0.5: 290, 0.6: 230, 0.7: 180, 0.8: 140 } },
      { code: 'HDP', label: 'HDP 高耐候聚酯 (23-25/5-7μm)', short: 'HDP 高耐候', surcharge_by_t: { 0.4: 370, 0.5: 320, 0.6: 270, 0.7: 220, 0.8: 200 } },
      { code: 'PVDF', label: 'PVDF 氟碳涂层 (23-25/5-7μm)', short: 'PVDF 氟碳', surcharge_by_t: { 0.4: 1450, 0.5: 1350, 0.6: 1150, 0.7: 1000, 0.8: 900 } },
      { code: 'BARE', label: '镀锌 / 铝镁锰原色 (无涂层)', short: '无涂层原色', surcharge_by_t: { 0.4: 0, 0.5: 0, 0.6: 0, 0.7: 0, 0.8: 0 } },
    ];
  }

  function defaultSubstratePresets() {
    return [
      { code: 'AZ100', label: 'AZ100 镀铝锌 (基准)', surcharge_by_t: { 0.4: 0, 0.5: 0, 0.6: 0, 0.7: 0, 0.8: 0 } },
      { code: 'AZ150', label: 'AZ150 镀铝锌', surcharge_by_t: { 0.4: 360, 0.5: 300, 0.6: 250, 0.7: 220, 0.8: 190 } },
      { code: 'AZ180', label: 'AZ180 镀铝锌', surcharge_by_t: { 0.4: 560, 0.5: 480, 0.6: 400, 0.7: 350, 0.8: 300 } },
      { code: 'AZ60', label: 'AZ60 镀铝锌', surcharge_by_t: { 0.4: -240, 0.5: -200, 0.6: -170, 0.7: -140, 0.8: -120 } },
      { code: 'Z180', label: 'Z180 镀锌', surcharge_by_t: { 0.4: 360, 0.5: 300, 0.6: 250, 0.7: 220, 0.8: 190 } },
      { code: 'Z275', label: 'Z275 高镀锌', surcharge_by_t: { 0.4: 750, 0.5: 630, 0.6: 530, 0.7: 460, 0.8: 400 } },
      { code: '3003H44 铝镁锰', label: '3003H44 铝镁锰 (独立基材价)', surcharge_by_t: { 0.4: 0, 0.5: 0, 0.6: 0, 0.7: 0, 0.8: 0 } },
    ];
  }

  function tierForThickness(t) {
    const x = +t || 0.5;
    if (x <= 0.45) return '0.4';
    if (x <= 0.55) return '0.5';
    if (x <= 0.65) return '0.6';
    if (x <= 0.75) return '0.7';
    return '0.8';
  }

  function fmtSignedTon(v) {
    const x = +v || 0;
    if (Math.abs(x) < 0.01) return '基准 ¥0/t';
    if (x > 0) return '+¥' + num(x, 0) + '/t';
    return '-¥' + num(Math.abs(x), 0) + '/t';
  }

  function coatingSurTon(code, thk) {
    const list = (st.coatingPresets && st.coatingPresets.length) ? st.coatingPresets : defaultCoatingPresets();
    const p = list.find((c) => c.code === code) || list[0];
    const m = p && p.surcharge_by_t ? p.surcharge_by_t : {};
    const tier = tierForThickness(thk);
    return +(m[tier] ?? m[parseFloat(tier)] ?? 0);
  }

  function substrateSurTon(code, thk) {
    const list = (st.substratePresets && st.substratePresets.length) ? st.substratePresets : defaultSubstratePresets();
    const p = list.find((c) => c.code === code) || list[0];
    const m = p && p.surcharge_by_t ? p.surcharge_by_t : {};
    const tier = tierForThickness(thk);
    return +(m[tier] ?? m[parseFloat(tier)] ?? 0);
  }

  function activeSteelThickness() {
    const fm = currentFormula();
    const dfts = {};
    if (fm && fm.vars) fm.vars.forEach((v) => { dfts[v.key] = v.default; });
    if (st.group === 'single' || st.group === 'earl') {
      return +(st.varOverrides.thickness ?? dfts.thickness ?? 0.5);
    }
    return +(st.varOverrides.outer_t ?? dfts.outer_t ?? 0.5);
  }

  function activeBaseSteelPrice() {
    const fm = currentFormula();
    const dfts = {};
    if (fm && fm.vars) fm.vars.forEach((v) => { dfts[v.key] = v.default; });
    if (st.group === 'earl' && st.subKind === 'diamond') return +(st.varOverrides.raw_price ?? dfts.raw_price ?? 6000);
    if (st.group === 'single' || st.group === 'earl') return +(st.varOverrides.steel_price ?? dfts.steel_price ?? 6500);
    return +(st.varOverrides.outer_p ?? dfts.outer_p ?? 7500);
  }

  function renderCoatRowHtml() {
    const coatOpts = (st.coatingPresets && st.coatingPresets.length) ? st.coatingPresets : defaultCoatingPresets();
    const subPresets = (st.substratePresets && st.substratePresets.length) ? st.substratePresets : defaultSubstratePresets();
    const curThk = activeSteelThickness();
    const tier = tierForThickness(curThk);
    const baseP = activeBaseSteelPrice();
    const paintSur = coatingSurTon(st.coatingCode, curThk);
    const subSur = substrateSurTon(st.substrateCode, curThk);
    const totSur = paintSur + subSur;
    const effP = Math.max(1000, baseP + totSur);
    const estSqmDelta = (curThk * 1.2 * 7.85 * totSur) / 1000;
    const fmtDeltaTon = (v) => v > 0 ? ('+¥' + num(v, 0) + '/t') : (v < 0 ? ('-¥' + num(Math.abs(v), 0) + '/t') : '基准');
    const shortMap = { PE_STD: 'PE 普通', PE_25: 'PE 加厚', SMP: 'SMP 硅改', HDP: 'HDP 高耐候', PVDF: 'PVDF 氟碳', BARE: '无涂层' };
    const curCoatObj = coatOpts.find((c) => c.code === st.coatingCode) || coatOpts[0] || { label: st.coatingCode };
    const curSubObj = subPresets.find((s) => s.code === st.substrateCode) || subPresets[0] || { label: st.substrateCode };
    const coatTitle = (curCoatObj.label || curCoatObj.code) + ' · ' + fmtSignedTon(paintSur);
    const subTitle = (curSubObj.label || curSubObj.code) + ' · ' + fmtSignedTon(subSur);
    return '<div id="qtCoatSection">' +
      '<div class="qt-var-grid qt-coat-strip">' +
        '<label class="field"><span title="外板涂层体系（影响吨价与单价）">外板涂层体系</span><select class="select" id="qtCoatingSel" title="' + esc(coatTitle) + '">' +
          coatOpts.map((c) => {
            const sv = coatingSurTon(c.code, curThk);
            const nm = shortMap[c.code] || c.short || c.label;
            return '<option value="' + esc(c.code) + '"' + (st.coatingCode === c.code ? ' selected' : '') + '>' + esc(nm) + ' ' + fmtDeltaTon(sv) + '</option>';
          }).join('') +
        '</select></label>' +
        '<label class="field"><span title="基板镀层">基板镀层</span><select class="select" id="qtSubstrateSel" title="' + esc(subTitle) + '">' +
          subPresets.map((s) => {
            const sv = substrateSurTon(s.code, curThk);
            const snm = s.code === '3003H44 铝镁锰' ? '3003H44 铝镁锰' : s.code;
            return '<option value="' + esc(s.code) + '"' + (st.substrateCode === s.code ? ' selected' : '') + '>' + esc(snm) + ' ' + fmtDeltaTon(sv) + '</option>';
          }).join('') +
        '</select></label>' +
      '</div>' +
      '<div class="qt-coat-board">' +
        '<div class="qt-coat-board-head"><span>外板厚 <b>' + esc(tier) + 'mm</b> 档涂层加价表（点击直切）</span><span class="hint">按钢厂实价校准</span></div>' +
        '<div class="qt-coat-pills">' +
          coatOpts.map((c) => {
            const sv = coatingSurTon(c.code, curThk);
            const nm = shortMap[c.code] || c.short || c.code;
            return '<button type="button" class="qt-coat-pill' + (st.coatingCode === c.code ? ' on' : '') + '" data-pick-coat="' + esc(c.code) + '">' +
              '<b>' + esc(nm) + '</b><span>' + fmtDeltaTon(sv) + '</span></button>';
          }).join('') +
        '</div>' +
        '<div class="qt-coat-eff">' +
          '基础外板 <b>¥' + num(baseP, 0) + '/t</b>' +
          ' + 涂层 <b>' + fmtSignedTon(paintSur) + '</b>' +
          ' + 镀层 <b>' + fmtSignedTon(subSur) + '</b>' +
          ' = 有效外板 <b class="qt-coat-eff-val">¥' + num(effP, 0) + '/t</b>' +
          (Math.abs(estSqmDelta) >= 0.01 ? ' <span class="hint">（约 ' + (estSqmDelta > 0 ? '+' : '-') + '¥' + num(Math.abs(estSqmDelta), 2) + '/㎡）</span>' : '') +
        '</div>' +
      '</div>' +
    '</div>';
  }

  function refreshCoatBoard() {
    const box = $('qtCoatSection');
    if (box) {
      box.outerHTML = renderCoatRowHtml();
    }
  }

  async function syncQuoteLinesCoating() {
    const q = st.quote;
    if (!q.items || !q.items.length) return;
    let updated = 0;
    const fx = Math.max(0.01, +q.fx_rate || 7.1);
    for (let i = 0; i < q.items.length; i++) {
      const it = q.items[i];
      if (/^(SMALL-ORDER-FEE|STEEL-|CLAD-|OPEN-)/.test(it.profile_code || '') || it.panel_kind === 'truss') continue;
      const oldSur = +(it.coating_surcharge_ton || (it.params && it.params.coating_surcharge_ton) || 0);
      const basePrms = Object.assign({}, it.params || {});
      delete basePrms.coating_code;
      delete basePrms.substrate_code;
      delete basePrms.coating_spec;
      delete basePrms.coating_surcharge_ton;
      if (Math.abs(oldSur) > 1e-9) {
        if (it.panel_kind === 'sandwich' && basePrms.outer_p !== undefined) {
          basePrms.outer_p = Math.max(1000, +(basePrms.outer_p) - oldSur);
        } else if (basePrms.raw_price !== undefined && basePrms.steel_price === undefined) {
          basePrms.raw_price = Math.max(1000, +(basePrms.raw_price) - oldSur);
        } else if (basePrms.steel_price !== undefined) {
          basePrms.steel_price = Math.max(1000, +(basePrms.steel_price) - oldSur);
        }
      }
      const res = await api('/api/quote/calculate', {
        profile_code: it.profile_code,
        formula_code: it.formula_code,
        qty_sqm: it.qty_sqm,
        fx_rate: fx,
        target_margin: q.target_margin,
        coating_code: st.coatingCode,
        substrate_code: st.substrateCode,
        params: basePrms,
      });
      if (res && res.ok) {
        const coatSpec = res.coating_spec || (st.substrateCode + ' · ' + st.coatingCode);
        const unitFx = +res.unit_price_fx || 0;
        const unitCost = +res.unit_cost_cny || 0;
        const saleCny = unitFx * fx;
        it.coating_code = res.coating_code;
        it.coating_label = res.coating_label;
        it.substrate_code = res.substrate_code;
        it.coating_spec = coatSpec;
        it.coating_surcharge_ton = +(res.coating_surcharge_ton || 0);
        it.unit_cost_cny = unitCost;
        it.unit_price_fx = unitFx;
        it.actual_margin = saleCny > 0 ? (saleCny - unitCost) / saleCny : 0;
        it.subtotal_fx = Math.round(unitFx * (+it.qty_sqm || 0) * 100) / 100;
        it.subtotal_cny = Math.round(saleCny * (+it.qty_sqm || 0) * 100) / 100;
        it.spec_summary = String(it.spec_summary || '').replace(/\s*·\s*(?:AZ|Z|3003)[^·]*$/i, '') + ' · ' + coatSpec;
        it.params = Object.assign({}, res.params || {}, {
          coating_code: res.coating_code,
          substrate_code: res.substrate_code,
          coating_spec: coatSpec,
          coating_surcharge_ton: +(res.coating_surcharge_ton || 0),
        });
        updated += 1;
      }
    }
    toast(updated ? ('已将 ' + updated + ' 条报价明细同步为当前涂层/镀层并重算价格') : '当前没有可同步涂层的板材明细');
    render();
  }

  function buildYellowInputs(p) {
    const g = st.group;
    const renderCatProfileRow = (curProf) => {
      const ov = st.overview || { categories: [] };
      let profList = st.profCat
        ? st.profiles.filter((x) => x.category === st.profCat)
        : st.profiles.filter((x) => mapProfileToGroup(x) === st.group);
      if (!profList.length) profList = st.profiles;
      return '<div class="qt-var-grid">' +
        '<label class="field"><span>板材分类</span><select class="select" id="qtCatFilter" title="' + esc(st.profCat || '全部（当前大类）') + '"><option value="">全部（当前大类）</option>' +
          (ov.categories || []).map((c) => '<option value="' + esc(c) + '"' + (st.profCat === c ? ' selected' : '') + '>' + esc(c) + '</option>').join('') +
        '</select></label>' +
        '<label class="field"><span>版型型号</span><select class="select" id="qtProfileSel" title="' + esc(curProf ? curProf.name : '') + '">' +
          profList.map((pr) => '<option value="' + esc(pr.code) + '"' + (curProf && curProf.code === pr.code ? ' selected' : '') + '>' + esc(pr.name) + '</option>').join('') +
        '</select></label>' +
      '</div>';
    };
    const catProfRow = renderCatProfileRow(p);
    const coatRow = renderCoatRowHtml();
    const baseAreaRow =
      '<div class="qt-var-grid">' +
        '<label class="field"><span>询盘面积 (㎡)</span><input type="number" step="1" min="1" class="input" id="qtCalcQty" value="' + esc(st.calcParams.qty_sqm) + '"></label>' +
        '<label class="field"><span>目标板长 (m)</span><input type="number" step="0.1" min="0.5" class="input" id="qtCalcLen" value="' + esc(st.calcParams.length_m) + '"></label>' +
      '</div>';

    if (g === 'single') {
      return '<div class="qt-yellow-box">' +
        '<div class="qt-yellow-head"><b>黄色关键参数区 · 单板板型价格计算</b><button type="button" class="btn btn-sm" id="btnPickMatPrice">更多原料库</button></div>' +
        catProfRow +
        coatRow +
        baseAreaRow +
        '<div class="qt-var-grid">' +
          '<label class="field"><span>钢板厚度 (mm)</span><input type="number" step="0.05" class="input qt-var-inp" data-var="thickness" value="' + esc(gv('thickness', 0.5)) + '"></label>' +
          '<label class="field"><span>材料吨价 (元/t)</span><input type="number" step="10" class="input qt-var-inp" data-var="steel_price" value="' + esc(gv('steel_price', 6500)) + '"></label>' +
          '<label class="field"><span>加工费 (元/m)</span><input type="number" step="0.1" class="input qt-var-inp" data-var="process_fee" value="' + esc(gv('process_fee', 1.7)) + '"></label>' +
          '<label class="field"><span>有效宽度 (m)</span><input type="number" step="0.001" class="input qt-var-inp" data-var="effective_width" value="' + esc(gv('effective_width', 1.0)) + '"></label>' +
        '</div>' +
        '<div class="qt-picker-strip">' + coilQuickSelectHtml() +
          '<label class="field"><span>展宽 (m) / 密度</span><div class="form-row"><input type="number" step="0.001" class="input qt-var-inp" data-var="uncoiled_width" value="' + esc(gv('uncoiled_width', 1.0)) + '"><input type="number" step="0.01" class="input qt-var-inp" data-var="density" value="' + esc(gv('density', 7.85)) + '"></div></label>' +
        '</div>' +
      '</div>';
    }

    if (g === 'pu_edge' || g === 'pure_core' || g === 'pir') {
      const hasEdge = g === 'pu_edge';
      const thkOpts = [40, 50, 60, 75, 80, 100, 120, 125, 150, 200, 240, 250];
      const curThk = +gv('core_t', g === 'pu_edge' ? 100 : (g === 'pure_core' ? 200 : 125));
      return '<div class="qt-yellow-box">' +
        '<div class="qt-yellow-head"><b>黄色关键参数区 · 1000mm 夹芯板</b>' +
          (g !== 'pir' ? (
            '<div class="head-actions">' +
              '<button type="button" class="btn btn-sm' + (st.subKind !== 'glasswool' ? ' btn-primary' : '') + '" data-qt-subkind="rockwool">岩棉芯材</button>' +
              '<button type="button" class="btn btn-sm' + (st.subKind === 'glasswool' ? ' btn-primary' : '') + '" data-qt-subkind="glasswool">玻璃丝棉</button>' +
            '</div>'
          ) : '<span class="tag blue">PIR 硬泡冷库/外墙</span>') +
        '</div>' +
        catProfRow +
        coatRow +
        baseAreaRow +
        '<div class="qt-var-grid">' +
          '<label class="field"><span>外钢板厚 (mm)</span><input type="number" step="0.05" class="input qt-var-inp" data-var="outer_t" value="' + esc(gv('outer_t', 0.7)) + '"></label>' +
          '<label class="field"><span>外钢板吨价 (元/t)</span><input type="number" step="10" class="input qt-var-inp" data-var="outer_p" value="' + esc(gv('outer_p', 9500)) + '"></label>' +
          '<label class="field"><span>内钢板厚 (mm)</span><input type="number" step="0.05" class="input qt-var-inp" data-var="inner_t" value="' + esc(gv('inner_t', 0.7)) + '"></label>' +
          '<label class="field"><span>内钢板吨价 (元/t)</span><input type="number" step="10" class="input qt-var-inp" data-var="inner_p" value="' + esc(gv('inner_p', 7000)) + '"></label>' +
          '<label class="field"><span>芯材厚度 (mm)</span><select class="select qt-var-inp" data-var="core_t">' +
            thkOpts.map((t) => '<option value="' + t + '"' + (curThk === t ? ' selected' : '') + '>' + t + ' mm</option>').join('') +
          '</select></label>' +
          '<label class="field"><span>芯材单价 (元/m3)</span><input type="number" step="5" class="input qt-var-inp" data-var="core_p" value="' + esc(gv('core_p', 305)) + '"></label>' +
        '</div>' +
        '<div class="qt-picker-strip">' + coilQuickSelectHtml() + coreQuickSelectHtml() + '</div>' +
        '<details class="qt-adv-fold"><summary>展开高级默认值（展宽 / 侧封料 / 胶水 / 损耗系数）</summary>' +
          '<div class="qt-var-grid" style="margin-top:8px">' +
            '<label class="field"><span>内板展宽 (mm)</span><input type="number" class="input qt-var-inp" data-var="inner_w" value="' + esc(gv('inner_w', 1070)) + '"></label>' +
            '<label class="field"><span>外板展宽 (mm)</span><input type="number" class="input qt-var-inp" data-var="outer_w" value="' + esc(gv('outer_w', 1200)) + '"></label>' +
            (hasEdge ? '<label class="field"><span>B3侧封 (元/m3)</span><input type="number" class="input qt-var-inp" data-var="edge_p" value="' + esc(gv('edge_p', 1080)) + '"></label>' : '') +
            (g !== 'pir' ? '<label class="field"><span>胶水 (元/㎡)</span><input type="number" step="0.1" class="input qt-var-inp" data-var="glue" value="' + esc(gv('glue', 5.5)) + '"></label>' : '') +
            '<label class="field"><span>损耗系数</span><input type="number" step="0.005" class="input qt-var-inp" data-var="waste_factor" value="' + esc(gv('waste_factor', 1.02)) + '"></label>' +
          '</div>' +
        '</details>' +
      '</div>';
    }

    if (g === 'nonstd') {
      const pw = +gv('panel_width', 800);
      const ca = +gv('class_adj', 0);
      return '<div class="qt-yellow-box">' +
        '<div class="qt-yellow-head"><b>黄色关键参数区 · 非标多产线对比</b><span class="tag blue">同步算天津1/2线与南通线</span></div>' +
        catProfRow +
        coatRow +
        baseAreaRow +
        '<div class="qt-var-grid">' +
          '<label class="field"><span>有效板宽 (mm)</span><select class="select qt-var-inp" data-var="panel_width">' +
            [1000, 800, 700, 600, 500].map((w) => '<option value="' + w + '"' + (pw === w ? ' selected' : '') + '>' + w + ' mm</option>').join('') +
          '</select></label>' +
          '<label class="field"><span>订单类别口径</span><select class="select qt-var-inp" data-var="class_adj">' +
            '<option value="0"' + (ca < 0.5 ? ' selected' : '') + '>销售类 (基准)</option>' +
            '<option value="1"' + (ca >= 0.5 ? ' selected' : '') + '>工程类 (+1元/㎡)</option>' +
          '</select></label>' +
          '<label class="field"><span>外钢板厚 (mm)</span><input type="number" step="0.05" class="input qt-var-inp" data-var="outer_t" value="' + esc(gv('outer_t', 0.6)) + '"></label>' +
          '<label class="field"><span>外钢板吨价 (元/t)</span><input type="number" step="10" class="input qt-var-inp" data-var="outer_p" value="' + esc(gv('outer_p', 10590)) + '"></label>' +
          '<label class="field"><span>内钢板厚 (mm)</span><input type="number" step="0.05" class="input qt-var-inp" data-var="inner_t" value="' + esc(gv('inner_t', 0.5)) + '"></label>' +
          '<label class="field"><span>内钢板吨价 (元/t)</span><input type="number" step="10" class="input qt-var-inp" data-var="inner_p" value="' + esc(gv('inner_p', 8060)) + '"></label>' +
          '<label class="field"><span>芯材厚度 (mm)</span><select class="select qt-var-inp" data-var="core_t">' +
            [50, 60, 75, 80, 100, 120, 150, 200, 240].map((t) => '<option value="' + t + '"' + (+gv('core_t', 50) === t ? ' selected' : '') + '>' + t + ' mm</option>').join('') +
          '</select></label>' +
          '<label class="field"><span>芯材单价 (元/m3)</span><input type="number" step="5" class="input qt-var-inp" data-var="core_p" value="' + esc(gv('core_p', 435)) + '"></label>' +
        '</div>' +
        '<div class="qt-picker-strip">' + coilQuickSelectHtml() + coreQuickSelectHtml() + '</div>' +
      '</div>';
    }

    if (g === 'sy_pu_pir') {
      const isPir = st.subKind === 'pir';
      const b1 = +gv('b1b2_glue', 0);
      return '<div class="qt-yellow-box">' +
        '<div class="qt-yellow-head"><b>黄色关键参数区 · 沈阳 PU / PIR 冷库板</b>' +
          '<div class="head-actions">' +
            '<button type="button" class="btn btn-sm' + (!isPir ? ' btn-primary' : '') + '" data-qt-subkind="pu">沈阳 PU</button>' +
            '<button type="button" class="btn btn-sm' + (isPir ? ' btn-primary' : '') + '" data-qt-subkind="pir">沈阳 PIR</button>' +
          '</div>' +
        '</div>' +
        catProfRow +
        coatRow +
        baseAreaRow +
        '<div class="qt-var-grid">' +
          '<label class="field"><span>外钢板厚 (mm)</span><input type="number" step="0.05" class="input qt-var-inp" data-var="outer_t" value="' + esc(gv('outer_t', 0.5)) + '"></label>' +
          '<label class="field"><span>外钢板吨价 (元/t)</span><input type="number" step="10" class="input qt-var-inp" data-var="outer_p" value="' + esc(gv('outer_p', isPir ? 9500 : 7520)) + '"></label>' +
          '<label class="field"><span>内钢板厚 (mm)</span><input type="number" step="0.05" class="input qt-var-inp" data-var="inner_t" value="' + esc(gv('inner_t', isPir ? 0.5 : 0.4)) + '"></label>' +
          '<label class="field"><span>内钢板吨价 (元/t)</span><input type="number" step="10" class="input qt-var-inp" data-var="inner_p" value="' + esc(gv('inner_p', isPir ? 9500 : 8040)) + '"></label>' +
          '<label class="field"><span>夹芯厚度 (mm)</span><select class="select qt-var-inp" data-var="core_t">' +
            [40, 50, 60, 75, 80, 100, 120, 150, 175, 200].map((t) => '<option value="' + t + '"' + (+gv('core_t', 50) === t ? ' selected' : '') + '>' + t + ' mm</option>').join('') +
          '</select></label>' +
          '<label class="field"><span>芯材单价 (元/m3)</span><input type="number" step="10" class="input qt-var-inp" data-var="core_p" value="' + esc(gv('core_p', isPir ? 1000 : 750)) + '"></label>' +
          '<label class="field"><span>阻燃胶水加成</span><select class="select qt-var-inp" data-var="b1b2_glue">' +
            '<option value="0"' + (b1 < 1 ? ' selected' : '') + '>B3 常规 (+0元)</option>' +
            '<option value="2"' + (b1 >= 1 ? ' selected' : '') + '>B1 / B2 阻燃 (+2元/㎡)</option>' +
          '</select></label>' +
        '</div>' +
        '<div class="qt-picker-strip">' + coilQuickSelectHtml() + '</div>' +
      '</div>';
    }

    if (g === 'earl') {
      const isDia = st.subKind === 'diamond';
      return '<div class="qt-yellow-box">' +
        '<div class="qt-yellow-head"><b>黄色关键参数区 · 伯爵幕墙系统</b>' +
          '<div class="head-actions">' +
            '<button type="button" class="btn btn-sm' + (!isDia ? ' btn-primary' : '') + '" data-qt-subkind="straight">直板企口</button>' +
            '<button type="button" class="btn btn-sm' + (isDia ? ' btn-primary' : '') + '" data-qt-subkind="diamond">菱形伯爵板</button>' +
          '</div>' +
        '</div>' +
        catProfRow +
        coatRow +
        baseAreaRow +
        (!isDia ? (
          '<div class="qt-var-grid">' +
            '<label class="field"><span>厚度 (mm)</span><input type="number" step="0.05" class="input qt-var-inp" data-var="thickness" value="' + esc(gv('thickness', 0.6)) + '"></label>' +
            '<label class="field"><span>钢卷单价 (元/t)</span><input type="number" step="10" class="input qt-var-inp" data-var="steel_price" value="' + esc(gv('steel_price', 9620)) + '"></label>' +
            '<label class="field"><span>纵剪费 (元/t)</span><input type="number" step="5" class="input qt-var-inp" data-var="slit_fee" value="' + esc(gv('slit_fee', 70)) + '"></label>' +
            '<label class="field"><span>平均长度 (mm/块)</span><input type="number" step="50" class="input qt-var-inp" data-var="length_mm" value="' + esc(gv('length_mm', 2000)) + '"></label>' +
            '<label class="field"><span>有效宽 (mm)</span><input type="number" step="10" class="input qt-var-inp" data-var="effective_width" value="' + esc(gv('effective_width', 300)) + '"></label>' +
            '<label class="field"><span>展宽 (mm)</span><input type="number" step="10" class="input qt-var-inp" data-var="uncoiled_width" value="' + esc(gv('uncoiled_width', 400)) + '"></label>' +
          '</div>'
        ) : (
          '<div class="qt-var-grid">' +
            '<label class="field"><span>面板原材 (元/t)</span><input type="number" step="100" class="input qt-var-inp" data-var="raw_price" value="' + esc(gv('raw_price', 6000)) + '"></label>' +
            '<label class="field"><span>压型加工 (元/块)</span><input type="number" step="1" class="input qt-var-inp" data-var="press_fee_pc" value="' + esc(gv('press_fee_pc', 25)) + '"></label>' +
            '<label class="field"><span>铝板厚 (mm)</span><input type="number" step="0.1" class="input qt-var-inp" data-var="thickness" value="' + esc(gv('thickness', 0.6)) + '"></label>' +
            '<label class="field"><span>底板原价 (元/kg)</span><input type="number" step="0.5" class="input qt-var-inp" data-var="base_price_kg" value="' + esc(gv('base_price_kg', 6)) + '"></label>' +
          '</div>'
        )) +
      '</div>';
    }

    // truss
    const tm = st.truss.models.find((x) => x.code === st.truss.model) || st.truss.models[0];
    const seriesList = ['TD1', 'TD2', 'TD3', 'TD4', 'TD5', 'TD6', 'TD7'];
    const seriesModels = st.truss.models.filter((x) => !st.truss.series || x.series === st.truss.series);
    const dft = st.truss.defaults || {};
    const ovT = st.truss.overrides || {};
    return '<div class="qt-yellow-box">' +
      '<div class="qt-yellow-head"><b>黄色关键参数区 · 2025 钢筋桁架楼承板</b><span class="tag blue">同步对比同系列波高</span></div>' +
      catProfRow +
      '<div class="form-row">' +
        '<label class="field"><span>楼承板体系</span><select class="select" id="trSysSel">' +
          ['576V', '576M', '590V', '590M', '600V', 'TDD'].map((s) => '<option value="' + s + '"' + (st.truss.system === s ? ' selected' : '') + '>' + s + '</option>').join('') +
        '</select></label>' +
        '<label class="field"><span>钢筋系列</span><select class="select" id="trSerSel">' +
          seriesList.map((sr) => '<option value="' + sr + '"' + (st.truss.series === sr ? ' selected' : '') + '>' + sr + ' 系列</option>').join('') +
        '</select></label>' +
        '<label class="field"><span>具体型号</span><select class="select" id="trModSel">' +
          seriesModels.map((m) => '<option value="' + esc(m.code) + '"' + (tm && tm.code === m.code ? ' selected' : '') + '>' + esc(m.code) + ' (H' + m.height_mm + ')</option>').join('') +
        '</select></label>' +
      '</div>' +
      baseAreaRow +
      '<div class="qt-var-grid">' +
        '<label class="field"><span>上弦含税(元/kg)</span><input type="number" step="0.05" class="input tr-ov-inp" data-trov="top_p" value="' + esc(ovT.top_p ?? dft.top_p ?? 5.0) + '"></label>' +
        '<label class="field"><span>下弦含税(元/kg)</span><input type="number" step="0.05" class="input tr-ov-inp" data-trov="bot_p" value="' + esc(ovT.bot_p ?? dft.bot_p ?? 5.0) + '"></label>' +
        '<label class="field"><span>腹杆含税(元/kg)</span><input type="number" step="0.05" class="input tr-ov-inp" data-trov="web_p" value="' + esc(ovT.web_p ?? dft.web_p ?? 5.1) + '"></label>' +
        (st.truss.system !== 'TDD'
          ? '<label class="field"><span>镀锌底模(元/kg)</span><input type="number" step="0.05" class="input tr-ov-inp" data-trov="sheet_p" value="' + esc(ovT.sheet_p ?? dft.sheet_p ?? 6.6) + '"></label>'
          : '<label class="field"><span>制作费(元/㎡)</span><input type="number" step="0.5" class="input tr-ov-inp" data-trov="mfg_fee" value="' + esc(ovT.mfg_fee ?? dft.mfg_fee ?? 15) + '"></label>') +
      '</div>' +
      '<label class="v7-check-row"><input type="checkbox" id="trAutoSur"' + (st.truss.autoSurcharge ? ' checked' : '') + '><span>自动套用 2025 高度(>150mm)与短板(L&lt;=5m)加价细则</span></label>' +
    '</div>';
  }

  function renderMatrixCard(cell, currency) {
    const surTon = +(cell.coating_surcharge_ton || 0);
    const surSqm = +(cell.coating_surcharge_sqm || 0);
    const coatTxt = cell.coating_spec || '';
    const surChip = Math.abs(surTon) >= 0.01
      ? '<span class="tag ' + (surTon > 0 ? 'orange' : 'green') + '">' + (surTon > 0 ? '+¥' : '-¥') + num(Math.abs(surTon), 0) + '/t</span>'
      : '';
    return '<button type="button" class="qt-matrix-card' + (cell.is_active ? ' on' : '') + '" data-add-cell="' + esc(cell.key) + '">' +
      '<div class="v7-nc-top"><span class="qt-mc-title">' + esc(cell.label) + '</span><span class="tag neutral">' + esc(cell.tag) + '</span></div>' +
      (coatTxt ? '<div class="qt-mc-coat"><span class="tag blue">' + esc(coatTxt) + '</span>' + surChip + '</div>' : '') +
      '<div class="qt-mc-fx">' + esc(currency) + ' ' + num(cell.unit_price_fx) + ' <small style="font-size:12px;font-weight:500">/ ㎡</small></div>' +
      '<div class="qt-mc-sub">成本 ¥' + num(cell.unit_cost_cny) + ' · 单重 ' + num(cell.weight_kg_m2) + ' kg/㎡' +
        (Math.abs(surSqm) >= 0.01 ? ' · 调价 ' + (surSqm > 0 ? '+' : '-') + '¥' + num(Math.abs(surSqm), 2) + '/㎡' : '') +
        (cell.pack_est_sqm ? ' · 20t估装 ' + num(cell.pack_est_sqm, 0) + '㎡' : '') + '</div>' +
      '<div class="qt-mc-cta">+ 点击加入报价单明细</div>' +
    '</button>';
  }

  function renderMatrixArea() {
    const q = st.quote;
    const m = st.lastMatrix;
    const p = currentProfile();
    const cadSvg = (window.tdBuildProfileSvg && p) ? window.tdBuildProfileSvg(p, true) : (p ? profileSvg(p.panel_kind, p.category) : '');
    const thumb3d = p ? (p.render_image
      ? '<img class="v7-pf-3d-img" loading="lazy" src="/api/quote/render?file=' + encodeURIComponent(p.render_image) + '" alt="' + esc(p.name) + '">'
      : (window.TDPanel3D
        ? '<img class="v7-pf-3d-img" data-3d-code="' + esc(p.code) + '" data-3d-name="' + esc(p.name) + '" data-3d-kind="' + esc(p.panel_kind) + '" alt="' + esc(p.name) + '">'
        : cadSvg)) : '';

    if (!m || !m.cells || !m.cells.length) {
      return '<div class="td-empty"><b>正在准备计价矩阵</b>点击左侧「重算结果矩阵」即可得出整排对照价格。</div>';
    }

    const warnHtml = (m.warnings || []).map((w) =>
      '<div class="qt-warn" style="display:flex;justify-content:space-between;align-items:center;gap:8px">' +
        '<span>' + esc(w) + '</span>' +
        (m.small_order_fee_cny > 0 ? '<button type="button" class="btn btn-sm btn-primary" id="btnAddSmallFee">+ 计入 ¥3,000 开机费</button>' : '') +
      '</div>'
    ).join('');

    let gridHtml = '';
    if (m.group === 'nonstd') {
      const groups = [];
      (m.cells || []).forEach((cell) => {
        let g = groups.find((x) => x.line === cell.group_line);
        if (!g) { g = { line: cell.group_line, items: [] }; groups.push(g); }
        g.items.push(cell);
      });
      gridHtml = groups.map((g) =>
        '<div style="margin-bottom:10px"><div class="v7-manual-unit">' + esc(g.line) + '</div>' +
        '<div class="qt-matrix-grid">' + g.items.map((c) => renderMatrixCard(c, q.currency)).join('') + '</div></div>'
      ).join('');
    } else {
      gridHtml = '<div class="qt-matrix-grid">' + m.cells.map((c) => renderMatrixCard(c, q.currency)).join('') + '</div>';
    }

    return warnHtml +
      (p ? '<div style="display:flex;align-items:center;justify-content:space-between;gap:12px;background:var(--panel-2);padding:8px 12px;border-radius:var(--rad-2);margin-bottom:10px">' +
        '<div class="qt-line-cad" style="width:150px;height:68px">' + thumb3d + '</div>' +
        '<div style="flex:1;min-width:0"><b>' + esc(p.name) + '</b><div class="hint">有效宽 ' + p.effective_width_mm + 'mm · 展宽 ' + p.uncoiled_width_mm + 'mm · ' + esc(p.process_note || p.material) + '</div></div>' +
        '<button type="button" class="btn btn-sm" data-prof-studio="' + esc(p.code) + '">3D 板型工作台</button>' +
      '</div>' : '') +
      gridHtml;
  }

  function marginBadgeClass(m) {
    if (m < 0.08) return 'low';
    if (m < 0.12) return 'mid';
    return 'ok';
  }

  function renderBuilder() {
    const q = st.quote;
    const ov = st.overview || { categories: [], customers: [] };
    const p = currentProfile();
    const t = quoteTotals();
    const custOpts = '<option value="">手动填写或关联客户…</option>' +
      (ov.customers || []).map((c) => '<option value="' + c.id + '"' + (String(q.customer_id) === String(c.id) ? ' selected' : '') + '>' + esc(c.company_name) + (c.country ? ' (' + esc(c.country) + ')' : '') + '</option>').join('');
    const activeGrp = GROUPS.find((g) => g.id === st.group) || GROUPS[0];

    const redlinePct = (window.tdBrand && window.tdBrand.plugins && window.tdBrand.plugins.min_margin_pct != null)
      ? +window.tdBrand.plugins.min_margin_pct : 10.0;
    const apEn = !(window.tdBrand && window.tdBrand.plugins && window.tdBrand.plugins.approval_enabled === false);
    const belowRed = apEn && q.items.length > 0 && (t.blendedMargin * 100) < (redlinePct - 0.05);
    const apStatus = q.approval_status || 'none';
    const isSalesLocked = apEn && window.tdMe && window.tdMe.user && window.tdMe.user.role === 'sales' && !window.tdMe.user.local && (apStatus === 'pending' || apStatus === 'rejected');
    const apNotice = (belowRed || apStatus !== 'none') ? (
      '<div class="' + (apStatus === 'approved' ? 'v7-ai-brief' : 'qt-warn') + '" style="margin-top:10px;margin-bottom:0;display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap">' +
        '<span>' + (
          apStatus === 'pending' ? '当前报价单处于「待主管审批」状态（业务员导出正式 PDF 与合同已暂锁），审批放行后即可导出。' :
          apStatus === 'rejected' ? '主管已驳回当前报价：' + esc(q.approval_note || '请调整单价后重新保存') :
          apStatus === 'approved' ? ('已获特批放行' + (q.approved_by ? '（审批人：' + esc(q.approved_by) + '）' : '') + '，可正常导出。') :
          ('整单实际毛利率 ' + num(t.blendedMargin * 100, 1) + '% 低于公司红线 ' + redlinePct + '%，保存时将触发主管特价审批。')
        ) + '</span>' +
        '<button type="button" class="btn btn-sm" data-goto="approvals">查看审批中心 →</button>' +
      '</div>'
    ) : '';

    return '<div class="panel" style="margin-bottom:14px">' +
      '<div class="v7-pf-toolbar" style="margin-bottom:0">' +
        '<div class="v7-pill-tabs" id="qtGroupBar" role="tablist">' +
          '<span class="v7-pill-glider" aria-hidden="true"></span>' +
          GROUPS.map((g) => '<button type="button" class="v7-pill-btn' + (st.group === g.id ? ' on' : '') + '" data-qt-grp="' + g.id + '">' + esc(g.label) + '</button>').join('') +
        '</div>' +
        '<span class="hint">' + esc(activeGrp.desc) + '</span>' +
      '</div>' +
    '</div>' +
    '<div class="qt-grid">' +
      '<div class="panel">' +
        '<div class="panel-head"><h2>1. 填报参数</h2><button type="button" class="btn btn-sm btn-primary" id="btnQtCalc">重算结果矩阵</button></div>' +
        '<div class="form">' + buildYellowInputs(p) + '</div>' +
      '</div>' +

      '<div>' +
        '<div class="panel" style="margin-bottom:14px">' +
          '<div class="panel-head"><h2>2. 多规格实时报价矩阵 <span class="hint">按 ' + esc(q.currency) + ' 汇率 ' + esc(q.fx_rate) + ' · 目标毛利 ' + num((+q.target_margin || 0) * 100, 1) + '% 折算，点卡片直接加入报价单</span></h2></div>' +
          '<div id="qtMatrixBox">' + renderMatrixArea() + '</div>' +
        '</div>' +

        '<div class="panel">' +
          '<div class="panel-head qt-quote-head">' +
            '<h2>3. 正式报价单 · ' + esc(q.quote_no || '新报价') + '</h2>' +
            '<div class="head-actions">' +
              '<label class="v7-check-row" style="font-size:12.5px;white-space:nowrap"><input type="checkbox" id="qtIncludeCad"' + (st.includeCadInQuote ? ' checked' : '') + '><span>附带 CAD 板型图</span></label>' +
              '<button type="button" class="btn btn-sm" id="btnQtHistory">历史 (' + st.quotes.length + ')</button>' +
              (st.group !== 'truss' && q.items.length ? '<button type="button" class="btn btn-sm" id="btnQtSyncCoat" title="将现有报价明细统一按左侧当前涂层与镀层重算">同步当前涂层</button>' : '') +
              '<button type="button" class="btn btn-sm" id="btnQtTrussTools">腹杆/直角</button>' +
              '<button type="button" class="btn btn-sm" id="btnQtInstallFee">+ 安装指导费</button>' +
              '<button type="button" class="btn btn-sm" id="btnQtNew">新建空白</button>' +
            '</div>' +
          '</div>' +
          '<div class="qt-meta-wrap">' +
            '<div class="qt-meta-row qt-meta-row1">' +
              '<label class="field"><span>客户档案</span><select class="select" id="qtCustSel">' + custOpts + '</select></label>' +
              '<label class="field"><span>客户名称</span><input class="input" id="qtCustName" value="' + esc(q.customer_name) + '" placeholder="客户或公司名"></label>' +
              '<label class="field"><span>报价标题</span><input class="input" id="qtTitle" value="' + esc(q.title) + '" placeholder="例如：津巴布韦厂房夹芯板"></label>' +
              '<label class="field"><span>贸易术语</span><select class="select" id="qtIncoterm">' + ['FOB', 'CIF', 'CFR', 'EXW', 'DDP'].map((x) => '<option value="' + x + '"' + (q.incoterm === x ? ' selected' : '') + '>' + x + '</option>').join('') + '</select></label>' +
              '<label class="field"><span>起运港 / 目的港</span><input class="input" id="qtPort" value="' + esc(q.port) + '"></label>' +
            '</div>' +
            '<div class="qt-meta-row qt-meta-row2">' +
              '<div class="field qt-fx-field">' +
                '<span class="qt-fx-head"><span>币种与汇率</span><button type="button" class="qt-fx-btn" id="btnQtLiveFx" title="联网刷新实时牌价并重算报价"' + (st.fxLoading ? ' disabled' : '') + '>' + (st.fxLoading ? '同步中…' : '实时汇率 ↻') + '</button></span>' +
                '<div class="qt-fx-row">' +
                  '<select class="select" id="qtCur" aria-label="报价币种">' + ['USD', 'EUR', 'CNY', 'GBP', 'AUD', 'AED'].map((c) => '<option value="' + c + '"' + (q.currency === c ? ' selected' : '') + '>' + c + '</option>').join('') + '</select>' +
                  '<input type="number" step="0.0001" class="input" id="qtFx" aria-label="对人民币汇率" value="' + esc(q.fx_rate) + '">' +
                '</div>' +
                (q.currency === 'CNY'
                  ? '<div class="qt-fx-meta">人民币本位币（1:1）</div>'
                  : (st.fxLive
                    ? '<div class="qt-fx-meta ' + (st.fxLive.live ? 'is-live' : 'is-stale') + '" title="' + esc((st.fxLive.live ? '实时牌价' : (st.fxLive.cached ? '缓存牌价' : '参考汇率')) + ' 1 ' + q.currency + ' = ' + liveRateFor(q.currency) + ' CNY' + (st.fxLive.market_date ? ' · ' + st.fxLive.market_date : '') + (st.fxLive.source ? ' (' + st.fxLive.source + ')' : '')) + '">' +
                        (st.fxLive.live ? '实时' : (st.fxLive.cached ? '缓存' : '参考')) +
                        ' 1 ' + esc(q.currency) + ' = ' + esc(liveRateFor(q.currency)) + ' CNY' +
                        (st.fxLive.market_date ? ' · ' + esc(st.fxLive.market_date) : '') +
                      '</div>'
                    : '<div class="qt-fx-meta">正在获取实时汇率…</div>')) +
              '</div>' +
              '<div class="field qt-margin-field">' +
                '<span class="qt-fx-head"><span>目标毛利率 (%)</span><span class="qt-freight-tag">联动</span></span>' +
                '<input type="number" step="0.5" class="input" id="qtMargin" aria-label="目标毛利率百分比" value="' + esc(Math.round((+q.target_margin || 0) * 1000) / 10) + '">' +
                '<div class="qt-fx-meta">修改后实时重算全表与明细</div>' +
              '</div>' +
              '<div class="field qt-freight-field">' +
                '<span class="qt-fx-head"><span>海运费 (' + esc(q.currency) + '/40HQ)</span>' +
                  (q.freight_containers_manual
                    ? '<button type="button" class="qt-fx-btn" id="btnQtFreightAuto" title="恢复按 40HQ 混装方案自动估算柜数">自动 ' + t.est40hq + ' 柜</button>'
                    : '<span class="qt-freight-tag">40HQ</span>') +
                '</span>' +
                '<div class="qt-freight-row">' +
                  '<input type="number" step="50" min="0" class="input" id="qtFreight" aria-label="每箱40HQ海运费" value="' + esc(t.freightPerBox) + '" placeholder="单箱价">' +
                  '<span class="qt-freight-x">×</span>' +
                  '<input type="number" step="1" min="0" class="input" id="qtFreightCnt" aria-label="40HQ柜数" value="' + esc(t.freightContainers) + '">' +
                  '<span class="qt-freight-u">柜</span>' +
                '</div>' +
                '<div class="qt-fx-meta">' +
                  (t.freightPerBox > 0
                    ? ('合计 ' + num(t.freightTotal, 2) + ' ' + esc(q.currency) + '（' + t.freightContainers + ' × 40HQ）')
                    : ('默认按 40HQ 估 ' + t.est40hq + ' 柜（每箱计价）')) +
                '</div>' +
              '</div>' +
              '<div class="field qt-pallet-field">' +
                '<span class="qt-fx-head"><span>钢托盘包装 (CNY/40HQ)</span>' +
                  (Math.abs(t.palletPerBox - loadDefaultPalletPerBox()) > 0.01
                    ? '<button type="button" class="qt-fx-btn" id="btnQtPalletSaveDft" title="将当前单箱包装费设为以后新建报价单的预填默认值">设为默认</button>'
                    : '<span class="qt-freight-tag">固定预填</span>') +
                '</span>' +
                '<div class="qt-pallet-row">' +
                  '<input type="number" step="100" min="0" class="input" id="qtPallet" aria-label="每箱40HQ钢托盘包装费(CNY)" value="' + esc(t.palletPerBox) + '">' +
                  '<span class="qt-freight-x">×</span>' +
                  '<span class="qt-pallet-cnt" title="同步按 40HQ 柜数计费">' + t.palletContainers + ' 柜</span>' +
                '</div>' +
                '<div class="qt-fx-meta">' +
                  (t.palletPerBox > 0 && t.palletContainers > 0
                    ? ('合计 ¥' + num(t.palletTotal, 0) + (q.currency !== 'CNY'
                      ? ('（折合 ' + num(t.palletTotal / Math.max(0.01, +q.fx_rate || 7.1), 2) + ' ' + esc(q.currency) + '）')
                      : ('（' + t.palletContainers + ' × 40HQ）')))
                    : (t.palletPerBox > 0
                      ? ('预填 ¥' + num(t.palletPerBox, 0) + '/40HQ（加板材后按柜计总）')
                      : '当前免收钢托盘包装费（可填 ¥4,500/40HQ）')) +
                '</div>' +
              '</div>' +
            '</div>' +
          '</div>' +

          '<div class="table-wrap"><table class="table qt-lines-table">' +
            '<thead><tr><th>版型与规格</th><th>镀层 / 涂层</th><th class="num">面积(㎡)</th><th class="num">成本(CNY)</th><th class="num">对外单价(' + esc(q.currency) + ')</th><th class="num">实际毛利</th><th class="num">总重(kg)</th><th class="num">小计(' + esc(q.currency) + ')</th><th></th></tr></thead><tbody>' +
            (q.items.length ? q.items.map((it, idx) => {
              const fx = Math.max(0.01, +q.fx_rate || 7.1);
              const saleCny = (+it.unit_price_fx || 0) * fx;
              const mVal = it.actual_margin !== undefined ? +it.actual_margin : (saleCny > 0 ? (saleCny - (+it.unit_cost_cny || 0)) / saleCny : 0);
              const mCls = marginBadgeClass(mVal);
              const mPct = (mVal * 100).toFixed(1) + '%';
              const isBulkCode = /^(SMALL-ORDER-FEE|STEEL-|CLAD-|OPEN-)/.test(it.profile_code || '');
              const pMatch = st.profiles.find((x) => x.code === it.profile_code);
              const coatText = isBulkCode ? '—' : (it.coating_spec || (it.params && it.params.coating_spec) || (st.substrateCode + ' · PE'));
              const coatSur = +(it.coating_surcharge_ton || (it.params && it.params.coating_surcharge_ton) || 0);
              const miniCad = (st.includeCadInQuote && !isBulkCode)
                ? '<div class="qt-line-cad" style="width:76px;height:40px">' +
                  (pMatch && pMatch.render_image
                    ? '<img class="v7-pf-3d-img" loading="lazy" src="/api/quote/render?file=' + encodeURIComponent(pMatch.render_image) + '" alt="' + esc(it.profile_name) + '">'
                    : (window.TDPanel3D
                      ? '<img class="v7-pf-3d-img" data-3d-code="' + esc(it.profile_code) + '" data-3d-name="' + esc(it.profile_name) + '" data-3d-kind="' + esc(it.panel_kind || 'single') + '" alt="' + esc(it.profile_name) + '">'
                      : (window.tdBuildProfileSvg ? window.tdBuildProfileSvg(it.profile_code, true) : ''))) +
                  '</div>' : '';
              return '<tr><td><div style="display:flex;align-items:center;gap:6px">' + miniCad +
                '<div class="qt-line-spec"><b>' + esc(it.profile_name) + '</b><div class="cell-sub">' + esc(it.spec_summary) + '</div></div></div></td>' +
                '<td class="qt-coat-cell"><div class="qt-coat-wrap"><span class="tag blue">' + esc(coatText) + '</span>' + (Math.abs(coatSur) >= 0.01 ? '<span class="tag ' + (coatSur > 0 ? 'orange' : 'green') + '">' + (coatSur > 0 ? '+¥' : '-¥') + num(Math.abs(coatSur), 0) + '/t</span>' : '') +
                  (q.currency !== 'CNY' && it.formula_code !== 'manual_fee'
                    ? (function () {
                        const rr = Math.round(resolveItemRebateRate(it, q) * 100);
                        return '<button type="button" class="qt-rebate-chip' + (rr > 0 ? ' has-rebate' : ' no-rebate') + '" data-rebate-cycle="' + idx + '" title="点击切换本行出口退税率（13% → 9% → 0% 不退税）">' + (rr > 0 ? ('退' + rr + '%') : '不退税') + '</button>';
                      })()
                    : '') +
                  '</div></td>' +
                '<td class="num"><input type="number" step="1" class="input qt-line-qty" data-idx="' + idx + '" value="' + esc(it.qty_sqm) + '" style="width:62px;height:30px;padding:0 6px"></td>' +
                '<td class="num">' + num(it.unit_cost_cny) + '</td>' +
                '<td class="num"><input type="number" step="0.01" class="input qt-line-fx" data-idx="' + idx + '" value="' + esc(it.unit_price_fx) + '" style="width:68px;height:30px;padding:0 6px"></td>' +
                '<td class="num">' + ((it.formula_code !== 'manual_fee' && (+it.unit_cost_cny || 0) > 0)
                  ? '<div class="qt-line-margin-wrap m-' + mCls + '"><input type="number" step="0.5" min="-50" max="95" class="input qt-line-margin" data-idx="' + idx + '" value="' + (mVal * 100).toFixed(1) + '" aria-label="调整本行毛利率"><span>%</span></div>'
                  : '<span class="qt-margin-badge neutral">—</span>') + '</td>' +
                '<td class="num">' + num(it.total_weight_kg, 0) + '</td>' +
                '<td class="num"><b>' + num(it.subtotal_fx) + '</b></td>' +
                '<td><button type="button" class="btn btn-sm btn-danger" data-del-line="' + idx + '">删</button></td></tr>';
            }).join('') : '<tr><td colspan="9" class="empty">请在上方「多规格实时报价矩阵」中点击任意价格卡片加入报价单</td></tr>') +
          '</tbody></table></div>' +

          (function () {
            const tax = calcQuoteTaxRebate(q);
            const tc = ensureTaxCfg(q);
            const taxBar = q.currency === 'CNY'
              ? '<div class="qt-tax-bar is-domestic"><span class="hint">当前为人民币内销含税报价（CNY），不计出口退税。切换到 USD / EUR 等外币后自动启用出口退税与双口径毛利核算。</span></div>'
              : '<div class="qt-tax-bar">' +
                  '<div class="qt-tax-row">' +
                    '<label class="qt-tax-check"><input type="checkbox" id="qtTaxEnabled"' + (tc.enabled ? ' checked' : '') + '><b>启用出口退税核算</b></label>' +
                    '<select class="select qt-tax-sel" id="qtTaxEnt" aria-label="企业退税口径"' + (tc.enabled ? '' : ' disabled') + '>' +
                      '<option value="trade"' + (tc.enterprise_type !== 'factory' ? ' selected' : '') + '>外贸企业 · 免退税</option>' +
                      '<option value="factory"' + (tc.enterprise_type === 'factory' ? ' selected' : '') + '>生产企业 · 免抵退</option>' +
                    '</select>' +
                    '<select class="select qt-tax-sel" id="qtTaxMode" aria-label="退税率方案"' + (tc.enabled ? '' : ' disabled') + '>' +
                      '<option value="auto"' + (tc.rate_mode === 'auto' ? ' selected' : '') + '>按板型智能匹配 (夹芯13%/单板0%)</option>' +
                      '<option value="13"' + (tc.rate_mode === '13' ? ' selected' : '') + '>全部 13%</option>' +
                      '<option value="9"' + (tc.rate_mode === '9' ? ' selected' : '') + '>全部 9%</option>' +
                      '<option value="0"' + (tc.rate_mode === '0' ? ' selected' : '') + '>全部 0% (不退税)</option>' +
                    '</select>' +
                    '<select class="select qt-tax-sel-sm" id="qtTaxVat" aria-label="增值税率"' + (tc.enabled ? '' : ' disabled') + '>' +
                      '<option value="0.13"' + (Math.abs((+tc.vat_rate || 0.13) - 0.13) < 0.005 ? ' selected' : '') + '>VAT 13%</option>' +
                      '<option value="0.09"' + (Math.abs((+tc.vat_rate || 0.13) - 0.09) < 0.005 ? ' selected' : '') + '>VAT 9%</option>' +
                    '</select>' +
                    '<label class="qt-tax-check" title="勾选后将退税收益折入对外单价（降低外币报价抢单，同时守住含退税毛利红线）"><input type="checkbox" id="qtTaxPass"' + (tc.pass_to_price ? ' checked' : '') + (tc.enabled ? '' : ' disabled') + '><span>退税让利计入报价</span></label>' +
                  '</div>' +
                '</div>';
            const sumCards = tax.enabled
              ? '<div class="stat-grid qt-sum-grid qt-sum-grid-5" style="margin-top:12px">' +
                  '<div class="stat"><div class="k">板材总面积</div><div class="v">' + num(t.itemsSqm, 0) + '<small>㎡</small></div><div class="s">总重 ' + num(t.itemsWt / 1000, 2) + ' 吨</div></div>' +
                  '<div class="stat"><div class="k">不含退税毛利</div><div class="v">' + num(tax.marginNoRebatePct, 1) + '<small>%</small></div><div class="s">¥' + num(tax.profitNoRebateCny, 0) + (tax.vatAndSurchargeCny > 0 ? (' · 含税负 ¥' + num(tax.vatAndSurchargeCny, 0)) : '') + '</div></div>' +
                  '<div class="stat ok"><div class="k">预计出口退税</div><div class="v">¥' + num(tax.rebateTotalCny, 0) + '</div><div class="s">占货值 ' + num(tax.rebatePct, 1) + '% · ' + (tax.enterpriseType === 'factory' ? '免抵退' : '免退税') + '</div></div>' +
                  '<div class="stat ' + (tax.marginWithRebatePct < 10 ? 'warn' : 'ok') + '"><div class="k">含退税财务毛利</div><div class="v">' + num(tax.marginWithRebatePct, 1) + '<small>%</small></div><div class="s">总毛利 ¥' + num(tax.profitWithRebateCny, 0) + '</div></div>' +
                  '<div class="stat warn"><div class="k">对外总报价 (' + esc(q.currency) + ')</div><div class="v">' + num(t.totalFx, 2) + '<small>' + esc(q.currency) + '</small></div><div class="s">' + esc(q.incoterm) + ' · ' + esc(q.valid_days) + '天有效</div></div>' +
                '</div>'
              : '<div class="stat-grid qt-sum-grid" style="margin-top:12px">' +
                  '<div class="stat"><div class="k">板材总面积</div><div class="v">' + num(t.itemsSqm, 0) + '<small>㎡</small></div><div class="s">总重 ' + num(t.itemsWt / 1000, 2) + ' 吨</div></div>' +
                  '<div class="stat"><div class="k">整单综合毛利</div><div class="v">' + num(t.blendedMargin * 100, 1) + '<small>%</small></div><div class="s">成本 ¥' + num(t.itemsCostCny, 0) + ' · 安装 $' + num(q.install_fee_usd, 0) + '</div></div>' +
                  '<div class="stat"><div class="k">总报价 (CNY)</div><div class="v">¥' + num(t.totalCny, 0) + '</div><div class="s">含包装/海运/安装</div></div>' +
                  '<div class="stat warn"><div class="k">对外总报价 (' + esc(q.currency) + ')</div><div class="v">' + num(t.totalFx, 2) + '<small>' + esc(q.currency) + '</small></div><div class="s">' + esc(q.incoterm) + ' · ' + esc(q.valid_days) + '天有效</div></div>' +
                '</div>';
            return taxBar + sumCards;
          })() +
          apNotice +
          '<div class="form-actions" style="margin-top:14px">' +
            '<button type="button" class="btn btn-primary" id="btnQtSave">保存报价单</button>' +
            '<button type="button" class="btn" id="btnQtFormalPreview"' + ((!q.items.length || isSalesLocked) ? ' disabled' : '') + '>预览正式报价单 (含板型图 / 打印 PDF)</button>' +
            '<button type="button" class="btn" id="btnQtExportXlsx"' + ((!q.items.length || isSalesLocked) ? ' disabled' : '') + '>导出可编辑 Excel (.xlsx)</button>' +
            '<button type="button" class="btn" id="btnQtCopyEn"' + ((!q.items.length || isSalesLocked) ? ' disabled' : '') + '>复制英文简报 (WhatsApp/邮件)</button>' +
            '<button type="button" class="btn" id="btnQtContractDocx"' + (isSalesLocked ? ' disabled' : '') + '>生成法务外贸合同 (Word)</button>' +
            '<button type="button" class="btn" id="btnQtToPack"' + (q.items.length ? '' : ' disabled') + '>发送到装箱模块 →</button>' +
          '</div>' +
        '</div>' +
      '</div>' +
    '</div>';
  }

  function openFormalQuotePreview() {
    syncQuoteFreight(st.quote);
    if (window.tdOpenFormalQuotation) {
      return window.tdOpenFormalQuotation(st.quote, {
        includeDrawings: st.includeCadInQuote,
        includePackingRow: (+st.quote.pallet_per_box || 0) > 0,
        packFeeCny: +st.quote.pallet_per_box || 0,
        profiles: st.profiles,
        copyBrief: copyEnglishBrief,
      });
    }
    toast('报价单模板加载中，请刷新后重试', true);
  }

  async function copyEnglishBrief() {
    const q = st.quote;
    const t = quoteTotals();
    if (!q.items.length) return toast('请先添加至少一项报价明细', true);
    const est40hq = t.freightContainers || t.est40hq || Math.max(1, Math.ceil(t.itemsWt / 20000));
    const lines = [
      'Dear ' + (q.customer_name || 'Partner') + ',',
      'Please find below our quotation (' + (q.quote_no || 'Offer') + ') for ' + (q.title || 'steel cladding & panels') + ':',
      'Trade Term: ' + q.incoterm + ' ' + q.port + ' | Currency: ' + q.currency + ' | Validity: ' + q.valid_days + ' days',
      '',
    ];
    q.items.forEach((it, idx) => {
      lines.push((idx + 1) + '. ' + it.profile_name + ' (' + it.spec_summary + ') — ' + num(it.qty_sqm, 0) + ' sqm @ ' + q.currency + ' ' + num(it.unit_price_fx, 2) + '/sqm = ' + q.currency + ' ' + num(it.subtotal_fx, 2));
    });
    lines.push('');
    lines.push('Total Weight: ' + num(t.itemsWt / 1000, 2) + ' MT (Est. ' + est40hq + ' x 40HQ container)');
    if (t.freightPerBox > 0 && t.freightContainers > 0) {
      lines.push('Ocean Freight: ' + q.currency + ' ' + num(t.freightPerBox, 2) + ' / 40HQ x ' + t.freightContainers + ' = ' + q.currency + ' ' + num(t.freightTotal, 2));
    } else if (t.freightTotal > 0) {
      lines.push('Ocean Freight: ' + q.currency + ' ' + num(t.freightTotal, 2));
    }
    if (t.palletTotal > 0) {
      lines.push('Steel Pallet Packing: CNY ' + num(t.palletPerBox, 0) + ' / 40HQ x ' + t.palletContainers + ' = CNY ' + num(t.palletTotal, 0));
    }
    if (+q.install_fee_usd > 0) lines.push('Installation Supervision: USD ' + num(q.install_fee_usd, 2));
    lines.push('Grand Total: ' + q.currency + ' ' + num(t.totalFx, 2));
    lines.push('Best regards, Duowei Union Group');
    const txt = lines.join('\n');
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await Promise.race([
          navigator.clipboard.writeText(txt),
          new Promise((_, rej) => setTimeout(() => rej(new Error('timeout')), 500)),
        ]);
      } else {
        throw new Error('no-clipboard');
      }
      toast('已复制英文报价简报到剪贴板，可直接发 WhatsApp 或邮件');
    } catch (err) {
      try {
        const ta = document.createElement('textarea');
        ta.value = txt;
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
        document.body.appendChild(ta);
        ta.select();
        document.execCommand('copy');
        ta.remove();
      } catch (e2) {}
      toast('已复制英文报价简报到剪贴板，可直接发 WhatsApp 或邮件');
    }
  }

  function renderFormulas() {
    const f = st.formulas.find((x) => x.code === st.editFormulaCode) || st.formulas[0];
    if (!f) return '<div class="panel"><div class="empty">暂无公式</div></div>';
    return '<div class="qt-formula-layout">' +
      '<div class="panel">' +
        '<div class="panel-head"><h2>公式库 (' + st.formulas.length + ')</h2><button type="button" class="btn btn-sm btn-primary" id="btnFmNew">+ 新建</button></div>' +
        '<div class="qt-fl-list">' +
          st.formulas.map((x) =>
            '<button type="button" class="qt-fl-item' + (x.code === f.code ? ' on' : '') + '" data-fm-pick="' + esc(x.code) + '">' +
              '<b>' + esc(x.name) + '</b><span>' + esc(x.category) + ' · ' + esc(x.output_unit) + ' (' + esc(x.code) + ')</span>' +
            '</button>'
          ).join('') +
        '</div>' +
        '<div class="form-actions" style="margin-top:12px"><button type="button" class="btn btn-sm" id="btnFmReset">恢复内置标准公式</button></div>' +
      '</div>' +

      '<div class="panel">' +
        '<div class="panel-head"><h2>公式可视化编辑器与安全沙盒</h2><span class="hint">后续上传新报价表格后可在此增改或扩展字段</span></div>' +
        '<form id="fmEditForm" class="form">' +
          '<input type="hidden" name="id" value="' + esc(f.id || 0) + '">' +
          '<div class="form-row">' +
            '<label class="field"><span>公式编码 (唯一标识)</span><input class="input" name="code" value="' + esc(f.code) + '" required></label>' +
            '<label class="field"><span>公式名称</span><input class="input" name="name" value="' + esc(f.name) + '" required></label>' +
          '</div>' +
          '<div class="form-row">' +
            '<label class="field"><span>分类</span><input class="input" name="category" value="' + esc(f.category) + '"></label>' +
            '<label class="field"><span>输出单位</span><input class="input" name="output_unit" value="' + esc(f.output_unit) + '"></label>' +
          '</div>' +
          '<label class="field"><span>业务说明</span><input class="input" name="description" value="' + esc(f.description || '') + '"></label>' +
          '<label class="field"><span>主计价表达式（支持 + - * /、IF、OR、AND、ROUND、LOOKUP）</span><textarea class="input textarea v7-code-area" name="expr" rows="3" required>' + esc(f.expr) + '</textarea></label>' +
          '<label class="field"><span>单重公式表达式 (kg/㎡)</span><input class="input v7-code-area" name="weight_expr" value="' + esc(f.weight_expr || '0') + '"></label>' +
          '<div class="form-row">' +
            '<label class="field"><span>变量定义清单 (JSON)</span><textarea class="input textarea v7-code-area" name="vars_json" rows="6">' + esc(JSON.stringify(f.vars || [], null, 2)) + '</textarea></label>' +
            '<label class="field"><span>厚度/阶梯查表配置 (JSON)</span><textarea class="input textarea v7-code-area" name="lookups_json" rows="6">' + esc(JSON.stringify(f.lookups || {}, null, 2)) + '</textarea></label>' +
          '</div>' +
          '<div class="form-actions">' +
            '<button type="button" class="btn" id="btnFmTest">沙盒试算验证</button>' +
            '<button type="submit" class="btn btn-primary">保存公式配置</button>' +
            (f.is_builtin ? '' : '<button type="button" class="btn btn-danger" id="btnFmDel" data-id="' + f.id + '">删除公式</button>') +
          '</div>' +
        '</form>' +
        (st.sandboxOut ? (
          '<div class="qt-result-hero" style="margin-top:14px">' +
            '<div class="qt-kpi hi"><span>试算单价</span><b>' + num(st.sandboxOut.unit_cost_cny) + ' ' + esc(st.sandboxOut.output_unit) + '</b></div>' +
            '<div class="qt-kpi"><span>单重核算</span><b>' + num(st.sandboxOut.weight_kg_m2) + ' kg/㎡</b></div>' +
            '<div class="qt-kpi"><span>校验状态</span><b>通过</b></div>' +
          '</div>'
        ) : '') +
      '</div>' +
    '</div>';
  }

  function renderProfiles() {
    const ov = st.overview || { categories: [] };
    const list = st.profiles.filter((p) => {
      if (st.profCat && p.category !== st.profCat) return false;
      if (st.profQ) {
        const q = st.profQ.toLowerCase();
        return (p.code + ' ' + p.name + ' ' + p.material + ' ' + p.process_note).toLowerCase().includes(q);
      }
      return true;
    });

    return '<div class="panel">' +
      '<div class="panel-head">' +
        '<div><h2>板材版型库管理 <span class="hint">已收录 ' + st.profiles.length + ' 款版型，支持后续表格一键导入扩展</span></h2></div>' +
        '<div class="head-actions">' +
          '<button type="button" class="btn btn-sm" id="btnOpenManual">查阅 2026 板型手册 (' + (st.manual.total_pages || 100) + '页)</button>' +
          '<button type="button" class="btn btn-sm' + (st.profFloat3d ? ' btn-primary' : '') + '" id="btnProfFloat3d">' + (st.profFloat3d ? '3D 悬浮展厅：开' : '3D 悬浮展厅：关') + '</button>' +
          '<button type="button" class="btn btn-sm" id="btnProfViewToggle">' + (st.profView === 'cards' ? '切换列表视图' : '切换截面卡片') + '</button>' +
          '<label class="btn btn-sm" style="cursor:pointer">导入版型(.xlsx/.csv)<input type="file" id="profImportFile" hidden accept=".xlsx,.csv"></label>' +
          '<a class="btn btn-sm" href="/api/quote/profiles/export.xlsx">导出 Excel</a>' +
          '<button type="button" class="btn btn-sm btn-primary" id="btnProfNew">+ 新增版型</button>' +
        '</div>' +
      '</div>' +
      '<div class="v7-news-toolbar">' +
        '<div class="chips" style="margin-bottom:0">' +
          '<button type="button" class="chip' + (!st.profCat ? ' on' : '') + '" data-pcat="">全部 (' + st.profiles.length + ')</button>' +
          (ov.categories || []).map((c) => '<button type="button" class="chip' + (st.profCat === c ? ' on' : '') + '" data-pcat="' + esc(c) + '">' + esc(c) + '</button>').join('') +
        '</div>' +
        '<input type="search" class="input" id="profSearchInput" style="width:220px;height:36px" value="' + esc(st.profQ) + '" placeholder="搜版型编码 / 名称 / 材质…">' +
      '</div>' +
      (st.profView === 'cards' ? (
        '<div class="qt-profile-cards' + (st.profFloat3d ? ' v7-3d-float-on' : '') + '">' +
        list.map((p) =>
          '<div class="qt-prof-card v7-3d-showcase-card">' +
            '<div class="v7-nc-top"><span class="tag blue">' + esc(p.category) + '</span>' +
              (p.manual_code ? '<span class="tag green">26DWBXT-1 · ' + esc(p.manual_code) + '</span>' : '<span class="hint">' + esc(p.code) + '</span>') +
            '</div>' +
            '<div class="qt-prof-svg" data-prof-studio="' + esc(p.code) + '" title="移动鼠标体验 3D 视差，点击进入 3D 板型工作台">' +
              (p.render_image
                ? '<img class="v7-pf-3d-img" loading="lazy" src="/api/quote/render?file=' + encodeURIComponent(p.render_image) + '" alt="' + esc(p.name) + '">'
                : (window.TDPanel3D
                  ? '<img class="v7-pf-3d-img" data-3d-code="' + esc(p.code) + '" data-3d-name="' + esc(p.name) + '" data-3d-kind="' + esc(p.panel_kind) + '" alt="' + esc(p.name) + '">'
                  : profileSvg(p.panel_kind, p.category))) +
              '<span class="v7-3d-pill">' + (p.render_image ? '3D 展台' : '实时 3D') + '</span>' +
            '</div>' +
            '<b>' + esc(p.name) + '</b>' +
            '<div class="hint">展宽 ' + p.uncoiled_width_mm + 'mm → 有效 ' + p.effective_width_mm + 'mm · 密度 ' + p.density + '</div>' +
            '<div class="hint">厚度系列：' + esc((p.thickness_options || []).join(' / ')) + ' mm</div>' +
            '<div class="form-actions" style="margin-top:auto">' +
              '<button type="button" class="btn btn-sm btn-primary" data-prof-quote="' + esc(p.code) + '">去报价</button>' +
              '<button type="button" class="btn btn-sm" data-prof-studio="' + esc(p.code) + '">3D 板型工作台</button>' +
              (p.manual_page ? '<button type="button" class="btn btn-sm" data-prof-manual="' + p.manual_page + '">手册</button>' : '') +
              '<button type="button" class="btn btn-sm" data-prof-edit="' + p.id + '">编辑</button>' +
              (p.is_builtin ? '' : '<button type="button" class="btn btn-sm btn-danger" data-prof-del="' + p.id + '">删</button>') +
            '</div>' +
          '</div>'
        ).join('') +
        '</div>'
      ) : (
        '<div class="table-wrap"><table class="table">' +
          '<thead><tr><th>编码</th><th>版型名称</th><th>分类</th><th>材质</th><th class="num">展宽/有效(mm)</th><th class="num">默认吨价</th><th>图集/公式</th><th>操作</th></tr></thead><tbody>' +
          list.map((p) =>
            '<tr><td>' + esc(p.code) + '</td><td class="cell-main">' + esc(p.name) + '</td><td>' + esc(p.category) + '</td><td>' + esc(p.material) + '</td>' +
            '<td class="num">' + p.uncoiled_width_mm + ' / ' + p.effective_width_mm + '</td><td class="num">' + num(p.default_steel_price, 0) + '</td><td>' + esc(p.manual_code ? '26DWBXT ' + p.manual_code : p.formula_code) + '</td>' +
            '<td class="nowrap"><button type="button" class="btn btn-sm btn-primary" data-prof-quote="' + esc(p.code) + '">报价</button> ' +
            (p.manual_page ? '<button type="button" class="btn btn-sm" data-prof-manual="' + p.manual_page + '">图集</button> ' : '') +
            '<button type="button" class="btn btn-sm" data-prof-edit="' + p.id + '">编辑</button></td></tr>'
          ).join('') +
        '</tbody></table></div>'
      )) +
    '</div>';
  }

  async function ensureMaterials() {
    const qs = new URLSearchParams({ kind: st.matKind, mill: st.matMill, q: st.matQ });
    const d = await api('/api/quote/materials?' + qs.toString());
    st.materials = d.items || [];
    st.mills = d.mills || [];
  }

  function renderMaterials() {
    const coatRef = st.coatingPresets && st.coatingPresets.length ? st.coatingPresets : [
      { code: 'PE_STD', label: 'PE 普通聚酯 (20/5μm)', surcharge_by_t: { 0.4: 0, 0.5: 0, 0.6: 0, 0.7: 0, 0.8: 0 } },
      { code: 'PE_25', label: 'PE 加厚聚酯 (25/5μm)', surcharge_by_t: { 0.4: 140, 0.5: 120, 0.6: 100, 0.7: 80, 0.8: 70 } },
      { code: 'SMP', label: 'SMP 硅改性聚酯 (23-25/5-7μm)', surcharge_by_t: { 0.4: 350, 0.5: 290, 0.6: 230, 0.7: 180, 0.8: 140 } },
      { code: 'HDP', label: 'HDP 高耐候聚酯 (23-25/5-7μm)', surcharge_by_t: { 0.4: 370, 0.5: 320, 0.6: 270, 0.7: 220, 0.8: 180 } },
      { code: 'PVDF', label: 'PVDF 氟碳涂层 (23-25/5-7μm)', surcharge_by_t: { 0.4: 1450, 0.5: 1350, 0.6: 1150, 0.7: 1000, 0.8: 900 } },
    ];
    return '<div class="panel">' +
      '<div class="panel-head">' +
        '<div><h2>原料价格参考库 <span class="hint">彩涂镀锌卷 + PE/SMP/HDP/PVDF 涂层加价 (2026-10-16) · 芯材指导价</span></h2></div>' +
        '<div class="head-actions">' +
          '<button type="button" class="btn btn-sm' + (st.matKind === 'coil' ? ' btn-primary' : '') + '" data-mkind="coil">彩涂与铝镁锰卷</button>' +
          '<button type="button" class="btn btn-sm' + (st.matKind === 'core' ? ' btn-primary' : '') + '" data-mkind="core">岩棉/玻璃丝棉芯材</button>' +
          '<label class="btn btn-sm" style="cursor:pointer">导入新价表(.xlsx/.csv)<input type="file" id="matImportFile" hidden accept=".xlsx,.csv"></label>' +
          '<button type="button" class="btn btn-sm" id="btnMatNew">+ 录入价格</button>' +
        '</div>' +
      '</div>' +
      '<div class="filters">' +
        '<select class="select" id="matMillFilter"><option value="">全部钢厂 / 品牌 (' + st.mills.length + ')</option>' +
          st.mills.map((m) => '<option value="' + esc(m) + '"' + (st.matMill === m ? ' selected' : '') + '>' + esc(m) + '</option>').join('') +
        '</select>' +
        '<input type="search" class="input" id="matSearchInput" value="' + esc(st.matQ) + '" placeholder="搜规格、镀层/涂层 (AZ100, PVDF, SMP)…">' +
        '<button type="button" class="btn btn-primary" id="btnMatSearch">查询</button>' +
      '</div>' +
      (st.matKind === 'coil' ? (
        '<div class="chips" style="margin-bottom:10px">' +
          [['', '全部镀层/涂层'], ['PE', 'PE 聚酯'], ['SMP', 'SMP 硅改'], ['HDP', 'HDP 高耐候'], ['PVDF', 'PVDF 氟碳'], ['AZ100', 'AZ100'], ['AZ150', 'AZ150']].map(([k, l]) =>
            '<button type="button" class="chip' + (st.matQ === k ? ' on' : '') + '" data-mcoat="' + k + '">' + l + '</button>'
          ).join('') +
        '</div>' +
        '<div class="qt-coat-ref"><div class="sec-title">彩涂涂层体系吨价加价速查表 (元/吨 · 联动报价算价公式)</div>' +
          '<div class="table-wrap"><table class="table"><thead><tr><th>涂层体系</th><th class="num">0.4mm</th><th class="num">0.5mm</th><th class="num">0.6mm</th><th class="num">0.7mm</th><th class="num">0.8mm</th></tr></thead><tbody>' +
          coatRef.filter((r) => r.code !== 'BARE').map((r) => {
            const s = r.surcharge_by_t || {};
            return '<tr><td class="cell-main">' + esc(r.label) + '</td><td class="num">+¥' + (s['0.4'] || s[0.4] || 0) + '</td><td class="num">+¥' + (s['0.5'] || s[0.5] || 0) + '</td><td class="num">+¥' + (s['0.6'] || s[0.6] || 0) + '</td><td class="num">+¥' + (s['0.7'] || s[0.7] || 0) + '</td><td class="num">+¥' + (s['0.8'] || s[0.8] || 0) + '</td></tr>';
          }).join('') +
          '</tbody></table></div></div>' +
        '<div class="table-wrap"><table class="table">' +
          '<thead><tr><th>钢厂 / 产地</th><th>品类</th><th>规格(mm)</th><th>镀层 / 涂层体系</th><th class="num">出厂单价</th><th>加价与运费说明</th><th>日期</th></tr></thead><tbody>' +
          st.materials.slice(0, 120).map((m) =>
            '<tr><td class="cell-main">' + esc(m.mill) + '</td><td>' + esc(m.grade) + '</td><td>' + esc(m.spec) + '</td><td><span class="tag blue">' + esc(m.coating) + '</span></td>' +
            '<td class="num"><b>' + num(m.price_ton, 2) + '</b> <small>' + esc(m.unit) + '</small></td>' +
            '<td class="cell-sub" title="' + esc(m.notes) + '">' + esc(cut(m.notes, 60)) + '</td><td class="nowrap">' + esc(m.effective_date) + '</td></tr>'
          ).join('') +
        '</tbody></table></div>'
      ) : (
        '<div class="table-wrap"><table class="table">' +
          '<thead><tr><th>档次类别</th><th>品牌/供应商</th><th>容重 (kg/m3)</th><th class="num">50mm 含损耗价</th><th class="num">60mm及以上含损耗</th><th>说明</th></tr></thead><tbody>' +
          st.materials.map((m) =>
            '<tr><td>' + esc(m.grade) + '</td><td class="cell-main">' + esc(m.mill) + '</td><td>' + esc(m.density) + '</td>' +
            '<td class="num">' + (m.price_50mm ? '<b>¥' + num(m.price_50mm, 0) + '</b>' : '—') + '</td>' +
            '<td class="num">' + (m.price_60plus ? '<b>¥' + num(m.price_60plus, 0) + '</b>' : '—') + '</td>' +
            '<td>' + esc(m.notes) + '</td></tr>'
          ).join('') +
        '</tbody></table></div>'
      )) +
    '</div>';
  }

  function showQtDrawer(wide) {
    $('drawer').classList.toggle('v7-drawer-wide', !!wide);
    $('drawer').classList.add('show');
    $('drawerMask').classList.add('show');
    document.body.classList.add('drawer-overlay');
  }

  function openProfileDrawer(prof) {
    const p = prof || {
      id: 0, code: '', name: '', category: '墙面板', panel_kind: 'single', material: '彩钢板',
      density: 7.85, uncoiled_width_mm: 1000, effective_width_mm: 840, thickness_options: [0.5, 0.6, 0.7],
      default_thickness: 0.5, default_steel_price: 6500, default_process_fee: 1.7,
      formula_code: 'single_sheet_std', pack_rule_code: 'single_weight_20t', process_note: '',
    };
    $('drawerTitle').textContent = p.id ? '编辑版型：' + p.code : '新增板材版型';
    $('drawerFoot').hidden = true;
    $('drawerBody').innerHTML = '<form id="profDrawerForm" class="form">' +
      '<input type="hidden" name="id" value="' + esc(p.id) + '">' +
      '<div class="form-row"><label class="field"><span>版型编码</span><input class="input" name="code" value="' + esc(p.code) + '" required></label>' +
      '<label class="field"><span>版型名称</span><input class="input" name="name" value="' + esc(p.name) + '" required></label></div>' +
      '<div class="form-row"><label class="field"><span>业务分类</span><input class="input" name="category" value="' + esc(p.category) + '"></label>' +
      '<label class="field"><span>板材大类</span><select class="select" name="panel_kind"><option value="single"' + (p.panel_kind === 'single' ? ' selected' : '') + '>单板</option><option value="sandwich"' + (p.panel_kind === 'sandwich' ? ' selected' : '') + '>夹芯复合板</option><option value="curtain"' + (p.panel_kind === 'curtain' ? ' selected' : '') + '>幕墙/特殊板</option><option value="truss"' + (p.panel_kind === 'truss' ? ' selected' : '') + '>钢筋桁架楼承板</option></select></label></div>' +
      '<div class="form-row"><label class="field"><span>材质名称</span><input class="input" name="material" value="' + esc(p.material) + '"></label>' +
      '<label class="field"><span>密度 (g/cm3 或 kg/m3)</span><input type="number" step="0.01" class="input" name="density" value="' + esc(p.density) + '"></label></div>' +
      '<div class="form-row"><label class="field"><span>展宽 (mm)</span><input type="number" step="1" class="input" name="uncoiled_width_mm" value="' + esc(p.uncoiled_width_mm) + '"></label>' +
      '<label class="field"><span>有效宽度 (mm)</span><input type="number" step="1" class="input" name="effective_width_mm" value="' + esc(p.effective_width_mm) + '"></label></div>' +
      '<div class="form-row"><label class="field"><span>默认厚度 (mm)</span><input type="number" step="0.05" class="input" name="default_thickness" value="' + esc(p.default_thickness) + '"></label>' +
      '<label class="field"><span>可选厚度(逗号分隔)</span><input class="input" name="thickness_options" value="' + esc((p.thickness_options || []).join(', ')) + '"></label></div>' +
      '<div class="form-row"><label class="field"><span>默认钢价 (元/t)</span><input type="number" step="10" class="input" name="default_steel_price" value="' + esc(p.default_steel_price) + '"></label>' +
      '<label class="field"><span>加工费 (元/m)</span><input type="number" step="0.1" class="input" name="default_process_fee" value="' + esc(p.default_process_fee) + '"></label></div>' +
      '<div class="form-row"><label class="field"><span>关联报价公式</span><select class="select" name="formula_code">' + st.formulas.map((fm) => '<option value="' + esc(fm.code) + '"' + (p.formula_code === fm.code ? ' selected' : '') + '>' + esc(fm.name) + '</option>').join('') + '</select></label>' +
      '<label class="field"><span>装箱口径</span><select class="select" name="pack_rule_code"><option value="single_weight_20t">单板20t限重</option><option value="single_fixed_2200">单板2200㎡体积限</option><option value="sandwich_wall">夹芯墙板(钢托盘)</option><option value="sandwich_roof">夹芯屋面42mm瓦楞</option></select></label></div>' +
      '<label class="field"><span>工艺备注</span><input class="input" name="process_note" value="' + esc(p.process_note || '') + '"></label>' +
      '<div class="form-actions"><button type="submit" class="btn btn-primary">保存版型</button></div></form>';
    $('drawer').classList.remove('v7-drawer-wide');
    $('drawer').classList.add('show'); $('drawerMask').classList.add('show'); document.body.classList.add('drawer-overlay');
    $('profDrawerForm').onsubmit = async (e) => {
      e.preventDefault();
      const body = Object.fromEntries(new FormData(e.target).entries());
      const r = await api('/api/quote/profile/save', body);
      toast(r.message, !r.ok);
      if (r.ok) {
        closeDrawer();
        await ensureData(true);
        render();
        if (window.tdRefreshProfilesHub) window.tdRefreshProfilesHub();
      }
    };
  }

  function openInstallFeeDrawer() {
    const m = Object.assign({ people: 1, days: 30, fx_rate: st.quote.fx_rate || 6.7, margin: st.quote.target_margin || 0.14, flight: 12000, visa: 2000, insurance: 3000, hotel_night: 700, meals_day: 200, transport_day: 160, telecom_day: 10, salary_day: 800 }, st.quote.install_meta || {});
    $('drawerTitle').textContent = '海外安装指导费核算（参考津巴布韦模板）';
    $('drawerFoot').hidden = true;
    $('drawerBody').innerHTML = '<form id="instForm" class="form">' +
      '<div class="qt-var-grid">' +
      [['people', '指导人数(人)'], ['days', '现场天数(天)'], ['fx_rate', '汇率 CNY/USD'], ['margin', '毛利率(0.14=14%)'],
       ['flight', '往返机票(元/人)'], ['visa', '签证费(元/人)'], ['insurance', '境外保险(元/人)'], ['hotel_night', '酒店(元/晚)'],
       ['meals_day', '三餐(元/天)'], ['transport_day', '当地交通(元/天)'], ['telecom_day', '通信(元/天)'], ['salary_day', '人员工资(元/天)']]
      .map(([k, lbl]) => '<label class="field"><span>' + lbl + '</span><input type="number" step="any" class="input" name="' + k + '" value="' + esc(m[k]) + '"></label>').join('') +
      '</div><div id="instPreview" style="margin:12px 0"></div>' +
      '<div class="form-actions"><button type="button" class="btn" id="btnInstCalc">核算费用</button><button type="submit" class="btn btn-primary">应用到当前报价单</button></div></form>';
    $('drawer').classList.remove('v7-drawer-wide');
    $('drawer').classList.add('show'); $('drawerMask').classList.add('show'); document.body.classList.add('drawer-overlay');

    let lastInst = null;
    const calcInst = async () => {
      const body = Object.fromEntries(new FormData($('instForm')).entries());
      const r = await api('/api/quote/install-fee', body);
      lastInst = { r, body };
      $('instPreview').innerHTML = '<div class="qt-result-hero">' +
        '<div class="qt-kpi"><span>一次性费用</span><b>$' + num(r.one_time_quote_usd, 0) + '</b></div>' +
        '<div class="qt-kpi"><span>人天报价单价</span><b>$' + num(r.daily_rate_usd, 0) + '/天</b></div>' +
        '<div class="qt-kpi hi"><span>指导费总报价</span><b>$' + num(r.total_quote_usd, 0) + '</b></div>' +
      '</div><div class="hint">总成本 ¥' + num(r.total_cost_cny, 0) + ' · 实际毛利 ' + num(r.actual_margin * 100, 1) + '%</div>';
    };
    calcInst();
    $('btnInstCalc').onclick = calcInst;
    $('instForm').onsubmit = async (e) => {
      e.preventDefault();
      await calcInst();
      if (!lastInst) return;
      st.quote.install_fee_usd = lastInst.r.total_quote_usd;
      st.quote.install_meta = lastInst.body;
      closeDrawer();
      toast('已更新安装指导费 USD ' + num(st.quote.install_fee_usd, 0));
      render();
    };
  }

  async function openMatPickerDrawer() {
    await ensureMaterials();
    $('drawerTitle').textContent = '选择彩涂/芯材参考价填入算价器';
    $('drawerFoot').hidden = true;
    $('drawerBody').innerHTML = '<div class="hint" style="margin-bottom:10px">点击任意一条即可将其吨价/立方单价填入左侧快速算价器：</div>' +
      '<div class="table-wrap"><table class="table"><thead><tr><th>钢厂/品牌</th><th>规格</th><th>镀层/容重</th><th class="num">价格</th><th></th></tr></thead><tbody>' +
      st.materials.slice(0, 60).map((m) => {
        const val = m.kind === 'coil' ? m.price_ton : (m.price_50mm || m.price_60plus);
        return '<tr><td>' + esc(m.mill) + '</td><td>' + esc(m.spec) + '</td><td>' + esc(m.coating || m.density) + '</td><td class="num">' + num(val, 0) + '</td>' +
          '<td><button type="button" class="btn btn-sm btn-primary" data-apply-mat="' + val + '" data-mk="' + esc(m.kind) + '">填入</button></td></tr>';
      }).join('') + '</tbody></table></div>';
    $('drawer').classList.remove('v7-drawer-wide');
    $('drawer').classList.add('show'); $('drawerMask').classList.add('show'); document.body.classList.add('drawer-overlay');
    $('drawerBody').onclick = (e) => {
      const b = e.target.closest('[data-apply-mat]');
      if (!b) return;
      const v = +b.dataset.applyMat;
      if (b.dataset.mk === 'core') st.varOverrides.core_p = v;
      else {
        if ('steel_price' in st.varOverrides || (currentFormula() && currentFormula().code === 'single_sheet_std')) st.varOverrides.steel_price = v;
        else { st.varOverrides.inner_p = v; st.varOverrides.outer_p = v; }
      }
      closeDrawer();
      runCalc(true);
      toast('已填入原料价：¥' + v);
    };
  }

  function openQuoteHistoryDrawer() {
    $('drawerTitle').textContent = '历史自动报价单 (' + st.quotes.length + ')';
    $('drawerFoot').hidden = true;
    $('drawerBody').innerHTML = st.quotes.length ? st.quotes.map((q) =>
      '<div class="cp-row" style="padding:12px;border-radius:var(--rad-2);background:var(--panel);margin-bottom:8px;display:flex;justify-content:space-between;align-items:center">' +
        '<div><b>' + esc(q.quote_no) + ' · ' + esc(q.title || q.customer_name || '未命名') + '</b>' +
        '<div class="hint">' + esc(q.incoterm) + ' · ' + esc(q.currency) + ' ' + num(q.total_fx) + ' · ' + esc((q.updated_at || '').slice(0, 16)) + '</div></div>' +
        '<div class="head-actions"><button type="button" class="btn btn-sm btn-primary" data-qload="' + q.id + '">打开</button>' +
        '<button type="button" class="btn btn-sm btn-danger" data-qdel="' + q.id + '">删</button></div>' +
      '</div>'
    ).join('') : '<div class="td-empty"><b>还没有保存的报价单</b>做好明细后点「保存报价单」即可在此反复调用。</div>';
    $('drawer').classList.remove('v7-drawer-wide');
    $('drawer').classList.add('show'); $('drawerMask').classList.add('show'); document.body.classList.add('drawer-overlay');
    $('drawerBody').onclick = async (e) => {
      const ld = e.target.closest('[data-qload]');
      if (ld) {
        const d = await api('/api/quote/detail?id=' + ld.dataset.qload);
        if (d.ok) {
          st.quote = Object.assign({}, d.quotation, { items: d.items || [] });
          hydrateQuoteFreight(st.quote);
          st.fxUserEdited = true;
          closeDrawer(); render();
        }
        return;
      }
      const dl = e.target.closest('[data-qdel]');
      if (dl) {
        await api('/api/quote/delete', { id: +dl.dataset.qdel });
        await ensureData(true); openQuoteHistoryDrawer();
      }
    };
  }

  async function openManualDrawer(initialPage) {
    if (!st.manual.loaded) {
      const cat = await api('/api/quote/manual/catalog');
      if (!cat || !cat.ok) return toast('加载版型手册目录失败', true);
      st.manual.loaded = true;
      st.manual.available = !!cat.available;
      st.manual.total_pages = cat.total_pages || 88;
      st.manual.revisions_2025 = cat.revisions_2025 || [];
      st.manual.units = cat.units || [];
    }
    if (initialPage) {
      st.manual.page = Math.max(1, Math.min(st.manual.total_pages, +initialPage || 1));
      st.manual.rot = 0;
    }
    const m = st.manual;
    $('drawerTitle').textContent = '多维金属围护系统板型手册 · 26DWBXT-1 (共' + m.total_pages + '页)';
    $('drawerFoot').hidden = true;

    const renderManual = () => {
      const q = (m.q || '').trim().toLowerCase();
      const tocHtml = (m.units || []).map((u) => {
        const items = (u.items || []).filter((it) => !q || (it.code + ' ' + it.name + ' ' + (it.factory || '')).toLowerCase().includes(q));
        if (!items.length) return '';
        return '<div class="v7-manual-unit">' + esc(u.unit) + ' · ' + esc(u.title) + '</div>' +
          items.map((it) =>
            '<button type="button" class="v7-manual-toc-btn' + (m.page === it.page ? ' on' : '') + '" data-mpage="' + it.page + '">' +
              '<span><b>' + esc(it.code) + '</b> ' + esc(it.name) + '</span><small>p.' + it.page + '</small>' +
            '</button>'
          ).join('');
      }).join('');
      const imgUrl = '/api/quote/manual/page?page=' + m.page + '&rot=' + m.rot;
      $('drawerBody').innerHTML =
        '<div class="v7-manual-shell">' +
          '<div class="v7-manual-rail">' +
            '<input type="search" class="input" id="mnSearchInp" value="' + esc(m.q) + '" placeholder="搜图集编码或名称 (如 DR600, 1-15)…">' +
            '<details class="v7-manual-rev"><summary>2026版手册修订核心要点</summary><ul>' +
              (m.revisions_2025 || []).map((r) => '<li>' + esc(r) + '</li>').join('') +
            '</ul></details>' +
            (tocHtml || '<div class="hint">无匹配图集章节</div>') +
          '</div>' +
          '<div class="v7-manual-stage">' +
            '<div class="v7-manual-bar">' +
              '<div class="head-actions">' +
                '<button type="button" class="btn btn-sm" id="btnMnPrev"' + (m.page <= 1 ? ' disabled' : '') + '>上一页</button>' +
                '<span class="hint">第</span><input type="number" min="1" max="' + m.total_pages + '" class="input" id="mnPageInp" style="width:72px;height:32px" value="' + m.page + '"><span class="hint">/ ' + m.total_pages + ' 页</span>' +
                '<button type="button" class="btn btn-sm" id="btnMnNext"' + (m.page >= m.total_pages ? ' disabled' : '') + '>下一页</button>' +
              '</div>' +
              '<div class="head-actions">' +
                '<button type="button" class="btn btn-sm" id="btnMnRot">旋转 90°</button>' +
                '<button type="button" class="btn btn-sm" id="btnMnZoom">' + (m.zoom ? '适应窗口' : '放大查看') + '</button>' +
                '<a class="btn btn-sm btn-primary" href="/api/quote/manual/pdf?download=1">下载完整 PDF</a>' +
              '</div>' +
            '</div>' +
            '<div class="v7-manual-img-wrap' + (m.zoom ? ' zoom' : '') + '">' +
              (m.available
                ? '<img id="mnPageImg" src="' + imgUrl + '" alt="26DWBXT-1 第' + m.page + '页">'
                : '<div class="td-empty">未找到 26DWBXT-1.pdf 资源文件</div>') +
            '</div>' +
          '</div>' +
        '</div>';

      $('mnSearchInp').oninput = (ev) => { m.q = ev.target.value; renderManual(); };
      $('mnPageInp').onchange = (ev) => { m.page = Math.max(1, Math.min(m.total_pages, +ev.target.value || 1)); m.rot = 0; renderManual(); };
      $('drawerBody').onclick = (ev) => {
        const tp = ev.target.closest('[data-mpage]');
        if (tp) { m.page = +tp.dataset.mpage; m.rot = 0; renderManual(); return; }
        if (ev.target.id === 'btnMnPrev' && m.page > 1) { m.page--; m.rot = 0; renderManual(); }
        if (ev.target.id === 'btnMnNext' && m.page < m.total_pages) { m.page++; m.rot = 0; renderManual(); }
        if (ev.target.id === 'btnMnRot') { m.rot = (m.rot + 90) % 360; renderManual(); }
        if (ev.target.id === 'btnMnZoom') { m.zoom = !m.zoom; renderManual(); }
      };
    };
    showQtDrawer(true);
    renderManual();
  }

  function openTrussToolsDrawer() {
    $('drawerTitle').textContent = '腹杆钢筋单重与直角桁架 (TN) 成本专算';
    $('drawerFoot').hidden = true;
    showQtDrawer(false);
    let mode = 'web';
    let lastTn = null;
    const renderTools = () => {
      $('drawerBody').innerHTML =
        '<div class="v7-seg-tabs" style="margin-bottom:12px">' +
          '<button type="button" class="v7-seg-btn' + (mode === 'web' ? ' on' : '') + '" data-tmode="web">腹杆钢筋单重计算</button>' +
          '<button type="button" class="v7-seg-btn' + (mode === 'tn' ? ' on' : '') + '" data-tmode="tn">直角桁架与 TN 成本分析</button>' +
        '</div>' +
        (mode === 'web' ? (
          '<form id="trWebForm" class="form">' +
            '<input type="hidden" name="mode" value="web">' +
            '<div class="qt-var-grid">' +
              '<label class="field"><span>节点间距 ls (mm)</span><input type="number" step="1" class="input" name="ls" value="200"></label>' +
              '<label class="field"><span>下保护层 c (mm)</span><input type="number" step="1" class="input" name="c_bot" value="15"></label>' +
              '<label class="field"><span>桁架高度 ht (mm)</span><input type="number" step="1" class="input" name="ht" value="80"></label>' +
              '<label class="field"><span>腹杆直径 Dc (mm)</span><input type="number" step="0.1" class="input" name="dc" value="4"></label>' +
            '</div>' +
            '<div id="trToolOut" style="margin:12px 0"></div>' +
            '<div class="form-actions"><button type="submit" class="btn btn-primary">核算腹杆展开长与单重</button></div>' +
          '</form>'
        ) : (
          '<form id="trTnForm" class="form">' +
            '<input type="hidden" name="mode" value="tn">' +
            '<div class="qt-var-grid">' +
              '<label class="field"><span>桁架高度 ht (mm)</span><input type="number" step="1" class="input" name="ht" value="90"></label>' +
              '<label class="field"><span>上弦直径 (mm)</span><input type="number" step="1" class="input" name="d1" value="12"></label>' +
              '<label class="field"><span>下弦直径 (mm)</span><input type="number" step="1" class="input" name="d2" value="10"></label>' +
              '<label class="field"><span>腹杆直径 (mm)</span><input type="number" step="0.5" class="input" name="dc" value="4.5"></label>' +
              '<label class="field"><span>腹杆下部净距 (mm)</span><input type="number" step="1" class="input" name="net_gap" value="64"></label>' +
              '<label class="field"><span>桁架总长 (m)</span><input type="number" step="10" class="input" name="total_len_m" value="1000"></label>' +
              '<label class="field"><span>上下弦单价 (元/kg)</span><input type="number" step="0.05" class="input" name="chord_p" value="4.4"></label>' +
              '<label class="field"><span>腹杆单价 (元/kg)</span><input type="number" step="0.05" class="input" name="web_p" value="4.52"></label>' +
              '<label class="field"><span>运费 (元/m)</span><input type="number" step="0.01" class="input" name="freight_m" value="0.24"></label>' +
              '<label class="field"><span>吨报价 (元/吨)</span><input type="number" step="50" class="input" name="quote_ton" value="6000"></label>' +
            '</div>' +
            '<div id="trToolOut" style="margin:12px 0"></div>' +
            '<div class="form-actions"><button type="submit" class="btn btn-primary">测算直角桁架与毛利</button>' +
            '<button type="button" class="btn" id="btnAddTnLine">加入当前报价单</button></div>' +
          '</form>'
        ));

      const runTool = async (formEl) => {
        const body = Object.fromEntries(new FormData(formEl).entries());
        const r = await api('/api/quote/truss/web-calc', body);
        if (!r.ok) return;
        if (r.mode === 'web') {
          $('trToolOut').innerHTML = '<div class="qt-result-hero">' +
            '<div class="qt-kpi"><span>单根长度 AF / FG</span><b>' + r.fg_mm + ' mm</b></div>' +
            '<div class="qt-kpi"><span>每米桁架腹杆重</span><b>' + r.wt_per_m + ' kg/m</b></div>' +
            '<div class="qt-kpi hi"><span>每平米腹杆重</span><b>' + r.wt_per_m2 + ' kg/㎡</b></div>' +
          '</div>';
        } else {
          lastTn = { r, body };
          $('trToolOut').innerHTML = '<div class="qt-result-hero">' +
            '<div class="qt-kpi"><span>每米单重 / 含税成本</span><b>' + r.truss_wt_m + ' kg/m · ¥' + r.total_cost_m + '</b></div>' +
            '<div class="qt-kpi"><span>每米报价 / 总重</span><b>¥' + r.quote_m + ' · ' + r.total_ton + ' 吨</b></div>' +
            '<div class="qt-kpi hi"><span>含税毛利率</span><b>' + r.gross_margin_pct + '%</b></div>' +
          '</div>';
        }
      };
      const fEl = $('trWebForm') || $('trTnForm');
      if (fEl) {
        runTool(fEl);
        fEl.onsubmit = (ev) => { ev.preventDefault(); runTool(fEl); };
      }
      $('drawerBody').onclick = (ev) => {
        const tb = ev.target.closest('[data-tmode]');
        if (tb) { mode = tb.dataset.tmode; renderTools(); return; }
        if (ev.target.id === 'btnAddTnLine' && lastTn) {
          const fx = Math.max(0.01, +st.quote.fx_rate || 7.1);
          const len = +lastTn.body.total_len_m || 1000;
          const upFx = Math.round((lastTn.r.quote_m / fx) * 100) / 100;
          const subCny = Math.round(lastTn.r.total_amount * 100) / 100;
          const subFx = Math.round((subCny / fx) * 100) / 100;
          st.quote.items.push({
            profile_code: 'TN-' + lastTn.body.ht,
            profile_name: '直角桁架 H' + lastTn.body.ht + 'mm',
            formula_code: 'right_angle_truss',
            panel_kind: 'truss',
            pack_rule_code: 'single_weight_20t',
            spec_summary: '配筋 ' + lastTn.body.d1 + '/' + lastTn.body.d2 + '/' + lastTn.body.dc + 'mm · 总长 ' + len + 'm',
            thickness_mm: +lastTn.body.ht || 90,
            width_mm: 600,
            length_m: 6,
            qty_sqm: len,
            unit_cost_cny: lastTn.r.total_cost_m,
            unit_price_fx: upFx,
            weight_kg_m2: lastTn.r.truss_wt_m,
            total_weight_kg: Math.round(lastTn.r.total_ton * 1000 * 100) / 100,
            subtotal_cny: subCny,
            subtotal_fx: subFx,
            params: lastTn.body,
            trace: [],
          });
          closeDrawer(); render();
          toast('已将直角桁架 TN 成本明细加入报价单');
        }
      };
    };
    renderTools();
  }

  function openContractExportDrawer() {
    const q = st.quote;
    const t = quoteTotals();
    const ov = st.overview || { customers: [] };
    const cust = (ov.customers || []).find((c) => String(c.id) === String(q.customer_id));
    let bank = { bank_name: '', swift_code: '', account_no: '' };
    try { bank = Object.assign(bank, JSON.parse(localStorage.getItem('td_duowei_bank') || '{}')); } catch (e) {}
    const defCno = q.quote_no ? 'SC-' + q.quote_no.replace(/^QT-/, '') : 'SC-2026-001';
    $('drawerTitle').textContent = '生成法务审定《外贸销售合同》 (中英双语 Word)';
    $('drawerFoot').hidden = true;
    showQtDrawer(false);
    $('drawerBody').innerHTML = '<form id="conDocxForm" class="form">' +
      '<div class="qt-warn">已套用多维法务审定 19 条中英双语合同 + 附件一《报价单》，账户变更确认邮箱固定为 sales@duowei.net.cn</div>' +
      '<div class="qt-var-grid">' +
        '<label class="field"><span>合同编号 Contract No.</span><input class="input" name="contract_no" value="' + esc(defCno) + '" required></label>' +
        '<label class="field"><span>签署地点 Signed at</span><input class="input" name="signed_at" value="Beijing"></label>' +
        '<label class="field"><span>买方名称 Buyer</span><input class="input" name="buyer_name" value="' + esc(q.customer_name || (cust && cust.company_name) || '') + '" placeholder="客户公司全称"></label>' +
        '<label class="field"><span>交货周期 (日历日)</span><input type="number" step="1" class="input" name="lead_days" value="30"></label>' +
        '<label class="field"><span>预付款比例 (0.3=30%)</span><input type="number" step="0.05" min="0" max="1" class="input" name="advance_pct" value="0.30"></label>' +
        '<label class="field"><span>发运前余款比例 (0.7=70%)</span><input type="number" step="0.05" min="0" max="1" class="input" name="balance_pct" value="0.70"></label>' +
      '</div>' +
      '<label class="field"><span>买方地址 Buyer Address</span><input class="input" name="buyer_address" value="' + esc((cust && cust.country) || '') + '" placeholder="收货/注册地址"></label>' +
      '<div class="qt-var-grid">' +
        '<label class="field"><span>收款银行 Bank Name</span><input class="input" name="bank_name" value="' + esc(bank.bank_name) + '" placeholder="如 Bank of China"></label>' +
        '<label class="field"><span>SWIFT 代码</span><input class="input" name="swift_code" value="' + esc(bank.swift_code) + '" placeholder="如 BKCHCNBJ"></label>' +
      '</div>' +
      '<label class="field"><span>收款账号 Account No.</span><input class="input" name="account_no" value="' + esc(bank.account_no) + '" placeholder="美元收款账号"></label>' +
      '<div class="hint" style="margin:6px 0 12px">合同总金额：<b>' + esc(q.currency) + ' ' + num(t.totalFx) + '</b> · 贸易术语：' + esc(q.incoterm) + ' ' + esc(q.port) + ' · 明细 ' + q.items.length + ' 项</div>' +
      '<div class="form-actions"><button type="submit" class="btn btn-primary">立即生成并下载 .docx 合同</button></div>' +
    '</form>';

    $('conDocxForm').onsubmit = async (ev) => {
      ev.preventDefault();
      const fd = Object.fromEntries(new FormData(ev.target).entries());
      try { localStorage.setItem('td_duowei_bank', JSON.stringify({ bank_name: fd.bank_name, swift_code: fd.swift_code, account_no: fd.account_no })); } catch (e) {}
      const payload = {
        quotation: Object.assign({}, st.quote, { total_fx: t.totalFx, total_cny: t.totalCny }),
        contract: fd,
      };
      const res = await fetch('/api/quote/export/contract.docx', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!res.ok) return toast('导出合同失败', true);
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = '外贸销售合同-' + (fd.contract_no || 'DRAFT') + '.docx';
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 4000);
      closeDrawer();
      toast('已生成法务外贸销售合同 Word 文档');
    };
  }

  function readFileAsBase64(file) {
    return new Promise((resolve, reject) => {
      const fr = new FileReader();
      fr.onload = () => resolve(String(fr.result || ''));
      fr.onerror = reject;
      fr.readAsDataURL(file);
    });
  }

  function importSteelToQuote(res, inp) {
    if (!res || !res.rows) return;
    const s = res.summary || {};
    const fx = Math.max(0.01, +s.fx_rate || st.quote.fx_rate || 6.7);
    const nonBulk = (st.quote.items || []).filter((x) => !/^(STEEL|CLAD|OPEN)-/.test(x.profile_code || ''));
    const imported = [];
    const marginRatio = s.quote_cny > 0 ? Math.max(0, (s.quote_cny - (+s.total_cost_inc_cny || 0)) / s.quote_cny) : 0.14;
    res.rows.forEach((r) => {
      if ((+r.qty || 0) <= 0 || (+r.quote_amt_usd || 0) <= 0) return;
      imported.push({
        profile_code: r.code,
        profile_name: r.name,
        formula_code: 'steel_estimate',
        panel_kind: r.part === 'part2' ? 'sandwich' : 'custom',
        pack_rule_code: 'steel_struct',
        pack_cap_sqm: 0,
        spec_summary: (r.spec || '') + ' · ' + num(r.qty, 2) + ' ' + (r.unit || ''),
        thickness_mm: 0, core_thickness_mm: 0, width_mm: 1000, length_m: 1,
        qty_sqm: r.qty,
        unit_cost_cny: r.unit_inc,
        unit_price_fx: r.quote_unit_usd,
        actual_margin: marginRatio,
        weight_kg_m2: 0,
        total_weight_kg: r.unit === 'T' ? Math.round((+r.qty || 0) * 1000) : 0,
        subtotal_fx: r.quote_amt_usd,
        subtotal_cny: Math.round((+r.quote_amt_usd || 0) * fx * 100) / 100,
        params: { unit: r.unit, part: r.part },
        trace: [],
      });
    });
    st.quote.items = nonBulk.concat(imported);
    st.quote.currency = 'USD';
    st.quote.fx_rate = fx;
    if (!st.quote.title && inp && inp.project_name) {
      st.quote.title = inp.project_name + ' · 钢结构工程量报价单';
    }
    st.sub = 'builder';
    toast('已导入 ' + imported.length + ' 项钢结构概算分摊明细（$' + num(s.quote_usd, 0) + '）');
    render();
    runMatrix(true, true);
  }

  function render() {
    const host = $('qtBox');
    if (!host) return;
    const tabs = [
      ['builder', '自动报价单'],
      ['steel', '钢结构概算'],
      ['formulas', '报价公式配置 (' + st.formulas.length + ')'],
      ['profiles', '版型库管理 (' + st.profiles.length + ')'],
      ['materials', '原料价目参考'],
    ];
    let body = '';
    if (st.sub === 'builder') body = renderBuilder();
    else if (st.sub === 'steel') body = window.TDSteelEst ? window.TDSteelEst.render(importSteelToQuote) : '<div class="td-empty">钢结构概算引擎未加载</div>';
    else if (st.sub === 'formulas') body = renderFormulas();
    else if (st.sub === 'profiles') body = renderProfiles();
    else body = renderMaterials();

    host.innerHTML =
      '<div class="v7-subnav">' +
        '<div class="v7-seg-tabs" role="tablist">' +
          tabs.map(([id, lbl]) => '<button type="button" class="v7-seg-btn' + (st.sub === id ? ' on' : '') + '" data-qt-sub="' + id + '">' + esc(lbl) + '</button>').join('') +
        '</div>' +
        '<span class="hint">对齐《外贸部板材成本计价工具》全 11 张表 + 钢结构无图概算 · 3D 实体建模与双语报价联动</span>' +
      '</div>' + body;

    wireEvents(host);
    if (st.sub === 'steel' && window.TDSteelEst) {
      window.TDSteelEst.mount(host, importSteelToQuote);
    }
    if (window.TDPanel3D) {
      window.TDPanel3D.hydrateThumbs(host, st.profiles);
    }
    requestAnimationFrame(() => positionQtGlider(false));
  }

  function wireEvents(host) {
    host.onclick = async (e) => {
      const subBtn = e.target.closest('[data-qt-sub]');
      if (subBtn) {
        st.sub = subBtn.dataset.qtSub;
        if (st.sub === 'materials') await ensureMaterials();
        if (st.sub === 'steel' && window.TDSteelEst) await window.TDSteelEst.ensureLoaded();
        render();
        return;
      }
      const grpBtn = e.target.closest('[data-qt-grp]');
      if (grpBtn) {
        setGroup(grpBtn.dataset.qtGrp);
        render();
        requestAnimationFrame(() => positionQtGlider(true));
        runMatrix(true, true);
        return;
      }
      const skBtn = e.target.closest('[data-qt-subkind]');
      if (skBtn) {
        st.subKind = skBtn.dataset.qtSubkind;
        st.varOverrides = {};
        if (st.group === 'pu_edge') st.selProfileCode = st.subKind === 'glasswool' ? 'SW-PU-GW-1000' : 'SW-PU-RW-1000';
        else if (st.group === 'sy_pu_pir') st.selProfileCode = st.subKind === 'pir' ? 'SW-SY-PIR' : 'SW-SY-PU';
        else if (st.group === 'earl') st.selProfileCode = st.subKind === 'diamond' ? 'MU-EARL-DIA' : 'MU-EARL-STR';
        render();
        runMatrix(true, true);
        return;
      }
      const addCellBtn = e.target.closest('[data-add-cell]');
      if (addCellBtn) {
        addMatrixCell(addCellBtn.dataset.addCell);
        return;
      }
      if (e.target.id === 'btnAddSmallFee') {
        if (st.quote.items.some((x) => x.profile_code === 'SMALL-ORDER-FEE')) {
          return toast('报价单中已包含小单开机费');
        }
        const fx = Math.max(0.01, +st.quote.fx_rate || 7.1);
        const unitFx = Math.round((3000 / fx) * 100) / 100;
        st.quote.items.push({
          profile_code: 'SMALL-ORDER-FEE',
          profile_name: '夹芯板小单开机费 (<1000㎡)',
          formula_code: 'manual_fee',
          panel_kind: 'custom',
          pack_rule_code: 'sandwich_wall',
          pack_cap_sqm: 0,
          spec_summary: '订单不足 1000㎡ 按工艺规范加收 ¥3,000/次',
          thickness_mm: 0, core_thickness_mm: 0, width_mm: 1000, length_m: 1,
          qty_sqm: 1,
          unit_cost_cny: 3000,
          unit_price_fx: unitFx,
          actual_margin: 0,
          weight_kg_m2: 0, total_weight_kg: 0,
          subtotal_fx: unitFx, subtotal_cny: 3000,
          params: {}, trace: [],
        });
        toast('已将 ¥3,000 小单开机费计入报价单');
        render();
        return;
      }
      const coatPill = e.target.closest('[data-pick-coat]');
      if (coatPill) {
        st.coatingCode = coatPill.dataset.pickCoat;
        render();
        runMatrix(false, true);
        return;
      }
      if (e.target.id === 'btnQtSyncCoat') {
        try { await syncQuoteLinesCoating(); } catch (err) { showError(err); }
        return;
      }
      if (e.target.id === 'btnQtCalc') return runMatrix(false, true);
      if (e.target.id === 'btnQtFormalPreview') return openFormalQuotePreview();
      if (e.target.id === 'btnQtCopyEn') return copyEnglishBrief();
      if (e.target.id === 'btnToggleTrace') { st.calcTraceOpen = !st.calcTraceOpen; render(); return; }
      if (e.target.id === 'btnPickMatPrice') return openMatPickerDrawer();
      if (e.target.id === 'btnQtInstallFee') return openInstallFeeDrawer();
      if (e.target.id === 'btnQtTrussTools') return openTrussToolsDrawer();
      if (e.target.id === 'btnQtContractDocx') return openContractExportDrawer();
      if (e.target.id === 'btnOpenManual') return openManualDrawer(1);
      const pm = e.target.closest('[data-prof-manual]');
      if (pm) return openManualDrawer(+pm.dataset.profManual);
      const pstudio = e.target.closest('[data-prof-studio]');
      if (pstudio && window.tdOpenProfileDiagram) return window.tdOpenProfileDiagram(pstudio.dataset.profStudio);
      if (e.target.id === 'btnQtHistory') return openQuoteHistoryDrawer();
      if (e.target.id === 'btnQtLiveFx') { syncLiveFx(true, false); return; }
      if (e.target.id === 'btnQtFreightAuto') {
        st.quote.freight_containers_manual = false;
        syncQuoteFreight(st.quote);
        render();
        return;
      }
      if (e.target.id === 'btnQtPalletSaveDft') {
        saveDefaultPalletPerBox(st.quote.pallet_per_box);
        toast('已将默认钢托盘包装费设为 ¥' + num(st.quote.pallet_per_box, 0) + '/40HQ');
        render();
        return;
      }
      if (e.target.id === 'btnQtNew') {
        st.fxUserEdited = false;
        st.selCoilIdx = '';
        st.selCoreIdx = '';
        st.quote = {
          id: 0, quote_no: (st.overview && st.overview.next_quote_no) || '', title: '', customer_id: '', customer_name: '',
          inquiry_id: 0, incoterm: 'FOB', port: 'Tianjin / Xingang', currency: 'USD', fx_rate: liveRateFor('USD'), target_margin: 0.14,
          valid_days: 15, freight_per_box: 0, freight_containers: 0, freight_containers_manual: false, freight_container_type: '40HQ',
          freight_total: 0, pallet_per_box: loadDefaultPalletPerBox(), pallet_fee_total: 0, install_fee_usd: 0, install_meta: {},
          tax_rebate: { enabled: true, enterprise_type: 'trade', vat_rate: 0.13, surcharge_rate: 0.12, rate_mode: 'auto', pass_to_price: false },
          remark: '', items: [],
        };
        render(); return;
      }
      if (e.target.id === 'btnQtSave') {
        syncQuoteFreight(st.quote);
        const r = await api('/api/quote/save', st.quote);
        toast(r.message, !r.ok);
        if (r.ok) {
          st.quote.id = r.id;
          st.quote.quote_no = r.quote_no;
          st.quote.approval_status = r.approval_status || 'none';
          st.quote.approval_note = r.approval_message || '';
          if (window.tdRefreshApprovalBadge) window.tdRefreshApprovalBadge();
          await ensureData(true);
          render();
        }
        return;
      }
      if (e.target.id === 'btnQtPrint') { window.print(); return; }
      if (e.target.id === 'btnQtExportXlsx') { syncQuoteFreight(st.quote); window.tdExportFormalQuoteXlsx(st.quote); return; }
      const mcoat = e.target.closest('[data-mcoat]');
      if (mcoat) { st.matQ = mcoat.dataset.mcoat; await ensureMaterials(); render(); return; }
      if (e.target.id === 'btnQtToPack') {
        if (window.tdSendToPacking) window.tdSendToPacking(st.quote.items, st.quote.id || 0, st.quote.title || st.quote.quote_no);
        return;
      }
      const delLine = e.target.closest('[data-del-line]');
      if (delLine) { st.quote.items.splice(+delLine.dataset.delLine, 1); render(); return; }
      const rebCycle = e.target.closest('[data-rebate-cycle]');
      if (rebCycle) {
        const it = st.quote.items[+rebCycle.dataset.rebateCycle];
        if (it) {
          const tc = ensureTaxCfg(st.quote);
          tc.rate_mode = 'auto';
          const curPct = Math.round(resolveItemRebateRate(it, st.quote) * 100);
          const nextPct = curPct === 13 ? 9 : (curPct === 9 ? 0 : 13);
          it.rebate_rate = nextPct / 100;
          it.params = Object.assign({}, it.params || {}, { rebate_rate: it.rebate_rate });
          if (tc.pass_to_price) repriceQuoteLinesByMargin(st.quote.target_margin);
          syncQuoteFreight(st.quote);
          toast('已将「' + it.profile_name + '」退税率切换为 ' + (nextPct > 0 ? (nextPct + '%') : '不退税 (0%)'));
          render();
        }
        return;
      }

      // Formulas events
      const fmPick = e.target.closest('[data-fm-pick]');
      if (fmPick) { st.editFormulaCode = fmPick.dataset.fmPick; st.sandboxOut = null; render(); return; }
      if (e.target.id === 'btnFmNew') {
        const code = 'custom_' + Date.now().toString().slice(-5);
        st.formulas.unshift({ code, name: '自定义报价公式', category: '自定义', output_unit: '元/㎡', description: '', expr: 'steel_price * thickness * 7.85 / 1000 + process_fee', weight_expr: 'thickness * 7.85', vars: [{ key: 'thickness', label: '厚度', unit: 'mm', default: 0.5 }, { key: 'steel_price', label: '钢价', unit: '元/t', default: 6500 }, { key: 'process_fee', label: '加工费', unit: '元/㎡', default: 5 }], lookups: {}, is_builtin: 0 });
        st.editFormulaCode = code; st.sandboxOut = null; render(); return;
      }
      if (e.target.id === 'btnFmReset') {
        if (!(await tdConfirm('确认将 11 套内置标准报价公式恢复为默认版本？（不会删除您新建的自定义公式）', { title: '恢复默认报价公式', danger: true }))) return;
        const r = await api('/api/quote/formulas/reset', {});
        toast(r.message, !r.ok); await ensureData(true); render(); return;
      }
      if (e.target.id === 'btnFmTest') {
        const form = $('fmEditForm');
        if (!form) return;
        const fd = Object.fromEntries(new FormData(form).entries());
        try {
          const r = await api('/api/quote/formula/test', {
            formula: { code: fd.code, expr: fd.expr, weight_expr: fd.weight_expr, output_unit: fd.output_unit, vars: JSON.parse(fd.vars_json || '[]'), lookups: JSON.parse(fd.lookups_json || '{}') },
          });
          if (!r.ok) return toast(r.message, true);
          st.sandboxOut = r; render();
        } catch (err) { toast('JSON 或公式格式错误：' + (err.message || err), true); }
        return;
      }
      if (e.target.id === 'btnFmDel') {
        const r = await api('/api/quote/formula/delete', { id: +e.target.dataset.id });
        toast(r.message, !r.ok); await ensureData(true); st.editFormulaCode = (st.formulas[0] || {}).code || ''; render(); return;
      }

      // Profiles events
      const pcat = e.target.closest('[data-pcat]');
      if (pcat) { st.profCat = pcat.dataset.pcat; render(); return; }
      if (e.target.id === 'btnProfFloat3d') { st.profFloat3d = !st.profFloat3d; render(); return; }
      if (e.target.id === 'btnProfViewToggle') { st.profView = st.profView === 'cards' ? 'table' : 'cards'; render(); return; }
      if (e.target.id === 'btnProfNew') return openProfileDrawer(null);
      const pedit = e.target.closest('[data-prof-edit]');
      if (pedit) return openProfileDrawer(st.profiles.find((x) => x.id === +pedit.dataset.profEdit));
      const pdel = e.target.closest('[data-prof-del]');
      if (pdel) {
        await api('/api/quote/profile/delete', { id: +pdel.dataset.profDel });
        await ensureData(true); render(); return;
      }
      const pqt = e.target.closest('[data-prof-quote]');
      if (pqt) {
        selectProfile(pqt.dataset.profQuote);
        st.sub = 'builder'; render(); runMatrix(true, false); return;
      }

      // Materials events
      const mkind = e.target.closest('[data-mkind]');
      if (mkind) { st.matKind = mkind.dataset.mkind; st.matMill = ''; await ensureMaterials(); render(); return; }
      if (e.target.id === 'btnMatSearch') { st.matQ = ($('matSearchInput') || {}).value || ''; await ensureMaterials(); render(); return; }
      if (e.target.id === 'btnMatNew') {
        const mill = await tdPrompt('请输入钢厂或品牌名称：', '', { title: '新增钢材/芯材价目 (1/3)', placeholder: '例如：宝钢 / 烨辉' }); if (!mill) return;
        const spec = (await tdPrompt('请输入厚度或规格（例如 0.5）：', '0.5', { title: '新增钢材/芯材价目 (2/3)' })) || '0.5';
        const pt = (await tdPrompt('请输入吨单价（元/吨）：', '6000', { title: '新增钢材/芯材价目 (3/3)' })) || '6000';
        const r = await api('/api/quote/material/save', { kind: st.matKind, mill, grade: '彩涂卷', spec, coating: 'AZ100', price_ton: +pt });
        toast(r.message, !r.ok); await ensureMaterials(); render(); return;
      }
    };

    host.oninput = (e) => {
      const id = e.target.id;
      if (e.target.classList.contains('qt-var-inp')) {
        const vk = e.target.dataset.var;
        st.varOverrides[vk] = +e.target.value || 0;
        if (vk === 'outer_t' || vk === 'thickness' || vk === 'outer_p' || vk === 'steel_price' || vk === 'raw_price') {
          refreshCoatBoard();
        }
        scheduleMatrixCalc();
        return;
      }
      if (e.target.classList.contains('tr-ov-inp')) {
        st.truss.overrides[e.target.dataset.trov] = +e.target.value || 0;
        scheduleMatrixCalc();
        return;
      }
      if (id === 'qtCalcQty') { st.calcParams.qty_sqm = +e.target.value || 1; scheduleMatrixCalc(); return; }
      if (id === 'qtCalcLen') { st.calcParams.length_m = +e.target.value || 6; scheduleMatrixCalc(); return; }
    };

    host.onchange = async (e) => {
      const id = e.target.id;
      if (id === 'qtIncludeCad') { st.includeCadInQuote = e.target.checked; render(); return; }
      if (id === 'qtCoilQuick') {
        st.selCoilIdx = e.target.value;
        if (e.target.value !== '') {
          const m = st.coilList[+e.target.value];
          if (m) {
            if (st.group === 'single' || st.group === 'earl') {
              st.varOverrides.steel_price = m.price_ton;
            } else {
              st.varOverrides.outer_p = m.price_ton;
              st.varOverrides.inner_p = m.price_ton;
            }
            toast('已带入 ' + m.mill + ' ' + m.spec + ' ¥' + m.price_ton + '/t');
            render();
            runMatrix(true, true);
            return;
          }
        }
        render();
        return;
      }
      if (id === 'qtCoreQuick') {
        st.selCoreIdx = e.target.value;
        if (e.target.value !== '') {
          const m = st.coreList[+e.target.value];
          if (m) {
            const ct = +gv('core_t', 100);
            const cp = ct < 60 ? (m.price_50mm || m.price_60plus) : (m.price_60plus || m.price_50mm);
            if (cp) st.varOverrides.core_p = cp;
            if (m.density) st.varOverrides.core_density = m.density;
            toast('已带入 ' + m.mill + ' (' + ct + 'mm 档 ¥' + (cp || 0) + '/m3)');
            render();
            runMatrix(true, true);
            return;
          }
        }
        render();
        return;
      }
      if (id === 'qtCoatingSel') { st.coatingCode = e.target.value; render(); runMatrix(false, true); return; }
      if (id === 'qtSubstrateSel') { st.substrateCode = e.target.value; render(); runMatrix(false, true); return; }
      if (id === 'qtCatFilter') {
        st.profCat = e.target.value;
        const first = st.profCat
          ? st.profiles.find((x) => x.category === st.profCat)
          : (st.profiles.find((x) => mapProfileToGroup(x) === st.group) || st.profiles[0]);
        if (first) selectProfile(first.code);
        render();
        requestAnimationFrame(() => positionQtGlider(true));
        runMatrix(true, true);
        return;
      }
      if (id === 'qtProfileSel') {
        selectProfile(e.target.value);
        render();
        requestAnimationFrame(() => positionQtGlider(true));
        runMatrix(true, true);
        return;
      }
      if (id === 'qtFormulaSel') { st.selFormulaCode = e.target.value; st.varOverrides = {}; render(); runMatrix(true, true); return; }
      if (id === 'trSysSel') {
        st.truss.system = e.target.value;
        const matchTr = st.profiles.find((x) => x.code === 'TD-' + st.truss.system);
        if (matchTr) st.selProfileCode = matchTr.code;
        await ensureTrussCatalog(st.truss.system);
        render(); runMatrix(true, true); return;
      }
      if (id === 'trSerSel') {
        st.truss.series = e.target.value;
        const firstM = st.truss.models.find((m) => m.series === st.truss.series);
        if (firstM) st.truss.model = firstM.code;
        render(); runMatrix(true, true); return;
      }
      if (id === 'trModSel') { st.truss.model = e.target.value; render(); runMatrix(true, true); return; }
      if (id === 'trAutoSur') { st.truss.autoSurcharge = e.target.checked; runMatrix(true, true); return; }
      if (e.target.classList.contains('tr-ov-inp')) { st.truss.overrides[e.target.dataset.trov] = +e.target.value || 0; runMatrix(true, true); return; }
      if (id === 'qtCalcQty') { st.calcParams.qty_sqm = +e.target.value || 1; runMatrix(true, true); return; }
      if (id === 'qtCalcLen') { st.calcParams.length_m = +e.target.value || 6; runMatrix(true, true); return; }
      if (e.target.classList.contains('qt-var-inp')) { st.varOverrides[e.target.dataset.var] = +e.target.value || 0; runMatrix(true, true); return; }
      if (id === 'qtCustSel') {
        st.quote.customer_id = e.target.value;
        const cu = ((st.overview && st.overview.customers) || []).find((c) => String(c.id) === String(e.target.value));
        if (cu) { st.quote.customer_name = cu.company_name; render(); }
        return;
      }
      if (id === 'qtCustName') { st.quote.customer_name = e.target.value; return; }
      if (id === 'qtTitle') { st.quote.title = e.target.value; return; }
      if (id === 'qtIncoterm') { st.quote.incoterm = e.target.value; return; }
      if (id === 'qtPort') { st.quote.port = e.target.value; return; }
      if (id === 'qtCur') {
        const oldFx = Math.max(0.01, +st.quote.fx_rate || 7.1);
        st.quote.currency = e.target.value;
        st.quote.fx_rate = liveRateFor(st.quote.currency);
        st.fxUserEdited = false;
        repriceQuoteLinesByFx(oldFx, st.quote.fx_rate);
        render(); runMatrix(false, true);
        if (st.quote.currency !== 'CNY') {
          toast('已切换为 ' + st.quote.currency + '，参考牌价 1 ' + st.quote.currency + ' = ' + st.quote.fx_rate + ' CNY');
        }
        return;
      }
      if (id === 'qtFx') {
        const oldFx = Math.max(0.01, +st.quote.fx_rate || 7.1);
        st.quote.fx_rate = Math.max(0.01, +e.target.value || 7.1);
        st.fxUserEdited = true;
        repriceQuoteLinesByFx(oldFx, st.quote.fx_rate);
        render(); runMatrix(false, true); return;
      }
      if (id === 'qtMargin') {
        const cnt = repriceQuoteLinesByMargin((+e.target.value || 0) / 100);
        render(); runMatrix(false, true);
        if (cnt > 0) {
          const pctStr = (st.quote.target_margin * 100).toFixed(1) + '%';
          toast('已按目标毛利率 ' + pctStr + ' 重算 ' + cnt + ' 条明细单价', st.quote.target_margin < 0.08);
        }
        return;
      }
      if (id === 'qtFreight') {
        st.quote.freight_per_box = Math.max(0, +e.target.value || 0);
        syncQuoteFreight(st.quote);
        render();
        return;
      }
      if (id === 'qtFreightCnt') {
        st.quote.freight_containers = Math.max(0, Math.round(+e.target.value || 0));
        st.quote.freight_containers_manual = true;
        syncQuoteFreight(st.quote);
        render();
        return;
      }
      if (id === 'qtPallet') {
        st.quote.pallet_per_box = Math.max(0, +e.target.value || 0);
        syncQuoteFreight(st.quote);
        render();
        return;
      }
      if (id === 'qtTaxEnabled') {
        const tc = ensureTaxCfg(st.quote);
        tc.enabled = e.target.checked;
        if (!tc.enabled && tc.pass_to_price) {
          tc.pass_to_price = false;
          repriceQuoteLinesByMargin(st.quote.target_margin);
        }
        syncQuoteFreight(st.quote);
        render();
        return;
      }
      if (id === 'qtTaxEnt') {
        const tc = ensureTaxCfg(st.quote);
        tc.enterprise_type = e.target.value === 'factory' ? 'factory' : 'trade';
        if (tc.pass_to_price) repriceQuoteLinesByMargin(st.quote.target_margin);
        syncQuoteFreight(st.quote);
        render();
        return;
      }
      if (id === 'qtTaxMode') {
        const tc = ensureTaxCfg(st.quote);
        tc.rate_mode = e.target.value || 'auto';
        if (tc.pass_to_price) repriceQuoteLinesByMargin(st.quote.target_margin);
        syncQuoteFreight(st.quote);
        render();
        return;
      }
      if (id === 'qtTaxVat') {
        const tc = ensureTaxCfg(st.quote);
        tc.vat_rate = Math.max(0.01, +e.target.value || 0.13);
        if (tc.pass_to_price) repriceQuoteLinesByMargin(st.quote.target_margin);
        syncQuoteFreight(st.quote);
        render();
        return;
      }
      if (id === 'qtTaxPass') {
        const tc = ensureTaxCfg(st.quote);
        tc.pass_to_price = e.target.checked;
        const cnt = repriceQuoteLinesByMargin(st.quote.target_margin);
        syncQuoteFreight(st.quote);
        render();
        if (cnt > 0) {
          toast(tc.pass_to_price ? '已将出口退税收益折入对外报价单价（保持含退税毛利率不变）' : '已切换回成本加成对外报价（退税作为额外毛利）');
        }
        return;
      }
      if (e.target.classList.contains('qt-line-qty')) {
        const it = st.quote.items[+e.target.dataset.idx];
        if (it) {
          const fx = Math.max(0.01, +st.quote.fx_rate || 7.1);
          it.qty_sqm = +e.target.value || 0;
          it.total_weight_kg = Math.round(it.weight_kg_m2 * it.qty_sqm * 100) / 100;
          it.subtotal_fx = Math.round(it.unit_price_fx * it.qty_sqm * 100) / 100;
          it.subtotal_cny = Math.round(it.subtotal_fx * fx * 100) / 100;
          render();
        }
        return;
      }
      if (e.target.classList.contains('qt-line-margin')) {
        const it = st.quote.items[+e.target.dataset.idx];
        if (it && (+it.unit_cost_cny || 0) > 0) {
          const m = Math.min(0.95, Math.max(-0.5, (+e.target.value || 0) / 100));
          const fx = Math.max(0.01, +st.quote.fx_rate || 7.1);
          const costCny = +it.unit_cost_cny || 0;
          const saleCny = costCny / (1 - m);
          const unitFx = Math.round((saleCny / fx) * 100) / 100;
          const realSaleCny = unitFx * fx;
          it.unit_price_fx = unitFx;
          it.actual_margin = realSaleCny > 0 ? (realSaleCny - costCny) / realSaleCny : m;
          it.subtotal_fx = Math.round(unitFx * (+it.qty_sqm || 0) * 100) / 100;
          it.subtotal_cny = Math.round(realSaleCny * (+it.qty_sqm || 0) * 100) / 100;
          if (it.actual_margin < 0.08) toast('提示：本行毛利率低于 8% (' + (it.actual_margin * 100).toFixed(1) + '%)', true);
          render();
        }
        return;
      }
      if (e.target.classList.contains('qt-line-fx')) {
        const it = st.quote.items[+e.target.dataset.idx];
        if (it) {
          const fx = Math.max(0.01, +st.quote.fx_rate || 7.1);
          it.unit_price_fx = Math.max(0, +e.target.value || 0);
          const saleCny = it.unit_price_fx * fx;
          it.actual_margin = saleCny > 0 ? (saleCny - (+it.unit_cost_cny || 0)) / saleCny : 0;
          it.subtotal_fx = Math.round(it.unit_price_fx * (+it.qty_sqm || 0) * 100) / 100;
          it.subtotal_cny = Math.round(saleCny * (+it.qty_sqm || 0) * 100) / 100;
          if (it.actual_margin < 0.08) toast('提示：当前单价对应毛利率低于 8% (' + (it.actual_margin * 100).toFixed(1) + '%)', true);
          render();
        }
        return;
      }
      if (id === 'matMillFilter') { st.matMill = e.target.value; await ensureMaterials(); render(); return; }
      if (id === 'profSearchInput') { st.profQ = e.target.value || ''; render(); return; }
      if (id === 'profImportFile' && e.target.files[0]) {
        const b64 = await readFileAsBase64(e.target.files[0]);
        const r = await api('/api/quote/profiles/import', { data_base64: b64 });
        toast(r.message, !r.ok); await ensureData(true); render(); return;
      }
      if (id === 'matImportFile' && e.target.files[0]) {
        const b64 = await readFileAsBase64(e.target.files[0]);
        const r = await api('/api/quote/materials/import', { data_base64: b64 });
        toast(r.message, !r.ok); await ensureMaterials(); render(); return;
      }
    };

    host.onkeydown = (e) => {
      if (e.key !== 'Enter') return;
      const t = e.target;
      if (!t) return;
      if (t.id === 'qtMargin' || t.id === 'qtFx' ||
          t.id === 'qtFreight' || t.id === 'qtFreightCnt' || t.id === 'qtPallet' ||
          t.classList.contains('qt-line-margin') ||
          t.classList.contains('qt-line-fx') ||
          t.classList.contains('qt-line-qty')) {
        e.preventDefault();
        t.blur();
      }
    };

    host.onsubmit = async (e) => {
      if (e.target.id === 'fmEditForm') {
        e.preventDefault();
        const fd = Object.fromEntries(new FormData(e.target).entries());
        try {
          const r = await api('/api/quote/formula/save', {
            id: +fd.id || 0, code: fd.code, name: fd.name, category: fd.category,
            output_unit: fd.output_unit, description: fd.description,
            expr: fd.expr, weight_expr: fd.weight_expr,
            vars: JSON.parse(fd.vars_json || '[]'), lookups: JSON.parse(fd.lookups_json || '{}'),
          });
          toast(r.message, !r.ok);
          if (r.ok) { st.editFormulaCode = fd.code; await ensureData(true); render(); }
        } catch (err) { toast('保存失败：' + (err.message || err), true); }
      }
    };
  }

  window.tdOpenProfileEdit = async (prof) => {
    await ensureData();
    openProfileDrawer(prof);
  };
  window.tdOpenManualDrawer = (page) => openManualDrawer(page);

  // 与其它模块联动入口
  window.tdOpenQuotationFor = async function (opts) {
    opts = opts || {};
    await ensureData(true);
    if (opts.customer_id) st.quote.customer_id = opts.customer_id;
    if (opts.customer_name) st.quote.customer_name = opts.customer_name;
    if (opts.inquiry_id) st.quote.inquiry_id = opts.inquiry_id;
    if (opts.product) st.quote.title = opts.product;
    if (opts.profileCode) selectProfile(opts.profileCode);
    st.sub = opts.sub || 'builder';
    if (typeof go === 'function') go('quotation');
    if (opts.profileCode) setTimeout(() => runMatrix(true, false), 60);
  };

  window.tdOpenQuotationById = async function (id) {
    if (!id) return;
    st.sub = 'builder';
    if (typeof go === 'function') go('quotation');
    await ensureData(true);
    try {
      const d = await api('/api/quote/detail?id=' + encodeURIComponent(id));
      if (d && d.ok) {
        st.quote = Object.assign({}, d.quotation, { items: d.items || [] });
        hydrateQuoteFreight(st.quote);
        st.fxUserEdited = true;
        render();
      } else {
        toast((d && d.message) || '报价单加载失败', true);
      }
    } catch (e) {
      toast('报价单加载失败：' + (e.message || e), true);
    }
  };

  window.tdExportFormalQuoteXlsx = async function (quoteObj, opts) {
    const q = quoteObj || st.quote || {};
    const o = opts || {};
    if (!(q.items && q.items.length)) return toast('请先添加至少一项报价明细', true);
    let savedPrefs = {};
    try { savedPrefs = JSON.parse(localStorage.getItem('td_qt_tpl_prefs') || '{}') || {}; } catch (e) { savedPrefs = {}; }
    const hasCustomPallet = q.pallet_per_box !== undefined && q.pallet_per_box !== null;
    const basePrefs = Object.assign({ includePackingRow: true, showDrawings: true, showLoading: true }, savedPrefs);
    if (hasCustomPallet) {
      basePrefs.packFeeCny = +q.pallet_per_box || 0;
      basePrefs.includePackingRow = (+q.pallet_per_box || 0) > 0;
    }
    const mergedPrefs = Object.assign(basePrefs, o.prefs || {});
    try {
      const resp = await fetch('/api/quote/export_formal.xlsx', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ quotation: q, items: q.items, lang: o.lang || 'zh', prefs: mergedPrefs }),
      });
      if (!resp.ok) throw new Error('HTTP ' + resp.status);
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = (q.quote_no || 'DUOWEI') + '_正式报价单.xlsx';
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1500);
      toast('已导出与 PDF 版式一致的可编辑 Excel 报价单 (含公式、Logo、板型图与装柜表)');
    } catch (err) {
      toast('Excel 导出失败：' + (err.message || err), true);
    }
  };

  window.tdApplyPackingFeeToQuote = function (feeCny) {
    const cnt = Math.max(1, estimateQuote40HQ(st.quote.items));
    st.quote.pallet_per_box = Math.round(((+feeCny || 0) / cnt) * 100) / 100;
    syncQuoteFreight(st.quote);
    st.sub = 'builder';
    if (typeof go === 'function') go('quotation');
    render();
    toast('已将钢托盘包装费 ¥' + num(st.quote.pallet_fee_total, 0) + '（¥' + num(st.quote.pallet_per_box, 0) + '/40HQ）回填到报价单');
  };

  // 在询盘详情增加「专业自动报价」快捷入口
  const _origOI = window.openInquiry;
  if (typeof _origOI === 'function') {
    window.openInquiry = async function (id) {
      await _origOI(id);
      const bar = document.querySelector('#drawerBody .inq-acts');
      if (bar && !bar.querySelector('[data-ia="auto-quote"]')) {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'btn';
        btn.setAttribute('data-ia', 'auto-quote');
        btn.textContent = '自动算价';
        btn.onclick = async () => {
          let item = null;
          try { item = (await api('/api/inquiries/' + id)).item; } catch (e) {}
          if (typeof closeDrawer === 'function') closeDrawer();
          window.tdOpenQuotationFor({
            inquiry_id: id,
            customer_id: item ? item.customer_id : '',
            customer_name: item ? (item.customer || item.company || item.from_name || '') : '',
            product: item ? (item.products || item.subject || '').slice(0, 60) : '',
          });
        };
        bar.insertBefore(btn, bar.querySelector('.inq-acts-hint'));
      }
    };
  }

  if (window.TDFramework) {
    window.TDFramework.registerModule({
      id: 'quotation',
      title: '自动报价与版型库',
      crumb: '多维板材公式引擎 · 版型库管理 · 彩涂与芯材价目',
      subTabs: [
        { id: 'builder', label: '自动报价工作台', desc: '选版型出价与导出报价单' },
        { id: 'steel', label: '钢结构概算', desc: '无图项目工程量、油漆精算与 P+USD 分摊' },
        { id: 'formulas', label: '报价公式配置', desc: '编辑公式与安全沙盒试算' },
        { id: 'profiles', label: '版型库管理', desc: '增删改查与表格批量导入' },
        { id: 'materials', label: '原料价目参考', desc: '彩涂钢卷与芯材价格矩阵' },
      ],
      setSubTab: async (sub) => {
        st.sub = sub;
        await ensureData();
        if (sub === 'materials') await ensureMaterials();
        if (sub === 'steel' && window.TDSteelEst) await window.TDSteelEst.ensureLoaded();
        render();
      },
      load: async (sub) => {
        if (sub) st.sub = sub;
        try {
          await ensureData();
          if (st.sub === 'materials') await ensureMaterials();
          if (st.sub === 'steel' && window.TDSteelEst) await window.TDSteelEst.ensureLoaded();
          render();
          if (st.sub === 'builder') runMatrix(true, true);
        } catch (e) { showError(e); }
      },
    });
  }
})();
