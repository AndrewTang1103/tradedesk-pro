/* 勾选类交互回归测试（jsdom 加载真实页面）
   覆盖：列显隐 / 列顺序 / 行高 / 恢复默认 / 行勾选与全选 / 视图筛选 / 客户类型按钮
   前置：程序已启动（默认 http://127.0.0.1:8765），并安装 jsdom。
   运行：node tests/ui_toggle.js
   说明：只读页面与接口；勾选类操作写的是 localStorage，不改业务数据。 */

const { JSDOM, VirtualConsole } = require('jsdom');
const BASE = process.env.CRM_BASE || 'http://127.0.0.1:8765';

const errs = [];
const vc = new VirtualConsole();
vc.on('jsdomError', e => errs.push(String(e.message || e)));

const BOOT = w => {
  w.matchMedia = q => ({ matches: false, media: q, addEventListener(){}, removeEventListener(){} });
  w.confirm = () => true; w.alert = () => {}; w.open = () => null;
  w.ResizeObserver = class { observe(){} unobserve(){} disconnect(){} };
  w.Element.prototype.scrollIntoView = function () {};
  w.fetch = (u, o) => fetch(new URL(String(u), BASE).href, o);
};

async function open(view) {
  const dom = await JSDOM.fromURL(BASE + '/', {
    runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true,
    virtualConsole: vc, beforeParse: BOOT,
  });
  const w = dom.window, d = w.document;
  await new Promise(r => w.addEventListener('load', r));
  const wait = ms => new Promise(r => setTimeout(r, ms));
  await wait(800);
  if (view) { d.querySelector('.nav-item[data-view="' + view + '"]').click(); await wait(900); }
  return { w, d, wait };
}

const P = [], F = [];
const ck = (name, ok, extra) => {
  (ok ? P : F).push(name);
  console.log((ok ? '  [OK]   ' : '  [FAIL] ') + name + (ok ? '' : '  → ' + JSON.stringify(extra)));
};
const disp = (w, el) => (el ? w.getComputedStyle(el).display : '(missing)');

