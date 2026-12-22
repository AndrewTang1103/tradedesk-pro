/* 界面冒烟测试：用 jsdom 加载真实页面与脚本，验证 AI 收款面板的渲染与交互。
   前置：程序已启动（默认 http://127.0.0.1:8765），并安装了 jsdom：
     npm i jsdom
   运行：
     node tests/ui_ai_panel.js
   说明：只读页面与接口，不会写入任何业务数据。 */
const { JSDOM, VirtualConsole } = require('jsdom');

const BASE = 'http://127.0.0.1:8765';
const errors = [];
const vc = new VirtualConsole();
vc.on('jsdomError', e => errors.push('jsdomError: ' + (e.message || e)));
vc.on('error', (...a) => errors.push('console.error: ' + a.join(' ')));

const PASS = [], FAIL = [];
const check = (name, cond, detail) => {
  (cond ? PASS : FAIL).push(name);
  console.log((cond ? '  [OK]   ' : '  [FAIL] ') + name + (cond ? '' : '  → ' + JSON.stringify(detail)));
};

(async () => {
  const dom = await JSDOM.fromURL(BASE + '/', {
    runScripts: 'dangerously',
    resources: 'usable',
    pretendToBeVisual: true,
    virtualConsole: vc,
    beforeParse(win) {
      win.matchMedia = () => ({ matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} });
      win.confirm = () => true;
      win.alert = () => {};
      win.open = () => null;
      win.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };
      win.IntersectionObserver = class { observe() {} unobserve() {} disconnect() {} };
      win.Element.prototype.scrollIntoView = function () {};
      win.HTMLElement.prototype.scrollIntoView = function () {};
      win.fetch = (url, opt) => fetch(new URL(String(url), BASE).href, opt);
      win.setInterval = () => 0;
      win.setTimeout = (fn, t) => 0;
    },
  });
  const win = dom.window;
  const doc = win.document;
  const wait = ms => new Promise(r => setTimeout(r, ms));

  await new Promise(res => win.addEventListener('load', res));
  await wait(600);

  console.log('\n[1] 基础加载');
  check('页面标题正确', /InquiryCRM/.test(doc.title), doc.title);
  check('收付款视图存在', !!doc.getElementById('view-payments'));
  check('AI 面板存在', !!doc.getElementById('aiPanel'));
  check('AI 拖放区存在', !!doc.getElementById('aiDrop'));

  console.log('\n[2] 切换到收付款页');
  const navBtn = doc.querySelector('.nav-item[data-view="payments"]');
  navBtn.click();
  await wait(900);
  check('视图已激活', doc.getElementById('view-payments').classList.contains('active'));
  check('项目概览有行', doc.querySelectorAll('#payProjTable tbody tr[data-payproj]').length > 0,
    doc.querySelectorAll('#payProjTable tbody tr[data-payproj]').length);
  check('KPI 已渲染', doc.querySelectorAll('#payKpis .pay-kpi').length >= 4,
    doc.querySelectorAll('#payKpis .pay-kpi').length);
  check('引擎标签有文案', (doc.getElementById('aiEngineTag').textContent || '').length > 0,
    doc.getElementById('aiEngineTag').textContent);

  console.log('\n[3] 渲染识别结果（构造数据）');
  const fake = {
    ok: true, import_id: 99, file_name: '银行流水_202611.xlsx',
    tables: 2, skipped_total: 3,
    rows: [
      { rid: '1-4', line: 4, date: '2026-10-27', amount: 215483.69, currency: 'USD', type: 'B/L payment',
        batch_no: 1, bank_ref: 'FT26300051385049', payer: 'OBEIKAN', remark: '5% retention',
        confidence: 0.92, conf_label: 'high', issues: [], duplicate: false, selected: true, engine: 'local' },
      { rid: '1-5', line: 5, date: '2026-11-02', amount: 11341.25, currency: 'USD', type: 'Other',
        batch_no: null, bank_ref: 'FT26315000112233', payer: 'OBEIKAN', remark: '尾款',
        confidence: 0.55, conf_label: 'low', issues: ['款项类型待确认'], duplicate: false, selected: true, engine: 'local' },
      { rid: 'ai-1', line: 0, date: '2026-11-10', amount: 5000, currency: 'USD', type: 'Advance',
        batch_no: null, bank_ref: 'AI-1', payer: '', remark: '模型识别',
        confidence: 0.8, conf_label: 'medium', issues: ['来自 AI 模型识别，请逐条核对'], duplicate: false, selected: false, engine: 'llm' },
    ],
    summary: { total: 226824.94, primary_currency: 'USD', selected: 2,
      by_type: [], by_month: [], confidence: { high: 1, medium: 1, low: 1 }, duplicates: 0 },
    warnings: ['1 条与合同现有收款重复，已默认不勾选'],
    skipped: [{ line: 6, reason: '合计/余额类行，已跳过', text: '合计 226,824.94' }],
  };
  win.__fake = fake;
  win.eval('aiShow(window.__fake)');
  await wait(120);

  check('汇总卡 4 个', doc.querySelectorAll('#aiResult .ai-kpi').length === 4,
    doc.querySelectorAll('#aiResult .ai-kpi').length);
  check('核对表 3 行', doc.querySelectorAll('#aiTable tbody tr').length === 3,
    doc.querySelectorAll('#aiTable tbody tr').length);
  check('警告条显示', !!doc.querySelector('#aiResult .ai-warn'));
  check('跳过行明细存在', !!doc.querySelector('#aiResult .ai-skip'));
  check('未勾选行带 off 类', doc.querySelectorAll('#aiTable tr.ai-tr-off').length === 1,
    doc.querySelectorAll('#aiTable tr.ai-tr-off').length);
  check('置信度标签分级', doc.querySelectorAll('.ai-conf.high').length === 1 &&
    doc.querySelectorAll('.ai-conf.low').length === 1,
    doc.querySelectorAll('.ai-conf').length);
  check('AI 来源标注', /AI 模型/.test(doc.getElementById('aiTable').innerHTML));
  check('金额输入是数字类型',
    doc.querySelector('[data-ai-f="amount"]').type === 'number');
  check('类型下拉 5 项',
    doc.querySelector('[data-ai-f="type"]').querySelectorAll('option').length === 5,
    doc.querySelector('[data-ai-f="type"]').querySelectorAll('option').length);
  check('按类型汇总条', doc.querySelectorAll('#aiTypes .ai-type-chip').length >= 2,
    doc.querySelectorAll('#aiTypes .ai-type-chip').length);
  check('汇总条含笔数与金额', /\d+ 笔/.test(doc.getElementById('aiTypes').textContent),
    doc.getElementById('aiTypes').textContent);
  check('底部已选金额', /226,824\.94/.test(doc.getElementById('aiSelInfo').textContent),
    doc.getElementById('aiSelInfo').textContent);
  check('导入按钮文案含笔数', /2 笔/.test(doc.getElementById('btnAiCommit').textContent),
    doc.getElementById('btnAiCommit').textContent);

  console.log('\n[4] 编辑与勾选联动');
  const amt = doc.querySelectorAll('[data-ai-f="amount"]')[0];
  amt.value = '100000';
  amt.dispatchEvent(new win.Event('input', { bubbles: true }));
  await wait(60);
  check('改金额后合计重算', /111,341\.25/.test(doc.getElementById('aiSelInfo').textContent),
    doc.getElementById('aiSelInfo').textContent);
  check('KPI 同步更新', /111,341\.25/.test(doc.getElementById('aiSelAmt').textContent),
    doc.getElementById('aiSelAmt').textContent);

  const cb = doc.querySelector('[data-ai-sel="2"]');
  cb.checked = true;
  cb.dispatchEvent(new win.Event('change', { bubbles: true }));
  await wait(60);
  check('勾选后笔数增加', /3 笔/.test(doc.getElementById('btnAiCommit').textContent),
    doc.getElementById('btnAiCommit').textContent);
  check('勾选行取消置灰', doc.querySelectorAll('#aiTable tr.ai-tr-off').length === 0,
    doc.querySelectorAll('#aiTable tr.ai-tr-off').length);

  const sel = doc.querySelector('[data-ai-f="type"]');
  sel.value = 'Retention';
  sel.dispatchEvent(new win.Event('change', { bubbles: true }));
  await wait(40);
  check('类型可改为尾款',
    win.eval('S.ai.rows[0].type') === 'Retention', win.eval('S.ai.rows[0].type'));

  const del = doc.querySelector('[data-ai-del="2"]');
  del.click();
  await wait(60);
  check('删除行生效', doc.querySelectorAll('#aiTable tbody tr').length === 2,
    doc.querySelectorAll('#aiTable tbody tr').length);

  const all = doc.getElementById('aiAll');
  all.checked = true;
  all.dispatchEvent(new win.Event('change', { bubbles: true }));
  await wait(50);
  check('全选生效', win.eval('S.ai.rows.every(function(r){return r.selected})') === true,
    win.eval('S.ai.rows.map(function(r){return r.selected})'));

  console.log('\n[5] 失败提示');
  win.__fail = { message: 'PDF 没有可提取的文字层（多为扫描件或图片导出）',
    hint: '请把扫描件改用 OCR 转文字后上传 txt，或上传银行导出的 Excel/CSV 流水。',
    file_name: 'scan.pdf', code: 'no_text_layer',
    text_preview: '第一行 | 第二行 | 第三行' };
  win.eval('aiFail(window.__fail)');
  await wait(60);
  check('失败卡片渲染', !!doc.querySelector('#aiResult .ai-fail'));
  check('失败原因文案', /文字层/.test(doc.querySelector('.ai-fail b').textContent),
    doc.querySelector('.ai-fail b').textContent);
  check('给出可执行建议', /OCR/.test(doc.querySelector('.ai-fail p').textContent));
  check('原因码展示', /no_text_layer/.test(doc.querySelector('.ai-fail').textContent));
  const stBtn = doc.getElementById('btnAiShowText');
  check('文本核查按钮存在', !!stBtn);
  stBtn.click();
  await wait(40);
  check('文本预览可展开', doc.getElementById('aiPreBox').hidden === false);
  stBtn.click();
  await wait(30);
  check('文本预览可收起', doc.getElementById('aiPreBox').hidden === true);

  console.log('\n[6] 引擎设置面板');
  const cfg = doc.getElementById('aiCfg');
  check('设置面板默认折叠', cfg.open === false);
  cfg.open = true;
  check('有启用开关', !!doc.getElementById('aiEnabled'));
  check('有接口地址与模型', !!doc.getElementById('aiEndpoint') && !!doc.getElementById('aiModel'));
  check('密钥输入为密码框', doc.getElementById('aiKey').type === 'password');
  check('有保存/测试/清空', !!doc.getElementById('btnAiSaveCfg') &&
    !!doc.getElementById('btnAiTest') && !!doc.getElementById('btnAiClearKey'));

  console.log('\n[7] 运行时错误');
  const real = errors.filter(e => !/Could not parse CSS|Not implemented/.test(e));
  check('无脚本异常', real.length === 0, real.slice(0, 5));

  console.log('\n' + '='.repeat(56));
  console.log('通过 ' + PASS.length + ' 项，失败 ' + FAIL.length + ' 项');
  if (FAIL.length) console.log('失败项：' + FAIL.join('、'));
  process.exit(FAIL.length ? 1 : 0);
})().catch(e => { console.error('测试异常：', e); process.exit(2); });
