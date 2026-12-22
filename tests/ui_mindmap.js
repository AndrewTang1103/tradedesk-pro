/* 可编辑思维导图端到端验证（真实库 + 真实接口）
   说明：jsdom 无法模拟真实鼠标拖拽/双击（库依赖布局与指针捕获），
   因此「编辑动作」通过库自身的 refresh 通道改写画布数据来模拟，
   验证的仍是**渲染 → 改动 → 自动保存 → 落库 → 大纲同步**这条完整链路。
   运行：node tests/ui_mindmap.js */

const { JSDOM, VirtualConsole } = require('jsdom');
const BASE = process.env.CRM_BASE || 'http://127.0.0.1:8765';

const P = [], F = [];
const ck = (n, ok, x) => { (ok ? P : F).push(n);
  console.log((ok ? '  [OK]   ' : '  [FAIL] ') + n + (ok ? '' : '  → ' + JSON.stringify(x))); };

const errs = [];
const vc = new VirtualConsole();
vc.on('jsdomError', e => errs.push(String(e.message || e)));

const post = async (p, b) => (await fetch(BASE + p, {
  method: 'POST', headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(b || {}) })).json();
const get = async p => (await fetch(BASE + p)).json();

const topicsOf = (w, expr) => w.eval(`(function(){
  const d=${expr}.getData().nodeData; const out=[];
  (function walk(n){ out.push(n.topic); (n.children||[]).forEach(walk); })(d);
  return JSON.stringify(out);
})()`);

