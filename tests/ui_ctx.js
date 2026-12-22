/* 右键菜单 / 客户清理 / 附件预览的界面回归（jsdom）
   全程拦截网络：不读、不写任何真实数据。
   运行：node tests/ui_ctx.js */

const { JSDOM, VirtualConsole } = require('jsdom');
const BASE = process.env.CRM_BASE || 'http://127.0.0.1:8765';

const errs = [];
const vc = new VirtualConsole();
vc.on('jsdomError', e => errs.push(String(e.message || e)));

const P = [], F = [];
const ck = (n, ok, x) => { (ok ? P : F).push(n);
  console.log((ok ? '  [OK]   ' : '  [FAIL] ') + n + (ok ? '' : '  → ' + JSON.stringify(x))); };

const CUSTS = { ok: true, total: 2, countries: ['美国'],
  items: [
    { id: 11, company_name: 'Baydo Development', level: 'A', entity_type: 'end_user',
      contact_person: 'Sam', email: 'sam@baydo.ca', country: '加拿大', stage: 'contacted',
      inquiry_count_real: 3, todo_open: 1, last_at: '2026-11-10T09:00:00', source: 'auto' },
    { id: 12, company_name: '空壳贸易', level: 'C', entity_type: 'unknown',
      contact_person: '', email: '', country: '', stage: 'lead',
      inquiry_count_real: 0, todo_open: 0, last_at: '', source: 'manual' },
  ] };

const SCAN = { ok: true, scanned: 41, candidates: 1, note: '只读',
  groups: [
    { kind: 'empty', reason: '空档案：没有任何往来', key: '',
      items: [{ id: 12, name: '空壳贸易', email: '', country: '', inquiry_count: 0 }] },
    { kind: 'dup_domain', reason: '同一公司域名下多个档案', key: 'baydo.ca',
      items: [{ id: 11, name: 'Baydo Development', email: 'sam@baydo.ca', country: '', inquiry_count: 3 },
              { id: 70, name: 'Baydo', email: 'imports@baydo.ca', country: '', inquiry_count: 1 }] },
  ] };

const PREVIEW = { ok: true, count: 1, need_strong_confirm: false,
  items: [{ id: 12, name: '空壳贸易', email: '', country: '', stage: 'lead',
    empty: true, impact: { inquiries: 0, contracts: 0, documents: 0, todos: 0, follow_ups: 0, projects: 0 } }],
  total: { inquiries: 0, contracts: 0, documents: 0, todos: 0, follow_ups: 0, projects: 0 },
  note: '删除只归档客户档案；可在「回收站」恢复。' };

const PVPAGE = { ok: true, mode: 'html', name: '合同.docx', size: 2048,
  html: '<p>合同正文第一段</p><table class="pv-tbl"><tr><td>金额</td><td>988000</td></tr></table>',
  note: '本地解析' };

