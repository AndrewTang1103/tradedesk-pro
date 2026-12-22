/* 商业版登录门户交互：企业白标呈现、首次初始化向导、密码强度检测、离线恢复码重置与视差动效 */
(function () {
  'use strict';
  const ctx = window.__LOGIN_CTX__ || {};
  const $ = (id) => document.getElementById(id);

  // 1. 应用白标品牌展示
  const brand = ctx.brand || {};
  if (brand.app_name && $('lgBrandName')) {
    $('lgBrandName').textContent = brand.app_name;
    document.title = brand.app_name + ' · 企业安全登录';
  }
  if (brand.app_sub && $('lgBrandSub')) $('lgBrandSub').textContent = brand.app_sub;
  if (brand.company_cn && $('lgBrandCompany')) {
    $('lgBrandCompany').textContent = brand.company_cn + ' · 客户公海隔离、行业情报、智能自动报价与 40HQ 装柜协同工作台。';
  }
  if (brand.brand_color) {
    document.documentElement.style.setProperty('--lg-brand', brand.brand_color);
  }
  const lic = ctx.license || {};
  const verTag = ctx.version ? (' · v' + ctx.version) : '';
  if ($('lgEditionPill')) {
    $('lgEditionPill').textContent = (lic.edition_label || '商业版') + verTag + (lic.activated ? ' · 已激活' : ' · 本地私有部署');
  }

  // 2. 浅/深色切换
  const tbtn = $('lgThemeToggle');
  if (tbtn) {
    tbtn.addEventListener('click', () => {
      const dark = document.documentElement.getAttribute('data-theme') === 'dark';
      if (dark) {
        document.documentElement.removeAttribute('data-theme');
        try { localStorage.setItem('td_theme', 'light'); } catch (e) {}
      } else {
        document.documentElement.setAttribute('data-theme', 'dark');
        try { localStorage.setItem('td_theme', 'dark'); } catch (e) {}
      }
    });
  }

  const badge = $('lgEnvBadge');
  if (badge) badge.textContent = ctx.is_local ? '本机控制台' : '团队网络访问';

  // 3. 面板切换逻辑
  function showPane(name) {
    const panes = ['signin', 'bootstrap', 'recshow', 'recover'];
    const map = {
      signin: $('lgPaneSignin'),
      bootstrap: $('lgPaneBootstrap'),
      recshow: $('lgPaneRecoveryShow'),
      recover: $('lgPaneRecover'),
    };
    panes.forEach((p) => { if (map[p]) map[p].hidden = p !== name; });
    document.querySelectorAll('.lg-tab').forEach((b) => b.classList.toggle('active', b.dataset.pane === name));
    if (name === 'bootstrap') {
      $('lgStatusTag').textContent = '首次企业安装向导';
      $('lgTitle').textContent = '设置管理员与品牌名称';
      $('lgSub').textContent = '首次使用请先创建管理员用户名与密码（创建后自动登录进入工作台）。';
    } else if (name === 'recover') {
      $('lgStatusTag').textContent = '离线安全找回';
      $('lgTitle').textContent = '使用离线恢复码重置密码';
      $('lgSub').textContent = '无需连接外网验证，核对 12 位恢复码即可立即重置。';
    } else if (name === 'recshow') {
      $('lgStatusTag').textContent = '初始化完成';
      $('lgTitle').textContent = '妥善保管离线恢复码';
      $('lgSub').textContent = '这是找回管理员密码的唯一离线凭证，请保存后再进入系统。';
    } else {
      $('lgStatusTag').textContent = '身份验证';
      $('lgTitle').textContent = '账号密码登录';
      $('lgSub').textContent = '请输入您的工作台账号和密码，进入系统。';
    }
  }

  if (ctx.is_local && !ctx.accounts_enabled) {
    if ($('lgTabs')) $('lgTabs').hidden = true;
    showPane('bootstrap');
  } else {
    showPane('signin');
  }

  if (ctx.is_local && ctx.can_local_enter && $('lgLocalBox')) {
    $('lgLocalBox').hidden = false;
    if (!ctx.accounts_enabled && $('lgLocalTip')) {
      $('lgLocalTip').textContent = '当前未强制本机密码验证，可点击上方按钮直接进入，或完成「首次企业初始化」。';
    }
  }

  document.querySelectorAll('.lg-tab').forEach((btn) => {
    btn.addEventListener('click', () => showPane(btn.dataset.pane));
  });
  if ($('btnToRecover')) $('btnToRecover').onclick = () => showPane('recover');
  if ($('btnBackSignin')) $('btnBackSignin').onclick = () => showPane('signin');

  // 4. 密码强度实时评估器
  function wireStrength(inputEl, meterEl) {
    if (!inputEl || !meterEl) return;
    const lbl = meterEl.querySelector('span');
    const labels = ['待输入', '偏弱（建议 8 位以上混合字符）', '中等', '强（推荐）', '极强'];
    inputEl.addEventListener('input', () => {
      const v = inputEl.value || '';
      let sc = 0;
      if (v.length >= 8) sc++;
      if (/[a-z]/.test(v) && /[A-Z0-9]/.test(v)) sc++;
      if (/\d/.test(v) && /[A-Za-z]/.test(v)) sc++;
      if (v.length >= 12 || /[^A-Za-z0-9]/.test(v)) sc++;
      if (!v) sc = 0;
      meterEl.setAttribute('data-lv', String(sc));
      if (lbl) lbl.textContent = '密码强度：' + labels[sc];
    });
  }
  wireStrength($('lgBootPw'), $('lgBootStrength'));
  wireStrength($('lgRecPw'), $('lgRecStrength'));

  // 5. 密码显隐与大写提示
  const pass = $('lgPass'), eye = $('lgEye'), caps = $('lgCaps');
  if (eye && pass) {
    eye.addEventListener('click', () => {
      const show = pass.type === 'password';
      pass.type = show ? 'text' : 'password';
      eye.textContent = show ? '隐' : '显';
    });
    const checkCaps = (e) => {
      if (!caps || typeof e.getModifierState !== 'function') return;
      caps.hidden = !e.getModifierState('CapsLock');
    };
    pass.addEventListener('keydown', checkCaps);
    pass.addEventListener('keyup', checkCaps);
  }

  function markCoverSeen() {
    const d = new Date();
    const ymd = d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
    try {
      localStorage.setItem('td_cover_seen', '1');
      localStorage.setItem('td_cover_day', ymd);
    } catch (e) {}
  }

  if ($('loginForm')) {
    $('loginForm').addEventListener('submit', (e) => {
      if (!ctx.accounts_enabled) {
        e.preventDefault();
        showPane('bootstrap');
        if ($('lgBootErr')) $('lgBootErr').textContent = '尚未创建管理员账号，请先完成首次企业初始化。';
        return;
      }
      markCoverSeen();
    });
  }

  // 6. 本机免密进入（仅在关闭强制验证时出现）
  const localBtn = $('lgLocalEnter');
  if (localBtn) {
    localBtn.addEventListener('click', async () => {
      localBtn.disabled = true;
      try {
        const r = await fetch('/api/auth/local-enter', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
        });
        const d = await r.json();
        if (d.ok) { markCoverSeen(); location.href = '/'; }
        else { localBtn.disabled = false; $('lgErr').textContent = d.message || '进入失败'; }
      } catch (e) {
        localBtn.disabled = false;
        $('lgErr').textContent = '请求失败，请检查服务是否运行';
      }
    });
  }

  // 7. 企业首次初始化管理员（含恢复码保存卡）
  function markOnboardingPending() {
    try {
      localStorage.setItem('td_onboarding_pending', '1');
      localStorage.removeItem('td_guide_completed');
    } catch (e) {}
  }

  let savedRecovery = '';
  let postBootUrl = '/?welcome=1';
  const bootForm = $('bootstrapForm');
  if (bootForm) {
    bootForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      const err = $('lgBootErr');
      err.textContent = '';
      const body = Object.fromEntries(new FormData(bootForm).entries());
      if ((body.password || '') !== (body.password2 || '')) {
        err.textContent = '两次输入的管理员密码不一致';
        return;
      }
      body.require_local_login = !!($('lgBootForceLocal') && $('lgBootForceLocal').checked);
      try {
        const r = await fetch('/api/auth/bootstrap', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
        });
        const d = await r.json();
        if (!d.ok) { err.textContent = d.message || '创建失败'; return; }
        markCoverSeen();
        markOnboardingPending();
        if (d.recovery_code) {
          savedRecovery = d.recovery_code;
          $('lgRecCodeText').textContent = d.recovery_code;
          if ($('lgTabs')) $('lgTabs').hidden = true;
          if ($('lgLocalBox')) $('lgLocalBox').hidden = true;
          showPane('recshow');
        } else {
          location.href = postBootUrl;
        }
      } catch (ex) {
        err.textContent = '网络错误，请重试';
      }
    });
  }

  if ($('btnCopyRec')) {
    $('btnCopyRec').onclick = () => {
      if (!savedRecovery) return;
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(savedRecovery).then(() => {
          $('btnCopyRec').textContent = '已复制到剪贴板';
        }).catch(() => {});
      }
    };
  }
  if ($('btnDownRec')) {
    $('btnDownRec').onclick = () => {
      if (!savedRecovery) return;
      const content = '外贸工作台 Pro · 管理员离线恢复码\r\n恢复码：' + savedRecovery + '\r\n请妥善保存，勿泄露给无关人员。\r\n';
      const blob = new Blob([content], { type: 'text/plain;charset=utf-8' });
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = '外贸工作台_管理员恢复码.txt';
      a.click();
    };
  }
  if ($('btnEnterAfterBoot')) {
    $('btnEnterAfterBoot').onclick = () => {
      markOnboardingPending();
      location.href = postBootUrl;
    };
  }

  // 8. 恢复码重置密码
  if ($('recoverForm')) {
    $('recoverForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      $('lgRecErr').textContent = '';
      $('lgRecOk').hidden = true;
      const body = Object.fromEntries(new FormData($('recoverForm')).entries());
      try {
        const r = await fetch('/api/auth/recover', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
        });
        const d = await r.json();
        if (!d.ok) { $('lgRecErr').textContent = d.message || '重置失败'; return; }
        $('lgRecOk').hidden = false;
        $('lgRecOk').textContent = d.message + (d.recovery_code ? '（新恢复码：' + d.recovery_code + '）' : '');
        if ($('lgUser')) $('lgUser').value = body.username || '';
      } catch (ex) {
        $('lgRecErr').textContent = '网络错误，请重试';
      }
    });
  }

  // 9. 温和视差（严格限幅 ±10px，reduce 模式禁用）
  const area = $('lgParallaxArea');
  if (area && document.documentElement.getAttribute('data-motion') !== 'reduce') {
    let raf = 0;
    area.addEventListener('mousemove', (e) => {
      if (raf) return;
      raf = requestAnimationFrame(() => {
        raf = 0;
        const rect = area.getBoundingClientRect();
        const nx = (e.clientX - rect.left) / Math.max(rect.width, 1) - 0.5;
        const ny = (e.clientY - rect.top) / Math.max(rect.height, 1) - 0.5;
        area.querySelectorAll('[data-depth]').forEach((el) => {
          const depth = parseFloat(el.dataset.depth || '0.3');
          const tx = Math.max(-10, Math.min(10, nx * 20 * depth));
          const ty = Math.max(-10, Math.min(10, ny * 20 * depth));
          el.style.transform = `translate3d(${tx.toFixed(1)}px, ${ty.toFixed(1)}px, 0)`;
        });
      });
    });
    area.addEventListener('mouseleave', () => {
      area.querySelectorAll('[data-depth]').forEach((el) => { el.style.transform = 'translate3d(0,0,0)'; });
    });
  }

  // 10. 原生桌面窗口下隐藏非编辑区浏览器右键菜单与查看源代码快捷键
  function applyDesktopLogin() {
    if (!(window.__TD_DESKTOP__ || window.pywebview || /TradeDeskPro\//i.test(navigator.userAgent || ''))) return;
    document.documentElement.classList.add('td-desktop-app');
    if (document.documentElement.dataset.tdDesktopWired === '1') return;
    document.documentElement.dataset.tdDesktopWired = '1';
    document.addEventListener('contextmenu', (e) => {
      const t = e.target;
      if (t && t.closest && t.closest('input,textarea,[contenteditable="true"]')) return;
      e.preventDefault();
    });
    document.addEventListener('keydown', (e) => {
      const k = (e.key || '').toLowerCase();
      if (e.key === 'F12' || ((e.ctrlKey || e.metaKey) && k === 'u') || ((e.ctrlKey || e.metaKey) && e.shiftKey && k === 'i')) {
        e.preventDefault();
      }
    }, true);
    document.addEventListener('dragstart', (e) => {
      if (e.target && e.target.tagName === 'IMG') e.preventDefault();
    });
  }
  window.tdApplyDesktopChrome = applyDesktopLogin;
  applyDesktopLogin();
  window.addEventListener('pywebviewready', applyDesktopLogin);
})();