(async () => {
  console.log('\n[0] 准备临时项目');
  const stamp = Date.now().toString().slice(-6);
  const proj = await post('/api/projects', { name: 'ZZMAP 导图测试 ' + stamp, code: 'MAP' + stamp });
  const pid = proj.id || (proj.item && proj.item.id);
  ck('项目已创建', !!pid, proj);
  await post('/api/projects/' + pid + '/nodes', { draft: [
    { title: '第一批', node_type: 'phase' },
    { title: '第二批', node_type: 'phase' },
  ] });
  const t0 = await get('/api/projects/' + pid + '/tree');
  const n0 = (t0.nodes || []).length;
  ck('初始节点已写入（项目根 + 2 个阶段）', n0 === 3, (t0.nodes || []).map(x => x.title));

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
  await wait(900);

  console.log('\n[1] 切到「可编辑导图」');
  d.querySelector('.nav-item[data-view="knowledge"]').click();
  await wait(700);
  w.eval('selectProject(' + pid + ')');
  await wait(900);
  const sel = d.getElementById('viewMode');
  ck('下拉里有「可编辑导图」',
    [...sel.options].some(o => o.value === 'mind' && /可编辑/.test(o.textContent)),
    [...sel.options].map(o => o.textContent));
  sel.value = 'mind';
  sel.dispatchEvent(new w.Event('change', { bubbles: true }));
  await wait(1800);

  const wrap = d.getElementById('mapWrap');
  ck('画布渲染', !!wrap);
  const tpc = wrap ? wrap.querySelectorAll('me-tpc') : [];
  ck('节点数量与库一致（3）', tpc.length === 3, tpc.length);
  ck('节点标题正确',
    [...tpc].some(n => /第一批/.test(n.textContent)) &&
    [...tpc].some(n => /第二批/.test(n.textContent)),
    [...tpc].map(n => n.textContent.trim()));
  ck('没有出现重复的项目名根', new Set([...tpc].map(n => n.textContent.trim())).size === 3,
    [...tpc].map(n => n.textContent.trim()));
  ck('工具栏可见', d.getElementById('mapToolbar').hidden === false);
  ck('状态提示自动保存', /自动保存/.test(d.getElementById('mapState').textContent),
    d.getElementById('mapState').textContent);
  ck('库版本可用', w.eval('window.MindElixir && window.MindElixir.version || ""').length > 0,
    w.eval('window.MindElixir && window.MindElixir.version'));

  console.log('\n[2] 新增子节点 → 自动保存');
  w.eval(`(function(){
    const me=S.map.me, nd=me.nodeData;
    const p1=(nd.children||[]).find(x=>/第一批/.test(x.topic||''));
    p1.children = p1.children||[];
    p1.children.push({id:'tmp-'+Date.now(), topic:'自动化新增节点', children:[]});
    me.refresh();
  })()`);
  await wait(2600);
  const t1 = await get('/api/projects/' + pid + '/tree');
  ck('新节点已落库（4 个）', (t1.nodes || []).length === 4, (t1.nodes || []).length);
  ck('新节点标题正确',
    (t1.nodes || []).some(x => /自动化新增节点/.test(x.title || '')),
    (t1.nodes || []).map(x => x.title));
  ck('新节点的父级正确',
    (t1.nodes || []).some(x => /自动化新增节点/.test(x.title || '') && x.parent_id &&
      (t1.nodes || []).some(p2 => p2.id === x.parent_id && /第一批/.test(p2.title))),
    (t1.nodes || []).map(x => [x.title, x.parent_id]));
  ck('保存状态显示成功', /已保存/.test(d.getElementById('mapState').textContent),
    d.getElementById('mapState').textContent);

  console.log('\n[3] 改名 → 自动保存');
  const newTitle = '改名后的阶段 ' + stamp;
  w.eval(`(function(){
    const me=S.map.me, nd=me.nodeData;
    const p2=(nd.children||[]).find(x=>/第二批/.test(x.topic||''));
    p2.topic='${newTitle}';
    me.refresh();
  })()`);
  await wait(2600);
  const t2 = await get('/api/projects/' + pid + '/tree');
  ck('改名已落库', (t2.nodes || []).some(x => x.title === newTitle),
    (t2.nodes || []).map(x => x.title));
  ck('库里没有旧名字', !(t2.nodes || []).some(x => x.title === '第二批'));

  console.log('\n[4] 删除节点 → 自动保存');
  w.eval(`(function(){
    const me=S.map.me, nd=me.nodeData;
    nd.children = (nd.children||[]).filter(x=>!/改名后的阶段/.test(x.topic||''));
    me.refresh();
  })()`);
  await wait(2600);
  const t3 = await get('/api/projects/' + pid + '/tree');
  ck('删除后节点数变少', (t3.nodes || []).length === (t2.nodes || []).length - 1,
    { before: (t2.nodes || []).length, after: (t3.nodes || []).length });
  ck('被删节点不在库里', !(t3.nodes || []).some(x => x.title === newTitle),
    (t3.nodes || []).map(x => x.title));

  console.log('\n[5] 手动保存按钮');
  d.querySelector('[data-map="save"]').click();
  await wait(1200);
  ck('点保存后提示成功', /已保存/.test(d.getElementById('mapState').textContent),
    d.getElementById('mapState').textContent);

  console.log('\n[6] 大纲与导图一致');
  sel.value = 'tree';
  sel.dispatchEvent(new w.Event('change', { bubbles: true }));
  await wait(700);
  const outline = d.getElementById('treeArea').textContent;
  ck('大纲含保留的节点', /第一批/.test(outline), outline.slice(0, 60));
  ck('大纲含新增节点', /自动化新增节点/.test(outline));
  ck('大纲不含已删节点', !/改名后的阶段/.test(outline));

  console.log('\n[7] 切换项目不串数据');
  const other = await get('/api/projects');
  const otherPid = ((other.items || []).find(x => x.id !== pid) || {}).id;
  if (otherPid) {
    w.eval('selectProject(' + otherPid + ')');
    await wait(600);
    ck('切换后画布实例已释放', w.eval('S.map.me === null'), w.eval('S.map.pid'));
    ck('自动保存定时器已停止', w.eval('!S.map.timer'), w.eval('S.map.timer'));
  } else {
    ck('无其它项目可切换（跳过，非失败）', true);
  }

  console.log('\n[8] 运行时');
  ck('无脚本异常', errs.filter(e => !/Could not parse CSS/.test(e)).length === 0,
    errs.slice(0, 3));

  require('fs').writeFileSync(
    require('path').join(require('os').tmpdir(), 'crm_test_map_pid.txt'), String(pid));
  console.log('\n临时项目 id =', pid);

  console.log('\n' + '='.repeat(50));
  console.log('通过 ' + P.length + ' 项，失败 ' + F.length + ' 项');
  if (F.length) console.log('失败：' + F.join('、'));
  process.exit(F.length ? 1 : 0);
})().catch(e => { console.error('异常：', e); process.exit(2); });
