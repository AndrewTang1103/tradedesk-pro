/* M6 界面验证：全局命令面板（Ctrl+K）+ 待办提醒铃铛
   前置：程序已启动（http://127.0.0.1:8765），已安装 jsdom。
   运行：node tests/ui_cmdk.js
   说明：只读页面与接口；命令执行只做「跳转/打开」，不写入数据。 */
const { JSDOM, VirtualConsole } = require('jsdom');
const BASE = 'http://127.0.0.1:8765';
const errs = [];
const vc = new VirtualConsole();
vc.on('jsdomError', e => errs.push(String(e.message || e)));

(async () => {
  // 先取服务端的真实待办数，用于核对徽标
  const openList = await (await fetch(BASE + '/api/todos?status=open')).json();
  const stats = await (await fetch(BASE + '/api/todo/stats')).json();
  const d0 = new Date();
  const pad = n => (n < 10 ? '0' + n : '' + n);
  const today = d0.getFullYear() + '-' + pad(d0.getMonth() + 1) + '-' + pad(d0.getDate());
  const todayN = (openList.items || []).filter(x => x.due_date === today).length;
  const expectBadge = (+stats.overdue || 0) + todayN;

  const dom = await JSDOM.fromURL(BASE + '/', {
    runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.matchMedia = q => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {} });
      w.confirm = () => true; w.alert = () => {}; w.open = () => null;
      w.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };
      w.Element.prototype.scrollIntoView = function () {};
      w.fetch = (u, o) => fetch(new URL(String(u), BASE).href, o);
    },
  });
  const w = dom.window, d = w.document;
  await new Promise(r => w.addEventListener('load', r));
  const wait = ms => new Promise(r => setTimeout(r, ms));
  await wait(1200);

  const $ = id => d.getElementById(id);
  const P = [], F = [];
  const ck = (n, ok, x) => {
    (ok ? P : F).push(n);
    console.log((ok ? '  [OK]   ' : '  [FAIL] ') + n + (ok ? '' : '  -> ' + JSON.stringify(x)));
  };
  const key = (k, opt) => {
    const ev = new w.KeyboardEvent('keydown',
      Object.assign({ key: k, bubbles: true, cancelable: true }, opt || {}));
    d.dispatchEvent(ev);
    return ev;
  };
  const cmdkOpenNow = () => {
    const el = $('cmdk');
    return !!el && el.hidden === false;
  };

  console.log('\n[1] 打开与关闭');
  ck('初始不显示面板', !cmdkOpenNow(), !!$('cmdk'));
  const ev = key('k', { ctrlKey: true });
  await wait(150);
  ck('Ctrl+K 被面板接管', ev.defaultPrevented === true);
  ck('面板已打开', cmdkOpenNow());
  ck('输入框自动聚焦', d.activeElement && d.activeElement.id === 'cmdkInput',
    d.activeElement && d.activeElement.id);
  ck('有遮罩', !!d.querySelector('#cmdk .cmdk-mask'));

  console.log('\n[2] 默认列表：操作 + 跳转');
  const groups = [...d.querySelectorAll('#cmdkList .cmdk-g')].map(g => g.textContent);
  ck('出现分组标题', groups.length >= 2, groups);
  ck('含「操作」「跳转」', groups.indexOf('操作') >= 0 && groups.indexOf('跳转') >= 0, groups);
  const items = d.querySelectorAll('#cmdkList .cmdk-item');
  ck('条目数 >= 15', items.length >= 15, items.length);
  ck('默认选中第一项', d.querySelectorAll('#cmdkList .cmdk-item.on').length === 1);
  ck('底部统计有项数', /\d+ 项/.test($('cmdkStat').textContent), $('cmdkStat').textContent);

  console.log('\n[3] 键盘上下 + Esc');
  const firstIdx = d.querySelector('#cmdkList .cmdk-item.on').dataset.cmdkI;
  key('ArrowDown');
  await wait(80);
  const secondIdx = d.querySelector('#cmdkList .cmdk-item.on').dataset.cmdkI;
  ck('↓ 选中项后移', +secondIdx === +firstIdx + 1, { firstIdx, secondIdx });
  key('ArrowUp');
  await wait(80);
  ck('↑ 回到上一项',
    d.querySelector('#cmdkList .cmdk-item.on').dataset.cmdkI === firstIdx);
  key('Escape');
  await wait(120);
  ck('Esc 关闭面板', !cmdkOpenNow());

  console.log('\n[4] 搜「客户」：本地 + 远端');
  key('k', { ctrlKey: true });
  await wait(120);
  const custList = await (await fetch(BASE + '/api/customers')).json();
  const custName = ((custList.items || [])[0] || {}).company_name || '';
  const kw = custName.slice(0, Math.min(4, custName.length)) || '客户';
  const input = $('cmdkInput');
  input.value = kw;
  input.dispatchEvent(new w.Event('input', { bubbles: true }));
  await wait(600);
  const txt = $('cmdkList').textContent;
  ck('输入 ' + kw + ' 有结果', d.querySelectorAll('#cmdkList .cmdk-item').length > 0,
    d.querySelectorAll('#cmdkList .cmdk-item').length);
  ck('远端搜索结果出现（客户分组）',
    [...d.querySelectorAll('#cmdkList .cmdk-g')].some(g => g.textContent === '客户'),
    [...d.querySelectorAll('#cmdkList .cmdk-g')].map(g => g.textContent));
  ck('关键词被高亮', !!d.querySelector('#cmdkList mark'), !!d.querySelector('#cmdkList mark'));

  console.log('\n[5] Enter 执行跳转');
  // 清空输入回到默认列表，再找「跳转 → 客户」
  input.value = '';
  input.dispatchEvent(new w.Event('input', { bubbles: true }));
  await wait(300);
  const pos = w.eval('S.cmdk.items.findIndex(x => x.id === "nav-customers")');
  const target = pos >= 0 ? d.querySelector('#cmdkList [data-cmdk-i="' + pos + '"]') : null;
  ck('找到「跳转到客户」条目', !!target,
    { pos, total: d.querySelectorAll('#cmdkList .cmdk-item').length });
  if (target) {
    target.click();
    await wait(500);
    ck('执行后关闭面板', !cmdkOpenNow());
    ck('视图切到客户', $('view-customers').classList.contains('active'));
    const rec = JSON.parse(w.localStorage.getItem('crm.cmdk.recent') || '[]');
    ck('写入最近使用', rec.indexOf('nav-customers') >= 0, rec);
  }

  console.log('\n[6] 无结果时的兜底');
  key('k', { ctrlKey: true });
  await wait(120);
  $('cmdkInput').value = 'zzz-不存在的东西-zzz';
  $('cmdkInput').dispatchEvent(new w.Event('input', { bubbles: true }));
  await wait(600);
  ck('显示空态提示', /没有匹配/.test($('cmdkList').textContent),
    $('cmdkList').textContent.slice(0, 40));
  key('Escape');
  await wait(100);

  console.log('\n[7] 点击遮罩关闭 / 「/」唤起');
  key('k', { ctrlKey: true });
  await wait(120);
  d.querySelector('#cmdk .cmdk-mask').click();
  await wait(120);
  ck('点遮罩关闭', !cmdkOpenNow());
  const slash = key('/');
  await wait(120);
  ck('「/」也能唤起', cmdkOpenNow() && slash.defaultPrevented);
  key('Escape');
  await wait(100);

  console.log('\n[8] 待办铃铛');
  ck('铃铛已注入顶栏', !!$('bellBtn'));
  const badge = $('bellBadge');
  ck('徽标数字 = 逾期 + 今日到期',
    badge && (badge.hidden ? expectBadge === 0 : String(expectBadge) === badge.textContent),
    { badge: badge && badge.textContent, hidden: badge && badge.hidden, expectBadge });
  ck('逾期时用异常色', expectBadge === 0 || badge.classList.contains('danger') ||
    badge.classList.contains('warn'), badge && badge.className);

  $('bellBtn').click();
  await wait(400);
  ck('点击展开弹层', $('bellPop').hidden === false);
  ck('弹层列出待办条目', d.querySelectorAll('#bellList [data-bell-todo]').length > 0,
    d.querySelectorAll('#bellList [data-bell-todo]').length);
  ck('条目带逾期/今日/日期标签',
    !!d.querySelector('#bellList .tag'), d.querySelector('#bellList .tag') &&
    d.querySelector('#bellList .tag').textContent);
  ck('弹层有「查看全部待办」', !!$('bellAll'));

  console.log('\n[9] 从铃铛打开待办');
  const row = d.querySelector('#bellList [data-bell-todo]');
  const todoId = row && row.dataset.bellTodo;
  row.click();
  await wait(700);
  ck('弹层关闭', $('bellPop').hidden === true);
  ck('视图切到待办', $('view-todos').classList.contains('active'));
  ck('目标待办抽屉已打开', $('drawer').classList.contains('show'),
    $('drawer').className);
  ck('抽屉标题含待办', /待办/.test($('drawerTitle').textContent),
    $('drawerTitle').textContent);

  console.log('\n[10] 运行时');
  const real = errs.filter(e => !/Could not parse CSS/.test(e));
  ck('无脚本异常', real.length === 0, real.slice(0, 3));

  console.log('\n' + '='.repeat(48));
  console.log('通过 ' + P.length + ' 项，失败 ' + F.length + ' 项');
  if (F.length) console.log('失败：' + F.join('、'));
  process.exit(F.length ? 1 : 0);
})().catch(e => { console.error('异常：', e); process.exit(2); });
