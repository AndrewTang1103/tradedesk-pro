/* v5.7 客户地图 · 地球视图
   借鉴 God's Eye View 的 3D 地球（CesiumJS，Apache-2.0），数据换成自己的：客户、航线、在途货。
   不用它里面禁止商用的图层（海底光缆、OpenSky、Google 3D）。
   Cesium 先找程序里自带的 web/vendor/cesium（打包.bat 会下载），没有就依次试国内外 CDN。
   底图默认用 Cesium 自带的 Natural Earth（离线可用），联网时可切到卫星图。 */
(function () {
  const $id = (x) => document.getElementById(x);
  const LS = { get(k, d) { try { const v = localStorage.getItem(k); return v == null ? d : v; } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* 无痕模式 */ } } };
  const _savedLayer = LS.get('td_earth_layer', 'sat');
  const E = { viewer: null, data: null, loading: null, layer: ['sat', 'amap', 'ne'].includes(_savedLayer) ? _savedLayer : 'sat', ents: {}, sel: null, pending: 0, focus: 0, fallbackWarned: {} };
  E.filter = LS.get('td_trk_filter', 'all');                 // 地图和列表：all 全部 / sailing 只看在途
  const folded = () => { try { return JSON.parse(LS.get('td_trk_fold', '{}')) || {}; } catch (e) { return {}; } };
  const shown = () => (E.data.ships || []).filter((s) => E.filter === 'all' || s.status !== 'arrived');
  const CDN = [
    '/static/vendor/cesium/',
    'https://registry.npmmirror.com/cesium/1.120.0/files/Build/Cesium/',
    'https://cdn.jsdelivr.net/npm/cesium@1.120.0/Build/Cesium/',
    'https://unpkg.com/cesium@1.120.0/Build/Cesium/'
  ];

  function loadScript(src) {
    return new Promise((res, rej) => {
      const s = document.createElement('script');
      s.src = src; s.onload = () => res(); s.onerror = () => { s.remove(); rej(new Error(src)); };
      document.head.appendChild(s);
    });
  }
  async function loadCesium(vendor) {
    if (window.Cesium) return true;
    const list = vendor ? CDN : CDN.slice(1);
    if (E.loading) return E.loading;
    E.loading = (async () => {
      for (const base of list) {
        try {
          window.CESIUM_BASE_URL = base;
          await loadScript(base + 'Cesium.js');
          if (!window.Cesium) continue;
          const l = document.createElement('link'); l.rel = 'stylesheet'; l.href = base + 'Widgets/widgets.css';
          document.head.appendChild(l);
          E.base = base;
          return true;
        } catch (e) { /* 试下一个 */ }
      }
      return false;
    })();
    return E.loading;
  }

  const money = (v, cur) => (cur ? cur + ' ' : '') + Number(v || 0).toLocaleString('en-US', { maximumFractionDigits: 0 });

  async function renderEarth() {
    const box = $id('geoBox'); if (!box) return;
    box.innerHTML = '<div class="earth"><div class="earth-globe" id="earthGlobe"><div class="earth-msg">正在载入地球…</div></div>' +
      '<aside class="earth-side" id="earthSide"></aside></div>';
    let d; try { d = await api('/api/earth'); } catch (e) { return showError(e); }
    E.data = d;
    if (E.pending) { const p = d.ships.find((x) => x.id === E.pending); if (p) { E.focus = p.id; if (p.status === 'arrived') E.filter = 'all'; } }
    renderSide();
    if (E.focus) { const p = d.ships.find((x) => x.id === E.focus); if (p) showInfo({ kind: 'ship', s: p }); }
    let globe = $id('earthGlobe'); if (!globe) return;
    // 程序里没带地球组件时，要用户点一下才去网上加载（不联网的电脑不会卡在这里）
    let allowCdn = false; try { allowCdn = localStorage.getItem('td_earth_cdn') === '1'; } catch (e) { /* 无痕模式 */ }
    if (!d.vendor && !window.Cesium && !allowCdn) {
      globe.innerHTML = '<div class="earth-msg"><b>3D 地球</b><p>程序里还没带地球组件。点下面从网上加载（约 5 MB，需联网）；运行一次「打包.bat」或「下载地球组件.bat」后就不用联网了。右边的在途货物和航线照常可看。</p><p style="margin-top:14px"><button class="btn btn-primary" id="earthLoad">加载 3D 地球</button></p></div>';
      await new Promise((res) => { $id('earthLoad').onclick = res; });
      globe.innerHTML = '<div class="earth-msg">正在载入地球…</div>';
    }
    const ok = await loadCesium(d.vendor);
    if (ok && !d.vendor) { try { localStorage.setItem('td_earth_cdn', '1'); } catch (e) { /* 忽略 */ } }
    globe = $id('earthGlobe'); if (!globe) return;
    if (!ok) {
      globe.innerHTML = '<div class="earth-msg"><b>3D 地球组件没载入</b><p>这台电脑连不上地球组件的下载地址。重新运行「打包.bat」会把组件下载进程序里，以后不联网也能用；右边的在途货物和航线照常可看。</p></div>';
      return;
    }
    try {
      buildViewer(globe); draw();
      if (E.pending) { const id = E.pending; E.pending = 0; setTimeout(() => showShip(id), 300); }
    } catch (e) {
      globe.innerHTML = '<div class="earth-msg"><b>3D 地球打不开</b><p>' + esc(e.message || String(e)) + '。可能是显卡驱动不支持 WebGL，换 Edge / Chrome 试试。</p></div>';
    }
  }
  window.renderEarth = renderEarth;

  function buildViewer(el) {
    const C = window.Cesium;
    if (E.viewer && !E.viewer.isDestroyed()) E.viewer.destroy();
    el.innerHTML = '';
    C.Ion.defaultAccessToken = '';
    const v = new C.Viewer(el, {
      baseLayer: false, baseLayerPicker: false, geocoder: false, homeButton: false, sceneModePicker: false,
      navigationHelpButton: false, animation: false, timeline: false, fullscreenButton: false, infoBox: false,
      selectionIndicator: false, terrainProvider: new C.EllipsoidTerrainProvider(), requestRenderMode: true,
      maximumRenderTimeChange: Infinity, useBrowserRecommendedResolution: false
    });
    E.viewer = v;
    v.resolutionScale = Math.min(window.devicePixelRatio || 1, 2);
    if (v.scene.postProcessStages && v.scene.postProcessStages.fxaa) v.scene.postProcessStages.fxaa.enabled = true;
    v.scene.globe.maximumScreenSpaceError = 1.35;
    v.scene.globe.tileCacheSize = 200;
    v.scene.globe.enableLighting = false;
    v.scene.globe.baseColor = C.Color.fromCssColorString('#0b1a2b');
    v.scene.backgroundColor = C.Color.fromCssColorString('#05070b');
    if (v.scene.skyBox) v.scene.skyBox.show = false;
    v.scene.fog.enabled = false;
    setLayer(E.layer);
    v.camera.setView({ destination: C.Cartesian3.fromDegrees(78, 24, 2.3e7) });
    v.screenSpaceEventHandler.setInputAction((ev) => {
      const p = v.scene.pick(ev.position);
      const td = p && p.id && p.id.tdInfo;
      if (td) showInfo(td);
    }, C.ScreenSpaceEventType.LEFT_CLICK);
  }

  function _bindLayerFallback(provider, currentKind, nextKind, msg) {
    let errs = 0, switched = false;
    provider.errorEvent.addEventListener(() => {
      if (switched || E.layer !== currentKind || !E.viewer || E.viewer.isDestroyed()) return;
      errs += 1;
      if (errs >= 6) {
        switched = true;
        if (!E.fallbackWarned[currentKind]) {
          E.fallbackWarned[currentKind] = true;
          toast(msg, false);
        }
        setLayer(nextKind, true);
      }
    });
  }

  async function setLayer(kind, isFallback) {
    const C = window.Cesium, v = E.viewer; if (!v) return;
    if (!['sat', 'amap', 'ne'].includes(kind)) kind = 'sat';
    E.layer = kind;
    if (!isFallback) LS.set('td_earth_layer', kind);
    v.imageryLayers.removeAll();
    try {
      if (kind === 'sat') {
        const sat = new C.UrlTemplateImageryProvider({
          url: 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
          maximumLevel: 18, credit: 'Esri, Maxar, Earthstar Geographics'
        });
        _bindLayerFallback(sat, 'sat', 'amap', '卫星底图连接受限，已自动切换为高清中文地图');
        v.imageryLayers.addImageryProvider(sat);
        const ref = new C.UrlTemplateImageryProvider({
          url: 'https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}',
          maximumLevel: 18, credit: 'Esri Boundaries & Places'
        });
        const refLayer = v.imageryLayers.addImageryProvider(ref);
        refLayer.alpha = 0.85;
      } else if (kind === 'amap') {
        const amap = new C.UrlTemplateImageryProvider({
          url: 'https://webrd0{s}.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=2&style=8&x={x}&y={y}&z={z}',
          subdomains: ['1', '2', '3', '4'], maximumLevel: 18, tileWidth: 512, tileHeight: 512, credit: '高德地图'
        });
        _bindLayerFallback(amap, 'amap', 'ne', '在线地图连接受限，已自动切换为离线地形');
        v.imageryLayers.addImageryProvider(amap);
      } else {
        const ne = await C.TileMapServiceImageryProvider.fromUrl(C.buildModuleUrl('Assets/Textures/NaturalEarthII'));
        v.imageryLayers.addImageryProvider(ne);
      }
    } catch (e) {
      if (kind !== 'ne') return setLayer(kind === 'sat' ? 'amap' : 'ne', true);
      toast('底图载入失败：' + (e.message || e), true);
    }
    v.scene.requestRender();
    document.querySelectorAll('[data-elayer]').forEach((b) => b.classList.toggle('on', b.dataset.elayer === kind));
  }

  function _cleanShipName(s) {
    let raw = String(s.vessel || '').trim();
    if (!raw || /\b(MOBILE|PHONE|TEL|FAX|EMAIL|E-?MAIL)\b/i.test(raw) || /\+\s*\d{6,}/.test(raw)) {
      return String(s.bl_no || '待核对提单').trim().slice(0, 18);
    }
    let name = raw.length > 18 ? raw.slice(0, 17) + '…' : raw;
    const voy = String(s.voyage || '').trim().slice(0, 8);
    if (voy && !/^\d{8,}$/.test(voy) && !name.toUpperCase().includes(voy.toUpperCase())) {
      name += ' ' + voy;
    }
    return name;
  }

  function shortShipLabel(s) {
    const arrived = s.status === 'arrived';
    const dest = String(s.dest || '').slice(0, 6);
    const name = _cleanShipName(s);
    const tail = arrived
      ? ('已到' + dest)
      : s.late
        ? '待确认到港'
        : s.eta
          ? (String(s.eta).slice(5) + ' 到' + dest)
          : ('待补开船日 → ' + dest);
    const full = name + ' · ' + tail;
    return full.length > 28 ? full.slice(0, 27) + '…' : full;
  }

  function _bucketByDeg(items, getLatLng, step) {
    const buckets = new Map();
    items.forEach((it) => {
      const [lat, lng] = getLatLng(it);
      if (lat == null || lng == null || Number.isNaN(lat) || Number.isNaN(lng)) return;
      const key = Math.round(lat / step) + ',' + Math.round(lng / step);
      if (!buckets.has(key)) buckets.set(key, []);
      buckets.get(key).push(it);
    });
    return Array.from(buckets.values());
  }

  function draw() {
    const C = window.Cesium, v = E.viewer, d = E.data; if (!v || !d) return;
    v.entities.removeAll();
    const col = (s) => C.Color.fromCssColorString(s);
    const flat = (pts) => C.Cartesian3.fromDegreesArray([].concat(...pts.map((p) => [p[1], p[0]])));
    const fontMain = '600 12px "TD Inter","TD Sans SC","PingFang SC","Microsoft YaHei",sans-serif';

    // 起运港：标签固定在圆点下方，绝不与上方在途船标签重叠
    v.entities.add({
      position: C.Cartesian3.fromDegrees(d.origin.lng, d.origin.lat),
      point: { pixelSize: 11, color: col('#ffffff'), outlineColor: col('#0071e3'), outlineWidth: 3 },
      label: {
        text: '起运 · ' + d.origin.name,
        font: '600 12px "TD Inter","TD Sans SC","PingFang SC","Microsoft YaHei",sans-serif',
        fillColor: col('#ffffff'),
        showBackground: true,
        backgroundColor: col('rgba(15,23,42,.88)'),
        backgroundPadding: new C.Cartesian2(8, 5),
        horizontalOrigin: C.HorizontalOrigin.CENTER,
        verticalOrigin: C.VerticalOrigin.TOP,
        pixelOffset: new C.Cartesian2(0, 14),
        eyeOffset: new C.Cartesian3(0, 0, -2000),
        disableDepthTestDistance: Number.POSITIVE_INFINITY
      },
      tdInfo: { kind: 'origin' }
    });

    // 航线（有合同的客户目的港）
    d.routes.forEach((r) => v.entities.add({
      polyline: {
        positions: flat(r.points), width: 1.5,
        material: new C.PolylineDashMaterialProperty({ color: col('rgba(120,180,255,.65)'), dashLength: 14 })
      },
      tdInfo: { kind: 'route', r }
    }));

    // 客户：同港/同国自动聚合，标签固定在右侧，与上方船标和下方起运港错开
    const maxT = Math.max(1, ...d.customers.map((c) => c.total || 0));
    _bucketByDeg(d.customers, (c) => [c.lat, c.lng], 0.25).forEach((grp) => {
      const sorted = grp.slice().sort((a, b) => (b.contracts ? 1 : 0) - (a.contracts ? 1 : 0) || (b.total || 0) - (a.total || 0));
      const rep = sorted[0];
      const anyContract = sorted.some((x) => x.contracts);
      const anyOwe = sorted.some((x) => x.outstanding > 0.5);
      const total = sorted.reduce((acc, x) => acc + (x.total || 0), 0);
      const size = total ? Math.min(22, 8 + 13 * Math.sqrt(total / maxT)) : (grp.length > 1 ? 8 : 6);
      const color = !anyContract ? '#a1a1a6' : anyOwe ? '#ff9f5a' : '#30d158';
      if (grp.length === 1) {
        const c = rep;
        const shortName = c.name.length > 18 ? c.name.slice(0, 17) + '…' : c.name;
        v.entities.add({
          position: C.Cartesian3.fromDegrees(c.lng, c.lat),
          point: { pixelSize: size, color: col(color).withAlpha(.92), outlineColor: col('#ffffff'), outlineWidth: 1.4 },
          label: c.contracts ? {
            text: shortName, font: '500 11.5px "TD Inter","TD Sans SC","PingFang SC","Microsoft YaHei",sans-serif',
            fillColor: col('#ffffff'), showBackground: true, backgroundColor: col('rgba(15,23,42,.78)'),
            backgroundPadding: new C.Cartesian2(6, 4),
            horizontalOrigin: C.HorizontalOrigin.LEFT, verticalOrigin: C.VerticalOrigin.CENTER,
            pixelOffset: new C.Cartesian2(Math.round(size / 2) + 8, 0),
            distanceDisplayCondition: new C.DistanceDisplayCondition(0, 1.6e7),
            scaleByDistance: new C.NearFarScalar(1.5e6, 1.0, 1.6e7, 0.85),
            disableDepthTestDistance: Number.POSITIVE_INFINITY
          } : undefined,
          tdInfo: { kind: 'customer', c }
        });
      } else {
        const place = rep.port_cn || rep.country || '港口';
        v.entities.add({
          position: C.Cartesian3.fromDegrees(rep.lng, rep.lat),
          point: { pixelSize: size + 2, color: col(color).withAlpha(.95), outlineColor: col('#ffffff'), outlineWidth: 2 },
          label: {
            text: place + ' · ' + grp.length + ' 家客户',
            font: fontMain, fillColor: col('#ffffff'), showBackground: true,
            backgroundColor: col('rgba(15,23,42,.86)'), backgroundPadding: new C.Cartesian2(7, 4),
            horizontalOrigin: C.HorizontalOrigin.LEFT, verticalOrigin: C.VerticalOrigin.CENTER,
            pixelOffset: new C.Cartesian2(Math.round(size / 2) + 9, 0),
            distanceDisplayCondition: new C.DistanceDisplayCondition(0, 2.4e7),
            disableDepthTestDistance: Number.POSITIVE_INFINITY
          },
          tdInfo: { kind: 'customer_cluster', items: sorted, place }
        });
      }
    });

    // 在途货（v5.9 提单跟踪）：先画全部航线，再按坐标桶聚合防文字堆叠
    const visibleShips = shown();
    visibleShips.forEach((s) => {
      const arrived = s.status === 'arrived', hot = s.id === E.focus;
      const tone = arrived ? '#30d158' : s.late ? '#ff6961' : '#ffb340';
      if (s.track && s.track.length > 1) v.entities.add({
        polyline: { positions: flat(s.track), width: 3, material: new C.PolylineGlowMaterialProperty({ glowPower: .25, color: col('#64d2ff') }) },
        tdInfo: { kind: 'ship', s }
      });
      if (s.done && s.done.length > 1) v.entities.add({
        polyline: {
          positions: flat(s.done), width: hot ? 5 : arrived ? 1.8 : s.track && s.track.length > 1 ? 1.6 : 3.2,
          material: new C.PolylineGlowMaterialProperty({ glowPower: .2, color: col(tone).withAlpha(hot ? 1 : arrived ? .6 : s.track && s.track.length > 1 ? .55 : 1) })
        },
        tdInfo: { kind: 'ship', s }
      });
      if (!arrived && s.rest && s.rest.length > 1) v.entities.add({
        polyline: { positions: flat(s.rest), width: 1.8, material: new C.PolylineDashMaterialProperty({ color: col(tone).withAlpha(.8), dashLength: 12 }) },
        tdInfo: { kind: 'ship', s }
      });
    });

    _bucketByDeg(visibleShips, (s) => s.pos || [], 0.45).forEach((grp) => {
      const sorted = grp.slice().sort((a, b) => (b.id === E.focus ? 1 : 0) - (a.id === E.focus ? 1 : 0));
      if (grp.length <= 2) {
        sorted.forEach((s, idx) => {
          const arrived = s.status === 'arrived', hot = s.id === E.focus;
          const tone = arrived ? '#30d158' : s.late ? '#ff6961' : '#ffb340';
          const jitterLng = idx === 1 && sorted[0].pos && Math.abs(sorted[0].pos[0] - s.pos[0]) < 0.01 && Math.abs(sorted[0].pos[1] - s.pos[1]) < 0.01 ? 0.06 : 0;
          v.entities.add({
            position: C.Cartesian3.fromDegrees(s.pos[1] + jitterLng, s.pos[0]),
            point: { pixelSize: hot ? 16 : arrived ? 9 : 12, color: col(tone), outlineColor: col(s.src === 'ais' ? '#64d2ff' : '#ffffff'), outlineWidth: 2.2 },
            label: {
              text: shortShipLabel(s),
              font: fontMain,
              fillColor: col('#ffffff'),
              showBackground: true,
              backgroundColor: col(arrived ? 'rgba(22,120,70,.90)' : s.late ? 'rgba(180,50,45,.92)' : 'rgba(179,71,13,.90)'),
              backgroundPadding: new C.Cartesian2(8, 5),
              horizontalOrigin: C.HorizontalOrigin.CENTER,
              verticalOrigin: C.VerticalOrigin.BOTTOM,
              pixelOffset: new C.Cartesian2(0, idx === 0 ? -18 : -48),
              eyeOffset: new C.Cartesian3(0, 0, hot ? -6000 : -3000 - idx * 400),
              scaleByDistance: new C.NearFarScalar(1.5e6, 1.0, 2.2e7, 0.82),
              distanceDisplayCondition: arrived && !hot ? new C.DistanceDisplayCondition(0, 4.5e6) : undefined,
              disableDepthTestDistance: Number.POSITIVE_INFINITY
            },
            tdInfo: { kind: 'ship', s }
          });
        });
      } else {
        const hotShip = sorted.find((x) => x.id === E.focus);
        const anchor = hotShip || sorted[0];
        const portName = (Math.abs(anchor.pos[0] - d.origin.lat) < 0.8 && Math.abs(anchor.pos[1] - d.origin.lng) < 0.8)
          ? d.origin.name
          : (anchor.origin || anchor.dest || '该海域');
        const hasPending = sorted.some((x) => !x.bl_date || /\bMOBILE\b/i.test(String(x.vessel || '')));
        if (hotShip) {
          const arrived = hotShip.status === 'arrived';
          const tone = arrived ? '#30d158' : hotShip.late ? '#ff6961' : '#ffb340';
          v.entities.add({
            position: C.Cartesian3.fromDegrees(hotShip.pos[1], hotShip.pos[0]),
            point: { pixelSize: 16, color: col(tone), outlineColor: col('#ffffff'), outlineWidth: 2.5 },
            label: {
              text: shortShipLabel(hotShip), font: fontMain, fillColor: col('#ffffff'), showBackground: true,
              backgroundColor: col(arrived ? 'rgba(22,120,70,.92)' : 'rgba(179,71,13,.94)'),
              backgroundPadding: new C.Cartesian2(8, 5),
              horizontalOrigin: C.HorizontalOrigin.CENTER, verticalOrigin: C.VerticalOrigin.BOTTOM,
              pixelOffset: new C.Cartesian2(0, -22), eyeOffset: new C.Cartesian3(0, 0, -6000),
              disableDepthTestDistance: Number.POSITIVE_INFINITY
            },
            tdInfo: { kind: 'ship', s: hotShip }
          });
        }
        v.entities.add({
          position: C.Cartesian3.fromDegrees(anchor.pos[1], anchor.pos[0]),
          point: { pixelSize: 15, color: col(hasPending ? '#d97706' : '#0071e3'), outlineColor: col('#ffffff'), outlineWidth: 2.5 },
          label: {
            text: portName + ' · ' + sorted.length + ' 票' + (hasPending ? '待核对/在途' : '在途') + '（点击展开）',
            font: fontMain, fillColor: col('#ffffff'), showBackground: true,
            backgroundColor: col(hasPending ? 'rgba(180,83,9,.92)' : 'rgba(15,23,42,.90)'),
            backgroundPadding: new C.Cartesian2(9, 5),
            horizontalOrigin: C.HorizontalOrigin.CENTER, verticalOrigin: C.VerticalOrigin.BOTTOM,
            pixelOffset: new C.Cartesian2(0, hotShip ? -52 : -22),
            eyeOffset: new C.Cartesian3(0, 0, -4500),
            disableDepthTestDistance: Number.POSITIVE_INFINITY
          },
          tdInfo: { kind: 'ship_cluster', items: sorted, portName }
        });
        // 拉近到 900km 以内时允许逐票展开单标签（按垂直步进防重叠）
        sorted.forEach((s, idx) => {
          if (hotShip && s.id === hotShip.id) return;
          const arrived = s.status === 'arrived';
          const tone = arrived ? '#30d158' : s.late ? '#ff6961' : '#ffb340';
          v.entities.add({
            position: C.Cartesian3.fromDegrees(s.pos[1] + (idx - 1) * 0.08, s.pos[0]),
            point: { pixelSize: 10, color: col(tone), outlineColor: col('#ffffff'), outlineWidth: 1.5, distanceDisplayCondition: new C.DistanceDisplayCondition(0, 9e5) },
            label: {
              text: shortShipLabel(s), font: fontMain, fillColor: col('#ffffff'), showBackground: true,
              backgroundColor: col('rgba(179,71,13,.88)'), backgroundPadding: new C.Cartesian2(7, 4),
              horizontalOrigin: C.HorizontalOrigin.CENTER, verticalOrigin: C.VerticalOrigin.BOTTOM,
              pixelOffset: new C.Cartesian2(0, -24 - idx * 28),
              distanceDisplayCondition: new C.DistanceDisplayCondition(0, 9e5),
              disableDepthTestDistance: Number.POSITIVE_INFINITY
            },
            tdInfo: { kind: 'ship', s }
          });
        });
      }
    });
    v.scene.requestRender();
  }

  // 航线按比例切成「已走」「未走」两段（前端只做显示，按折点线性近似就够）
  function cut(pts, f) {
    const segs = []; let tot = 0;
    for (let i = 0; i < pts.length - 1; i++) { const l = hav(pts[i], pts[i + 1]); segs.push(l); tot += l; }
    let goal = tot * Math.max(0, Math.min(1, f)), done = [pts[0]];
    for (let i = 0; i < segs.length; i++) {
      if (goal > segs[i]) { goal -= segs[i]; done.push(pts[i + 1]); continue; }
      const t = segs[i] ? goal / segs[i] : 0;
      done.push([pts[i][0] + (pts[i + 1][0] - pts[i][0]) * t, pts[i][1] + (pts[i + 1][1] - pts[i][1]) * t]);
      break;
    }
    if (done.length < 2) done.push(pts[0]);
    return { done };
  }
  function hav(a, b) {
    const r = Math.PI / 180, la1 = a[0] * r, la2 = b[0] * r, dl = (b[1] - a[1]) * r;
    const h = Math.sin((la2 - la1) / 2) ** 2 + Math.cos(la1) * Math.cos(la2) * Math.sin(dl / 2) ** 2;
    return 2 * Math.asin(Math.min(1, Math.sqrt(h)));
  }

  function fly(lat, lng, h) {
    const C = window.Cesium; if (!E.viewer || !C) return;
    E.viewer.camera.flyTo({ destination: C.Cartesian3.fromDegrees(lng, lat, h || 6e6), duration: 1.4 });
  }

  function renderSide() {
    const d = E.data, side = $id('earthSide'); if (!side) return;
    const withC = d.customers.filter((c) => c.contracts).sort((a, b) => b.outstanding - a.outstanding);
    side.innerHTML =
      '<div class="earth-bar"><label class="earth-o">起运港 <select class="select" id="earthOrigin">' +
        d.origins.map((o) => '<option value="' + o.code + '"' + (o.code === d.origin.code ? ' selected' : '') + '>' + esc(o.name) + '</option>').join('') + '</select></label>' +
      '<div class="earth-layers"><button class="btn btn-sm" data-elayer="sat">高清卫星</button><button class="btn btn-sm" data-elayer="amap">高清地图</button><button class="btn btn-sm" data-elayer="ne">离线地形</button></div></div>' +
      shipsBlock(d) +
      '<h4>有合同的客户 <span class="hint">' + withC.length + '</span></h4>' +
      '<div class="earth-cs">' + (withC.map((c) => '<button class="earth-c" data-ec="' + c.id + '"><span class="earth-dot' + (c.outstanding > 0.5 ? ' owe' : '') + '"></span><b>' + esc(c.name) + '</b>' +
        '<span class="hint">' + esc(c.port_cn || c.country) + (c.outstanding > 0.5 ? ' · 未收 ' + money(c.outstanding, c.currency) : ' · 已收齐') + '</span></button>').join('') || '<p class="hint">还没有合同</p>') + '</div>' +
      '<div class="earth-info" id="earthInfo"></div>' +
      '<p class="hint earth-note">' + (d.track && d.track.ais_key_set ? '船位每 ' + d.track.interval_hours + ' 小时从 AIS 拉一次；大洋中间收不到信号时沿航线推算。' : '船位按开船日期和航程估算（约 13 节、加 4 天靠港余量）。在「设置」里填 aisstream 免费密钥后改用 AIS 实时船位。') +
        ' 每天 ' + esc((d.track && d.track.report_time) || '09:00') + ' 出在途货日报。' + (d.unplaced ? ' 另有 ' + d.unplaced + ' 家客户没填国家，没法上地球。' : '') + '</p>';
    $id('earthOrigin').onchange = async (e) => { const r = await api('/api/earth/settings', { origin: e.target.value }); toast(r.message, !r.ok); renderEarth(); };
    side.querySelectorAll('[data-elayer]').forEach((b) => b.onclick = () => setLayer(b.dataset.elayer));
    side.querySelectorAll('[data-eship]').forEach((b) => {
      b.onclick = () => focusShip(d.ships[+b.dataset.eship]);
      b.onkeydown = (e) => { if ((e.key === 'Enter' || e.key === ' ') && e.target === b) { e.preventDefault(); b.click(); } };
    });
    side.querySelectorAll('[data-edel]').forEach((b) => b.onclick = async (e) => {
      e.stopPropagation();
      const s = d.ships.find((x) => x.id === +b.dataset.edel);
      if (!(await tdConfirm('删除「' + ((s && (s.vessel || s.bl_no)) || '这条跟踪') + '」？提单原件不会删，相关的待办会一起关掉。', { title: '删除船期跟踪', danger: true }))) return;
      const r = await api('/api/track/delete', { id: +b.dataset.edel }); toast(r.message, !r.ok); renderEarth();
    });
    $id('trkUp').onclick = () => trkUpload();
    $id('trkArc').onclick = () => trkArchive();
    side.querySelectorAll('[data-tf]').forEach((b) => b.onclick = () => { E.filter = b.dataset.tf; LS.set('td_trk_filter', E.filter); renderSide(); if (E.viewer) draw(); });
    side.querySelectorAll('[data-tg]').forEach((b) => b.onclick = () => {
      const f = folded(); f[b.dataset.tg] = !f[b.dataset.tg]; LS.set('td_trk_fold', JSON.stringify(f));
      b.parentNode.classList.toggle('shut', !!f[b.dataset.tg]); b.setAttribute('aria-expanded', String(!f[b.dataset.tg]));
    });
    $id('trkRep').onclick = () => trkReport();
    $id('trkSet').onclick = () => trkSettings();
    $id('trkRefresh').onclick = async (e) => {
      const b = e.currentTarget; b.disabled = true; b.textContent = '刷新中…';
      try { const r = await api('/api/track/refresh', {}); toast(r.message || '已刷新', !r.ok); } finally { renderEarth(); }
    };
    side.querySelectorAll('[data-ec]').forEach((b) => b.onclick = () => { const c = d.customers.find((x) => x.id === +b.dataset.ec); fly(c.lat, c.lng, 4e6); showInfo({ kind: 'customer', c }); });
    document.querySelectorAll('[data-elayer]').forEach((b) => b.classList.toggle('on', b.dataset.elayer === E.layer));
  }

  function shipCard(s) {
    const arrived = s.status === 'arrived', i = E.data.ships.indexOf(s);
    const srcTag = arrived ? '<span class="trk-src done">已到港</span>' : s.src === 'ais' ? '<span class="trk-src ais">AIS 实时</span>' : s.src === 'ais_old' ? '<span class="trk-src old">AIS ' + esc(ago(s.fix_at)) + '</span>' : '<span class="trk-src">估算</span>';
    const line = arrived ? (s.arrived_at || '').slice(0, 10) + ' 到 ' + esc(s.dest) :
      s.late ? '已过预计到港 ' + esc((s.eta || '').slice(5)) + '，确认一下到了没有' :
      (s.bl_date ? esc(s.bl_date.slice(5)) + ' 开船 · ' : '') + '预计 ' + esc((s.eta || '').slice(5)) + ' 到 ' + esc(s.dest) + (s.remaining_nm ? ' · 还剩 ' + s.remaining_nm.toLocaleString() + ' 海里' : '');
    return '<div class="earth-ship' + (s.late ? ' late' : '') + (arrived ? ' done' : '') + (s.id === E.focus ? ' hot' : '') + '" data-eship="' + i + '" role="button" tabindex="0">' +
      '<button class="trk-x" data-edel="' + s.id + '" title="删除这条跟踪" aria-label="删除这条跟踪">×</button>' +
      '<b>' + esc((s.vessel || '船名未填') + (s.voyage ? ' ' + s.voyage : '')) + '</b>' + srcTag +
      '<span>' + esc(s.bl_no || '提单号未填') + ' · ' + esc(s.origin || '起运港') + ' → ' + esc(s.dest || '目的港') + (s.files > 1 ? ' · ' + s.files + ' 份文件' : '') + '</span>' +
      '<i class="earth-prog"><i style="width:' + Math.round(s.progress * 100) + '%"></i></i>' +
      '<span class="hint">' + line + (s.missing && s.missing.length ? ' · <em class="trk-miss">缺' + esc(s.missing.join('、')) + '</em>' : '') + '</span></div>';
  }

  // 右侧「提单」：按客户分组，可折叠；在途 / 全部 切换同时作用于地图
  function shipsBlock(d) {
    const all = d.ships || [], sail = all.filter((x) => x.status !== 'arrived').length, list = shown(), fold = folded();
    const groups = {};
    list.forEach((s) => { const k = s.customer_id || 0; (groups[k] = groups[k] || { name: s.customer || '未关联客户', id: k, items: [] }).items.push(s); });
    const gs = Object.values(groups).sort((a, b) => (a.id ? 0 : 1) - (b.id ? 0 : 1) ||
      b.items.filter((x) => x.status !== 'arrived').length - a.items.filter((x) => x.status !== 'arrived').length || a.name.localeCompare(b.name));
    return '<div class="earth-h"><h4>提单 <span class="hint">在途 ' + sail + ' · 共 ' + all.length + '</span></h4>' +
      '<div class="earth-tacts"><button class="btn btn-sm btn-primary" id="trkUp">上传提单</button><button class="btn btn-sm" id="trkArc" title="按客户汇总的全部提单和上传记录">提单档案</button><button class="btn btn-sm" id="trkRep">日报</button>' +
      '<button class="btn btn-sm" id="trkRefresh" title="重新推算；填了 AIS 密钥时顺便拉一次实时船位">刷新船位</button><button class="btn btn-sm" id="trkSet" title="AIS 密钥、汇报时间">设置</button></div></div>' +
      (all.length ? '<div class="seg trk-seg" role="group" aria-label="显示哪些提单"><button class="' + (E.filter === 'sailing' ? 'on' : '') + '" data-tf="sailing">在途 ' + sail + '</button>' +
        '<button class="' + (E.filter === 'all' ? 'on' : '') + '" data-tf="all">全部 ' + all.length + '</button></div>' : '') +
      (gs.length ? gs.map((g) => {
        const n = g.items.filter((x) => x.status !== 'arrived').length, key = String(g.id), shut = !!fold[key] && !g.items.some((x) => x.id === E.focus);
        return '<div class="trk-grp' + (shut ? ' shut' : '') + '"><button class="trk-gh" data-tg="' + key + '" aria-expanded="' + !shut + '"><b>' + esc(g.name) + '</b>' +
          '<span class="hint">' + (n ? '在途 ' + n : '') + (n && g.items.length > n ? ' · ' : '') + (g.items.length > n ? '已到 ' + (g.items.length - n) : '') + '</span></button>' +
          '<div class="trk-gb">' + g.items.map(shipCard).join('') + '</div></div>';
      }).join('')
        : all.length ? '<p class="hint">在途的都到港了。点「全部」看已到港的提单，它们的航线一直留在地图上。</p>'
        : '<p class="hint">还没有提单。点「上传提单」，认出船名、港口和开船日期后航线马上画在地球上，以后每次打开都在；登记出运批次时填了提单号的也会自动进来。</p>');
  }

  function showInfo(t) {
    const box = $id('earthInfo'); if (!box) return;
    E.sel = t;
    if (t.kind === 'customer') {
      const c = t.c, d = E.data;
      box.innerHTML = '<h4>' + esc(c.name) + '</h4><div class="pv-f"><span>国家</span><div>' + esc(c.country) + '</div></div>' +
        '<div class="pv-f"><span>目的港</span><div><select class="select" id="earthPort"><option value="">按国家默认</option>' +
        d.ports.map((p) => '<option value="' + p.code + '"' + (p.code === c.port && c.port_src === '手动' ? ' selected' : '') + '>' + esc(p.name + ' ' + p.en + ' · ' + p.country) + '</option>').join('') + '</select>' +
        '<small class="hint">' + (c.port_src === '单据' ? '从单据里的贸易术语认出：' + esc(c.port_cn) : c.port_src === '国家默认' ? '现在按国家默认：' + esc(c.port_cn) : '') + '</small></div></div>' +
        (c.contracts ? '<div class="pv-f"><span>合同</span><div>' + c.contracts + ' 份 · ' + money(c.total, c.currency) + '</div></div><div class="pv-f"><span>未收</span><div>' + money(c.outstanding, c.currency) + '</div></div>' : '') +
        '<div class="earth-acts"><button class="btn btn-sm" onclick="openCustomer(' + c.id + ')">客户详情</button><button class="btn btn-sm" onclick="openFilingFor({customer_id:' + c.id + '})">客户文件夹</button></div>';
      $id('earthPort').onchange = async (e) => { const r = await api('/api/earth/port', { customer_id: c.id, port: e.target.value }); toast(r.message, !r.ok); renderEarth(); };
    } else if (t.kind === 'ship') {
      const s = t.s, arrived = s.status === 'arrived';
      const rows = [['客户', s.customer || '未关联'], ['提单号', s.bl_no || '—'], ['船公司', s.carrier || '—'],
        ['船名航次', ((s.vessel || '没认出') + ' ' + (s.voyage || '')).trim()], ['航线', (s.origin || '?') + ' → ' + (s.dest || '?')],
        ['开船', s.bl_date || '—'], [arrived ? '到港' : '预计到港', arrived ? s.arrived_at : (s.eta || '—') + (s.late ? '（已超过）' : '')],
        ['船位来源', s.src === 'ais' ? 'AIS 实时（' + ago(s.fix_at) + '，' + (s.sog != null ? s.sog.toFixed(1) + ' 节' : '') + '）' : s.src === 'ais_old' ? 'AIS ' + ago(s.fix_at) + '，之后沿航线推算' : '按开船日期估算'],
        ['MMSI', s.mmsi || (s.src === 'est' ? '没认出（填了 AIS 密钥会自动认）' : '—')], ['柜号', (s.containers || '—').split(',').join(' ')]];
      if (s.ais_eta || s.ais_dest) rows.push(['船报', (s.ais_dest || '') + (s.ais_eta ? ' · ETA ' + s.ais_eta : '')]);
      box.innerHTML = '<h4>' + esc((s.vessel || '在途货') + ' ' + (s.voyage || '')) + '</h4>' +
        rows.map((x) => '<div class="pv-f"><span>' + x[0] + '</span><div>' + esc(String(x[1] || '')) + '</div></div>').join('') +
        (s.gates && s.gates.length ? '<div class="trk-gates">' + s.gates.map((g) => '<span class="' + (g.passed ? 'on' : '') + '">' + (g.passed ? '✓ ' : '') + esc(g.name) + '</span>').join('') + '</div>' : '') +
        (s.events && s.events.length ? '<ol class="trk-ev">' + s.events.map((e) => '<li><time>' + esc(e.ts.slice(5, 16)) + '</time>' + esc(e.text) + '</li>').join('') + '</ol>' : '') +
        '<div class="earth-acts"><button class="btn btn-sm" id="trkEdit">改信息</button>' +
        (arrived ? '<button class="btn btn-sm" id="trkUnarr">改回在途</button>' : '<button class="btn btn-sm btn-primary" id="trkArr">标记到港</button><button class="btn btn-sm" id="trkFix">补一个船位</button>') +
        (s.contract_id ? '<button class="btn btn-sm" onclick="tdOpenContract(' + s.contract_id + ')">打开合同</button>' : '') +
        (s.has_file ? '<a class="btn btn-sm" href="/api/track/file?id=' + s.id + '" target="_blank" rel="noopener">打开提单原件</a><button class="btn btn-sm" id="trkRe" title="用规则和 AI 再读一遍原件">重新识别</button>' : '') +
        (s.files > 1 ? '<button class="btn btn-sm" id="trkFiles">全部 ' + s.files + ' 份文件</button>' : '') +
        '<button class="btn btn-sm danger" id="trkDel">删除</button></div>';
      $id('trkEdit').onclick = () => trkEdit(s);
      if ($id('trkFiles')) $id('trkFiles').onclick = () => trkArchive(s.id);
      if ($id('trkArr')) $id('trkArr').onclick = async () => { const r = await api('/api/track/arrived', { id: s.id }); toast(r.message, !r.ok); renderEarth(); };
      if ($id('trkUnarr')) $id('trkUnarr').onclick = async () => { const r = await api('/api/track/arrived', { id: s.id, undo: 1 }); toast(r.message, !r.ok); renderEarth(); };
      if ($id('trkFix')) $id('trkFix').onclick = () => trkFix(s);
      if ($id('trkRe')) $id('trkRe').onclick = async (e) => {
        if (!(await tdConfirm('重新识别会用原件里认出来的信息覆盖现在的船名、港口、日期（提单号不变）。继续？', { title: '重新识别提单' }))) return;
        e.target.disabled = true; e.target.textContent = '识别中…';
        const r = await api('/api/track/reparse', { id: s.id }); toast(r.message + (r.missing && r.missing.length ? '，还缺' + r.missing.join('、') : ''), !r.ok);
        await reloadData(); const n = E.data.ships.find((x) => x.id === s.id); if (n) { showInfo({ kind: 'ship', s: n }); if (r.ok) trkEdit(n, '核对一下重新识别的结果，不对的直接改。'); }
      };
      $id('trkDel').onclick = async () => { if (!(await tdConfirm('删除这条跟踪？提单原件不会删，相关的待办会一起关掉。', { title: '删除船期跟踪', danger: true }))) return; const r = await api('/api/track/delete', { id: s.id }); toast(r.message, !r.ok); renderEarth(); };
    } else if (t.kind === 'route') {
      box.innerHTML = '<h4>' + esc(E.data.origin.name) + ' → ' + esc(t.r.name) + '</h4><p class="hint">海运约 ' + t.r.days + ' 天（估算）</p>';
    } else if (t.kind === 'ship_cluster') {
      const items = t.items || [];
      box.innerHTML = '<h4>' + esc(t.portName || '港口') + ' · 共 ' + items.length + ' 票货</h4>' +
        '<p class="hint" style="margin-bottom:8px">多票货物位于同一位置，已自动聚合避免文字重叠。可逐票核对、重新识别或删除无效记录。</p>' +
        '<div class="earth-cluster-list">' + items.map((s) =>
          '<div class="earth-cluster-item">' +
            '<div class="earth-ci-main"><b>' + esc(_cleanShipName(s)) + '</b>' +
              '<span class="hint">' + esc((s.bl_no || '提单号未填') + ' · ' + (s.origin || '?') + ' → ' + (s.dest || '?') + (s.bl_date ? ' · ' + s.bl_date : ' · 缺开船日')) + '</span></div>' +
            '<div class="earth-ci-acts">' +
              '<button type="button" class="btn btn-sm" data-sc-edit="' + s.id + '">核对</button>' +
              (s.has_file ? '<button type="button" class="btn btn-sm" data-sc-re="' + s.id + '">重识</button>' : '') +
              '<button type="button" class="btn btn-sm danger" data-sc-del="' + s.id + '">删</button>' +
            '</div>' +
          '</div>'
        ).join('') + '</div>';
      box.querySelectorAll('[data-sc-edit]').forEach((b) => b.onclick = () => {
        const s = items.find((x) => x.id === +b.dataset.scEdit);
        if (s) trkEdit(s);
      });
      box.querySelectorAll('[data-sc-re]').forEach((b) => b.onclick = async () => {
        const s = items.find((x) => x.id === +b.dataset.scRe);
        if (!s) return;
        b.disabled = true; b.textContent = '识别中…';
        const r = await api('/api/track/reparse', { id: s.id });
        toast(r.message || '重新识别完成', !r.ok);
        await reloadData();
        const n = E.data && E.data.ships.find((x) => x.id === s.id);
        if (n && r.ok) trkEdit(n, '核对重新识别结果，无误后保存。');
      });
      box.querySelectorAll('[data-sc-del]').forEach((b) => b.onclick = async () => {
        const s = items.find((x) => x.id === +b.dataset.scDel);
        if (!(await tdConfirm('删除「' + ((s && (s.vessel || s.bl_no)) || '这条跟踪') + '」？提单原件不会删。', { title: '删除船期跟踪', danger: true }))) return;
        const r = await api('/api/track/delete', { id: +b.dataset.scDel });
        toast(r.message, !r.ok);
        renderEarth();
      });
    } else if (t.kind === 'customer_cluster') {
      const items = t.items || [];
      box.innerHTML = '<h4>' + esc(t.place || '港口') + ' · ' + items.length + ' 家客户</h4>' +
        '<div class="earth-cluster-list">' + items.map((c) =>
          '<div class="earth-cluster-item">' +
            '<div class="earth-ci-main"><b>' + esc(c.name) + '</b>' +
              '<span class="hint">' + esc(c.country || '') + (c.contracts ? (' · 合同 ' + c.contracts + ' 份 · ' + (c.outstanding > 0.5 ? '未收 ' + money(c.outstanding, c.currency) : '已收齐')) : ' · 暂无合同') + '</span></div>' +
            '<div class="earth-ci-acts"><button type="button" class="btn btn-sm" onclick="openCustomer(' + c.id + ')">客户详情</button></div>' +
          '</div>'
        ).join('') + '</div>';
    }
  }

  function focusShip(s, quiet) {
    if (!s) return;
    E.focus = s.id;
    const p = s.pos || [];
    if (p.length === 2) {
      // 有完整航线时把整条线框进视野，否则飞到船的位置
      const pts = [].concat(s.done || [], s.rest || []);
      const C = window.Cesium;
      if (E.viewer && C && pts.length > 1) {
        const lats = pts.map((x) => x[0]), lngs = pts.map((x) => x[1]);
        const w = Math.min(...lngs), e = Math.max(...lngs), so = Math.min(...lats), n = Math.max(...lats);
        if (e - w < 300) E.viewer.camera.flyTo({ destination: C.Rectangle.fromDegrees(w - 6, so - 6, e + 6, n + 6), duration: 1.4 });
        else fly(p[0], p[1], 6e6);
      } else fly(p[0], p[1], 5e6);
    }
    if (E.viewer) draw();
    renderSide();
    showInfo({ kind: 'ship', s });
    const card = document.querySelector('.earth-ship.hot');
    if (card && !quiet) card.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }

  // 从别处（档案、上传）跳过来看某一票：切到地球模式再定位
  function showShip(id) {
    E.pending = id;
    const sel = document.getElementById('geoMode');
    const here = typeof S === 'undefined' || S.view === 'dashboard';
    if (here && E.data && document.getElementById('earthSide') && (!sel || sel.value === 'earth')) {
      const s = E.data.ships.find((x) => x.id === id);
      E.pending = 0;
      if (s && s.status === 'arrived' && E.filter !== 'all') { E.filter = 'all'; LS.set('td_trk_filter', 'all'); }
      if (s) return focusShip(s);
      return toast('这票没有坐标（起运港或目的港没认出），在提单档案里改一下港口就能上图', true);
    }
    if (sel && sel.value !== 'earth') { sel.value = 'earth'; LS.set('td_geo_mode', 'earth'); }
    if (!here && typeof go === 'function') go('dashboard');          // 进「客户地图与统计」会自己载入地球
    else if (typeof loadGeo === 'function') loadGeo(); else renderEarth();
    setTimeout(() => { const p = document.getElementById('geoPanel'); if (p) p.scrollIntoView({ block: 'start', behavior: 'smooth' }); }, 200);
  }
  window.tdShowShip = showShip;

  const KIND = { draft: '草本', original: '正本', telex: '电放', seaway: '海运单', copy: '副本', '': '提单' };

  async function trkArchive(onlyId) {
    let a; try { a = await api('/api/track/archive'); } catch (e) { return showError(e); }
    let ul = { items: [] }; try { ul = await api('/api/track/uploads'); } catch (e) { /* 记录读不到不影响档案 */ }
    const st = { tab: 'cust', q: '', status: onlyId ? 'all' : LS.get('td_arc_status', 'all') };
    const statusOf = (s) => s.status === 'arrived' ? '<span class="trk-pill ok">已到港 ' + esc((s.arrived_at || '').slice(5, 10)) + '</span>' :
      s.late ? '<span class="trk-pill bad">超过预计到港</span>' : '<span class="trk-pill">在途 · 预计 ' + esc((s.eta || '').slice(5)) + '</span>';
    const hay = (s) => [s.bl_no, s.vessel, s.voyage, s.customer, s.origin, s.dest, s.contract_no, (s.containers || '')].join(' ').toLowerCase();
    function body() {
      const q = st.q.trim().toLowerCase();
      if (st.tab === 'log') {
        const rows = ul.items.filter((u) => !q || [u.file_name, u.bl_no, u.customer, u.status_label].join(' ').toLowerCase().includes(q));
        return '<p class="hint">每次上传和文档中心自动认出的提单都记在这里。内容完全一样的文件会被拦下，不会重复建跟踪；同一提单号的草本、正本会并到同一票。</p>' +
          (rows.length ? '<table class="trk-log"><thead><tr><th>时间</th><th>文件</th><th>提单号</th><th>结果</th><th></th></tr></thead><tbody>' + rows.map((u) =>
            '<tr class="' + (u.status === 'dup_file' ? 'dup' : u.status === 'failed' ? 'bad' : '') + '"><td>' + esc((u.created_at || '').slice(5, 16)) + '</td>' +
            '<td><b>' + esc(u.file_name) + '</b><small>' + esc(u.customer || '') + (u.kind ? ' · ' + esc(u.kind_label) : '') + (u.source === 'folder' ? ' · 文档中心' : '') + '</small></td>' +
            '<td>' + esc(u.bl_no || '—') + '</td><td>' + esc(u.status_label) + (u.message && u.status !== 'ok' ? '<small>' + esc(u.message) + '</small>' : '') + '</td>' +
            '<td>' + (u.track_id && u.status !== 'failed' ? '<button class="link" data-amap="' + u.track_id + '">看这票</button>' : '') +
            (u.saved || u.file_id ? ' <a class="link" href="/api/track/file?upload=' + u.id + '" target="_blank" rel="noopener">原件</a>' : '') + '</td></tr>').join('') + '</tbody></table>'
            : '<p class="hint">还没有上传记录。</p>');
      }
      const groups = a.groups.map((g) => ({ ...g, items: g.items.filter((s) => (!onlyId || s.id === onlyId) && (st.status === 'all' || s.status !== 'arrived') && (!q || hay(s).includes(q))) }))
        .filter((g) => g.items.length);
      if (!groups.length) return '<p class="hint">' + (a.total ? '没有符合条件的提单。' : '还没有提单。在地球右侧点「上传提单」开始。') + '</p>';
      return groups.map((g) => '<details class="arc-g" open><summary><b>' + esc(g.customer) + '</b><span class="hint">' + g.items.length + ' 票' +
          (g.sailing ? ' · 在途 ' + g.sailing : '') + (g.arrived ? ' · 已到 ' + g.arrived : '') + (g.containers ? ' · ' + g.containers + ' 个柜' : '') + '</span>' +
          (g.customer_id ? '<button class="link" data-acust="' + g.customer_id + '">客户详情</button>' : '') + '</summary>' +
        g.items.map((s) => '<div class="arc-i"><div class="arc-m"><b>' + esc(s.bl_no || '提单号未填') + '</b>' + statusOf(s) +
            '<span>' + esc(((s.vessel || '船名未填') + ' ' + (s.voyage || '')).trim()) + ' · ' + esc(s.origin || '?') + ' → ' + esc(s.dest || '?') +
            (s.bl_date ? ' · ' + esc(s.bl_date) + ' 开船' : '') + (s.contract_no ? ' · 合同 ' + esc(s.contract_no) : '') + '</span>' +
            (s.containers ? '<small>' + esc(String(s.containers).split(',').join(' ')) + '</small>' : '') +
            (s.uploads && s.uploads.length ? '<div class="arc-f">' + s.uploads.map((u) => '<a href="/api/track/file?upload=' + u.id + '" target="_blank" rel="noopener" title="' + esc(u.file_name + ' · ' + (u.created_at || '')) + '">' +
              esc(KIND[u.kind || ''] || '提单') + ' · ' + esc((u.created_at || '').slice(5, 10)) + '</a>').join('') + '</div>'
              : s.has_file ? '<div class="arc-f"><a href="/api/track/file?id=' + s.id + '" target="_blank" rel="noopener">原件</a></div>' : '<div class="arc-f"><span class="hint">手动登记，没有原件</span></div>') +
          '</div><div class="arc-a">' + (s.no_map ? '<span class="hint" title="起运港或目的港没认出">没上图</span>' : '<button class="btn btn-sm" data-amap="' + s.id + '">地图上看</button>') +
            '<button class="btn btn-sm" data-aedit="' + s.id + '">改信息</button><button class="btn btn-sm danger" data-adel="' + s.id + '">删除</button></div></div>').join('') +
        '</details>').join('');
    }
    openDrawer(onlyId ? '这票提单的文件' : '提单档案', '<div class="arc-top"><div class="seg" role="tablist"><button data-atab="cust" class="on">按客户</button><button data-atab="log">上传记录 ' + ul.items.length + '</button></div>' +
      '<input class="input" id="arcQ" type="search" placeholder="搜提单号、船名、客户、柜号"><select class="select" id="arcS"><option value="all">全部</option><option value="sailing">只看在途</option></select></div>' +
      '<p class="hint arc-sum">' + a.total + ' 票提单，' + a.groups.length + ' 个客户' + (a.dups_blocked ? ' · 已拦下 ' + a.dups_blocked + ' 次重复上传' : '') + '</p><div id="arcBody"></div>');
    $id('drawer').classList.add('wide');
    const paint = () => {
      $id('arcBody').innerHTML = body();
      $id('arcBody').querySelectorAll('[data-amap]').forEach((b) => b.onclick = () => { closeDrawer(); showShip(+b.dataset.amap); });
      $id('arcBody').querySelectorAll('[data-acust]').forEach((b) => b.onclick = (e) => { e.preventDefault(); closeDrawer(); openCustomer(+b.dataset.acust); });
      $id('arcBody').querySelectorAll('[data-aedit]').forEach((b) => b.onclick = async () => {
        const s = (E.data && E.data.ships.find((x) => x.id === +b.dataset.aedit)) || a.groups.flatMap((g) => g.items).find((x) => x.id === +b.dataset.aedit);
        if (!E.data) { try { E.data = await api('/api/earth'); } catch (e) { return showError(e); } }
        trkEdit(s);
      });
      $id('arcBody').querySelectorAll('[data-adel]').forEach((b) => b.onclick = async () => {
        if (!(await tdConfirm('删除这票提单的跟踪？原件文件不会删，删除后同一份文件可以重新上传。', { title: '删除归档提单跟踪', danger: true }))) return;
        const r = await api('/api/track/delete', { id: +b.dataset.adel }); toast(r.message, !r.ok);
        a = await api('/api/track/archive'); paint(); if (document.getElementById('earthSide')) reloadData();
      });
    };
    $id('arcS').value = st.status;
    $id('arcQ').oninput = (e) => { st.q = e.target.value; paint(); };
    $id('arcS').onchange = (e) => { st.status = e.target.value; LS.set('td_arc_status', st.status); paint(); };
    document.querySelectorAll('[data-atab]').forEach((b) => b.onclick = () => {
      st.tab = b.dataset.atab; document.querySelectorAll('[data-atab]').forEach((x) => x.classList.toggle('on', x === b));
      $id('arcS').hidden = st.tab === 'log'; paint();
    });
    paint();
  }
  window.tdBlArchive = trkArchive;

  function ago(ts) {
    if (!ts) return '';
    const h = (Date.now() - new Date(ts.replace(' ', 'T')).getTime()) / 3600000;
    return h < 1 ? '刚刚' : h < 48 ? Math.round(h) + ' 小时前' : Math.round(h / 24) + ' 天前';
  }
  const portOpts = (sel) => '<option value="">（没认出，请选）</option>' + Object.entries(PORTS()).map(([k, v]) =>
    '<option value="' + k + '"' + (k === sel ? ' selected' : '') + '>' + esc(v) + '</option>').join('');
  function PORTS() {
    const o = {}; (E.data.origins || []).forEach((p) => o[p.code] = p.name + ' · 中国');
    (E.data.ports || []).forEach((p) => o[p.code] = p.name + ' ' + p.en + ' · ' + p.country); return o;
  }
  const custOpts = (sel) => '<option value="">不关联客户</option>' + (E.data.customers || []).slice().sort((a, b) => b.contracts - a.contracts || a.name.localeCompare(b.name))
    .map((c) => '<option value="' + c.id + '"' + (c.id === sel ? ' selected' : '') + '>' + esc(c.name) + '</option>').join('');

  const readB64 = (f) => new Promise((res, rej) => { const rd = new FileReader(); rd.onload = () => res(String(rd.result).split(',')[1]); rd.onerror = rej; rd.readAsDataURL(f); });

  function trkUpload() {
    $('drawerTitle').textContent = '上传提单，开始跟踪';
    $('drawerBody').innerHTML =
      '<p class="hint">PDF、扫描件或照片都行，可以一次选多份。会认出提单号、船名航次、起运港、目的港、开船日期和柜号，柜号按校验位核对；拿不准的地方在下一步标黄给你核对。' +
        '传过的同一份文件会被拦下；同一提单号的草本和正本并到同一票。</p>' +
      '<label class="field"><span>客户（选了会把提单存进这个客户文件夹的「提单」抽屉）</span><select class="input" id="tuCust">' + custOpts(E.sel && E.sel.kind === 'customer' ? E.sel.c.id : 0) + '</select></label>' +
      '<label class="field"><span>提单文件</span><input class="input" type="file" id="tuFile" multiple accept=".pdf,.jpg,.jpeg,.png,.tif,.tiff,.bmp,.webp"></label>' +
      '<div id="tuMsg" class="tu-msg" aria-live="polite"></div><p><button class="btn btn-sm" id="tuManual" type="button">没有文件，手动填写</button></p>';
    $id('tuManual').onclick = () => trkEdit({ id: 0, customer_id: +$id('tuCust').value || 0 });
    $('sheetOk').textContent = '上传并识别';
    $('sheetOk').onclick = async () => {
      const files = Array.from($id('tuFile').files || []); if (!files.length) return toast('先选提单文件', true);
      const big = files.find((f) => f.size > 30 * 1024 * 1024); if (big) return toast(big.name + ' 超过 30 MB', true);
      $('sheetOk').disabled = true;
      const msg = $id('tuMsg'), res = [];
      try {
        for (const [i, f] of files.entries()) {
          msg.innerHTML = '<p class="hint">正在识别 ' + (files.length > 1 ? (i + 1) + ' / ' + files.length + '：' : '') + esc(f.name) + '…扫描件要 OCR，可能要半分钟</p>';
          let r; try { r = await api('/api/track/upload', { file_name: f.name, data_base64: await readB64(f), customer_id: +$id('tuCust').value || 0 }); }
          catch (e) { r = { ok: false, message: e.message || String(e) }; }
          res.push({ f, r });
        }
        await reloadData();
        const good = res.filter((x) => x.r.ok), dup = res.filter((x) => x.r.duplicate === 'file'), bad = res.filter((x) => !x.r.ok && x.r.duplicate !== 'file');
        if (files.length === 1 && good.length === 1) {
          const r = good[0].r, s = E.data.ships.find((x) => x.id === r.id);
          toast(r.message || '已开始跟踪');
          closeDrawer();
          if (s) showShip(s.id);
          return trkEdit(s || { id: r.id, ...r.fields }, null, r);
        }
        msg.innerHTML = res.map((x) => {
          const r = x.r;
          return '<div class="tu-r ' + (r.ok ? (r.duplicate ? 'ver' : 'ok') : r.duplicate ? 'dup' : 'bad') + '"><b>' + esc(x.f.name) + '</b><span>' + esc(r.message || '') + '</span>' +
            (r.duplicate === 'file' ? '<span class="tu-acts"><button class="link" data-tshow="' + r.track_id + '">看已有的那票</button><button class="link" data-tforce="' + res.indexOf(x) + '">仍要再传一次</button></span>' :
              r.ok ? '<span class="tu-acts"><button class="link" data-tshow="' + r.id + '">地图上看</button><button class="link" data-tchk="' + res.indexOf(x) + '">' + (r.checks && r.checks.length ? '核对 ' + r.checks.length + ' 处' : '核对') + '</button></span>' : '') + '</div>';
        }).join('') + '<p class="hint">成功 ' + good.length + (dup.length ? ' · 重复拦下 ' + dup.length : '') + (bad.length ? ' · 没认出 ' + bad.length : '') + '。航线已经画在地图上。</p>';
        msg.querySelectorAll('[data-tshow]').forEach((b) => b.onclick = () => { closeDrawer(); showShip(+b.dataset.tshow); });
        msg.querySelectorAll('[data-tchk]').forEach((b) => b.onclick = () => { const r = res[+b.dataset.tchk].r; trkEdit(E.data.ships.find((x) => x.id === r.id) || { id: r.id, ...r.fields }, null, r); });
        msg.querySelectorAll('[data-tforce]').forEach((b) => b.onclick = async () => {
          const x = res[+b.dataset.tforce]; b.disabled = true;
          const r = await api('/api/track/upload', { file_name: x.f.name, data_base64: await readB64(x.f), customer_id: +$id('tuCust').value || 0, force: 1 });
          toast(r.message, !r.ok); await reloadData(); if (r.ok) b.parentNode.innerHTML = '<span>已再传一次，并到原来那票</span>';
        });
        if (good.length) { const last = E.data.ships.find((x) => x.id === good[good.length - 1].r.id); if (last && E.viewer) focusShip(last, true); }
      } finally { $('sheetOk').disabled = false; }
    };
    openSheet();
  }

  const FIELD_ID = { bl_no: 'teBl', vessel: 'teVes', voyage: 'teVoy', pol: 'tePol', pod: 'tePod', onboard_date: 'teDate', containers: 'teCtn', carrier: 'teCar' };
  function trkEdit(s, note, rec) {
    s = s || { id: 0 };
    rec = rec || {};
    $('drawerTitle').textContent = s.id ? '核对提单信息' : '手动登记一票货';
    const v = (k) => esc(s[k] == null ? '' : String(s[k]));
    const checks = rec.checks || [], diffs = rec.diffs || [], alts = rec.alts || {};
    if (!note && rec.ok) note = rec.missing && rec.missing.length ? '还缺：' + rec.missing.join('、') + '。补上后预计到港才准。' :
      checks.length ? '标黄的 ' + checks.length + ' 处请对照原件核对，其他认出来的都已校验过。' : '都认出来了，柜号已按校验位核对。没问题直接保存。';
    const altBtn = (k, val) => '<button type="button" class="link" data-alt="' + k + '" data-val="' + esc(val) + '">改用「' + esc(k === 'pol' || k === 'pod' ? (PORTS()[val] || val) : val) + '」</button>';
    const chkHtml = checks.length ? '<ul class="trk-chk">' + checks.map((c) => '<li data-for="' + esc(c.field) + '">' + esc(c.text) + (c.alt ? ' ' + altBtn(c.field, c.alt) : alts[c.field] && !c.alt ? ' ' + altBtn(c.field, alts[c.field]) : '') + '</li>').join('') + '</ul>' : '';
    const diffHtml = diffs.length ? '<div class="trk-diff"><b>这份' + esc(rec.kind_label || '文件') + '和已存的不一样：</b>' + diffs.map((x) => '<div>' + esc(x.label) + '：' + esc(x.old_show) + ' → <b>' + esc(x.new_show) + '</b> ' + altBtn(x.field, x.new) + '</div>').join('') +
      '<button type="button" class="btn btn-sm" id="teAllNew">全部用新文件的</button></div>' : '';
    $('drawerBody').innerHTML = (note ? '<p class="hint trk-note">' + esc(note) + '</p>' : '') + diffHtml + chkHtml +
      (s.id ? '' : '<label class="field"><span>客户</span><select class="input" id="teCust">' + custOpts(s.customer_id) + '</select></label>') +
      '<div class="form-row"><label class="field"><span>提单号</span><input class="input" id="teBl" value="' + v('bl_no') + '"></label>' +
      '<label class="field"><span>船公司</span><input class="input" id="teCar" value="' + v('carrier') + '"></label></div>' +
      '<div class="form-row"><label class="field"><span>船名</span><input class="input" id="teVes" value="' + v('vessel') + '" placeholder="如 APL SOUTHAMPTON"></label>' +
      '<label class="field"><span>航次</span><input class="input" id="teVoy" value="' + v('voyage') + '"></label></div>' +
      '<div class="form-row"><label class="field"><span>起运港</span><select class="input" id="tePol">' + portOpts(s.pol) + '</select></label>' +
      '<label class="field"><span>目的港</span><select class="input" id="tePod">' + portOpts(s.pod) + '</select></label></div>' +
      '<div class="form-row"><label class="field"><span>开船日期</span><input class="input" type="date" id="teDate" value="' + v('bl_date' in s ? 'bl_date' : 'onboard_date') + '"></label>' +
      '<label class="field"><span>MMSI（可不填，有 AIS 密钥会自动认）</span><input class="input" id="teMmsi" value="' + v('mmsi') + '" maxlength="9" inputmode="numeric"></label></div>' +
      '<label class="field"><span>柜号</span><input class="input" id="teCtn" value="' + esc(String(s.containers || '').split(',').join(' ')) + '"></label>';
    const warned = new Set(checks.map((c) => c.field));
    if (s.missing) s.missing.forEach((m) => { const k = { '船名': 'vessel', '起运港': 'pol', '目的港': 'pod', '开船日期': 'onboard_date' }[m]; if (k) warned.add(k); });
    warned.forEach((k) => { const el = FIELD_ID[k] && $id(FIELD_ID[k]); if (el) el.closest('.field').classList.add('warn'); });
    const setVal = (k, val) => {
      const el = FIELD_ID[k] && $id(FIELD_ID[k]); if (!el) return;
      el.value = k === 'containers' ? String(val).split(',').join(' ') : val;
      el.closest('.field').classList.remove('warn'); el.closest('.field').classList.add('fixed');
    };
    $('drawerBody').querySelectorAll('[data-alt]').forEach((b) => b.onclick = () => { setVal(b.dataset.alt, b.dataset.val); b.disabled = true; });
    if ($id('teAllNew')) $id('teAllNew').onclick = () => diffs.forEach((x) => setVal(x.field, x.new));
    $('sheetOk').textContent = '保存';
    $('sheetOk').onclick = async () => {
      const body = { bl_no: $id('teBl').value, carrier: $id('teCar').value, vessel: $id('teVes').value, voyage: $id('teVoy').value,
        pol: $id('tePol').value, pod: $id('tePod').value, onboard_date: $id('teDate').value, mmsi: $id('teMmsi').value,
        containers: $id('teCtn').value.trim().split(/[\s,;，]+/).filter(Boolean).join(',') };
      const r = s.id ? await api('/api/track/save', { id: s.id, ...body }) : await api('/api/track/manual', { ...body, customer_id: +$id('teCust').value || 0 });
      toast(r.message || '已保存', !r.ok);
      if (r.ok) { closeDrawer(); if (document.getElementById('earthSide')) { await reloadData(); const n = E.data.ships.find((x) => x.id === (s.id || r.id)); if (n) focusShip(n, true); } else renderEarth(); }
    };
    openSheet();
  }

  function trkFix(s) {
    $('drawerTitle').textContent = '补一个船位';
    $('drawerBody').innerHTML = '<p class="hint">从船公司官网、货代或船舶查询网站看到的位置。之后会从这个位置沿航线往前推。</p>' +
      '<div class="form-row"><label class="field"><span>纬度（北正南负）</span><input class="input" id="tfLat" inputmode="decimal" placeholder="12.6"></label>' +
      '<label class="field"><span>经度（东正西负）</span><input class="input" id="tfLng" inputmode="decimal" placeholder="43.3"></label></div>' +
      '<div class="form-row"><label class="field"><span>时间</span><input class="input" type="datetime-local" id="tfTs"></label>' +
      '<label class="field"><span>航速（节，可不填）</span><input class="input" id="tfSog" inputmode="decimal"></label></div>';
    const now = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16); $id('tfTs').value = now;
    $('sheetOk').textContent = '记下';
    $('sheetOk').onclick = async () => {
      const r = await api('/api/track/fix', { id: s.id, lat: $id('tfLat').value, lng: $id('tfLng').value, sog: $id('tfSog').value, ts: $id('tfTs').value.replace('T', ' ') + ':00' });
      toast(r.message, !r.ok); if (r.ok) { closeDrawer(); renderEarth(); }
    };
    openSheet();
  }

  async function trkSettings() {
    const st = await api('/api/track/settings');
    $('drawerTitle').textContent = '在途货跟踪设置';
    $('drawerBody').innerHTML =
      '<h4 class="trk-sub">实时船位（可选）</h4>' +
      '<p class="hint">到 aisstream.io 注册账号，在 Account 页面生成一个密钥（免费；新密钥只显示一次，生成后马上复制），粘贴到这里。没有密钥时船位按开船日期估算。' +
      'aisstream 用岸基接收站，船在近海、海峡、港口附近收得到，大洋中间常常收不到，那段时间沿航线推算。</p>' +
      '<label class="field"><span>aisstream 密钥' + (st.ais_key_set ? '（已填 ' + esc(st.ais_key_hint) + '，留空不改）' : '') + '</span><input class="input" id="tsKey" type="password" autocomplete="off" placeholder="' + (st.ais_key_set ? '已保存' : '粘贴密钥') + '"></label>' +
      (st.ais_key_set ? '<label class="check"><input type="checkbox" id="tsClear"> 删除已保存的密钥</label>' : '') +
      '<label class="field"><span>多久拉一次船位（小时）</span><input class="input" type="number" min="1" max="24" id="tsInt" value="' + st.interval_hours + '"></label>' +
      '<h4 class="trk-sub">定期汇报</h4>' +
      '<div class="form-row"><label class="field"><span>每天几点出在途货日报</span><input class="input" type="time" id="tsTime" value="' + esc(st.report_time) + '"></label>' +
      '<label class="field"><span>到港前几天提醒</span><input class="input" type="number" min="1" max="10" id="tsSoon" value="' + st.soon_days + '"></label></div>' +
      '<label class="check"><input type="checkbox" id="tsPush"' + (st.report_push ? ' checked' : '') + '> 日报推送到「系统设置 → 每日整理」里填的 Webhook（企业微信 / 钉钉）</label>' +
      '<p class="hint">开船、过新加坡/苏伊士等关键航道、到港前几天、到港、预计到港推迟，都会记在船的动态里；要你动手的事（通知客户清关、寄正本、催尾款）自动建待办，右上角铃铛能看到。</p>' +
      (st.state && st.state.last ? '<p class="hint">上次检查：' + esc(st.state.last) + (st.state.note ? ' · ' + esc(st.state.note) : '') + '</p>' : '');
    $('sheetOk').textContent = '保存';
    $('sheetOk').onclick = async () => {
      const r = await api('/api/track/settings', { ais_key: $id('tsKey').value, clear_key: $id('tsClear') && $id('tsClear').checked ? 1 : 0,
        interval_hours: $id('tsInt').value, report_time: $id('tsTime').value, soon_days: $id('tsSoon').value, report_push: $id('tsPush').checked });
      toast(r.message, !r.ok); if (r.ok) { closeDrawer(); renderEarth(); }
    };
    openSheet();
  }

  async function trkReport(day) {
    const d = await api('/api/track/report' + (day ? '?day=' + encodeURIComponent(day) : ''));
    const rep = d.report;
    openDrawer('在途货日报', (d.days.length > 1 ? '<label class="field"><span>日期</span><select class="input" id="trDay">' + d.days.map((x) => '<option' + (rep && x === rep.day ? ' selected' : '') + '>' + x + '</option>').join('') + '</select></label>' : '') +
      (rep ? '<p class="hint">' + esc(rep.created_at || '') + (rep.pushed ? ' · 已推送' : rep.note ? ' · ' + esc(rep.note) : '') + '</p><div class="trk-rep">' + mdLite(rep.content) + '</div>'
        : '<p class="hint">还没有日报。每天到点自动生成，也可以点下面现在生成。</p>') +
      '<div class="earth-acts"><button class="btn btn-sm btn-primary" id="trNow">现在生成并推送</button><button class="btn btn-sm" id="trCopy">复制</button></div>');
    if ($id('trDay')) $id('trDay').onchange = (e) => trkReport(e.target.value);
    $id('trNow').onclick = async () => { const r = await api('/api/track/report_now', { push: true }); toast(r.pushed ? '已生成并推送' : '已生成' + (r.note ? '（' + r.note + '）' : '')); trkReport(); };
    $id('trCopy').onclick = () => { const t = rep ? rep.content : ''; navigator.clipboard && navigator.clipboard.writeText(t).then(() => toast('已复制')); };
  }

  // 日报是 Markdown（推到企业微信/钉钉用），页面上排成标题和列表
  function mdLite(t) {
    let out = '', inList = false;
    String(t || '').split('\n').forEach((l) => {
      const li = /^- /.test(l);
      if (inList && !li) { out += '</ul>'; inList = false; }
      if (/^# /.test(l)) out += '<h4>' + esc(l.slice(2)) + '</h4>';
      else if (/^## /.test(l)) out += '<h5>' + esc(l.slice(3)) + '</h5>';
      else if (li) { if (!inList) { out += '<ul>'; inList = true; } out += '<li>' + esc(l.slice(2)) + '</li>'; }
      else if (l.trim()) out += '<p>' + esc(l) + '</p>';
    });
    return out + (inList ? '</ul>' : '');
  }

  async function reloadData() {
    try {
      E.data = await api('/api/earth');
      if (document.getElementById('earthSide')) renderSide();
      if (E.viewer && !E.viewer.isDestroyed()) draw();
    } catch (e) { /* 下次刷新再说 */ }
  }
  window.tdTrackUpload = () => { if (typeof S === 'undefined' || S.view !== 'dashboard') go('dashboard'); setTimeout(trkUpload, 400); };

  window.tdOpenContract = (id) => { go('payments'); setTimeout(() => { if (window.selectPayProject) selectPayProject(id); }, 700); };

  window.addEventListener('resize', () => { if (E.viewer && !E.viewer.isDestroyed()) E.viewer.scene.requestRender(); });
})();
