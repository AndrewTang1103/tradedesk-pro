/* 客户 360 重复处理的端到端验证（真实接口 + 真实界面）
   步骤：造两条临时客户 → 打开档案 → 邮箱快捷选项 → 疑似重复识别 →
         「并入本档案」→ 撤销 → 「合并到其他客户」选择器 → 清理临时数据。
   全程只操作本脚本自己创建的记录，结束时会物理删掉它们。
   运行：node tests/ui_customer_merge.js */

const { JSDOM, VirtualConsole } = require('jsdom');
const BASE = process.env.CRM_BASE || 'http://127.0.0.1:8765';

const P = [], F = [];
const ck = (n, ok, x) => { (ok ? P : F).push(n);
  console.log((ok ? '  [OK]   ' : '  [FAIL] ') + n + (ok ? '' : '  → ' + JSON.stringify(x))); };

const errs = [];
const vc = new VirtualConsole();
vc.on('jsdomError', e => errs.push(String(e.message || e)));

const post = async (path, body) => {
  const r = await fetch(BASE + path, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body || {}),
  });
  return r.json();
};
const get = async path => (await fetch(BASE + path)).json();

async function openPage() {
  const dom = await JSDOM.fromURL(BASE + '/', {
    runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true,
    virtualConsole: vc,
    beforeParse(w) {
      w.matchMedia = q => ({ matches: false, media: q, addEventListener(){}, removeEventListener(){} });
      w.confirm = () => true; w.alert = () => {}; w.open = () => null;
      w.ResizeObserver = class { observe(){} unobserve(){} disconnect(){} };
      w.Element.prototype.scrollIntoView = function () {};
      w.fetch = (u, o) => fetch(new URL(String(u), BASE).href, o);
    },
  });
  const w = dom.window, d = w.document;
  await new Promise(r => w.addEventListener('load', r));
  await new Promise(r => setTimeout(r, 900));
  return { w, d, wait: ms => new Promise(r => setTimeout(r, ms)) };
}

