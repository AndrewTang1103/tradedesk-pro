/* M5 界面验证：表格能力包（工具条 / 列设置 / 固定列 / 行高 / 键盘 / 多选批量）
   前置：程序已启动（http://127.0.0.1:8765），已安装 jsdom。
   运行：node tests/ui_grid.js
   说明：批量改状态等写操作被拦截在本地（不会真的改数据）。 */
const { JSDOM, VirtualConsole } = require('jsdom');
const BASE = 'http://127.0.0.1:8765';
const errs = [];
const calls = [];
const vc = new VirtualConsole();
vc.on('jsdomError', e => errs.push(String(e.message || e)));

(async () => {
  const dom = await JSDOM.fromURL(BASE + '/', {
    runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.matchMedia = q => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {} });
      w.confirm = () => true; w.alert = () => {}; w.open = () => null;
      w.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };
      w.Element.prototype.scrollIntoView = function () {};
      w.URL.createObjectURL = () => 'blob:mock';
      w.URL.revokeObjectURL = () => {};
      w.HTMLAnchorElement.prototype.click = function () { calls.push({ export: this.download }); };
      w.fetch = (u, o) => {
        const url = String(u);
        if (/\/api\/(inquiry\/update|customer\/stage|todo\/update)/.test(url)) {
          calls.push({ api: url, body: o && o.body ? JSON.parse(o.body) : null });
          return Promise.resolve({
            ok: true, status: 200,
            json: () => Promise.resolve({ ok: true, message: '已保存' }),
            text: () => Promise.resolve('{"ok":true}'),
          });
        }
        return fetch(new URL(url, BASE).href, o);
      };
    },
  });
  const w = dom.window, d = w.document;
  await new Promise(r => w.addEventListener('load', r));
  const wait = ms => new Promise(r => setTimeout(r, ms));
  await wait(900);

  const $ = id => d.getElementById(id);
  const P = [], F = [];
  const ck = (n, ok, x) => {
    (ok ? P : F).push(n);
    console.log((ok ? '  [OK]   ' : '  [FAIL] ') + n + (ok ? '' : '  -> ' + JSON.stringify(x)));
  };
  const table = () => $('inqTable');
  const rows = () => [...table().tBodies[0].rows].filter(tr => tr.hasAttribute('data-inq'));

  console.log('\n[1] 询盘表：工具条与勾选列');
  d.querySelector('.nav-item[data-view="inquiries"]').click();
  await wait(1100);
  ck('工具条已注入', !!d.querySelector('[data-grid-bar="inqTable"]'));
  ck('显示行数', /\d+ 行/.test(d.querySelector('.grid-count').textContent),
    d.querySelector('.grid-count').textContent);
  ck('行高三个档位', d.querySelectorAll('[data-grid-dense]').length === 3);
  ck('列设置入口存在', !!d.querySelector('.grid-pop > summary'));
  ck('勾选列已插入', !!table().tHead.rows[0].querySelector('th[data-grid-selcol]'));
  ck('每行都有勾选框', rows().length > 0 && rows().every(tr => !!tr.querySelector('[data-grid-sel]')));
  ck('固定列已标记', !!table().querySelector('th.grid-s1') && !!table().querySelector('td.grid-s1'));
  ck('勾选列贴左 0、数据列贴左 34',
    table().tHead.rows[0].querySelector('th[data-grid-selcol]').style.left === '0px' &&
    table().tHead.rows[0].querySelectorAll('th')[1].style.left === '34px',
    [table().tHead.rows[0].querySelectorAll('th')[0].style.left,
     table().tHead.rows[0].querySelectorAll('th')[1].style.left]);

  console.log('\n[2] 列设置：显示/隐藏');
  const cols = [...d.querySelectorAll('[data-grid-col="inqTable"]')];
  const headCount = table().tHead.rows[0].querySelectorAll('th[data-cidx]').length;
  ck('列出全部列', cols.length === headCount && cols.length >= 5, { cols: cols.length, headCount });
  const targetCol = cols[3];
  const colIdx = targetCol.dataset.i;
  targetCol.checked = false;
  targetCol.dispatchEvent(new w.Event('change', { bubbles: true }));
  await wait(250);
  const hidden = table().querySelectorAll('[data-cidx="' + colIdx + '"].grid-hidden');
  ck('该列被隐藏（表头+所有行）', hidden.length === rows().length + 1,
    { hidden: hidden.length, rows: rows().length });
  ck('写入了 localStorage', (JSON.parse(w.localStorage.getItem('crm.grid.v1') || '{}')
    .inquiries || {}).hide.includes(+colIdx));
  targetCol.checked = true;
  targetCol.dispatchEvent(new w.Event('change', { bubbles: true }));
  await wait(250);
  ck('重新勾选后恢复', table().querySelectorAll('[data-cidx="' + colIdx + '"].grid-hidden').length === 0);

  console.log('\n[3] 至少保留一列');
  const all = [...d.querySelectorAll('[data-grid-col="inqTable"]')];
  all.forEach(c => { c.checked = false; c.dispatchEvent(new w.Event('change', { bubbles: true })); });
  await wait(400);
  const visHeads = [...table().tHead.rows[0].querySelectorAll('th[data-cidx]')]
    .filter(th => !th.classList.contains('grid-hidden'));
  ck('最后一列被强制保留', visHeads.length >= 1, visHeads.length);
  d.querySelector('[data-grid-allcol="inqTable"]').click();
  await wait(300);
  ck('「全部显示」恢复所有列',
    table().querySelectorAll('th.grid-hidden').length === 0);

  console.log('\n[4] 列顺序');
  const firstLabel = () => (table().tHead.rows[0].querySelectorAll('th[data-cidx]')[0].dataset.cidx);
  const before = firstLabel();
  const colTwo = d.querySelector('[data-grid-mv="inqTable"][data-i="1"][data-d="-1"]');
  ck('有上移按钮', !!colTwo);
  if (colTwo) {
    colTwo.click();
    await wait(300);
    ck('第一列已变成原来的第二列', firstLabel() === '1', { before, after: firstLabel() });
    ck('行内单元格顺序同步',
      rows()[0].querySelectorAll('td[data-cidx]')[0].dataset.cidx === '1',
      rows()[0].querySelectorAll('td[data-cidx]')[0].dataset.cidx);
    d.querySelector('[data-grid-mv="inqTable"][data-i="1"][data-d="1"]').click();
    await wait(250);
  }

  console.log('\n[5] 行高密度');
  d.querySelector('[data-grid-dense="cozy"]').click();
  await wait(200);
  ck('宽松档生效', table().classList.contains('is-cozy'));
  ck('密度已持久化', (JSON.parse(w.localStorage.getItem('crm.grid.v1')).inquiries || {}).dense === 'cozy');
  d.querySelector('[data-grid-dense="compact"]').click();
  await wait(200);
  ck('紧凑档生效', table().classList.contains('is-compact') && !table().classList.contains('is-cozy'));
  ck('紧凑档按钮高亮', d.querySelector('[data-grid-dense="compact"]').classList.contains('on'));

  console.log('\n[6] 多选与批量条');
  const boxes = rows().slice(0, 2).map(tr => tr.querySelector('[data-grid-sel]'));
  boxes.forEach(b => { b.checked = true; b.dispatchEvent(new w.Event('change', { bubbles: true })); });
  await wait(250);
  const bar = d.getElementById('gridBulk');
  ck('批量条出现', !!bar);
  ck('显示已选 2 行', bar && /已选\s*2\s*行/.test(bar.textContent.replace(/\s+/g, ' ')),
    bar && bar.textContent);
  ck('行有选中态', rows()[0].classList.contains('grid-on'));
  ck('批量条含改状态下拉与导出', bar && !!bar.querySelector('[data-grid-bulk-sel]') &&
    /导出所选/.test(bar.textContent));

  console.log('\n[7] 批量改状态（拦截本地，不改真实数据）');
  calls.length = 0;
  const sel = bar.querySelector('[data-grid-bulk-sel]');
  sel.value = 'closed';
  sel.dispatchEvent(new w.Event('change', { bubbles: true }));
  await wait(900);
  const hits = calls.filter(c => c.api && /inquiry\/update/.test(c.api));
  ck('逐条调用了既有接口', hits.length === 2, hits.length);
  ck('载荷带 id 与 status',
    hits.every(c => c.body && c.body.status === 'closed' && typeof c.body.id === 'number'),
    hits.map(c => c.body));
  ck('完成后清空选择', !d.getElementById('gridBulk'));

  console.log('\n[8] 全选');
  const allBox = table().querySelector('[data-grid-all]');
  allBox.checked = true;
  allBox.dispatchEvent(new w.Event('change', { bubbles: true }));
  await wait(250);
  ck('全选勾上所有行',
    rows().every(tr => tr.querySelector('[data-grid-sel]').checked), rows().length);
  const gbTxt = ((d.getElementById('gridBulk') || {}).textContent || '').replace(/\s+/g, ' ');
  ck('全选后批量条显示全部行数',
    gbTxt.indexOf('已选 ' + rows().length + ' 行') >= 0, gbTxt);
  d.querySelector('[data-grid-bulk-clear]').click();
  await wait(250);
  ck('清除后批量条消失', !d.getElementById('gridBulk'));

  console.log('\n[9] 键盘导航');
  const tbody = table().tBodies[0];
  tbody.focus();
  await wait(120);
  const kd = (key) => {
    const ev = new w.KeyboardEvent('keydown', { key: key, bubbles: true });
    tbody.dispatchEvent(ev);
    return ev;
  };
  kd('ArrowDown');
  await wait(80);
  const f1 = table().querySelector('tr.grid-focus');
  ck('↓ 建起焦点行', !!f1, !!f1);
  kd('ArrowDown');
  await wait(80);
  const f2 = table().querySelector('tr.grid-focus');
  ck('↓ 移动到下一行', f2 && f1 && f2 !== f1, { f1: f1 && f1.rowIndex, f2: f2 && f2.rowIndex });
  kd('ArrowUp');
  await wait(80);
  ck('↑ 回到上一行', table().querySelector('tr.grid-focus') === f1);
  kd('End');
  await wait(80);
  ck('End 跳到最后一行',
    table().querySelector('tr.grid-focus').rowIndex === rows()[rows().length - 1].rowIndex);
  kd('Home');
  await wait(80);
  ck('Home 回到第一行', table().querySelector('tr.grid-focus') === rows()[0]);
  kd(' ');
  await wait(150);
  ck('空格勾选当前行', rows()[0].querySelector('[data-grid-sel]').checked);
  kd('Escape');
  await wait(200);
  ck('Esc 清空选择', !d.getElementById('gridBulk'));

  console.log('\n[10] 重绘后能力仍在（不重复注入）');
  w.eval('loadView("inquiries")');
  await wait(1200);
  ck('工具条仍只有一个', d.querySelectorAll('[data-grid-bar="inqTable"]').length === 1);
  ck('勾选列仍只有一列', table().tHead.rows[0].querySelectorAll('th[data-grid-selcol]').length === 1);
  ck('重绘后行仍带勾选框', rows().every(tr => !!tr.querySelector('[data-grid-sel]')));
  ck('密度设置仍在', table().classList.contains('is-compact'));

  console.log('\n[11] 不支持行标识的表：只给列设置');
  d.querySelector('.nav-item[data-view="documents"]').click();
  await wait(1000);
  const docBar = d.querySelector('[data-grid-bar="docTable"]');
  ck('文档表也有工具条', !!docBar);
  ck('文档表没有勾选列（避免误批量删除）',
    !$('docTable').tHead.rows[0].querySelector('th[data-grid-selcol]'),
    !!$('docTable').tHead.rows[0].querySelector('th[data-grid-selcol]'));

  console.log('\n[12] 运行时');
  const real = errs.filter(e => !/Could not parse CSS/.test(e));
  ck('无脚本异常', real.length === 0, real.slice(0, 3));

  console.log('\n' + '='.repeat(48));
  console.log('通过 ' + P.length + ' 项，失败 ' + F.length + ' 项');
  if (F.length) console.log('失败：' + F.join('、'));
  process.exit(F.length ? 1 : 0);
})().catch(e => { console.error('异常：', e); process.exit(2); });
