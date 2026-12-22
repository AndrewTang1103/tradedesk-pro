/* 外贸工作台 v7.1：独立可检索版型库与可编辑可复制 CAD 板型图工作台 */
(function () {
  'use strict';

  const THEMES = {
    blueprint: { stroke: '#124076', fill: '#dceafa', core: '#edf5fd', dim: '#2563eb', bg: '#ffffff', ink: '#0f172a', muted: '#475569' },
    steel: { stroke: '#27323f', fill: '#e2e8f0', core: '#f1f5f9', dim: '#0284c7', bg: '#ffffff', ink: '#0f172a', muted: '#475569' },
    emerald: { stroke: '#0f5132', fill: '#d1fae5', core: '#ecfdf5', dim: '#059669', bg: '#ffffff', ink: '#0f172a', muted: '#475569' },
  };

  let state = {
    sub: 'catalog',
    profiles: [],
    formulas: [],
    categories: [],
    cat: '',
    kind: '',
    filterFlag: '',
    q: '',
    viewMode: 'cards',
    float3d: true,
    studioCode: '',
    studioMode: '3d',
    manualPage: 1,
    manualRot: 0,
    manualZoom: false,
    manualInfo: null,
  };

  function inferShape(p) {
    const diag = (p && p.diagram) || {};
    if (diag.shape) return diag.shape;
    const text = ((p.code || '') + ' ' + (p.name || '') + ' ' + (p.category || '')).toLowerCase();
    if (p.panel_kind === 'truss' || text.includes('桁架') || text.includes('td')) return 'truss';
    if (p.panel_kind === 'sandwich' || text.includes('夹芯') || text.includes('岩棉') || text.includes('pu') || text.includes('pir')) {
      if (text.includes('屋面') || text.includes('高波') || text.includes('瓦楞')) return 'sandwich_roof';
      if (text.includes('纯平') || text.includes('暗钉') || text.includes('隐钉') || text.includes('墙面')) return 'sandwich_wall_flat';
      return 'sandwich';
    }
    if (text.includes('锁边') || text.includes('470') || text.includes('430') || text.includes('400') || text.includes('65-')) return 'standing_seam';
    if (text.includes('楼承') || text.includes('yx') || text.includes('闭口') || text.includes('开口')) return 'deck';
    if (text.includes('760') || text.includes('角驰') || text.includes('弧') || text.includes('836')) return 'corrugated';
    return 'trapezoid';
  }

  function defaultParams(p) {
    const diag = (p && p.diagram) || {};
    const shape = inferShape(p);
    const effW = +(diag.effective_width_mm || p.effective_width_mm || 1000);
    const rawW = +(diag.uncoiled_width_mm || p.uncoiled_width_mm || Math.round(effW * 1.18));
    const thk = +(diag.thickness_mm || p.default_thickness || 0.5);
    let waveCount = +(diag.wave_count || 0);
    let waveHeight = +(diag.wave_height_mm || 0);
    let coreThk = +(diag.core_thickness_mm || 0);
    if (!waveCount) {
      waveCount = shape === 'standing_seam' ? 2 : shape === 'truss' ? 3 : shape === 'deck' ? 3 : shape === 'sandwich' ? 4 : 4;
    }
    if (!waveHeight) {
      waveHeight = shape === 'standing_seam' ? 65 : shape === 'truss' ? 120 : shape === 'deck' ? 51 : shape === 'sandwich' ? 50 : 35;
    }
    if (!coreThk && shape === 'sandwich') coreThk = 50;
    return {
      shape,
      effective_width_mm: effW,
      uncoiled_width_mm: rawW,
      thickness_mm: thk,
      core_thickness_mm: coreThk || 50,
      wave_height_mm: waveHeight,
      wave_count: Math.max(1, Math.min(12, Math.round(waveCount))),
      pitch_mm: +(diag.pitch_mm || Math.round(effW / Math.max(1, waveCount))),
      note: diag.note !== undefined ? String(diag.note) : (p.process_note || ''),
      theme: diag.theme && THEMES[diag.theme] ? diag.theme : 'blueprint',
      colorId: diag.colorId || '',
      cutaway: diag.cutaway !== undefined ? !!diag.cutaway : true,
      interlock: !!diag.interlock,
    };
  }

  function svgEsc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;')
      .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  function buildProfileSvg(prof, overrides, compact) {
    const pr = Object.assign({}, defaultParams(prof), overrides || {});
    const isEn = pr.lang === 'en';
    const th = THEMES[pr.theme] || THEMES.blueprint;
    const uid = String((prof && prof.code) || 'p').replace(/[^A-Za-z0-9_-]/g, '_') + (compact ? '_c' : '_s');
    const W = 900;
    const H = compact ? 360 : 440;
    const left = 84;
    const right = W - 124;
    const span = right - left;
    const baseY = compact ? 210 : 250;
    const n = pr.wave_count;
    const pitch = span / n;
    const hPx = Math.max(24, Math.min(108, pr.wave_height_mm * 0.92));
    const topY = baseY - hPx;
    const sh = pr.shape;

    let geometry = '';
    if (sh === 'sandwich_roof') {
      const cPx = Math.max(36, Math.min(82, pr.core_thickness_mm * 0.65));
      const ribH = 34;
      const wTop = baseY - cPx;
      let topPts = `${left - 18},${wTop - 10} ${left},${wTop}`;
      const waves = 3;
      const wPitch = span / waves;
      for (let i = 0; i < waves; i++) {
        const cx = left + wPitch * (i + 0.5);
        topPts += ` ${cx - 42},${wTop} ${cx - 26},${wTop - ribH} ${cx + 26},${wTop - ribH} ${cx + 42},${wTop}`;
      }
      topPts += ` ${right - 22},${wTop} ${right - 14},${wTop - ribH} ${right + 12},${wTop - ribH} ${right + 22},${wTop - 6}`;
      const polyPts = `${left},${wTop} ` + topPts.split(' ').slice(1, -1).join(' ') + ` ${right},${wTop} ${right},${baseY} ${left},${baseY}`;
      geometry =
        `<polygon points="${polyPts}" fill="url(#vhatch_${uid})" stroke="${th.stroke}" stroke-width="2" stroke-linejoin="round"/>` +
        `<polyline points="${topPts}" fill="none" stroke="${th.stroke}" stroke-width="3.6" stroke-linejoin="round"/>` +
        `<line x1="${left}" y1="${baseY}" x2="${right}" y2="${baseY}" stroke="${th.stroke}" stroke-width="3.6"/>` +
        `<line x1="${left}" y1="${wTop}" x2="${right}" y2="${wTop}" stroke="${th.stroke}" stroke-width="1.2" opacity=".45"/>`;
    } else if (sh === 'sandwich_wall_flat') {
      const cPx = Math.max(40, Math.min(92, pr.core_thickness_mm * 0.78));
      const wTop = baseY - cPx;
      const bodyPts = `${left},${wTop} ${right - 46},${wTop} ${right - 46},${wTop + 14} ${right},${wTop + 14} ${right},${baseY - 12} ${right - 28},${baseY - 12} ${right - 28},${baseY} ${left + 16},${baseY} ${left + 16},${baseY - 16} ${left},${baseY - 16}`;
      geometry =
        `<polygon points="${bodyPts}" fill="url(#vhatch_${uid})" stroke="${th.stroke}" stroke-width="2.4" stroke-linejoin="round"/>` +
        `<polyline points="${left - 14},${wTop - 12} ${left},${wTop} ${right - 46},${wTop}" fill="none" stroke="${th.stroke}" stroke-width="3.6"/>` +
        `<line x1="${left + 16}" y1="${baseY}" x2="${right - 28}" y2="${baseY}" stroke="${th.stroke}" stroke-width="3.6"/>` +
        `<rect x="${(left + right) / 2 - 115}" y="${wTop + cPx * 0.5 - 12}" width="230" height="22" rx="4" fill="${th.bg}" opacity=".9"/>` +
        `<text x="${(left + right) / 2}" y="${wTop + cPx * 0.5 + 3}" text-anchor="middle" font-family="Inter,Noto Sans SC,Microsoft YaHei,sans-serif" font-size="12" font-weight="600" fill="${th.ink}">${isEn ? 'Flat Surface / Concealed-Screw Joint' : '板面纯平 / 隐藏式暗钉企口搭接'}</text>`;
    } else if (sh === 'sandwich') {
      const cPx = Math.max(28, Math.min(100, pr.core_thickness_mm * 0.88));
      const cTop = baseY - cPx;
      const ribH = 12;
      let topPts = `${left},${cTop}`;
      for (let i = 0; i < n; i++) {
        const x0 = left + i * pitch;
        topPts += ` ${x0 + pitch * 0.14},${cTop} ${x0 + pitch * 0.24},${cTop - ribH} ${x0 + pitch * 0.56},${cTop - ribH} ${x0 + pitch * 0.66},${cTop}`;
      }
      topPts += ` ${right},${cTop} ${right},${baseY} ${left},${baseY}`;
      geometry =
        `<polygon points="${topPts}" fill="url(#hatch_${uid})" stroke="${th.stroke}" stroke-width="2.4" stroke-linejoin="round"/>` +
        `<polyline points="${topPts.split(' ').slice(0, -2).join(' ')}" fill="none" stroke="${th.stroke}" stroke-width="4"/>` +
        `<line x1="${left}" y1="${baseY}" x2="${right}" y2="${baseY}" stroke="${th.stroke}" stroke-width="4"/>`;
    } else if (sh === 'truss') {
      const tPx = Math.max(58, Math.min(115, pr.wave_height_mm * 0.78));
      const trussTop = baseY - tPx;
      let botPts = `${left},${baseY}`;
      let wires = '';
      for (let i = 0; i < n; i++) {
        const x0 = left + i * pitch;
        const cx = x0 + pitch * 0.5;
        botPts += ` ${x0 + pitch * 0.12},${baseY} ${x0 + pitch * 0.22},${baseY - 14} ${x0 + pitch * 0.78},${baseY - 14} ${x0 + pitch * 0.88},${baseY}`;
        wires += `<polyline points="${x0 + pitch * 0.15},${baseY} ${cx},${trussTop} ${x0 + pitch * 0.85},${baseY}" fill="none" stroke="${th.stroke}" stroke-width="2.6" stroke-linejoin="round"/>`;
        wires += `<circle cx="${cx}" cy="${trussTop}" r="5.5" fill="${th.fill}" stroke="${th.stroke}" stroke-width="2.2"/>`;
        wires += `<circle cx="${x0 + pitch * 0.15}" cy="${baseY - 4}" r="4.5" fill="${th.fill}" stroke="${th.stroke}" stroke-width="2"/>`;
        wires += `<circle cx="${x0 + pitch * 0.85}" cy="${baseY - 4}" r="4.5" fill="${th.fill}" stroke="${th.stroke}" stroke-width="2"/>`;
      }
      botPts += ` ${right},${baseY}`;
      geometry =
        `<line x1="${left + 12}" y1="${trussTop}" x2="${right - 12}" y2="${trussTop}" stroke="${th.dim}" stroke-width="3" stroke-dasharray="6,4"/>` +
        wires +
        `<polyline points="${botPts}" fill="none" stroke="${th.stroke}" stroke-width="4.2" stroke-linejoin="round"/>`;
    } else if (sh === 'standing_seam') {
      let pts = `${left},${baseY}`;
      let caps = '';
      for (let i = 0; i <= n; i++) {
        const x = left + i * pitch;
        pts += ` ${x - 6},${baseY} ${x - 4},${topY} ${x + 4},${topY} ${x + 6},${baseY}`;
        caps += `<rect x="${x - 8}" y="${topY - 6}" width="16" height="12" rx="3" fill="${th.fill}" stroke="${th.stroke}" stroke-width="2.4"/>`;
      }
      pts += ` ${right},${baseY}`;
      geometry =
        `<rect x="${left}" y="${baseY - 10}" width="${span}" height="10" fill="${th.fill}" opacity=".55"/>` +
        `<polyline points="${pts}" fill="none" stroke="${th.stroke}" stroke-width="3.8" stroke-linejoin="round"/>` + caps;
    } else if (sh === 'deck') {
      let pts = `${left},${baseY}`;
      for (let i = 0; i < n; i++) {
        const x0 = left + i * pitch;
        pts += ` ${x0 + pitch * 0.16},${baseY} ${x0 + pitch * 0.28},${topY} ${x0 + pitch * 0.72},${topY} ${x0 + pitch * 0.84},${baseY}`;
      }
      pts += ` ${right},${baseY}`;
      const bandPts = pts + ` ${right},${baseY + 8} ${left},${baseY + 8}`;
      geometry =
        `<polygon points="${bandPts}" fill="${th.fill}" opacity=".55"/>` +
        `<polyline points="${pts}" fill="none" stroke="${th.stroke}" stroke-width="4.2" stroke-linejoin="round"/>`;
    } else if (sh === 'corrugated') {
      let d = `M ${left} ${baseY - hPx * 0.5}`;
      for (let i = 0; i < n; i++) {
        const x0 = left + i * pitch;
        const xMid = x0 + pitch * 0.5;
        const x1 = x0 + pitch;
        d += ` Q ${x0 + pitch * 0.25} ${topY} ${xMid} ${baseY - hPx * 0.5} Q ${x0 + pitch * 0.75} ${baseY} ${x1} ${baseY - hPx * 0.5}`;
      }
      geometry = `<path d="${d}" fill="none" stroke="${th.stroke}" stroke-width="4.2" stroke-linecap="round"/>`;
    } else {
      let pts = `${left},${baseY}`;
      for (let i = 0; i < n; i++) {
        const x0 = left + i * pitch;
        pts += ` ${x0 + pitch * 0.14},${baseY} ${x0 + pitch * 0.27},${topY} ${x0 + pitch * 0.55},${topY} ${x0 + pitch * 0.68},${baseY}`;
      }
      pts += ` ${right},${baseY}`;
      const areaPts = pts + ` ${right},${baseY + 9} ${left},${baseY + 9}`;
      geometry =
        `<polygon points="${areaPts}" fill="${th.fill}" opacity=".6"/>` +
        `<polyline points="${pts}" fill="none" stroke="${th.stroke}" stroke-width="4.2" stroke-linejoin="round"/>`;
    }

    const geomTopY = sh === 'sandwich_roof'
      ? (baseY - Math.max(36, Math.min(82, pr.core_thickness_mm * 0.65)) - 34)
      : sh === 'sandwich_wall_flat'
        ? (baseY - Math.max(40, Math.min(92, pr.core_thickness_mm * 0.78)))
        : sh === 'sandwich'
          ? (baseY - Math.max(28, Math.min(100, pr.core_thickness_mm * 0.88)) - 12)
          : sh === 'truss'
            ? (baseY - Math.max(58, Math.min(115, pr.wave_height_mm * 0.78)))
            : topY;
    const dimTopY = Math.max(34, geomTopY - 38);
    const heightLabel = (sh === 'sandwich' || sh === 'sandwich_roof' || sh === 'sandwich_wall_flat')
      ? (isEn ? `Core ${pr.core_thickness_mm} mm` : `芯材厚 ${pr.core_thickness_mm} mm`)
      : (isEn ? `Rib H ${pr.wave_height_mm} mm` : `波高 ${pr.wave_height_mm} mm`);
    const gridLines = compact ? '' : (
      `<line x1="${left}" y1="${dimTopY}" x2="${left}" y2="${baseY + 26}" stroke="${th.dim}" stroke-width="1" stroke-dasharray="4,4" opacity=".45"/>` +
      `<line x1="${right}" y1="${dimTopY}" x2="${right}" y2="${baseY + 26}" stroke="${th.dim}" stroke-width="1" stroke-dasharray="4,4" opacity=".45"/>`
    );

    const titleText = isEn ? (pr.enTitle || prof.code || 'Profile Cross-Section') : `${prof.code || ''} · ${prof.name || ''}`;
    const specLineText = isEn
      ? `Uncoiled: ${pr.uncoiled_width_mm} mm  |  Gauge: ${pr.thickness_mm} mm  |  Waves: ${n}`
      : `材质：${prof.material || '彩钢板'}  |  展开宽度：${pr.uncoiled_width_mm} mm  |  默认板厚：${pr.thickness_mm} mm  |  波数：${n} 波${pr.note ? '  |  ' + pr.note.slice(0, 26) : ''}`;
    const footerBlock = compact ? '' : (
      `<rect x="36" y="${H - 96}" width="${W - 72}" height="70" rx="10" fill="${th.core}" stroke="${th.stroke}" stroke-width="1.2" opacity=".95"/>` +
      `<text x="54" y="${H - 65}" font-family="Inter,Noto Sans SC,Microsoft YaHei,sans-serif" font-size="16" font-weight="700" fill="${th.ink}">${svgEsc(titleText)}</text>` +
      `<text x="54" y="${H - 41}" font-family="Inter,Noto Sans SC,Microsoft YaHei,sans-serif" font-size="13" fill="${th.muted}">${svgEsc(specLineText)}</text>` +
      `<text x="${W - 54}" y="${H - 52}" text-anchor="end" font-family="Inter,Noto Sans SC,Microsoft YaHei,sans-serif" font-size="13" font-weight="700" fill="${th.dim}">${isEn ? 'DUOWEI ENVELOPE' : 'DUOWEI 多维围护'}</text>`
    );

    return (
      `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}">` +
        `<defs>` +
          `<pattern id="hatch_${uid}" width="12" height="12" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">` +
            `<rect width="12" height="12" fill="${th.core}"/>` +
            `<line x1="0" y1="0" x2="0" y2="12" stroke="${th.dim}" stroke-width="1.4" opacity=".32"/>` +
          `</pattern>` +
          `<pattern id="vhatch_${uid}" width="7" height="12" patternUnits="userSpaceOnUse">` +
            `<rect width="7" height="12" fill="${th.core}"/>` +
            `<line x1="3.5" y1="0" x2="3.5" y2="12" stroke="${th.stroke}" stroke-width="0.9" opacity=".24"/>` +
          `</pattern>` +
          `<marker id="arr_${uid}" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">` +
            `<path d="M 0 1.5 L 10 5 L 0 8.5 z" fill="${th.dim}"/>` +
          `</marker>` +
        `</defs>` +
        `<rect width="${W}" height="${H}" rx="12" fill="${th.bg}"/>` +
        gridLines +
        `<line x1="${left}" y1="${dimTopY}" x2="${right}" y2="${dimTopY}" stroke="${th.dim}" stroke-width="2" marker-start="url(#arr_${uid})" marker-end="url(#arr_${uid})"/>` +
        `<rect x="${W / 2 - 110}" y="${dimTopY - 14}" width="220" height="24" rx="12" fill="${th.bg}"/>` +
        `<text x="${W / 2}" y="${dimTopY + 4}" text-anchor="middle" font-family="Inter,Noto Sans SC,Microsoft YaHei,sans-serif" font-size="15" font-weight="700" fill="${th.dim}">${isEn ? 'Cover Width' : '有效宽度'} ${pr.effective_width_mm} mm</text>` +
        `<line x1="${right + 28}" y1="${geomTopY}" x2="${right + 28}" y2="${baseY}" stroke="${th.dim}" stroke-width="1.8" marker-start="url(#arr_${uid})" marker-end="url(#arr_${uid})"/>` +
        `<text x="${right + 36}" y="${(geomTopY + baseY) / 2 + 5}" font-family="Inter,Noto Sans SC,Microsoft YaHei,sans-serif" font-size="13" font-weight="600" fill="${th.dim}">${heightLabel}</text>` +
        geometry +
        (compact ? `<text x="${W / 2}" y="${H - 22}" text-anchor="middle" font-family="Inter,Noto Sans SC,Microsoft YaHei,sans-serif" font-size="14" font-weight="600" fill="${th.muted}">${isEn ? `Uncoiled ${pr.uncoiled_width_mm} mm · Gauge ${pr.thickness_mm} mm · H ${pr.wave_height_mm} mm` : `展宽 ${pr.uncoiled_width_mm} mm · 厚 ${pr.thickness_mm} mm · 波高 ${pr.wave_height_mm} mm`}</text>` : '') +
        footerBlock +
      `</svg>`
    );
  }

  function svgToPngBlob(svgText, width, height) {
    return new Promise((resolve, reject) => {
      const svgBlob = new Blob([svgText], { type: 'image/svg+xml;charset=utf-8' });
      const url = URL.createObjectURL(svgBlob);
      const img = new Image();
      img.onload = () => {
        try {
          const canvas = document.createElement('canvas');
          canvas.width = width || 1260;
          canvas.height = height || 616;
          const ctx = canvas.getContext('2d');
          ctx.fillStyle = '#ffffff';
          ctx.fillRect(0, 0, canvas.width, canvas.height);
          ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
          URL.revokeObjectURL(url);
          canvas.toBlob((blob) => {
            if (blob) resolve(blob);
            else reject(new Error('PNG 编码失败'));
          }, 'image/png');
        } catch (err) {
          URL.revokeObjectURL(url);
          reject(err);
        }
      };
      img.onerror = () => { URL.revokeObjectURL(url); reject(new Error('SVG 渲染失败')); };
      img.src = url;
    });
  }

  function imgUrlToPngBlob(imgUrl) {
    return new Promise((resolve, reject) => {
      const img = new Image();
      img.crossOrigin = 'anonymous';
      img.onload = () => {
        try {
          const canvas = document.createElement('canvas');
          canvas.width = img.naturalWidth || 1200;
          canvas.height = img.naturalHeight || 800;
          const ctx = canvas.getContext('2d');
          ctx.fillStyle = '#ffffff';
          ctx.fillRect(0, 0, canvas.width, canvas.height);
          ctx.drawImage(img, 0, 0);
          canvas.toBlob((blob) => {
            if (blob) resolve(blob);
            else reject(new Error('图片导出 PNG 失败'));
          }, 'image/png');
        } catch (err) { reject(err); }
      };
      img.onerror = () => reject(new Error('图片加载失败'));
      img.src = imgUrl;
    });
  }

  function hdRenderToPngBlob(imgUrl, prof) {
    return new Promise((resolve, reject) => {
      const img = new Image();
      img.crossOrigin = 'anonymous';
      img.onload = () => {
        try {
          const w = 1440;
          const h = 900;
          const cv = document.createElement('canvas');
          cv.width = w;
          cv.height = h;
          const ctx = cv.getContext('2d');
          ctx.fillStyle = '#ffffff';
          ctx.fillRect(0, 0, w, h);
          const padX = 80;
          const padTop = 54;
          const padBot = 104;
          const availW = w - padX * 2;
          const availH = h - padTop - padBot;
          const nw = img.naturalWidth || 1200;
          const nh = img.naturalHeight || 800;
          const scale = Math.min(availW / nw, availH / nh);
          const dw = Math.round(nw * scale);
          const dh = Math.round(nh * scale);
          ctx.drawImage(img, Math.round((w - dw) * 0.5), Math.round(padTop + (availH - dh) * 0.5), dw, dh);
          ctx.fillStyle = '#0f172a';
          ctx.font = '700 26px Inter, "Noto Sans SC", "Microsoft YaHei", sans-serif';
          ctx.fillText(((prof && prof.code) || '') + ' · ' + ((prof && prof.name) || ''), 48, h - 54);
          ctx.fillStyle = '#475569';
          ctx.font = '500 18px Inter, "Noto Sans SC", "Microsoft YaHei", sans-serif';
          const spec = prof ? ('有效宽 ' + prof.effective_width_mm + 'mm · 展宽 ' + prof.uncoiled_width_mm + 'mm · ' + (prof.material || '彩钢板') + ' · 26DWBXT-1') : 'DUOWEI 官方高清渲染图';
          ctx.fillText(spec, 48, h - 24);
          cv.toBlob((blob) => {
            if (blob) resolve(blob);
            else reject(new Error('渲染图导出 PNG 失败'));
          }, 'image/png');
        } catch (err) { reject(err); }
      };
      img.onerror = () => reject(new Error('高清渲染图加载失败'));
      img.src = imgUrl;
    });
  }

  function triggerBlobDownload(blob, filename) {
    const a = document.createElement('a');
    const url = URL.createObjectURL(blob);
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1500);
  }

  async function copyPngToClipboard(blob, fallbackName) {
    if (navigator.clipboard && window.ClipboardItem) {
      try {
        await navigator.clipboard.write([new ClipboardItem({ 'image/png': blob })]);
        toast('已复制高清板型图到剪贴板，可直接粘贴发给客户');
        return;
      } catch (err) {
        // 某些非 HTTPS 宿主拦截图片剪贴板写入时，自动降级为下载 PNG 文件
      }
    }
    triggerBlobDownload(blob, fallbackName);
    toast('浏览器当前限制图片剪贴板写入，已为您下载高清 PNG 板型图');
  }

  async function loadProfiles(force) {
    if (!force && state.profiles.length) return;
    const [ov, pr] = await Promise.all([
      api('/api/quote/overview'),
      api('/api/quote/profiles'),
    ]);
    if (ov && ov.ok) {
      state.categories = ov.categories || [];
    }
    if (pr && pr.ok) {
      state.profiles = pr.items || [];
    }
  }

  function filteredProfiles() {
    const kw = (state.q || '').trim().toLowerCase();
    return state.profiles.filter((p) => {
      if (state.cat && p.category !== state.cat) return false;
      if (state.kind && p.panel_kind !== state.kind) return false;
      if (state.filterFlag === 'manual' && !p.manual_page) return false;
      if (state.filterFlag === 'custom' && !p.custom_image && !(p.diagram && Object.keys(p.diagram).length)) return false;
      if (kw) {
        const hay = [
          p.code, p.name, p.category, p.material, p.process_note, p.manual_code,
          (p.variants || []).join(' '),
        ].join(' ').toLowerCase();
        if (!hay.includes(kw)) return false;
      }
      return true;
    });
  }

  function positionPfGlider(animate) {
    const bar = $('pfPillBar');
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

  function renderCatalog() {
    const list = filteredProfiles();
    const catCounts = { '': state.profiles.length };
    state.profiles.forEach((p) => {
      catCounts[p.category] = (catCounts[p.category] || 0) + 1;
    });

    const cats = [['', '全部版型']].concat((state.categories || []).map((c) => [c, c]));
    const cardsHtml = list.map((p) => {
      let thumb = '';
      if (p.custom_image) {
        thumb = '<img src="/api/quote/profile/image?file=' + encodeURIComponent(p.custom_image) + '" alt="' + esc(p.code) + '">';
      } else if (p.render_image) {
        thumb = '<img class="v7-pf-3d-img" loading="lazy" src="/api/quote/render?file=' + encodeURIComponent(p.render_image) + '" alt="' + esc(p.name) + ' 官方高清渲染">';
      } else if (window.TDPanel3D) {
        thumb = '<img class="v7-pf-3d-img" data-3d-code="' + esc(p.code) + '" data-3d-name="' + esc(p.name) + '" data-3d-kind="' + esc(p.panel_kind) + '" alt="' + esc(p.name) + ' 3D实体图">';
      } else {
        thumb = buildProfileSvg(p, null, true);
      }
      const badge = p.custom_image
        ? '<span class="tag green">自定义板型图</span>'
        : (p.render_image
          ? '<span class="tag green">官方渲染' + (p.manual_code ? ' · ' + esc(p.manual_code) : '') + '</span>'
          : (p.manual_code ? '<span class="tag blue">26DWBXT · ' + esc(p.manual_code) + '</span>' : '<span class="hint">' + esc(p.code) + '</span>'));

      return '<article class="v7-pf-card v7-3d-showcase-card">' +
        '<div class="v7-nc-top"><span class="tag neutral">' + esc(p.category || '标准板型') + '</span>' + badge + '</div>' +
        '<div class="v7-pf-canvas" data-pf-studio="' + esc(p.code) + '" style="cursor:pointer" title="移动鼠标体验 3D 视差，点击进入 3D 板型工作台">' +
          thumb + '<span class="v7-3d-pill">' + (p.render_image ? '3D 展台' : '实时 3D') + '</span>' +
        '</div>' +
        '<div><b>' + esc(p.name) + '</b> <span class="hint">(' + esc(p.code) + ')</span></div>' +
        '<div class="v7-pf-specs">' +
          '<span>展宽 <b>' + p.uncoiled_width_mm + '</b> mm</span>' +
          '<span>有效 <b>' + p.effective_width_mm + '</b> mm</span>' +
          '<span>厚 <b>' + esc((p.thickness_options || [p.default_thickness]).slice(0, 4).join('/')) + '</b> mm</span>' +
          '<span>材质 <b>' + esc(p.material) + '</b></span>' +
        '</div>' +
        '<div class="head-actions" style="margin-top:auto">' +
          '<button type="button" class="btn btn-sm btn-primary" data-pf-studio="' + esc(p.code) + '">板型图</button>' +
          '<button type="button" class="btn btn-sm" data-pf-copy="' + esc(p.code) + '">复制图</button>' +
          '<button type="button" class="btn btn-sm" data-pf-quote="' + esc(p.code) + '">去报价</button>' +
          '<button type="button" class="btn btn-sm" data-pf-edit="' + esc(p.code) + '">改参数</button>' +
        '</div>' +
      '</article>';
    }).join('');

    const tableHtml = '<div class="table-wrap"><table class="table">' +
      '<thead><tr><th>编码</th><th>版型名称</th><th>分类</th><th>材质</th><th class="num">展宽/有效(mm)</th><th>图集/标注</th><th>操作</th></tr></thead><tbody>' +
      list.map((p) =>
        '<tr><td>' + esc(p.code) + '</td><td class="cell-main">' + esc(p.name) + '</td><td>' + esc(p.category) + '</td><td>' + esc(p.material) + '</td>' +
        '<td class="num">' + p.uncoiled_width_mm + ' / ' + p.effective_width_mm + '</td>' +
        '<td>' + esc(p.custom_image ? '已传自定义图' : (p.manual_code ? '26DWBXT ' + p.manual_code : p.process_note || '-')) + '</td>' +
        '<td class="nowrap">' +
          '<button type="button" class="btn btn-sm btn-primary" data-pf-studio="' + esc(p.code) + '">板型图</button> ' +
          '<button type="button" class="btn btn-sm" data-pf-copy="' + esc(p.code) + '">复制图</button> ' +
          '<button type="button" class="btn btn-sm" data-pf-quote="' + esc(p.code) + '">去报价</button>' +
        '</td></tr>'
      ).join('') +
      '</tbody></table></div>';

    return '<div class="panel">' +
      '<div class="panel-head">' +
        '<div><h2>独立版型库中心 <span class="hint">已收录 ' + state.profiles.length + ' 款围护版型 · 支持关键词检索与 CAD 板型图编辑复制</span></h2></div>' +
        '<div class="head-actions">' +
          '<button type="button" class="btn btn-sm" id="btnPfManual">26DWBXT-1 图集 (' + ((state.manualInfo && state.manualInfo.total_pages) || 100) + '页)</button>' +
          '<button type="button" class="btn btn-sm' + (state.float3d ? ' btn-primary' : '') + '" id="btnPfFloat3d">' + (state.float3d ? '3D 悬浮展厅：开' : '3D 悬浮展厅：关') + '</button>' +
          '<button type="button" class="btn btn-sm" id="btnPfView">' + (state.viewMode === 'cards' ? '切换列表视图' : '切换图卡视图') + '</button>' +
          '<label class="btn btn-sm" style="cursor:pointer">导入版型<input type="file" id="pfImportFile" hidden accept=".xlsx,.csv"></label>' +
          '<a class="btn btn-sm" href="/api/quote/profiles/export.xlsx">导出 Excel</a>' +
          '<button type="button" class="btn btn-sm btn-primary" id="btnPfNew">+ 新增版型</button>' +
        '</div>' +
      '</div>' +
      '<div class="v7-pf-toolbar">' +
        '<div class="v7-pill-tabs" id="pfPillBar" role="tablist">' +
          '<span class="v7-pill-glider" aria-hidden="true"></span>' +
          cats.map(([cid, lb]) =>
            '<button type="button" class="v7-pill-btn' + (state.cat === cid ? ' on' : '') + '" data-pf-cat="' + esc(cid) + '">' + esc(lb) + ' (' + (catCounts[cid] || 0) + ')</button>'
          ).join('') +
        '</div>' +
        '<div class="v7-pf-controls">' +
          '<select class="select" id="pfKindSel" style="height:36px;width:136px">' +
            '<option value="">全部工艺大类</option>' +
            '<option value="single"' + (state.kind === 'single' ? ' selected' : '') + '>单层压型板</option>' +
            '<option value="sandwich"' + (state.kind === 'sandwich' ? ' selected' : '') + '>夹芯复合板</option>' +
            '<option value="truss"' + (state.kind === 'truss' ? ' selected' : '') + '>钢筋桁架楼承板</option>' +
            '<option value="curtain"' + (state.kind === 'curtain' ? ' selected' : '') + '>幕墙/特殊板</option>' +
          '</select>' +
          '<select class="select" id="pfFlagSel" style="height:36px;width:136px">' +
            '<option value="">全部图纸状态</option>' +
            '<option value="manual"' + (state.filterFlag === 'manual' ? ' selected' : '') + '>已关联 26DWBXT-1</option>' +
            '<option value="custom"' + (state.filterFlag === 'custom' ? ' selected' : '') + '>已编辑/自定义图</option>' +
          '</select>' +
          '<input type="search" class="input" id="pfSearchInput" style="width:240px;height:36px" value="' + esc(state.q) + '" placeholder="搜编码 / 型号 / 宽度 / 材质…">' +
        '</div>' +
      '</div>' +
      (list.length ? (state.viewMode === 'cards' ? '<div class="v7-pf-grid' + (state.float3d ? ' v7-3d-float-on' : '') + '">' + cardsHtml + '</div>' : tableHtml)
        : '<div class="td-empty"><b>未找到匹配版型</b>可清空搜索词或切换分类筛选。</div>') +
    '</div>';
  }

  function render() {
    const host = $('profHubBox');
    if (!host) return;
    host.innerHTML = renderCatalog();
    wireHub(host);
    if (window.TDPanel3D) window.TDPanel3D.hydrateThumbs(host, state.profiles);
    requestAnimationFrame(() => positionPfGlider(false));
  }

  async function openDiagramStudio(code) {
    const prof = state.profiles.find((x) => x.code === code) || state.profiles[0];
    if (!prof) return;
    state.studioCode = prof.code;
    const draft = defaultParams(prof);
    const views = Array.isArray(prof.render_views) ? prof.render_views : [];
    const hasHd = views.length > 0;
    state.studioMode = hasHd ? 'hd' : '3d';
    let curHdIdx = 0;
    let darkStage = false;
    let floatHd = true;
    let curPage = prof.manual_page || 1;
    let curRot = 0;
    let vp3d = null;
    const maxPages = (state.manualInfo && state.manualInfo.total_pages) || 100;

    const drawer = $('drawer');
    if (drawer) {
      drawer.classList.remove('v7-reader-wide', 'v7-reader-full');
      drawer.classList.add('v7-drawer-wide');
    }
    $('drawerTitle').textContent = '板型高清渲染与 3D 工作室 · ' + prof.code + ' ' + prof.name;
    $('drawerFoot').hidden = true;

    const dispose3d = () => {
      if (vp3d) { try { vp3d.dispose(); } catch (_) {} vp3d = null; }
    };

    const repaint = () => {
      dispose3d();
      const hasCustomImg = !!prof.custom_image;
      const modeList = hasHd
        ? [['hd', '模式一：官方高清渲染'], ['3d', '模式二：3D 交互模型'], ['svg', '模式三：2D CAD 工程断面图'], ['ref', '模式四：26DWBXT-1 原版图集 / 自定义']]
        : [['3d', '模式一：3D 交互模型'], ['svg', '模式二：2D CAD 工程断面图'], ['ref', '模式三：26DWBXT-1 原版图集 / 自定义']];
      const modeTabs =
        '<div class="v7-subnav" style="margin-bottom:10px">' +
          '<div class="v7-seg-tabs">' +
            modeList.map(([id, lb]) =>
              '<button type="button" class="v7-seg-btn' + (state.studioMode === id ? ' on' : '') + '" data-st-mode="' + id + '">' + lb + '</button>'
            ).join('') +
          '</div>' +
          '<div class="head-actions">' +
            '<button type="button" class="btn btn-sm btn-primary" id="btnStCopyPng">复制高清 PNG 到剪贴板</button>' +
            '<button type="button" class="btn btn-sm" id="btnStDownPng">下载 PNG</button>' +
            (state.studioMode === 'svg' ? '<button type="button" class="btn btn-sm" id="btnStCopySvg">复制 SVG</button>' : '') +
            '<button type="button" class="btn btn-sm" id="btnStQuote">带此版型去报价</button>' +
          '</div>' +
        '</div>';

      if (state.studioMode === 'hd' && hasHd) {
        const curView = views[curHdIdx] || views[0];
        const hdUrl = '/api/quote/render?file=' + encodeURIComponent(curView.file);
        $('drawerBody').innerHTML = modeTabs +
          '<div class="v7-studio-shell">' +
            '<div class="v7-studio-stage">' +
              '<div class="v7-hd-bar">' +
                '<div class="v7-seg-mini">' +
                  views.map((v, vi) =>
                    '<button type="button" class="v7-seg-btn' + (vi === curHdIdx ? ' on' : '') + '" data-st-hd="' + vi + '">' + esc(v.label) + '</button>'
                  ).join('') +
                '</div>' +
                '<div style="display:flex;gap:6px;flex-wrap:wrap">' +
                  '<button type="button" class="btn btn-sm' + (floatHd ? ' btn-primary' : '') + '" id="btnStFloat">' + (floatHd ? '3D 悬浮：开' : '3D 悬浮：关') + '</button>' +
                  '<button type="button" class="btn btn-sm" id="btnStBackdrop">' + (darkStage ? '浅色展台' : '深色展台') + '</button>' +
                '</div>' +
              '</div>' +
              '<div class="v7-hd-stage' + (darkStage ? ' is-dark-stage' : '') + (floatHd ? ' v7-3d-float-on' : '') + '">' +
                '<img class="v7-hd-img" id="stHdImg" src="' + hdUrl + '" alt="' + esc(prof.name) + '">' +
              '</div>' +
              '<div class="hint">多维官方工作室棚拍渲染图（透明背景 WebP）：移动鼠标可体验 3D 视差悬浮立体展示，支持切换构造视图、深/浅展台或直接复制高清 PNG 贴入报价单。</div>' +
            '</div>' +
            '<div class="v7-studio-side">' +
              '<b>版型工程参数与资产信息</b>' +
              '<div class="v7-hd-spec-list">' +
                '<div><span>版型编码</span><b>' + esc(prof.code) + '</b></div>' +
                '<div><span>版型分类</span><b>' + esc(prof.category || '-') + '</b></div>' +
                '<div><span>有效宽度</span><b>' + prof.effective_width_mm + ' mm</b></div>' +
                '<div><span>展平宽度</span><b>' + prof.uncoiled_width_mm + ' mm</b></div>' +
                '<div><span>默认厚度</span><b>' + esc((prof.thickness_options || [prof.default_thickness]).join(' / ')) + ' mm</b></div>' +
                '<div><span>参考材质</span><b>' + esc(prof.material || '彩钢板') + '</b></div>' +
                '<div><span>关联手册</span><b>' + esc(prof.manual_code ? '26DWBXT-1 · ' + prof.manual_code + ' (P' + prof.manual_page + ')' : '内部标准') + '</b></div>' +
              '</div>' +
              '<div class="hint">' + esc(prof.process_note || '支持切换 3D 实时交互模型查看任意色卡或双板搭接细节。') + '</div>' +
              '<div class="form-actions" style="margin-top:auto">' +
                '<button type="button" class="btn btn-sm btn-primary" id="btnStGo3d">切换到 3D 交互模型</button>' +
                '<button type="button" class="btn btn-sm" id="btnStGoRef">查看 26DWBXT-1 原版图纸</button>' +
              '</div>' +
            '</div>' +
          '</div>';
      } else if (state.studioMode === '3d') {
        const ralList = (window.TDPanel3D && window.TDPanel3D.RAL_COLORS) || [];
        const curColor = draft.colorId || (ralList[0] && ralList[0].id) || 'ral9010';
        $('drawerBody').innerHTML = modeTabs +
          '<div class="v7-studio-shell">' +
            '<div class="v7-studio-stage">' +
              '<div class="v7-3d-bar">' +
                '<div class="v7-seg-mini">' +
                  [['iso', '斜 45° 立体'], ['section', '断面特写'], ['top', '顶视俯瞰'], ['interlock', '双板搭接']].map(([k, lb]) =>
                    '<button type="button" class="v7-seg-btn' + ((k === 'interlock' && draft.interlock) || (k === 'iso' && !draft.interlock) ? ' on' : '') + '" data-3d-cam="' + k + '">' + lb + '</button>'
                  ).join('') +
                '</div>' +
                '<div class="v7-ral-row">' +
                  ralList.map((c) =>
                    '<button type="button" class="v7-ral-dot' + (curColor === c.id ? ' on' : '') + '" data-3d-ral="' + c.id + '" title="' + esc(c.label) + '" style="background:' + c.hex + '"></button>'
                  ).join('') +
                '</div>' +
              '</div>' +
              '<div class="v7-3d-stage" id="st3dViewport"></div>' +
              '<div class="hint">拖拽左键 360° 旋转模型，滚轮缩放视角；右上角可切换色卡涂层或查看「双板搭接」与「断面特写」，点击「复制高清 PNG」可直接贴入报价单。</div>' +
            '</div>' +
            '<form id="stDiagForm" class="v7-studio-side">' +
              '<b>3D 实体几何与材质参数</b>' +
              '<label class="field"><span>断面工艺模板</span><select class="select" name="shape">' +
                [['trapezoid', '梯形压型单板'], ['standing_seam', '直立锁边屋面板'], ['sandwich_wall_flat', '暗钉纯平夹芯板'], ['sandwich_roof', '屋面高波夹芯板'], ['sandwich', '企口夹芯复合板'], ['curtain', '伯爵/阶梯幕墙板'], ['deck', '开口/闭口楼承板'], ['truss', '钢筋桁架楼承板'], ['corrugated', '弧形波纹板']].map(([k, lb]) =>
                  '<option value="' + k + '"' + (draft.shape === k ? ' selected' : '') + '>' + lb + '</option>'
                ).join('') +
              '</select></label>' +
              '<div class="v7-studio-grid2">' +
                '<label class="field"><span>有效宽 (mm)</span><input type="number" step="1" class="input" name="effective_width_mm" value="' + esc(draft.effective_width_mm) + '"></label>' +
                '<label class="field"><span>展宽 (mm)</span><input type="number" step="1" class="input" name="uncoiled_width_mm" value="' + esc(draft.uncoiled_width_mm) + '"></label>' +
              '</div>' +
              '<div class="v7-studio-grid2">' +
                '<label class="field"><span>波高 (mm)</span><input type="number" step="1" class="input" name="wave_height_mm" value="' + esc(draft.wave_height_mm) + '"></label>' +
                '<label class="field"><span>波峰数量</span><input type="number" min="1" max="12" class="input" name="wave_count" value="' + esc(draft.wave_count) + '"></label>' +
              '</div>' +
              '<div class="v7-studio-grid2">' +
                '<label class="field"><span>基板厚 (mm)</span><input type="number" step="0.05" class="input" name="thickness_mm" value="' + esc(draft.thickness_mm) + '"></label>' +
                '<label class="field"><span>芯材厚 (mm)</span><input type="number" step="5" class="input" name="core_thickness_mm" value="' + esc(draft.core_thickness_mm) + '"></label>' +
              '</div>' +
              '<label class="chk"><input type="checkbox" name="cutaway"' + (draft.cutaway !== false ? ' checked' : '') + '> 夹芯板错层剖切外露芯材与 PU 侧封</label>' +
              '<label class="field"><span>图签工艺标注</span><input class="input" name="note" value="' + esc(draft.note) + '" placeholder="例如：360度咬合防漏水"></label>' +
              '<div class="form-actions">' +
                '<button type="submit" class="btn btn-primary btn-sm">保存 3D 与图纸参数</button>' +
              '</div>' +
            '</form>' +
          '</div>';
        const vpEl = $('st3dViewport');
        if (vpEl && window.TDPanel3D) {
          vp3d = window.TDPanel3D.mountViewport(vpEl, prof, draft);
        }
      } else if (state.studioMode === 'svg') {
        $('drawerBody').innerHTML = modeTabs +
          '<div class="v7-studio-shell">' +
            '<div class="v7-studio-stage">' +
              '<div class="v7-studio-canvas" id="stSvgStage">' + buildProfileSvg(prof, draft, false) + '</div>' +
              '<div class="hint">提示：右侧修改有效宽度、波高、波数或备注时左侧断面图实时更新；点击「复制高清 PNG 到剪贴板」即可直接 Ctrl+V 粘贴进微信、邮件或客户报价单。</div>' +
            '</div>' +
            '<form id="stDiagForm" class="v7-studio-side">' +
              '<b>图纸几何与标注编辑</b>' +
              '<label class="field"><span>断面工艺模板</span><select class="select" name="shape">' +
                [['trapezoid', '梯形压型单板'], ['standing_seam', '直立锁边屋面板'], ['sandwich_wall_flat', '暗钉纯平夹芯板'], ['sandwich_roof', '屋面高波夹芯板'], ['sandwich', '企口夹芯复合板'], ['curtain', '伯爵/阶梯幕墙板'], ['deck', '开口/闭口楼承板'], ['truss', '钢筋桁架楼承板'], ['corrugated', '弧形波纹板']].map(([k, lb]) =>
                  '<option value="' + k + '"' + (draft.shape === k ? ' selected' : '') + '>' + lb + '</option>'
                ).join('') +
              '</select></label>' +
              '<div class="v7-studio-grid2">' +
                '<label class="field"><span>有效宽 (mm)</span><input type="number" step="1" class="input" name="effective_width_mm" value="' + esc(draft.effective_width_mm) + '"></label>' +
                '<label class="field"><span>展宽 (mm)</span><input type="number" step="1" class="input" name="uncoiled_width_mm" value="' + esc(draft.uncoiled_width_mm) + '"></label>' +
              '</div>' +
              '<div class="v7-studio-grid2">' +
                '<label class="field"><span>波高 (mm)</span><input type="number" step="1" class="input" name="wave_height_mm" value="' + esc(draft.wave_height_mm) + '"></label>' +
                '<label class="field"><span>波峰数量</span><input type="number" min="1" max="12" class="input" name="wave_count" value="' + esc(draft.wave_count) + '"></label>' +
              '</div>' +
              '<div class="v7-studio-grid2">' +
                '<label class="field"><span>基板厚 (mm)</span><input type="number" step="0.05" class="input" name="thickness_mm" value="' + esc(draft.thickness_mm) + '"></label>' +
                '<label class="field"><span>芯材厚 (mm)</span><input type="number" step="5" class="input" name="core_thickness_mm" value="' + esc(draft.core_thickness_mm) + '"></label>' +
              '</div>' +
              '<label class="field"><span>图纸配色风格</span><select class="select" name="theme">' +
                [['blueprint', '工程蓝图（经典）'], ['steel', '工业灰钢（沉稳）'], ['emerald', '绿建节能（清雅）']].map(([k, lb]) =>
                  '<option value="' + k + '"' + (draft.theme === k ? ' selected' : '') + '>' + lb + '</option>'
                ).join('') +
              '</select></label>' +
              '<label class="field"><span>图签工艺标注</span><input class="input" name="note" value="' + esc(draft.note) + '" placeholder="例如：360度咬合防漏水"></label>' +
              '<div class="form-actions">' +
                '<button type="submit" class="btn btn-primary btn-sm">保存板型图参数</button>' +
              '</div>' +
            '</form>' +
          '</div>';
      } else {
        const refImgSrc = hasCustomImg
          ? ('/api/quote/profile/image?file=' + encodeURIComponent(prof.custom_image))
          : ('/api/quote/manual/page?page=' + curPage + '&rot=' + curRot + '&w=1600');
        $('drawerBody').innerHTML = modeTabs +
          '<div class="v7-studio-shell">' +
            '<div class="v7-studio-stage">' +
              '<div class="v7-manual-bar">' +
                '<div class="head-actions">' +
                  (hasCustomImg ? '<span class="tag green">当前显示：已上传自定义板型图</span>' : '<span class="tag blue">26DWBXT-1 · 第 ' + curPage + ' / ' + maxPages + ' 页' + (prof.manual_code ? ' (' + esc(prof.manual_code) + ')' : '') + '</span>') +
                '</div>' +
                '<div class="head-actions">' +
                  (!hasCustomImg ? '<button type="button" class="btn btn-sm" id="btnStPrevPg">‹ 上一页</button><button type="button" class="btn btn-sm" id="btnStNextPg">下一页 ›</button><button type="button" class="btn btn-sm" id="btnStRotPg">旋转90°</button>' : '') +
                  '<label class="btn btn-sm btn-primary" style="cursor:pointer">上传/替换板型图<input type="file" id="stUploadImg" hidden accept="image/*"></label>' +
                  (hasCustomImg ? '<button type="button" class="btn btn-sm" id="btnStClearImg">恢复手册原图</button>' : '') +
                '</div>' +
              '</div>' +
              '<div class="v7-studio-canvas"><img id="stRefImg" src="' + refImgSrc + '" alt="板型图纸" onerror="this.parentElement.innerHTML=\'<div class=\\\'td-empty\\\'><b>图纸加载失败</b>请确认后台服务已运行后点击重新加载。</div>\'"></div>' +
            '</div>' +
            '<div class="v7-studio-side">' +
              '<b>原版图集与自定义图纸</b>' +
              '<div class="hint">1. 已同步《26DWBXT-1（2026-12-01）》全 100 页矢量图集。<br>2. 如有最新工厂 CAD 截图，点击「上传/替换板型图」即可永久绑定到本版型。<br>3. 点击上方「复制高清 PNG 到剪贴板」直接截图发客户。</div>' +
              '<div><b>关联参数速览</b></div>' +
              '<div class="v7-pf-specs"><span>编码：<b>' + esc(prof.code) + '</b></span><span>有效宽：<b>' + prof.effective_width_mm + ' mm</b></span><span>展宽：<b>' + prof.uncoiled_width_mm + ' mm</b></span><span>默认厚：<b>' + prof.default_thickness + ' mm</b></span></div>' +
              '<div class="form-actions"><button type="button" class="btn btn-sm" id="btnStOpenFullManual">打开 ' + maxPages + ' 页完整图集索引</button></div>' +
            '</div>' +
          '</div>';
      }

      const form = $('stDiagForm');
      if (form) {
        form.oninput = () => {
          const fd = Object.fromEntries(new FormData(form).entries());
          draft.shape = fd.shape;
          draft.effective_width_mm = +fd.effective_width_mm || draft.effective_width_mm;
          draft.uncoiled_width_mm = +fd.uncoiled_width_mm || draft.uncoiled_width_mm;
          draft.wave_height_mm = +fd.wave_height_mm || draft.wave_height_mm;
          draft.wave_count = Math.max(1, Math.min(12, Math.round(+fd.wave_count || 1)));
          draft.thickness_mm = +fd.thickness_mm || draft.thickness_mm;
          draft.core_thickness_mm = +fd.core_thickness_mm || draft.core_thickness_mm;
          draft.theme = fd.theme || draft.theme || 'blueprint';
          if (form.elements.cutaway) draft.cutaway = !!form.elements.cutaway.checked;
          draft.note = fd.note || '';
          const stage = $('stSvgStage');
          if (stage) stage.innerHTML = buildProfileSvg(prof, draft, false);
          if (vp3d) vp3d.update(draft);
        };
        form.onchange = form.oninput;
        form.onsubmit = async (ev) => {
          ev.preventDefault();
          const r = await api('/api/quote/profile/diagram', {
            id: prof.id,
            code: prof.code,
            diagram: draft,
            effective_width_mm: draft.effective_width_mm,
            uncoiled_width_mm: draft.uncoiled_width_mm,
            default_thickness: draft.thickness_mm,
            process_note: draft.note,
          });
          toast(r.message, !r.ok);
          if (r.ok) {
            await loadProfiles(true);
            render();
          }
        };
      }

      const up = $('stUploadImg');
      if (up) {
        up.onchange = async () => {
          const file = up.files && up.files[0];
          if (!file) return;
          const reader = new FileReader();
          reader.onload = async () => {
            const r = await api('/api/quote/profile/image', { id: prof.id, code: prof.code, data_base64: String(reader.result || '') });
            toast(r.message, !r.ok);
            if (r.ok && r.profile) {
              prof.custom_image = r.profile.custom_image;
              await loadProfiles(true);
              render();
              repaint();
            }
          };
          reader.readAsDataURL(file);
        };
      }
    };

    $('drawerBody').onclick = async (e) => {
      const mBtn = e.target.closest('[data-st-mode]');
      if (mBtn) {
        state.studioMode = mBtn.dataset.stMode;
        repaint();
        return;
      }
      const hdBtn = e.target.closest('[data-st-hd]');
      if (hdBtn) {
        curHdIdx = +hdBtn.dataset.stHd || 0;
        repaint();
        return;
      }
      if (e.target.id === 'btnStBackdrop') {
        darkStage = !darkStage;
        repaint();
        return;
      }
      if (e.target.id === 'btnStFloat') {
        floatHd = !floatHd;
        repaint();
        return;
      }
      if (e.target.id === 'btnStGo3d') {
        state.studioMode = '3d';
        repaint();
        return;
      }
      if (e.target.id === 'btnStGoRef') {
        state.studioMode = 'ref';
        repaint();
        return;
      }
      const camBtn = e.target.closest('[data-3d-cam]');
      if (camBtn) {
        const mode = camBtn.getAttribute('data-3d-cam');
        const needInterlock = mode === 'interlock';
        if (draft.interlock !== needInterlock) {
          draft.interlock = needInterlock;
          if (vp3d) vp3d.update(draft);
        }
        if (vp3d) vp3d.setPreset(mode);
        $('drawerBody').querySelectorAll('[data-3d-cam]').forEach((b) => b.classList.toggle('on', b.getAttribute('data-3d-cam') === mode));
        return;
      }
      const ralBtn = e.target.closest('[data-3d-ral]');
      if (ralBtn) {
        draft.colorId = ralBtn.getAttribute('data-3d-ral');
        $('drawerBody').querySelectorAll('[data-3d-ral]').forEach((b) => b.classList.toggle('on', b.getAttribute('data-3d-ral') === draft.colorId));
        if (vp3d) vp3d.update(draft);
        return;
      }
      if (e.target.id === 'btnStPrevPg') { curPage = Math.max(1, curPage - 1); repaint(); return; }
      if (e.target.id === 'btnStNextPg') { curPage = Math.min(maxPages, curPage + 1); repaint(); return; }
      if (e.target.id === 'btnStRotPg') { curRot = (curRot + 90) % 360; repaint(); return; }
      if (e.target.id === 'btnStClearImg') {
        const r = await api('/api/quote/profile/image', { id: prof.id, code: prof.code, clear: true });
        toast(r.message, !r.ok);
        if (r.ok) { prof.custom_image = ''; await loadProfiles(true); render(); repaint(); }
        return;
      }
      if (e.target.id === 'btnStOpenFullManual') {
        dispose3d();
        if (window.tdOpenManualDrawer) window.tdOpenManualDrawer(curPage);
        return;
      }
      if (e.target.id === 'btnStQuote') {
        dispose3d();
        if (typeof closeDrawer === 'function') closeDrawer();
        if (window.tdOpenQuotationFor) window.tdOpenQuotationFor({ profileCode: prof.code, sub: 'builder' });
        return;
      }
      if (e.target.id === 'btnStCopySvg') {
        const svg = buildProfileSvg(prof, draft, false);
        try { await navigator.clipboard.writeText(svg); toast('已复制 SVG 矢量源码到剪贴板'); } catch (err) { toast('复制失败', true); }
        return;
      }
      if (e.target.id === 'btnStCopyPng' || e.target.id === 'btnStDownPng') {
        const fname = 'DUOWEI_' + (prof.code || 'profile') + '.png';
        try {
          let blob;
          if (state.studioMode === 'hd' && hasHd) {
            const curView = views[curHdIdx] || views[0];
            blob = await hdRenderToPngBlob('/api/quote/render?file=' + encodeURIComponent(curView.file), prof);
          } else if (state.studioMode === '3d' && vp3d) {
            blob = await vp3d.capturePngBlob(1440, 810);
          } else if (state.studioMode === 'ref') {
            const im = $('stRefImg');
            blob = await imgUrlToPngBlob(im ? im.src : ('/api/quote/manual/page?page=' + curPage + '&w=1600'));
          } else {
            blob = await svgToPngBlob(buildProfileSvg(prof, draft, false), 1440, 704);
          }
          if (e.target.id === 'btnStDownPng') {
            triggerBlobDownload(blob, fname);
            toast('已导出 ' + fname);
          } else {
            await copyPngToClipboard(blob, fname);
          }
        } catch (err) {
          toast('图片生成失败：' + (err.message || err), true);
        }
      }
    };

    const closeBtn = $('drawerClose');
    const maskEl = $('drawerMask');
    if (closeBtn) closeBtn.addEventListener('click', dispose3d, { once: true });
    if (maskEl) maskEl.addEventListener('click', dispose3d, { once: true });

    repaint();
    drawer.classList.add('show');
    $('drawerMask').classList.add('show');
    document.body.classList.add('drawer-overlay');
  }

  function wireHub(host) {
    if (host.dataset.wired) return;
    host.dataset.wired = '1';
    window.addEventListener('resize', () => positionPfGlider(false));

    host.addEventListener('click', async (e) => {
      const catBtn = e.target.closest('[data-pf-cat]');
      if (catBtn) {
        state.cat = catBtn.dataset.pfCat;
        render();
        requestAnimationFrame(() => positionPfGlider(true));
        return;
      }
      if (e.target.id === 'btnPfManual') {
        if (window.tdOpenManualDrawer) window.tdOpenManualDrawer(1);
        return;
      }
      if (e.target.id === 'btnPfFloat3d') {
        state.float3d = !state.float3d;
        render();
        return;
      }
      if (e.target.id === 'btnPfView') {
        state.viewMode = state.viewMode === 'cards' ? 'table' : 'cards';
        render();
        return;
      }
      if (e.target.id === 'btnPfNew') {
        if (window.tdOpenProfileEdit) window.tdOpenProfileEdit(null);
        return;
      }
      const stBtn = e.target.closest('[data-pf-studio]');
      if (stBtn) {
        return openDiagramStudio(stBtn.dataset.pfStudio);
      }
      const cpBtn = e.target.closest('[data-pf-copy]');
      if (cpBtn) {
        const p = state.profiles.find((x) => x.code === cpBtn.dataset.pfCopy);
        if (!p) return;
        try {
          const blob = p.custom_image
            ? await imgUrlToPngBlob('/api/quote/profile/image?file=' + encodeURIComponent(p.custom_image))
            : (p.render_image
              ? await hdRenderToPngBlob('/api/quote/render?file=' + encodeURIComponent(p.render_image), p)
              : await svgToPngBlob(buildProfileSvg(p, null, false), 1440, 704));
          await copyPngToClipboard(blob, 'DUOWEI_' + p.code + '.png');
        } catch (err) { toast('复制失败：' + (err.message || err), true); }
        return;
      }
      const qtBtn = e.target.closest('[data-pf-quote]');
      if (qtBtn && window.tdOpenQuotationFor) {
        window.tdOpenQuotationFor({ profileCode: qtBtn.dataset.pfQuote, sub: 'builder' });
        return;
      }
      const edBtn = e.target.closest('[data-pf-edit]');
      if (edBtn && window.tdOpenProfileEdit) {
        const p = state.profiles.find((x) => x.code === edBtn.dataset.pfEdit);
        if (p) window.tdOpenProfileEdit(p);
      }
    });

    host.addEventListener('change', async (e) => {
      if (e.target.id === 'pfKindSel') { state.kind = e.target.value; render(); return; }
      if (e.target.id === 'pfFlagSel') { state.filterFlag = e.target.value; render(); return; }
      if (e.target.id === 'pfImportFile' && e.target.files[0]) {
        const file = e.target.files[0];
        const reader = new FileReader();
        reader.onload = async () => {
          const b64 = String(reader.result || '').split(',')[1] || '';
          const r = await api('/api/quote/profiles/import', { data_base64: b64 });
          toast(r.message, !r.ok);
          await loadProfiles(true);
          render();
        };
        reader.readAsDataURL(file);
      }
    });

    host.addEventListener('input', (e) => {
      if (e.target.id === 'pfSearchInput') {
        state.q = e.target.value || '';
        render();
        const inp = $('pfSearchInput');
        if (inp) { inp.focus(); inp.setSelectionRange(state.q.length, state.q.length); }
      }
    });
  }

  window.tdOpenProfileDiagram = async function (code) {
    await loadProfiles();
    return openDiagramStudio(code);
  };

  window.tdBuildProfileSvg = function (codeOrProf, compact, overrides) {
    let p = typeof codeOrProf === 'string'
      ? state.profiles.find((x) => x.code === codeOrProf)
      : codeOrProf;
    if (!p) {
      const s = String(codeOrProf || '');
      p = { code: s || 'PANEL', name: s, category: '', panel_kind: 'single', effective_width_mm: 1000, uncoiled_width_mm: 1200, default_thickness: 0.5 };
    }
    return buildProfileSvg(p, overrides || null, compact !== false);
  };

  window.tdRefreshProfilesHub = async function () {
    await loadProfiles(true);
    if ($('profHubBox')) render();
  };

  if (window.TDFramework) {
    window.TDFramework.registerModule({
      id: 'profiles',
      title: '板材版型库与板型图',
      crumb: '全系版型检索 · 可编辑 CAD 断面图 · 一键复制出图',
      subTabs: [
        { id: 'catalog', label: '版型库检索' },
      ],
      setSubTab: async () => {
        await loadProfiles();
        render();
      },
      load: async () => {
        try {
          await loadProfiles();
          render();
        } catch (e) { showError(e); }
      },
    });
  }
})();
