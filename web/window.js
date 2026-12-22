/* v5.2.3：窗口控制——界面缩放、全屏。
   窗口本身的最小化、最大化、拖动边缘调整大小由系统窗口提供；关闭到托盘由桌面控制台负责。 */
(function () {
  'use strict';
  const LEVELS = [0.8, 0.9, 1, 1.1, 1.25, 1.4, 1.6];
  const store = { get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }, set(k, v) { try { localStorage.setItem(k, v); } catch (e) {} } };
  let z = parseFloat(store.get('td_zoom')) || 1;
  if (!LEVELS.includes(z)) z = 1;

  const box = document.createElement('div');
  box.className = 'win-ctl'; box.setAttribute('role', 'group'); box.setAttribute('aria-label', '界面缩放与全屏');
  box.innerHTML = '<button type="button" class="btn btn-icon" id="zoomOut" title="缩小界面（Ctrl + -）" aria-label="缩小界面">−</button>' +
    '<button type="button" class="btn win-pct" id="zoomReset" title="恢复 100%（Ctrl + 0）" aria-label="恢复原始大小"></button>' +
    '<button type="button" class="btn btn-icon" id="zoomIn" title="放大界面（Ctrl + +）" aria-label="放大界面">+</button>' +
    '<button type="button" class="btn btn-icon" id="fullBtn" title="全屏（F11）" aria-label="全屏">⛶</button>';
  const anchor = document.getElementById('topTheme');
  if (anchor) anchor.before(box); else document.querySelector('.top-actions')?.prepend(box);

  function apply(v, say) {
    z = v; document.documentElement.style.zoom = v === 1 ? '' : String(v); store.set('td_zoom', String(v));
    const b = document.getElementById('zoomReset'); if (b) b.textContent = Math.round(v * 100) + '%';
    document.getElementById('zoomOut').disabled = v <= LEVELS[0];
    document.getElementById('zoomIn').disabled = v >= LEVELS[LEVELS.length - 1];
    if (say && typeof toast === 'function') toast('界面大小 ' + Math.round(v * 100) + '%');
  }
  const step = (d) => { const i = LEVELS.indexOf(z) + d; if (i >= 0 && i < LEVELS.length) apply(LEVELS[i], true); };
  document.getElementById('zoomOut').onclick = () => step(-1);
  document.getElementById('zoomIn').onclick = () => step(1);
  document.getElementById('zoomReset').onclick = () => apply(1, true);

  /* 用我们自己的缩放代替浏览器自带的 Ctrl +/-，这样记得住、按钮上也显示得对 */
  document.addEventListener('keydown', (e) => {
    if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
    if (e.key === '=' || e.key === '+') { e.preventDefault(); step(1); }
    else if (e.key === '-' || e.key === '_') { e.preventDefault(); step(-1); }
    else if (e.key === '0') { e.preventDefault(); apply(1, true); }
  });

  const fb = document.getElementById('fullBtn');
  const canFull = !!(document.documentElement.requestFullscreen && document.fullscreenEnabled !== false);
  if (!canFull) fb.hidden = true;
  fb.onclick = () => {
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    else document.documentElement.requestFullscreen().catch(() => { if (typeof toast === 'function') toast('这个窗口不允许全屏，可以按 F11', true); });
  };
  document.addEventListener('fullscreenchange', () => {
    const on = !!document.fullscreenElement;
    fb.title = on ? '退出全屏（Esc）' : '全屏（F11）'; fb.setAttribute('aria-label', on ? '退出全屏' : '全屏');
    fb.setAttribute('aria-pressed', on ? 'true' : 'false');
  });
  apply(z, false);
})();

/* v5.8 外观 → 界面动效 */
(function () {
  const sel = document.getElementById('sMotion'); if (!sel) return;
  let m = 'on'; try { m = localStorage.getItem('td_motion') || 'on'; } catch (e) {}
  sel.value = m;
  sel.addEventListener('change', () => {
    try { localStorage.setItem('td_motion', sel.value); } catch (e) {}
    const reduce = sel.value === 'off' || (sel.value === 'system' && matchMedia('(prefers-reduced-motion: reduce)').matches);
    if (reduce) document.documentElement.setAttribute('data-motion', 'reduce'); else document.documentElement.removeAttribute('data-motion');
    if (typeof toast === 'function') toast(sel.value === 'off' ? '已关闭界面动效' : sel.value === 'system' ? '界面动效跟随 Windows 设置' : '已打开界面动效');
  });
})();

/* v7.2.2 原生桌面客户端质感增强：关闭非编辑区浏览器右键菜单、开发者源码快捷键与误拖拽图片虚影 */
(function () {
  function isDesktop() {
    return !!(window.__TD_DESKTOP__ || window.pywebview || /TradeDeskPro\//i.test(navigator.userAgent || ''));
  }
  function applyDesktopChrome() {
    if (!isDesktop()) return;
    if (document.documentElement.dataset.tdDesktopWired === '1') return;
    document.documentElement.dataset.tdDesktopWired = '1';
    document.documentElement.classList.add('td-desktop-app');

    document.addEventListener('contextmenu', (e) => {
      if (!document.documentElement.classList.contains('td-desktop-app')) return;
      const t = e.target;
      const editable = t && t.closest && t.closest('input,textarea,[contenteditable="true"]');
      const hasSel = window.getSelection && String(window.getSelection() || '').trim().length > 0;
      if (editable || hasSel) return;
      e.preventDefault();
    });

    document.addEventListener('keydown', (e) => {
      if (!document.documentElement.classList.contains('td-desktop-app')) return;
      const k = (e.key || '').toLowerCase();
      if (e.key === 'F12' || ((e.ctrlKey || e.metaKey) && k === 'u') || ((e.ctrlKey || e.metaKey) && e.shiftKey && k === 'i')) {
        e.preventDefault();
      }
    }, true);

    document.addEventListener('dragstart', (e) => {
      if (e.target && e.target.tagName === 'IMG') e.preventDefault();
    });
  }
  window.tdApplyDesktopChrome = applyDesktopChrome;
  applyDesktopChrome();
  window.addEventListener('pywebviewready', applyDesktopChrome);
})();
