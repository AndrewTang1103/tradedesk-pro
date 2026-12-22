/* ============================================================================
   外贸工作台 v7.2 · 参数化 3D 金属围护板型引擎（Three.js PBR + 2.5D 退路渲染）
   - 支持单板（立边/梯形/波纹/矮立边/持力/楼承）、夹芯复合板（暗钉纯平/屋面高波/PU侧封岩棉与冷库）、
     高端幕墙板（伯爵板/阶梯板/维客丽）及钢筋桁架楼承板（真实三维圆柱钢筋桁架）
   - 仅使用 1 个共享离屏 WebGL 上下文批量出图 + 1 个工作室交互视图，避免 WebGL 上下文溢出
   ============================================================================ */
(function () {
  'use strict';

  const RAL_COLORS = [
    { id: 'duowei_silver', label: '多维磨砂银灰', hex: '#bfc6cf', rough: 0.36, metal: 0.44 },
    { id: 'ral9010', label: 'RAL 9010 纯白', hex: '#eff2f5', rough: 0.34, metal: 0.28 },
    { id: 'ral9006', label: 'RAL 9006 银灰', hex: '#b6bec8', rough: 0.26, metal: 0.68 },
    { id: 'ral5010', label: 'RAL 5010 宝石蓝', hex: '#1d568f', rough: 0.32, metal: 0.38 },
    { id: 'ral7016', label: 'RAL 7016 炭灰', hex: '#3b424c', rough: 0.34, metal: 0.42 },
    { id: 'ral3009', label: 'RAL 3009 砖红', hex: '#7f352c', rough: 0.36, metal: 0.32 },
    { id: 'galv', label: '镀锌/铝镁锰原色', hex: '#cfd6df', rough: 0.24, metal: 0.78 },
  ];

  const thumbCache = new Map();
  const texCache = {};
  let sharedCtx = null;

  function inferShape(p) {
    const diag = (p && p.diagram) || {};
    if (diag.shape) return diag.shape;
    const text = ((p && p.code || '') + ' ' + (p && p.name || '') + ' ' + (p && p.category || '')).toLowerCase();
    if ((p && p.panel_kind) === 'truss' || text.includes('桁架') || text.includes('td-')) return 'truss';
    if ((p && p.panel_kind) === 'sandwich' || text.includes('夹芯') || text.includes('岩棉') || text.includes('玻') || text.includes('pu') || text.includes('pir') || text.includes('冷库') || text.includes('维客')) {
      if (text.includes('屋面') || text.includes('roof') || text.includes('高波')) return 'sandwich_roof';
      if (text.includes('纯平') || text.includes('暗钉') || text.includes('维客') || text.includes('墙') || text.includes('冷库')) return 'sandwich_wall_flat';
      return 'sandwich';
    }
    if (text.includes('伯爵') || text.includes('阶梯') || text.includes('幕墙')) return 'curtain';
    if (text.includes('锁边') || text.includes('立边') || text.includes('65-') || text.includes('dr600') || text.includes('dw-19') || text.includes('dw-29') || text.includes('dw-39') || text.includes('dw25')) return 'standing_seam';
    if (text.includes('楼承') || text.includes('dw51') || text.includes('dw76')) return 'deck';
    if (text.includes('ocw') || text.includes('ctn') || text.includes('弧')) return 'corrugated';
    return 'trapezoid';
  }

  function inferCoreKind(prof) {
    const s = ((prof && prof.name || '') + ' ' + (prof && prof.material || '') + ' ' + (prof && prof.code || '')).toLowerCase();
    if (s.includes('玻璃')) return 'glasswool';
    if (s.includes('pir') || s.includes('pu') && !s.includes('侧封') || s.includes('硬泡') || s.includes('冷库')) return 'foam';
    return 'rockwool';
  }

  function inferDefaultColor(prof, shape) {
    const m = ((prof && prof.material) || '').toLowerCase();
    if (m.includes('铝镁锰') || m.includes('镀锌') || shape === 'deck' || shape === 'truss') return 'galv';
    return 'duowei_silver';
  }

  function normParams(prof, ov) {
    const diag = (prof && prof.diagram) || {};
    const shape = (ov && ov.shape) || inferShape(prof);
    const effW = Math.max(250, Number((ov && ov.effective_width_mm) || diag.effective_width_mm || (prof && prof.effective_width_mm) || 1000));
    const waveCount = Math.max(1, Math.min(12, Math.round(Number((ov && ov.wave_count) || diag.wave_count || (shape === 'standing_seam' ? 2 : shape === 'truss' ? 3 : shape === 'curtain' ? 3 : 4)))));
    const waveH = Math.max(8, Math.min(180, Number((ov && ov.wave_height_mm) || diag.wave_height_mm || (shape === 'standing_seam' ? 65 : shape === 'truss' ? 110 : shape === 'deck' ? 51 : 35))));
    const coreT = Math.max(30, Math.min(250, Number((ov && ov.core_thickness_mm) || diag.core_thickness_mm || (prof && prof.default_thickness >= 30 ? prof.default_thickness : 75))));
    const colorId = (ov && ov.colorId) || diag.colorId || inferDefaultColor(prof, shape);
    const colorObj = RAL_COLORS.find((c) => c.id === colorId) || RAL_COLORS[0];
    return {
      shape,
      effW,
      waveCount,
      waveH,
      coreT,
      colorId: colorObj.id,
      colorObj,
      coreKind: (ov && ov.coreKind) || inferCoreKind(prof),
      puEdge: (prof && (prof.name + prof.material + prof.code) || '').includes('侧封') || shape === 'sandwich_roof',
      cutaway: ov && ov.cutaway !== undefined ? !!ov.cutaway : true,
      interlock: !!(ov && ov.interlock),
    };
  }

  /* ================= 程序化纹理（无任何外部贴图文件） ================= */
  function makeCanvasTex(THREE, key, drawFn) {
    if (texCache[key]) return texCache[key];
    const c = document.createElement('canvas');
    c.width = 256;
    c.height = 256;
    drawFn(c.getContext('2d'), 256, 256);
    const tex = new THREE.CanvasTexture(c);
    tex.wrapS = THREE.RepeatWrapping;
    tex.wrapT = THREE.RepeatWrapping;
    texCache[key] = tex;
    return tex;
  }

  function getCoreTexture(THREE, kind) {
    return makeCanvasTex(THREE, 'core_' + kind, (ctx, w, h) => {
      if (kind === 'glasswool') {
        ctx.fillStyle = '#e5bd53';
        ctx.fillRect(0, 0, w, h);
        for (let i = 0; i < 950; i++) {
          ctx.strokeStyle = i % 3 === 0 ? 'rgba(255,244,195,0.45)' : 'rgba(182,126,22,0.35)';
          ctx.lineWidth = 1;
          const x = (i * 53) % w;
          const y = (i * 97) % h;
          ctx.beginPath();
          ctx.moveTo(x, y);
          ctx.lineTo(x + ((i % 7) - 3) * 6, y + ((i % 5) - 2) * 5);
          ctx.stroke();
        }
      } else if (kind === 'foam') {
        ctx.fillStyle = '#f1deaa';
        ctx.fillRect(0, 0, w, h);
        for (let i = 0; i < 700; i++) {
          ctx.fillStyle = i % 2 === 0 ? 'rgba(255,250,235,0.55)' : 'rgba(205,172,95,0.28)';
          ctx.beginPath();
          ctx.arc((i * 71) % w, (i * 113) % h, 1 + (i % 3), 0, Math.PI * 2);
          ctx.fill();
        }
      } else {
        ctx.fillStyle = '#b89336';
        ctx.fillRect(0, 0, w, h);
        for (let i = 0; i < 1500; i++) {
          ctx.strokeStyle = i % 3 === 0 ? 'rgba(235,204,116,0.44)' : (i % 3 === 1 ? 'rgba(130,96,24,0.42)' : 'rgba(164,126,38,0.38)');
          ctx.lineWidth = 1.1;
          const x = (i * 47) % w;
          const y = (i * 89) % h;
          ctx.beginPath();
          ctx.moveTo(x, y);
          ctx.lineTo(x + ((i % 5) - 2) * 2.2, y + 6 + (i % 7));
          ctx.stroke();
        }
      }
    });
  }

  function getMetalBumpTex(THREE, isGalv) {
    return makeCanvasTex(THREE, isGalv ? 'galv_bump' : 'coat_bump', (ctx, w, h) => {
      ctx.fillStyle = '#808080';
      ctx.fillRect(0, 0, w, h);
      if (isGalv) {
        for (let i = 0; i < 360; i++) {
          const g = 100 + ((i * 37) % 60);
          ctx.fillStyle = `rgb(${g},${g},${g})`;
          const x = (i * 73) % w;
          const y = (i * 139) % h;
          ctx.beginPath();
          ctx.moveTo(x, y);
          ctx.lineTo(x + 14 + (i % 12), y + 4);
          ctx.lineTo(x + 6, y + 16 + (i % 10));
          ctx.closePath();
          ctx.fill();
        }
      } else {
        for (let y = 0; y < h; y += 2) {
          ctx.fillStyle = y % 4 === 0 ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.05)';
          ctx.fillRect(0, y, w, 1);
        }
      }
    });
  }

  /* ================= 厚度拉伸闭环 Shape 构造 ================= */
  function buildSheetShape(THREE, pts, thk) {
    // pts 为从左到右的断面中线点阵 [[x, y], ...]
    const up = [];
    const dn = [];
    const half = thk * 0.5;
    for (let i = 0; i < pts.length; i++) {
      const p = pts[i];
      const pPrev = pts[Math.max(0, i - 1)];
      const pNext = pts[Math.min(pts.length - 1, i + 1)];
      const dx = pNext[0] - pPrev[0];
      const dy = pNext[1] - pPrev[1];
      const len = Math.hypot(dx, dy) || 1;
      const nx = -dy / len;
      const ny = dx / len;
      up.push([p[0] + nx * half, p[1] + ny * half]);
      dn.push([p[0] - nx * half, p[1] - ny * half]);
    }
    const shape = new THREE.Shape();
    shape.moveTo(up[0][0], up[0][1]);
    for (let i = 1; i < up.length; i++) shape.lineTo(up[i][0], up[i][1]);
    for (let i = dn.length - 1; i >= 0; i--) shape.lineTo(dn[i][0], dn[i][1]);
    shape.closePath();
    return shape;
  }

  function makeExtrude(THREE, shape, depth, mat, zOff) {
    const geom = new THREE.ExtrudeGeometry(shape, { depth, bevelEnabled: false, curveSegments: 8 });
    geom.translate(0, 0, (zOff || 0) - depth * 0.5);
    const mesh = new THREE.Mesh(geom, mat);
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    return mesh;
  }

  function buildSingleSheetPts(pr, S) {
    const W = pr.effW * S;
    const xL = -W * 0.5;
    const xR = W * 0.5;
    const n = pr.waveCount;
    const pitch = W / n;
    const h = Math.min(1.6, pr.waveH * S * 1.15);
    const sh = pr.shape;
    const pts = [];

    if (sh === 'standing_seam') {
      const seams = Math.max(1, Math.min(4, n));
      const sp = W / seams;
      const ribH = Math.min(1.4, Math.max(0.55, pr.waveH * S * 1.15));
      for (let i = 0; i <= seams; i++) {
        const bx = xL + i * sp;
        if (i === 0) {
          pts.push([bx - 0.14, ribH * 0.72], [bx - 0.14, ribH], [bx, ribH], [bx + 0.04, 0]);
        } else {
          const prevX = xL + (i - 1) * sp;
          // 底面 2 道小加强筋
          pts.push(
            [prevX + sp * 0.30, 0], [prevX + sp * 0.32, 0.08], [prevX + sp * 0.36, 0.08], [prevX + sp * 0.38, 0],
            [prevX + sp * 0.62, 0], [prevX + sp * 0.64, 0.08], [prevX + sp * 0.68, 0.08], [prevX + sp * 0.70, 0],
            [bx - 0.05, 0], [bx - 0.04, ribH], [bx + 0.10, ribH], [bx + 0.12, ribH * 0.75]
          );
          if (i < seams) pts.push([bx + 0.05, ribH], [bx + 0.04, 0]);
        }
      }
      return pts;
    }

    if (sh === 'corrugated') {
      const steps = n * 10;
      for (let i = 0; i <= steps; i++) {
        const t = i / steps;
        const x = xL + t * W;
        const y = (1 - Math.cos(t * n * Math.PI * 2)) * 0.5 * h;
        pts.push([x, y]);
      }
      return pts;
    }

    if (sh === 'curtain') {
      const bands = Math.max(2, Math.min(5, n));
      const bp = W / bands;
      const d = Math.min(0.85, Math.max(0.45, pr.waveH * S));
      pts.push([xL - 0.18, 0.18], [xL, 0.18], [xL, d]);
      for (let i = 0; i < bands; i++) {
        const bx = xL + i * bp;
        pts.push([bx + bp * 0.86, d], [bx + bp * 0.86, 0.14], [bx + bp, 0.14]);
        if (i < bands - 1) pts.push([bx + bp, d]);
      }
      pts.push([xR + 0.18, 0.14]);
      return pts;
    }

    if (sh === 'deck') {
      pts.push([xL - 0.15, 0.25], [xL, 0]);
      for (let i = 0; i < n; i++) {
        const x0 = xL + i * pitch;
        pts.push(
          [x0 + pitch * 0.14, 0],
          [x0 + pitch * 0.26, h],
          [x0 + pitch * 0.44, h],
          [x0 + pitch * 0.47, h - 0.08],
          [x0 + pitch * 0.53, h - 0.08],
          [x0 + pitch * 0.56, h],
          [x0 + pitch * 0.74, h],
          [x0 + pitch * 0.86, 0]
        );
      }
      pts.push([xR + 0.16, 0], [xR + 0.18, 0.3]);
      return pts;
    }

    // 梯形压型板 / 持力板（含波谷小压筋与搭接边）
    pts.push([xL - 0.12, 0.12], [xL, 0]);
    for (let i = 0; i < n; i++) {
      const x0 = xL + i * pitch;
      pts.push(
        [x0 + pitch * 0.13, 0],
        [x0 + pitch * 0.26, h],
        [x0 + pitch * 0.54, h],
        [x0 + pitch * 0.67, 0]
      );
      if (i < n - 1) {
        pts.push([x0 + pitch * 0.80, 0], [x0 + pitch * 0.83, 0.07], [x0 + pitch * 0.87, 0.07], [x0 + pitch * 0.90, 0]);
      }
    }
    pts.push([xR, 0], [xR + 0.15, 0.14]);
    return pts;
  }

  function createSteelMaterial(THREE, colorObj, isGalv) {
    return new THREE.MeshStandardMaterial({
      color: new THREE.Color(colorObj.hex),
      metalness: isGalv ? 0.78 : colorObj.metal,
      roughness: isGalv ? 0.24 : colorObj.rough,
      bumpMap: getMetalBumpTex(THREE, isGalv),
      bumpScale: isGalv ? 0.025 : 0.006,
    });
  }

  function buildSinglePanelUnit(THREE, pr, lenZ) {
    const grp = new THREE.Group();
    const S = 0.01;
    const isGalv = pr.colorId === 'galv' || pr.shape === 'deck' || pr.shape === 'truss';
    const steelMat = createSteelMaterial(THREE, pr.colorObj, isGalv);
    const pts = buildSingleSheetPts(pr, S);
    const shape = buildSheetShape(THREE, pts, 0.06);
    grp.add(makeExtrude(THREE, shape, lenZ, steelMat, 0));

    if (pr.shape === 'truss') {
      const W = pr.effW * S;
      const xL = -W * 0.5;
      const pitch = W / Math.max(2, pr.waveCount);
      const rebarMat = new THREE.MeshStandardMaterial({ color: 0x3e4756, metalness: 0.72, roughness: 0.35 });
      const topH = Math.min(1.65, Math.max(0.95, pr.waveH * S * 1.1));
      const nTruss = Math.max(2, Math.min(4, pr.waveCount));
      for (let t = 0; t < nTruss; t++) {
        const cx = xL + (t + 0.5) * (W / nTruss);
        const legOff = Math.min(0.55, pitch * 0.28);
        // 上弦 + 两根下弦纵向钢筋
        const topBar = new THREE.CylinderGeometry(0.065, 0.065, lenZ, 12);
        topBar.rotateX(Math.PI / 2);
        const mTop = new THREE.Mesh(topBar, rebarMat);
        mTop.position.set(cx, topH, 0);
        mTop.castShadow = true;
        grp.add(mTop);

        [-legOff, legOff].forEach((dx) => {
          const bBar = new THREE.CylinderGeometry(0.055, 0.055, lenZ, 10);
          bBar.rotateX(Math.PI / 2);
          const mBot = new THREE.Mesh(bBar, rebarMat);
          mBot.position.set(cx + dx, 0.16, 0);
          grp.add(mBot);
        });

        // 连续 W 形斜腹杆
        const stepZ = 2.0;
        const zStart = -lenZ * 0.48;
        const segs = Math.floor((lenZ * 0.96) / stepZ);
        for (let k = 0; k < segs; k++) {
          const z0 = zStart + k * stepZ;
          const zMid = z0 + stepZ * 0.5;
          const z1 = z0 + stepZ;
          [-legOff, legOff].forEach((dx) => {
            const addStrut = (p1, p2) => {
              const v1 = new THREE.Vector3(p1[0], p1[1], p1[2]);
              const v2 = new THREE.Vector3(p2[0], p2[1], p2[2]);
              const dist = v1.distanceTo(v2);
              const g = new THREE.CylinderGeometry(0.038, 0.038, dist, 8);
              const m = new THREE.Mesh(g, rebarMat);
              m.position.copy(v1).add(v2).multiplyScalar(0.5);
              m.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), v2.clone().sub(v1).normalize());
              grp.add(m);
            };
            addStrut([cx + dx, 0.16, z0], [cx, topH, zMid]);
            addStrut([cx, topH, zMid], [cx + dx, 0.16, z1]);
          });
        }
      }
    }
    return grp;
  }

  function buildSandwichPanelUnit(THREE, pr, lenZ) {
    const grp = new THREE.Group();
    const S = 0.01;
    const W = pr.effW * S;
    const xL = -W * 0.5;
    const xR = W * 0.5;
    const coreH = Math.min(2.2, Math.max(0.45, pr.coreT * S * 1.12));
    const cutLen = pr.cutaway ? lenZ * 0.78 : lenZ;
    const cutZOff = pr.cutaway ? -(lenZ - cutLen) * 0.5 : 0;

    const outerMat = createSteelMaterial(THREE, pr.colorObj, pr.colorId === 'galv');
    const linerMat = new THREE.MeshStandardMaterial({ color: 0xf0f2f5, metalness: 0.25, roughness: 0.36 });
    const coreMat = new THREE.MeshStandardMaterial({
      map: getCoreTexture(THREE, pr.coreKind),
      roughness: 0.88,
      metalness: 0.02,
    });
    const puMat = new THREE.MeshStandardMaterial({ color: 0xd6d0c4, roughness: 0.62, metalness: 0.04 });

    // 1. 内衬下钢板（全长，带微压筋）
    const botPts = [];
    const bSeg = 10;
    botPts.push([xL, 0.12], [xL + 0.18, 0.12], [xL + 0.22, 0]);
    for (let i = 1; i < bSeg; i++) {
      const x = xL + (W * i) / bSeg;
      botPts.push([x - 0.05, 0], [x, 0.04], [x + 0.05, 0]);
    }
    botPts.push([xR - 0.22, 0], [xR - 0.18, 0.12], [xR, 0.12]);
    grp.add(makeExtrude(THREE, buildSheetShape(THREE, botPts, 0.055), lenZ, linerMat, 0));

    // 2. 芯材本体与两侧聚氨酯侧封（全长，若 cutaway 则外露出一段芯材截面质感）
    const puW = pr.puEdge ? Math.min(0.62, W * 0.065) : 0.0;
    const innerL = xL + puW;
    const innerR = xR - puW;

    const makeCoreShape = (xl, xr, isLeftPu, isRightPu) => {
      const sh = new THREE.Shape();
      if (isLeftPu) {
        sh.moveTo(xl, 0.14);
        sh.lineTo(xl + 0.18, 0.14);
        sh.lineTo(xl + 0.18, coreH * 0.35);
        sh.lineTo(xl, coreH * 0.35);
        sh.lineTo(xl, coreH * 0.68);
        sh.lineTo(xl + 0.18, coreH * 0.68);
        sh.lineTo(xl + 0.18, coreH);
        sh.lineTo(xr, coreH);
        sh.lineTo(xr, 0.04);
        sh.closePath();
      } else if (isRightPu) {
        sh.moveTo(xl, 0.04);
        sh.lineTo(xl, coreH);
        sh.lineTo(xr - 0.18, coreH);
        sh.lineTo(xr - 0.18, coreH * 0.66);
        sh.lineTo(xr, coreH * 0.66);
        sh.lineTo(xr, coreH * 0.36);
        sh.lineTo(xr - 0.18, coreH * 0.36);
        sh.lineTo(xr - 0.18, 0.14);
        sh.lineTo(xr, 0.14);
        sh.lineTo(xr, 0.04);
        sh.closePath();
      } else {
        sh.moveTo(xl, 0.04);
        sh.lineTo(xl, coreH);
        sh.lineTo(xr, coreH);
        sh.lineTo(xr, 0.04);
        sh.closePath();
      }
      return sh;
    };

    grp.add(makeExtrude(THREE, makeCoreShape(innerL, innerR, false, false), lenZ, coreMat, 0));
    if (puW > 0.01) {
      grp.add(makeExtrude(THREE, makeCoreShape(xL, innerL, true, false), lenZ, puMat, 0));
      grp.add(makeExtrude(THREE, makeCoreShape(innerR, xR, false, true), lenZ, puMat, 0));
    }

    // 3. 外面板（含暗钉企口台阶或屋面高波梯形肋）
    const topPts = [];
    if (pr.shape === 'sandwich_roof') {
      const waves = 3;
      const wPitch = W / waves;
      const ribH = 0.42;
      topPts.push([xL - 0.14, coreH + 0.18], [xL, coreH]);
      for (let i = 0; i < waves; i++) {
        const cx = xL + (i + 0.5) * wPitch;
        topPts.push(
          [cx - 0.55, coreH],
          [cx - 0.34, coreH + ribH],
          [cx + 0.34, coreH + ribH],
          [cx + 0.55, coreH]
        );
      }
      topPts.push([xR - 0.16, coreH], [xR - 0.10, coreH + ribH + 0.04], [xR + 0.14, coreH + ribH + 0.04], [xR + 0.20, coreH + 0.06]);
    } else if (pr.shape === 'sandwich_wall_flat') {
      topPts.push(
        [xL - 0.14, coreH - 0.18],
        [xL, coreH - 0.18],
        [xL, coreH + 0.02],
        [xR - 0.42, coreH + 0.02],
        [xR - 0.42, coreH - 0.16],
        [xR + 0.04, coreH - 0.16]
      );
    } else {
      topPts.push([xL, coreH]);
      const nw = Math.max(3, pr.waveCount);
      const wp = W / nw;
      for (let i = 0; i < nw; i++) {
        const x0 = xL + i * wp;
        topPts.push([x0 + wp * 0.15, coreH], [x0 + wp * 0.25, coreH + 0.12], [x0 + wp * 0.55, coreH + 0.12], [x0 + wp * 0.65, coreH]);
      }
      topPts.push([xR, coreH]);
    }
    grp.add(makeExtrude(THREE, buildSheetShape(THREE, topPts, 0.06), cutLen, outerMat, cutZOff));

    return grp;
  }

  function buildPanelSceneObj(THREE, prof, pr) {
    const root = new THREE.Group();
    const S = 0.01;
    const lenZ = 13.5;
    const isSw = pr.shape === 'sandwich' || pr.shape === 'sandwich_roof' || pr.shape === 'sandwich_wall_flat';
    const u1 = isSw ? buildSandwichPanelUnit(THREE, pr, lenZ) : buildSinglePanelUnit(THREE, pr, lenZ);
    root.add(u1);

    if (pr.interlock) {
      const u2 = isSw ? buildSandwichPanelUnit(THREE, pr, lenZ) : buildSinglePanelUnit(THREE, pr, lenZ);
      u2.position.x = pr.effW * S;
      root.add(u2);
      root.position.x = -(pr.effW * S) * 0.5;
    }

    // 计算统一视觉居中和高度
    const box = new THREE.Box3().setFromObject(root);
    const center = box.getCenter(new THREE.Vector3());
    root.position.x -= center.x;
    root.position.y -= box.min.y;
    root.position.z -= center.z;
    return root;
  }

  function addStudioLights(THREE, scene) {
    scene.add(new THREE.HemisphereLight(0xf4f7fc, 0x3f4654, 0.72));
    const key = new THREE.DirectionalLight(0xfffdf8, 1.48);
    key.position.set(16, 20, 14);
    scene.add(key);
    const fill = new THREE.DirectionalLight(0xd2e3ff, 0.46);
    fill.position.set(-18, 9, -6);
    scene.add(fill);
    const rim = new THREE.DirectionalLight(0xffffff, 0.56);
    rim.position.set(0, 10, -20);
    scene.add(rim);
  }

  /* ================= 2.5D 退路绘制（无 WebGL 时同样呈现立体质感） ================= */
  function renderFallback25D(prof, pr, w, h) {
    const cv = document.createElement('canvas');
    cv.width = w;
    cv.height = h;
    const ctx = cv.getContext('2d');
    ctx.fillStyle = '#f4f6f9';
    ctx.fillRect(0, 0, w, h);

    const pts = pr.shape.startsWith('sandwich')
      ? [[-5, 0], [5, 0], [5, pr.shape === 'sandwich_roof' ? 1.6 : 1.0], [-5, pr.shape === 'sandwich_roof' ? 1.6 : 1.0]]
      : buildSingleSheetPts(pr, 0.01);

    const ox = w * 0.44;
    const oy = h * 0.68;
    const sx = w * 0.068;
    const sy = w * 0.068;
    const dx = w * 0.16;
    const dy = -h * 0.24;

    // 挤出顶面
    ctx.fillStyle = pr.colorObj.hex;
    ctx.strokeStyle = '#334155';
    ctx.lineWidth = 1.4;
    for (let i = 0; i < pts.length - 1; i++) {
      const x1 = ox + pts[i][0] * sx;
      const y1 = oy - pts[i][1] * sy;
      const x2 = ox + pts[i + 1][0] * sx;
      const y2 = oy - pts[i + 1][1] * sy;
      ctx.beginPath();
      ctx.moveTo(x1, y1);
      ctx.lineTo(x2, y2);
      ctx.lineTo(x2 + dx, y2 + dy);
      ctx.lineTo(x1 + dx, y1 + dy);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
    }
    if (pr.shape.startsWith('sandwich')) {
      ctx.fillStyle = pr.coreKind === 'glasswool' ? '#e5bd53' : (pr.coreKind === 'foam' ? '#f1deaa' : '#8b8d72');
      ctx.beginPath();
      ctx.moveTo(ox - 5 * sx, oy);
      ctx.lineTo(ox + 5 * sx, oy);
      ctx.lineTo(ox + 5 * sx, oy - 1.0 * sy);
      ctx.lineTo(ox - 5 * sx, oy - 1.0 * sy);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
    }
    return cv.toDataURL('image/png');
  }

  /* ================= 共享离屏 WebGL 批量出图（零上下文泄漏） ================= */
  function ensureSharedRenderer() {
    if (sharedCtx) return sharedCtx;
    if (typeof window.THREE === 'undefined') return null;
    try {
      const THREE = window.THREE;
      const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
      renderer.setPixelRatio(1);
      renderer.setSize(640, 360);
      if (THREE.sRGBEncoding) renderer.outputEncoding = THREE.sRGBEncoding;
      const scene = new THREE.Scene();
      addStudioLights(THREE, scene);
      const camera = new THREE.PerspectiveCamera(34, 640 / 360, 0.1, 200);
      sharedCtx = { THREE, renderer, scene, camera, w: 640, h: 360 };
      return sharedCtx;
    } catch (e) {
      return null;
    }
  }

  function renderDataUrl(profOrCode, overrides, opts) {
    const p = typeof profOrCode === 'string'
      ? { code: profOrCode, name: profOrCode, panel_kind: 'single', effective_width_mm: 1000 }
      : (profOrCode || {});
    const pr = normParams(p, overrides);
    const w = (opts && opts.width) || 640;
    const h = (opts && opts.height) || 360;
    const key = [p.code || '', pr.shape, pr.effW, pr.waveH, pr.waveCount, pr.coreT, pr.colorId, pr.coreKind, pr.puEdge ? 1 : 0, pr.cutaway ? 1 : 0, w, h].join('|');
    if (thumbCache.has(key)) return thumbCache.get(key);

    const ctx = ensureSharedRenderer();
    if (!ctx) {
      const url = renderFallback25D(p, pr, w, h);
      thumbCache.set(key, url);
      return url;
    }
    const { THREE, renderer, scene, camera } = ctx;
    if (ctx.w !== w || ctx.h !== h) {
      renderer.setSize(w, h);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      ctx.w = w;
      ctx.h = h;
    }

    const mesh = buildPanelSceneObj(THREE, p, pr);
    scene.add(mesh);

    const box = new THREE.Box3().setFromObject(mesh);
    const size = box.getSize(new THREE.Vector3());
    const center = box.getCenter(new THREE.Vector3());
    const radius = Math.max(4.5, Math.hypot(size.x, size.y, size.z) * 0.52);
    const dist = radius * 1.66;
    camera.position.set(center.x + dist * 0.54, center.y + dist * 0.44, center.z + dist * 0.82);
    camera.lookAt(center);
    renderer.setClearColor(0x000000, 0);
    renderer.render(scene, camera);
    const dataUrl = renderer.domElement.toDataURL('image/png');

    scene.remove(mesh);
    mesh.traverse((o) => {
      if (o.geometry) o.geometry.dispose();
    });
    thumbCache.set(key, dataUrl);
    if (thumbCache.size > 160) {
      const firstKey = thumbCache.keys().next().value;
      thumbCache.delete(firstKey);
    }
    return dataUrl;
  }

  /* ================= 异步批处理水合卡片 3D 缩略图 ================= */
  function hydrateThumbs(rootEl, profiles) {
    const scope = rootEl || document;
    const imgs = Array.from(scope.querySelectorAll('img[data-3d-code]'));
    if (!imgs.length) return;
    const byCode = {};
    (profiles || []).forEach((p) => { byCode[p.code] = p; });

    let idx = 0;
    function step() {
      const end = Math.min(imgs.length, idx + 8);
      for (; idx < end; idx++) {
        const im = imgs[idx];
        if (!document.body.contains(im)) return;
        const code = im.getAttribute('data-3d-code');
        const prof = byCode[code] || { code, name: im.getAttribute('data-3d-name') || code, panel_kind: im.getAttribute('data-3d-kind') || 'single' };
        im.src = renderDataUrl(prof, null, { width: 520, height: 300 });
        im.removeAttribute('data-3d-code');
      }
      if (idx < imgs.length) setTimeout(step, 16);
    }
    step();
  }

  /* ================= 交互式 360° 3D 实体工作室视口 ================= */
  function mountViewport(container, prof, overrides) {
    if (!container) return null;
    if (typeof window.THREE === 'undefined') {
      const pr = normParams(prof, overrides);
      container.innerHTML = '<img src="' + renderFallback25D(prof, pr, 960, 540) + '" alt="3D" style="width:100%;height:100%;object-fit:contain">';
      return {
        update: (nextOv) => {
          const npr = normParams(prof, nextOv);
          container.innerHTML = '<img src="' + renderFallback25D(prof, npr, 960, 540) + '" alt="3D" style="width:100%;height:100%;object-fit:contain">';
        },
        setPreset: () => {},
        capturePngBlob: () => Promise.resolve(null),
        dispose: () => {},
      };
    }

    const THREE = window.THREE;
    const w = Math.max(360, container.clientWidth || 720);
    const h = Math.max(260, container.clientHeight || 420);
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
    renderer.setSize(w, h);
    if (THREE.sRGBEncoding) renderer.outputEncoding = THREE.sRGBEncoding;

    container.innerHTML = '';
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    addStudioLights(THREE, scene);

    // 淡雅工作室地面网格参考线
    const grid = new THREE.GridHelper(32, 24, 0x94a3b8, 0xcbd5e1);
    grid.position.y = -0.02;
    if (Array.isArray(grid.material)) grid.material.forEach((m) => { m.transparent = true; m.opacity = 0.28; });
    else { grid.material.transparent = true; grid.material.opacity = 0.28; }
    scene.add(grid);

    const camera = new THREE.PerspectiveCamera(34, w / h, 0.1, 240);
    let modelMesh = null;
    let center = new THREE.Vector3(0, 0.6, 0);
    let baseDist = 16;
    const orbit = { yaw: 0.52, pitch: 0.44, distScale: 1.0 };
    const target = { yaw: 0.52, pitch: 0.44, distScale: 1.0 };
    let rafId = null;
    let disposed = false;

    function rebuild(nextOv) {
      const pr = normParams(prof, nextOv);
      if (modelMesh) {
        scene.remove(modelMesh);
        modelMesh.traverse((o) => { if (o.geometry) o.geometry.dispose(); });
      }
      modelMesh = buildPanelSceneObj(THREE, prof, pr);
      scene.add(modelMesh);
      const box = new THREE.Box3().setFromObject(modelMesh);
      const size = box.getSize(new THREE.Vector3());
      center = box.getCenter(new THREE.Vector3());
      baseDist = Math.max(5.5, Math.hypot(size.x, size.y, size.z) * 0.54) * 1.95;
    }

    function setPreset(name) {
      if (name === 'section') {
        target.yaw = 0.08; target.pitch = 0.14; target.distScale = 0.92;
      } else if (name === 'top') {
        target.yaw = 0.0; target.pitch = 1.42; target.distScale = 1.08;
      } else if (name === 'interlock') {
        target.yaw = 0.48; target.pitch = 0.40; target.distScale = 1.18;
      } else {
        target.yaw = 0.52; target.pitch = 0.44; target.distScale = 1.0;
      }
    }

    function tick() {
      if (disposed) return;
      orbit.yaw += (target.yaw - orbit.yaw) * 0.16;
      orbit.pitch += (target.pitch - orbit.pitch) * 0.16;
      orbit.distScale += (target.distScale - orbit.distScale) * 0.16;

      const r = baseDist * orbit.distScale;
      const cp = Math.cos(orbit.pitch);
      camera.position.set(
        center.x + r * cp * Math.sin(orbit.yaw),
        center.y + r * Math.sin(orbit.pitch),
        center.z + r * cp * Math.cos(orbit.yaw)
      );
      camera.lookAt(center);
      renderer.setClearColor(0x000000, 0);
      renderer.render(scene, camera);
      rafId = requestAnimationFrame(tick);
    }

    let dragging = false;
    let lastX = 0;
    let lastY = 0;
    const dom = renderer.domElement;
    dom.style.cursor = 'grab';
    dom.onpointerdown = (e) => {
      dragging = true;
      lastX = e.clientX;
      lastY = e.clientY;
      dom.style.cursor = 'grabbing';
      if (dom.setPointerCapture) dom.setPointerCapture(e.pointerId);
    };
    dom.onpointermove = (e) => {
      if (!dragging) return;
      const dx = e.clientX - lastX;
      const dy = e.clientY - lastY;
      lastX = e.clientX;
      lastY = e.clientY;
      target.yaw -= dx * 0.0085;
      target.pitch = Math.max(0.06, Math.min(1.48, target.pitch + dy * 0.0065));
    };
    dom.onpointerup = (e) => {
      dragging = false;
      dom.style.cursor = 'grab';
      if (dom.releasePointerCapture) try { dom.releasePointerCapture(e.pointerId); } catch (_) {}
    };
    dom.onwheel = (e) => {
      e.preventDefault();
      target.distScale = Math.max(0.58, Math.min(2.0, target.distScale + (e.deltaY > 0 ? 0.09 : -0.09)));
    };

    const onResize = () => {
      if (disposed || !container.isConnected) return;
      const nw = Math.max(320, container.clientWidth || w);
      const nh = Math.max(240, container.clientHeight || h);
      renderer.setSize(nw, nh);
      camera.aspect = nw / nh;
      camera.updateProjectionMatrix();
    };
    window.addEventListener('resize', onResize);

    rebuild(overrides);
    tick();

    return {
      update: rebuild,
      setPreset,
      capturePngBlob: (pw, ph) => new Promise((resolve) => {
        const ow = pw || 1440;
        const oh = ph || 810;
        const out = document.createElement('canvas');
        out.width = ow;
        out.height = oh;
        const c2 = out.getContext('2d');
        c2.fillStyle = '#f8fafc';
        c2.fillRect(0, 0, ow, oh);
        renderer.render(scene, camera);
        c2.drawImage(renderer.domElement, 0, 0, ow, oh);
        c2.fillStyle = '#0f172a';
        c2.font = '700 26px Inter, "Noto Sans SC", "Microsoft YaHei", sans-serif';
        c2.fillText((prof.code || '') + ' · ' + (prof.name || ''), 42, oh - 58);
        c2.fillStyle = '#475569';
        c2.font = '500 18px Inter, "Noto Sans SC", "Microsoft YaHei", sans-serif';
        c2.fillText('DUOWEI 多维围护系统 · 3D 实体断面预览（26DWBXT-1）', 42, oh - 28);
        out.toBlob((blob) => resolve(blob), 'image/png');
      }),
      dispose: () => {
        disposed = true;
        if (rafId) cancelAnimationFrame(rafId);
        window.removeEventListener('resize', onResize);
        scene.traverse((o) => { if (o.geometry) o.geometry.dispose(); });
        renderer.dispose();
        if (renderer.domElement && renderer.domElement.parentNode === container) {
          container.removeChild(renderer.domElement);
        }
      },
    };
  }

  /* ================= 轻量 3D 视差产品展台交互引擎（全局单次事件委托） ================= */
  let showcaseWired = false;
  function initShowcase3D() {
    if (showcaseWired || typeof document === 'undefined') return;
    showcaseWired = true;
    let activeEl = null;
    let raf = 0;
    let lastX = 0;
    let lastY = 0;

    function resetEl(el) {
      if (!el) return;
      el.classList.remove('is-3d-active');
      el.style.removeProperty('--t-rx');
      el.style.removeProperty('--t-ry');
      el.style.removeProperty('--t-px');
      el.style.removeProperty('--t-py');
      el.style.removeProperty('--t-sx');
      el.style.removeProperty('--t-sy');
    }

    function applyTilt() {
      raf = 0;
      if (!activeEl || !document.body.contains(activeEl)) return;
      if (document.documentElement.getAttribute('data-motion') === 'reduce') return;
      const rect = activeEl.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      const nx = Math.max(-0.5, Math.min(0.5, (lastX - rect.left) / rect.width - 0.5));
      const ny = Math.max(-0.5, Math.min(0.5, (lastY - rect.top) / rect.height - 0.5));
      const isStage = activeEl.classList.contains('v7-hd-stage');
      const rx = (-ny * (isStage ? 16 : 14)).toFixed(2) + 'deg';
      const ry = (nx * (isStage ? 22 : 18)).toFixed(2) + 'deg';
      const px = (nx * (isStage ? 20 : 14)).toFixed(1) + 'px';
      const py = (ny * (isStage ? 12 : 8) - (isStage ? 6 : 12)).toFixed(1) + 'px';
      const sx = (-nx * (isStage ? 24 : 18)).toFixed(1) + 'px';
      const sy = (-ny * (isStage ? 12 : 10) + (isStage ? 24 : 18)).toFixed(1) + 'px';
      activeEl.style.setProperty('--t-rx', rx);
      activeEl.style.setProperty('--t-ry', ry);
      activeEl.style.setProperty('--t-px', px);
      activeEl.style.setProperty('--t-py', py);
      activeEl.style.setProperty('--t-sx', sx);
      activeEl.style.setProperty('--t-sy', sy);
    }

    document.addEventListener('pointermove', (e) => {
      if (document.documentElement.getAttribute('data-motion') === 'reduce') {
        if (activeEl) { resetEl(activeEl); activeEl = null; }
        return;
      }
      const target = e.target && e.target.closest ? e.target.closest('.v7-3d-showcase-card, .v7-hd-stage') : null;
      if (target !== activeEl) {
        if (activeEl) resetEl(activeEl);
        activeEl = target;
        if (activeEl) activeEl.classList.add('is-3d-active');
      }
      if (!activeEl) return;
      lastX = e.clientX;
      lastY = e.clientY;
      if (!raf) raf = requestAnimationFrame(applyTilt);
    }, { passive: true });

    document.addEventListener('pointerout', (e) => {
      if (!activeEl) return;
      const next = e.relatedTarget && e.relatedTarget.closest ? e.relatedTarget.closest('.v7-3d-showcase-card, .v7-hd-stage') : null;
      if (next !== activeEl) {
        resetEl(activeEl);
        activeEl = null;
      }
    });

    if (typeof window !== 'undefined') {
      window.addEventListener('blur', () => {
        if (activeEl) { resetEl(activeEl); activeEl = null; }
      });
    }
  }

  initShowcase3D();

  window.TDPanel3D = {
    RAL_COLORS,
    inferShape,
    normParams,
    renderDataUrl,
    hydrateThumbs,
    mountViewport,
    initShowcase3D,
  };
})();
