/* 概览页客户分布 + webhook 反馈 + 自动解析开关的界面验证
   运行：node tests/ui_dashboard_geo.js */

const { JSDOM, VirtualConsole } = require('jsdom');
const BASE = process.env.CRM_BASE || 'http://127.0.0.1:8765';

const P = [], F = [];
const ck = (n, ok, x) => { (ok ? P : F).push(n);
  console.log((ok ? '  [OK]   ' : '  [FAIL] ') + n + (ok ? '' : '  → ' + JSON.stringify(x))); };

const errs = [];
const vc = new VirtualConsole();
vc.on('jsdomError', e => errs.push(String(e.message || e)));

(async () => {
  const dom = await JSDOM.fromURL(BASE + '/', {
    runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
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
  const wait = ms => new Promise(r => setTimeout(r, ms));
  await wait(2200);   // 首屏会自动拉一次分布

  console.log('\n[1] 概览页面板');
  ck('存在「全球客户分布」面板', !!d.getElementById('geoPanel'));
  ck('有地图/清单切换', !!d.getElementById('geoMode'));
  const meta = d.getElementById('geoMeta').textContent;
  ck('统计摘要已填充', /个国家/.test(meta), meta);

  console.log('\n[2] 未配置 Key 时退回国家清单');
  const box = d.getElementById('geoBox');
  const hasKey = /amap_key_set/.test('') || false;
  const noKeyTip = box.querySelector('.geo-nokey');
  const rows = box.querySelectorAll('.geo-row');
  const geo = await (await fetch(BASE + '/api/customer/geo')).json();
  const envNoMap = typeof w.URL.createObjectURL !== 'function';
  if (!geo.amap_key_set || envNoMap) {
    ck('给出降级说明（缺 Key 或环境不支持）', !!noKeyTip, box.textContent.slice(0, 80));
    ck('缺 Key 时给出设置入口',
      geo.amap_key_set || !!box.querySelector('[data-goto="settings"]'),
      geo.amap_key_set);
    ck('国家清单已渲染', rows.length >= 3, rows.length);
    ck('清单条数与接口一致', rows.length === (geo.items || []).length,
      { dom: rows.length, api: (geo.items || []).length });
    const first = rows[0];
    ck('每行显示国家与数量',
      /\d+/.test(first.textContent) && first.querySelector('.geo-c').textContent.length > 0,
      first.textContent.trim());
    ck('条形宽度按占比（首个最宽）',
      parseFloat((first.querySelector('.geo-bar i') || {}).style?.width || '0') >=
      parseFloat((rows[rows.length - 1].querySelector('.geo-bar i') || {}).style?.width || '0'),
      [first.querySelector('.geo-bar i').style.width,
       rows[rows.length - 1].querySelector('.geo-bar i').style.width]);
  } else {
    ck('已配置 Key：尝试渲染地图容器', !!box.querySelector('.geo-map'), box.textContent.slice(0, 60));
    ck('（有 Key 时不走清单分支）', true);
  }

  console.log('\n[3] 点国家跳到客户列表');
  const row = box.querySelector('.geo-row');
  const cname = row.dataset.geo;
  row.click();
  await wait(900);
  ck('切到客户视图', d.getElementById('view-customers').classList.contains('active'));
  const q = d.getElementById('fQuery');
  ck('搜索框带入国家名', q && q.value === cname, q && q.value);

  console.log('\n[4] 设置页：地图 Key 与解析开关');
  d.querySelector('.nav-item[data-view="settings"]').click();
  await wait(900);
  ck('有高德 Key 输入框', !!d.getElementById('sAmapKey'));
  ck('有安全密钥输入框', !!d.getElementById('sAmapSec'));
  ck('有保存按钮', typeof d.getElementById('btnSaveMap').onclick === 'function');
  ck('有「自动生成知识树」开关', !!d.getElementById('sAutoTree'));
  ck('有「文档解析用 AI」开关', !!d.getElementById('sTreeAi'));
  ck('自动解析默认开启', d.getElementById('sAutoTree').checked === true,
    d.getElementById('sAutoTree').checked);

  console.log('\n[5] 保存地图设置（原值回写，不改动真实配置）');
  const cfg0 = await (await fetch(BASE + '/api/settings')).json();
  const k0 = (cfg0.map || {}).amap_key || '';
  d.getElementById('sAmapKey').value = k0;
  d.getElementById('sAmapSec').value = (cfg0.map || {}).amap_security || '';
  d.getElementById('btnSaveMap').click();
  await wait(900);
  const toast = d.getElementById('toast');
  ck('保存有反馈', /show/.test(toast.className), toast.className);
  const cfg1 = await (await fetch(BASE + '/api/settings')).json();
  ck('配置没有被测试改坏', ((cfg1.map || {}).amap_key || '') === k0,
    { before: k0, after: (cfg1.map || {}).amap_key });

  console.log('\n[6] Webhook 推送的反馈');
  d.querySelector('.nav-item[data-view="todos"]').click();
  await wait(800);
  const st = d.getElementById('pushDigestState');
  ck('推送按钮下有状态行', !!st);
  d.getElementById('btnPushDigest').click();
  await wait(1400);
  ck('点后状态行给出原因', st.textContent.trim().length > 4, st.textContent.trim());
  ck('状态行标红（失败）或标绿（成功）',
    /is-err|is-ok/.test(st.className), st.className);

  console.log('\n[7] 运行时');
  ck('无脚本异常', errs.filter(e => !/Could not parse CSS/.test(e)).length === 0,
    errs.slice(0, 3));

  console.log('\n' + '='.repeat(50));
  console.log('通过 ' + P.length + ' 项，失败 ' + F.length + ' 项');
  if (F.length) console.log('失败：' + F.join('、'));
  process.exit(F.length ? 1 : 0);
})().catch(e => { console.error('异常：', e); process.exit(2); });
