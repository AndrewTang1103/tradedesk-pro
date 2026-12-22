/* 回收站与可撤销删除的界面回归（jsdom）
   全程拦截网络：不读、不写任何真实数据。
   运行：node tests/ui_trash.js */

const { JSDOM, VirtualConsole } = require('jsdom');
const BASE = process.env.CRM_BASE || 'http://127.0.0.1:8765';

const errs = [];
const vc = new VirtualConsole();
vc.on('jsdomError', e => errs.push(String(e.message || e)));

const P = [], F = [];
const ck = (n, ok, x) => { (ok ? P : F).push(n);
  console.log((ok ? '  [OK]   ' : '  [FAIL] ') + n + (ok ? '' : '  → ' + JSON.stringify(x))); };

const FAKE = { ok: true, total: 2, server_time: '2026-11-15T21:30:00',
  kinds: [{ value: 'document', label: '文档' }],
  items: [
    { kind: 'document', kind_label: '文档', id: 7, name: 'OGC合同扫描件.pdf',
      detail: 'contract · 204800', deleted_at: '2026-11-15T21:20:00' },
    { kind: 'receipt', kind_label: '收款', id: 3, name: 'FT26300051385049',
      detail: '215483.69 · 2026-10-27', deleted_at: '2026-11-15T21:10:00' },
  ] };

