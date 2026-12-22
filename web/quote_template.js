/* 外贸工作台 v7.2：官方三页式正式报价单预览与打印引擎（含报价单首页 + 附页板型图 + 横版 40HQ 装柜示意图） */
(function () {
  'use strict';

  const ROOF_BUNDLE_MAP = { 50: 34, 60: 30, 75: 24, 100: 20, 120: 16, 150: 14, 200: 10 };

  function loadTplPrefs() {
    try {
      return JSON.parse(localStorage.getItem('td_qt_tpl_prefs') || '{}');
    } catch (e) {
      return {};
    }
  }

  function saveTplPrefs(prefs) {
    try {
      localStorage.setItem('td_qt_tpl_prefs', JSON.stringify(prefs));
    } catch (e) {}
  }

  function fmtMoney(v) {
    const n = Number(v || 0);
    return n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function fmtInt(v) {
    return Math.round(Number(v || 0)).toLocaleString('en-US');
  }

  function curSym(cur) {
    if (cur === 'CNY') return '¥';
    if (cur === 'EUR') return '€';
    return '$';
  }

  function isRoofItem(it) {
    const s = ((it.profile_name || '') + ' ' + (it.spec_summary || '') + ' ' + (it.pack_rule_code || '')).toLowerCase();
    return s.includes('屋面') || s.includes('roof');
  }

  function isWallItem(it) {
    const s = ((it.profile_name || '') + ' ' + (it.spec_summary || '') + ' ' + (it.pack_rule_code || '')).toLowerCase();
    return s.includes('墙面') || s.includes('wall') || s.includes('纯平') || s.includes('暗钉') || s.includes('隐钉');
  }

  function classifyGroup(it) {
    if (it.profile_code === 'SMALL-ORDER-FEE') return 'fee';
    if (isRoofItem(it)) return 'roof';
    if (isWallItem(it)) return 'wall';
    if (it.panel_kind === 'single' || (it.profile_code || '').startsWith('SS-')) return 'single';
    return 'other';
  }

  function parseItemSpecs(it, profiles, prefs) {
    const prof = (profiles || []).find((p) => p.code === it.profile_code) || {};
    const pr = it.params || {};
    const outerT = pr.outer_t || pr.thickness || it.thickness_mm || prof.default_thickness || 0.5;
    const innerT = pr.inner_t || outerT;
    const coreT = pr.core_t || it.core_thickness_mm || (it.panel_kind === 'sandwich' ? (it.thickness_mm || 100) : 0);
    const coreDens = pr.core_density || prof.density || 100;
    const matName = (prof.material || '彩涂钢板').replace(/^彩钢/, '彩涂钢板');
    const coreLabel = ((it.profile_name || '') + (prof.material || '')).includes('玻璃丝棉')
      ? '玻璃丝棉' : ((it.profile_name || '') + (prof.material || '')).includes('PIR')
        ? 'PIR 硬泡' : ((it.profile_name || '') + (prof.material || '')).includes('PU')
          ? 'PU 聚氨酯' : '岩棉';
    return {
      prof,
      outerT,
      innerT,
      coreT,
      coreDens,
      coreLabel,
      matName: it.panel_kind === 'single' ? (prof.material || '彩涂钢板') : '彩涂钢板',
      coatingLine: prefs.coating || 'AZ100，涂层：PE',
      colorLine: prefs.color || '暂按 RAL 9010（纯白色）',
    };
  }

  function bundleCapacityPer40HQ(it) {
    const t = Math.max(10, Number(it.core_thickness_mm || it.thickness_mm || 100));
    const effW = Math.max(0.25, Number(it.width_mm || 1000) / 1000);
    const lenM = Math.max(1, Number(it.length_m || 11.9));
    const areaPerPc = effW * lenM;
    const lenBays = Math.max(1, Math.floor((12032 - 80 + 60) / (lenM * 1000 + 60)));
    const cols = Math.max(1, Math.floor((2352 - 40 + 10) / Math.max(effW * 1000 + 10, 200)));
    const roof = isRoofItem(it);
    if (it.panel_kind === 'single' || (it.pack_rule_code || '').startsWith('single')) {
      const capSqm = Number(it.pack_cap_sqm || (20000 / Math.max(1, Number(it.weight_kg_m2 || 5))));
      const pcsCap = Math.max(20, Math.floor(capSqm / areaPerPc));
      return { roof: false, areaPerPc, pcsPer40HQ: pcsCap, pcsPerCol: Math.ceil(pcsCap / Math.max(1, cols * lenBays)), stepMm: Math.max(2.5, Number(it.thickness_mm || 0.5) * 4), lenBays, cols };
    }
    const pcsPerCol = roof
      ? (ROOF_BUNDLE_MAP[Math.round(t)] || Math.max(6, Math.floor((2400 + 42) / (t * 2 + 42)) * 2))
      : Math.max(6, Math.floor(2400 / t));
    const pcsVol = pcsPerCol * cols * lenBays;
    const unitW = Number(it.weight_kg_m2 || 0);
    const pcsWt = unitW > 0 ? Math.max(1, Math.floor((26500 / unitW) / areaPerPc)) : pcsVol;
    return {
      roof,
      areaPerPc,
      pcsPer40HQ: Math.min(pcsVol, pcsWt),
      pcsPerCol,
      stepMm: roof ? (2400 / pcsPerCol) : t,
      lenBays,
      cols,
    };
  }

  function enPanelLabel(it, isLong) {
    const s = ((it.profile_name || '') + ' ' + (it.spec_summary || '')).toLowerCase();
    const core = s.includes('pir') ? 'PIR' : (s.includes('pu') || s.includes('聚氨酯') ? 'PU' : (s.includes('玻璃') ? 'Glasswool' : 'Rockwool'));
    if (isRoofItem(it)) {
      if (it.panel_kind === 'sandwich' || (it.core_thickness_mm || 0) >= 40) return isLong ? (core + ' Roof Sandwich Panel') : 'Roof Panel';
      return 'Corrugated Roof Sheet';
    }
    if (isWallItem(it)) {
      if (it.panel_kind === 'sandwich' || (it.core_thickness_mm || 0) >= 40) {
        return isLong ? (core + ' Wall Sandwich Panel' + (s.includes('纯平') ? ' (Flat)' : '')) : 'Wall Panel';
      }
      return 'Wall Cladding Sheet';
    }
    if (it.panel_kind === 'truss') return 'Rebar Truss Deck (' + (it.profile_code || 'TD') + ')';
    return it.profile_code || 'Metal Cladding Panel';
  }

  function enCoreWord(lbl) {
    if ((lbl || '').includes('玻璃')) return 'Glasswool';
    if ((lbl || '').includes('PIR')) return 'PIR Foam';
    if ((lbl || '').includes('PU')) return 'PU Foam';
    return 'Rockwool';
  }

  function computeLoadingPlan(items, isEn) {
    const panelItems = (items || []).filter((x) => x.profile_code !== 'SMALL-ORDER-FEE' && Number(x.qty_sqm || 0) > 0);
    if (!panelItems.length) {
      return { containers: [], totalSqm: 0, totalContainers: 0, lenM: 11.9, effW: 1.0, roofSqm: 0, wallSqm: 0, tailMixed: null };
    }
    const containers = [];
    const leftovers = [];
    let roofSqm = 0;
    let wallSqm = 0;

    panelItems.forEach((it) => {
      const cap = bundleCapacityPer40HQ(it);
      const qty = Number(it.qty_sqm || 0);
      const label = isEn
        ? (isRoofItem(it) ? 'Roof Panel' : (isWallItem(it) ? 'Wall Panel' : enPanelLabel(it, false)))
        : (isRoofItem(it) ? '屋面板' : (isWallItem(it) ? '墙面板' : it.profile_name));
      if (isRoofItem(it)) roofSqm += qty;
      else wallSqm += qty;

      const fullSqm = cap.pcsPer40HQ * cap.areaPerPc;
      const fullCount = Math.floor((qty + 1e-6) / fullSqm);
      for (let i = 0; i < fullCount; i++) {
        containers.push({
          idx: containers.length + 1,
          label,
          pcsText: String(cap.pcsPer40HQ),
          areaSqm: fullSqm,
          kind: cap.roof ? 'roof' : 'wall',
          parts: [{ label, item: it, pcs: cap.pcsPer40HQ, areaSqm: fullSqm, roof: cap.roof, cap }],
        });
      }
      const remSqm = qty - fullCount * fullSqm;
      if (remSqm > 0.5) {
        const remPcs = remSqm / cap.areaPerPc;
        leftovers.push({ label, item: it, pcs: remPcs, areaSqm: remSqm, roof: cap.roof, cap });
      }
    });

    let tailMixed = null;
    if (leftovers.length) {
      let curBucket = [];
      let usedRatio = 0;
      const flushBucket = () => {
        if (!curBucket.length) return;
        const areaSum = curBucket.reduce((a, x) => a + x.areaSqm, 0);
        const mixed = curBucket.length > 1;
        const label = curBucket.map((x) => x.label).join(' + ');
        const approxPrefix = isEn ? '~ ' : '约 ';
        const pcsText = mixed
          ? (approxPrefix + curBucket.map((x) => Math.max(1, Math.round(x.pcs))).join(' + '))
          : (approxPrefix + Math.max(1, Math.round(curBucket[0].pcs)));
        const areaText = mixed
          ? (curBucket.map((x) => fmtMoney(x.areaSqm)).join(' + ') + ' = ' + fmtMoney(areaSum))
          : fmtMoney(areaSum);
        const cont = {
          idx: containers.length + 1,
          label,
          pcsText,
          areaSqm: areaSum,
          areaText,
          parts: curBucket.slice(),
        };
        containers.push(cont);
        tailMixed = cont;
        curBucket = [];
        usedRatio = 0;
      };
      leftovers.forEach((lf) => {
        const r = lf.areaSqm / Math.max(1, lf.cap.pcsPer40HQ * lf.cap.areaPerPc);
        if (usedRatio > 0 && usedRatio + r > 1.03) flushBucket();
        curBucket.push(lf);
        usedRatio += r;
      });
      flushBucket();
    }

    const totalSqm = panelItems.reduce((a, x) => a + Number(x.qty_sqm || 0), 0);
    const refIt = panelItems[0];
    return {
      containers,
      totalContainers: containers.length,
      totalSqm,
      roofSqm,
      wallSqm,
      lenM: Number(refIt.length_m || 11.9),
      effW: Number(refIt.width_mm || 1000) / 1000,
      tailMixed: tailMixed || containers[containers.length - 1] || null,
    };
  }

  function buildSideViewSvg(lenM, isEn) {
    const innerL = 12032;
    const bundleL = Math.round(lenM * 1000);
    const lenBays = Math.max(1, Math.floor((innerL - 80 + 60) / (bundleL + 60)));
    const occupiedL = bundleL * lenBays + (lenBays - 1) * 60;
    const gapMm = Math.max(0, innerL - occupiedL);
    const bx = 42;
    const bw = 380;
    const usableW = bw - 12;
    const singleW = Math.max(32, Math.round(usableW * Math.min(0.96, bundleL / innerL)));
    const gapPx = Math.max(3, Math.round(usableW * (60 / innerL)));
    const totalDrawW = singleW * lenBays + gapPx * (lenBays - 1);
    let rects = '';
    for (let i = 0; i < lenBays; i++) {
      const rx = bx + 4 + i * (singleW + gapPx);
      rects += '<rect x="' + rx + '" y="46" width="' + singleW + '" height="54" fill="#e2e8f0" stroke="#475569" stroke-width="1.4"/>' +
        '<text x="' + (rx + singleW / 2) + '" y="76" text-anchor="middle" font-size="10.5" font-weight="600" fill="#0f172a">' +
        (lenBays >= 2 ? ('#' + (i + 1) + ' L=' + bundleL) : ((isEn ? 'Bundle L = ' : '板材包件 L = ') + bundleL)) + '</text>';
    }
    const dimLabel = (lenBays >= 2 ? (lenBays + ' × ' + bundleL) : String(bundleL)) +
      (isEn ? ' · End clearance approx. ' : ' · 打包前两端合计余量约 ') + gapMm + ' mm';
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 470 155" width="470" height="155" style="width:100%;height:auto;display:block">' +
      '<defs><marker id="sarr" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse"><path d="M 0 1.5 L 10 5 L 0 8.5 z" fill="#334155"/></marker></defs>' +
      '<line x1="' + bx + '" y1="18" x2="' + (bx + bw) + '" y2="18" stroke="#334155" stroke-width="1" marker-start="url(#sarr)" marker-end="url(#sarr)"/>' +
      '<rect x="' + (bx + bw / 2 - 58) + '" y="9" width="116" height="16" fill="#fff"/>' +
      '<text x="' + (bx + bw / 2) + '" y="21" text-anchor="middle" font-size="10.5" fill="#1e293b">' + (isEn ? '12032 (Inner L)' : '12032 (柜内长)') + '</text>' +
      '<rect x="' + bx + '" y="28" width="' + bw + '" height="88" fill="#f8fafc" stroke="#1e293b" stroke-width="2"/>' +
      rects +
      '<text x="' + (bx + bw + 8) + '" y="76" font-size="10.5" fill="#334155">' + (isEn ? 'Door' : '柜门') + '</text>' +
      '<line x1="' + (bx + 4) + '" y1="126" x2="' + (bx + 4 + Math.min(usableW, totalDrawW)) + '" y2="126" stroke="#334155" stroke-width="1" marker-start="url(#sarr)" marker-end="url(#sarr)"/>' +
      '<text x="' + (bx + bw / 2) + '" y="141" text-anchor="middle" font-size="10.5" fill="#334155">' + dimLabel + '</text>' +
    '</svg>';
  }

  function buildCrossSectionSvg(tailCont, isEn) {
    if (!tailCont || !tailCont.parts || !tailCont.parts.length) return '';
    // 把尾柜所有部分排进左列和右列（总面积比例分配：若两项则第1列主项，第2列余量+另一项）
    const parts = tailCont.parts;
    const col1 = [];
    const col2 = [];
    if (parts.length === 1) {
      const p = parts[0];
      const totalPcs = Math.max(1, Math.round(p.pcs));
      const c1 = Math.min(p.cap.pcsPerCol, Math.ceil(totalPcs / 2));
      const c2 = Math.max(0, totalPcs - c1);
      if (c1 > 0) col1.push({ label: p.label, pcs: c1, roof: p.roof, hMm: Math.round(c1 * p.cap.stepMm) });
      if (c2 > 0) col2.push({ label: p.label, pcs: c2, roof: p.roof, hMm: Math.round(c2 * p.cap.stepMm) });
    } else {
      // 将屋面放第二列下层、墙面占满第一列 + 其余放第二列上层（完全对齐工程装柜习惯）
      const roofP = parts.find((x) => x.roof);
      const wallP = parts.filter((x) => !x.roof);
      if (roofP && wallP.length) {
        const wTotal = wallP.reduce((a, x) => a + Math.max(1, Math.round(x.pcs)), 0);
        const capColW = wallP[0].cap.pcsPerCol;
        const c1Pcs = Math.min(capColW, wTotal);
        col1.push({ label: wallP[0].label, pcs: c1Pcs, roof: false, hMm: Math.round(c1Pcs * wallP[0].cap.stepMm) });
        const rPcs = Math.max(1, Math.round(roofP.pcs));
        col2.push({ label: roofP.label, pcs: rPcs, roof: true, hMm: Math.round(rPcs * roofP.cap.stepMm) });
        const remW = wTotal - c1Pcs;
        if (remW > 0) {
          col2.push({ label: wallP[0].label, pcs: remW, roof: false, hMm: Math.round(remW * wallP[0].cap.stepMm) });
        }
      } else {
        parts.forEach((p, idx) => {
          const pcs = Math.max(1, Math.round(p.pcs));
          const target = idx % 2 === 0 ? col1 : col2;
          target.push({ label: p.label, pcs, roof: p.roof, hMm: Math.round(pcs * p.cap.stepMm) });
        });
      }
    }

    const ox = 56;
    const oy = 32;
    const wBox = 310;
    const hBox = 300;
    const doorH = 2597;
    const scale = hBox / doorH;
    const colW = 132;
    const c1X = ox + 18;
    const c2X = ox + wBox - 18 - colW;

    const drawCol = (items, x) => {
      let curY = oy + hBox;
      let totalMm = 0;
      let svg = '';
      items.forEach((seg) => {
        const segH = Math.max(28, Math.round(seg.hMm * scale));
        curY -= segH;
        totalMm += seg.hMm;
        const fill = seg.roof ? 'url(#cs_hatch)' : '#f8fafc';
        svg += '<rect x="' + x + '" y="' + curY + '" width="' + colW + '" height="' + segH + '" fill="' + fill + '" stroke="#0f172a" stroke-width="1.3"/>';
        // 绘出分层细线增强真实层叠感
        const lines = Math.min(10, Math.max(2, Math.round(seg.pcs / 2)));
        for (let i = 1; i < lines; i++) {
          const ly = curY + (segH * i) / lines;
          svg += '<line x1="' + x + '" y1="' + ly.toFixed(1) + '" x2="' + (x + colW) + '" y2="' + ly.toFixed(1) + '" stroke="#94a3b8" stroke-width="0.6"/>';
        }
        svg += '<rect x="' + (x + colW / 2 - 36) + '" y="' + (curY + segH / 2 - 14) + '" width="72" height="28" rx="3" fill="#fff" opacity=".92"/>';
        svg += '<text x="' + (x + colW / 2) + '" y="' + (curY + segH / 2 - 2) + '" text-anchor="middle" font-size="10.5" font-weight="700" fill="#0f172a">' + seg.label + '</text>';
        svg += '<text x="' + (x + colW / 2) + '" y="' + (curY + segH / 2 + 11) + '" text-anchor="middle" font-size="10" fill="#334155">' + (isEn ? ('~ ' + seg.pcs + ' pcs') : ('约 ' + seg.pcs + ' 张')) + '</text>';
      });
      return { svg, topY: curY, totalMm };
    };

    const d1 = drawCol(col1, c1X);
    const d2 = drawCol(col2, c2X);

    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 470 390" width="470" height="390" style="width:100%;height:auto;display:block">' +
      '<defs>' +
        '<pattern id="cs_hatch" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">' +
          '<rect width="8" height="8" fill="#e2e8f0"/><line x1="0" y1="0" x2="0" y2="8" stroke="#64748b" stroke-width="1"/>' +
        '</pattern>' +
        '<marker id="csarr" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse"><path d="M 0 1.5 L 10 5 L 0 8.5 z" fill="#334155"/></marker>' +
      '</defs>' +
      '<text x="' + (c1X + colW / 2) + '" y="22" text-anchor="middle" font-size="10.5" fill="#334155">' + (isEn ? 'Col. 1 (Left)' : '第一列（左）') + '</text>' +
      '<text x="' + (c2X + colW / 2) + '" y="22" text-anchor="middle" font-size="10.5" fill="#334155">' + (isEn ? 'Col. 2 (Right)' : '第二列（右）') + '</text>' +
      '<rect x="' + (ox - 10) + '" y="' + (oy - 4) + '" width="' + (wBox + 20) + '" height="' + (hBox + 8) + '" fill="#cbd5e1" stroke="#0f172a" stroke-width="1.8"/>' +
      '<rect x="' + ox + '" y="' + oy + '" width="' + wBox + '" height="' + hBox + '" fill="#ffffff" stroke="#0f172a" stroke-width="1.4"/>' +
      d1.svg + d2.svg +
      '<line x1="22" y1="' + oy + '" x2="22" y2="' + (oy + hBox) + '" stroke="#334155" stroke-width="1" marker-start="url(#csarr)" marker-end="url(#csarr)"/>' +
      '<text x="16" y="' + (oy + hBox / 2) + '" text-anchor="middle" font-size="10" fill="#334155" transform="rotate(-90 16 ' + (oy + hBox / 2) + ')">' + (isEn ? '2597 (Door H)' : '2597 (门高)') + '</text>' +
      (d2.totalMm ? '<line x1="' + (ox + wBox + 24) + '" y1="' + d2.topY + '" x2="' + (ox + wBox + 24) + '" y2="' + (oy + hBox) + '" stroke="#334155" stroke-width="1" marker-start="url(#csarr)" marker-end="url(#csarr)"/><text x="' + (ox + wBox + 34) + '" y="' + ((d2.topY + oy + hBox) / 2) + '" text-anchor="middle" font-size="9.5" fill="#334155" transform="rotate(-90 ' + (ox + wBox + 34) + ' ' + ((d2.topY + oy + hBox) / 2) + ')">≈' + d2.totalMm + (isEn ? ' (Col. 2)' : ' (第二列)') + '</text>' : '') +
      (d1.totalMm ? '<line x1="' + (ox + wBox + 48) + '" y1="' + d1.topY + '" x2="' + (ox + wBox + 48) + '" y2="' + (oy + hBox) + '" stroke="#334155" stroke-width="1" marker-start="url(#csarr)" marker-end="url(#csarr)"/><text x="' + (ox + wBox + 58) + '" y="' + ((d1.topY + oy + hBox) / 2) + '" text-anchor="middle" font-size="9.5" fill="#334155" transform="rotate(-90 ' + (ox + wBox + 58) + ' ' + ((d1.topY + oy + hBox) / 2) + ')">≈' + d1.totalMm + (isEn ? ' (Col. 1)' : ' (第一列)') + '</text>' : '') +
      '<line x1="' + ox + '" y1="' + (oy + hBox + 18) + '" x2="' + (ox + wBox) + '" y2="' + (oy + hBox + 18) + '" stroke="#334155" stroke-width="1" marker-start="url(#csarr)" marker-end="url(#csarr)"/>' +
      '<text x="' + (ox + wBox / 2) + '" y="' + (oy + hBox + 33) + '" text-anchor="middle" font-size="10.5" fill="#334155">' + (isEn ? '2340 (Door W)' : '2340 (门宽)') + '</text>' +
      '<rect x="' + (ox + 18) + '" y="' + (oy + hBox + 42) + '" width="18" height="10" fill="#f8fafc" stroke="#0f172a" stroke-width="1"/>' +
      '<text x="' + (ox + 42) + '" y="' + (oy + hBox + 51) + '" font-size="10" fill="#334155">' + (isEn ? 'Wall Panel (Concealed Flat)' : '墙面板（暗钉纯平）') + '</text>' +
      '<rect x="' + (ox + 186) + '" y="' + (oy + hBox + 42) + '" width="18" height="10" fill="url(#cs_hatch)" stroke="#0f172a" stroke-width="1"/>' +
      '<text x="' + (ox + 210) + '" y="' + (oy + hBox + 51) + '" font-size="10" fill="#334155">' + (isEn ? 'Roof Panel (42mm High-Rib)' : '屋面板（42mm高波）') + '</text>' +
    '</svg>';
  }

  function templateCss() {
    return (
      '.qt-doc-page{background:#ffffff;color:#111827;border:1px solid #cbd5e1;border-radius:8px;padding:24px 28px;margin-bottom:18px;box-shadow:0 2px 10px rgba(15,23,42,.06);font-family:Inter,"Noto Sans SC","Microsoft YaHei",sans-serif}' +
      '.qt-doc-brand{display:flex;align-items:flex-start;justify-content:space-between;gap:12px;border-bottom:2.5px solid #163a70;padding-bottom:10px;margin-bottom:14px}' +
      '.qt-doc-logo{font-size:20px;font-weight:900;letter-spacing:.02em;color:#0b4ea2;white-space:nowrap}' +
      '.qt-doc-co{flex:1;text-align:center;line-height:1.4}' +
      '.qt-doc-co h3{margin:0;font-size:15.5px;font-weight:700;color:#111827}' +
      '.qt-doc-co .en{font-size:12.5px;font-weight:700;color:#1f2937}' +
      '.qt-doc-co .addr{font-size:10.5px;color:#4b5563;margin-top:2px}' +
      '.qt-doc-title{text-align:center;margin:8px 0 12px}' +
      '.qt-doc-title h1{margin:0;font-size:21px;font-weight:800;color:#163a70;letter-spacing:.04em}' +
      '.qt-doc-title small{display:block;font-size:11.5px;color:#64748b;letter-spacing:.12em;margin-top:2px}' +
      '.qt-doc-meta,.qt-doc-tbl{width:100%;border-collapse:collapse;font-size:12px;margin-bottom:12px}' +
      '.qt-doc-meta td{border:1px solid #cbd5e1;padding:6px 9px}' +
      '.qt-doc-meta td.lbl{background:#f1f5f9;font-weight:600;width:13%;color:#1e293b}' +
      '.qt-doc-meta td.val{width:37%;color:#0f172a}' +
      '.qt-doc-tbl th{background:#163a70;color:#ffffff;padding:8px 7px;border:1px solid #163a70;font-weight:600;text-align:center}' +
      '.qt-doc-tbl td{border:1px solid #cbd5e1;padding:7px 8px;vertical-align:middle;color:#0f172a}' +
      '.qt-doc-tbl tr.grp td{background:#eef2f7;font-weight:700;color:#0f172a}' +
      '.qt-doc-tbl tr.sub td{background:#fafbfc;font-weight:700}' +
      '.qt-doc-tbl tr.tot td{background:#163a70;color:#ffffff;font-weight:700;font-size:13.5px;border-color:#163a70;padding:9px 10px}' +
      '.qt-doc-tbl .num{text-align:right;font-variant-numeric:tabular-nums}' +
      '.qt-doc-tbl .ctr{text-align:center}' +
      '.qt-doc-tbl .spec-lines{font-size:11.5px;line-height:1.55;color:#334155}' +
      '.qt-doc-notes{font-size:11.5px;line-height:1.65;color:#1e293b;margin-top:8px}' +
      '.qt-doc-notes b{display:block;color:#163a70;margin-bottom:4px;font-size:12px}' +
      '.qt-doc-notes ol{margin:0;padding-left:18px}' +
      '.qt-draw-item{margin-bottom:22px}' +
      '.qt-draw-item h4{margin:0 0 8px;font-size:13px;color:#163a70}' +
      '.qt-draw-box svg,.qt-draw-box img{width:100%;max-height:240px;height:auto;object-fit:contain;display:block}' +
      '.qt-draw-cap{text-align:center;font-size:12.5px;font-weight:700;text-decoration:underline;margin-top:6px;color:#0f172a}' +
      '.qt-bp-frame{border:2px solid #0f172a;padding:12px 14px;background:#ffffff}' +
      '.qt-bp-grid{display:grid;grid-template-columns:1fr 1fr;gap:14px;align-items:start}' +
      '.qt-bp-tbl{width:100%;border-collapse:collapse;font-size:11.5px;margin:6px 0 10px}' +
      '.qt-bp-tbl th{background:#f1f5f9;border:1px solid #334155;padding:5px 6px;font-weight:700}' +
      '.qt-bp-tbl td{border:1px solid #334155;padding:4px 6px;text-align:center}' +
      '.qt-tb{width:100%;border-collapse:collapse;font-size:11px;margin-top:8px}' +
      '.qt-tb td{border:1.5px solid #0f172a;padding:4px 6px}' +
      '@media (max-width:860px){.qt-bp-grid{grid-template-columns:1fr}}'
    );
  }

  function renderFormalPages(q, state) {
    const isEn = state.lang === 'en';
    const cur = q.currency || 'CNY';
    const fx = Math.max(0.01, Number(q.fx_rate || 7.1));
    const sym = curSym(cur);
    const loadPlan = computeLoadingPlan(q.items, isEn);
    const quoteDate = new Date().toISOString().slice(0, 10);
    const quoteNo = q.quote_no || ('DW-' + quoteDate.replace(/-/g, ''));

    const buckets = { roof: [], wall: [], single: [], other: [], fee: [] };
    (q.items || []).forEach((it) => {
      buckets[classifyGroup(it)].push(it);
    });

    const packFeeCny = Number(state.prefs.packFeeCny || 4500);
    const autoPackCount = loadPlan.totalContainers;
    const autoPackUnit = cur === 'CNY' ? packFeeCny : (packFeeCny / fx);
    const im = (q.install_meta && typeof q.install_meta === 'object') ? q.install_meta : {};
    const freightPerBox = Number(q.freight_per_box || im.freight_per_box || 0);
    const freightCnt = Number(q.freight_containers || im.freight_containers || autoPackCount || 0);
    const freightVal = Number(q.freight_total || (freightPerBox > 0 ? freightPerBox * freightCnt : 0) || 0);
    const installVal = cur === 'CNY' ? (Number(q.install_fee_usd || 0) * fx) : Number(q.install_fee_usd || 0);
    const manualPalletCny = Number(q.pallet_fee_total || 0);

    const groupDefs = [
      { key: 'roof', zh: '屋面板', en: 'Roof Panels' },
      { key: 'wall', zh: '墙面板', en: 'Wall Panels' },
      { key: 'single', zh: '单层压型板与楼承板', en: 'Single Corrugated & Decking Panels' },
      { key: 'other', zh: '夹芯及幕墙板材', en: 'Cladding & Curtain Panels' },
    ];
    const cnNums = ['一', '二', '三', '四', '五'];
    let grpSeq = 0;
    let grandTotal = 0;
    let tableRowsHtml = '';

    groupDefs.forEach((gd) => {
      const arr = buckets[gd.key];
      if (!arr.length) return;
      const gTitle = (isEn ? ('Section ' + (grpSeq + 1) + ': ' + gd.en) : (cnNums[grpSeq] + '、' + gd.zh));
      grpSeq += 1;
      tableRowsHtml += '<tr class="grp"><td colspan="8">' + esc(gTitle) + '</td></tr>';
      let gSub = 0;
      arr.forEach((it, idx) => {
        const unitP = Number(it.unit_price_fx || 0);
        const amt = Number(it.subtotal_fx || (unitP * Number(it.qty_sqm || 0)));
        gSub += amt;
        const sp = parseItemSpecs(it, state.profiles, state.prefs);
        const itemTitle = isEn ? enPanelLabel(it, true) : it.profile_name;
        const prObj = it.params || {};
        const rowCoat = it.coating_spec || prObj.coating_spec || sp.coatingLine;
        const specHtml = (it.panel_kind === 'sandwich' || sp.coreT >= 40) ? (
          isEn
            ? ('Outer: ' + sp.outerT + ' mm color-coated steel<br>Color: ' + esc((state.prefs.color || 'RAL 9010').replace(/^暂按\s*|（.*?）/g, '')) + '<br>Inner: ' + sp.innerT + ' mm steel<br>Core: ' + enCoreWord(sp.coreLabel) + ' ' + sp.coreDens + ' kg/m³')
            : ('外板：' + sp.outerT + ' mm ' + esc(sp.matName) + '<br>外板颜色：' + esc(sp.colorLine) + '<br>内板：' + sp.innerT + ' mm 钢板<br>芯材：' + esc(sp.coreLabel) + ' ' + sp.coreDens + ' kg/m³（暂定）')
        ) : esc(it.spec_summary || '');
        tableRowsHtml += '<tr>' +
          '<td class="ctr">' + (idx + 1) + '</td>' +
          '<td><b>' + esc(itemTitle) + '</b></td>' +
          '<td class="spec-lines">' + specHtml + '</td>' +
          '<td class="ctr">' + esc(rowCoat) + '</td>' +
          '<td class="ctr">' + (isEn ? 'sqm' : '㎡') + '</td>' +
          '<td class="num" style="color:#1d4ed8;font-weight:600">' + fmtMoney(it.qty_sqm) + '</td>' +
          '<td class="num" style="color:#1d4ed8;font-weight:600">' + fmtMoney(unitP) + '</td>' +
          '<td class="num"><b>' + fmtMoney(amt) + '</b></td>' +
        '</tr>';
      });
      grandTotal += gSub;
      tableRowsHtml += '<tr class="sub"><td colspan="7" class="num">' + (isEn ? 'Subtotal' : '小计') + '</td><td class="num">' + fmtMoney(gSub) + '</td></tr>';
    });

    // 包装与附加费用组
    const extraRows = [];
    const palletPackCount = Number(q.freight_containers || im.pallet_containers || im.freight_containers || autoPackCount || 0);
    if (state.includePackingRow && palletPackCount > 0 && packFeeCny > 0) {
      const pAmt = autoPackUnit * palletPackCount;
      extraRows.push({
        name: isEn ? 'Steel Pallet Packing' : '钢托盘包装',
        spec: isEn ? ('Charged by 40HQ mixed loading plan (' + palletPackCount + ' x 40HQ)') : '按 40HQ 混装方案计费',
        unit: isEn ? 'CNTR' : '柜',
        qty: palletPackCount,
        qtyIsInt: true,
        unitP: autoPackUnit,
        amt: pAmt,
      });
    } else if (manualPalletCny > 0) {
      const mAmt = cur === 'CNY' ? manualPalletCny : (manualPalletCny / fx);
      extraRows.push({ name: isEn ? 'Steel Pallet Packing' : '钢托盘包装', spec: isEn ? 'Export steel pallet packing' : '出口钢托盘包装', unit: isEn ? 'Lot' : '项', qty: 1, qtyIsInt: true, unitP: mAmt, amt: mAmt });
    }
    buckets.fee.forEach((f) => {
      extraRows.push({ name: f.profile_name, spec: f.spec_summary, unit: isEn ? 'Lot' : '项', qty: f.qty_sqm, qtyIsInt: true, unitP: f.unit_price_fx, amt: f.subtotal_fx });
    });
    if (freightPerBox > 0 && freightCnt > 0) {
      const fAmt = Math.round(freightPerBox * freightCnt * 100) / 100;
      extraRows.push({
        name: isEn ? 'Ocean Freight (40HQ)' : '国际海运费 (40HQ)',
        spec: (q.incoterm || 'CIF') + ' ' + (q.port || '') + (isEn ? ' · Per 40HQ container' : ' · 按 40HQ 集装箱计费'),
        unit: isEn ? '40HQ' : '箱(40HQ)',
        qty: freightCnt,
        qtyIsInt: true,
        unitP: freightPerBox,
        amt: fAmt,
      });
    } else if (freightVal > 0) {
      extraRows.push({ name: isEn ? 'Ocean Freight' : '国际海运费', spec: esc(q.incoterm || 'CIF') + ' ' + esc(q.port || ''), unit: isEn ? 'Lot' : '票', qty: 1, qtyIsInt: true, unitP: freightVal, amt: freightVal });
    }
    if (installVal > 0) {
      extraRows.push({ name: isEn ? 'Installation Supervision' : '海外安装指导费', spec: isEn ? 'Technical supervision package' : '工程师现场安装指导服务', unit: isEn ? 'Lot' : '项', qty: 1, qtyIsInt: true, unitP: installVal, amt: installVal });
    }
    if (extraRows.length) {
      const gTitle = isEn ? ('Section ' + (grpSeq + 1) + ': Packing & Logistics') : (cnNums[Math.min(4, grpSeq)] + '、包装与交付');
      tableRowsHtml += '<tr class="grp"><td colspan="8">' + esc(gTitle) + '</td></tr>';
      let pSub = 0;
      extraRows.forEach((er, idx) => {
        pSub += er.amt;
        tableRowsHtml += '<tr>' +
          '<td class="ctr">' + (idx + 1) + '</td>' +
          '<td><b>' + esc(er.name) + '</b></td>' +
          '<td class="spec-lines">' + esc(er.spec) + '</td>' +
          '<td class="ctr">-</td>' +
          '<td class="ctr">' + esc(er.unit) + '</td>' +
          '<td class="num" style="color:#1d4ed8;font-weight:600">' + (er.qtyIsInt ? fmtInt(er.qty) : fmtMoney(er.qty)) + '</td>' +
          '<td class="num" style="color:#1d4ed8;font-weight:600">' + fmtMoney(er.unitP) + '</td>' +
          '<td class="num"><b>' + fmtMoney(er.amt) + '</b></td>' +
        '</tr>';
      });
      grandTotal += pSub;
      tableRowsHtml += '<tr class="sub"><td colspan="7" class="num">' + (isEn ? 'Subtotal' : '小计') + '</td><td class="num">' + fmtMoney(pSub) + '</td></tr>';
    }

    const defaultTitle = state.prefs.docTitle || (loadPlan.roofSqm + loadPlan.wallSqm > 0 && buckets.single.length === 0 ? '岩棉夹芯板报价单' : '金属围护系统报价单');
    const enTitle = 'PROJECT QUOTATION';
    const tradeLabel = isEn
      ? ((q.incoterm || 'EXW') + ' ' + (q.port || 'Factory / Tianjin') + ' (' + cur + ')')
      : (cur === 'CNY'
        ? ((q.incoterm || 'EXW') + '（工厂交货），人民币含税价')
        : ((q.incoterm || 'FOB') + ' ' + (q.port || 'Tianjin') + ' (' + cur + ')'));
    const enProjSummary = (loadPlan.roofSqm > 0 || loadPlan.wallSqm > 0)
      ? ('Insulated Sandwich Panels (' + (loadPlan.roofSqm > 0 ? 'Roof' : '') + (loadPlan.roofSqm > 0 && loadPlan.wallSqm > 0 ? ' + ' : '') + (loadPlan.wallSqm > 0 ? 'Wall' : '') + ')')
      : 'Metal Building Cladding System';
    const projSummary = isEn
      ? enProjSummary
      : (q.title || ((q.items[0] ? q.items[0].profile_name : '金属围护板材') + (q.items.length > 1 ? ' 等 ' + q.items.length + ' 项' : '')));
    const totalLabel = isEn
      ? ('Grand Total (' + cur + ')')
      : (cur === 'CNY' ? '含税总价（人民币 CNY）' : ('报价总计（' + cur + '）'));
    const priceHdr = isEn
      ? ('Unit Price<br>(' + cur + ')')
      : (cur === 'CNY' ? '含税单价<br>(元)' : ('报价单价<br>(' + cur + ')'));
    const amtHdr = isEn
      ? ('Amount<br>(' + cur + ')')
      : (cur === 'CNY' ? '含税金额<br>(元)' : ('报价金额<br>(' + cur + ')'));

    const cleanCoatEn = (state.prefs.coating || 'AZ100, PE').replace(/，涂层：/g, ', Coating: ');
    const cleanColorEn = (state.prefs.color || 'RAL 9010 (Pure White)').replace(/^暂按\s*/g, '').replace(/（纯白色）/g, ' (Pure White)');
    const noteLines = isEn ? [
      'Scope of supply covers the cladding panels and export steel pallet packing listed above. Total panel area: ' + fmtMoney(loadPlan.totalSqm) + ' sqm.',
      'Coating & color per specification (' + cleanCoatEn + ', ' + cleanColorEn + '), subject to final confirmed color sample.',
      'Reference panel length ' + loadPlan.lenM + ' m, effective width ' + loadPlan.effW.toFixed(1) + ' m. Final invoicing subject to shop drawing take-off.',
      'Price basis: ' + (q.incoterm || 'FOB') + ' ' + (q.port || '') + ' in ' + cur + '. Validity: ' + (q.valid_days || 15) + ' days.',
      'Delivery schedule and payment terms to be mutually confirmed in formal sales contract.',
      (state.showLoading && loadPlan.totalContainers ? 'Container packing calculated for ' + loadPlan.totalContainers + ' x 40HQ containers; see Page 3 Loading Blueprint.' : 'Packing & loading schedule subject to final shipping arrangement.'),
      (state.showDrawings ? 'Profile cross-section drawings attached in Page 2 Appendix.' : 'Profile drawings available upon request.'),
    ] : [
      '供货范围为上述板材及钢托盘包装。板材面积合计 ' + fmtMoney(loadPlan.totalSqm) + ' ㎡。',
      '外板均按 ' + (state.prefs.coating || 'AZ100，涂层：PE') + '，颜色 ' + (state.prefs.color || '暂按 RAL 9010（纯白色）') + '，以双方确认色板为准。',
      '板长 ' + loadPlan.lenM + ' m，有效宽度 ' + loadPlan.effW.toFixed(1) + ' m。最终排板及结算面积以确认清单为准。',
      (cur === 'CNY' ? '本报价为人民币 ' + (q.incoterm || 'EXW') + ' 含税价（含 13% 增值税），运费另议。' : ('本报价按 ' + (q.incoterm || 'FOB') + ' ' + (q.port || '') + ' 计价（币种 ' + cur + '，有效期 ' + (q.valid_days || 15) + ' 天）。')),
      '提货地点、交期及付款条件由双方在正式合同中另行确认。',
      (state.showLoading && loadPlan.totalContainers ? ('包装按 ' + loadPlan.totalContainers + ' × 40HQ 计价' + (loadPlan.tailMixed && loadPlan.tailMixed.parts.length > 1 ? ('，第 ' + loadPlan.tailMixed.idx + ' 柜混装多种板材') : '') + '。装柜示意图见附页「装柜示意图」。') : '装柜明细与包装方案以实际发运安排为准。'),
      (state.showDrawings ? '板材详细断面尺寸见下方附页板型图。' : '板材详细板型断面图可随时从工作台板型库导出。'),
    ];

    const wb = window.tdBrand || {};
    const coCn = wb.company_cn || '北京多维艾斯特国际工程技术有限公司';
    const coEn = wb.company_en || 'Beijing Duowei EISPT International Project Technology Co., Ltd';
    const coAddr = wb.company_addr || 'Building No. 4, Block 8, 188 West Road, South 4th Ring Road, Fengtai District, Beijing, P.R. China';
    const coContact = wb.company_contact || 'Tel: 0086-10-56305105  |  Fax: 0086-10-56305078  |  Mobile: +86 13706129109  |  Email: tangshizhang@duowei.net.cn';
    const logoTextEn = (wb.company_en || '').toLowerCase().includes('duowei') ? 'DUOWEI' : (wb.app_name || 'QUOTATION');
    const logoTextZh = (wb.company_cn || '').includes('多维') ? 'DUOWEI 多维' : (wb.app_name || coCn);

    const absOrigin = (typeof location !== 'undefined' && location.origin) ? location.origin : '';
    const realLogoUrl = absOrigin + (wb.has_custom_logo ? wb.logo_url : '/static/duowei_logo.png');

    let page1 = '';
    if (state.showPage1 !== false) {
      page1 =
      '<div class="qt-doc-page" id="qtPrintP1">' +
        '<div class="qt-doc-brand">' +
          '<div class="qt-doc-logo"><img src="' + esc(realLogoUrl) + '" alt="DUOWEI" style="max-height:38px;max-width:155px;object-fit:contain;display:block"></div>' +
          '<div class="qt-doc-co">' +
            (isEn ? '' : '<h3>' + esc(coCn) + '</h3>') +
            '<div class="en">' + esc(coEn) + '</div>' +
            '<div class="addr">' + esc(coAddr) + '<br>' + esc(coContact) + '</div>' +
          '</div>' +
          '<div style="width:92px"></div>' +
        '</div>' +
        '<div class="qt-doc-title"><h1>' + esc(isEn ? enTitle : defaultTitle) + '</h1><small>' + (isEn ? 'COMMERCIAL OFFER SHEET' : 'QUOTATION') + '</small></div>' +
        '<table class="qt-doc-meta">' +
          '<tr><td class="lbl">' + (isEn ? 'Customer' : '客户名称') + '</td><td class="val">' + esc(q.customer_name || (isEn ? 'Valued Client' : '华利国贸 / 待填客户')) + '</td><td class="lbl">' + (isEn ? 'Date' : '报价日期') + '</td><td class="val">' + quoteDate + '</td></tr>' +
          '<tr><td class="lbl">' + (isEn ? 'Trade Term' : '报价方式') + '</td><td class="val">' + esc(tradeLabel) + '</td><td class="lbl">' + (isEn ? 'Quote No.' : '报价编号') + '</td><td class="val">' + esc(quoteNo) + '</td></tr>' +
          '<tr><td class="lbl">' + (isEn ? 'Project' : '项目内容') + '</td><td class="val">' + esc(projSummary) + '</td><td class="lbl">' + (isEn ? 'Contact' : '报价联系人') + '</td><td class="val">' + esc(state.prefs.contact || 'Andrew Tang') + '</td></tr>' +
        '</table>' +
        '<table class="qt-doc-tbl">' +
          '<thead><tr><th style="width:38px">' + (isEn ? 'No.' : '序号') + '</th><th style="width:125px">' + (isEn ? 'Item' : '项目名称') + '</th><th>' + (isEn ? 'Specification' : '规格、型号') + '</th><th style="width:108px">' + (isEn ? 'Coating' : '镀层 / 涂层') + '</th><th style="width:44px">' + (isEn ? 'Unit' : '单位') + '</th><th style="width:76px">' + (isEn ? 'Qty' : '数量') + '</th><th style="width:86px">' + priceHdr + '</th><th style="width:98px">' + amtHdr + '</th></tr></thead>' +
          '<tbody>' +
            (tableRowsHtml || '<tr><td colspan="8" class="ctr">' + (isEn ? 'No quotation items yet' : '暂无报价明细') + '</td></tr>') +
            '<tr class="tot"><td colspan="7" class="num">' + esc(totalLabel) + '</td><td class="num">' + sym + fmtMoney(grandTotal) + '</td></tr>' +
          '</tbody>' +
        '</table>' +
        '<div class="qt-doc-notes"><b>' + (isEn ? 'Remarks' : '报价备注') + '</b><ol>' +
          noteLines.map((ln) => '<li>' + esc(ln) + '</li>').join('') +
        '</ol></div>' +
      '</div>';
    }

    // Page 2: 去重展示所有涉及版型的 3D 实体图 + 2D CAD 断面图或自定义图纸
    let page2 = '';
    if (state.showDrawings) {
      const seen = {};
      const uniq = [];
      (q.items || []).forEach((it) => {
        if (it.profile_code === 'SMALL-ORDER-FEE' || /^(STEEL|CLAD|OPEN)-/.test(it.profile_code || '')) return;
        const prof = (state.profiles || []).find((p) => p.code === it.profile_code) || {};
        const shapeHint = isRoofItem(it) && (it.panel_kind === 'sandwich' || (it.core_thickness_mm || 0) >= 40)
          ? 'sandwich_roof'
          : (isWallItem(it) && (it.panel_kind === 'sandwich' || (it.core_thickness_mm || 0) >= 40) ? 'sandwich_wall_flat' : '');
        const key = (it.profile_code || it.profile_name) + '_' + shapeHint;
        if (seen[key]) return;
        seen[key] = true;
        const caption = isEn
          ? (shapeHint === 'sandwich_roof'
            ? 'Roof Sandwich Panel — Type I Profile'
            : (shapeHint === 'sandwich_wall_flat' ? 'Wall Sandwich Panel — Concealed Flat Type I' : (enPanelLabel(it, true) + ' Cross-Section')))
          : (shapeHint === 'sandwich_roof'
            ? '屋面夹芯板 I 型板型图'
            : (shapeHint === 'sandwich_wall_flat' ? '墙面夹芯板暗钉 I 型板型图（纯平）' : (prof.name || it.profile_name || '板型断面图')));
        const ovObj = Object.assign(
          { lang: isEn ? 'en' : 'zh', enTitle: caption },
          shapeHint ? {
            shape: shapeHint,
            core_thickness_mm: it.core_thickness_mm || it.thickness_mm || 100,
            effective_width_mm: it.width_mm || 1000,
          } : {}
        );
        let drawingHtml = '';
        if (prof.custom_image) {
          drawingHtml = '<img src="/api/quote/profile/image?file=' + encodeURIComponent(prof.custom_image) + '" alt="' + esc(caption) + '">';
        } else {
          const cad2d = window.tdBuildProfileSvg
            ? window.tdBuildProfileSvg(Object.keys(prof).length ? prof : it.profile_name, false, ovObj)
            : '';
          const hdFile = shapeHint === 'sandwich_roof'
            ? 'sw_roof_1.webp'
            : ((shapeHint === 'sandwich_wall_flat' && !prof.render_image) ? 'sw_pu_2side.webp' : (prof.render_image || ''));
          const renderImgUrl = hdFile
            ? ('/api/quote/render?file=' + encodeURIComponent(hdFile))
            : (window.TDPanel3D ? window.TDPanel3D.renderDataUrl(Object.keys(prof).length ? prof : it.profile_name, ovObj, { width: 640, height: 360 }) : '');
          drawingHtml = renderImgUrl
            ? ('<div style="display:grid;grid-template-columns:1fr 1.35fr;gap:12px;align-items:center">' +
                '<div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:6px;padding:8px"><img src="' + renderImgUrl + '" alt="' + esc(caption) + ' 3D"></div>' +
                '<div>' + cad2d + '</div>' +
              '</div>')
            : cad2d;
        }
        uniq.push({ caption, drawingHtml });
      });
      if (uniq.length) {
        page2 = '<div class="qt-doc-page qt-print-break" id="qtPrintP2">' +
          uniq.map((u, idx) =>
            '<div class="qt-draw-item">' +
              '<h4>' + (isEn ? ('Fig. ' + (idx + 1)) : ('附图 ' + (idx + 1))) + ' &nbsp; ' + esc(u.caption) + '</h4>' +
              '<div class="qt-draw-box">' + u.drawingHtml + '</div>' +
              '<div class="qt-draw-cap">' + esc(u.caption) + '</div>' +
            '</div>'
          ).join('') +
        '</div>';
      }
    }

    // Page 3: 40HQ 装柜示意图（横版蓝图）
    let page3 = '';
    if (state.showLoading && loadPlan.containers.length) {
      const lenMm = Math.round(loadPlan.lenM * 1000);
      const tailIdx = loadPlan.tailMixed ? loadPlan.tailMixed.idx : loadPlan.containers.length;
      const explainList = isEn ? [
        'Panel length ' + loadPlan.lenM.toFixed(2) + ' m, effective width ' + loadPlan.effW.toFixed(1) + ' m; each panel equals ' + (loadPlan.lenM * loadPlan.effW).toFixed(2) + ' sqm.',
        loadPlan.containers.length > 1
          ? ('Containers 1–' + (loadPlan.containers.length - 1) + ' are dedicated by panel type; Container #' + tailIdx + ' is loaded in dual parallel columns.')
          : 'All cargo loaded into 1 x 40HQ in dual parallel columns.',
        'Sheet counts in the mixed tail container are area-converted and subject to final factory cutting list.',
        'Inner 40HQ dimensions referenced at 12032 x 2340 x 2597 mm; verify against actual container prior to stuffing.',
        'Stack heights are estimated values including steel pallets and corner protectors; verify stacking & lashing on site.',
      ] : [
        '板长 ' + loadPlan.lenM.toFixed(2) + ' m，有效宽度 ' + loadPlan.effW.toFixed(1) + ' m，每张折合 ' + (loadPlan.lenM * loadPlan.effW).toFixed(2) + ' ㎡。',
        loadPlan.containers.length > 1
          ? ('第 1–' + (loadPlan.containers.length - 1) + ' 柜按板型整柜分装；第 ' + tailIdx + ' 柜两列并排配载。')
          : '全部货物共装入 1 × 40HQ，两列并排配载。',
        '尾柜张数按面积折算，最终以工厂实际下料清单为准。',
        '柜内尺寸按 40HQ 常用参考值（12032×2340×2597 mm）取用，装柜前按实际柜型复核。',
        '堆高为估算值；包件含钢托盘及护角，装柜前由工厂实测确认，并确认叠放顺序、支承及加固方式。',
      ];
      const bpSubHdr = isEn
        ? ((q.customer_name ? q.customer_name + ' · ' : '') + 'Panel L ' + loadPlan.lenM.toFixed(2) + ' m · Total ' + loadPlan.totalContainers + ' x 40HQ')
        : (esc(q.customer_name || '客户项目') + ' · 板长 ' + loadPlan.lenM.toFixed(2) + ' m · 共 ' + loadPlan.totalContainers + ' × 40HQ');
      const bpTotalSummary = isEn
        ? (loadPlan.roofSqm > 0 && loadPlan.wallSqm > 0 ? ('Roof ' + fmtMoney(loadPlan.roofSqm) + ' sqm / Wall ' + fmtMoney(loadPlan.wallSqm) + ' sqm') : projSummary)
        : (loadPlan.roofSqm > 0 && loadPlan.wallSqm > 0 ? ('屋面板 ' + fmtMoney(loadPlan.roofSqm) + ' ㎡ / 墙面板 ' + fmtMoney(loadPlan.wallSqm) + ' ㎡') : projSummary);

      page3 = '<div class="qt-doc-page qt-print-break qt-print-land" id="qtPrintP3">' +
        '<div class="qt-bp-frame">' +
          '<div class="qt-bp-grid">' +
            '<div>' +
              '<h2 style="margin:0;font-size:17px;color:#0f172a">' + (isEn ? '40HQ Container Loading Blueprint' : '40HQ 装柜示意图') + '</h2>' +
              '<div class="hint" style="margin-bottom:8px">' + bpSubHdr + '</div>' +
              '<b style="font-size:12px">' + (isEn ? '1. Container Loading Schedule' : '一、装柜清单') + '</b>' +
              '<table class="qt-bp-tbl"><thead><tr><th>' + (isEn ? 'No.' : '柜号') + '</th><th>' + (isEn ? 'Cargo' : '装载内容') + '</th><th>' + (isEn ? 'Pcs' : '张数') + '</th><th>' + (isEn ? 'Area (sqm)' : '面积（㎡）') + '</th></tr></thead><tbody>' +
                loadPlan.containers.map((ct) =>
                  '<tr><td>' + ct.idx + '</td><td>' + esc(ct.label) + '</td><td>' + esc(ct.pcsText) + '</td><td style="text-align:right">' + esc(ct.areaText || fmtMoney(ct.areaSqm)) + '</td></tr>'
                ).join('') +
                '<tr style="font-weight:700;background:#f8fafc"><td>' + (isEn ? 'Total' : '合计') + '</td><td>' + esc(bpTotalSummary) + '</td><td>—</td><td style="text-align:right">' + fmtMoney(loadPlan.totalSqm) + '</td></tr>' +
              '</tbody></table>' +
              '<b style="font-size:12px">' + (isEn ? '2. Loading Notes' : '二、说明') + '</b>' +
              '<ol style="margin:4px 0 10px 16px;padding:0;font-size:11px;line-height:1.55;color:#334155">' +
                explainList.map((t) => '<li>' + esc(t) + '</li>').join('') +
              '</ol>' +
              '<b style="font-size:12px">' + (isEn ? '4. Side Elevation · Length Direction (Unit: mm)' : '四、侧视 · 长度方向（单位：mm）') + '</b>' +
              '<div style="border:1px solid #cbd5e1;margin-top:4px;padding:4px">' + buildSideViewSvg(loadPlan.lenM, isEn) + '</div>' +
            '</div>' +

            '<div>' +
              '<b style="font-size:12px">' + (isEn ? ('3. Container #' + tailIdx + ' · Door-End Cross-Section (Unit: mm)') : ('三、第 ' + tailIdx + ' 柜 · 柜门方向断面（单位：mm）')) + '</b>' +
              '<div style="margin-top:4px">' + buildCrossSectionSvg(loadPlan.tailMixed, isEn) + '</div>' +
              '<table class="qt-tb">' +
                '<tr><td rowspan="5" style="width:42%;vertical-align:middle"><div style="font-size:18px;font-weight:900;color:#0b4ea2">' + esc(isEn ? logoTextEn : logoTextZh) + '</div>' + (isEn ? '' : '<div style="font-size:10.5px;font-weight:700;margin-top:4px">' + esc(coCn) + '</div>') + '<div style="font-size:9.5px;color:#475569">' + esc(coEn) + '</div></td>' +
                '<td style="width:16%;font-weight:600">' + (isEn ? 'Project' : '工程名称') + '</td><td>' + esc((q.customer_name ? q.customer_name + ' ' : '') + projSummary) + '</td></tr>' +
                '<tr><td style="font-weight:600">' + (isEn ? 'Drawing' : '图 名') + '</td><td><b>' + (isEn ? '40HQ Loading Blueprint' : '40HQ 装柜示意图') + '</b></td></tr>' +
                '<tr><td style="font-weight:600">' + (isEn ? 'Dwg No.' : '图 号') + '</td><td>' + esc(quoteNo + '-ZG-01') + '</td></tr>' +
                '<tr><td style="font-weight:600">' + (isEn ? 'Scale' : '比 例') + '</td><td>' + (isEn ? 'Schematic (L=' + lenMm + 'mm)' : '示意 (L=' + lenMm + 'mm)') + '</td></tr>' +
                '<tr><td style="font-weight:600">' + (isEn ? 'Date / By' : '日期/编制') + '</td><td>' + quoteDate + ' · ' + esc(state.prefs.contact || 'Andrew Tang') + '</td></tr>' +
              '</table>' +
            '</div>' +
          '</div>' +
        '</div>' +
      '</div>';
    }

    return page1 + page2 + page3;
  }

  function printFormalHtml(pagesHtml, title) {
    const win = window.open('', '_blank', 'width=1100,height=850');
    if (!win) {
      toast('浏览器拦截了打印窗口，已为您直接触发当前页打印');
      return window.print();
    }
    win.document.open();
    win.document.write(
      '<!doctype html><html><head><meta charset="utf-8"><title>' + esc(title || '多维正式报价单') + '</title><style>' +
      '@page{size:A4 portrait;margin:10mm}' +
      '@page land{size:A4 landscape;margin:8mm}' +
      'body{margin:0;padding:10px;background:#fff;font-family:Inter,"Noto Sans SC","Microsoft YaHei",sans-serif}' +
      templateCss() +
      '.qt-doc-page{border:0;box-shadow:none;margin:0;padding:8px}' +
      '.qt-print-break{page-break-before:always;break-before:page}' +
      '.qt-print-land{page:land}' +
      '</style></head><body>' + pagesHtml +
      '<script>window.onload=function(){setTimeout(function(){window.print();},260);};</' + 'script></body></html>'
    );
    win.document.close();
  }

  window.tdOpenFormalQuotation = function (quote, opts) {
    opts = opts || {};
    const q = quote || {};
    const saved = loadTplPrefs();
    const onlyLoad = !!opts.onlyLoading;
    const state = {
      lang: opts.lang || 'zh',
      showPage1: !onlyLoad,
      showDrawings: onlyLoad ? false : opts.includeDrawings !== false,
      showLoading: opts.includeLoading !== false,
      includePackingRow: opts.includePackingRow !== false,
      fullscreen: false,
      profiles: opts.profiles || [],
      prefs: {
        contact: saved.contact || 'Andrew Tang',
        coating: saved.coating || 'AZ100，涂层：PE',
        color: saved.color || '暂按 RAL 9010（纯白色）',
        packFeeCny: opts.packFeeCny !== undefined
          ? Math.max(0, Number(opts.packFeeCny))
          : (q.pallet_per_box !== undefined && q.pallet_per_box !== null
            ? Math.max(0, Number(q.pallet_per_box))
            : (saved.packFeeCny !== undefined && saved.packFeeCny !== null ? Math.max(0, Number(saved.packFeeCny)) : 4500)),
        docTitle: saved.docTitle || '',
      },
    };

    const drawer = $('drawer');
    if (!drawer) return;
    drawer.classList.remove('v7-reader-wide', 'v7-reader-full');
    drawer.classList.add('v7-drawer-wide');
    $('drawerTitle').textContent = opts.drawerTitle || ('官方三页式正式报价单预览 · ' + (q.quote_no || '新报价'));
    $('drawerFoot').hidden = true;

    const repaint = () => {
      if (state.fullscreen) drawer.classList.add('v7-reader-full');
      else drawer.classList.remove('v7-reader-full');

      const printBtnLabel = onlyLoad ? '打印 / 导出 40HQ 装柜蓝图 PDF' : '打印 / 导出 3页正式 PDF';
      $('drawerBody').innerHTML =
        '<style id="qtTplStyle">' + templateCss() + '</style>' +
        '<div class="v7-subnav" style="margin-bottom:10px">' +
          '<div class="v7-seg-tabs">' +
            '<button type="button" class="v7-seg-btn' + (state.lang === 'zh' ? ' on' : '') + '" data-tpl-lang="zh">中文正式版 (多维标准)</button>' +
            '<button type="button" class="v7-seg-btn' + (state.lang === 'en' ? ' on' : '') + '" data-tpl-lang="en">English Export Formal</button>' +
          '</div>' +
          '<div class="head-actions">' +
            '<button type="button" class="btn btn-sm btn-primary" id="btnFpPrint">' + printBtnLabel + '</button>' +
            (!onlyLoad ? '<button type="button" class="btn btn-sm" id="btnFpExportXlsx">导出可编辑 Excel (.xlsx)</button>' : '') +
            (typeof opts.copyBrief === 'function' ? '<button type="button" class="btn btn-sm" id="btnFpCopyEn">复制英文简报</button>' : '') +
            '<button type="button" class="btn btn-sm" id="btnFpFull">' + (state.fullscreen ? '退出全屏' : '全屏预览') + '</button>' +
          '</div>' +
        '</div>' +
        '<div class="qt-tpl-bar">' +
          (onlyLoad ? '' : '<label class="v7-check-row"><input type="checkbox" id="tplChkDraw"' + (state.showDrawings ? ' checked' : '') + '><span>附页1：板型断面图</span></label>') +
          '<label class="v7-check-row"><input type="checkbox" id="tplChkLoad"' + (state.showLoading ? ' checked' : '') + '><span>' + (onlyLoad ? '显示 40HQ 装柜示意图' : '附页2：40HQ 装柜示意图') + '</span></label>' +
          (onlyLoad ? '' : '<label class="v7-check-row"><input type="checkbox" id="tplChkPack"' + (state.includePackingRow ? ' checked' : '') + '><span>第1页自动计入钢托盘包装行</span></label>') +
          '<label class="field" style="min-width:120px"><span>报价联系人</span><input class="input tpl-pref-inp" data-pk="contact" value="' + esc(state.prefs.contact) + '"></label>' +
          '<label class="field" style="min-width:110px"><span>单柜包装(元)</span><input type="number" class="input tpl-pref-inp" data-pk="packFeeCny" value="' + esc(state.prefs.packFeeCny) + '"></label>' +
          '<label class="field" style="min-width:150px"><span>外板镀层/涂层</span><input class="input tpl-pref-inp" data-pk="coating" value="' + esc(state.prefs.coating) + '"></label>' +
          '<label class="field" style="min-width:160px"><span>外板颜色</span><input class="input tpl-pref-inp" data-pk="color" value="' + esc(state.prefs.color) + '"></label>' +
        '</div>' +
        '<div id="qtTplPages">' + renderFormalPages(q, state) + '</div>';

      const bar = $('drawerBody');
      bar.onchange = (e) => {
        if (e.target.id === 'tplChkDraw') { state.showDrawings = e.target.checked; repaint(); return; }
        if (e.target.id === 'tplChkLoad') { state.showLoading = e.target.checked; repaint(); return; }
        if (e.target.id === 'tplChkPack') { state.includePackingRow = e.target.checked; repaint(); return; }
        if (e.target.classList.contains('tpl-pref-inp')) {
          const k = e.target.dataset.pk;
          state.prefs[k] = k === 'packFeeCny' ? (+e.target.value || 0) : e.target.value;
          if (k === 'packFeeCny') q.pallet_per_box = state.prefs.packFeeCny;
          saveTplPrefs(state.prefs);
          const pBox = $('qtTplPages');
          if (pBox) pBox.innerHTML = renderFormalPages(q, state);
        }
      };
    };

    $('drawerBody').onclick = (e) => {
      const lb = e.target.closest('[data-tpl-lang]');
      if (lb) { state.lang = lb.dataset.tplLang; repaint(); return; }
      if (e.target.id === 'btnFpPrint') {
        printFormalHtml(renderFormalPages(q, state), (q.quote_no || 'DUOWEI') + '_正式报价单');
        return;
      }
      if (e.target.id === 'btnFpExportXlsx' && window.tdExportFormalQuoteXlsx) {
        window.tdExportFormalQuoteXlsx(q, {
          lang: state.lang,
          prefs: Object.assign({}, state.prefs, {
            includePackingRow: state.includePackingRow,
            showDrawings: state.showDrawings,
            showLoading: state.showLoading,
          }),
        });
        return;
      }
      if (e.target.id === 'btnFpFull') { state.fullscreen = !state.fullscreen; repaint(); return; }
      if (e.target.id === 'btnFpCopyEn' && typeof opts.copyBrief === 'function') {
        opts.copyBrief();
      }
    };

    repaint();
    drawer.classList.add('show');
    $('drawerMask').classList.add('show');
    document.body.classList.add('drawer-overlay');
  };

  window.tdEstimate40HQCount = (items) => computeLoadingPlan(items, false).totalContainers;
})();
