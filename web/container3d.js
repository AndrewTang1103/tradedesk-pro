/* ============================================================================
   外贸工作台 v7.3 · 真实三维 ISO 集装箱装载模拟器 (Three.js PBR + 2.5D 退路)
   参考开源 bin-packing / Extreme-Point 可视化架构：
   - 按 20GP / 40GP / 40HQ / 40OT 真实内净尺寸构建瓦楞侧壁、角件角柱、海洋胶合板地板、双开尾门与锁杆
   - 渲染真实钢托盘滑橇、夹芯/单板分层包件、捆扎带与 3D 重心 (CoG) 投影标识
   - 支持 X-Ray 透视/实体/线框切换、开关柜门动画、射线拾取包件详情、装柜步序进度演示与高清截图
   ============================================================================ */
(function () {
  'use strict';

  const texCache = {};

  function getWoodFloorTex(THREE) {
    if (texCache.wood) return texCache.wood;
    const cv = document.createElement('canvas');
    cv.width = 512;
    cv.height = 512;
    const ctx = cv.getContext('2d');
    ctx.fillStyle = '#8b6845';
    ctx.fillRect(0, 0, 512, 512);
    const planks = 8;
    const ph = 512 / planks;
    for (let i = 0; i < planks; i++) {
      ctx.fillStyle = i % 2 === 0 ? 'rgba(116,84,52,0.45)' : 'rgba(155,120,82,0.35)';
      ctx.fillRect(0, i * ph, 512, ph - 2);
      ctx.fillStyle = 'rgba(42,28,15,0.45)';
      ctx.fillRect(0, (i + 1) * ph - 2, 512, 2);
      for (let s = 0; s < 14; s++) {
        ctx.strokeStyle = 'rgba(65,44,24,0.16)';
        ctx.beginPath();
        ctx.moveTo((s * 43 + i * 29) % 512, i * ph + 6);
        ctx.lineTo((s * 43 + i * 29 + 90) % 512, i * ph + ph - 6);
        ctx.stroke();
      }
    }
    const tex = new THREE.CanvasTexture(cv);
    tex.wrapS = THREE.RepeatWrapping;
    tex.wrapT = THREE.RepeatWrapping;
    tex.repeat.set(4, 2);
    texCache.wood = tex;
    return tex;
  }

  function getCorrugatedBump(THREE) {
    if (texCache.corr) return texCache.corr;
    const cv = document.createElement('canvas');
    cv.width = 256;
    cv.height = 64;
    const ctx = cv.getContext('2d');
    for (let x = 0; x < 256; x++) {
      const v = Math.round(128 + 115 * Math.sin((x / 256) * Math.PI * 16));
      ctx.fillStyle = `rgb(${v},${v},${v})`;
      ctx.fillRect(x, 0, 1, 64);
    }
    const tex = new THREE.CanvasTexture(cv);
    tex.wrapS = THREE.RepeatWrapping;
    tex.wrapT = THREE.RepeatWrapping;
    tex.repeat.set(10, 1);
    texCache.corr = tex;
    return tex;
  }

  function getStenciledLogoTex(THREE, labelText) {
    const key = 'mark_' + labelText;
    if (texCache[key]) return texCache[key];
    const cv = document.createElement('canvas');
    cv.width = 512;
    cv.height = 128;
    const ctx = cv.getContext('2d');
    ctx.clearRect(0, 0, 512, 128);
    ctx.fillStyle = 'rgba(255,255,255,0.92)';
    ctx.font = '700 30px Inter, "Microsoft YaHei", sans-serif';
    ctx.fillText('DUOWEI CARGO', 20, 46);
    ctx.font = '600 19px Inter, "Microsoft YaHei", sans-serif';
    ctx.fillStyle = 'rgba(226,232,240,0.88)';
    ctx.fillText(labelText || 'ISO 40HQ · MAX GROSS 30,480 KG', 20, 82);
    const tex = new THREE.CanvasTexture(cv);
    texCache[key] = tex;
    return tex;
  }

  function getCargoCoreTex(THREE, isSandwich) {
    const k = isSandwich ? 'c_sw' : 'c_sg';
    if (texCache[k]) return texCache[k];
    const cv = document.createElement('canvas');
    cv.width = 256;
    cv.height = 256;
    const ctx = cv.getContext('2d');
    if (isSandwich) {
      ctx.fillStyle = '#b99335';
      ctx.fillRect(0, 0, 256, 256);
      for (let y = 0; y < 256; y += 22) {
        ctx.fillStyle = '#d8dee6';
        ctx.fillRect(0, y, 256, 3);
        ctx.fillStyle = 'rgba(92,68,18,0.28)';
        ctx.fillRect(0, y + 3, 256, 2);
      }
      for (let i = 0; i < 400; i++) {
        ctx.fillStyle = i % 2 ? 'rgba(240,210,120,0.35)' : 'rgba(130,96,24,0.30)';
        ctx.fillRect((i * 53) % 256, (i * 83) % 256, 4, 2);
      }
    } else {
      ctx.fillStyle = '#bfc7d1';
      ctx.fillRect(0, 0, 256, 256);
      for (let y = 0; y < 256; y += 10) {
        ctx.fillStyle = y % 20 === 0 ? 'rgba(255,255,255,0.25)' : 'rgba(51,65,85,0.24)';
        ctx.fillRect(0, y, 256, 2);
      }
    }
    const tex = new THREE.CanvasTexture(cv);
    texCache[k] = tex;
    return tex;
  }

  function renderFallback2D(containerEl, bin, spec) {
    const w = Math.max(360, containerEl.clientWidth || 720);
    const h = 360;
    const cv = document.createElement('canvas');
    cv.width = w;
    cv.height = h;
    const ctx = cv.getContext('2d');
    ctx.fillStyle = '#f1f5f9';
    ctx.fillRect(0, 0, w, h);
    const L = +(spec && spec.inner_len_mm) || 12032;
    const H = +(spec && spec.inner_h_mm) || 2698;
    const padX = 36;
    const padY = 44;
    const drawW = w - padX * 2;
    const drawH = h - padY * 2;
    ctx.strokeStyle = '#334155';
    ctx.lineWidth = 2;
    ctx.strokeRect(padX, padY, drawW, drawH);
    const pls = (bin && bin.placements) || [];
    pls.forEach((p) => {
      const rx = padX + (p.x_mm / L) * drawW;
      const rw = Math.max(8, (p.dx_mm / L) * drawW);
      const rh = Math.max(8, (p.dy_mm / H) * drawH);
      const ry = padY + drawH - ((p.y_mm + p.dy_mm) / H) * drawH;
      ctx.fillStyle = p.color_hex || '#2563eb';
      ctx.globalAlpha = p.col === 1 ? 0.55 : 0.82;
      ctx.fillRect(rx, ry, rw, rh);
      ctx.globalAlpha = 1;
      ctx.strokeStyle = '#0f172a';
      ctx.lineWidth = 1;
      ctx.strokeRect(rx, ry, rw, rh);
    });
    containerEl.innerHTML = '';
    containerEl.appendChild(cv);
  }

  function mount(containerEl, opts) {
    if (!containerEl) return null;
    const bin = opts && opts.bin;
    const spec = (opts && opts.spec) || {};
    const onSelect = opts && opts.onSelect;
    const L = (+spec.inner_len_mm || 12032) / 1000;
    const W = (+spec.inner_w_mm || 2352) / 1000;
    const H = (+spec.inner_h_mm || 2698) / 1000;
    const cCode = (spec.code || (bin && bin.container_code) || '40HQ').toUpperCase();
    const isOT = cCode.includes('OT');

    if (typeof window.THREE === 'undefined') {
      renderFallback2D(containerEl, bin, spec);
      return {
        setView: () => {},
        setShellMode: () => {},
        setDoorsOpen: () => {},
        setVisibleSteps: () => {},
        capturePngBlob: () => Promise.resolve(null),
        dispose: () => {},
      };
    }

    const THREE = window.THREE;
    const width = Math.max(360, containerEl.clientWidth || 720);
    const height = Math.max(320, containerEl.clientHeight || 390);
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
    renderer.setSize(width, height);
    renderer.outputEncoding = THREE.sRGBEncoding;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.06;

    containerEl.innerHTML = '';
    const dom = renderer.domElement;
    dom.style.width = '100%';
    dom.style.height = '100%';
    dom.style.display = 'block';
    dom.style.cursor = 'grab';
    containerEl.appendChild(dom);

    const scene = new THREE.Scene();
    scene.add(new THREE.HemisphereLight(0xf8fafc, 0x334155, 0.78));
    const keyL = new THREE.DirectionalLight(0xfffcf5, 1.38);
    keyL.position.set(14, 18, 12);
    scene.add(keyL);
    const fillL = new THREE.DirectionalLight(0xcfe2ff, 0.56);
    fillL.position.set(-14, 10, -12);
    scene.add(fillL);
    const inL = new THREE.PointLight(0xffffff, 0.45, 22);
    inL.position.set(0, H * 0.85, 0);
    scene.add(inL);

    const camera = new THREE.PerspectiveCamera(34, width / height, 0.1, 160);
    const root = new THREE.Group();
    scene.add(root);

    // 地面参考网格线 (轻微地台投影衬托)
    const grid = new THREE.GridHelper(Math.max(18, L + 6), 24, 0x94a3b8, 0xcbd5e1);
    grid.position.y = -0.14;
    if (Array.isArray(grid.material)) grid.material.forEach((m) => { m.transparent = true; m.opacity = 0.25; });
    else { grid.material.transparent = true; grid.material.opacity = 0.25; }
    root.add(grid);

    // ========== 1. 真实 ISO 集装箱壳体（居中原点，X沿柜长，Y向上，Z沿柜宽） ==========
    const cGrp = new THREE.Group();
    root.add(cGrp);
    const steelBlue = new THREE.MeshStandardMaterial({
      color: 0x1e3a5f, metalness: 0.48, roughness: 0.52,
      bumpMap: getCorrugatedBump(THREE), bumpScale: 0.045,
      transparent: true, opacity: 0.24, side: THREE.DoubleSide, depthWrite: false,
    });
    const steelSolid = new THREE.MeshStandardMaterial({
      color: 0x1e3a5f, metalness: 0.46, roughness: 0.5,
      bumpMap: getCorrugatedBump(THREE), bumpScale: 0.045, side: THREE.DoubleSide,
    });
    const frameMat = new THREE.MeshStandardMaterial({ color: 0x0f172a, metalness: 0.65, roughness: 0.36 });
    const cornerMat = new THREE.MeshStandardMaterial({ color: 0x334155, metalness: 0.72, roughness: 0.32 });
    const galvRodMat = new THREE.MeshStandardMaterial({ color: 0xd1d5db, metalness: 0.85, roughness: 0.22 });
    const floorMat = new THREE.MeshStandardMaterial({ map: getWoodFloorTex(THREE), roughness: 0.82, metalness: 0.05 });

    // 胶合板木地板 + 底部钢横梁
    const floorMesh = new THREE.Mesh(new THREE.BoxGeometry(L, 0.06, W), floorMat);
    floorMesh.position.set(0, -0.03, 0);
    cGrp.add(floorMesh);

    const beamGeo = new THREE.BoxGeometry(0.08, 0.08, W + 0.08);
    const nBeams = Math.max(6, Math.round(L * 1.4));
    for (let i = 0; i <= nBeams; i++) {
      const bm = new THREE.Mesh(beamGeo, frameMat);
      bm.position.set(-L * 0.5 + (L * i) / nBeams, -0.09, 0);
      cGrp.add(bm);
    }

    // 4 根底边梁 + 4 根顶边梁 + 4 根角柱 + 8 块 ISO 角件
    const railXGeo = new THREE.BoxGeometry(L + 0.12, 0.08, 0.08);
    const railZGeo = new THREE.BoxGeometry(0.08, 0.08, W + 0.12);
    const postYGeo = new THREE.BoxGeometry(0.09, H + 0.12, 0.09);
    const cornerGeo = new THREE.BoxGeometry(0.16, 0.15, 0.16);
    [-1, 1].forEach((sy) => {
      const py = sy < 0 ? -0.04 : H + 0.04;
      [-1, 1].forEach((sz) => {
        const rx = new THREE.Mesh(railXGeo, frameMat);
        rx.position.set(0, py, sz * (W * 0.5 + 0.03));
        cGrp.add(rx);
      });
      [-1, 1].forEach((sx) => {
        const rz = new THREE.Mesh(railZGeo, frameMat);
        rz.position.set(sx * (L * 0.5 + 0.03), py, 0);
        cGrp.add(rz);
      });
    });
    [-1, 1].forEach((sx) => {
      [-1, 1].forEach((sz) => {
        const pst = new THREE.Mesh(postYGeo, frameMat);
        pst.position.set(sx * (L * 0.5 + 0.03), H * 0.5, sz * (W * 0.5 + 0.03));
        cGrp.add(pst);
        [-0.04, H + 0.04].forEach((cy) => {
          const cr = new THREE.Mesh(cornerGeo, cornerMat);
          cr.position.set(sx * (L * 0.5 + 0.03), cy, sz * (W * 0.5 + 0.03));
          cGrp.add(cr);
        });
      });
    });

    // 侧墙 / 前墙 / 顶盖
    const shellMeshes = [];
    const wallLeft = new THREE.Mesh(new THREE.PlaneGeometry(L, H), steelBlue);
    wallLeft.position.set(0, H * 0.5, -W * 0.5);
    cGrp.add(wallLeft);
    shellMeshes.push(wallLeft);

    const wallRight = new THREE.Mesh(new THREE.PlaneGeometry(L, H), steelBlue);
    wallRight.position.set(0, H * 0.5, W * 0.5);
    cGrp.add(wallRight);
    shellMeshes.push(wallRight);

    const wallFront = new THREE.Mesh(new THREE.PlaneGeometry(W, H), steelBlue);
    wallFront.rotation.y = Math.PI * 0.5;
    wallFront.position.set(-L * 0.5, H * 0.5, 0);
    cGrp.add(wallFront);
    shellMeshes.push(wallFront);

    if (!isOT) {
      const roofM = new THREE.Mesh(new THREE.PlaneGeometry(L, W), steelBlue);
      roofM.rotation.x = -Math.PI * 0.5;
      roofM.position.set(0, H, 0);
      cGrp.add(roofM);
      shellMeshes.push(roofM);
    }

    // 集装箱外壳线框轮廓 (X-Ray 和 Wireframe 时尤为清晰)
    const wireBox = new THREE.LineSegments(
      new THREE.EdgesGeometry(new THREE.BoxGeometry(L, H, W)),
      new THREE.LineBasicMaterial({ color: 0x3b82f6, transparent: true, opacity: 0.45 })
    );
    wireBox.position.set(0, H * 0.5, 0);
    cGrp.add(wireBox);

    // 集装箱外部标识牌
    const markMat = new THREE.MeshBasicMaterial({
      map: getStenciledLogoTex(THREE, `ISO ${cCode} · ${Math.round(L * 1000)}×${Math.round(W * 1000)}×${Math.round(H * 1000)} mm`),
      transparent: true, opacity: 0.88, side: THREE.DoubleSide,
    });
    const markPlane = new THREE.Mesh(new THREE.PlaneGeometry(Math.min(3.6, L * 0.4), 0.72), markMat);
    markPlane.position.set(-L * 0.2, H - 0.52, W * 0.5 + 0.02);
    cGrp.add(markPlane);

    // 钢托盘限高虚线框（按实际柜型可用高度动态绘制）
    const effH = +((bin && bin.eff_stack_h_mm) || (spec && spec.eff_stack_h_mm) || 0);
    const limitH = effH > 0 ? Math.min(H - 0.04, (effH + 100) / 1000) : Math.min(H - 0.04, 2.4);
    const limLine = new THREE.LineSegments(
      new THREE.EdgesGeometry(new THREE.BoxGeometry(L - 0.04, 0.01, W - 0.04)),
      new THREE.LineBasicMaterial({ color: 0xd97706, transparent: true, opacity: 0.65 })
    );
    limLine.position.set(0, limitH, 0);
    cGrp.add(limLine);

    // 双开尾门与 4 根镀锌锁杆 (Pivot 在门框铰链外缘)
    const doorW = W * 0.5 - 0.01;
    const doorMat = new THREE.MeshStandardMaterial({ color: 0x1e3a5f, metalness: 0.45, roughness: 0.48, side: THREE.DoubleSide });
    const buildDoor = (isRight) => {
      const piv = new THREE.Group();
      const sgn = isRight ? 1 : -1;
      piv.position.set(L * 0.5 + 0.01, 0, sgn * (W * 0.5));
      const leaf = new THREE.Mesh(new THREE.BoxGeometry(0.05, H - 0.02, doorW), doorMat);
      leaf.position.set(0, H * 0.5, -sgn * (doorW * 0.5));
      piv.add(leaf);
      [0.25, 0.68].forEach((r) => {
        const rod = new THREE.Mesh(new THREE.CylinderGeometry(0.016, 0.016, H - 0.1, 8), galvRodMat);
        rod.position.set(0.036, H * 0.5, -sgn * (doorW * r));
        piv.add(rod);
      });
      cGrp.add(piv);
      return piv;
    };
    const doorL = buildDoor(false);
    const doorR = buildDoor(true);
    let doorTargetAngle = 2.05; // 默认敞开 117° 便于观察货柜内部
    let doorCurAngle = doorTargetAngle;

    // ========== 2. 3D 钢托盘板材包件 ==========
    const pls = (bin && bin.placements) || [];
    const cargoMeshes = [];
    const bundleGroups = [];
    const skidMat = new THREE.MeshStandardMaterial({ color: 0xcbd5e1, metalness: 0.78, roughness: 0.30 });
    const strapMat = new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.5 });

    pls.forEach((p, idx) => {
      const bg = new THREE.Group();
      const dx = (p.dx_mm || 4000) / 1000;
      const dy = (p.dy_mm || 400) / 1000;
      const dz = (p.dz_mm || 1000) / 1000;
      const px = -L * 0.5 + (p.x_mm || 0) / 1000 + dx * 0.5;
      const py = (p.y_mm || 0) / 1000;
      const pz = -W * 0.5 + (p.z_mm || 0) / 1000 + dz * 0.5;
      bg.position.set(px, py, pz);

      const skidH = p.has_pallet ? 0.095 : 0.0;
      if (skidH > 0) {
        const railN = Math.max(3, Math.round(dx * 0.8));
        for (let r = 0; r < railN; r++) {
          const rx = -dx * 0.45 + (dx * 0.9 * r) / Math.max(1, railN - 1);
          const runner = new THREE.Mesh(new THREE.BoxGeometry(0.08, skidH, dz * 0.94), skidMat);
          runner.position.set(rx, skidH * 0.5, 0);
          bg.add(runner);
        }
      }

      const bodyH = Math.max(0.08, dy - skidH);
      const topMat = new THREE.MeshStandardMaterial({
        color: new THREE.Color(p.color_hex || '#2563eb'),
        metalness: 0.36, roughness: 0.38,
      });
      const sideMat = new THREE.MeshStandardMaterial({
        map: getCargoCoreTex(THREE, !!p.is_sandwich),
        roughness: 0.72, metalness: 0.14,
      });
      const boxMats = [sideMat, sideMat, topMat, topMat, sideMat, sideMat];
      const cargoBox = new THREE.Mesh(new THREE.BoxGeometry(dx, bodyH, dz), boxMats);
      cargoBox.position.set(0, skidH + bodyH * 0.5, 0);
      cargoBox.userData = { placement: p, index: idx };
      bg.add(cargoBox);
      cargoMeshes.push(cargoBox);

      // 包件高亮边框线 + 捆扎钢带
      const edge = new THREE.LineSegments(
        new THREE.EdgesGeometry(new THREE.BoxGeometry(dx + 0.004, bodyH + 0.004, dz + 0.004)),
        new THREE.LineBasicMaterial({ color: 0x0f172a, transparent: true, opacity: 0.32 })
      );
      edge.position.copy(cargoBox.position);
      bg.add(edge);

      [-0.3, 0, 0.3].forEach((xr) => {
        const stM = new THREE.Mesh(new THREE.BoxGeometry(0.03, bodyH + 0.012, dz + 0.012), strapMat);
        stM.position.set(dx * xr, skidH + bodyH * 0.5, 0);
        bg.add(stM);
      });

      root.add(bg);
      bundleGroups.push(bg);
    });

    // ========== 3. 3D 物理重心 (CoG) 指示球与铅垂线 ==========
    const cog = (bin && bin.cog) || null;
    if (cog && pls.length) {
      const cx = -L * 0.5 + (+cog.x_mm || L * 500) / 1000;
      const cy = (+cog.y_mm || 800) / 1000;
      const cz = -W * 0.5 + (+cog.z_mm || W * 500) / 1000;
      const col = cog.balanced ? 0x10b981 : 0xf59e0b;
      const sphere = new THREE.Mesh(
        new THREE.SphereGeometry(0.14, 18, 18),
        new THREE.MeshBasicMaterial({ color: col })
      );
      sphere.position.set(cx, cy, cz);
      root.add(sphere);

      const plumb = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(cx, 0.01, cz), new THREE.Vector3(cx, cy, cz)]),
        new THREE.LineBasicMaterial({ color: col })
      );
      root.add(plumb);
    }

    // ========== 4. 交互控制、射线点击、步序播放 ==========
    let shellMode = 'xray';
    let yaw = 0.68;
    let pitch = 0.38;
    let distScale = 1.0;
    const tYaw = { v: yaw, pitch, dist: 1.0 };
    const baseDist = Math.max(L * 1.48, 9.5);

    const setView = (preset) => {
      if (preset === 'doors') { tYaw.v = 0.14; tYaw.pitch = 0.24; tYaw.dist = 0.92; }
      else if (preset === 'side') { tYaw.v = 1.56; tYaw.pitch = 0.16; tYaw.dist = 1.08; }
      else if (preset === 'top') { tYaw.v = 0.02; tYaw.pitch = 1.44; tYaw.dist = 1.06; }
      else { tYaw.v = 0.68; tYaw.pitch = 0.38; tYaw.dist = 1.0; }
    };

    const setShellMode = (mode) => {
      shellMode = mode || 'xray';
      shellMeshes.forEach((m) => {
        if (shellMode === 'solid') {
          m.visible = true;
          m.material = steelSolid;
        } else if (shellMode === 'wire') {
          m.visible = false;
        } else {
          m.visible = true;
          m.material = steelBlue;
        }
      });
    };

    const setDoorsOpen = (open) => {
      doorTargetAngle = open ? 2.05 : 0.0;
    };

    const setVisibleSteps = (maxStep) => {
      const n = Number(maxStep);
      bundleGroups.forEach((bg, i) => {
        bg.visible = !Number.isFinite(n) || i < n;
      });
    };

    let selectedMesh = null;
    const highlightMesh = (mesh) => {
      if (selectedMesh && selectedMesh.material && selectedMesh.material[2]) {
        selectedMesh.material[2].emissive.setHex(0x000000);
      }
      selectedMesh = mesh;
      if (mesh && mesh.material && mesh.material[2]) {
        mesh.material[2].emissive.setHex(0x1d4ed8);
      }
      if (typeof onSelect === 'function') {
        onSelect(mesh ? mesh.userData.placement : null);
      }
    };

    const raycaster = new THREE.Raycaster();
    const pointer = new THREE.Vector2();
    let dragging = false;
    let downX = 0;
    let downY = 0;
    let lastX = 0;
    let lastY = 0;

    dom.onpointerdown = (e) => {
      dragging = true;
      downX = lastX = e.clientX;
      downY = lastY = e.clientY;
      dom.style.cursor = 'grabbing';
      if (dom.setPointerCapture) try { dom.setPointerCapture(e.pointerId); } catch (_) {}
    };
    dom.onpointermove = (e) => {
      if (!dragging) return;
      const dx = e.clientX - lastX;
      const dy = e.clientY - lastY;
      lastX = e.clientX;
      lastY = e.clientY;
      tYaw.v -= dx * 0.008;
      tYaw.pitch = Math.max(0.05, Math.min(1.48, tYaw.pitch + dy * 0.006));
    };
    dom.onpointerup = (e) => {
      dragging = false;
      dom.style.cursor = 'grab';
      if (dom.releasePointerCapture) try { dom.releasePointerCapture(e.pointerId); } catch (_) {}
      if (Math.hypot(e.clientX - downX, e.clientY - downY) < 5) {
        const rect = dom.getBoundingClientRect();
        pointer.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
        pointer.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
        raycaster.setFromCamera(pointer, camera);
        const hits = raycaster.intersectObjects(cargoMeshes.filter((m) => m.parent && m.parent.visible), false);
        highlightMesh(hits.length ? hits[0].object : null);
      }
    };
    dom.onwheel = (e) => {
      e.preventDefault();
      tYaw.dist = Math.max(0.45, Math.min(1.9, tYaw.dist + (e.deltaY > 0 ? 0.09 : -0.09)));
    };

    let disposed = false;
    let rafId = 0;
    const tick = () => {
      if (disposed) return;
      yaw += (tYaw.v - yaw) * 0.14;
      pitch += (tYaw.pitch - pitch) * 0.14;
      distScale += (tYaw.dist - distScale) * 0.14;
      doorCurAngle += (doorTargetAngle - doorCurAngle) * 0.12;
      doorL.rotation.y = doorCurAngle;
      doorR.rotation.y = -doorCurAngle;

      const d = baseDist * distScale;
      const cx = Math.cos(pitch) * Math.cos(yaw) * d;
      const cz = Math.cos(pitch) * Math.sin(yaw) * d;
      const cy = H * 0.45 + Math.sin(pitch) * d;
      camera.position.set(cx, cy, cz);
      camera.lookAt(0, H * 0.42, 0);
      renderer.render(scene, camera);
      rafId = requestAnimationFrame(tick);
    };
    tick();

    const onResize = () => {
      if (disposed || !containerEl.isConnected) return;
      const nw = Math.max(360, containerEl.clientWidth || width);
      const nh = Math.max(320, containerEl.clientHeight || height);
      renderer.setSize(nw, nh);
      camera.aspect = nw / nh;
      camera.updateProjectionMatrix();
    };
    window.addEventListener('resize', onResize);

    return {
      setView,
      setShellMode,
      setDoorsOpen,
      setVisibleSteps,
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
        c2.fillText('DUOWEI · 柜 #' + ((bin && bin.index) || 1) + ' (' + cCode + ') 3D 装箱模拟图', 42, oh - 56);
        c2.fillStyle = '#475569';
        c2.font = '500 18px Inter, "Noto Sans SC", "Microsoft YaHei", sans-serif';
        c2.fillText('总载重 ' + ((bin && (bin.used_weight_kg / 1000).toFixed(2)) || '0') + 'T · 面积 ' + ((bin && bin.used_sqm) || 0) + '㎡ · ' + (effH || 2400) + 'mm 钢托盘规范', 42, oh - 26);
        out.toBlob((blob) => resolve(blob), 'image/png');
      }),
      dispose: () => {
        disposed = true;
        if (rafId) cancelAnimationFrame(rafId);
        window.removeEventListener('resize', onResize);
        scene.traverse((o) => { if (o.geometry) o.geometry.dispose(); });
        renderer.dispose();
        if (renderer.domElement && renderer.domElement.parentNode === containerEl) {
          containerEl.removeChild(renderer.domElement);
        }
      },
    };
  }

  window.TDContainer3D = { mount };
})();