(async () => {
  const posts = [];
  const dom = await JSDOM.fromURL(BASE + '/', {
    runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true,
    virtualConsole: vc,
    beforeParse(w) {
      w.matchMedia = q => ({ matches: false, media: q, addEventListener(){}, removeEventListener(){} });
      w.confirm = () => true; w.alert = () => {}; w.open = () => null;
      w.ResizeObserver = class { observe(){} unobserve(){} disconnect(){} };
      w.Element.prototype.scrollIntoView = function () {};
      // 拦截：GET /api/trash 返回假数据；POST /api/trash/* 只记录不执行
      w.fetch = (u, o) => {
        const url = String(u);
        const method = (o && o.method) || 'GET';
        if (method === 'POST' && url.indexOf('/api/trash') === 0) {
          posts.push({ url: url, body: JSON.parse((o && o.body) || '{}') });
          const act = url.split('/').pop();
          const msg = act === 'restore' ? '已恢复' : act === 'purge' ? '已彻底删除' : '已清空';
          return Promise.resolve(new Response(JSON.stringify({ ok: true, message: msg, restored: 3 }),
            { headers: { 'Content-Type': 'application/json' } }));
        }
        if (url.indexOf('/api/trash') === 0) {
          return Promise.resolve(new Response(JSON.stringify(FAKE),
            { headers: { 'Content-Type': 'application/json' } }));
        }
        return fetch(new URL(url, BASE).href, o);
      };
    },
  });
  const w = dom.window, d = w.document;
  await new Promise(r => w.addEventListener('load', r));
  const wait = ms => new Promise(r => setTimeout(r, ms));
  await wait(900);

  console.log('\n[1] 三页签结构');
  const tabs = [...d.querySelectorAll('.doc-tab')];
  ck('资料库有 3 个页签', tabs.length === 3, tabs.map(t => t.textContent.trim()));
  ck('第三个是回收站', /回收站/.test(tabs[2] ? tabs[2].textContent : ''));
  ck('回收站面板存在且默认隐藏',
    !!d.getElementById('docPaneTrash') && d.getElementById('docPaneTrash').hidden === true);

  console.log('\n[2] 切到回收站');
  d.querySelector('.nav-item[data-view="documents"]').click();
  await wait(700);
  tabs[2].click();
  await wait(500);
  ck('回收站面板显示', d.getElementById('docPaneTrash').hidden === false);
  ck('文档面板隐藏', d.getElementById('docPaneDoc').hidden === true);
  ck('页签选中态正确', tabs[2].classList.contains('on') && tabs[0].classList.contains('on') === false);
  ck('aria-selected 同步', tabs[2].getAttribute('aria-selected') === 'true');

  console.log('\n[3] 列表渲染');
  const rows = d.querySelectorAll('#trashTable tbody tr');
  ck('渲染两条记录', rows.length === 2, rows.length);
  ck('显示中文类型标签', /文档/.test(rows[0].textContent) && /收款/.test(rows[1].textContent),
    rows[0].textContent.trim());
  ck('显示删除时间', /2026-11-15/.test(rows[0].textContent), rows[0].textContent.trim());
  ck('两条都有恢复按钮', d.querySelectorAll('[data-trash-restore]').length === 2);
  ck('两条都有彻底删除按钮', d.querySelectorAll('[data-trash-purge]').length === 2);
  ck('页签计数更新', /2/.test(d.getElementById('trashTabCount').textContent),
    d.getElementById('trashTabCount').textContent);
  ck('顶部说明随条数变化', /2/.test(d.getElementById('trashMeta').textContent),
    d.getElementById('trashMeta').textContent);

  console.log('\n[4] 恢复');
  d.querySelector('[data-trash-restore="document:7"]').click();
  await wait(400);
  const r1 = posts.filter(x => x.url.indexOf('/restore') > 0).pop();
  ck('调用 restore 接口', !!r1, posts.map(x => x.url));
  ck('载荷带正确的 kind/id', r1 && r1.body.kind === 'document' && r1.body.id === 7, r1 && r1.body);

  console.log('\n[5] 彻底删除');
  d.querySelector('[data-trash-purge="receipt:3"]').click();
  await wait(400);
  const p1 = posts.filter(x => x.url.indexOf('/purge') > 0).pop();
  ck('调用 purge 接口', !!p1, posts.map(x => x.url));
  ck('载荷正确', p1 && p1.body.kind === 'receipt' && p1.body.id === 3, p1 && p1.body);

  console.log('\n[6] 清空与刷新按钮已绑定');
  ck('刷新按钮有处理函数', typeof d.getElementById('btnTrashRefresh').onclick === 'function');
  ck('清空按钮有处理函数', typeof d.getElementById('btnTrashEmpty').onclick === 'function');

  console.log('\n[7] 可撤销提示条');
  w.eval("undoToast('已移入回收站', {kind:'document', id:99})");
  await wait(200);
  const bar = d.getElementById('undoBar');
  ck('撤销条出现', !!bar && bar.classList.contains('show'), !!bar);
  ck('提示文案正确', /已移入回收站/.test(bar.textContent), bar.textContent.trim());
  ck('有撤销按钮', !!d.getElementById('undoBtn'));
  w.eval("document.getElementById('undoBtn').click()");
  await wait(400);
  const undoPost = posts.filter(x => x.url.indexOf('/restore') > 0).pop();
  ck('点撤销 → 调 restore', undoPost && undoPost.body.id === 99, undoPost && undoPost.body);
  ck('撤销后提示条收起', !bar.classList.contains('show') || bar.textContent === '',
    bar.className);

  console.log('\n[8] 删除不再弹二次确认');
  const src = await fetch(BASE + '/static/app.js').then(r => r.text());
  ck('文档删除不再用 confirm 拦', !/确定删除这个文档/.test(src));
  ck('批次/收款删除不再用 confirm 拦', !/确定删除这个批次|确定删除这条收款记录/.test(src));
  ck('删除后走 undoToast', /undoToast\('已移入回收站'/.test(src));

  console.log('\n[9] 运行时');
  ck('无脚本异常', errs.filter(e => !/Could not parse CSS/.test(e)).length === 0,
    errs.slice(0, 3));

  console.log('\n' + '='.repeat(50));
  console.log('通过 ' + P.length + ' 项，失败 ' + F.length + ' 项');
  if (F.length) console.log('失败：' + F.join('、'));
  process.exit(F.length ? 1 : 0);
})().catch(e => { console.error('异常：', e); process.exit(2); });