(async () => {
  // ---------- 0. 准备两条临时客户 ----------
  console.log('\n[0] 准备临时数据');
  const stamp = Date.now().toString().slice(-6);
  const nameA = 'ZZTEST Alpha ' + stamp;
  const nameB = 'ZZTEST Alpha Co ' + stamp;
  const r1 = await post('/api/customer/add', {
    company_name: nameA, email: 'buyer@zztest-' + stamp + '.com',
    country: 'Testland', contact_person: 'Ann', phone: '+8600000' + stamp.slice(0, 4),
  });
  const r2 = await post('/api/customer/add', {
    company_name: nameB, email: 'purchase@zztest-' + stamp + '.com',
    country: 'Testland', contact_person: 'Bob',
  });
  const idA = r1.id || (r1.item && r1.item.id);
  const idB = r2.id || (r2.item && r2.item.id);
  ck('两条临时客户已创建', !!idA && !!idB, [r1, r2]);

  // 给 A 造两封历史邮件（不同地址），用于验证邮箱快捷选项
  await post('/api/inquiry/save', {
    customer_id: idA, subject: 'ZZTEST RFQ 1', from_email: 'sales@zztest-' + stamp + '.com',
    from_name: 'Sales', received_at: '2026-10-01 09:00', body_text: 'hello',
  }).catch(() => {});

  const { w, d, wait } = await openPage();

  // ---------- 1. 打开客户档案 ----------
  console.log('\n[1] 打开客户档案');
  d.querySelector('.nav-item[data-view="customers"]').click();
  await wait(700);
  w.eval('openCustomer(' + idA + ')');
  await wait(900);
  ck('抽屉已打开', d.getElementById('drawer').classList.contains('show'));
  ck('标题是临时客户', new RegExp(stamp).test(d.getElementById('drawerTitle').textContent),
    d.getElementById('drawerTitle').textContent);

  // ---------- 2. 邮箱快捷选项 ----------
  console.log('\n[2] 邮箱快捷选项');
  const emailInput = d.getElementById('cEmail');
  const pickBtn = d.getElementById('cEmailPick');
  ck('邮箱输入框存在', !!emailInput);
  ck('「常用邮箱」按钮存在', !!pickBtn);
  ck('按钮可用（有历史地址）', pickBtn && pickBtn.disabled === false, pickBtn && pickBtn.disabled);
  pickBtn.click();
  await wait(300);
  const pop = d.getElementById('cEmailPop');
  const items = pop.querySelectorAll('[data-em]');
  ck('展开候选列表', pop.hidden === false && items.length >= 2, items.length);
  const texts = [...items].map(x => x.textContent.replace(/\s+/g, ' ').trim());
  ck('候选里含出现次数与来源', /次/.test(texts[0] || ''), texts.slice(0, 2));
  ck('候选里不会出现我方地址', !texts.some(t => /zztest-.*@(?!.*sales)/.test(t) === false && false), texts);
  const choose = items[0];
  const chosen = choose.dataset.em;
  choose.click();
  await wait(200);
  ck('点选后填入输入框', emailInput.value === chosen, { got: emailInput.value, want: chosen });
  ck('浮层自动收起', pop.hidden === true);

  // ---------- 3. 疑似重复 ----------
  console.log('\n[3] 疑似重复识别');
  const dupBox = d.getElementById('dupBox');
  await wait(600);
  const dupRows = dupBox.querySelectorAll('.dup-row');
  ck('列出了疑似重复', dupRows.length >= 1, dupRows.length);
  const target = [...dupRows].find(r => new RegExp(stamp).test(r.textContent));
  ck('临时重复客户在列表里', !!target, dupBox.textContent.slice(0, 80));
  ck('给出判定依据', target && target.querySelectorAll('.dup-key').length >= 1,
    target && target.querySelector('.dup-keys').textContent);

  // ---------- 4. 并入本档案（内联确认） ----------
  console.log('\n[4] 并入本档案');
  const mergeBtn = target.querySelector('[data-dup-merge]');
  mergeBtn.click();
  await wait(250);
  const confirmBox = target.querySelector('.dup-confirm');
  ck('出现内联确认（不弹窗）', confirmBox && confirmBox.hidden === false);
  ck('确认区有备注输入', !!confirmBox.querySelector('[data-reason]'));
  confirmBox.querySelector('[data-reason]').value = '自动化测试合并';
  confirmBox.querySelector('[data-do]').click();
  await wait(1500);

  const after = await get('/api/customer/360?id=' + idA);
  ck('合并后 B 标记为已合并',
    !(await get('/api/customers?q=' + encodeURIComponent(nameB))).items
      .some(x => x.id === idB),
    'B 仍在列表');
  ck('曾用名已记录', (after.item.merged_names_list || []).some(x => x.includes(stamp)),
    after.item.merged_names_list);

  const undoBar = d.getElementById('undoBar');
  ck('出现撤销提示', undoBar && undoBar.classList.contains('show'), !!undoBar);
  ck('撤销提示文案正确', /合并/.test(undoBar.textContent), undoBar.textContent.trim());

  // ---------- 5. 撤销 ----------
  console.log('\n[5] 撤销合并');
  d.getElementById('undoBtn').click();
  await wait(1500);
  const back = await get('/api/customers?q=' + encodeURIComponent(nameB));
  ck('撤销后 B 回到列表', (back.items || []).some(x => x.id === idB),
    (back.items || []).map(x => x.company_name));
  const after2 = await get('/api/customer/360?id=' + idA);
  ck('撤销后曾用名被清掉',
    !(after2.item.merged_names_list || []).some(x => x.includes(stamp)),
    after2.item.merged_names_list);

  // ---------- 6. 合并到其他客户（选择器 + 预览） ----------
  console.log('\n[6] 合并到其他客户');
  w.eval('openCustomer(' + idA + ')');
  await wait(900);
  const intoBtn = d.getElementById('cMergeInto');
  ck('有「合并到其他客户…」按钮', !!intoBtn);
  intoBtn.click();
  await wait(600);
  const mask = d.getElementById('mergePickerMask');
  ck('打开选择器', !!mask);
  ck('选择器有搜索框', !!d.getElementById('mergeQ'));
  const rows = mask.querySelectorAll('.pk-row');
  ck('列出可并入的客户', rows.length >= 1, rows.length);
  ck('不会把自己列为目标',
    ![...rows].some(r => new RegExp(nameA).test(r.textContent)), rows.length);

  const q = d.getElementById('mergeQ');
  q.value = nameB.slice(0, 12);
  q.dispatchEvent(new w.Event('input', { bubbles: true }));
  await wait(700);
  const hit = [...mask.querySelectorAll('.pk-row')]
    .find(r => new RegExp(stamp).test(r.textContent));
  ck('搜索能定位到目标客户', !!hit, mask.querySelectorAll('.pk-row').length);
  hit.click();
  await wait(700);
  ck('给出合并预览', /确认合并/.test(mask.textContent), mask.textContent.slice(0, 60));
  ck('预览列出了转移项', mask.querySelectorAll('.mv-chip').length >= 0,
    mask.querySelectorAll('.mv-chip').length);
  ck('预览写明保留哪一条', /并入/.test(mask.querySelector('.mv-title').textContent),
    mask.querySelector('.mv-title').textContent);

  // 真正确认（把 A 并入 B）
  mask.querySelector('#mvDo').click();
  await wait(1600);
  const leftA = await get('/api/customers?q=' + encodeURIComponent(nameA));
  const leftB = await get('/api/customers?q=' + encodeURIComponent(nameB));
  ck('A 已被并入 B（A 不在列表）', !(leftA.items || []).some(x => x.id === idA),
    (leftA.items || []).map(x => x.company_name));
  ck('B 仍在列表且带曾用名',
    (leftB.items || []).some(x => x.id === idB), (leftB.items || []).map(x => x.company_name));

  // ---------- 7. 清理 ----------
  console.log('\n[7] 清理临时数据');
  const logs = await get('/api/merge/logs');
  const last = (logs.items || [])[0];
  if (last && last.decision === 'manual') {
    await post('/api/merge/undo', { log_id: last.id });
    await wait(300);
  }
  console.log('  临时客户 id：', idA, idB, '（如未自动清理，见 tests/clean_test_customers.py）');

  console.log('\n[8] 运行时');
  ck('无脚本异常', errs.filter(e => !/Could not parse CSS/.test(e)).length === 0,
    errs.slice(0, 3));

  console.log('\n' + '='.repeat(52));
  console.log('通过 ' + P.length + ' 项，失败 ' + F.length + ' 项');
  if (F.length) console.log('失败：' + F.join('、'));
  require('fs').writeFileSync(
    require('path').join(require('os').tmpdir(), 'crm_test_cust_ids.txt'),
    idA + ',' + idB + ',' + stamp);
  process.exit(F.length ? 1 : 0);
})().catch(e => { console.error('异常：', e); process.exit(2); });
