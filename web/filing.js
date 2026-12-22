/* v5.4 文档中心 · 客户文件夹抽屉
   客户 → 项目（编号）→ 4P1O 五个大抽屉 → 文件类型 → 文件
   文件留在客户文件夹里（电脑 D 盘或 NAS），软件只建索引；点开就是原件。 */
(function () {
  const $id = (x) => document.getElementById(x);
  const F = { cust: 0, proj: null, area: '', type: '', q: '', dups: false, data: null, ov: null, open: {} };
  window.tdFiling = F;
  const EXT_ICON = (e) => /^(jpe?g|png|gif|webp|heic|svg|bmp)$/.test(e) ? '图' : /^(mp4|mov|avi|mkv)$/.test(e) ? '影' :
    /^pdf$/.test(e) ? 'PDF' : /^(xlsx?|xlsm|csv|ods)$/.test(e) ? 'XLS' : /^(docx?|rtf)$/.test(e) ? 'DOC' :
    /^(pptx?)$/.test(e) ? 'PPT' : /^(dwg|dxf|rvt|ifc)$/.test(e) ? 'CAD' : /^(zip|rar|7z)$/.test(e) ? 'ZIP' : (e || '?').toUpperCase().slice(0, 3);
  const dfmt = (d) => d && d.length === 8 ? d.slice(0, 4) + '-' + d.slice(4, 6) + '-' + d.slice(6) : '—';
  const gb = (n) => n > 1073741824 ? (n / 1073741824).toFixed(1) + ' GB' : fsize(n);

  function shell() {
    const pane = $id('docPaneFil');
    if (!pane || pane.dataset.ready) return;
    pane.dataset.ready = '1';
    pane.innerHTML =
      '<div class="fil-root" id="filRoot"></div>' +
      '<div class="fil-grid">' +
        '<aside class="panel fil-cust"><input type="search" class="input" id="filCustQ" placeholder="找客户…"><div class="fil-cust-list" id="filCustList"></div></aside>' +
        '<section class="panel fil-mid" id="filMid"><div class="fil-empty">从左边选一个客户</div></section>' +
        '<section class="panel fil-files" id="filFiles"><div class="fil-empty">选项目或抽屉，文件会列在这里</div></section>' +
      '</div>';
    $id('filCustQ').oninput = renderCustomers;
  }

  async function loadFiling() {
    shell();
    let d; try { d = await api('/api/filing'); } catch (e) { return showError(e); }
    F.ov = d;
    const n = d.customers.reduce((a, c) => a + (c.files || 0), 0);
    if ($id('filTabCount')) $id('filTabCount').textContent = n ? ' ' + fmt(n) : '';
    $id('filRoot').innerHTML = d.root_ok
      ? '<span class="fil-root-k">客户文件夹</span><code title="' + esc(d.root) + '">' + esc(d.root) + '</code><button class="link" id="filRootEdit">更改</button>' +
        '<span class="fil-root-hint">文件留在原处，软件只建目录；电脑和 NAS 上各填各的路径</span>'
      : '<span class="fil-root-k">客户文件夹</span><span class="due-t">' + (d.root ? '这台机器上找不到 ' + esc(d.root) : '还没设置') + '</span>' +
        '<button class="btn btn-primary btn-sm" id="filRootEdit">设置根目录</button><span class="fil-root-hint">就是放各大洲客户文件夹的那一层，如 D:\\资料\\多维\\DUOWEI 客户</span>';
    $id('filRootEdit').onclick = editRoot;
    if (d.root_ok) {
      $id('filRoot').insertAdjacentHTML('beforeend',
        '<span class="fil-root-sp"></span><input type="search" class="input fil-gq" id="filGQ" placeholder="搜文件内容：合同号、提单号、柜号、金额、关键词…">' +
        '<button class="link" id="filOffice">OnlyOffice…</button>');
      const g = $id('filGQ'); let tm;
      g.oninput = () => { clearTimeout(tm); tm = setTimeout(() => globalSearch(g.value.trim()), 350); };
      $id('filOffice').onclick = officeSettings;
      api('/api/filing/office').then((o) => { F.office = o; $id('filOffice').textContent = o.enabled ? 'OnlyOffice 已接入' : 'OnlyOffice：未接入'; }).catch(() => {});
    }
    renderCustomers();
    if (F.cust) selectCustomer(F.cust, true);
  }
  window.loadFiling = loadFiling;

  function renderCustomers() {
    const q = ($id('filCustQ').value || '').trim().toLowerCase();
    const list = (F.ov ? F.ov.customers : []).filter((c) => !q || c.company_name.toLowerCase().includes(q));
    const linked = list.filter((c) => c.folder), rest = list.filter((c) => !c.folder);
    const row = (c) => '<button class="fil-c' + (c.id === F.cust ? ' on' : '') + (c.folder ? '' : ' off') + '" data-fc="' + c.id + '">' +
      '<b>' + esc(c.company_name) + '</b><span>' + (c.folder ? fmt(c.files) + ' 个文件' + (c.projects ? ' · ' + c.projects + ' 个项目' : '') : '未关联文件夹') + '</span></button>';
    $id('filCustList').innerHTML = (linked.length ? linked.map(row).join('') : '') +
      (rest.length ? '<div class="fil-sep">未关联文件夹 · ' + rest.length + '</div>' + rest.slice(0, 200).map(row).join('') : '') ||
      '<div class="fil-empty">没有客户</div>';
    $id('filCustList').querySelectorAll('[data-fc]').forEach((b) => b.onclick = () => selectCustomer(+b.dataset.fc));
  }

  async function selectCustomer(id, keep) {
    if (!keep) { F.proj = null; F.area = ''; F.type = ''; F.q = ''; F.dups = false; F.mis = false; F.open = {}; }
    F.cust = id;
    renderCustomers();
    let d; try { d = await api('/api/filing/drawers?customer_id=' + id); } catch (e) { return showError(e); }
    F.data = d;
    if (d.unlinked) return renderLink(d.customer);
    kickExtract(id);
    renderMid();
    if (F.proj === null && !d.projects.length && d.general.files) { F.proj = 0; F.open[0] = true; }
    if (F.proj !== null) { renderMid(); loadFiles(); } else renderFilesHint();
  }

  /* ---------- 中栏：项目卡 + 抽屉 ---------- */
  function renderMid() {
    const d = F.data, cu = d.customer;
    const all = d.projects.concat([d.general]);
    const total = all.reduce((a, p) => a + p.files, 0), dups = all.reduce((a, p) => a + p.dups, 0), mis = all.reduce((a, p) => a + (p.misplaced || 0), 0);
    const card = (p) => {
      const on = F.proj === p.id, open = F.open[p.id];
      const areas = open ? '<div class="fil-areas">' + p.areas.map((a) =>
        '<div class="fil-area' + (on && F.area === a.key && !F.type ? ' on' : '') + (a.files ? '' : ' none') + '">' +
          '<button class="fil-area-h" data-fa="' + p.id + '|' + esc(a.key) + '"><span class="fil-area-k">' + esc(a.key) + '</span><span class="fil-area-l">' + esc(a.label) + '</span><b>' + (a.files || '') + '</b></button>' +
          (a.files ? '<div class="fil-types">' + a.types.map((t) =>
            '<button class="fil-t' + (on && F.area === a.key && F.type === t.code ? ' on' : '') + '" data-ft="' + p.id + '|' + esc(a.key) + '|' + esc(t.code) + '">' +
            '<span class="fil-code">' + esc(t.code) + '</span>' + esc(t.cn) + '<b>' + t.files + '</b></button>').join('') + '</div>' : '') +
        '</div>').join('') + '</div>' : '';
      return '<div class="fil-p' + (on ? ' on' : '') + (p.id ? '' : ' gen') + '">' +
        '<button class="fil-p-h" data-fp="' + p.id + '">' +
          '<span class="fil-no">' + (p.project_no ? esc(p.project_no) : '客户资料') + '</span>' +
          '<span class="fil-p-name">' + esc(p.id ? p.name : '不属于具体项目的：公司资料、证书、模板、保函…') + '</span>' +
          '<span class="fil-p-meta">' + fmt(p.files) + ' 个文件' + (p.last ? ' · 最近 ' + dfmt(p.last) : '') + (p.dups ? ' · <span class="due-t">' + p.dups + ' 个重复</span>' : '') + '</span>' +
          '<span class="fil-chev">' + (open ? '−' : '+') + '</span>' +
        '</button>' + (p.id ? '<button class="link fil-p-edit" data-fpe="' + p.id + '">编辑</button>' : '') + areas + '</div>';
    };
    $id('filMid').innerHTML =
      '<div class="fil-ch"><h3>' + esc(cu.company_name) + '</h3><div class="hint fil-path" title="' + esc(cu.folder) + '">' + esc(cu.folder.split('/').slice(-2).join(' / ')) + '</div>' +
      '<div class="fil-ch-act"><button class="btn btn-sm" id="filScan">重新扫描</button><button class="link" id="filRelink">换文件夹</button></div></div>' +
      '<div class="fil-stat">' + fmt(total) + ' 个文件 · ' + d.projects.length + ' 个项目' + (dups ? ' · <button class="link due-t" id="filDups">' + dups + ' 个重复副本</button>' : '') +
        (mis ? ' · <button class="link" id="filMis" title="按文件类型它属于另一个 4P1O 抽屉，但实际放在别的文件夹里">' + mis + ' 个不在对应文件夹</button>' : '') + '</div>' +
      '<div class="fil-extract hint" id="filExtract"></div>' +
      (d.projects.length ? '' : '<div class="fil-note">还没有项目。点「重新扫描」后，会按文件名里的项目标签建议项目编号。</div>') +
      '<div class="fil-ps">' + all.filter((p) => p.id || p.files).map(card).join('') + '</div>' +
      '<button class="btn btn-sm fil-newp" id="filNewP">＋ 新建项目编号</button>';
    const mid = $id('filMid');
    mid.querySelectorAll('[data-fp]').forEach((b) => b.onclick = () => {
      const id = +b.dataset.fp;
      const was = F.open[id];
      F.open = {};                                   // 一次只展开一个项目，少滚动
      F.open[id] = (F.proj === id && !F.area && !F.type) ? !was : true;
      F.proj = id; F.area = ''; F.type = ''; F.dups = false; F.mis = false; renderMid(); loadFiles();
    });
    mid.querySelectorAll('[data-fa]').forEach((b) => b.onclick = () => {
      const [p, a] = b.dataset.fa.split('|'); F.proj = +p; F.area = a; F.type = ''; F.dups = false; F.mis = false; renderMid(); loadFiles();
    });
    mid.querySelectorAll('[data-ft]').forEach((b) => b.onclick = () => {
      const [p, a, t] = b.dataset.ft.split('|'); F.proj = +p; F.area = a; F.type = t; F.dups = false; F.mis = false; renderMid(); loadFiles();
    });
    mid.querySelectorAll('[data-fpe]').forEach((b) => b.onclick = () => editProject(d.projects.find((p) => p.id === +b.dataset.fpe)));
    $id('filScan').onclick = scan;
    $id('filRelink').onclick = () => renderLink(cu);
    $id('filNewP').onclick = () => editProject(null);
    if ($id('filDups')) $id('filDups').onclick = () => { F.proj = null; F.area = ''; F.type = ''; F.mis = false; F.dups = true; renderMid(); loadFiles(); };
    if ($id('filMis')) $id('filMis').onclick = () => { F.proj = null; F.area = ''; F.type = ''; F.dups = false; F.mis = true; renderMid(); loadFiles(); };
  }

  function renderFilesHint() {
    $id('filFiles').innerHTML = '<div class="fil-empty">点一个项目，或展开后点抽屉里的文件类型</div>';
  }

  /* ---------- 右栏：文件 ---------- */
  async function loadFiles() {
    const qs = new URLSearchParams({ customer_id: F.cust });
    if (F.proj !== null && !F.dups && !F.mis) qs.set('project_id', F.proj);
    if (F.area) qs.set('area', F.area);
    if (F.type) qs.set('type', F.type);
    if (F.q) qs.set('q', F.q);
    if (F.dups) qs.set('dups', '1');
    if (F.mis) qs.set('misplaced', '1');
    let r; try { r = await api('/api/filing/files?' + qs); } catch (e) { return showError(e); }
    const d = F.data, p = F.proj === 0 ? d.general : d.projects.find((x) => x.id === F.proj);
    const ty = (F.ov.types || []).find((t) => t.code === F.type);
    const crumb = F.dups ? '重复副本' : F.mis ? '不在对应文件夹的' : [p ? (p.project_no || '客户资料') : '', F.area, ty ? ty.cn : ''].filter(Boolean).map(esc).join('<i>›</i>');
    const canUp = !F.dups && !F.mis && F.type && F.type !== 'OTH';
    $id('filFiles').innerHTML =
      '<div class="fil-fh"><div class="fil-crumb">' + crumb + '</div>' +
      '<input type="search" class="input fil-q" id="filQ" placeholder="在这里面搜…" value="' + esc(F.q) + '">' +
      (canUp ? '<label class="btn btn-primary btn-sm fil-up">放进这个抽屉<input type="file" id="filUp" multiple hidden></label>' : '') + '</div>' +
      '<div class="fil-meta hint">' + fmt(r.total) + ' 个' + (F.dups ? '：内容和另一份完全相同，可以考虑删掉' : F.mis ? '：按文件类型属于这个抽屉，但实际放在灰字写的文件夹里。软件里已经按类型归好，硬盘上没动' : '') + (canUp && p && p.project_no ? ' · 新放进来的文件按 ' + esc(p.project_no) + '_' + esc(F.type) + '_主题_版本_日期 命名' : '') + '</div>' +
      '<div class="fil-list">' + (r.items.length ? r.items.map(fileRow).join('') : '<div class="fil-empty">这里还没有文件</div>') + '</div>';
    const q = $id('filQ'); let t;
    q.oninput = () => { clearTimeout(t); t = setTimeout(() => { F.q = q.value.trim(); loadFiles().then(() => { const e = $id('filQ'); e.focus(); e.setSelectionRange(e.value.length, e.value.length); }); }, 300); };
    bindRows(r.items);
    if ($id('filUp')) $id('filUp').onchange = (e) => uploadInto(e.target.files, p);
  }
  function bindRows(items) {
    const box = $id('filFiles');
    box.querySelectorAll('[data-fmv]').forEach((b) => b.onclick = () => moveFile(items.find((x) => x.id === +b.dataset.fmv)));
    box.querySelectorAll('[data-fpv]').forEach((a) => a.onclick = (e) => {
      if (e.ctrlKey || e.metaKey || e.shiftKey) return;        // Ctrl+点击仍是新标签页打开原件
      e.preventDefault(); openPreview(+a.dataset.fpv);
    });
  }

  async function globalSearch(q) {
    F.gq = q;
    if (!q) { if (F.proj !== null || F.dups || F.mis) loadFiles(); else renderFilesHint(); return; }
    let r; try { r = await api('/api/filing/search?' + new URLSearchParams({ q, customer_id: F.cust || '' })); } catch (e) { return showError(e); }
    if (F.gq !== q) return;
    $id('filFiles').innerHTML = '<div class="fil-fh"><div class="fil-crumb">搜「' + esc(q) + '」' + (F.cust && F.data ? ' · ' + esc(F.data.customer.company_name) : ' · 全部客户') + '</div></div>' +
      '<div class="fil-meta hint">' + r.total + ' 个文件' + (q.length < 3 ? ' · 少于 3 个字时只按文件名和原文片段粗搜' : '') + ' · 还没读完的文件只能按文件名搜到</div>' +
      '<div class="fil-list">' + (r.items.length ? r.items.map(fileRow).join('') : '<div class="fil-empty">没找到。换个说法，或者等文件内容读完再搜</div>') + '</div>';
    bindRows(r.items);
  }

  let pollT = null;
  async function kickExtract(cid) {
    let st; try { st = await api('/api/filing/extract', { customer_id: cid }); } catch (e) { return; }
    showExtract(st);
  }
  function showExtract(st) {
    const el = $id('filExtract');
    clearTimeout(pollT);
    if (!el) return;
    if (st.running) {
      el.innerHTML = '<span class="fil-busy"></span>正在读文件内容 ' + fmt(st.done) + ' / ' + fmt(st.todo) + (st.current ? ' · ' + esc(st.current.slice(0, 36)) : '');
      pollT = setTimeout(async () => { try { showExtract(await api('/api/filing/extract/status')); } catch (e) { /* 下次再看 */ } }, 2000);
    } else {
      el.innerHTML = st.todo ? '文件内容已读完，可以按内容搜了' : '';
    }
  }

  /* ---------- 预览：点开从右侧滑出，左边看原件、右边是提取到的要素 ---------- */
  const LOCAL = ['127.0.0.1', 'localhost', '::1', '[::1]'].includes(location.hostname);
  async function openPreview(id) {
    let r; try { r = await api('/api/filing/info?id=' + id); } catch (e) { return showError(e); }
    if (!r.ok) return toast(r.message, true);
    const f = r.file, raw = '/api/filing/raw?id=' + f.id;
    const office = F.office && F.office.enabled && /^(docx?|xlsx?|xlsm|pptx?|odt|ods|odp|rtf|csv|txt|pdf)$/.test(f.ext);
    const sub = [f.project_no || '客户资料', f.doc_type + ' · ' + f.type_cn, dfmt(f.doc_date), f.rev, gb(f.size)].filter(Boolean).join(' · ');
    openDrawer(f.subject && f.named_ok ? f.subject.replace(/-/g, ' ') : f.name,
      '<div class="pv-head"><div class="hint">' + esc(sub) + '</div><div class="hint pv-path" title="' + esc(f.rel_path) + '">' + esc(f.rel_path.split('/').slice(-3).join(' / ')) + '</div>' +
      '<div class="pv-acts"><a class="btn btn-sm btn-primary" href="' + raw + '&inline=1" target="_blank" rel="noopener">打开原件</a>' +
      '<a class="btn btn-sm" href="' + raw + '" download>下载</a>' +
      (office ? '<a class="btn btn-sm" href="/office?id=' + f.id + '" target="_blank" rel="noopener">在 OnlyOffice 里' + (/^(docx|xlsx|pptx|odt|ods|odp|csv|txt)$/.test(f.ext) ? '编辑' : '查看') + '</a>' : '') +
      (LOCAL ? '<button class="btn btn-sm" data-pvl="0">用本机程序打开</button><button class="link" data-pvl="1">在文件夹中显示</button>' : '') +
      (f.doc_type === 'BL' ? '<button class="btn btn-sm" data-pvtrk>跟踪这票货</button>' : '') +
      '<button class="link" data-pvmv>改归属</button></div></div>' +
      '<div class="pv-grid"><div class="pv-main" id="pvMain"><div class="fil-empty">正在载入…</div></div><aside class="pv-side" id="pvSide"></aside></div>');
    $('drawer').classList.add('wide');
    const body = $('drawerBody');
    body.querySelectorAll('[data-pvl]').forEach((b) => b.onclick = async () => {
      const x = await api('/api/filing/open_local', { id: f.id, reveal: b.dataset.pvl === '1' }); toast(x.message, !x.ok);
    });
    body.querySelector('[data-pvmv]').onclick = () => moveFile(f);
    const trk = body.querySelector('[data-pvtrk]');
    if (trk) trk.onclick = async () => {
      trk.disabled = true; trk.textContent = '正在认提单…';
      const t = await api('/api/track/from_file', { file_id: f.id });
      toast(t.ok ? (t.created ? '已开始跟踪' : '这票已在跟踪，已补上新信息') + (t.missing && t.missing.length ? '，还缺' + t.missing.join('、') : '') : t.message, !t.ok);
      const tid = t.ok ? t.id : t.track_id;
      trk.textContent = tid ? '去地图上看' : '跟踪这票货'; trk.disabled = false;
      if (tid) trk.onclick = () => { closeDrawer(); if (window.tdShowShip) window.tdShowShip(tid); else go('dashboard'); };
    };
    renderSide(f);
    const main = $id('pvMain');
    if (f.preview === 'pdf') main.innerHTML = '<iframe class="pv-frame" src="' + raw + '&inline=1#view=FitH" title="预览"></iframe>';
    else if (f.preview === 'image') main.innerHTML = '<div class="pv-img"><img src="' + raw + '&inline=1" alt=""></div>';
    else if (f.preview === 'video') main.innerHTML = '<video class="pv-video" src="' + raw + '&inline=1" controls preload="metadata"></video>';
    else if (f.preview === 'audio') main.innerHTML = '<audio src="' + raw + '&inline=1" controls></audio>';
    else if (f.preview === 'office' || f.preview === 'text') {
      let p; try { p = await api('/api/filing/preview?id=' + f.id); } catch (e) { p = { ok: false, message: e.message }; }
      if (!main.isConnected) return;
      if (!p.ok) main.innerHTML = '<div class="fil-empty">' + esc(p.message) + '</div>';
      else if (p.text != null) main.innerHTML = '<pre class="pv-text">' + esc(p.text) + '</pre>';
      else {
        main.innerHTML = '<div class="pv-office">' + p.html + '</div>';
        main.querySelectorAll('[data-pvs]').forEach((b) => b.onclick = () => {
          main.querySelectorAll('[data-pvs]').forEach((x) => x.classList.toggle('on', x === b));
          main.querySelectorAll('[data-pvp]').forEach((x) => { x.hidden = x.dataset.pvp !== b.dataset.pvs; });
        });
      }
    } else {
      const why = f.preview === 'office_legacy' ? '旧版 Office 格式（.' + f.ext + '）不能在这里直接预览。' : (/^(dwg|dxf)$/.test(f.ext) ? 'CAD 图纸不能在浏览器里预览。' : '这种格式不能在浏览器里预览。');
      main.innerHTML = '<div class="fil-empty">' + why + (office && f.preview === 'office_legacy' ? '点上面「在 OnlyOffice 里查看」。' : LOCAL ? '点上面「用本机程序打开」。' : '下载后用对应软件打开。') + '</div>';
    }
  }

  function renderSide(f) {
    const side = $id('pvSide'); if (!side) return;
    const fields = f.fields || {};
    const keys = Object.keys(fields);
    const st = { ok: '', empty: '这份文件没有可读的文字（多半是扫描件或图片）。', too_big: '文件太大，没有读内容。', error: '内容读取失败（可能加密或损坏）。',
      pending: '还没读到这份文件，稍等后台读完。', unsupported: '这种格式不读内容。', missing: '文件找不到了。' }[f.text_status] || '';
    const ai = f.ai;
    side.innerHTML = '<h4>提取到的信息</h4>' +
      (keys.length ? keys.map((k) => '<div class="pv-f"><span>' + esc(k) + '</span><div>' + fields[k].map((v) => '<button class="pv-chip" data-copy="' + esc(v) + '" title="点一下复制">' + esc(v) + '</button>').join('') + '</div></div>').join('')
        : '<p class="hint">' + (st || '没找到合同号、金额、提单号这类要素。') + '</p>') +
      (f.dup_path ? '<p class="hint pv-dup">这是重复副本，原件在 ' + esc(f.dup_path.split('/').slice(-3).join(' / ')) + '</p>' : '') +
      '<h4>AI 读一遍</h4>' +
      (ai ? '<div class="pv-ai">' + ['summary', 'doc_kind', 'parties', 'amount', 'dates', 'numbers', 'todo'].filter((k) => ai[k]).map((k) =>
          '<div class="pv-f"><span>' + ({ summary: '概要', doc_kind: '类型', parties: '相关方', amount: '金额', dates: '日期', numbers: '编号', todo: '要跟进' })[k] + '</span><div>' + esc(String(ai[k])) + '</div></div>').join('') + '</div>' +
          '<button class="link" id="pvAi">重新读</button>'
        : (f.text_status === 'ok' ? '<p class="hint">让 DeepSeek 读这一份，说清楚这是什么文件、金额、日期和要跟进的事。只发这份文件的文字，结果存下来下次直接看。</p><button class="btn btn-sm" id="pvAi">让 AI 读这份文件</button>'
          : '<p class="hint">没有可读的文字，AI 也读不了。</p>'));
    side.querySelectorAll('[data-copy]').forEach((b) => b.onclick = () => { navigator.clipboard && navigator.clipboard.writeText(b.dataset.copy); toast('已复制 ' + b.dataset.copy); });
    const btn = $id('pvAi');
    if (btn) btn.onclick = async () => {
      btn.disabled = true; btn.textContent = '正在读…';
      let r; try { r = await api('/api/filing/ai_read', { id: f.id }); } catch (e) { r = { ok: false, message: e.message }; }
      if (!r.ok) { toast(r.message, true); btn.disabled = false; btn.textContent = '再试一次'; return; }
      renderSide(r.file);
    };
  }

  function officeSettings() {
    const o = F.office || {};
    $('drawerTitle').textContent = 'OnlyOffice（在浏览器里看、改 Word / Excel / PPT）';
    $('drawerBody').innerHTML = '<p class="hint">OnlyOffice Docs 是开源的 Office 三件套，装在极空间 NAS 的 Docker 里以后，任何设备打开文档中心都能直接看、改客户文件夹里的 Word、Excel、PPT，改完自动存回原文件（旧版本先备份到工作台的 data/office_versions）。部署步骤见 deploy/nas/极空间部署说明.md。</p>' +
      '<label class="field"><span>OnlyOffice 地址（浏览器能打开的）</span><input class="input" id="ooUrl" value="' + esc(o.url || '') + '" placeholder="http://192.168.1.20:8090"></label>' +
      '<label class="field"><span>密钥（和容器的 JWT_SECRET 一样）</span><input class="input" id="ooSecret" type="password" placeholder="' + (o.secret_set ? '已设置，不改就留空' : '') + '"></label>' +
      '<label class="field"><span>OnlyOffice 访问工作台的地址（同一个 compose 里填 http://workbench:8765）</span><input class="input" id="ooInt" value="' + esc(o.internal || '') + '" placeholder="http://workbench:8765"></label>';
    $('sheetOk').textContent = '保存';
    $('sheetOk').onclick = async () => {
      const r = await api('/api/filing/office', { url: $id('ooUrl').value, secret: $id('ooSecret').value, internal: $id('ooInt').value });
      toast(r.message, !r.ok); if (r.ok) { F.office = r; closeDrawer(); loadFiling(); }
    };
    openSheet();
  }

  function fileRow(f) {
    const sub = [f.rev, f.status === 'Signed' ? '已签署' : f.status === 'Draft' ? '草稿' : f.status === 'Final' ? '最终版' : f.status === 'Answered' ? '已答复' : ''].filter(Boolean).join(' · ');
    const where = f.folder.split('/').slice(-2).join(' / ');
    return '<div class="fil-f' + (f.dup_of ? ' dup' : '') + '">' +
      '<span class="fil-ext" data-e="' + esc(f.ext) + '">' + EXT_ICON(f.ext) + '</span>' +
      '<div class="fil-fn"><a href="/api/filing/raw?id=' + f.id + '&inline=1" data-fpv="' + f.id + '" title="' + esc(f.rel_path) + '">' + esc(f.subject && f.named_ok ? f.subject.replace(/-/g, ' ') : f.name) + '</a>' +
        '<span class="hint" title="' + esc(f.name) + '">' + esc(f.name) + '</span>' +
        (f.snippet ? '<span class="fil-snip">' + esc(f.snippet).replace(/\[\[/g, '<mark>').replace(/\]\]/g, '</mark>') + '</span>' : '') +
        '<span class="hint fil-where">' + esc((f.project_no ? f.project_no + ' · ' : '') + where) + (f.dup_of ? ' · 重复副本' : '') + '</span></div>' +
      '<span class="fil-code" title="' + esc(f.type_cn) + '">' + esc(f.doc_type) + '</span>' +
      '<span class="fil-d">' + dfmt(f.doc_date) + '<small>' + esc([sub, gb(f.size)].filter(Boolean).join(' · ')) + '</small></span>' +
      '<span class="fil-act"><a class="link" href="/api/filing/raw?id=' + f.id + '" download title="下载">下载</a><button class="link" data-fmv="' + f.id + '">改归属</button></span></div>';
  }

  /* ---------- 动作 ---------- */
  function editRoot() {
    $('drawerTitle').textContent = '客户文件夹根目录';
    $('drawerBody').innerHTML = '<p class="hint">填放各大洲客户文件夹的那一层。软件运行在哪台机器上，就填那台机器上的路径：电脑上一般是 <code>D:\\资料\\多维\\DUOWEI 客户</code>；装在极空间 NAS 上时，填同步到 NAS 的对应目录。文件不会被复制或移动。</p>' +
      '<label class="field"><span>路径</span><input class="input" id="filRootIn" value="' + esc((F.ov && F.ov.root) || '') + '" placeholder="D:\\资料\\多维\\DUOWEI 客户"></label>';
    $('sheetOk').textContent = '保存';
    $('sheetOk').onclick = async () => {
      const r = await api('/api/filing/root', { root: $id('filRootIn').value });
      toast(r.message, !r.ok); if (r.ok) { closeDrawer(); loadFiling(); }
    };
    openSheet();
  }

  async function renderLink(cu, rel) {
    rel = rel || '';
    let b; try { b = await api('/api/filing/browse?rel=' + encodeURIComponent(rel)); } catch (e) { return showError(e); }
    if (!b.ok) {
      $id('filMid').innerHTML = '<div class="fil-ch"><h3>' + esc(cu.company_name) + '</h3></div><div class="fil-note">' + esc(b.message) + '。先在上面设置客户文件夹根目录。</div>';
      return;
    }
    const parts = rel ? rel.split('/') : [];
    const crumb = '<button class="link" data-br="">根目录</button>' + parts.map((x, i) => '<i>›</i><button class="link" data-br="' + esc(parts.slice(0, i + 1).join('/')) + '">' + esc(x) + '</button>').join('');
    const guess = cu.company_name.toLowerCase().split(/\s+/)[0];
    $id('filMid').innerHTML = '<div class="fil-ch"><div><h3>' + esc(cu.company_name) + '</h3><div class="hint">找到这家客户在硬盘上的文件夹</div></div>' +
      (cu.folder ? '<button class="link" id="filBackMid">取消</button>' : '') + '</div>' +
      '<div class="fil-crumb fil-br">' + crumb + '</div>' +
      '<div class="fil-dirs">' + (b.dirs.length ? b.dirs.map((x) =>
        '<div class="fil-dir' + (x.name.toLowerCase().includes(guess) ? ' hit' : '') + '"><button class="link" data-br="' + esc(x.rel) + '">' + esc(x.name) + '</button>' +
        (x.client_like ? '<span class="fil-4p">4P1O</span><button class="btn btn-sm btn-primary" data-pick="' + esc(x.rel) + '">就是这个</button>' : '') + '</div>').join('')
        : '<div class="fil-empty">这一层没有文件夹</div>') + '</div>' +
      (rel ? '<button class="btn btn-sm" data-pick="' + esc(rel) + '">用当前这个文件夹</button>' : '');
    const mid = $id('filMid');
    mid.querySelectorAll('[data-br]').forEach((x) => x.onclick = () => renderLink(cu, x.dataset.br));
    mid.querySelectorAll('[data-pick]').forEach((x) => x.onclick = async () => {
      const r = await api('/api/filing/link', { customer_id: cu.id, folder: x.dataset.pick });
      toast(r.message, !r.ok); if (!r.ok) return;
      await loadFiling(); await selectCustomer(cu.id); scan();
    });
    if ($id('filBackMid')) $id('filBackMid').onclick = () => renderMid();
    $id('filFiles').innerHTML = '<div class="fil-empty">关联以后会自动扫描一遍，按项目和 4P1O 分好抽屉</div>';
  }

  async function scan() {
    const btn = $id('filScan'); if (btn) { btn.disabled = true; btn.textContent = '扫描中…'; }
    let r; try { r = await api('/api/filing/scan', { customer_id: F.cust }); } catch (e) { r = { ok: false, message: e.message }; }
    toast(r.message, !r.ok);
    await loadFiling();
    if (r.ok) kickExtract(F.cust);
    if (r.ok && r.tags && r.tags.some((t) => !t.projects.length && !t.general)) suggest(r.tags);
  }

  /* 扫描后：发现的项目标签 → 建议编号 */
  function suggest(tags) {
    const cu = F.data.customer;
    const rows = tags.filter((t) => !t.general).map((t) => Object.assign({ on: !t.projects.length, name: t.tag, split: [] }, t));
    const gen = tags.filter((t) => t.general);
    $('drawerTitle').textContent = '按项目标签建项目编号';
    const draw = () => {
      const cc = keepCC, cl = keepCL;
      const yearSeq = {}, no = (start) => {
        if (!/^[A-Z]{2}$/i.test(cc) || !/^[A-Z]{2,5}$/i.test(cl)) return '填好代码后显示';
        const y = (start || '').slice(0, 4) || new Date().getFullYear();
        yearSeq[y] = (yearSeq[y] || 0) + 1;
        return cc.toUpperCase() + '-' + y + '-' + cl.toUpperCase() + '-' + String(yearSeq[y]).padStart(3, '0');
      };
      const ordered = rows.slice().sort((a, b) => (a.start || '9').localeCompare(b.start || '9'));
      $('drawerBody').innerHTML =
        '<p class="hint">文件名里出现了下面这些项目标签。勾选的会各建一个项目，流水号按项目开始的先后排（开始日期取报价、成本、图纸、纪要这些业务文件最集中的那段）。同一标签下要拆成两个项目的，点「按文件夹拆分」。</p>' +
        '<div class="form-row"><label class="field"><span>国家代码（ISO 两位）</span><input class="input" id="sgCC" maxlength="2" value="' + esc(cc) + '" placeholder="SA"></label>' +
        '<label class="field"><span>客户代码（2–5 位字母）</span><input class="input" id="sgCL" maxlength="5" value="' + esc(cl) + '" placeholder="OBE"></label></div>' +
        '<div class="sg-list">' + ordered.map((t) => {
          const i = rows.indexOf(t);
          return '<div class="sg-row' + (t.projects.length ? ' done' : '') + '"><label class="sg-chk"><input type="checkbox" data-sgon="' + i + '"' + (t.on ? ' checked' : '') + (t.projects.length ? ' disabled' : '') + '>' +
            '<span class="fil-code">' + esc(t.tag) + '</span></label>' +
            '<input class="input" data-sgname="' + i + '" value="' + esc(t.name) + '">' +
            '<span class="hint">' + t.files + ' 个文件 · ' + dfmt(t.start) + ' 开始</span>' +
            '<span class="fil-no" data-sgno="' + i + '">' + (t.projects.length ? esc(t.projects.map((p) => p.project_no).join('、')) : t.on ? no(t.start) : '不建') + '</span>' +
            (t.projects.length ? '' : '<button class="link" data-sgsplit="' + i + '">按文件夹拆分</button>') +
            t.split.map((s, j) => '<div class="sg-split">路径里有 <input class="input" data-sgreq="' + i + '|' + j + '" value="' + esc(s.req) + '" placeholder="钢结构"> 的另建 <input class="input" data-sgsn="' + i + '|' + j + '" value="' + esc(s.name) + '" placeholder="项目名称"><span class="hint">编号按这部分文件的开始日期排</span></div>').join('') +
            '</div>';
        }).join('') + '</div>' +
        (rows.some((t) => t.split.length) ? '<p class="hint">拆出来的项目按它那部分文件的开始日期一起排流水号，建好后编号可能和上面预览的顺序不同。</p>' : '') +
        (gen.length ? '<p class="hint">' + gen.map((g) => '<span class="fil-code">' + esc(g.tag) + '</span>（' + g.files + ' 个）').join('') + ' 是客户层面的通用资料，放在「客户资料」里，不建项目。</p>' : '');
      const body = $('drawerBody');
      body.querySelectorAll('[data-sgon]').forEach((x) => x.onchange = () => { rows[+x.dataset.sgon].on = x.checked; keep(); draw(); });
      body.querySelectorAll('[data-sgname]').forEach((x) => x.oninput = () => { rows[+x.dataset.sgname].name = x.value; });
      body.querySelectorAll('[data-sgsplit]').forEach((x) => x.onclick = () => { keep(); rows[+x.dataset.sgsplit].split.push({ req: '', name: '' }); draw(); });
      body.querySelectorAll('[data-sgreq]').forEach((x) => x.oninput = () => { const [i, j] = x.dataset.sgreq.split('|'); rows[i].split[j].req = x.value; });
      body.querySelectorAll('[data-sgsn]').forEach((x) => x.oninput = () => { const [i, j] = x.dataset.sgsn.split('|'); rows[i].split[j].name = x.value; });
      ['sgCC', 'sgCL'].forEach((k) => $id(k).oninput = () => { keep(); renum(); });
    };
    const renum = () => {               // 只刷新预览编号，不重画输入框（否则正在输入的框会丢焦点）
      const cc = keepCC, cl = keepCL, ys = {};
      rows.slice().sort((a, b) => (a.start || '9').localeCompare(b.start || '9')).forEach((t) => {
        const el = $('drawerBody').querySelector('[data-sgno="' + rows.indexOf(t) + '"]');
        if (!el || t.projects.length) return;
        if (!t.on) { el.textContent = '不建'; return; }
        if (!/^[A-Z]{2}$/i.test(cc) || !/^[A-Z]{2,5}$/i.test(cl)) { el.textContent = '填好代码后显示'; return; }
        const y = (t.start || '').slice(0, 4) || new Date().getFullYear();
        ys[y] = (ys[y] || 0) + 1;
        el.textContent = cc.toUpperCase() + '-' + y + '-' + cl.toUpperCase() + '-' + String(ys[y]).padStart(3, '0') + (t.split.some((x) => x.req) ? ' 等' : '');
      });
    };
    let keepCC = cu.country_code || '', keepCL = cu.client_code || '';
    const keep = () => { if ($id('sgCC')) { keepCC = $id('sgCC').value; keepCL = $id('sgCL').value; } };
    draw();
    $('sheetOk').textContent = '建项目';
    $('sheetOk').onclick = async () => {
      keep();
      const items = [];
      rows.filter((t) => t.on && !t.projects.length).forEach((t) => {
        const words = t.split.filter((s) => s.req.trim());
        items.push({ tag: t.tag, name: t.name, start: t.start, path_keywords: '' });
        words.forEach((s) => items.push({ tag: t.tag, name: s.name || (t.name + ' · ' + s.req), path_require: s.req.trim() }));
      });
      if (!items.length) return toast('没有勾选要建的项目', true);
      const r = await api('/api/filing/projects_from_tags', { customer_id: F.cust, country_code: keepCC, client_code: keepCL, items });
      toast(r.message, !r.ok);
      if (r.ok) { closeDrawer(); F.proj = null; await loadFiling(); selectCustomer(F.cust); }
    };
    openSheet();
  }

  async function editProject(p) {
    const cu = F.data.customer;
    p = p || { id: 0, name: '', project_no: '', tags: '', path_require: '', path_keywords: '', product_scope: '' };
    $('drawerTitle').textContent = p.id ? '编辑项目 ' + (p.project_no || '') : '新建项目编号';
    $('drawerBody').innerHTML =
      '<label class="field"><span>项目名称</span><input class="input" id="fpName" value="' + esc(p.name) + '" placeholder="如 Jeddah Steel Building"></label>' +
      '<div class="form-row"><label class="field"><span>国家代码</span><input class="input" id="fpCC" maxlength="2" value="' + esc(cu.country_code || '') + '"></label>' +
      '<label class="field"><span>客户代码</span><input class="input" id="fpCL" maxlength="5" value="' + esc(cu.client_code || '') + '"></label>' +
      '<label class="field"><span>年份</span><input class="input" id="fpY" type="number" value="' + esc(p.year || new Date().getFullYear()) + '"></label></div>' +
      '<label class="field"><span>项目编号</span><input class="input" id="fpNo" value="' + esc(p.project_no || '') + '" placeholder="留空自动接下一个"></label>' +
      '<label class="field"><span>产品范围（产品代码，如 SS; RWP）</span><input class="input" id="fpScope" value="' + esc(p.product_scope || '') + '"></label>' +
      '<details class="fp-rules"' + (p.tags ? ' open' : '') + '><summary>怎么认出这个项目的文件</summary>' +
      '<label class="field"><span>文件名里的项目标签（逗号分隔，如 OGC-2L）</span><input class="input" id="fpTags" value="' + esc(p.tags || '') + '"></label>' +
      '<label class="field"><span>路径里必须有（用来从同一标签里拆出来，如 钢结构）</span><input class="input" id="fpReq" value="' + esc(p.path_require || '') + '"></label>' +
      '<label class="field"><span>路径关键词（文件名没标签时靠它认，如 2ND LINE）</span><input class="input" id="fpKw" value="' + esc(p.path_keywords || '') + '"></label></details>';
    const fill = async () => {
      if ($id('fpNo').value || p.id) return;
      const r = await api('/api/filing/next_no?' + new URLSearchParams({ country: $id('fpCC').value, client: $id('fpCL').value, year: $id('fpY').value }));
      $id('fpNo').placeholder = r.ok ? '将用 ' + r.project_no : '留空自动接下一个';
    };
    ['fpCC', 'fpCL', 'fpY'].forEach((k) => $id(k).onchange = fill); fill();
    $('sheetOk').textContent = '保存';
    $('sheetOk').onclick = async () => {
      const r = await api('/api/filing/project', { id: p.id, customer_id: F.cust, name: $id('fpName').value, project_no: $id('fpNo').value,
        country_code: $id('fpCC').value, client_code: $id('fpCL').value, year: $id('fpY').value, product_scope: $id('fpScope').value,
        tags: $id('fpTags').value, path_require: $id('fpReq').value, path_keywords: $id('fpKw').value });
      toast(r.message, !r.ok); if (r.ok) { closeDrawer(); await loadFiling(); selectCustomer(F.cust, true); }
    };
    openSheet();
  }

  function moveFile(f) {
    const d = F.data, types = F.ov.types;
    $('drawerTitle').textContent = '改归属';
    $('drawerBody').innerHTML = '<p class="hint">' + esc(f.name) + '</p>' +
      '<label class="field"><span>项目</span><select class="select" id="fmP"><option value="0">客户资料（不属于具体项目）</option>' +
      d.projects.map((p) => '<option value="' + p.id + '"' + (p.id === f.project_id ? ' selected' : '') + '>' + esc((p.project_no || '') + ' ' + p.name) + '</option>').join('') + '</select></label>' +
      '<label class="field"><span>文件类型</span><select class="select" id="fmT">' + types.map((t) => '<option value="' + t.code + '"' + (t.code === f.doc_type ? ' selected' : '') + '>' + t.code + ' · ' + esc(t.cn) + '</option>').join('') + '</select></label>' +
      '<label class="field"><span>大抽屉</span><select class="select" id="fmA">' + F.ov.areas.map((a) => '<option value="' + esc(a.key) + '"' + (a.key === f.area ? ' selected' : '') + '>' + esc(a.key + ' · ' + a.label) + '</option>').join('') + '</select></label>' +
      '<p class="hint">只改软件里的归类，硬盘上的文件不动。重新扫描也会保留你改的。</p>';
    $('sheetOk').textContent = '保存';
    $('sheetOk').onclick = async () => {
      const r = await api('/api/filing/file', { id: f.id, project_id: +$id('fmP').value, doc_type: $id('fmT').value, area: $id('fmA').value });
      toast(r.message, !r.ok); if (r.ok) { closeDrawer(); selectCustomer(F.cust, true); }
    };
    openSheet();
  }

  async function uploadInto(files, p) {
    let ok = 0, last = '';
    for (const f of Array.from(files || [])) {
      const b64 = await fileToBase64(f);
      const subject = f.name.replace(/\.[^.]+$/, '').replace(/^\d{8}[_-]?/, '');
      const r = await api('/api/filing/upload', { customer_id: F.cust, project_id: F.proj || 0, doc_type: F.type, subject, file_name: f.name, data_base64: b64 });
      if (r.ok) { ok++; last = r.message; } else toast(r.message, true);
      // v5.9 放进「提单」抽屉的，顺手开始跟踪这票货
      if (r.ok && r.id && r.doc_type === 'BL') {
        api('/api/track/from_file', { file_id: r.id }).then((t) => toast(t.ok ? '已开始跟踪这票货（客户地图 → 在途货）' + (t.missing && t.missing.length ? '，还缺' + t.missing.join('、') : '') : '提单已存好，但没认出船名港口：' + t.message, !t.ok)).catch(() => {});
      }
    }
    if (ok) toast(ok === 1 ? last : '已放进 ' + ok + ' 个文件');
    selectCustomer(F.cust, true);
  }

  const unwide = (fn) => function () { const d = document.getElementById('drawer'); if (d) d.classList.remove('wide'); return fn.apply(this, arguments); };
  openDrawer = unwide(openDrawer);
  openSheet = unwide(openSheet);

  /* 从合同、客户详情直接打开对应抽屉 */
  window.openFilingFor = async function (o) {
    go('documents'); setDocPane('fil', true);
    await loadFiling();
    const c = (F.ov.customers || []).find((x) => x.id === +o.customer_id);
    if (!c) return toast('这份合同没有关联客户', true);
    F.proj = o.project_id ? +o.project_id : null; F.area = o.area || ''; F.type = o.type || ''; F.open = {}; if (F.proj !== null) F.open[F.proj] = true;
    await selectCustomer(c.id, true);
    if (!c.folder) toast('这家客户还没关联客户文件夹，先在中间选一下');
  };
})();