(async () => {
  /* ---------- 1. 列显隐：勾选/取消后立即生效 ---------- */
  console.log('\n[1] 列显隐');
  {
    const { w, d, wait } = await open('inquiries');
    const bar = d.querySelector('[data-grid-bar="inqTable"]');
    const box = i => bar.querySelector('[data-grid-col="inqTable"][data-i="' + i + '"]');
    const th = i => d.querySelector('#inqTable thead th[data-cidx="' + i + '"]');
    const tds = i => d.querySelectorAll('#inqTable tbody td[data-cidx="' + i + '"]');

    ck('工具条有列设置', !!bar.querySelector('.grid-pop'));
    ck('复选框数量 = 数据列数', bar.querySelectorAll('[data-grid-col]').length === 9,
      bar.querySelectorAll('[data-grid-col]').length);

    const before = disp(w, th(2));
    box(2).click();
    await wait(250);
    ck('取消勾选 → 表头立即隐藏', disp(w, th(2)) === 'none', disp(w, th(2)));
    ck('取消勾选 → 单元格同时隐藏', tds(2).length > 0 &&
      [...tds(2)].every(td => disp(w, td) === 'none'),
      [...tds(2)].slice(0, 2).map(x => disp(w, x)));
    ck('复选框仍是未勾选（状态不回弹）', box(2).checked === false, box(2).checked);
    ck('隐藏结果已落盘', /"hide":\[2\]/.test(w.localStorage.getItem('crm.grid.v1')),
      w.localStorage.getItem('crm.grid.v1'));

    box(2).click();
    await wait(250);
    ck('重新勾选 → 表头立即显示', disp(w, th(2)) === before, disp(w, th(2)));
    ck('重新勾选 → 单元格显示', [...tds(2)].every(td => disp(w, td) !== 'none'),
      [...tds(2)].slice(0, 2).map(x => disp(w, x)));

    // 连续隐藏三列，检查不会把列挤错位
    box(3).click(); box(4).click(); box(5).click();
    await wait(300);
    const hidden = d.querySelectorAll('#inqTable thead th.grid-hidden').length;
    ck('连续隐藏 3 列', hidden === 3, hidden);
    ck('已隐藏列不出现在固定列计算里',
      [...d.querySelectorAll('#inqTable thead th.grid-s1.grid-hidden')].length === 1 ||
      [...d.querySelectorAll('#inqTable thead th.grid-s1')].every(x => !x.classList.contains('grid-hidden')),
      d.querySelectorAll('#inqTable thead th.grid-s1').length);
  }

  /* ---------- 2. 最后一列不可取消 ---------- */
  console.log('\n[2] 至少保留一列');
  {
    const { w, d, wait } = await open('inquiries');
    const bar = d.querySelector('[data-grid-bar="inqTable"]');
    // 只留第 0 列
    for (let i = 1; i <= 8; i++) {
      const b = bar.querySelector('[data-grid-col="inqTable"][data-i="' + i + '"]');
      if (b && !b.disabled) { b.click(); await wait(60); }
    }
    await wait(250);
    const left = [...bar.querySelectorAll('[data-grid-col]')].filter(b => b.checked);
    ck('只剩 1 列可见', left.length === 1, left.length);
    ck('该列复选框被置灰（不可再取消）', left.length === 1 && left[0].disabled === true,
      left.length ? left[0].disabled : null);
    ck('表格仍至少有一列显示',
      d.querySelectorAll('#inqTable thead th:not(.grid-hidden):not([data-grid-selcol])').length >= 1,
      d.querySelectorAll('#inqTable thead th:not(.grid-hidden)').length);
  }

  /* ---------- 3. 恢复默认 / 全部显示：复选框与列同步 ---------- */
  console.log('\n[3] 恢复默认与全部显示');
  {
    const { w, d, wait } = await open('inquiries');
    const bar = d.querySelector('[data-grid-bar="inqTable"]');
    bar.querySelector('[data-grid-col="inqTable"][data-i="2"]').click();
    await wait(200);
    ck('先隐藏一列作为前提', d.querySelectorAll('#inqTable thead th.grid-hidden').length === 1);

    bar.querySelector('[data-grid-reset]').click();
    await wait(300);
    ck('恢复默认 → 列全部显示', d.querySelectorAll('#inqTable thead th.grid-hidden').length === 0,
      d.querySelectorAll('#inqTable thead th.grid-hidden').length);
    ck('恢复默认 → 复选框全部勾回',
      [...bar.querySelectorAll('[data-grid-col]')].every(b => b.checked),
      [...bar.querySelectorAll('[data-grid-col]')].map(b => b.checked).join(','));
    ck('恢复默认 → 隐藏记录被清空',
      /"hide":\[\]/.test(w.localStorage.getItem('crm.grid.v1') || '') ||
      !w.localStorage.getItem('crm.grid.v1'),
      w.localStorage.getItem('crm.grid.v1'));

    // 全部显示按钮
    bar.querySelector('[data-grid-col="inqTable"][data-i="1"]').click();
    bar.querySelector('[data-grid-col="inqTable"][data-i="2"]').click();
    await wait(250);
    bar.querySelector('[data-grid-allcol]').click();
    await wait(250);
    ck('全部显示 → 复选框全部勾上',
      [...bar.querySelectorAll('[data-grid-col]')].every(b => b.checked),
      [...bar.querySelectorAll('[data-grid-col]')].map(b => b.checked).join(','));
  }

  /* ---------- 4. 列顺序：表头与每行单元格同步重排 ---------- */
  console.log('\n[4] 列顺序');
  {
    const { w, d, wait } = await open('inquiries');
    const bar = d.querySelector('[data-grid-bar="inqTable"]');
    const head = () => [...d.querySelectorAll('#inqTable thead th[data-cidx]')]
      .map(x => x.dataset.cidx).join(',');
    const row = () => {
      const tr = d.querySelector('#inqTable tbody tr[data-inq]');
      return [...tr.querySelectorAll('td[data-cidx]')].map(x => x.dataset.cidx).join(',');
    };
    const h0 = head(), r0 = row();
    ck('初始表头与行顺序一致', h0 === r0, { h0, r0 });

    bar.querySelector('[data-grid-mv="inqTable"][data-i="2"][data-d="-1"]').click();
    await wait(300);
    const h1 = head(), r1 = row();
    ck('点 ↑ 后表头顺序变化', h1 !== h0, { h0, h1 });
    ck('点 ↑ 后行单元格同步跟随', h1 === r1, { h1, r1 });
    ck('是相邻两列互换（2 与 1）', h1.split(',')[1] === '2' && h1.split(',')[2] === '1', h1);

    d.querySelector('[data-grid-bar="inqTable"] [data-grid-mv="inqTable"][data-i="2"][data-d="1"]').click();
    await wait(300);
    ck('点 ↓ 后恢复原顺序', head() === h0, { h0, now: head() });
    ck('行顺序依旧与表头一致', head() === row(), { head: head(), row: row() });
  }

  /* ---------- 5. 行高（紧凑 / 标准 / 宽松） ---------- */
  console.log('\n[5] 行高三档');
  {
    const { w, d, wait } = await open('inquiries');
    const bar = d.querySelector('[data-grid-bar="inqTable"]');
    const t = d.getElementById('inqTable');
    const h = () => w.getComputedStyle(t.querySelector('tbody td')).height;

    bar.querySelector('[data-grid-dense="cozy"]').click();
    await wait(250);
    ck('宽松 → is-cozy 且高度 38', t.classList.contains('is-cozy') && h() === '38px', h());
    ck('宽松按钮为按下态',
      bar.querySelector('[data-grid-dense="cozy"]').getAttribute('aria-pressed') === 'true');

    bar.querySelector('[data-grid-dense="normal"]').click();
    await wait(250);
    ck('标准 → 无紧凑/宽松类', !t.classList.contains('is-compact') && !t.classList.contains('is-cozy'),
      t.className);

    bar.querySelector('[data-grid-dense="compact"]').click();
    await wait(250);
    ck('紧凑 → is-compact 且高度 26', t.classList.contains('is-compact') && h() === '26px', h());
    ck('行高落盘', /"dense":"compact"/.test(w.localStorage.getItem('crm.grid.v1') || ''),
      w.localStorage.getItem('crm.grid.v1'));
  }

  /* ---------- 6. 行勾选 / 全选 / 批量条 ---------- */
  console.log('\n[6] 行勾选与全选');
  {
    const { w, d, wait } = await open('inquiries');
    const first = d.querySelector('#inqTable [data-grid-sel]');
    ck('行首有勾选框', !!first);
    first.click();
    await wait(250);
    const bulk = d.getElementById('gridBulk');
    ck('勾选一行出现批量条', bulk && !bulk.hidden, bulk ? bulk.hidden : 'no bar');
    ck('批量条显示已选行数',
      bulk && /已选\s*1\s*行/.test(bulk.textContent.replace(/\s+/g, ' ')),
      bulk && bulk.textContent.trim());
    ck('该行高亮', first.closest('tr').classList.contains('grid-on'));

    const all = d.querySelector('#inqTable [data-grid-all]');
    all.click();
    await wait(300);
    const n = d.querySelectorAll('#inqTable [data-grid-sel]:checked').length;
    const total = d.querySelectorAll('#inqTable [data-grid-sel]').length;
    ck('全选勾上所有行', n === total && total > 0, { n, total });
    ck('全选框自身为按下态', all.checked === true && all.indeterminate === false);

    all.click();
    await wait(300);
    ck('再点全选 → 全部取消', d.querySelectorAll('#inqTable [data-grid-sel]:checked').length === 0);
    ck('全部取消后批量条收起', !d.getElementById('gridBulk'),
      !!d.getElementById('gridBulk'));
  }

  /* ---------- 7. 视图筛选复选框 ---------- */
  console.log('\n[7] 视图筛选');
  {
    const { w, d, wait } = await open('inquiries');
    w.__hit = 0;
    w.eval('window.__n=0; (function(){const o=window.loadInquiries; window.loadInquiries=function(){window.__n++; return o.apply(this,arguments);};})()');
    d.getElementById('fAtt').click();
    await wait(600);
    ck('「仅含附件」触发列表重载', w.eval('window.__n') > 0, w.eval('window.__n'));
  }
  {
    const { w, d, wait } = await open('maildigest');
    const before = d.querySelectorAll('#mdGroups .md-group').length;
    d.getElementById('mdReviewed').click();
    await wait(700);
    const after = d.querySelectorAll('#mdGroups .md-group').length;
    ck('「仅人工复核」刷新结果', before !== after || before === 0, { before, after });
  }
  {
    const { w, d, wait } = await open('payments');
    w.eval('window.__p=0; (function(){const o=window.renderPayProjects; window.renderPayProjects=function(){window.__p++; return o.apply(this,arguments);};})()');
    d.getElementById('payProjOnlyOpen').click();
    await wait(400);
    ck('「仅看未收」触发重算', w.eval('window.__p') > 0, w.eval('window.__p'));
  }

  /* ---------- 8. 客户类型按钮 ---------- */
  console.log('\n[8] 客户类型按钮');
  {
    const { w, d, wait } = await open('customers');
    d.querySelector('tr[data-cust]').click();
    await wait(800);
    const btns = [...d.querySelectorAll('#typePicker button[data-et]')];
    ck('四个类型按钮', btns.length === 4, btns.length);
    const pick = et => btns.find(b => b.dataset.et === et);
    pick('supplier').click();
    await wait(200);
    ck('选中态写到 aria-pressed', pick('supplier').getAttribute('aria-pressed') === 'true');
    ck('同一时刻只有一个是选中态',
      btns.filter(b => b.getAttribute('aria-pressed') === 'true').length === 1,
      btns.map(b => b.dataset.et + ':' + b.getAttribute('aria-pressed')));
    ck('隐藏字段同步为新值', d.getElementById('cTypeInput').value === 'supplier',
      d.getElementById('cTypeInput').value);
    ck('提示文案跟随变化', /供应商/.test(d.getElementById('typeHint').textContent),
      d.getElementById('typeHint').textContent);
  }

  /* ---------- 9. 运行时 ---------- */
  console.log('\n[9] 运行时');
  const real = errs.filter(e => !/Could not parse CSS/.test(e));
  ck('无脚本异常', real.length === 0, real.slice(0, 3));

  console.log('\n' + '='.repeat(52));
  console.log('通过 ' + P.length + ' 项，失败 ' + F.length + ' 项');
  if (F.length) console.log('失败：' + F.join('、'));
  process.exit(F.length ? 1 : 0);
})().catch(e => { console.error('异常：', e); process.exit(2); });
