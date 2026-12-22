/* M7 界面验证：询盘 → 报价单（可打印）→ 合同草稿（带付款条款）
   前置：程序已启动（http://127.0.0.1:8765），已安装 jsdom。
   运行：node tests/ui_m7.js
   说明：创建合同被拦截在本地（不会真的往库里加合同）。 */
const { JSDOM, VirtualConsole } = require('jsdom');
const BASE = 'http://127.0.0.1:8765';
const errs = [];
const calls = [];
let printed = 0;
const vc = new VirtualConsole();
vc.on('jsdomError', e => errs.push(String(e.message || e)));

(async () => {
  const list = await (await fetch(BASE + '/api/inquiries?page=1&size=1')).json();
  const inqId = ((list.items || [])[0] || {}).id;
  if (!inqId) { console.log('没有询盘数据，无法测试'); process.exit(2); }
  const inq = (await (await fetch(BASE + '/api/inquiries/' + inqId)).json()).item;

  const dom = await JSDOM.fromURL(BASE + '/', {
    runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.matchMedia = q => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {} });
      w.confirm = () => true; w.alert = () => {}; w.open = () => null;
      w.print = () => { printed++; };
      w.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };
      w.Element.prototype.scrollIntoView = function () {};
      w.fetch = (u, o) => {
        const url = String(u);
        if (/\/api\/payments\/contract$/.test(url)) {
          calls.push(o && o.body ? JSON.parse(o.body) : null);
          return Promise.resolve({
            ok: true, status: 200,
            json: () => Promise.resolve({ ok: true, id: 999, message: '合同已保存' }),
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
  await wait(1100);

  const $ = id => d.getElementById(id);
  const P = [], F = [];
  const ck = (n, ok, x) => {
    (ok ? P : F).push(n);
    console.log((ok ? '  [OK]   ' : '  [FAIL] ') + n + (ok ? '' : '  -> ' + JSON.stringify(x)));
  };
  const drawerOpen = () => $('drawer').classList.contains('show');

  console.log('\n[1] 询盘详情里的两个入口');
  d.querySelector('.nav-item[data-view="inquiries"]').click();
  await wait(900);
  await w.eval('openInquiry(' + inqId + ')');
  await wait(700);
  ck('抽屉已打开', drawerOpen());
  ck('有「生成报价单」按钮', !!$('dQuote'));
  ck('有「生成合同草稿」按钮', !!$('dContract'));
  ck('当前询盘已记住', !!(w.eval('S.curInquiry && S.curInquiry.id')), w.eval('S.curInquiry && S.curInquiry.id'));

  console.log('\n[2] 报价单：明细与合计');
  $('dQuote').click();
  await wait(500);
  ck('抽屉标题切换为报价单', /报价单/.test($('drawerTitle').textContent), $('drawerTitle').textContent);
  const rows = d.querySelectorAll('#qBody tr');
  ck('明细至少 1 行', rows.length >= 1, rows.length);
  ck('明细从询盘产品关键词带入',
    rows.length > 1 || (d.querySelector('[data-q-f="desc"]') || {}).value !== '',
    (d.querySelector('[data-q-f="desc"]') || {}).value);
  ck('币种默认 USD', $('qCur').value === 'USD', $('qCur').value);
  ck('贸易条款默认 FOB', $('qTerms').value === 'FOB', $('qTerms').value);
  ck('有效期已预填', !!$('qValid').value, $('qValid').value);
  ck('合计初始为 —', $('qTotal').textContent === '—', $('qTotal').textContent);

  console.log('\n[3] 改数量/单价 → 实时计算');
  const qty = d.querySelector('[data-q-f="qty"]');
  const price = d.querySelector('[data-q-f="price"]');
  price.value = '100';
  price.dispatchEvent(new w.Event('input', { bubbles: true }));
  await wait(120);
  ck('1×100 = $100.00', /\$100\.00/.test($('qTotal').textContent), $('qTotal').textContent);
  qty.value = '3';
  qty.dispatchEvent(new w.Event('input', { bubbles: true }));
  await wait(120);
  ck('3×100 = $300.00', /\$300\.00/.test($('qTotal').textContent), $('qTotal').textContent);
  ck('行金额同步', /\$300\.00/.test(d.querySelector('[data-q-amt="0"]').textContent),
    d.querySelector('[data-q-amt="0"]').textContent);

  console.log('\n[4] 增删行');
  const n0 = d.querySelectorAll('#qBody tr').length;
  $('qAddRow').click();
  await wait(150);
  ck('增加一行', d.querySelectorAll('#qBody tr').length === n0 + 1,
    d.querySelectorAll('#qBody tr').length);
  const del = d.querySelectorAll('[data-q-del]');
  del[del.length - 1].click();
  await wait(150);
  ck('删除一行', d.querySelectorAll('#qBody tr').length === n0);

  console.log('\n[5] 打印');
  $('sheetOk').click();
  await wait(400);
  ck('调用了打印', printed === 1, printed);
  const pa = $('printArea');
  ck('生成打印版', !!pa && /QUOTATION/.test(pa.textContent), !!pa);
  if (pa) {
    ck('打印版含客户名', pa.textContent.indexOf(inq.customer || inq.company || '') >= 0,
      (inq.customer || inq.company || '').slice(0, 10));
    ck('打印版含合计 $300.00', /\$300\.00/.test(pa.textContent),
      pa.textContent.replace(/\s+/g, ' ').slice(-80));
    ck('打印版含付款条款', /预付/.test(pa.textContent));
  }

  console.log('\n[6] 合同草稿：字段带入');
  w.eval('closeDrawer()');
  await wait(200);
  await w.eval('openInquiry(' + inqId + ')');
  await wait(600);
  $('dContract').click();
  await wait(400);
  ck('抽屉标题为合同草稿', /合同/.test($('drawerTitle').textContent), $('drawerTitle').textContent);
  ck('客户已带入', /value="[^"]+"/.test(d.querySelector('#drawerBody input[disabled]').outerHTML),
    d.querySelector('#drawerBody input[disabled]').value);
  ck('预付款默认 40', $('cdAdv').value === '40', $('cdAdv').value);
  ck('提单款默认 55', $('cdBl').value === '55', $('cdBl').value);
  ck('尾款默认 5', $('cdRet').value === '5', $('cdRet').value);
  ck('尾款账期默认 60 天', $('cdDays').value === '60', $('cdDays').value);
  ck('备注含询盘编号', $('cdRemark').value.indexOf('#' + inqId) >= 0, $('cdRemark').value.slice(0, 40));
  ck('合同标题已预填', !!$('cdTitle').value, $('cdTitle').value);

  console.log('\n[7] 校验：付款比例必须合计 100%');
  $('cdValue').value = '100000';
  $('cdAdv').value = '30';
  $('sheetOk').click();
  await wait(300);
  ck('比例不足时拦截', calls.length === 0 && $('cdErr').hidden === false,
    { calls: calls.length, err: $('cdErr').textContent });
  ck('提示写明当前合计', /90%/.test($('cdErr').textContent), $('cdErr').textContent);

  console.log('\n[8] 校验：货值必须 > 0');
  $('cdAdv').value = '40';
  $('cdValue').value = '0';
  $('sheetOk').click();
  await wait(300);
  ck('货值为 0 时拦截', calls.length === 0 && $('cdErr').hidden === false,
    $('cdErr').textContent);

  console.log('\n[9] 提交合同草稿');
  $('cdValue').value = '100000';
  $('cdSupp').value = '5000';
  $('cdNo').value = 'TEST-M7-001';
  $('sheetOk').click();
  await wait(900);
  const body = calls[calls.length - 1] || {};
  ck('调用了既有合同接口', calls.length === 1, calls.length);
  ck('载荷带客户', body.customer_id === (inq.customer_id || 0), body.customer_id);
  ck('载荷带货值与补充额',
    body.original_value === 100000 && body.supplemental_value === 5000,
    [body.original_value, body.supplemental_value]);
  ck('载荷带付款条款',
    body.advance_pct === 0.4 && body.bl_pct === 0.55 && body.retention_pct === 0.05 &&
    body.retention_days === 60,
    [body.advance_pct, body.bl_pct, body.retention_pct, body.retention_days]);
  ck('载荷带合同号', body.contract_no === 'TEST-M7-001', body.contract_no);
  ck('创建后抽屉已关闭', !drawerOpen());

  console.log('\n[10] 运行时');
  const real = errs.filter(e => !/Could not parse CSS/.test(e));
  ck('无脚本异常', real.length === 0, real.slice(0, 3));

  console.log('\n' + '='.repeat(48));
  console.log('通过 ' + P.length + ' 项，失败 ' + F.length + ' 项');
  if (F.length) console.log('失败：' + F.join('、'));
  process.exit(F.length ? 1 : 0);
})().catch(e => { console.error('异常：', e); process.exit(2); });
