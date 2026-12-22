/* 外贸工作台 v7.0 前端可扩展模块注册框架与动效引擎 */
(function () {
  'use strict';

  const modules = {};
  const _origLoadView = typeof window.loadView === 'function' ? window.loadView : function () {};
  let pendingSubTab = {};

  function registerModule(spec) {
    if (!spec || !spec.id) return;
    modules[spec.id] = spec;
    if (typeof TITLES === 'object' && spec.title) {
      TITLES[spec.id] = [spec.title, spec.crumb || ''];
    }
    if (Array.isArray(spec.subTabs) && spec.subTabs.length) {
      attachNavFlyout(spec.id, spec.subTabs);
    }
    if (typeof S !== 'undefined' && S.view === spec.id && typeof spec.load === 'function') {
      setTimeout(() => {
        if (S.view === spec.id) spec.load(pendingSubTab[spec.id]);
      }, 0);
    }
  }

  window.loadView = function (v) {
    const m = modules[v];
    let ret;
    if (m && typeof m.load === 'function') {
      const sub = pendingSubTab[v];
      delete pendingSubTab[v];
      ret = m.load(sub);
    } else {
      ret = _origLoadView(v);
    }
    const main = document.querySelector('.main');
    if (window.scrollY > 140) window.scrollTo({ top: 0, behavior: 'auto' });
    if (main && main.scrollTop > 140) main.scrollTop = 0;
    requestAnimationFrame(() => {
      const viewEl = document.getElementById('view-' + v);
      if (viewEl) {
        observeReveals(viewEl);
        staggerIn(viewEl, '.stat, .panel');
      }
      syncAllPillGliders();
    });
    return ret;
  };

  function openSubView(viewId, subTab) {
    if (subTab) pendingSubTab[viewId] = subTab;
    if (modules[viewId] && S && S.view === viewId && typeof modules[viewId].setSubTab === 'function' && subTab) {
      modules[viewId].setSubTab(subTab);
      return;
    }
    if (typeof go === 'function') go(viewId);
  }

  /* ---------------- 侧栏悬停二级菜单 ---------------- */
  function attachNavFlyout(viewId, items) {
    const navBtn = document.querySelector('#nav .nav-item[data-view="' + viewId + '"]');
    if (!navBtn || navBtn.dataset.hasFlyout) return;
    navBtn.dataset.hasFlyout = '1';
    navBtn.classList.add('v7-nav-has-sub');

    const wrap = document.createElement('div');
    wrap.className = 'v7-nav-wrap';
    navBtn.parentNode.insertBefore(wrap, navBtn);
    wrap.appendChild(navBtn);

    const fly = document.createElement('div');
    fly.className = 'v7-hover-menu';
    fly.setAttribute('role', 'menu');
    fly.innerHTML = items.map((it) =>
      '<button type="button" class="v7-hm-item" role="menuitem" data-sub="' + esc(it.id) + '">' +
      '<b>' + esc(it.label) + '</b>' + (it.desc ? '<span>' + esc(it.desc) + '</span>' : '') +
      '</button>'
    ).join('');
    wrap.appendChild(fly);

    let timer = null;
    const open = () => { clearTimeout(timer); wrap.classList.add('open'); };
    const close = () => { clearTimeout(timer); timer = setTimeout(() => wrap.classList.remove('open'), 130); };
    wrap.addEventListener('mouseenter', open);
    wrap.addEventListener('mouseleave', close);
    wrap.addEventListener('focusin', open);
    wrap.addEventListener('focusout', (e) => {
      if (!wrap.contains(e.relatedTarget)) close();
    });
    fly.addEventListener('click', (e) => {
      const b = e.target.closest('[data-sub]');
      if (!b) return;
      wrap.classList.remove('open');
      openSubView(viewId, b.dataset.sub);
    });
  }

  /* ---------------- 顶栏快捷作业悬停菜单 ---------------- */
  function initQuickMenu() {
    const host = document.getElementById('topQuickMenu');
    if (!host) return;
    let timer = null;
    const open = () => { clearTimeout(timer); host.classList.add('open'); };
    const close = () => { clearTimeout(timer); timer = setTimeout(() => host.classList.remove('open'), 140); };
    host.addEventListener('mouseenter', open);
    host.addEventListener('mouseleave', close);
    host.addEventListener('focusin', open);
    host.addEventListener('focusout', (e) => { if (!host.contains(e.relatedTarget)) close(); });
    host.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-qm-view]');
      if (btn) {
        host.classList.remove('open');
        openSubView(btn.dataset.qmView, btn.dataset.qmSub || '');
        return;
      }
      if (e.target.closest('#btnQuickTrigger')) {
        host.classList.toggle('open');
      }
    });
  }

  /* ---------------- 吸顶导航滚动层次、进度细线 & 温和视差 ---------------- */
  function initScrollEffects() {
    const main = document.querySelector('.main');
    const topbar = document.querySelector('.topbar');
    let progBar = document.getElementById('v7ScrollProgress');
    if (topbar && !progBar) {
      progBar = document.createElement('div');
      progBar.id = 'v7ScrollProgress';
      progBar.className = 'v7-scroll-prog';
      progBar.setAttribute('aria-hidden', 'true');
      progBar.innerHTML = '<i></i>';
      topbar.appendChild(progBar);
    }
    const progFill = progBar ? progBar.firstElementChild : null;

    const tabbar = document.getElementById('tabbar');
    let lastTh = -1;
    let lastBh = -1;
    const syncTopHeight = () => {
      if (topbar) {
        const th = topbar.offsetHeight;
        const bh = tabbar ? tabbar.offsetHeight : 0;
        if (th === lastTh && bh === lastBh) return;
        lastTh = th;
        lastBh = bh;
        document.documentElement.style.setProperty('--v7-topbar-h', th + 'px');
        document.documentElement.style.setProperty('--v7-dock-top', (th + bh + 6) + 'px');
      }
    };
    syncTopHeight();
    if (typeof ResizeObserver !== 'undefined') {
      let roRaf = 0;
      const ro = new ResizeObserver(() => {
        if (!roRaf) {
          roRaf = requestAnimationFrame(() => {
            roRaf = 0;
            syncTopHeight();
          });
        }
      });
      if (topbar) ro.observe(topbar);
      if (tabbar) ro.observe(tabbar);
    }
    const getY = () => Math.max(window.scrollY || 0, main ? main.scrollTop || 0 : 0);
    let raf = 0;

    const update = () => {
      raf = 0;
      const y = getY();
      if (topbar) topbar.classList.toggle('v7-stuck', y > 10);
      const maxScroll = Math.max(
        (document.documentElement.scrollHeight - window.innerHeight),
        main ? (main.scrollHeight - main.clientHeight) : 0,
        1
      );
      const reduce = document.documentElement.getAttribute('data-motion') === 'reduce';
      if (progBar && progFill) {
        const showProg = !reduce && y > 16 && maxScroll > 60;
        progBar.classList.toggle('show', showProg);
        if (showProg) {
          const pct = Math.max(0, Math.min(1, y / maxScroll));
          progFill.style.transform = 'scaleX(' + pct.toFixed(4) + ')';
        }
      }
      if (!reduce) {
        document.querySelectorAll('[data-v7-parallax]').forEach((el) => {
          const rect = el.getBoundingClientRect();
          if (rect.bottom < -120 || rect.top > window.innerHeight + 120) return;
          const speed = parseFloat(el.dataset.v7Parallax || '0.08');
          const offset = Math.max(-12, Math.min(12, (rect.top - 140) * speed));
          el.style.transform = `translate3d(0, ${offset.toFixed(1)}px, 0)`;
        });
      }
    };
    const onScroll = () => { if (!raf) raf = requestAnimationFrame(update); };
    window.addEventListener('scroll', onScroll, { passive: true });
    if (main) main.addEventListener('scroll', onScroll, { passive: true });
  }

  /* ---------------- 滑动胶囊定位 ---------------- */
  function syncPillGlider(bar) {
    if (!bar) return;
    const glider = bar.querySelector('.v7-pill-glider');
    const active = bar.querySelector('.v7-pill-btn.on') || bar.querySelector('.v7-pill-btn');
    if (!glider || !active) return;
    if (!active.offsetWidth) return;
    glider.style.width = active.offsetWidth + 'px';
    glider.style.transform = 'translateX(' + active.offsetLeft + 'px)';
  }

  function syncAllPillGliders() {
    document.querySelectorAll('.v7-pill-tabs').forEach((bar) => {
      if (bar.offsetParent !== null) syncPillGlider(bar);
    });
  }

  /* ---------------- 交错入场 & 关键数字缓动 ---------------- */
  function staggerIn(root, selector, stepMs) {
    if (document.documentElement.getAttribute('data-motion') === 'reduce') return;
    const scope = root || document;
    const els = scope.querySelectorAll(selector || '.stat, .panel');
    els.forEach((el, i) => {
      if (el.dataset.v7Staggered === '1') return;
      el.dataset.v7Staggered = '1';
      el.style.setProperty('--v7-d', Math.min(i * (stepMs || 36), 320) + 'ms');
      el.classList.add('v7-stagger-in');
    });
  }

  function animateNumbers(root, selector) {
    if (document.documentElement.getAttribute('data-motion') === 'reduce') return;
    const scope = root || document;
    scope.querySelectorAll(selector || '.stat .v, .qt-kpi b').forEach((el) => {
      const node = el.firstChild;
      if (!node || node.nodeType !== 3) return;
      const raw = node.nodeValue || '';
      const trimmed = raw.trim();
      if (!trimmed || el.dataset.v7NumLast === trimmed) return;
      const m = trimmed.match(/^([¥$€+\-]?)([\d,]+(?:\.\d+)?)(%?)$/);
      if (!m) return;
      const target = parseFloat(m[2].replace(/,/g, ''));
      if (!Number.isFinite(target)) return;
      const dec = (m[2].split('.')[1] || '').length;
      const useComma = m[2].includes(',');
      const startVal = parseFloat(el.dataset.v7NumPrev || '0') || 0;
      el.dataset.v7NumLast = trimmed;
      el.dataset.v7NumPrev = String(target);
      const t0 = performance.now();
      const dur = 340;
      const step = (now) => {
        if (document.documentElement.getAttribute('data-motion') === 'reduce') {
          node.nodeValue = raw;
          return;
        }
        const p = Math.min(1, (now - t0) / dur);
        const eased = 1 - Math.pow(1 - p, 3);
        const cur = startVal + (target - startVal) * eased;
        const formatted = useComma
          ? cur.toLocaleString('en-US', { minimumFractionDigits: dec, maximumFractionDigits: dec })
          : cur.toFixed(dec);
        node.nodeValue = p < 1 ? (m[1] + formatted + m[3]) : raw;
        if (p < 1) requestAnimationFrame(step);
      };
      requestAnimationFrame(step);
    });
  }

  /* ---------------- 滚动渐显 (IntersectionObserver) ---------------- */
  let io = null;
  function observeReveals(root) {
    const scope = root || document;
    const targets = scope.querySelectorAll('.v7-reveal:not(.v7-in)');
    if (!targets.length) return;
    if (document.documentElement.getAttribute('data-motion') === 'reduce' || typeof IntersectionObserver === 'undefined') {
      targets.forEach((el) => el.classList.add('v7-in'));
      return;
    }
    if (!io) {
      io = new IntersectionObserver((entries) => {
        entries.forEach((ent) => {
          if (ent.isIntersecting) {
            ent.target.classList.add('v7-in');
            io.unobserve(ent.target);
          }
        });
      }, { threshold: 0.06, rootMargin: '0px 0px -24px 0px' });
    }
    targets.forEach((el) => io.observe(el));
  }

  /* ---------------- 横向滚动控制 ---------------- */
  function wireHScroll(wrap) {
    if (!wrap || wrap.dataset.hscrollWired) return;
    wrap.dataset.hscrollWired = '1';
    const track = wrap.querySelector('.v7-hscroll-track');
    if (!track) return;
    wrap.addEventListener('click', (e) => {
      const b = e.target.closest('[data-hdir]');
      if (!b) return;
      const dir = b.dataset.hdir === 'prev' ? -1 : 1;
      track.scrollBy({ left: dir * Math.max(280, track.clientWidth * 0.72), behavior: 'smooth' });
    });
  }

  /* ---------------- 全局快捷键 (Alt+1..5 / Alt+D) ---------------- */
  function initShortcuts() {
    let resizeTimer = 0;
    window.addEventListener('resize', () => {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(syncAllPillGliders, 120);
    }, { passive: true });

    document.addEventListener('keydown', (e) => {
      if (!e.altKey || e.ctrlKey || e.metaKey || e.isComposing) return;
      const keyMap = { '1': 'today', '2': 'inquiries', '3': 'quotation', '4': 'profiles', '5': 'packing' };
      const k = String(e.key || '');
      if (keyMap[k] && typeof go === 'function') {
        e.preventDefault();
        go(keyMap[k]);
        return;
      }
      if (k.toLowerCase() === 'd') {
        const themeBtn = document.getElementById('topTheme');
        if (themeBtn) {
          e.preventDefault();
          themeBtn.click();
        }
      }
    });
  }

  document.addEventListener('DOMContentLoaded', () => {
    initQuickMenu();
    initScrollEffects();
    initShortcuts();
    observeReveals(document);
  });

  window.TDFramework = {
    registerModule,
    openSubView,
    listModules: () => Object.values(modules),
    observeReveals,
    wireHScroll,
    syncPillGlider,
    syncAllPillGliders,
    staggerIn,
    animateNumbers,
  };
})();
