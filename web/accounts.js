/* v5.0 第四批：账号与角色。没建账号时一切照旧；建了之后局域网用账号登录，按角色隐藏和限制操作。 */
(function () {
  'use strict';
  TITLES.accounts = ['账号与权限', '谁能登录、能做什么、做过什么'];

  /* 权限不够 / 登录过期时，给出看得懂的提示，而不是 “HTTP 403” */
  const _api = api;
  api = async function (path, body) {
    const opt = body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
    const r = await fetch(path, opt);
    if (r.status === 401) { location.reload(); throw new Error('登录已过期，请重新登录'); }
    if (r.status === 403) { let m = '没有这项操作的权限'; try { m = (await r.json()).message || m; } catch (e) {} throw new Error(m); }
    if (!r.ok) throw new Error('HTTP ' + r.status);
    return r.json();
  };
  void _api;

  let me = null;
  const HIDE = { sales: ['settings', 'logs', 'custom', 'accounts', 'commercial'], manager: ['settings', 'logs', 'accounts', 'commercial'], admin: [] };
  window.tdCan = (level) => !me || !!(me.can && me.can[level]);

  async function loadMe() {
    try { me = await api('/api/accounts/me'); } catch (e) { return; }
    const u = me.user, chip = $('userChip');
    (HIDE[u.role] || []).forEach((v) => { const b = document.querySelector('.nav-item[data-view="' + v + '"]'); if (b) b.hidden = true; });
    document.querySelectorAll('.nav .nav-group').forEach((g) => {          // 一组里的入口都被隐藏时，组名也不显示
      let el = g.nextElementSibling, any = false;
      while (el && !el.classList.contains('nav-group')) { if (el.classList.contains('nav-item') && !el.hidden) any = true; el = el.nextElementSibling; }
      g.hidden = !any;
    });
    window.tdLocal = !!u.local || !me.accounts_enabled && ['127.0.0.1', 'localhost', '[::1]'].includes(location.hostname);
    window.tdMe = me;
    if (!me.can.manager) document.querySelectorAll('#btnExport,#btnExportXlsx,#btnTodoXlsx,[data-need="manager"]').forEach((b) => { b.hidden = true; });
    chip.hidden = false;
    chip.innerHTML = '<b>' + esc(u.name) + '</b><span>' + esc(u.role_label) + '</span>' +
      '<a class="ac-switch" href="/login" title="前往登录页面 / 切换账号">登录页</a>' +
      (me.accounts_enabled ? '<button type="button" id="btnLogout" title="退出登录并回到登录页">退出</button>' : '');
    chip.title = u.local ? '本机控制台管理员' : '已登录：' + u.username;
    const lo = $('btnLogout');
    if (lo) lo.onclick = async () => {
      await fetch('/api/accounts/logout', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      location.href = '/login';
    };
  }
  loadMe();

  const _loadView = loadView;
  loadView = function (v) { return v === 'accounts' ? loadAccounts() : _loadView(v); };

  const pwHint = '至少 8 位，不能全是数字或全是字母';
  async function loadAccounts() {
    let d, log;
    try { d = await api('/api/accounts/users'); log = d.enabled ? await api('/api/accounts/audit') : { items: [] }; } catch (e) { return showError(e); }
    const roleOpts = (cur) => Object.keys(d.roles).map((k) => '<option value="' + k + '"' + (k === cur ? ' selected' : '') + '>' + d.roles[k] + '</option>').join('');
    const roleTable = '<table class="table ac-roles"><thead><tr><th>能做什么</th><th>业务员</th><th>主管</th><th>管理员</th></tr></thead><tbody>' +
      [['询盘、客户、跟进、待办、合同与收款、文档、便签、技能', 1, 1, 1], ['导出客户 / 询盘 / 待办', 0, 1, 1], ['合并客户、删除合同与文档', 0, 1, 1], ['管理客户分类、自定义字段、自己的技能', 0, 1, 1],
        ['系统设置、邮箱、备份与恢复、运行日志', 0, 0, 1], ['模型设置、账号管理、清空回收站', 0, 0, 1]].map((r) => '<tr><td>' + r[0] + '</td>' + r.slice(1).map((x) => '<td>' + (x ? '✓' : '—') + '</td>').join('') + '</tr>').join('') + '</tbody></table>' +
      '<div class="hint">三种角色看到的客户和合同是同一份数据；角色只限制能做哪些操作，不限制能看到哪些客户。</div>';
    if (!d.enabled) {
      $('acBox').innerHTML = '<div class="panel ac-intro"><div class="panel-head"><h2>账号登录：未启用</h2></div>' +
        '<p>现在的方式：这台电脑直接用；局域网里的其他电脑输入访问口令后，所有人权限相同。</p>' +
        '<p>启用账号登录后：每个人用自己的用户名和密码登录，按角色限制操作，并记录谁做了要紧的操作。<b>这台电脑仍然免登录，视为管理员。</b>原来的访问口令会失效。</p>' +
        '<form class="ac-form" id="acFirst"><input class="input" name="username" placeholder="管理员用户名" required maxlength="20" autocomplete="off"><input class="input" name="name" placeholder="姓名（可不填）" maxlength="30">' +
        '<input class="input" name="password" type="password" placeholder="密码：' + pwHint + '" required autocomplete="new-password"><button class="btn btn-primary" type="submit">创建管理员并启用账号登录</button></form>' +
        (d.users.length ? '<div class="hint">之前建过的 ' + d.users.length + ' 个账号都处于停用状态；启用后可以在列表里重新开启。</div>' : '') + '</div>' +
        '<div class="panel"><div class="panel-head"><h2>三种角色</h2></div>' + roleTable + '</div>';
      return;
    }
    const reqLocal = !!(me && me.require_local_login);
    $('acBox').innerHTML = '<div class="panel"><div class="panel-head"><h2>账号 <span class="hint">共 ' + d.users.length + ' 个</span></h2><div class="head-actions"><button class="btn btn-sm" id="acRecGen">重新生成离线恢复码</button><a class="btn btn-sm" href="/login">打开登录页</a><button class="btn btn-sm" id="acOff">关闭账号登录…</button></div></div>' +
      '<div class="ac-policy"><div><b>本机访问也需要账号密码登录</b><div class="hint">默认本机免登录。开启后，即使在本机打开工作台也会先经过登录页验证身份。</div></div><label class="switch"><input type="checkbox" id="acReqLocal"' + (reqLocal ? ' checked' : '') + '><i></i></label></div>' +
      '<form class="ac-form" id="acAdd"><input class="input" name="username" placeholder="用户名" required maxlength="20" autocomplete="off"><input class="input" name="name" placeholder="姓名" maxlength="30">' +
      '<select class="select" name="role">' + roleOpts('sales') + '</select><input class="input" name="password" type="password" placeholder="初始密码：' + pwHint + '" required autocomplete="new-password">' +
      '<button class="btn btn-primary" type="submit">添加账号</button></form>' +
      '<div class="table-wrap"><table class="table"><thead><tr><th>用户名</th><th>姓名</th><th>角色</th><th>状态</th><th>上次登录</th><th></th></tr></thead><tbody>' +
      d.users.map((u) => '<tr><td class="cell-main">' + esc(u.username) + '</td><td>' + esc(u.name) + '</td><td><select class="select ac-role" data-role="' + u.id + '">' + roleOpts(u.role) + '</select></td>' +
        '<td>' + (u.active ? (u.locked ? '<span class="tag warn">已锁定</span>' : '<span class="tag success">正常</span>') : '<span class="tag neutral">已停用</span>') + '</td><td>' + esc(u.last_login || '从未登录') + '</td>' +
        '<td class="ac-act"><button class="btn btn-sm" data-pw="' + u.id + '" data-n="' + esc(u.username) + '">重置密码</button><button class="btn btn-sm" data-act="' + u.id + '" data-on="' + (u.active ? 0 : 1) + '">' + (u.active ? '停用' : '启用') + '</button></td></tr>').join('') +
      '</tbody></table></div></div>' +
      '<div class="ac-cols"><div class="panel"><div class="panel-head"><h2>三种角色</h2></div>' + roleTable + '</div>' +
      '<div class="panel"><div class="panel-head"><h2>修改我的密码</h2></div>' + (me && me.user.local
        ? '<div class="hint">你现在在装软件的这台电脑上，免登录。要改某个账号的密码，在上面的列表里点「重置密码」。</div>'
        : '<form class="ac-form ac-stack" id="acMine"><input class="input" name="old" type="password" placeholder="原密码" required autocomplete="current-password"><input class="input" name="password" type="password" placeholder="新密码：' + pwHint + '" required autocomplete="new-password"><button class="btn btn-primary" type="submit">修改密码</button></form>') + '</div></div>' +
      '<div class="panel"><div class="panel-head"><h2>操作记录 <span class="hint">最近 200 条；只记登录和要紧的操作</span></h2></div>' +
      (log.items.length ? '<div class="table-wrap ac-log"><table class="table"><thead><tr><th>时间</th><th>谁</th><th>做了什么</th><th>对象</th><th>来自</th></tr></thead><tbody>' +
        log.items.map((x) => '<tr><td>' + esc(x.ts) + '</td><td>' + esc(x.username || '本机') + '</td><td>' + esc(x.action) + '</td><td>' + esc(x.detail || '') + '</td><td>' + esc(x.ip || '') + '</td></tr>').join('') + '</tbody></table></div>'
        : '<div class="hint">还没有记录。</div>') + '</div>';
  }
  const done = (r, msg) => { toast(r.message || msg || '已保存', r.ok === false); if (r.ok !== false) loadAccounts(); return r.ok !== false; };
  $('acBox').addEventListener('submit', async (e) => {
    e.preventDefault();
    const f = e.target, body = Object.fromEntries(new FormData(f).entries()), fid = f.getAttribute('id');
    try {
      if (fid === 'acMine') { const r = await api('/api/accounts/my-password', body); toast(r.message, !r.ok); if (r.ok) f.reset(); return; }
      if (fid === 'acFirst' && !(await tdConfirm('启用后，局域网里的其他电脑要用账号登录，原来的访问口令不再有效。\n这台电脑仍然免登录。确定启用吗？', { title: '启用企业多账号登录' }))) return;
      if (done(await api('/api/accounts/user/save', body)) && fid === 'acFirst') loadMe();
    } catch (err) { showError(err); }
  });
  $('acBox').addEventListener('change', async (e) => {
    if (e.target.id === 'acReqLocal') {
      try {
        const r = await api('/api/auth/local-policy', { require_local_login: e.target.checked });
        if (me) me.require_local_login = !!r.require_local_login;
        toast(r.message || '已更新');
      } catch (err) {
        e.target.checked = !e.target.checked;
        showError(err);
      }
      return;
    }
    const s = e.target.closest('[data-role]'); if (!s) return;
    try { done(await api('/api/accounts/user/save', { id: +s.dataset.role, role: s.value }), '角色已修改，对方需要重新登录'); } catch (err) { showError(err); }
  });
  $('acBox').addEventListener('click', async (e) => {
    const b = e.target.closest('button'); if (!b) return;
    try {
      if (b.dataset.pw) { const pw = await tdPrompt('给「' + b.dataset.n + '」设置新密码（' + pwHint + '）：', '', { title: '重置用户密码', inputType: 'password' }); if (pw === null) return; done(await api('/api/accounts/user/password', { id: +b.dataset.pw, password: pw })); }
      else if (b.dataset.act) { const row = b.closest('tr'), role = row.querySelector('[data-role]').value; done(await api('/api/accounts/user/save', { id: +b.dataset.act, role, active: b.dataset.on === '1' }), b.dataset.on === '1' ? '已启用' : '已停用，对方会立即被退出'); }
      else if (b.id === 'acRecGen') { const r = await api('/api/accounts/recovery-code', {}); if (r.ok && r.recovery_code) await tdAlert('已生成新管理员离线恢复码（请抄写或截图妥善保管）：\n\n' + r.recovery_code, { title: '管理员离线恢复码', copyText: r.recovery_code }); else toast(r.message, !r.ok); }
      else if (b.id === 'acOff') { if (!(await tdConfirm('关闭账号登录？\n所有账号会被停用（不删除），局域网访问恢复为使用访问口令。只能在装软件的这台电脑上操作。', { title: '关闭账号登录', danger: true }))) return; if (done(await api('/api/accounts/disable-all', {}))) location.reload(); }
    } catch (err) { showError(err); }
  });
})();
