/* v4.5 界面验证：项目分组 + 归项目下拉 + 合同金额识别卡 + OCR 文案
   前置：程序已启动（http://127.0.0.1:8765），并安装 jsdom。
   运行：node tests/ui_pay_projects.js
   说明：只读页面与接口，不写入业务数据。 */
const { JSDOM, VirtualConsole } = require('jsdom');
const BASE = 'http://127.0.0.1:8765';
const errs = [];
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
      w.fetch = (u, o) => fetch(new URL(String(u), BASE).href, o);
      w.setInterval = () => 0;
    },
  });
  const w = dom.window, d = w.document;
  await new Promise(r => w.addEventListener('load', r));
  const wait = ms => new Promise(r => setTimeout(r, ms));
  await wait(700);
  const $ = id => d.getElementById(id);
  const P = [], F = [];
  const ck = (n, ok, x) => {
    (ok ? P : F).push(n);
    console.log((ok ? '  [OK]   ' : '  [FAIL] ') + n + (ok ? '' : '  -> ' + JSON.stringify(x)));
  };

  console.log('\n[1] 收付款页：项目分组');
  d.querySelector('.nav-item[data-view="payments"]').click();
  await wait(1200);
  const groups = d.querySelectorAll('#payProjTable tr.pay-group');
  ck('出现项目分组行', groups.length >= 1, groups.length);
  ck('分组行显示合同数或「未归项目」',
    /份合同|未归项目/.test(groups[0] ? groups[0].textContent : ''),
    groups[0] && groups[0].textContent.trim().slice(0, 40));
  ck('分组行带合同额/已收/未收汇总',
    /合同额/.test(groups[0] ? groups[0].textContent : '') &&
    /已收/.test(groups[0].textContent) && /未收/.test(groups[0].textContent),
    groups[0] && groups[0].textContent.trim().slice(0, 60));
  const contracts = d.querySelectorAll('#payProjTable tr[data-payproj]');
  ck('合同行仍在分组内', contracts.length >= 1, contracts.length);
  ck('合同行有缩进标记', !!d.querySelector('#payProjTable td.pay-sub'), true);
  ck('顶部计数含「个项目 / 份合同」', /个项目/.test($('payProjMeta').textContent) &&
    /份合同/.test($('payProjMeta').textContent), $('payProjMeta').textContent);

  console.log('\n[2] 归项目下拉');
  const sel = d.querySelector('#payProjTable select[data-assign]');
  ck('合同行有归项目下拉', !!sel, !!sel);
  if (sel) {
    const opts = sel.querySelectorAll('option');
    ck('下拉含「未归项目」+ 项目选项', opts.length >= 2, opts.length);
    ck('下拉阻止行点击穿透', typeof sel.onclick === 'function', typeof sel.onclick);
    ck('下拉有 onchange 处理', typeof sel.onchange === 'function', typeof sel.onchange);
  }

  console.log('\n[3] 折叠');
  const caret = d.querySelector('#payProjTable [data-caret]');
  const before = d.querySelectorAll('#payProjTable tr[data-payproj]').length;
  if (caret) {
    caret.click();
    await wait(300);
    const after = d.querySelectorAll('#payProjTable tr[data-payproj]').length;
    ck('折叠后合同行隐藏', after < before, { before, after });
    d.querySelector('#payProjTable [data-caret]').click();
    await wait(300);
    ck('再展开恢复', d.querySelectorAll('#payProjTable tr[data-payproj]').length === before,
      d.querySelectorAll('#payProjTable tr[data-payproj]').length);
  } else {
    ck('存在折叠按钮', false);
  }

  console.log('\n[4] 识别面板：OCR 文案与图片格式');
  ck('拖放提示提到图片', /图片/.test($('aiDropHint') ? $('aiDropHint').textContent : ''),
    $('aiDropHint') && $('aiDropHint').textContent);
  const accept = $('aiFile') ? $('aiFile').getAttribute('accept') : '';
  ck('文件选择接受 png/jpg', /\.png/.test(accept) && /\.jpg/.test(accept), accept);
  ck('引擎标签体现 OCR 能力', /OCR|本地/.test($('aiEngineTag').textContent),
    $('aiEngineTag').textContent);

  console.log('\n[5] 合同金额识别卡（模拟后端返回）');
  w.eval('S.payId = 1; S.ai.contractId = 1;');
  w.__cf = {
    ok: true, mode: 'contract', import_id: 99, file_name: '合同扫描件.png',
    method: 'ocr:rapidocr', rows: [], tables: 0, skipped: [], skipped_total: 0,
    text_preview: '合同总金额：USD 2,180,272.00',
    contract: {
      found: true,
      best: { field: 'original_value', value: 2180272, currency: 'USD',
        confidence: 0.95, evidence: '合同总金额：USD 2,180,272.00',
        matched: '合同总金额', raw: '2,180,272.00' },
      candidates: [
        { field: 'original_value', value: 2180272, currency: 'USD', confidence: 0.95,
          evidence: '合同总金额：USD 2,180,272.00', matched: '合同总金额' },
        { field: 'original_value', value: 1900000, currency: 'USD', confidence: 0.65,
          evidence: '订单金额：USD 1,900,000.00', matched: '订单金额' },
      ],
    },
  };
  w.eval('aiShow(window.__cf)');
  await wait(400);
  const card = d.querySelector('[data-ai-contract]');
  ck('渲染出合同金额卡', !!card, !!card);
  if (card) {
    ck('金额格式化为千分位', /2,180,272\.00/.test(card.textContent), card.textContent.slice(0, 80));
    ck('显示置信度', /置信度/.test(card.textContent), true);
    ck('显示原文依据', /原文依据/.test(card.textContent), true);
    ck('显示与当前值的差异', /比当前/.test(card.textContent), card.textContent.slice(0, 120));
    ck('列出其他候选', /其他候选/.test(card.textContent), true);
    const btn = card.querySelector('[data-ai-apply]');
    ck('有「填入」按钮且带目标字段', !!btn && btn.dataset.aiApply === 'original_value',
      btn && btn.dataset);
    ck('填入按钮有处理函数', !!btn && typeof btn.onclick === 'function', true);
  }
  ck('无收款时不显示空表格', !d.querySelector('#aiTable'), !!d.querySelector('#aiTable'));
  ck('提示可查看已提取文本', /已提取文本/.test($('aiResult').textContent), true);

  console.log('\n[6] 失败提示带 OCR 现状');
  w.eval('S.ai.status = { ocr: { providers: [], ready: false } }');
  w.__fail2 = { code: 'need_ocr', message: '本机没有可用的 OCR 引擎',
    hint: '执行 pip install rapidocr onnxruntime 后重启', file_name: 'a.png' };
  w.eval('aiFail(window.__fail2)');
  await wait(200);
  ck('失败卡展示原因', /OCR/.test($('aiResult').textContent), true);
  ck('失败卡给出安装命令', /pip install rapidocr/.test($('aiResult').textContent), true);

  console.log('\n[7] 运行时');
  const real = errs.filter(e => !/Could not parse CSS/.test(e));
  ck('无脚本异常', real.length === 0, real.slice(0, 3));

  console.log('\n' + '='.repeat(48));
  console.log('通过 ' + P.length + ' 项，失败 ' + F.length + ' 项');
  if (F.length) console.log('失败：' + F.join('、'));
  process.exit(F.length ? 1 : 0);
})().catch(e => { console.error('异常：', e); process.exit(2); });