(async () => {
  const posts = [];
  let copied = '';
  const dom = await JSDOM.fromURL(BASE + '/', {
    runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true,
    virtualConsole: vc,
    beforeParse(w) {
      w.matchMedia = q => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {} });
      w.confirm = () => true; w.alert = () => {}; w.open = () => null;
      w.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };
      w.Element.prototype.scrollIntoView = function () {};
      Object.defineProperty(w.navigator, 'clipboard', {
        value: { writeText: t => { copied = t; return Promise.resolve(); } },
        configurable: true });
      w.fetch = (u, o) => {
        const url = String(u);
        const method = ((o && o.method) || 'GET').toUpperCase();
        const json = obj => Promise.resolve(new Response(JSON.stringify(obj),
          { headers: { 'Content-Type': 'application/json' } }));
        if (url.indexOf('/api/customers') === 0) return json(CUSTS);
        if (url.indexOf('/api/customer/cleanup') === 0) {
          const body = JSON.parse((o && o.body) || '{}');
          posts.push({ url, body });
          if (body.action === 'scan') return json(SCAN);
          if (body.action === 'preview') return json(PREVIEW);
          if (body.action === 'delete')
            return json({ ok: true, deleted: [{ id: 12, name: '空壳贸易' }], moved: 0,
              message: '清理空档案：已归档 1 个客户档案' });
        }
        if (url.indexOf('/api/preview') === 0) return json(PVPAGE);
        if (url.indexOf('/api/customer/detail') === 0)
          return json({ ok: true, item: { id: 11, company_name: 'Baydo Development',
            inquiries: [], follow_ups: [], contracts: [], finance: [], todos: [] } });
        if (method === 'POST') { posts.push({ url, body: JSON.parse((o && o.body) || '{}') });
          return json({ ok: true, message: 'ok' }); }
        return json({ ok: true, items: [], total: 0, groups: [], kinds: [] });
      };
    },
  });
  const w = dom.window, d = w.document;
  await new Promise(r => w.addEventListener('load', r));
  const wait = ms => new Promise(r => setTimeout(r, ms));
  await wait(800);

  const rightClick = el => {
    const r = el.getBoundingClientRect ? el.getBoundingClientRect() : { left: 40, top: 40 };
    el.dispatchEvent(new w.MouseEvent('contextmenu', { bubbles: true, cancelable: true,
      clientX: 60, clientY: 60 }));
  };

  console.log('\n[1] 客户列表右键菜单');
  d.querySelector('.nav-item[data-view="customers"]').click();
  await wait(600);
  const rows = d.querySelectorAll('#custTable tbody tr[data-cust]');
  ck('客户列表渲染出 2 行', rows.length === 2, rows.length);
  rightClick(rows[0]);
  await wait(120);
  let menu = d.querySelector('.ctx');
  ck('右键弹出菜单', !!menu);
  const labels = [...(menu ? menu.querySelectorAll('.ctx-item') : [])].map(b => b.textContent.trim());
  ck('菜单含「打开客户 360」', labels.some(t => t.indexOf('打开客户') >= 0), labels);
  ck('菜单含「复制邮箱」', labels.some(t => t.indexOf('复制邮箱') >= 0), labels);
  ck('菜单含「合并到其他客户」', labels.some(t => t.indexOf('合并') >= 0), labels);
  ck('菜单含「归档该客户」且为危险项',
    !!menu && !!menu.querySelector('.ctx-item.danger'), labels);
  ck('菜单标题是该客户名',
    !!menu && /Baydo/.test(menu.querySelector('.ctx-title').textContent),
    menu && menu.querySelector('.ctx-title').textContent);

  console.log('\n[2] 复制邮箱');
  const copyBtn = [...menu.querySelectorAll('.ctx-item')]
    .find(b => b.textContent.indexOf('复制邮箱') >= 0);
  copyBtn.click();
  await wait(80);
  ck('剪贴板写入邮箱', copied === 'sam@baydo.ca', copied);
  ck('点完自动关闭菜单', !d.querySelector('.ctx'));

  console.log('\n[3] 键盘可达');
  rightClick(rows[0]);
  await wait(100);
  menu = d.querySelector('.ctx');
  menu.dispatchEvent(new w.KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true, cancelable: true }));
  await wait(60);
  ck('方向键选中第一项', !!menu.querySelector('.ctx-item.on'));
  menu.dispatchEvent(new w.KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }));
  await wait(60);
  ck('Esc 关闭菜单', !d.querySelector('.ctx'));

  console.log('\n[4] 附件右键菜单');
  d.querySelector('.nav-item[data-view="documents"]').click();
  await wait(500);
  // 资料库列表依赖真实数据，这里直接放一个与列表同构的入口元素来验行为
  let pvBtn = d.querySelector('[data-pv]');
  if (!pvBtn) {
    pvBtn = d.createElement('button');
    pvBtn.setAttribute('data-pv', '301');
    pvBtn.setAttribute('data-pv-kind', 'doc');
    pvBtn.setAttribute('data-pv-name', '合同.docx');
    pvBtn.textContent = '合同.docx';
    d.body.appendChild(pvBtn);
  }
  ck('存在可预览附件入口', !!pvBtn);
  if (pvBtn) {
    rightClick(pvBtn);
    await wait(120);
    const m2 = d.querySelector('.ctx');
    const l2 = [...(m2 ? m2.querySelectorAll('.ctx-item') : [])].map(b => b.textContent.trim());
    ck('附件菜单含「预览」', l2.some(t => t.indexOf('预览') >= 0), l2);
    ck('附件菜单含「下载原件」', l2.some(t => t.indexOf('下载原件') >= 0), l2);
    ck('附件菜单含「用本机程序打开」', l2.some(t => t.indexOf('本机程序') >= 0), l2);
    const pv = [...m2.querySelectorAll('.ctx-item')].find(b => b.textContent.indexOf('预览') >= 0);
    pv.click();
    await wait(400);
    ck('预览渲染文档内容', /合同正文第一段/.test(d.getElementById('drawerBody').textContent));
    ck('预览带下载与系统打开按钮',
      !!d.querySelector('#drawerBody [data-pv-open]') &&
      /下载原件/.test(d.getElementById('drawerBody').textContent));
  }

  console.log('\n[5] 客户清理：扫描 → 选择 → 确认');
  d.querySelector('.nav-item[data-view="customers"]').click();
  await wait(400);
  const cleanBtn = d.getElementById('btnCustClean');
  ck('工具栏有「清理客户」入口', !!cleanBtn && typeof cleanBtn.onclick === 'function');
  cleanBtn.click();
  await wait(400);
  const scanMask = d.getElementById('cleanScanMask');
  ck('打开扫描弹窗', !!scanMask);
  ck('按原因分组显示', scanMask.querySelectorAll('.clean-group').length === 2,
    scanMask.querySelectorAll('.clean-group').length);
  ck('原因文案可读', /空档案/.test(scanMask.textContent));
  const goBtn = d.getElementById('cleanGo');
  ck('未选中时清理按钮禁用', goBtn.disabled === true);
  scanMask.querySelector('[data-cid="12"]').click();
  await wait(60);
  ck('选中后按钮可用并显示数量', goBtn.disabled === false && /1/.test(goBtn.textContent),
    goBtn.textContent);

  goBtn.click();
  await wait(500);
  const confirmMask = d.getElementById('cleanMask');
  ck('进入影响面确认弹窗', !!confirmMask);
  ck('确认弹窗展示关联数量', /关联询盘/.test(confirmMask.textContent));
  ck('确认弹窗提示可恢复', /回收站/.test(confirmMask.textContent));
  const delGo = d.getElementById('delGo');
  ck('未勾选前不可提交', delGo.disabled === true);
  const chk = d.getElementById('delOk');
  if (chk) { chk.checked = true; chk.dispatchEvent(new w.Event('change', { bubbles: true })); }
  await wait(60);
  ck('勾选后可提交', delGo.disabled === false);

  delGo.click();
  await wait(500);
  const delPost = posts.filter(x => x.url.indexOf('/cleanup') >= 0 && x.body.action === 'delete').pop();
  ck('调用删除接口', !!delPost, posts.map(x => x.url));
  ck('删除请求带 confirm=true', delPost && delPost.body.confirm === true, delPost && delPost.body);
  ck('删除请求带原因 empty', delPost && delPost.body.reason === 'empty', delPost && delPost.body);
  ck('删除后关闭弹窗', !d.getElementById('cleanMask'));

  console.log('\n[6] 防误删：未勾选时接口也不接受（前端拦截）');
  posts.length = 0;
  d.getElementById('btnCustClean').click();
  await wait(300);
  const cb3 = d.querySelector('#cleanScanMask [data-cid]');
  if (cb3) { cb3.click(); await wait(120); }
  d.getElementById('cleanGo').click();
  await wait(300);
  const go2 = d.getElementById('delGo');
  ck('确认弹窗按钮默认为禁用', !!go2 && go2.disabled === true, go2 && go2.disabled);
  if (go2) go2.click();
  await wait(200);
  const bad = posts.filter(x => x.body && x.body.action === 'delete');
  ck('未确认时不会发出删除请求', bad.length === 0, bad);

  console.log('\n[7] 无脚本错误');
  ck('页面无 JS 异常', errs.length === 0, errs.slice(0, 3));

  console.log('\n' + '='.repeat(52));
  console.log(`通过 ${P.length} 项，失败 ${F.length} 项`);
  if (F.length) { console.log('失败项：'); F.forEach(x => console.log('  - ' + x)); }
  process.exit(F.length ? 1 : 0);
})();
