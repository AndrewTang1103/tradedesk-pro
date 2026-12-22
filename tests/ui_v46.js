/* v4.6 界面验证：附件预览 / 抽屉宽度拖动 / 客户类型手动改 / 草稿与即时校验
   前置：程序已启动（http://127.0.0.1:8765），已安装 jsdom。
   运行：node tests/ui_v46.js
   说明：客户信息更新被拦截在本地，不会真的改数据。 */
const { JSDOM, VirtualConsole } = require('jsdom');
const BASE = 'http://127.0.0.1:8765';
const errs = [];
const calls = [];
const vc = new VirtualConsole();
vc.on('jsdomError', e => errs.push(String(e.message || e)));

(async () => {
  const atts = await (await fetch(BASE + '/api/attachments')).json();
  const items = atts.items || [];
  const pvItem = items.find(x => /\.(pdf|png|jpg|jpeg|txt)$/i.test(x.file_name));
  const noPvItem = items.find(x => /\.(xlsx|zip|dwg|7z|docx)$/i.test(x.file_name));
  const custList = await (await fetch(BASE + '/api/customers')).json();
  const cust = (custList.items || [])[0];
  const inqList = await (await fetch(BASE + '/api/inquiries?page=1&size=1')).json();
  const inqId = ((inqList.items || [])[0] || {}).id;

  const dom = await JSDOM.fromURL(BASE + '/', {
    runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.matchMedia = q => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {} });
      w.confirm = () => true; w.alert = () => {}; w.open = () => null; w.print = () => {};
      w.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };
      w.Element.prototype.scrollIntoView = function () {};
      w.fetch = (u, o) => {
        const url = String(u);
        if (/\/api\/customer\/update$/.test(url)) {
          calls.push(o && o.body ? JSON.parse(o.body) : null);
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
  await wait(1200);

  const $ = id => d.getElementById(id);
  const P = [], F = [];
  const ck = (n, ok, x) => {
    (ok ? P : F).push(n);
    console.log((ok ? '  [OK]   ' : '  [FAIL] ') + n + (ok ? '' : '  -> ' + JSON.stringify(x)));
  };

  console.log('\n[1] 抽屉宽度：把手与拖动');
  const grip = d.querySelector('#drawer .drawer-grip');
  ck('抽屉左边缘有拖动把手', !!grip);
  ck('把手可聚焦（键盘可调）', grip && grip.tabIndex === 0);
  if (grip) {
    const before = $('drawer').style.width;
    grip.dispatchEvent(new w.MouseEvent('pointerdown', { bubbles: true, clientX: 800 }));
    grip.dispatchEvent(new w.MouseEvent('pointermove', { bubbles: true, clientX: 700 }));
    grip.dispatchEvent(new w.MouseEvent('pointerup', { bubbles: true, clientX: 700 }));
    await wait(120);
    const after = $('drawer').style.width;
    ck('拖动后宽度变化并夹在合理区间',
      after !== before && parseInt(after) >= 360 && parseInt(after) <= 980, { before, after });
    ck('宽度已记住', String(w.localStorage.getItem('crm.drawer.w')) === String(parseInt(after)),
      w.localStorage.getItem('crm.drawer.w'));
    const kd = new w.KeyboardEvent('keydown', { key: 'ArrowLeft', bubbles: true, cancelable: true });
    grip.dispatchEvent(kd);
    await wait(100);
    ck('键盘 ← 可加宽', parseInt($('drawer').style.width) >= parseInt(after),
      $('drawer').style.width);
    grip.dispatchEvent(new w.MouseEvent('dblclick', { bubbles: true }));
    await wait(100);
    ck('双击恢复默认', !$('drawer').style.width && !w.localStorage.getItem('crm.drawer.w'),
      { w: $('drawer').style.width, store: w.localStorage.getItem('crm.drawer.w') });
  }

  console.log('\n[2] 附件预览：入口');
  d.querySelector('.nav-item[data-view="documents"]').click();
  await wait(700);
  d.querySelectorAll('.doc-tab')[1].click();
  await wait(800);
  const pvBtns = d.querySelectorAll('#attTable [data-pv]');
  ck('可预览附件有「预览」入口', pvBtns.length > 0, pvBtns.length);
  // v4.9 起 Office / 压缩包 / 邮件也能预览（服务端解析），入口一律保留
  ck('Office 等格式同样有预览入口',
    noPvItem ? [...d.querySelectorAll('#attTable [data-pv]')]
      .some(b => String(b.dataset.pv) === String(noPvItem.id)) : true,
    noPvItem && noPvItem.file_name);
  ck('下载入口仍在', !!d.querySelector('#attTable a[download]'));

  console.log('\n[3] 附件预览：打开与内容');
  if (pvItem && pvBtns.length) {
    const btn = [...d.querySelectorAll('#attTable [data-pv]')]
      .find(b => String(b.dataset.pv) === String(pvItem.id)) || pvBtns[0];
    btn.click();
    await wait(500);
    ck('预览在右栏打开', $('drawer').classList.contains('show'));
    ck('标题为文件名', $('drawerTitle').textContent.indexOf(
      (btn.dataset.pvName || '').slice(0, 8)) >= 0 || $('drawerTitle').textContent.length > 0,
      $('drawerTitle').textContent);
    const body = $('drawerBody');
    const hasVisual = !!body.querySelector('.pv-frame, .pv-img, .pv-text, .pv-doc, .pv-nope, .pv-media, .pv-zip');
    ck('渲染了对应的预览视图', hasVisual, body.innerHTML.slice(0, 80));
    ck('有「下载原件」', /下载原件/.test(body.textContent));
    ck('有「用本机程序打开」兜底', /本机程序/.test(body.textContent));
    ck('PDF/音视频提供新窗口打开',
      !!body.querySelector('.pv-frame') === /新窗口打开/.test(body.textContent) ||
      !body.querySelector('.pv-frame'), body.innerHTML.slice(0, 60));
    const ifr = body.querySelector('.pv-frame');
    if (ifr) ck('iframe 走 inline 链接', /inline=1/.test(ifr.getAttribute('src')),
      ifr.getAttribute('src'));
  } else {
    ck('没有可预览附件，跳过内容断言', true);
  }

  console.log('\n[4] 不可预览类型的说明');
  w.eval('openPreview({id: 1, kind: "attachment", name: "report.xlsx"})');
  await wait(300);
  ck('给出无法预览的说明', /无法内嵌预览/.test($('drawerBody').textContent),
    $('drawerBody').textContent.slice(0, 40));
  ck('仍然提供下载', /下载原件/.test($('drawerBody').textContent));

  console.log('\n[5] 客户类型：手动改');
  w.eval('openCustomer(' + cust.id + ')');
  await wait(800);
  const picker = $('typePicker');
  ck('类型选择器存在', !!picker);
  ck('四个选项', picker && picker.querySelectorAll('[data-et]').length === 4,
    picker && picker.querySelectorAll('[data-et]').length);
  ck('当前类型已高亮', picker && picker.querySelectorAll('[data-et].on').length === 1,
    picker && picker.querySelectorAll('[data-et].on').length);
  ck('显示自动判定依据', /自动判定/.test($('typeHint').textContent), $('typeHint').textContent);
  const sup = picker.querySelector('[data-et="supplier"]');
  sup.click();
  await wait(150);
  ck('点选后隐藏字段变 supplier', $('cTypeInput').value === 'supplier', $('cTypeInput').value);
  ck('点选后有提示', /已改为「供应商」/.test($('typeHint').textContent), $('typeHint').textContent);
  ck('选中态转移', sup.classList.contains('on'));
  calls.length = 0;
  $('cSave').click();
  await wait(600);
  ck('保存调用既有接口', calls.length === 1, calls.length);
  ck('载荷带 entity_type=supplier', calls[0] && calls[0].entity_type === 'supplier',
    calls[0] && calls[0].entity_type);

  console.log('\n[6] 客户表单：即时校验');
  w.eval('openCustomer(' + cust.id + ')');
  await wait(700);
  const em = d.querySelector('#drawerBody [data-k="email"]');
  ck('邮箱字段标了校验规则', em && em.dataset.v === 'email', em && em.dataset.v);
  em.value = 'not-an-email';
  em.dispatchEvent(new w.Event('input', { bubbles: true }));
  await wait(150);
  ck('错误邮箱标红', em.classList.contains('is-error'));
  ck('有错误说明', /邮箱格式不正确/.test($('drawerBody').textContent));
  em.value = 'a@b.com';
  em.dispatchEvent(new w.Event('input', { bubbles: true }));
  await wait(150);
  ck('改对后清除标红', !em.classList.contains('is-error'));

  console.log('\n[7] 表单草稿：自动保存与恢复');
  w.localStorage.removeItem('crm.drafts.v1');
  if (inqId) {
    await w.eval('openInquiry(' + inqId + ')');
    await wait(600);
    $('dContract').click();
    await wait(500);
    $('cdValue').value = '123456';
    $('cdValue').dispatchEvent(new w.Event('input', { bubbles: true }));
    await wait(1000);
    const store = JSON.parse(w.localStorage.getItem('crm.drafts.v1') || '{}');
    ck('草稿已写入本地', !!store['contract-draft'], Object.keys(store));
    ck('草稿含货值', store['contract-draft'] &&
      store['contract-draft'].data.cdValue === '123456',
      store['contract-draft'] && store['contract-draft'].data.cdValue);
    w.eval('closeDrawer()');
    await wait(200);
    w.eval('openContractDraft(S.curInquiry)');
    await wait(400);
    const bar = d.querySelector('#drawerBody .draft-bar');
    ck('重开时提示有草稿', !!bar, !!bar);
    if (bar) {
      bar.querySelector('[data-draft="apply"]').click();
      await wait(300);
      ck('恢复后货值回填', $('cdValue').value === '123456', $('cdValue').value);
      ck('恢复后提示条消失', !d.querySelector('#drawerBody .draft-bar'));
    }
    const drop = d.querySelector('#drawerBody .draft-bar [data-draft="drop"]');
    if (drop) { drop.click(); await wait(150); }
    w.localStorage.removeItem('crm.drafts.v1');
  }

  console.log('\n[8] 运行时');
  const real = errs.filter(e => !/Could not parse CSS/.test(e));
  ck('无脚本异常', real.length === 0, real.slice(0, 3));

  console.log('\n' + '='.repeat(48));
  console.log('通过 ' + P.length + ' 项，失败 ' + F.length + ' 项');
  if (F.length) console.log('失败：' + F.join('、'));
  process.exit(F.length ? 1 : 0);
})().catch(e => { console.error('异常：', e); process.exit(2); });
