/* 外贸工作台 Pro · 统一商业级模态确认 / 输入 / 提示弹窗（替代浏览器原生 confirm / prompt / alert） */
(function () {
  'use strict';

  const DANGER_RE = /删除|清空|彻底|清除|停用|关闭账号|退回|移入回收站|驳回|撤销/;
  let queue = Promise.resolve();

  function escHtml(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, (c) => (
      { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
    ));
  }

  function showModal(cfg) {
    const run = () => new Promise((resolve) => {
      const prevFocus = document.activeElement;
      const mask = document.createElement('div');
      mask.className = 'v7-modal-mask';

      const card = document.createElement('div');
      card.className = 'v7-modal-card';
      card.setAttribute('role', 'dialog');
      card.setAttribute('aria-modal', 'true');

      const title = cfg.title || (cfg.mode === 'prompt' ? '请输入信息' : cfg.mode === 'alert' ? '系统提示' : '请确认操作');
      const okText = cfg.okText || (cfg.mode === 'alert' ? '我知道了' : cfg.danger ? '确认执行' : '确定');
      const cancelText = cfg.cancelText || '取消';
      const lines = escHtml(cfg.message || '').replace(/\n/g, '<br>');

      let bodyHtml = '<div class="v7-modal-msg">' + lines + '</div>';
      if (cfg.mode === 'prompt') {
        bodyHtml +=
          '<input class="input v7-modal-inp" id="v7ModalInp" ' +
          'type="' + escHtml(cfg.inputType || 'text') + '" ' +
          'value="' + escHtml(cfg.defaultValue || '') + '" ' +
          'placeholder="' + escHtml(cfg.placeholder || '') + '" autocomplete="off">';
      }

      const footHtml = cfg.mode === 'alert'
        ? (cfg.copyText ? '<button type="button" class="btn btn-sm" id="v7ModalCopy">复制内容</button>' : '') +
          '<button type="button" class="btn btn-primary" id="v7ModalOk">' + escHtml(okText) + '</button>'
        : '<button type="button" class="btn" id="v7ModalCancel">' + escHtml(cancelText) + '</button>' +
          '<button type="button" class="btn ' + (cfg.danger ? 'btn-danger' : 'btn-primary') + '" id="v7ModalOk">' + escHtml(okText) + '</button>';

      card.innerHTML =
        '<div class="v7-modal-head">' +
          '<h3>' + escHtml(title) + '</h3>' +
          '<button type="button" class="icon-btn v7-modal-x" id="v7ModalX" aria-label="关闭弹窗">✕</button>' +
        '</div>' +
        '<div class="v7-modal-body">' + bodyHtml + '</div>' +
        '<div class="v7-modal-foot">' + footHtml + '</div>';

      mask.appendChild(card);
      document.body.appendChild(mask);
      requestAnimationFrame(() => mask.classList.add('show'));

      const inp = card.querySelector('#v7ModalInp');
      const okBtn = card.querySelector('#v7ModalOk');
      const cancelBtn = card.querySelector('#v7ModalCancel');
      const xBtn = card.querySelector('#v7ModalX');
      const copyBtn = card.querySelector('#v7ModalCopy');

      let closed = false;
      function finish(val) {
        if (closed) return;
        closed = true;
        document.removeEventListener('keydown', onKey, true);
        mask.classList.remove('show');
        setTimeout(() => {
          mask.remove();
          if (prevFocus && typeof prevFocus.focus === 'function' && document.contains(prevFocus)) {
            try { prevFocus.focus(); } catch (e) {}
          }
        }, 160);
        resolve(val);
      }

      function onKey(e) {
        if (e.key === 'Escape') {
          e.preventDefault();
          e.stopPropagation();
          finish(cfg.mode === 'prompt' ? null : cfg.mode === 'confirm' ? false : undefined);
        } else if (e.key === 'Enter' && !e.shiftKey) {
          if (document.activeElement === cancelBtn || document.activeElement === xBtn) return;
          e.preventDefault();
          e.stopPropagation();
          okBtn.click();
        }
      }
      document.addEventListener('keydown', onKey, true);

      okBtn.onclick = () => {
        if (cfg.mode === 'prompt') finish(inp ? inp.value : '');
        else if (cfg.mode === 'confirm') finish(true);
        else finish(undefined);
      };
      if (cancelBtn) cancelBtn.onclick = () => finish(cfg.mode === 'prompt' ? null : false);
      if (xBtn) xBtn.onclick = () => finish(cfg.mode === 'prompt' ? null : cfg.mode === 'confirm' ? false : undefined);
      if (copyBtn && cfg.copyText) {
        copyBtn.onclick = () => {
          if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(cfg.copyText).then(() => {
              if (typeof toast === 'function') toast('已复制到剪贴板');
            }).catch(() => {});
          }
        };
      }
      mask.addEventListener('click', (e) => {
        if (e.target === mask) finish(cfg.mode === 'prompt' ? null : cfg.mode === 'confirm' ? false : undefined);
      });

      setTimeout(() => {
        if (inp) { inp.focus(); inp.select(); }
        else if (okBtn) okBtn.focus();
      }, 20);
    });

    const p = queue.then(run, run);
    queue = p.then(() => {}, () => {});
    return p;
  }

  window.tdConfirm = function (msgOrOpts, extra) {
    const opts = typeof msgOrOpts === 'string'
      ? Object.assign({ message: msgOrOpts }, extra || {})
      : Object.assign({}, msgOrOpts || {});
    const isDanger = opts.danger != null ? !!opts.danger : DANGER_RE.test(opts.message || '');
    return showModal({
      mode: 'confirm',
      title: opts.title || (isDanger ? '请确认操作' : '确认'),
      message: opts.message || '',
      okText: opts.okText || (isDanger ? '确认继续' : '确定'),
      cancelText: opts.cancelText || '取消',
      danger: isDanger,
    });
  };

  window.tdPrompt = function (msgOrOpts, defVal, extra) {
    const opts = typeof msgOrOpts === 'string'
      ? Object.assign({ message: msgOrOpts, defaultValue: defVal != null ? defVal : '' }, extra || {})
      : Object.assign({}, msgOrOpts || {});
    const isPw = /密码|口令/.test(opts.message || '');
    return showModal({
      mode: 'prompt',
      title: opts.title || '填写内容',
      message: opts.message || '',
      defaultValue: opts.defaultValue != null ? String(opts.defaultValue) : '',
      placeholder: opts.placeholder || '',
      inputType: opts.inputType || (isPw ? 'password' : 'text'),
      okText: opts.okText || '确定',
      cancelText: opts.cancelText || '取消',
    });
  };

  window.tdAlert = function (msgOrOpts, extra) {
    const opts = typeof msgOrOpts === 'string'
      ? Object.assign({ message: msgOrOpts }, extra || {})
      : Object.assign({}, msgOrOpts || {});
    return showModal({
      mode: 'alert',
      title: opts.title || '重要提示',
      message: opts.message || '',
      okText: opts.okText || '我知道了',
      copyText: opts.copyText || '',
    });
  };
})();
