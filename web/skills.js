/* v5.0 第四批：技能中心。一个技能 = 一段给 AI 的做事说明 + 几个要填的空。 */
(function () {
  'use strict';
  TITLES.skills = ['技能中心', '让 AI 帮你起草邮件、整理信息——用不用由你决定'];
  const _loadView = loadView;
  loadView = function (v) { return v === 'skills' ? loadSkills() : _loadView(v); };

  let D = null, cur = null, customers = [], lastBody = null, pendingTodos = [], preCustomer = 0, lastCustomer = 0;
  /* 侧栏底部那句「数据不出内网」：启用模型后就不再成立，如实改写 */
  function sideNote(ready) {
    const n = document.querySelector('.side-note'); if (!n) return;
    const where = ['127.0.0.1', 'localhost', '[::1]'].includes(location.hostname) ? '本机访问' : '局域网访问';
    n.textContent = where + (ready ? ' · 运行技能时内容会发给模型服务商' : ' · 数据不出内网') + (ver ? ' · v' + ver : '');
  }
  let ver = '';
  /* 侧栏底部带上版本号，一眼看出开的是哪一版 */
  Promise.all([api('/api/skills').catch(() => null), api('/api/settings').catch(() => null)]).then(([d, st]) => {
    ver = (st && st._version) || ''; sideNote(!!(d && d.model && d.model.ready));
  });
  const host = (u) => { try { return new URL(u).host; } catch (e) { return u || ''; } };

  async function loadSkills(keep) {
    try { D = await api('/api/skills'); if (!customers.length) customers = (await api('/api/customers')).items || []; } catch (e) { return showError(e); }
    const m = D.model, admin = window.tdCan('admin'), groups = {};
    sideNote(m.ready);
    D.skills.forEach((s) => (groups[s.group] = groups[s.group] || []).push(s));
    $('skBox').innerHTML =
      '<div class="sk-status ' + (m.ready ? 'on' : 'off') + '"><div><b>' + (m.ready ? 'AI 已启用：' + esc(m.model) : '直接可用，不需要 AI') + '</b><span>' +
      (m.ready ? '点「用 AI 生成」时，你填的内容和所选客户的资料会发送到 ' + esc(host(m.endpoint)) + '；点「用模板生成」则不联网。' : '8 个内置技能都用内置模板直接出结果，不联网、不花钱；合同号、金额、逾期天数会从系统里自动带出。想要更灵活的写法，再接 AI。') + '</span></div>' +
      (admin ? '<button class="btn btn-sm" id="skModelBtn">模型设置</button>' : '') + '</div>' +
      '<div class="panel sk-model" id="skModel" hidden><div class="panel-head"><h2>模型设置 <span class="hint">需要 OpenAI 兼容的 chat/completions 接口；与「AI 收款识别」共用同一个地址和密钥</span></h2></div>' +
      '<div class="sk-presets">一键填好地址和模型：<button type="button" class="btn btn-sm" data-preset="https://api.deepseek.com/chat/completions|deepseek-v4-flash">DeepSeek（快，便宜）</button><button type="button" class="btn btn-sm" data-preset="https://api.deepseek.com/chat/completions|deepseek-v4-pro">DeepSeek Pro（更强，更贵）</button><span class="hint">填好后在下面粘贴密钥、勾选「允许」、保存，再点「测试连接」。</span></div>' +
      '<form class="sk-mform" id="skMForm"><label>接口地址<input class="input" name="endpoint" value="' + esc(m.endpoint) + '" placeholder="https://…/v1/chat/completions"></label>' +
      '<label>模型名<input class="input" name="model" value="' + esc(m.model) + '"></label>' +
      '<label>密钥<input class="input" name="api_key" type="password" autocomplete="off" placeholder="' + (m.key_set ? '已保存，留空表示不改' : '粘贴 API Key') + '"></label>' +
      '<label class="sk-chk"><input type="checkbox" name="enabled"' + (m.enabled ? ' checked' : '') + '> 启用 AI（技能、收款识别、合同金额、询盘要点共用这个开关）</label>' +
      '<div class="sk-mact"><button class="btn btn-primary" type="submit">保存</button><button class="btn" type="button" id="skTest">测试连接</button></div></form>' +
      '<div class="hint">费用由模型服务商按用量向你收取，工作台不经手。密钥保存在这台电脑的配置文件里：Windows 上用系统加密，macOS 上目前没有加密。</div></div>' +
      '<div class="sk-layout"><div class="sk-list">' + Object.keys(groups).map((g) => '<div class="sec-title">' + esc(g) + '</div>' + groups[g].map((s) =>
        '<button type="button" class="sk-card" data-skill="' + esc(s.id) + '"><b>' + esc(s.name) + '</b><span>' + esc(s.description || '') + '</span></button>').join('')).join('') +
      (D.can_edit ? '<div class="sk-new"><button class="btn btn-sm" id="skNew">＋ 新建技能</button><button class="btn btn-sm" id="skImport">导入 SKILL.md</button></div>' : '') +
      '</div><div class="panel sk-work" id="skWork"><div class="td-empty"><b>从左边选一个技能</b>每个技能只问你几个必要的问题。结果出来后可以改、可以复制，不会自动发给任何人。</div></div></div>';
    if (keep && cur) openSkill(cur.id);
  }

  function openSkill(id) {
    cur = D.skills.find((s) => s.id === id); if (!cur) return;
    document.querySelectorAll('.sk-card').forEach((b) => b.classList.toggle('on', b.dataset.skill === id));
    const field = (f) => '<label class="sk-f"><span>' + esc(f.label) + (f.required ? ' <i>必填</i>' : '') + '</span>' +
      (f.kind === 'textarea' ? '<textarea class="input" name="' + f.key + '" rows="4" placeholder="' + esc(f.placeholder) + '"' + (f.required ? ' required' : '') + '></textarea>'
        : f.kind === 'select' && f.options.length <= 3 ? '<span class="seg" role="radiogroup" aria-label="' + esc(f.label) + '">' + f.options.map((o, i) => '<label class="seg-o"><input type="radio" name="' + f.key + '" value="' + esc(o) + '"' + (i ? '' : ' checked') + '><span>' + esc(o) + '</span></label>').join('') + '</span>'
        : f.kind === 'select' ? '<select class="select" name="' + f.key + '">' + f.options.map((o) => '<option>' + esc(o) + '</option>').join('') + '</select>'
          : '<input class="input" name="' + f.key + '" placeholder="' + esc(f.placeholder) + '"' + (f.required ? ' required' : '') + '>') + '</label>';
    $('skWork').innerHTML = '<div class="panel-head"><h2>' + esc(cur.name) + ' <span class="hint">' + esc(cur.description || '') + '</span></h2>' +
      (cur.custom && D.can_edit ? '<span><button class="btn btn-sm" id="skEdit">修改</button> <button class="btn btn-sm" id="skDel">删除</button></span>' : '') + '</div>' +
      (cur.custom && cur.source ? '<div class="hint sk-src">来源：' + esc(cur.source) + '</div>' : '') +
      '<div class="sk-cols"><form id="skForm" class="sk-form">' + (cur.use_customer ? '<label class="sk-f"><span>关联客户 <em>选了之后会带上这家客户在工作台里的资料</em></span><select class="select" name="__customer"><option value="">不关联</option>' +
        customers.map((c) => '<option value="' + c.id + '">' + esc(c.company_name) + '</option>').join('') + '</select></label>' : '') +
      cur.inputs.map(field).join('') +
      '<div class="sk-act">' + (D.model.ready
        ? '<button class="btn btn-primary" type="submit" id="skRun">用 AI 生成</button>' + (cur.offline ? '<button class="btn" type="button" id="skTpl">用模板生成</button>' : '')
        : (cur.offline ? '<button class="btn btn-primary" type="submit" id="skRun">生成</button>' : '<button class="btn btn-primary" type="submit" id="skRun" disabled title="自己建的技能需要 AI 才能运行">生成</button>')) +
      '<button class="btn" type="button" id="skCopyPrompt" title="把这个技能的说明和你填的内容拼成一段话，贴到任意 AI 对话里">复制提示词</button>' +
      (!D.model.ready && !cur.offline ? '<span class="hint">自己建的技能没有模板，需要 AI：先点「复制提示词」贴到任意 AI 对话里。</span>' : '') +
      '<span class="hint" id="skState"></span></div></form>' +
      '<div class="sk-res"><div class="sk-res-h"><h3>结果</h3><span class="hint" id="skMode"></span></div>' +
      '<div class="sk-empty" id="skEmpty"><b>点左边的「' + (D.model.ready ? '用 AI 生成' : '生成') + '」</b>结果出来后可以直接改，不会自动发给任何人。</div>' +
      '<div class="sk-out" id="skOut" hidden><textarea class="input" id="skText" rows="18" spellcheck="false" aria-label="生成结果"></textarea>' +
      '<div class="sk-act"><button class="btn btn-primary" id="skCopy">复制</button><button class="btn" id="skMail">写成邮件</button><button class="btn" id="skNote">存为便签</button><button class="btn" id="skTodos" hidden></button><button class="btn" id="skAgain">重新生成</button><span class="hint" id="skWarn"></span></div></div></div></div>';
    if (preCustomer && $('skForm').elements.__customer) { $('skForm').elements.__customer.value = String(preCustomer); }
  }
  function body() {
    const f = $('skForm'), fd = Object.fromEntries(new FormData(f).entries()), cid = fd.__customer || ''; delete fd.__customer;
    return { skill: cur.id, customer_id: cid ? +cid : 0, inputs: fd };
  }
  async function copy(text, msg) {
    try { await navigator.clipboard.writeText(text); toast(msg); }
    catch (e) { const t = document.createElement('textarea'); t.value = text; document.body.appendChild(t); t.select(); document.execCommand('copy'); t.remove(); toast(msg); }
  }
  async function runSkill(b) {
    const btn = $('skRun'), st = $('skState');
    btn.disabled = true; st.textContent = b.offline || !D.model.ready ? '' : '正在生成，通常要 5–30 秒…'; lastBody = b;
    try {
      const r = await api('/api/skills/run', b);
      if (!r.ok) { toast(r.message, true); st.textContent = ''; return; }
      $('skOut').hidden = false; $('skEmpty').hidden = true; $('skText').value = r.text; lastCustomer = b.customer_id || 0;
      $('skMode').textContent = r.mode === 'offline' ? '内置模板' : r.model;
      st.textContent = r.mode === 'offline' ? '由内置模板生成（' + (r.kind || '模板') + '，未使用 AI）' : '由 ' + r.model + ' 生成';
      $('skWarn').textContent = r.mode === 'offline' ? '方括号 [ ] 里是要你补的内容；发出前通读一遍。' : 'AI 写的内容可能有错，价格、交期、金额请自己核对后再发。';
      if (r.fallback) { st.textContent = 'AI 没连上（' + r.fallback + '），先用内置模板写了一份'; toast('AI 没连上，已改用内置模板', true); }
      pendingTodos = r.todos || []; const tb = $('skTodos'); tb.hidden = !pendingTodos.length; tb.textContent = '把这 ' + pendingTodos.length + ' 条建成待办';
      $('skOut').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    } catch (e) { showError(e); st.textContent = ''; } finally { btn.disabled = false; }
  }
  function editor(s, importing) {
    cur = null;
    $('skWork').innerHTML = '<div class="panel-head"><h2>' + (importing ? '导入 SKILL.md' : s ? '修改技能' : '新建技能') + '</h2></div><form id="skEForm" class="sk-form"><input type="hidden" name="id" value="' + esc(s ? s.id : '') + '">' +
      (importing ? '<div class="hint">把 GitHub 上技能的 SKILL.md 全文贴进来。名称和描述会从开头的 --- 区块里读取。<b>导入前请确认它的许可证允许你使用</b>，并在「来源」里记一下出处。技能里如果要求运行脚本或读取文件，在这里不会生效——只有文字说明会被用到。</div>' +
        '<label class="sk-f"><span>SKILL.md 内容 <i>必填</i></span><textarea class="input" name="skill_md" rows="14" required spellcheck="false"></textarea></label><label class="sk-f"><span>名称（留空则用文件里的）</span><input class="input" name="name" maxlength="40"></label>'
        : '<label class="sk-f"><span>名称 <i>必填</i></span><input class="input" name="name" maxlength="40" required value="' + esc(s ? s.name : '') + '"></label><label class="sk-f"><span>一句话描述</span><input class="input" name="description" maxlength="200" value="' + esc(s ? s.description : '') + '"></label>' +
        '<label class="sk-f"><span>做事说明 <i>必填</i> <em>写清楚：要它做什么、输出什么样、有什么不能做</em></span><textarea class="input" name="instructions" rows="12" required>' + esc(s ? s.instructions : '') + '</textarea></label>') +
      '<label class="sk-f"><span>来源（可不填）</span><input class="input" name="source" maxlength="200" placeholder="例如：github.com/某人/某仓库，MIT 许可" value="' + esc(s ? s.source : '') + '"></label>' +
      '<div class="sk-act"><button class="btn btn-primary" type="submit">保存</button><button class="btn" type="button" id="skECancel">取消</button></div></form>';
  }
  $('skBox').addEventListener('submit', async (e) => {
    e.preventDefault();
    const fid = e.target.getAttribute('id');
    try {
      if (fid === 'skForm') return runSkill(body());
      const b = Object.fromEntries(new FormData(e.target).entries());
      if (fid === 'skMForm') { b.enabled = !!e.target.elements.enabled.checked; if (!b.api_key) delete b.api_key; const r = await api('/api/skills/model', b); toast(r.message, !r.ok); if (r.ok) loadSkills(true); return; }
      if (fid === 'skEForm') { const r = await api('/api/skills/custom/save', b); toast(r.message, !r.ok); if (r.ok) { await loadSkills(); openSkill(r.id); } }
    } catch (err) { showError(err); }
  });
  $('skBox').addEventListener('click', async (e) => {
    const card = e.target.closest('[data-skill]'); if (card) return openSkill(card.dataset.skill);
    const ps = e.target.closest('[data-preset]');
    if (ps) { const [ep, md] = ps.dataset.preset.split('|'), f = $('skMForm'); f.elements.endpoint.value = ep; f.elements.model.value = md; f.elements.enabled.checked = true; f.elements.api_key.focus(); return toast('已填好 ' + md + '，请粘贴密钥后保存'); }
    const id = e.target.id;
    try {
      if (id === 'skModelBtn') { $('skModel').hidden = !$('skModel').hidden; }
      else if (id === 'skTest') { e.target.disabled = true; const r = await api('/api/skills/model/test', {}); toast(r.message, !r.ok); e.target.disabled = false; }
      else if (id === 'skCopyPrompt') { const f = $('skForm'); if (!f.reportValidity()) return; const r = await api('/api/skills/prompt', body()); if (!r.ok) return toast(r.message, true); copy(r.prompt, '提示词已复制，贴到任意 AI 对话里即可'); }
      else if (id === 'skCopy') copy($('skText').value, '已复制');
      else if (id === 'skNote') { const r = await api('/api/ws/note/save', { content: $('skText').value.slice(0, 4000), color: 'blue' }); toast(r.ok ? '已存为便签' : r.message, !r.ok); }
      else if (id === 'skAgain') { if (lastBody) runSkill(lastBody); }
      else if (id === 'skMail') { if (window.tdWriteMail) window.tdWriteMail(lastCustomer, $('skText').value); }
      else if (id === 'skTpl') { const f = $('skForm'); if (!f.reportValidity()) return; runSkill(Object.assign(body(), { offline: true })); }
      else if (id === 'skTodos') {
        let n = 0;
        for (const t of pendingTodos) { const r = await api('/api/todo/add', { title: t.title, kind: 'task', priority: 'normal', customer_id: t.customer_id || undefined }); if (r.ok !== false) n++; }
        toast('已建 ' + n + ' 条待办'); pendingTodos = []; e.target.hidden = true; if (typeof loadTodoBadge === 'function') loadTodoBadge();
      }
      else if (id === 'skNew') editor(null, false);
      else if (id === 'skImport') editor(null, true);
      else if (id === 'skEdit') editor(cur, false);
      else if (id === 'skECancel') loadSkills();
      else if (id === 'skDel') { if (!(await tdConfirm('删除技能「' + cur.name + '」？', { title: '删除自定义技能', danger: true }))) return; await api('/api/skills/custom/delete', { id: cur.id }); cur = null; loadSkills(); }
    } catch (err) { showError(err); }
  });

  /* 从客户档案直接用技能：带着这家客户过去 */
  window.tdSkillFor = async function (cid, skillId) {
    preCustomer = +cid || 0; if (typeof closeDrawer === 'function') closeDrawer();
    go('skills'); await loadSkills(); openSkill(skillId || 'customer_brief'); preCustomer = 0;
  };
  const _oc = openCustomer;
  openCustomer = async function (id) {
    await _oc(id);
    const body = $('drawerBody'), anchor = body && (body.querySelector('.cust-custom') || body.querySelector('.cust-pay') || body.querySelector('.sec-title'));
    if (!anchor || body.querySelector('.cust-skills')) return;
    const box = document.createElement('div'); box.className = 'cust-skills';
    box.innerHTML = '<div class="sec-title">对这家客户用技能</div><div class="cs-row">' + [['customer_brief', '背景摘要'], ['follow_up', '写跟进'], ['dunning', '写催款'], ['cold_email', '写开发信'], ['call_notes', '整理通话记录']]
      .map((x) => '<button type="button" class="btn btn-sm" data-cskill="' + x[0] + '">' + x[1] + '</button>').join('') + '</div>';
    anchor.parentNode.insertBefore(box, anchor);
    box.addEventListener('click', (e) => { const b = e.target.closest('[data-cskill]'); if (b) window.tdSkillFor(id, b.dataset.cskill); });
  };
})();
