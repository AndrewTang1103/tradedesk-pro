/* v6.0 客户进库：从邮箱发现客户 / 从 Excel 导入客户
   两条路都是：先列候选（已清洗、已和客户库比对、已分类），你勾选确认后才写进客户库；每次都能整批撤销。 */
(function () {
  const $id = (x) => document.getElementById(x);
  const KIND = { buyer: '终端客户', distributor: '贸易商/经销商', contractor: '承包商/设计院', logistics: '物流/货代',
    supplier: '供应商', service: '服务机构', unknown: '待判定', internal: '同事', junk: '广告/系统' };
  const IMPORTABLE = ['buyer', 'distributor', 'contractor', 'logistics', 'supplier', 'service', 'unknown'];
  const ST = { new: ['新客户', 'success'], existing: ['已在库里', 'neutral'], similar: ['疑似重复', 'warn'], skip: ['跳过', 'neutral'] };
  const wide = () => { const d = $id('drawer'); if (d) d.classList.add('wide'); };

  /* ---------------- 从邮箱发现 ---------------- */
  const D = { data: null, tab: 'pick', q: '', sel: new Set(), edits: {} };

  async function openDiscover() {
    $('drawerTitle').textContent = '从邮箱发现客户';
    $('drawerBody').innerHTML = '<div class="empty">正在扫描邮件…邮件多的话要十几秒</div>';
    $('sheetOk').textContent = '导入选中的客户';
    $('sheetOk').onclick = applyPicked;
    openSheet(); wide();
    let d; try { d = await api('/api/customers/discover'); } catch (e) { $('drawerBody').innerHTML = '<div class="empty">' + esc(e.message) + '</div>'; return; }
    D.data = d; D.sel = new Set(d.items.filter((x) => x.pick).map((x) => x.key)); D.edits = {}; D.tab = 'pick';
    renderDiscover();
  }

  function tabs() {
    const its = D.data.items, live = its.filter((x) => !x.ignored);
    const n = (f) => live.filter(f).length;
    return [
      ['pick', '建议导入', n((x) => x.pick)],
      ['new', '全部新客户', n((x) => x.match.status === 'new' && IMPORTABLE.includes(kindOf(x)))],
      ['similar', '疑似重复', n((x) => x.match.status === 'similar' && IMPORTABLE.includes(kindOf(x)))],
      ['existing', '已在库里·可补资料', n((x) => x.match.status === 'existing' && x.useful)],
      ...['buyer', 'distributor', 'contractor', 'logistics', 'supplier', 'service', 'unknown', 'internal', 'junk']
        .map((k) => ['k:' + k, KIND[k], n((x) => kindOf(x) === k)]),
      ['ignored', '已忽略', its.filter((x) => x.ignored).length],
    ].filter((t) => t[2] || t[0] === D.tab || t[0] === 'pick');
  }
  const kindOf = (x) => (D.edits[x.key] && D.edits[x.key].kind) || x.kind;
  function visible() {
    const q = D.q.toLowerCase();
    return D.data.items.filter((x) => {
      if (D.tab === 'ignored') { if (!x.ignored) return false; } else if (x.ignored) return false;
      if (D.tab === 'pick' && !x.pick) return false;
      if (['new', 'similar'].includes(D.tab) && (x.match.status !== D.tab || !IMPORTABLE.includes(kindOf(x)))) return false;
      if (D.tab === 'existing' && !(x.match.status === 'existing' && x.useful)) return false;
      if (D.tab.startsWith('k:') && kindOf(x) !== D.tab.slice(2)) return false;
      if (q && !(x.company + ' ' + x.contacts.map((c) => c.email + ' ' + c.name).join(' ') + ' ' + x.country).toLowerCase().includes(q)) return false;
      return true;
    });
  }

  function renderDiscover() {
    const d = D.data, rows = visible();
    $('drawerBody').innerHTML =
      '<p class="hint">扫描了 ' + d.mails + ' 封邮件、' + d.people + ' 个邮箱地址，按公司邮箱域名归成 ' + d.companies + ' 家。' +
        '已和客户库比对：新客户 ' + (d.status.new || 0) + ' 家，疑似重复 ' + (d.status.similar || 0) + ' 家，已在库里 ' + (d.status.existing || 0) + ' 家。勾选后点下面「导入选中的客户」，不要的点「忽略」，下次不再列出。</p>' +
      '<div class="ik-tabs">' + tabs().map((t) => '<button class="ik-tab' + (t[0] === D.tab ? ' on' : '') + '" data-iktab="' + t[0] + '">' + esc(t[1]) + ' <span>' + t[2] + '</span></button>').join('') + '</div>' +
      '<div class="ik-bar"><input class="input" id="ikQ" placeholder="搜公司、邮箱、国家" value="' + esc(D.q) + '">' +
        '<label class="check"><input type="checkbox" id="ikAll"> 全选这一页</label>' +
        '<button class="btn btn-sm" id="ikIgnore">' + (D.tab === 'ignored' ? '取消忽略' : '忽略选中') + '</button>' +
        '<span class="hint" id="ikCount"></span></div>' +
      '<div class="table-wrap ik-wrap"><table class="table ik-table"><thead><tr><th></th><th>公司</th><th>类型</th><th>联系人</th><th>往来</th><th>和客户库</th></tr></thead><tbody>' +
      (rows.map(rowHtml).join('') || '<tr><td colspan="6" class="empty">这一类没有</td></tr>') + '</tbody></table></div>';
    $('drawerBody').querySelectorAll('[data-iktab]').forEach((b) => b.onclick = () => { D.tab = b.dataset.iktab; renderDiscover(); });
    const q = $id('ikQ'); q.oninput = () => { D.q = q.value; const pos = q.selectionStart; renderDiscover(); const n = $id('ikQ'); n.focus(); n.setSelectionRange(pos, pos); };
    $id('ikAll').onchange = (e) => { rows.forEach((x) => e.target.checked ? D.sel.add(x.key) : D.sel.delete(x.key)); renderDiscover(); };
    $id('ikIgnore').onclick = ignorePicked;
    const body = $('drawerBody');
    body.querySelectorAll('[data-iksel]').forEach((b) => b.onchange = () => { b.checked ? D.sel.add(b.dataset.iksel) : D.sel.delete(b.dataset.iksel); count(); });
    body.querySelectorAll('[data-ikkind]').forEach((s) => s.onchange = () => { edit(s.dataset.ikkind).kind = s.value; });
    body.querySelectorAll('[data-ikname]').forEach((i) => i.onchange = () => { edit(i.dataset.ikname).company = i.value.trim(); });
    body.querySelectorAll('[data-ikact]').forEach((s) => s.onchange = () => { edit(s.dataset.ikact).action = s.value; });
    count();
  }
  const edit = (k) => (D.edits[k] = D.edits[k] || {});
  function count() {
    const n = D.sel.size; const el = $id('ikCount'); if (el) el.textContent = '已选 ' + n + ' 家';
    $('sheetOk').textContent = n ? '导入选中的 ' + n + ' 家' : '导入选中的客户';
  }

  function rowHtml(x) {
    const e = D.edits[x.key] || {}, k = kindOf(x), m = x.match;
    const people = x.contacts.slice(0, 2).map((c) => '<div><b>' + esc(c.name || c.email.split('@')[0]) + '</b> <span class="hint">' + esc(c.email) + '</span></div>').join('') +
      (x.contacts.length > 2 ? '<div class="hint">另外 ' + (x.contacts.length - 2) + ' 人</div>' : '');
    let lib = '<span class="tag ' + ST[m.status][1] + '">' + ST[m.status][0] + '</span>';
    if (m.status === 'existing') lib += '<div class="hint">' + esc(m.name) + ' · ' + esc(m.how) + (x.fill && x.fill.length ? '<br>会补：' + esc(x.fill.join('、')) : '') + (x.new_contacts ? '<br>加 ' + x.new_contacts + ' 个联系人' : '') + '</div>';
    if (m.status === 'similar') lib += '<div class="hint">像「' + esc(m.name) + '」' + esc(m.how.replace('公司名很像', '')) + '</div>' +
      '<select class="select ik-act" data-ikact="' + esc(x.key) + '"><option value="merge"' + (e.action !== 'create' ? ' selected' : '') + '>合并进它</option><option value="create"' + (e.action === 'create' ? ' selected' : '') + '>另建一家</option></select>';
    const canPick = IMPORTABLE.includes(k) || D.tab === 'ignored';
    return '<tr class="' + (D.sel.has(x.key) ? 'on' : '') + '"><td>' + (canPick ? '<input type="checkbox" data-iksel="' + esc(x.key) + '"' + (D.sel.has(x.key) ? ' checked' : '') + '>' : '') + '</td>' +
      '<td><input class="input ik-name" data-ikname="' + esc(x.key) + '" value="' + esc(e.company || x.company) + '">' +
        '<div class="hint">' + esc([x.country, x.domains.join(' / ') || '免费邮箱', x.phone].filter(Boolean).join(' · ')) + '</div>' +
        (x.subjects && x.subjects.length ? '<div class="hint ik-subj" title="' + esc(x.subjects.join('\n')) + '">「' + esc(x.subjects[0]) + '」</div>' : '') + '</td>' +
      '<td><select class="select ik-kind" data-ikkind="' + esc(x.key) + '">' + Object.keys(KIND).map((t) => '<option value="' + t + '"' + (t === k ? ' selected' : '') + '>' + KIND[t] + '</option>').join('') + '</select>' +
        '<div class="hint">' + esc(x.why) + '</div></td>' +
      '<td>' + people + '</td>' +
      '<td class="ik-num">收 ' + x.mails_in + ' · 发 ' + x.mails_out + (x.inquiries ? ' · 询盘 ' + x.inquiries : '') + '<div class="hint">' + esc((x.first || '').slice(2) + ' ~ ' + (x.last || '').slice(2)) + '</div></td>' +
      '<td>' + lib + '</td></tr>';
  }

  function payload(keys, action) {
    return D.data.items.filter((x) => keys.has(x.key)).map((x) => {
      const e = D.edits[x.key] || {};
      const act = action || (x.match.status === 'existing' ? 'merge' : x.match.status === 'similar' ? (e.action || 'merge') : 'create');
      return { key: x.key, also_keys: x.also_keys || [], action: act, target_id: x.match.id || 0, company: e.company || x.company,
        kind: e.kind || x.kind, why: x.why, country: x.country, phone: x.phone, website: x.website, contacts: x.contacts };
    });
  }
  async function applyPicked() {
    const items = payload(D.sel).filter((x) => IMPORTABLE.includes(x.kind));
    if (!items.length) return toast('先勾选要导入的客户', true);
    $('sheetOk').disabled = true;
    try {
      const r = await api('/api/customers/discover/apply', { items });
      toast(r.message, !r.ok);
      if (r.ok) { closeDrawer(); if (typeof loadCustomers === 'function') loadCustomers(); undoToast(r); }
    } finally { $('sheetOk').disabled = false; }
  }
  async function ignorePicked() {
    if (!D.sel.size) return toast('先勾选', true);
    const un = D.tab === 'ignored';
    const r = await api('/api/customers/discover/apply', { items: payload(D.sel, un ? 'unignore' : 'ignore') });
    toast(un ? '已取消忽略' : r.message, !r.ok);
    D.data.items.forEach((x) => { if (D.sel.has(x.key)) { x.ignored = !un; x.pick = false; } });
    D.sel.clear(); renderDiscover();
  }
  function undoToast(r) {
    if (!r.import_id) return;
    const t = document.createElement('div'); t.className = 'ik-undo';
    t.innerHTML = '<span>' + esc(r.message) + '</span><button class="btn btn-sm">撤销这次导入</button>';
    document.body.appendChild(t);
    t.querySelector('button').onclick = async () => { const u = await api('/api/customers/imports/undo', { id: r.import_id }); toast(u.message, !u.ok); t.remove(); if (typeof loadCustomers === 'function') loadCustomers(); };
    setTimeout(() => t.remove(), 15000);
  }

  /* ---------------- 从 Excel 导入 ---------------- */
  const X = { r: null, overwrite: false, acts: {} };

  function openExcel() {
    $('drawerTitle').textContent = '从 Excel 导入客户';
    $('drawerBody').innerHTML =
      '<p class="hint">支持 .xlsx 和 .csv（老的 .xls 请先在 Excel 里另存为 .xlsx）。表头可以是中文或英文，会自动认出公司名称、联系人、邮箱、电话、国家、级别、类型等列，认错了可以改。从本程序「导出客户 Excel」导出的表也能直接导回来。</p>' +
      '<label class="field"><span>选择文件</span><input class="input" type="file" id="xFile" accept=".xlsx,.xlsm,.csv,.xls"></label>' +
      '<div id="xBody"></div><div id="xHist"></div>';
    $('sheetOk').textContent = '导入';
    $('sheetOk').onclick = commitExcel;
    openSheet(); wide();
    $id('xFile').onchange = async (e) => {
      const f = e.target.files[0]; if (!f) return;
      $id('xBody').innerHTML = '<div class="empty">正在读表…</div>';
      const b64 = await fileToBase64(f);
      X.acts = {};
      show(await api('/api/customers/excel/preview', { file_name: f.name, data_base64: b64 }));
    };
    history();
  }

  async function reload(extra) {
    const r = X.r;
    show(await api('/api/customers/excel/preview', Object.assign({ saved: r.saved, file_name: r.file_name, sheet: r.sheet, header_row: r.header_row, mapping: r.mapping }, extra || {})));
  }

  function show(r) {
    X.r = r;
    const box = $id('xBody'); if (!box) return;
    if (!r.ok && !r.need_mapping) { box.innerHTML = '<div class="empty">' + esc(r.message) + '</div>'; return; }
    const fieldOpts = (sel) => '<option value="">（不导入）</option>' + Object.entries(r.fields).filter(([k]) => k !== 'skip').map(([k, v]) => '<option value="' + k + '"' + (k === sel ? ' selected' : '') + '>' + esc(v) + '</option>').join('');
    const samples = r.need_mapping ? r.samples : r.rows.slice(0, 3).map(() => []);
    box.innerHTML =
      (r.sheets && r.sheets.length > 1 ? '<label class="field"><span>工作表</span><select class="select" id="xSheet">' + r.sheets.map((s, i) => '<option value="' + i + '"' + (i === r.sheet ? ' selected' : '') + '>' + esc(s) + '</option>').join('') + '</select></label>' : '') +
      '<div class="ik-sec"><b>每一列是什么</b><span class="hint">表头在第 ' + (r.header_row + 1) + ' 行 <button class="link" id="xHdr">改</button></span></div>' +
      '<div class="ik-map">' + r.header.map((h, i) => h === '' ? '' : '<label><span title="' + esc(h) + '">' + esc(h || ('第 ' + (i + 1) + ' 列')) + '</span><select class="select" data-xcol="' + i + '">' + fieldOpts(r.mapping[i] === 'skip' ? '' : r.mapping[i]) + '</select></label>').join('') + '</div>' +
      (r.need_mapping ? '<p class="hint">' + esc(r.message) + '</p>' : previewHtml(r));
    if ($id('xSheet')) $id('xSheet').onchange = (e) => { X.r.mapping = null; reload({ sheet: +e.target.value, header_row: '', mapping: null }); };
    $id('xHdr').onclick = async () => { const v = await tdPrompt('表头在第几行？', String(r.header_row + 1), { title: '设置 Excel 表头行' }); if (v && +v > 0) reload({ header_row: +v - 1, mapping: null }); };
    box.querySelectorAll('[data-xcol]').forEach((s) => s.onchange = () => {
      const m = {}; box.querySelectorAll('[data-xcol]').forEach((x) => { m[x.dataset.xcol] = x.value || 'skip'; });
      reload({ mapping: m });
    });
    box.querySelectorAll('[data-xact]').forEach((s) => s.onchange = () => { X.acts[s.dataset.xact] = s.value; });
    const ow = $id('xOver'); if (ow) ow.onchange = () => { X.overwrite = ow.checked; };
    const n = r.ok ? r.rows.filter((x) => x.status !== 'skip').length : 0;
    $('sheetOk').textContent = n ? '导入 ' + n + ' 行' : '导入';
  }

  function previewHtml(r) {
    const c = r.counts;
    const cell = (v) => esc(v || '');
    return '<div class="ik-sec"><b>预览</b><span class="hint">新客户 ' + c.new + ' · 已在库里 ' + c.existing + ' · 疑似重复 ' + c.similar + ' · 跳过 ' + c.skip + (r.dups ? ' · 表里重复的 ' + r.dups + ' 行已合并' : '') + '</span></div>' +
      '<label class="check"><input type="checkbox" id="xOver"' + (X.overwrite ? ' checked' : '') + '> 已在库里的客户：用表格里的值覆盖（不勾 = 只补空白，备注追加）</label>' +
      '<div class="table-wrap ik-wrap"><table class="table ik-table"><thead><tr><th>行</th><th>公司</th><th>联系人 / 邮箱</th><th>电话</th><th>国家</th><th>级别·类型</th><th>和客户库</th></tr></thead><tbody>' +
      r.rows.map((x) => {
        const v = x.vals, m = x.match || {};
        let lib = '<span class="tag ' + ST[x.status][1] + '">' + ST[x.status][0] + '</span>';
        if (x.status === 'existing') lib += '<div class="hint">' + esc(m.name) + (x.fill && x.fill.length ? '<br>会补：' + esc(x.fill.join('、')) : '') + (x.diff && x.diff.length ? '<br>不一样：' + esc(x.diff.join('、')) : '') + '</div>';
        if (x.status === 'similar') lib += '<div class="hint">像「' + esc(m.name) + '」</div><select class="select ik-act" data-xact="' + x.row + '"><option value="merge">合并进它</option><option value="create"' + (X.acts[x.row] === 'create' ? ' selected' : '') + '>另建一家</option><option value="skip"' + (X.acts[x.row] === 'skip' ? ' selected' : '') + '>跳过</option></select>';
        else if (x.status !== 'skip') lib += '<select class="select ik-act" data-xact="' + x.row + '"><option value="">' + (x.status === 'new' ? '新建' : '更新') + '</option><option value="skip"' + (X.acts[x.row] === 'skip' ? ' selected' : '') + '>跳过</option></select>';
        return '<tr class="' + (x.status === 'skip' ? 'off' : '') + '"><td class="ik-num">' + x.row + (x.dup_rows && x.dup_rows.length ? '<div class="hint">+' + x.dup_rows.join(',') + '</div>' : '') + '</td>' +
          '<td><b>' + cell(v.company_name) + '</b>' + (x.issues.length ? '<div class="ik-warn">' + esc(x.issues.join('；')) + '</div>' : '') + '</td>' +
          '<td>' + cell(v.contact_person) + '<div class="hint">' + cell(v.email) + (x.extra && x.extra.length ? ' +' + x.extra.length : '') + '</div></td>' +
          '<td class="ik-num">' + cell(v.phone || v.mobile) + '</td><td class="ik-num">' + cell(v.country) + '</td>' +
          '<td>' + cell([v.importance, v.entity_type && KIND[v.entity_type]].filter(Boolean).join(' · ')) + '</td><td>' + lib + '</td></tr>';
      }).join('') + '</tbody></table></div>';
  }

  async function commitExcel() {
    const r = X.r; if (!r || !r.ok) return toast('先选一个能读出来的表格', true);
    const rows = r.rows.map((x) => {
      const a = X.acts[x.row];
      return Object.assign({}, x, { action: a || (x.status === 'skip' ? 'skip' : x.status === 'new' ? 'create' : 'merge'), target_id: (x.match || {}).id || 0 });
    });
    $('sheetOk').disabled = true;
    try {
      const res = await api('/api/customers/excel/commit', { file_name: r.file_name, rows, overwrite: X.overwrite });
      toast(res.message, !res.ok);
      if (res.ok) { closeDrawer(); if (typeof loadCustomers === 'function') loadCustomers(); undoToast(res); }
    } finally { $('sheetOk').disabled = false; }
  }

  async function history() {
    const h = await api('/api/customers/imports').catch(() => null);
    const box = $id('xHist'); if (!box || !h || !h.items.length) return;
    box.innerHTML = '<div class="ik-sec"><b>最近的导入</b><span class="hint">撤销 = 这次新建的移进回收站、改过的字段改回去</span></div>' +
      h.items.slice(0, 6).map((x) => '<div class="ik-hist"><span>' + esc(x.created_at.slice(5, 16)) + ' · ' + (x.kind === 'mail' ? '邮箱发现' : esc(x.file_name)) + ' · 新建 ' + x.created + ' · 更新 ' + x.updated + '</span>' +
        (x.undone ? '<span class="hint">已撤销</span>' : '<button class="link" data-xundo="' + x.id + '">撤销</button>') + '</div>').join('');
    box.querySelectorAll('[data-xundo]').forEach((b) => b.onclick = async () => {
      if (!(await tdConfirm('撤销这次导入？\n本次新建的客户会移进回收站，改过的字段会恢复原状。', { title: '撤销客户导入', danger: true }))) return;
      const u = await api('/api/customers/imports/undo', { id: +b.dataset.xundo }); toast(u.message, !u.ok); history(); if (typeof loadCustomers === 'function') loadCustomers();
    });
  }

  /* ---------------- 客户档案里显示联系人 ---------------- */
  const _open = window.openCustomer;
  if (typeof _open === 'function') {
    window.openCustomer = openCustomer = async function (id) {
      await _open.apply(this, arguments);
      const r = await api('/api/customers/' + id + '/contacts').catch(() => null);
      if (!r || !r.items || !r.items.length) return;
      const anchor = $('drawerBody') && $('drawerBody').querySelector('.sec-title');
      if (!anchor) return;
      const sec = document.createElement('div');
      sec.innerHTML = '<div class="sec-title">联系人 <span class="hint">' + r.items.length + ' 人 · 来自邮件往来和导入</span></div><div class="ik-contacts">' +
        r.items.map((c) => '<div><b>' + esc(c.name || '—') + '</b>' + (c.position ? ' <span class="hint">' + esc(c.position) + '</span>' : '') +
          '<div class="hint">' + esc([c.email, c.phone].filter(Boolean).join(' · ')) + (c.mails_in || c.mails_out ? ' · 收 ' + c.mails_in + ' 发 ' + c.mails_out : '') + '</div></div>').join('') + '</div>';
      anchor.parentNode.insertBefore(sec, anchor);
    };
  }

  window.tdDiscoverCustomers = openDiscover;
  window.tdImportExcel = openExcel;
  const b1 = $id('btnDiscover'), b2 = $id('btnImportXlsx');
  if (b1) b1.onclick = openDiscover;
  if (b2) b2.onclick = openExcel;
})();
